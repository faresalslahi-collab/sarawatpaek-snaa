"""Candidate native whole-cart cancellation for a current-day unpaid invoice.

Internal only: no RPC until reviewed and proven on isolated Final. An outlet
cashier requests; an independently configured native System Manager approves
then executes with their cashier PIN. Whole same-day unpaid cancellation and
single-receipt full cash returns only; no historical or partial credit.
"""
from hashlib import sha256
import json

import frappe

from kamra.sarawat_posnext_room_release_policy import (
    FINAL,OFFICIAL,PROPERTY,COMPANY,TICKET,need,string,
)
from kamra.sarawat_posnext_room_release_proof import money, prove
from kamra.sarawat_posnext_room_release_cart import _fingerprint, _existing
from kamra.sarawat_posnext_room_release_scope import resolve_scope
from kamra.sarawat_posnext_room_correction_contract import canonical_digest

DOCTYPE="POSNext Room Cart Correction"
CONFIG="sarawat_posnext_room_correction_v2"
FLAG="sarawat_posnext_room_correction_v2"

def _key(ticket):
    from kamra.pos_interface import _charge_name
    need(isinstance(ticket,str) and TICKET.fullmatch(ticket))
    return _charge_name(PROPERTY,ticket)

def _request_id(key):
    return "PCR-"+sha256((frappe.local.site+"\n"+key).encode()).hexdigest()

def _config():
    cfg=frappe.conf.get(CONFIG)
    need(isinstance(cfg,dict) and set(cfg) in ({"enabled","site","property","company","reviewers"},
                                           {"enabled","site","property","company","reviewers","paid_cash_enabled"})
         and type(cfg["enabled"]) is int and cfg["enabled"]==1 and cfg["site"]==frappe.local.site
         and cfg["site"] in (FINAL,OFFICIAL) and cfg["company"]==COMPANY and cfg["property"]==PROPERTY
         and isinstance(cfg["reviewers"],list) and 0<len(cfg["reviewers"])<=20
         and all(string(u) and u not in ("Administrator","Guest") for u in cfg["reviewers"])
         and len(set(cfg["reviewers"]))==len(cfg["reviewers"]))
    need(all(u.endswith("@example.com") for u in cfg["reviewers"]) if cfg["site"]==FINAL
         else all(not u.endswith("@example.com") for u in cfg["reviewers"]))
    need(frappe.conf.get("kamra_finance_company")==COMPANY and frappe.conf.get("kamra_finance_property")==PROPERTY
         and frappe.conf.get("kamra_native_pos_room_enabled")==1)
    return cfg

def _manager():
    from kamra.authz import restricted_properties, assert_property_access
    cfg=_config()
    actor=frappe.session.user
    need(actor in cfg["reviewers"] and "System Manager" in frappe.get_roles(actor)
         and frappe.db.get_value("User",actor,"enabled")==1 and restricted_properties(actor)=={PROPERTY})
    grants=frappe.get_all("User Permission",filters={"user":actor,"allow":"Property","for_value":PROPERTY,
                      "apply_to_all_doctypes":1},pluck="name",limit_page_length=2)
    need(len(grants)==1)
    assert_property_access(PROPERTY)
    return actor

