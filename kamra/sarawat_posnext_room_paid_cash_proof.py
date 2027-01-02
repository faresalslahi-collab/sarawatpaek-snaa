"""Full same-day, one-receipt cash return evidence. No financial writes.

For an independently approved live refund, the cash has to be handed back
by the actual cashier; this module only proves the native recording.
"""
from collections import Counter
from decimal import Decimal
import frappe

from kamra.sarawat_posnext_room_release_policy import need
from kamra.sarawat_posnext_room_contract import exact,QTY
from kamra.sarawat_posnext_room_release_proof import money,same,leaf_account,_rows


def source_receipt(snapshot,expected_refund=None):
    """One original native cash receipt allocation, never an inferred tender."""
    from kamra_erpnext_integration.pos_posting_review import source_key
    _,q,folio,_,inv,_=snapshot
    company=q["context"]["company"];prop=q["context"]["property"];total=money(q["amount"])
    links=_rows("Payment Entry Reference",dict(reference_doctype="Sales Invoice",
          reference_name=inv.name,parenttype="Payment Entry",parentfield="references",docstatus=1),
          ["parent","allocated_amount"],2)
    need(len(links)==1 and money(links[0].allocated_amount)==total)
    pe=frappe.get_doc("Payment Entry",links[0].parent)
    marks=_rows("Kamra Posting Record",dict(company=company,source_property=prop,payment_entry=pe.name,
                status="Posted"),["source_key","review_reason","transfer_key"],2)
    need(len(marks)==1 and (marks[0].review_reason or "").startswith("Folio receipt: ") and not marks[0].transfer_key
         and pe.docstatus==1 and pe.payment_type=="Receive" and pe.company==company and pe.party==inv.customer
         and pe.paid_from==inv.debit_to and money(pe.paid_amount)==money(pe.received_amount)
         and money(pe.paid_amount)>=total and money(pe.unallocated_amount)==0)
    refs=[r for r in pe.references if r.reference_doctype=="Sales Invoice" and r.reference_name==inv.name]
    need(len(refs)==1 and money(refs[0].allocated_amount)==total)
    txn=frappe.get_doc("Cashier Transaction",marks[0].review_reason.removeprefix("Folio receipt: "))
    need(marks[0].source_key==source_key(company,prop,"folio-receipt:"+txn.name)
         and txn.mode=="Cash" and txn.kind=="Payment" and txn.folio==folio.name and txn.property==prop
         and money(txn.amount)==money(pe.paid_amount) and not txn.get("outlet") and not txn.get("pos_order")
         and same(txn.business_date,q["context"]["business_date"]) and same(pe.posting_date,txn.business_date))
    pays=[r for r in folio.payments if r.payment_kind=="Payment" and r.mode=="Cash" and r.reference==txn.reference
          and same(r.posting_date,txn.business_date) and money(r.amount)==money(txn.amount)]
    need(len(pays)==1)
    prior=frappe.get_all("Folio Payment",filters={"parenttype":"Folio","refund_of":pays[0].name},
                        pluck="name",limit_page_length=2)
    need(prior==([expected_refund] if expected_refund else []))
    account=frappe.get_doc("Account",pe.paid_to)
    need(account.company==company and account.account_type=="Cash" and account.root_type=="Asset"
         and account.account_currency=="YER" and not account.is_group and not account.disabled)
    till=frappe.get_doc("Cashier Session",txn.session)
    mapping=(frappe.conf.get("kamra_native_room_receipt_accounts") or {}).get("cashiers") or {}
    need(till.property==prop and till.user==txn.posted_by and not till.get("outlet") and mapping.get(till.cashier)==pe.paid_to)
    references=list(pe.references)
    need(len({r.reference_name for r in references})==len(references)
         and all(r.reference_doctype=="Sales Invoice" and money(r.allocated_amount)>0 for r in references)
         and sum(money(r.allocated_amount) for r in references)==money(pe.paid_amount))
    legs=_rows("GL Entry",{"company":company,"voucher_type":"Payment Entry","voucher_no":pe.name,"is_cancelled":0},
              ["account","debit","credit","posting_date","party_type","party","against_voucher_type","against_voucher"])
    debit=Decimal(0);credits=Counter()
    for leg in legs:
        d,c=money(leg.debit),money(leg.credit)
        need(same(leg.posting_date,pe.posting_date) and min(d,c)>=0 and bool(d)!=bool(c))
        if leg.account==pe.paid_to:
            need(d>0);debit+=d
        else:
            need(leg.account==inv.debit_to and c>0 and leg.party_type=="Customer" and leg.party==inv.customer
                 and leg.against_voucher_type=="Sales Invoice")
            credits[leg.against_voucher]+=c
    need(debit==money(pe.paid_amount)
         and credits==Counter({r.reference_name:money(r.allocated_amount) for r in references})
         and not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Payment Entry","voucher_no":pe.name,"is_cancelled":0}))
    return dict(receipt=pe.name,receipt_txn=txn.name,folio_payment=pays[0].name,cash_account=pe.paid_to,
                refund_amount=format(total,".2f"),source_amount=format(money(pe.paid_amount),".2f"))


def current_cash_till(prop,actor,day,source):
    from kamra.cashier import require_open_session, _recompute_session_totals
    till_id=require_open_session(prop,till_only=True)
    need(till_id)
    till=frappe.get_doc("Cashier Session",till_id,for_update=True)
    settings=frappe.conf.get("kamra_native_room_receipt_accounts") or {}
    need(till.status=="Open" and till.property==prop and till.user==actor and not till.get("outlet")
         and same(till.business_date,day) and (settings.get("cashiers") or {}).get(till.cashier)==source["cash_account"])
    totals=_recompute_session_totals(till_id,persist=False)
    need(money(totals["expected_cash"])>=money(source["refund_amount"]))
    return till_id,money(totals["expected_cash"])


def txn_ids(folio):
    rows=frappe.get_all("Cashier Transaction",filters={"folio":folio},pluck="name",limit_page_length=501)
    need(len(rows)<=500 and len(set(rows))==len(rows))
    return set(rows)


def stock_bins(q):
    bins={}
    for row in q["stock"]:
        filters={"item_code":row["item_code"],"warehouse":row["warehouse"]}
        before=frappe.db.get_value("Bin",filters,"actual_qty",for_update=True)
        need(before is not None)
        bins[(row["item_code"],row["warehouse"])]=(exact(before,QTY),exact(row["qty"],QTY))
    return bins


def _proof_original_credit(snapshot,credit,source,bins=None):
    # Exact native return line linkage, no synthetic generic credit item.
    _,q,_,_,inv,_=snapshot
    company=q["context"]["company"];day=q["context"]["business_date"];total=money(q["amount"])
    need(inv.docstatus==1 and money(inv.outstanding_amount)==0 and credit.docstatus==1 and credit.is_return
         and credit.return_against==inv.name and credit.company==company and credit.customer==inv.customer
         and credit.currency=="YER" and credit.debit_to==inv.debit_to and not credit.is_pos
         and bool(credit.update_stock)==bool(q["stock"]) and same(credit.posting_date,day)
         and money(credit.net_total)==money(credit.grand_total)==-total
         and money(credit.total_taxes_and_charges)==money(credit.discount_amount)==money(credit.outstanding_amount)==0)
    original={r.name:r for r in inv.items}
    need(len(original)==len(inv.items)==len(credit.items))
    seen=set()
    for r in credit.items:
        parent=original.get(r.sales_invoice_item)
        need(parent is not None and r.sales_invoice_item not in seen)
        seen.add(r.sales_invoice_item)
        need(r.item_code==parent.item_code and r.uom==parent.uom and exact(r.qty,QTY)==-exact(parent.qty,QTY)
             and exact(r.conversion_factor,QTY)==exact(parent.conversion_factor,QTY)
             and money(r.rate)==money(parent.rate) and money(r.amount)==-money(parent.amount)
             and r.income_account==parent.income_account and r.cost_center==parent.cost_center
             and (not q["stock"] or not any(z["item_code"]==r.item_code for z in q["stock"])
                  or r.warehouse==parent.warehouse))
    before=_rows("Stock Ledger Entry",{"voucher_type":"Sales Invoice","voucher_no":inv.name,"is_cancelled":0},
        ["item_code","warehouse","actual_qty","stock_value_difference","posting_date"])
    after=_rows("Stock Ledger Entry",{"voucher_type":"Sales Invoice","voucher_no":credit.name,"is_cancelled":0},
        ["item_code","warehouse","actual_qty","stock_value_difference","posting_date"])
    before_qty=Counter();after_qty=Counter();before_cost=Counter();after_cost=Counter()
    for rows,quantities,costs,sign in [(before,before_qty,before_cost,-1),(after,after_qty,after_cost,1)]:
        for entry in rows:
            k=(entry.item_code,entry.warehouse)
            qty=sign*exact(entry.actual_qty,QTY);cost=sign*money(entry.stock_value_difference)
            need(qty>0 and cost>0 and same(entry.posting_date,day))
            quantities[k]+=qty;costs[k]+=cost
    need(before_qty==after_qty==Counter({(r["item_code"],r["warehouse"]):exact(r["qty"],QTY) for r in q["stock"]})
         and before_cost==after_cost)
    if bins is not None:
        for (item,warehouse),(before_bin,qty) in bins.items():
            now=exact(frappe.db.get_value("Bin",dict(item_code=item,warehouse=warehouse),"actual_qty") or 0,QTY)
            need(now==before_bin+qty)
    ar=leaf_account(company,"1310","Asset","Receivable")
    revenue=leaf_account(company,q["account_code"],"Income")
    need(ar==inv.debit_to and revenue==q["income_account"])
    expected={ar:-total,revenue:total};cogs=asset=None
    if q["stock"]:
        cogs=leaf_account(company,"5111","Expense");asset=leaf_account(company,"1410","Asset")
        cost=sum(after_cost.values(),Decimal(0))
        expected.update({cogs:-cost,asset:cost})
    for doc,sign in [(inv,-1),(credit,1)]:
        rows=_rows("GL Entry",{"company":company,"voucher_type":"Sales Invoice","voucher_no":doc.name,"is_cancelled":0},
            ["account","debit","credit","cost_center","posting_date","party_type","party","against_voucher_type","against_voucher"])
        net=Counter()
        for r in rows:
            need(r.account in expected and same(r.posting_date,day))
            if r.account in (revenue,cogs):need(r.cost_center==q["cost_center"])
            if r.account==ar:
                need(r.party_type=="Customer" and r.party==inv.customer and r.against_voucher_type=="Sales Invoice"
                     and r.against_voucher==doc.name and r.cost_center in (None,"",q["cost_center"]))
            d,c=money(r.debit),money(r.credit)
            need(min(d,c)>=0 and bool(d)!=bool(c) and bool(d)==(sign*expected[r.account]>0))
            net[r.account]+=d-c
        need(dict(net)=={k:sign*v for k,v in expected.items()})
    return ar


def prove_paid_return(snapshot,credit_name,source,*,before_payments=None,before_txns=None,till_id=None,
                      expected_cash=None,bins=None,expected_txn=None,expected_actor=None):
    from kamra_erpnext_integration.pos_posting_review import source_key
    from kamra.cashier import _recompute_session_totals
    _,q,folio,charge,inv,marker=snapshot
    ctx=q["context"];company=ctx["company"];prop=ctx["property"];day=ctx["business_date"];total=money(q["amount"])
    after=frappe.get_doc("Folio",folio.name)
    original=[r for r in after.charges if r.name==charge.name]
    reversed_rows=[r for r in after.charges if r.get("reversal_of")==charge.name]
    need(len(original)==len(reversed_rows)==1 and money(original[0].total)==total
         and money(reversed_rows[0].amount)==money(reversed_rows[0].total)==-total
         and money(reversed_rows[0].gst_amount)==0)
    # Current invocation must not have altered any other payment or balance.
    pay=[r for r in after.payments if r.get("refund_of")==source["folio_payment"] and r.payment_kind=="Refund"]
    need(len(pay)==1 and pay[0].mode=="Cash" and money(pay[0].amount)==-total and same(pay[0].posting_date,day))
    if before_payments is not None:
        from kamra.sarawat_posnext_room_release_correction import _payments
        need(after.status=="Open" and money(after.balance)==0 and
             len(_payments(after))==len(before_payments)+1 and _payments(after)[:-1]==before_payments)
    original_ledger=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge",
        "source_name":charge.name},pluck="name",limit_page_length=2)
    reversal_ledger=_rows("Folio Ledger Entry",{"folio":folio.name,"source_doctype":"Folio Charge",
        "source_name":reversed_rows[0].name},["ledger","debit","credit","business_date","reversal_of","transaction_code"],2)
    need(len(original_ledger)==len(reversal_ledger)==1 and reversal_ledger[0].reversal_of==original_ledger[0]
         and reversal_ledger[0].ledger=="Guest" and money(reversal_ledger[0].debit)==0
         and money(reversal_ledger[0].credit)==total and same(reversal_ledger[0].business_date,day)
         and str(reversal_ledger[0].transaction_code)==q["transaction_code"])
    cashrows=_rows("Cashier Transaction",{"folio":folio.name,"kind":"Refund","mode":"Cash","business_date":day},
             ["name","session","amount","reference","posted_by","property"],500)
    if before_txns is not None:
        new_ids=txn_ids(folio.name)-before_txns
        need(len(new_ids)==1)
        cashrows=[r for r in cashrows if r.name in new_ids]
    else:
        need(expected_txn)
        cashrows=[r for r in cashrows if r.name==expected_txn]
    need(len(cashrows)==1 and cashrows[0].session==till_id and cashrows[0].property==prop
         and money(cashrows[0].amount)==-total and cashrows[0].reference==pay[0].reference
         and (expected_actor is None or cashrows[0].posted_by==expected_actor))
    payment_ledger=_rows("Folio Ledger Entry",{"folio":folio.name,"source_doctype":"Folio Payment",
        "source_name":pay[0].name},["ledger","debit","credit","business_date","session"],2)
    need(len(payment_ledger)==1 and payment_ledger[0].ledger=="Guest" and money(payment_ledger[0].debit)==total
         and money(payment_ledger[0].credit)==0 and same(payment_ledger[0].business_date,day) and payment_ledger[0].session==till_id)
    if expected_cash is not None:
        need(money(_recompute_session_totals(till_id,persist=False)["expected_cash"])==expected_cash-total)
    need(frappe.db.get_value("Kamra Posting Record",marker.name,"status")=="Cancelled")
    marks=_rows("Kamra Posting Record",{"company":company,"source_property":prop,
       "source_key":source_key(company,prop,"room-return:"+charge.name)},["status","sales_invoice","review_reason"],2)
    need(len(marks)==1 and marks[0].status=="Posted" and marks[0].sales_invoice==credit_name
         and marks[0].review_reason=="Room return: "+folio.name)
    credit=frappe.get_doc("Sales Invoice",credit_name)
    original_invoice=frappe.get_doc("Sales Invoice",inv.name)
    need(frappe.get_all("Sales Invoice",filters={"return_against":inv.name,"docstatus":1},
         pluck="name",limit_page_length=2)==[credit_name])
    ar=_proof_original_credit((snapshot[0],q,folio,charge,original_invoice,marker),credit,source,bins)
    refundmarks=_rows("Kamra Posting Record",{"company":company,"source_property":prop,
       "source_key":source_key(company,prop,"room-refund:"+charge.name+":"+source["receipt"])},
       ["status","payment_entry","transfer_key","review_reason"],2)
    need(len(refundmarks)==1 and refundmarks[0].status=="Posted" and refundmarks[0].payment_entry
         and not refundmarks[0].transfer_key and refundmarks[0].review_reason=="Room refund of "+source["receipt"])
    payment=frappe.get_doc("Payment Entry",refundmarks[0].payment_entry)
    need(payment.docstatus==1 and payment.company==company and payment.payment_type=="Pay" and payment.party_type=="Customer"
         and payment.party==original_invoice.customer and payment.paid_from==source["cash_account"] and payment.paid_to==ar
         and money(payment.paid_amount)==money(payment.received_amount)==total
         and money(payment.unallocated_amount)==money(payment.difference_amount)==0 and same(payment.posting_date,day))
    refs=list(payment.references)
    need(len(refs)==1 and refs[0].reference_doctype=="Sales Invoice" and refs[0].reference_name==credit_name
         and money(refs[0].allocated_amount)==-total)
    net=Counter()
    gl=_rows("GL Entry",{"company":company,"voucher_type":"Payment Entry","voucher_no":payment.name,"is_cancelled":0},
          ["account","debit","credit","posting_date","party_type","party","against_voucher_type","against_voucher"])
    for r in gl:
        d,c=money(r.debit),money(r.credit)
        need(same(r.posting_date,day) and min(d,c)>=0 and bool(d)!=bool(c))
        if r.account==ar:
            need(d>0 and r.party_type=="Customer" and r.party==original_invoice.customer
                 and r.against_voucher_type=="Sales Invoice" and r.against_voucher==credit_name)
        else:need(r.account==source["cash_account"] and c>0)
        net[r.account]+=d-c
    need(dict(net)=={ar:total,source["cash_account"]:-total}
         and not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Payment Entry","voucher_no":payment.name,"is_cancelled":0}))
    return dict(credit=credit_name,refund_entry=payment.name,refund_txn=cashrows[0].name,reversal=reversed_rows[0].name,
                folio_refund=pay[0].name,amount=format(total,".2f"))
