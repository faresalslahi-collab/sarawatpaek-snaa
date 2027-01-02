"""Proof-before-commit and read-only replay for the new release ticket path.

This module deliberately refuses unproven settlement/reversal paths. A
failure can never authorize posting the same immutable ticket again.
"""
from collections import Counter
from decimal import Decimal

import frappe

from kamra.sarawat_posnext_room_contract import CENT, QTY, exact
from kamra.sarawat_posnext_room_release_policy import need, ScopeError

def money(value):
    return exact(value or 0,CENT)

def same(a,b):
    return str(a or "")==str(b or "")

def leaf_account(company, code, root, account_type=None):
    names=frappe.get_all("Account",filters=dict(company=company,account_number=code,root_type=root,
         disabled=0,is_group=0,account_currency="YER"),pluck="name",limit_page_length=2)
    need(len(names)==1)
    if account_type:
        need(frappe.db.get_value("Account",names[0],"account_type")==account_type)
    return names[0]

def _rows(dt, filters, fields, maximum=200):
    rows=frappe.get_all(dt,filters=filters,fields=fields,limit_page_length=maximum+1)
    need(len(rows)<=maximum)
    return rows

def receipt_proof(folio,invoice,total,outstanding,company,property):
    """Prove native cash or independently approved transfer allocation.

    Advances, prior-shift exceptions and corrections need separate proof.
    A retry without complete evidence never creates a fresh charge.
    Nothing here creates or changes a Payment Entry.
    """
    from kamra_erpnext_integration.pos_posting_review import source_key
    links=_rows("Payment Entry Reference",dict(reference_doctype="Sales Invoice",
        reference_name=invoice.name,parenttype="Payment Entry",parentfield="references",docstatus=1),
        ["parent","allocated_amount"])
    need(links and len({r.parent for r in links})==len(links))
    allocated=Decimal(0)
    for link in links:
        applied=money(link.allocated_amount)
        pe=frappe.get_doc("Payment Entry",link.parent)
        need(applied>0 and pe.docstatus==1 and pe.company==company and pe.payment_type=="Receive"
             and pe.party_type=="Customer" and pe.party==invoice.customer and pe.paid_from==invoice.debit_to
             and money(pe.paid_amount)==money(pe.received_amount)>0 and money(pe.unallocated_amount)==0
             and money(pe.difference_amount)==0)
        refs=list(pe.references)
        need(refs and len({(r.reference_doctype,r.reference_name) for r in refs})==len(refs)
             and all(r.reference_doctype=="Sales Invoice" and money(r.allocated_amount)>0 for r in refs)
             and sum(money(r.allocated_amount) for r in refs)==money(pe.paid_amount))
        selected=[r for r in refs if r.reference_name==invoice.name]
        need(len(selected)==1 and money(selected[0].allocated_amount)==applied)
        marks=_rows("Kamra Posting Record",dict(company=company,source_property=property,payment_entry=pe.name,
                    status="Posted"),["source_key","review_reason","transfer_key"],2)
        need(len(marks)==1 and (marks[0].review_reason or "").startswith("Folio receipt: "))
        txn=frappe.get_doc("Cashier Transaction",marks[0].review_reason.removeprefix("Folio receipt: "))
        till=frappe.get_doc("Cashier Session",txn.session)
        settings=frappe.conf.get("kamra_native_room_receipt_accounts") or {}
        need(marks[0].source_key==source_key(company,property,"folio-receipt:"+txn.name)
             and txn.folio==folio.name and txn.property==property and txn.kind=="Payment"
             and txn.mode in ("Cash","Bank Transfer") and not txn.get("pos_order") and not txn.get("outlet")
             and money(txn.amount)==money(pe.paid_amount) and same(txn.business_date,pe.posting_date)
             and till.property==property and till.user==txn.posted_by and not till.get("outlet"))
        if txn.mode=="Cash":
            need(not marks[0].transfer_key and (settings.get("cashiers") or {}).get(till.cashier)==pe.paid_to)
            account_type="Cash"
        else:
            # Approved receipt() rejects already-used keys by design; here
            # verify the immutable evidence without invoking any writer/reviewer.
            need(marks[0].transfer_key and txn.reference and pe.reference_no==txn.reference)
            from kamra_erpnext_integration.uat_transfer_review import _reference_key
            reviews=_rows("Kamra Transfer Review",{"reference_key":marks[0].transfer_key},
                ["source_folio","source_reservation","room_payment_kind","property","collector","provider","reference",
                 "reference_key","amount","currency","status","reviewer","reviewed_at","decision_reason"],2)
            need(len(reviews)==1)
            r=reviews[0]; codes={"KURAIMI":"1120","ONE_CASH":"1121","JIB":"1122"}
            need(r.provider in codes and r.reference_key==_reference_key(company,r.provider,txn.reference)
                 and r.source_folio==folio.name and r.source_reservation==folio.reservation
                 and r.room_payment_kind=="Payment" and r.property==property and r.collector==txn.posted_by
                 and r.reviewer and r.reviewer!=r.collector and r.reviewed_at and r.decision_reason
                 and r.status=="Approved" and r.currency=="YER" and r.reference==txn.reference
                 and money(r.amount)==money(pe.paid_amount) and (settings.get("providers") or {}).get(r.provider)==pe.paid_to
                 and pe.paid_to==leaf_account(company,codes[r.provider],"Asset","Bank"))
            account_type="Bank"
        acct=frappe.get_doc("Account",pe.paid_to)
        need(acct.company==company and acct.account_type==account_type and acct.root_type=="Asset"
             and acct.account_currency=="YER" and not acct.disabled and not acct.is_group)
        # All invoice allocations must originate from this same folio, not just our row.
        for ref in refs:
            inv=frappe.get_doc("Sales Invoice",ref.reference_name)
            rowmarks=_rows("Kamra Posting Record",dict(company=company,source_property=property,
                sales_invoice=inv.name,status=["in",["Invoiced","Posted"]]),["review_reason","source_key","payment_entry"],2)
            need(inv.docstatus==1 and inv.company==company and inv.customer==invoice.customer
                 and inv.debit_to==invoice.debit_to and len(rowmarks)==1 and rowmarks[0].review_reason==folio.name
                 and not rowmarks[0].payment_entry)
        gl=_rows("GL Entry",dict(company=company,voucher_type="Payment Entry",voucher_no=pe.name,is_cancelled=0),
                ["account","debit","credit","posting_date","party_type","party","against_voucher_type","against_voucher"])
        dr=Decimal(0); credits=Counter()
        for row in gl:
            d,c=money(row.debit),money(row.credit)
            need(same(row.posting_date,pe.posting_date) and min(d,c)>=0 and bool(d)!=bool(c))
            if row.account==pe.paid_to and d:
                dr+=d
            elif row.account==invoice.debit_to and c:
                need(row.party_type=="Customer" and row.party==invoice.customer
                     and row.against_voucher_type=="Sales Invoice")
                credits[row.against_voucher]+=c
            else:raise ScopeError("Receipt ledger has unapproved accounts.")
        need(dr==money(pe.paid_amount) and credits==Counter({r.reference_name:money(r.allocated_amount) for r in refs}))
        need(not frappe.db.exists("Stock Ledger Entry",dict(voucher_type="Payment Entry",voucher_no=pe.name,is_cancelled=0)))
        allocated+=applied
    need(allocated==total-outstanding)