def _snapshot(ticket,lock=False,operation="unpaid"):
    need(operation in ("unpaid","paid"))
    from kamra.business_date import get_business_date
    from kamra_erpnext_integration.folio_binding import for_folio
    from kamra_erpnext_integration.pos_posting_review import source_key
    key=_key(ticket)
    if lock:
        need(frappe.db.get_value("Company",COMPANY,"name",for_update=True)==COMPANY)
        need(frappe.db.get_value("External POS Charge",key,"name",for_update=True)==key)
    rec=frappe.get_doc("External POS Charge",key)
    q=json.loads(rec.posnext_cart_json);ctx=q["context"]
    need(rec.name==key and rec.ticket_id==ticket and rec.property==PROPERTY and ctx["property"]==PROPERTY
         and ctx["site"]==frappe.local.site and ctx["company"]==COMPANY and ctx["ticket"]==ticket
         and rec.posnext_cart_hash==q["fingerprint"]==_fingerprint(q) and money(rec.amount)==money(q["amount"])
         and rec.folio==ctx["folio"] and rec.reservation==ctx["reservation"] and rec.room==q["room"]
         and rec.posted_by==ctx["user"] and rec.outlet_name==ctx["profile"] and rec.posnext_shift==ctx["shift"])
    if lock:
        need(frappe.db.get_value("Folio",rec.folio,"name",for_update=True)==rec.folio)
    folio=frappe.get_doc("Folio",rec.folio)
    binding=for_folio(folio,persist=False)
    need(binding and folio.status=="Open" and folio.folio_type=="Guest"
         and not folio.get("bill_to_name") and not folio.get("group_booking")
         and (money(folio.balance)>=money(q["amount"]) if operation=="unpaid" else money(folio.balance)==0)
         and ctx["business_date"]==str(get_business_date(PROPERTY))
         and all(r.get("payment_kind") not in ("Advance","Security Deposit") for r in folio.payments))
    proof=prove(folio,key,q,binding,replay=True)
    inv=frappe.get_doc("Sales Invoice",proof["invoice"],for_update=lock)
    need(inv.docstatus==1 and money(inv.grand_total)==money(q["amount"])
         and money(inv.outstanding_amount)==(money(q["amount"]) if operation=="unpaid" else 0))
    need(not frappe.db.exists("Sales Invoice",{"return_against":inv.name,"docstatus":["!=",2]}))
    if operation=="unpaid":
        need(not frappe.db.exists("Payment Entry Reference",{"reference_doctype":"Sales Invoice",
             "reference_name":inv.name,"docstatus":1}))
    row=next(r for r in folio.charges if r.name==proof["charge_row"])
    markers=frappe.get_all("Kamra Posting Record",filters=dict(company=COMPANY,source_property=PROPERTY,
          source_key=source_key(COMPANY,PROPERTY,"folio-charge:"+row.name)),
          fields=["name","status","sales_invoice","review_reason"],limit_page_length=2)
    need(len(markers)==1 and markers[0].status==("Invoiced" if operation=="unpaid" else "Posted") and markers[0].sales_invoice==inv.name
         and markers[0].review_reason==folio.name)
    return key,q,folio,row,inv,markers[0]

def _intent(snapshot,reason,requester,operation="unpaid"):
    key,q,folio,row,inv,_=snapshot
    intent=dict(request_id=_request_id(key),site=frappe.local.site,property=PROPERTY,company=COMPANY,
        ticket=q["context"]["ticket"],folio=folio.name,original_charge=row.name,original_invoice=inv.name,
        original_hash=q["fingerprint"],amount=format(money(q["amount"]),".2f"),reason=reason,requested_by=requester,
        operation=operation)
    if operation=="paid":
        from kamra.sarawat_posnext_room_paid_cash_proof import source_receipt
        intent.update(source_receipt(snapshot))
    return intent

def _match(req,snapshot):
    intent=_intent(snapshot,req.reason,req.requested_by,req.operation)
    need(req.name==intent["request_id"] and req.request_digest==canonical_digest(intent))
    for k,v in intent.items():
        if k in ("amount","refund_amount","source_amount"):need(money(req.get(k))==money(v))
        else:need(req.get(k)==v)
    return intent

