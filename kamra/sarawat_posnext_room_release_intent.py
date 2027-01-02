"""Durable pending cart reference, separate from browser local storage.

Internal only. Prepare commits a pending intent before the UI can send the
native financial request. Receipt recording and Posted state are atomic;
an unresolved intent blocks a second cart until verified acknowledgment.
"""
import json
import frappe

from kamra.sarawat_posnext_room_release_policy import need,string
from kamra.sarawat_posnext_room_release_scope import resolve_scope,_resolve_profile
from kamra.sarawat_posnext_room_release_cart import _quote,_post,_existing,_canonical,_request
from kamra.sarawat_posnext_room_contract import clean_request
from kamra.sarawat_posnext_room_release_proof import money,prove

DOCTYPE="POSNext Room Cart Intent"
UNRESOLVED=("Pending","Posted")

def _pending(user,property):
    return frappe.get_all(DOCTYPE,filters={"operator":user,"property":property,"status":["in",list(UNRESOLVED)]},
                          pluck="name",limit_page_length=2)

def _fields(bound,q,items):
    s=bound.policy;ctx=bound.context
    return dict(ticket=ctx["ticket"],site=s.site,property=s.property,company=s.company,operator=s.user,
        profile=s.profile,shift=ctx["shift"],reservation=ctx["reservation"],room=bound.reservation.room,
        folio=ctx["folio"],fingerprint=q["fingerprint"],items_json=_canonical(clean_request(_request(items))),
        amount=format(money(q["amount"]),".2f"),business_date=ctx["business_date"])

def _match(intent,fields):
    need(intent.name==fields["ticket"])
    for k,v in fields.items():
        if k=="amount":need(money(intent.get(k))==money(v))
        elif k=="business_date":need(str(intent.get(k))==str(v))
        else:need(intent.get(k)==v)
    return intent

def prepare(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    bound=resolve_scope(profile,shift,reservation,room,ticket,lock=True)
    q=_quote(bound,items)
    need(q["fingerprint"]==confirmed_fingerprint)
    fields=_fields(bound,q,items)
    pending=_pending(bound.policy.user,bound.policy.property)
    need(not pending or pending==[ticket])
    if frappe.db.exists(DOCTYPE,ticket):
        intent=frappe.get_doc(DOCTYPE,ticket,for_update=True)
        _match(intent,fields)
        need(intent.status in UNRESOLVED)
        return dict(ticket=ticket,status=intent.status)
    intent=frappe.get_doc(dict(doctype=DOCTYPE,**fields,status="Pending"))
    intent.insert(ignore_permissions=True)
    return dict(ticket=ticket,status="Pending")

def post_confirmed(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    from kamra.pos_interface import _charge_name
    bound=resolve_scope(profile,shift,reservation,room,ticket,lock=True)
    need(_pending(bound.policy.user,bound.policy.property)==[ticket])
    intent=frappe.get_doc(DOCTYPE,ticket,for_update=True)
    old=_existing(bound,_charge_name(bound.policy.property,ticket),items)
    q=old or _quote(bound,items)
    _match(intent,_fields(bound,q,items))
    need(intent.status in UNRESOLVED and intent.fingerprint==confirmed_fingerprint)
    if intent.status=="Posted":
        need(old and intent.invoice and intent.receipt_json)
        result=prove(bound.folio,_charge_name(bound.policy.property,ticket),old,bound.binding,replay=True)
        need(result["invoice"]==intent.invoice)
        return result
    savepoint="sarawat_room_intent_post"
    frappe.db.savepoint(savepoint)
    try:
        result=_post(profile,shift,reservation,room,ticket,items,confirmed_fingerprint)
        need(result["invoice"] and result["fingerprint"]==intent.fingerprint and result["ticket_id"]==ticket)
        frappe.db.set_value(DOCTYPE,ticket,dict(status="Posted",invoice=result["invoice"],receipt_json=_canonical(result)))
        return result
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise

def pending_for_operator(profile,shift):
    # This checks an explicit current profile/shift first. No arbitrary user's
    # intents can be queried. A different original shift is shown as recovery,
    # not as permission to post through the new shift.
    s,_,_,_,_=_resolve_profile(profile,shift,"POSNEXT-ROOM-CAPABILITY")
    names=_pending(s.user,s.property)
    need(len(names)<=1)
    if not names:return None
    row=frappe.get_doc(DOCTYPE,names[0])
    need(row.site==s.site and row.company==s.company and row.property==s.property and row.operator==s.user)
    same_shift=row.shift==shift and row.profile==profile
    return dict(ticket=row.ticket,status=row.status,profile=row.profile,shift=row.shift,room=row.room,
                reservation=row.reservation,folio=row.folio,amount=format(money(row.amount),".2f"),
                fingerprint=row.fingerprint,items=json.loads(row.items_json),invoice=row.invoice,
                recovery_required=not same_shift)

def acknowledge(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    from kamra.pos_interface import _charge_name
    bound=resolve_scope(profile,shift,reservation,room,ticket,lock=True)
    intent=frappe.get_doc(DOCTYPE,ticket,for_update=True)
    old=_existing(bound,_charge_name(bound.policy.property,ticket),items)
    need(old and intent.status in ("Posted","Acknowledged"))
    _match(intent,_fields(bound,old,items))
    need(intent.fingerprint==confirmed_fingerprint)
    result=prove(bound.folio,_charge_name(bound.policy.property,ticket),old,bound.binding,replay=True)
    need(result["invoice"]==intent.invoice)
    if intent.status=="Posted":
        frappe.db.set_value(DOCTYPE,ticket,dict(status="Acknowledged",acknowledged_by=bound.policy.user,acknowledged_at=frappe.utils.now()))
    return dict(ticket=ticket,invoice=intent.invoice,status="Acknowledged")
