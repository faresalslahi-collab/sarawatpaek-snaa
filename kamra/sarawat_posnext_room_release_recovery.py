"""Manager-only recovery of durable intents; no financial writes or reposts."""
import json
import frappe
from kamra.sarawat_posnext_room_release_policy import PROPERTY, COMPANY, TICKET, need
from kamra.sarawat_posnext_room_release_intent import DOCTYPE, _pending
from kamra.sarawat_posnext_room_release_cart import _fingerprint
from kamra.sarawat_posnext_room_contract import clean_request
from kamra.sarawat_posnext_room_release_proof import money, prove
from kamra.sarawat_posnext_room_release_correction import (
    _manager, _key, _request_id, _posted_replay, _posted_paid_replay,
    DOCTYPE as CORRECTION,
)

def _locked(ticket):
    actor=_manager()
    need(isinstance(ticket,str) and TICKET.fullmatch(ticket))
    # Match the normal posting lock order: property, company, then intent.
    need(frappe.db.get_value("Property",PROPERTY,"name",for_update=True)==PROPERTY)
    need(frappe.db.get_value("Company",COMPANY,"name",for_update=True)==COMPANY)
    row=frappe.get_doc(DOCTYPE,ticket,for_update=True)
    need(row.name==row.ticket==ticket and row.site==frappe.local.site
         and row.property==PROPERTY and row.company==COMPANY and row.operator!=actor
         and row.status in ("Pending","Posted","Acknowledged","Abandoned"))
    if row.status in ("Pending","Posted"):
        need(_pending(row.operator,PROPERTY)==[ticket])
    return actor,row

def _no_post(row,key):
    need(not row.invoice and not row.receipt_json
         and not frappe.db.exists("External POS Charge",key)
         and not frappe.db.exists("External POS Charge",{"ticket_id":row.ticket})
         and not frappe.db.exists("Folio Charge",{"idempotency_key":key})
         and not frappe.db.exists("Folio Charge",{"description":["like","%"+row.ticket+"%"]})
         and not frappe.db.exists("Folio Ledger Entry",{"description":["like","%"+row.ticket+"%"]})
         and not frappe.db.exists(CORRECTION,_request_id(key)))

def _posted_proof(row,key):
    from kamra_erpnext_integration.folio_binding import for_folio
    rec=frappe.get_doc("External POS Charge",key)
    q=json.loads(rec.posnext_cart_json);ctx=q["context"]
    expected=dict(site=row.site,property=row.property,company=row.company,user=row.operator,
        profile=row.profile,shift=row.shift,reservation=row.reservation,folio=row.folio,
        business_date=str(row.business_date),ticket=row.ticket)
    need(ctx==expected and rec.name==key and rec.ticket_id==row.ticket
         and rec.property==row.property and rec.reservation==row.reservation and rec.folio==row.folio
         and rec.room==row.room==q["room"] and rec.posted_by==row.operator
         and rec.outlet_name==row.profile and rec.posnext_shift==row.shift
         and rec.charge_type==q["charge_type"] and not rec.is_alcohol
         and money(rec.amount)==money(row.amount)==money(q["amount"])
         and rec.posnext_cart_hash==row.fingerprint==q["fingerprint"]==_fingerprint(q)
         and clean_request(json.loads(row.items_json))==clean_request(
             [{k:r[k] for k in ("item_code","uom","qty")} for r in q["items"]]))
    need(frappe.db.get_value("Folio",row.folio,"name",for_update=True)==row.folio)
    folio=frappe.get_doc("Folio",row.folio)
    need(folio.property==row.property and folio.reservation==row.reservation and folio.guest==q["guest"])
    binding=for_folio(folio,persist=False)
    need(binding and binding.get("property")==row.property and binding.get("company")==row.company
         and binding.get("customer")==q["customer"])
    receipt=json.loads(row.receipt_json)
    need(receipt["invoice"]==row.invoice and receipt["fingerprint"]==row.fingerprint
         and receipt["ticket_id"]==row.ticket and receipt["folio"]==row.folio
         and receipt["reservation"]==row.reservation and receipt["business_date"]==str(row.business_date)
         and money(receipt["amount"])==money(row.amount))
    correction_id=_request_id(key)
    corrected=False
    if frappe.db.exists(CORRECTION,correction_id):
        correction=frappe.get_doc(CORRECTION,correction_id)
        if correction.status=="Posted":
            need(correction.original_invoice==row.invoice and correction.original_charge==receipt["charge_row"]
                 and correction.original_hash==row.fingerprint and correction.operation in ("unpaid","paid"))
            result=(_posted_replay(correction) if correction.operation=="unpaid" else _posted_paid_replay(correction))
            corrected=True
    if not corrected:
        result=prove(folio,key,q,binding,replay=True)
        need(result["charge_row"]==receipt["charge_row"])
    need(result["invoice"]==row.invoice)
    return dict(invoice=row.invoice,corrected=corrected)

def recover(ticket,reason,action):
    """Explicit manager decision, audited; never assumes absence from an error."""
    need(action in ("abandon","acknowledge") and isinstance(reason,str)
         and 3<=len(reason.strip())<=140)
    reason=reason.strip()
    actor,row=_locked(ticket);key=_key(ticket)
    if action=="abandon":
        need(row.status in ("Pending","Abandoned"))
        _no_post(row,key)
        if row.status=="Abandoned":
            need(row.abandoned_by==actor and row.abandoned_reason==reason)
        else:
            frappe.db.set_value(DOCTYPE,row.name,dict(status="Abandoned",
                abandoned_by=actor,abandoned_reason=reason,abandoned_at=frappe.utils.now()))
        return dict(ticket=ticket,status="Abandoned")
    need(row.status in ("Posted","Acknowledged") and row.invoice and row.receipt_json)
    proof=_posted_proof(row,key)
    if row.status=="Acknowledged":
        need(row.acknowledged_by==actor and row.acknowledgment_reason==reason)
    else:
        frappe.db.set_value(DOCTYPE,row.name,dict(status="Acknowledged",acknowledged_by=actor,
            acknowledged_at=frappe.utils.now(),acknowledgment_reason=reason))
    return dict(ticket=ticket,status="Acknowledged",**proof)

def inspect(ticket):
    """Manager sees only the named, independently scoped recovery record."""
    actor,row=_locked(ticket);key=_key(ticket)
    result=dict(ticket=ticket,status=row.status,operator=row.operator,profile=row.profile,
        shift=row.shift,amount=format(money(row.amount),".2f"),business_date=str(row.business_date))
    if row.status in ("Pending","Abandoned"):
        _no_post(row,key)
        result["can_abandon"]=row.status=="Pending"
    else:
        result.update(_posted_proof(row,key))
        result["can_acknowledge"]=row.status=="Posted"
    return result