def _request(profile,shift,reservation,room,ticket,reason,operation):
    cfg=_config()
    need(operation=="unpaid" or (operation=="paid" and type(cfg.get("paid_cash_enabled")) is int and cfg["paid_cash_enabled"]==1))
    need(isinstance(reason,str) and 3<=len(reason.strip())<=140)
    reason=reason.strip()
    bound=resolve_scope(profile,shift,reservation,room,ticket,lock=True)
    key=_key(ticket)
    rec=frappe.get_doc("External POS Charge",key)
    stored=json.loads(rec.posnext_cart_json)
    items=[{k:r[k] for k in ("item_code","uom","qty")} for r in stored["items"]]
    need(_existing(bound,key,items)==stored)
    snap=_snapshot(ticket,lock=True,operation=operation)
    intent=_intent(snap,reason,frappe.session.user,operation)
    name=intent["request_id"]
    if frappe.db.exists(DOCTYPE,name):
        old=frappe.get_doc(DOCTYPE,name,for_update=True)
        need(old.request_digest==canonical_digest(intent))
        return dict(request_id=name,status=old.status,digest=old.request_digest)
    row=frappe.get_doc(dict(doctype=DOCTYPE,**intent,request_digest=canonical_digest(intent),status="Pending"))
    row.insert(ignore_permissions=True)
    return dict(request_id=row.name,status="Pending",digest=row.request_digest)

def request_unpaid(profile,shift,reservation,room,ticket,reason):
    return _request(profile,shift,reservation,room,ticket,reason,"unpaid")

def request_paid_cash(profile,shift,reservation,room,ticket,reason):
    return _request(profile,shift,reservation,room,ticket,reason,"paid")

def _approve(request_id,digest,operation):
    actor=_manager()
    if operation=="paid":
        cfg=_config()
        need(type(cfg.get("paid_cash_enabled")) is int and cfg["paid_cash_enabled"]==1)
    req=frappe.get_doc(DOCTYPE,request_id,for_update=True)
    need(req.operation==operation and req.status in ("Pending","Approved") and req.requested_by!=actor and req.request_digest==digest)
    snap=_snapshot(req.ticket,lock=True,operation=operation)
    _match(req,snap)
    if req.status=="Approved":
        need(req.approved_by==actor)
    else:
        frappe.db.set_value(DOCTYPE,req.name,dict(status="Approved",approved_by=actor,approved_at=frappe.utils.now()))
    return dict(request_id=req.name,status="Approved",digest=req.request_digest)

def approve_unpaid(request_id,digest):
    return _approve(request_id,digest,"unpaid")

def approve_paid_cash(request_id,digest):
    return _approve(request_id,digest,"paid")

def _payments(doc):
    return [(r.name,str(r.amount),r.get("mode"),r.get("reference"),r.get("payment_kind")) for r in doc.payments]

def _verify_cancel(snapshot,before_balance,before_payments,bins):
    key,q,folio,row,inv,marker=snapshot
    after=frappe.get_doc("Folio",folio.name)
    rows=[r for r in after.charges if r.get("reversal_of")==row.name]
    original=[r for r in after.charges if r.name==row.name]
    need(len(original)==len(rows)==1 and money(original[0].total)==money(q["amount"])
         and money(rows[0].amount)==money(rows[0].total)==-money(q["amount"])
         and money(rows[0].gst_amount)==0 and after.status=="Open"
         and _payments(after)==before_payments and money(after.balance)==before_balance-money(q["amount"]))
    need(frappe.db.get_value("Sales Invoice",inv.name,"docstatus")==2
         and frappe.db.get_value("Kamra Posting Record",marker.name,"status")=="Cancelled"
         and not frappe.db.exists("GL Entry",{"company":COMPANY,"voucher_type":"Sales Invoice","voucher_no":inv.name,"is_cancelled":0})
         and not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Sales Invoice","voucher_no":inv.name,"is_cancelled":0}))
    for (item,warehouse),(before,qty) in bins.items():
        from kamra.sarawat_posnext_room_contract import exact,QTY
        after_qty=exact(frappe.db.get_value("Bin",{"item_code":item,"warehouse":warehouse},"actual_qty") or 0,QTY)
        need(after_qty==before+qty)
    originals=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge",
            "source_name":row.name},pluck="name",limit_page_length=2)
    ledger=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge",
            "source_name":rows[0].name},fields=["ledger","debit","credit","business_date","reversal_of","transaction_code"],limit_page_length=2)
    need(len(originals)==len(ledger)==1 and ledger[0].ledger=="Guest" and money(ledger[0].debit)==0
         and money(ledger[0].credit)==money(q["amount"]) and str(ledger[0].business_date)==q["context"]["business_date"]
         and ledger[0].reversal_of==originals[0] and str(ledger[0].transaction_code)==q["transaction_code"])
    return rows[0].name


