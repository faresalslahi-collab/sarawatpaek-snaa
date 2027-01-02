"""Protect new immutable cart rows until dedicated correction flow is proven.

Protection persists after disabling release config. Normal collection and
close remain possible. Only a durable independently approved current-day
unpaid full cancellation or whole one-receipt cash return may introduce its exact native reversal; all
other correction/move paths remain blocked.
"""
import frappe

from kamra.sarawat_posnext_room_release_policy import FINAL, OFFICIAL, PROPERTY, TICKET

FLAG="sarawat_posnext_room_cart_release_v2"
CORRECTION_FLAG="sarawat_posnext_room_correction_v2"

def protected_key(row):
    key=row.get("idempotency_key")
    if not isinstance(key,str) or not key.startswith("EPC-"):
        return None
    rec=frappe.db.get_value("External POS Charge",key,["ticket_id","posnext_cart_hash"],as_dict=True)
    if rec and rec.ticket_id and TICKET.fullmatch(rec.ticket_id):
        return key
    return None

def _fail():
    frappe.throw("تصحيح أو نقل سلة POSNext يحتاج مسار المرتجع المرتبط بالفاتورة والمخزون المعتمد.",
                 frappe.PermissionError)


def require_native_correction(folio,row,operation):
    """Called by the native reversal entry point before it touches any ledger."""
    key=protected_key(row)
    if not key:
        return False
    state=frappe.flags.get(CORRECTION_FLAG)
    if (operation not in ("unpaid","paid") or not isinstance(state,dict)
            or state.get("operation")!=operation or state.get("key")!=key
            or state.get("folio")!=folio.name or state.get("charge")!=row.name
            or state.get("actor")!=frappe.session.user):
        _fail()
    req=frappe.get_doc("POSNext Room Cart Correction",state.get("request"))
    if (req.status!="Approved" or req.operation!=operation or req.approved_by!=frappe.session.user or req.requested_by==req.approved_by
            or not req.approved_at or req.site!=frappe.local.site or req.property!=folio.property
            or req.folio!=folio.name or req.original_charge!=row.name
            or round(float(req.amount),2)!=round(float(row.amount),2)
            or round(float(state.get("amount")),2)!=round(float(row.amount),2)):
        _fail()
    if operation=="paid" and (not req.receipt or not req.cash_account or not req.folio_payment
                              or round(float(req.refund_amount or 0),2)!=round(float(row.amount),2)):
        _fail()
    return True


def _signature(row):
    # Identity & accounting values, not housekeeping metadata or row order.
    return tuple(str(row.get(k) or "") for k in ("name","idempotency_key","reservation","charge_type",
            "transaction_code","description","source_pos_order","posting_date","stay_date","is_alcohol",
            "reversal_of","corrects_row","levy_link","gl_code","allowance_serial"))+tuple(
        round(float(row.get(k) or 0),6) for k in ("qty","rate","amount","total","gst_rate","gst_amount",
                                                  "reception_discount_amount","auto_posted"))

def _eligible(doc):
    return frappe.local.site in (FINAL,OFFICIAL) and doc.property==PROPERTY

def guard_folio(doc):
    if getattr(frappe.local,"site",None) not in (FINAL,OFFICIAL):
        return
    old=doc.get_doc_before_save()
    if not _eligible(doc) and (not old or not _eligible(old)):
        # An old source property can't disappear via a changed property field.
        return
    old_rows={r.name:r for r in (old.charges if old else []) if protected_key(r)}
    current={r.name:r for r in doc.charges}
    linked=[(row,protected_key(row)) for row in doc.charges]
    linked=[(row,key) for row,key in linked if key]
    if len({key for _,key in linked})!=len(linked) or len({row.name for row,_ in linked})!=len(linked):
        _fail()
    if old_rows:
        if any(doc.get(k)!=old.get(k) for k in ("property","reservation","guest","folio_type",
                "billed_company","bill_to_name","group_booking")) or (old.status=="Closed" and doc.status!="Closed"):
            _fail()
        for name,row in old_rows.items():
            if name not in current or _signature(current[name])!=_signature(row):
                _fail()
        # Preserve all already-committed reversal rows as well. Only one
        # new, exact, full unpaid reversal may ever enter via the native engine.
        for name,original in old_rows.items():
            previous=[r for r in old.charges if r.get("reversal_of")==name or r.get("corrects_row")==name]
            incoming=[r for r in doc.charges if r.get("reversal_of")==name or r.get("corrects_row")==name]
            for prior in previous:
                if prior.name not in current or _signature(current[prior.name])!=_signature(prior):
                    _fail()
            new=[r for r in incoming if r.name not in {z.name for z in previous}]
            if new:
                state=frappe.flags.get(CORRECTION_FLAG)
                operation=state.get("operation") if isinstance(state,dict) else None
                if (previous or len(new)!=1 or frappe.flags.get("sarawat_room_void")!=(doc.name,name)
                        or not require_native_correction(doc,original,operation)):
                    _fail()
                rev=new[0]
                if (rev.get("reversal_of")!=name or rev.get("corrects_row")
                        or rev.charge_type!=original.charge_type or rev.transaction_code!=original.transaction_code
                        or rev.get("reservation")!=original.get("reservation")
                        or round(float(rev.amount),2)!=-round(float(original.amount),2)
                        or round(float(rev.total),2)!=-round(float(original.total),2)
                        or float(rev.get("gst_amount") or 0)!=0):
                    _fail()
    for row,key in linked:
        if row.name not in old_rows:
            state=frappe.flags.get(FLAG)
            # Actual native writer establishes this flag before the append.
            if not isinstance(state,dict) or state.get("key")!=key:
                _fail()

def guard_delete(doc):
    if _eligible(doc) and any(protected_key(r) for r in doc.charges):
        _fail()