def prove(folio,key,q,binding,*,replay=False):
    """Require exact folio, stock, invoice, GL and immutable receipt evidence."""
    from kamra_erpnext_integration.pos_posting_review import source_key
    ctx=q["context"];company=ctx["company"];property=ctx["property"]
    need(folio.name==ctx["folio"] and folio.reservation==ctx["reservation"] and folio.property==property
         and folio.guest==q["guest"] and binding.get("company")==company
         and binding.get("property")==property and binding.get("customer")==q["customer"])
    charges=[r for r in folio.charges if r.get("idempotency_key")==key]
    need(len(charges)==1)
    row=charges[0]; total=money(q["amount"])
    need(not row.get("reversal_of") and not row.get("corrects_row") and not row.get("source_pos_order")
         and not any(c.get("reversal_of")==row.name or c.get("corrects_row")==row.name for c in folio.charges)
         and row.get("reservation")==ctx["reservation"] and row.charge_type==q["charge_type"]
         and str(row.transaction_code)==q["transaction_code"] and same(row.posting_date,ctx["business_date"])
         and money(row.amount)==money(row.total)==total and money(row.gst_amount)==0)
    entries=_rows("Folio Ledger Entry",dict(folio=folio.name,source_doctype="Folio Charge",source_name=row.name),
                  ["debit","credit","ledger","transaction_code","business_date"],2)
    need(len(entries)==1 and entries[0].ledger=="Guest" and money(entries[0].debit)==total
         and money(entries[0].credit)==0 and str(entries[0].transaction_code)==q["transaction_code"]
         and same(entries[0].business_date,ctx["business_date"]))
    marks=_rows("Kamra Posting Record",dict(company=company,source_property=property,
              source_key=source_key(company,property,"folio-charge:"+row.name)),
              ["name","sales_invoice","status","payment_entry","review_reason"],2)
    need(len(marks)==1 and marks[0].status in (("Invoiced","Posted") if replay else ("Invoiced",))
         and marks[0].sales_invoice and not marks[0].payment_entry and marks[0].review_reason==folio.name)
    inv=frappe.get_doc("Sales Invoice",marks[0].sales_invoice)
    ar=leaf_account(company,"1310","Asset","Receivable")
    revenue=leaf_account(company,q["account_code"],"Income")
    need(revenue==q["income_account"] and ar==inv.debit_to)
    need(frappe.get_all("Sales Invoice",filters=dict(company=company,remarks="Kamra folio charge: "+row.name,
         docstatus=1),pluck="name",limit_page_length=2)==[inv.name])
    need(inv.docstatus==1 and inv.company==company and inv.customer==q["customer"] and inv.currency=="YER"
         and not inv.is_pos and not inv.is_return and bool(inv.update_stock)==bool(q["stock"])
         and not inv.get("payments") and not inv.get("posa_pos_opening_shift")
         and money(inv.grand_total)==total and money(inv.net_total)==total and money(inv.total_taxes_and_charges)==0
         and money(inv.discount_amount)==0 and same(inv.posting_date,ctx["business_date"]))
    outstanding=money(inv.outstanding_amount)
    need(0<=outstanding<=total and (marks[0].status=="Posted")== (outstanding==0))
    if outstanding!=total:
        need(replay)
        receipt_proof(folio,inv,total,outstanding,company,property)
    wanted=Counter((r["item_code"],r["uom"],exact(r["qty"],QTY),exact(r["conversion_factor"],QTY),money(r["rate"]),
                    money(r["amount"]),r["warehouse"] if r["stock"] else None) for r in q["items"])
    # ERPNext can fill a default warehouse on a nonstock row. It is irrelevant
    # only if this exact row has no stock ledger and its intended item is service.
    stocked={(r["item_code"],r["uom"]) for r in q["items"] if r["stock"]}
    actual=Counter((r.item_code,r.uom,exact(r.qty,QTY),exact(r.conversion_factor,QTY),money(r.rate),money(r.amount),
                    r.warehouse if (r.item_code,r.uom) in stocked else None) for r in inv.items)
    need(wanted==actual and all(r.income_account==revenue and r.cost_center==q["cost_center"] for r in inv.items))
    stock=_rows("Stock Ledger Entry",dict(voucher_type="Sales Invoice",voucher_no=inv.name,is_cancelled=0),
        ["item_code","warehouse","actual_qty","stock_value_difference","posting_date","qty_after_transaction"])
    quantities=Counter();cost=Decimal(0)
    for entry in stock:
        qty=exact(entry.actual_qty,QTY); val=money(entry.stock_value_difference)
        need(qty<0 and val<0 and exact(entry.qty_after_transaction,QTY)>=0 and same(entry.posting_date,ctx["business_date"]))
        quantities[(entry.item_code,entry.warehouse)]-=qty;cost-=val
    need(quantities==Counter({(r["item_code"],r["warehouse"]):exact(r["qty"],QTY) for r in q["stock"]})
         and bool(cost)==bool(q["stock"]))
    expected={ar:total,revenue:-total}
    if q["stock"]:
        cogs=leaf_account(company,"5111","Expense")
        asset=leaf_account(company,"1410","Asset")
        expected.update({cogs:cost,asset:-cost})
        need(all(exact(frappe.db.get_value("Bin",dict(item_code=item,warehouse=wh),"actual_qty") or 0,QTY)>=0
                 for item,wh in quantities))
    else:cogs=asset=None
    gl=_rows("GL Entry",dict(company=company,voucher_type="Sales Invoice",voucher_no=inv.name,is_cancelled=0),
        ["account","debit","credit","cost_center","party_type","party","against_voucher_type","against_voucher","posting_date"])
    net=Counter()
    for entry in gl:
        need(entry.account in expected and same(entry.posting_date,ctx["business_date"]))
        if entry.account in (revenue,cogs):
            need(entry.cost_center==q["cost_center"])
        if entry.account==ar:
            need(entry.party_type=="Customer" and entry.party==q["customer"] and entry.against_voucher_type=="Sales Invoice"
                 and entry.against_voucher==inv.name and entry.cost_center in (None,"",q["cost_center"]))
        d,c=money(entry.debit),money(entry.credit)
        need(min(d,c)>=0 and bool(d)!=bool(c) and (bool(d)==(expected[entry.account]>0)))
        net[entry.account]+=d-c
    need(dict(net)==expected)
    return dict(invoice=inv.name,folio=folio.name,reservation=ctx["reservation"],amount=q["amount"],
                folio_balance=str(folio.balance),business_date=ctx["business_date"],ticket_id=ctx["ticket"],
                fingerprint=q["fingerprint"],stock_cost=str(cost),charge_row=row.name,duplicate=replay)