def _posted_replay(req):
    from kamra_erpnext_integration.pos_posting_review import source_key
    key=_key(req.ticket)
    rec=frappe.get_doc("External POS Charge",key)
    q=json.loads(rec.posnext_cart_json)
    ctx=q["context"]
    intent={k:req.get(k) for k in ("request_id","site","property","company","ticket","folio","original_charge",
                "original_invoice","original_hash","amount","reason","requested_by","operation")}
    intent["amount"]=format(money(intent["amount"]),".2f")
    need(req.site==frappe.local.site==ctx["site"] and req.property==PROPERTY==ctx["property"]
         and req.company==COMPANY==ctx["company"] and req.name==_request_id(key)==req.request_id
         and req.request_digest==canonical_digest(intent) and req.original_hash==rec.posnext_cart_hash==q["fingerprint"]==_fingerprint(q)
         and req.folio==rec.folio==ctx["folio"] and req.ticket==rec.ticket_id==ctx["ticket"]
         and money(req.amount)==money(q["amount"]) and req.reversal_row and req.posted_at)
    folio=frappe.get_doc("Folio",req.folio)
    originals=[r for r in folio.charges if r.name==req.original_charge and r.get("idempotency_key")==key]
    reversals=[r for r in folio.charges if r.get("reversal_of")==req.original_charge]
    need(len(originals)==len(reversals)==1 and reversals[0].name==req.reversal_row
         and money(originals[0].total)==money(req.amount) and money(reversals[0].total)==-money(req.amount))
    rows=frappe.get_all("Kamra Posting Record",filters={"company":COMPANY,"source_property":PROPERTY,
          "source_key":source_key(COMPANY,PROPERTY,"folio-charge:"+req.original_charge)},
          fields=["name","status","sales_invoice","review_reason"],limit_page_length=2)
    need(len(rows)==1 and rows[0].status=="Cancelled" and rows[0].sales_invoice==req.original_invoice
         and rows[0].review_reason==folio.name and frappe.db.get_value("Sales Invoice",req.original_invoice,"docstatus")==2
         and not frappe.db.exists("GL Entry",{"company":COMPANY,"voucher_type":"Sales Invoice","voucher_no":req.original_invoice,"is_cancelled":0})
         and not frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Sales Invoice","voucher_no":req.original_invoice,"is_cancelled":0}))
    original_ledger=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge",
        "source_name":req.original_charge},pluck="name",limit_page_length=2)
    reversal_ledger=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge",
        "source_name":req.reversal_row},fields=["ledger","debit","credit","business_date","reversal_of","transaction_code"],limit_page_length=2)
    need(len(original_ledger)==len(reversal_ledger)==1 and reversal_ledger[0].reversal_of==original_ledger[0]
         and reversal_ledger[0].ledger=="Guest" and money(reversal_ledger[0].debit)==0
         and money(reversal_ledger[0].credit)==money(req.amount) and str(reversal_ledger[0].business_date)==ctx["business_date"]
         and str(reversal_ledger[0].transaction_code)==q["transaction_code"])
    return dict(request_id=req.name,status="Posted",invoice=req.original_invoice,reversal=req.reversal_row,duplicate=True)


def execute_unpaid(request_id,digest,pin=None):
    """No receipt or refund. Entire unpaid invoice cancellation only."""
    from kamra.sarawat_posnext_room_contract import exact,QTY
    from kamra.authz import require_cashier_pin
    from kamra_erpnext_integration.native_cash import (
        POSNEXT_ROOM_CART_CORRECTION_VERSION, cancel_unpaid_folio_service,
    )
    actor=_manager()
    need(POSNEXT_ROOM_CART_CORRECTION_VERSION==2)
    req=frappe.get_doc(DOCTYPE,request_id,for_update=True)
    need(req.operation=="unpaid" and req.status in ("Approved","Posted") and req.approved_by==actor and req.requested_by!=actor
         and req.approved_at and req.request_digest==digest and frappe.flags.get(FLAG) is None)
    if req.status=="Posted":
        return _posted_replay(req)
    snap=_snapshot(req.ticket,lock=True)
    _match(req,snap)
    key,q,folio,row,inv,_=snap
    require_cashier_pin(PROPERTY,pin)
    before_balance=money(folio.balance);before_payments=_payments(folio)
    bins={}
    for r in q["stock"]:
        filters={"item_code":r["item_code"],"warehouse":r["warehouse"]}
        before=frappe.db.get_value("Bin",filters,"actual_qty",for_update=True)
        need(before is not None)
        bins[(r["item_code"],r["warehouse"])]=(exact(before,QTY),exact(r["qty"],QTY))
    savepoint="sarawat_posnext_unpaid_correction"
    frappe.db.savepoint(savepoint)
    old_mute=frappe.flags.get("kamra_mute_webhooks")
    try:
        frappe.flags[FLAG]=dict(request=req.name,key=key,folio=folio.name,charge=row.name,amount=q["amount"],
                                actor=actor,operation="unpaid")
        frappe.flags.kamra_mute_webhooks=True
        result=cancel_unpaid_folio_service(folio.name,row.name,req.reason,pin=pin)
        need(result.get("status")=="Cancelled" and result.get("sales_invoice")==inv.name)
        reversal=_verify_cancel(snap,before_balance,before_payments,bins)
        frappe.db.set_value(DOCTYPE,req.name,dict(status="Posted",posted_at=frappe.utils.now(),reversal_row=reversal))
        return dict(request_id=req.name,status="Posted",invoice=inv.name,reversal=reversal)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
    finally:
        frappe.flags[FLAG]=None
        frappe.flags.kamra_mute_webhooks=old_mute


def _posted_paid_replay(req):
    """Read-only proof of an already-approved full cash return."""
    from kamra_erpnext_integration.pos_posting_review import source_key
    from kamra.sarawat_posnext_room_paid_cash_proof import source_receipt,prove_paid_return
    key=_key(req.ticket)
    rec=frappe.get_doc("External POS Charge",key);q=json.loads(rec.posnext_cart_json);ctx=q["context"]
    need(req.site==frappe.local.site==ctx["site"] and req.property==PROPERTY==ctx["property"]
         and req.company==COMPANY==ctx["company"] and req.name==_request_id(key)==req.request_id
         and req.original_hash==rec.posnext_cart_hash==q["fingerprint"]==_fingerprint(q)
         and req.folio==rec.folio==ctx["folio"] and req.ticket==rec.ticket_id==ctx["ticket"]
         and money(req.amount)==money(q["amount"]) and req.reversal_row and req.posted_at
         and req.credit_invoice and req.refund_entry and req.refund_txn and req.refund_till and req.folio_refund
         and req.cash_confirmed_by==req.approved_by and req.cash_confirmed_at)
    folio=frappe.get_doc("Folio",req.folio)
    original=[r for r in folio.charges if r.name==req.original_charge and r.get("idempotency_key")==key]
    need(len(original)==1 and money(original[0].total)==money(req.amount))
    markers=frappe.get_all("Kamra Posting Record",filters={"company":COMPANY,"source_property":PROPERTY,
          "source_key":source_key(COMPANY,PROPERTY,"folio-charge:"+req.original_charge)},
          fields=["name","status","sales_invoice","review_reason"],limit_page_length=2)
    need(len(markers)==1 and markers[0].status=="Cancelled" and markers[0].sales_invoice==req.original_invoice
         and markers[0].review_reason==folio.name)
    inv=frappe.get_doc("Sales Invoice",req.original_invoice)
    snap=key,q,folio,original[0],inv,markers[0]
    source=source_receipt(snap,expected_refund=req.folio_refund)
    intent={k:req.get(k) for k in ("request_id","site","property","company","ticket","folio","original_charge",
             "original_invoice","original_hash","amount","reason","requested_by","operation")}
    intent["amount"]=format(money(intent["amount"]),".2f")
    intent.update(source)
    need(req.request_digest==canonical_digest(intent))
    for k,v in source.items():
        if k in ("refund_amount","source_amount"):need(money(req.get(k))==money(v))
        else:need(req.get(k)==v)
    result=prove_paid_return(snap,req.credit_invoice,source,till_id=req.refund_till,expected_txn=req.refund_txn,
                             expected_actor=req.approved_by)
    need(result["refund_entry"]==req.refund_entry and result["refund_txn"]==req.refund_txn
         and result["reversal"]==req.reversal_row and result["folio_refund"]==req.folio_refund)
    return dict(request_id=req.name,status="Posted",invoice=inv.name,duplicate=True,**result)


def execute_paid_cash(request_id,digest,pin=None,cash_handed_back=None):
    """Record a fully paid, whole cart, one original cash receipt refund.

    The independently authorized cashier/manager must confirm the actual
    handover (or deliberately simulate it on isolated Final): never initiate
    a payment or provider transfer through this API.
    """
    from kamra.authz import require_cashier_pin
    from kamra_erpnext_integration.native_cash import (POSNEXT_ROOM_CART_CORRECTION_VERSION,
        POSNEXT_ROOM_CART_PAID_CASH_VERSION,refund_room_charge)
    from kamra.sarawat_posnext_room_paid_cash_proof import (
        source_receipt,current_cash_till,txn_ids,stock_bins,prove_paid_return,
    )
    actor=_manager();cfg=_config()
    need(type(cfg.get("paid_cash_enabled")) is int and cfg["paid_cash_enabled"]==1
         and POSNEXT_ROOM_CART_CORRECTION_VERSION==2 and POSNEXT_ROOM_CART_PAID_CASH_VERSION==1)
    req=frappe.get_doc(DOCTYPE,request_id,for_update=True)
    need(req.operation=="paid" and req.status in ("Approved","Posted") and req.approved_by==actor
         and req.requested_by!=actor and req.approved_at and req.request_digest==digest and frappe.flags.get(FLAG) is None)
    if req.status=="Posted":
        return _posted_paid_replay(req)
    need(type(cash_handed_back) is int and cash_handed_back==1)
    snap=_snapshot(req.ticket,lock=True,operation="paid")
    _match(req,snap)
    key,q,folio,row,inv,_=snap
    source=source_receipt(snap)
    require_cashier_pin(PROPERTY,pin)
    till,before_cash=current_cash_till(PROPERTY,actor,q["context"]["business_date"],source)
    before_payments=_payments(folio);before_txns=txn_ids(folio.name);bins=stock_bins(q)
    savepoint="sarawat_posnext_paid_cash_return"
    frappe.db.savepoint(savepoint);old_mute=frappe.flags.get("kamra_mute_webhooks")
    try:
        frappe.flags[FLAG]=dict(request=req.name,key=key,folio=folio.name,charge=row.name,amount=q["amount"],
                                actor=actor,operation="paid")
        frappe.flags.kamra_mute_webhooks=True
        credit=refund_room_charge(folio.name,row.name,req.reason,pin=pin)
        result=prove_paid_return(snap,credit,source,before_payments=before_payments,before_txns=before_txns,
                                 till_id=till,expected_cash=before_cash,bins=bins,expected_actor=actor)
        frappe.db.set_value(DOCTYPE,req.name,dict(status="Posted",posted_at=frappe.utils.now(),credit_invoice=credit,
            refund_entry=result["refund_entry"],refund_txn=result["refund_txn"],refund_till=till,
            reversal_row=result["reversal"],folio_refund=result["folio_refund"],
            cash_confirmed_by=actor,cash_confirmed_at=frappe.utils.now()))
        return dict(request_id=req.name,status="Posted",invoice=inv.name,**result)
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
    finally:
        frappe.flags[FLAG]=None;frappe.flags.kamra_mute_webhooks=old_mute
