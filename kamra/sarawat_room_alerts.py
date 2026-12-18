"""Official front desk inbox. Approval and posting stay in their original services."""
import hashlib
import secrets

import frappe

from kamra.authz import require_perm
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def _access(property):
    if frappe.local.site != OFFICIAL or property != PROPERTY:
        frappe.throw("الموقع أو الفندق غير مطابق.", frappe.PermissionError)
    from kamra_erpnext_integration.live_room_transfer import _access as review_access
    actor, prop, cfg, mode = review_access()
    if prop != property:
        frappe.throw("الفندق غير مطابق.", frappe.PermissionError)
    return actor, cfg["company"], mode


def _preview_key(actor, mode):
    # Only the designated reviewer can rehearse both views on their own account.
    digest = hashlib.sha256(actor.encode()).hexdigest()
    if mode == "reviewer" and digest == "34028b70af184c5a799b77f33680c768e8e30f15e02de12a54192211c1f94c45":
        return "kamra:jib-alert-preview:" + digest
    return None


@frappe.whitelist(methods=["POST"])
def jib_preview(property: str, action: str, token: str = ""):
    """Ephemeral notification only. No transfer, guest, financial amount or approval record."""
    actor, _, mode = _access(property)
    key = _preview_key(actor, mode)
    if not key:
        frappe.throw("الاختبار غير متاح لهذا الحساب.", frappe.PermissionError)
    current = frappe.cache.get_value(key)
    if action == "start" and not current:
        state = {"token": secrets.token_hex(12), "stage": "pending"}
    elif current and token == current["token"]:
        if action == "end":
            frappe.cache.delete_value(key)
            return {"ok": True}
        if action != "approve" or current["stage"] != "pending":
            frappe.throw("حالة الاختبار غير صالحة.")
        state = {"token": token, "stage": "approved"}
    else:
        frappe.throw("تغيرت حالة الاختبار. حدّث القائمة.")
    frappe.cache.set_value(key, state, expires_in_sec=600)
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def inbox(property: str):
    try:
        actor, company, mode = _access(property)
    except frappe.PermissionError:
        return {"mode": "none", "rows": []}
    # Keep every actionable item ahead of the recent history, even on busy days.
    rows = frappe.db.sql("""
        SELECT r.name, r.source_reservation, r.source_folio, r.provider, r.reference,
               r.amount, r.currency, r.collector,
               CASE WHEN p.name IS NULL THEN r.status
                    WHEN p.status='Posted' AND p.payment_entry <> ''
                         AND p.source_property=r.property AND p.company=%(company)s
                    THEN 'Posted' ELSE 'Blocked' END AS status
        FROM `tabKamra Transfer Review` r
        LEFT JOIN `tabKamra Posting Record` p ON p.transfer_key=r.reference_key
        WHERE r.property=%(property)s AND r.room_payment_kind='Payment'
          AND r.source_reservation <> ''
          AND ((%(mode)s='reviewer' AND r.collector<>%(actor)s
                AND r.status='Pending' AND p.name IS NULL)
               OR (%(mode)s='collector' AND r.collector=%(actor)s))
        ORDER BY (r.status IN ('Approved','Pending') AND p.name IS NULL) DESC,
                 r.modified DESC, r.name DESC
    """, dict(property=property, actor=actor, company=company, mode=mode), as_dict=True)
    active = [r for r in rows if r.status in ("Pending", "Approved")]
    history = [r for r in rows if r.status not in ("Pending", "Approved")]
    result = {"mode": mode, "rows": active + history[:30]}
    key = _preview_key(actor, mode)
    if key:
        result["preview"] = frappe.cache.get_value(key) or {"stage": "idle", "token": ""}
    return result


def _posted(key, prop, company, lock=False):
    record = frappe.db.get_value("Kamra Posting Record", {"transfer_key": key},
        ["status", "payment_entry", "source_property", "company"], as_dict=True, for_update=lock)
    if not record:
        return False
    if (record.status != "Posted" or not record.payment_entry
            or record.source_property != prop or record.company != company):
        frappe.throw("يوجد قيد يحتاج إلى مراجعة مالية. لا تكرر التحصيل.")
    return True


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def settle(property: str, review_name: str):
    actor, company, mode = _access(property)
    if mode != "collector" or not isinstance(review_name, str) or not review_name:
        frappe.throw("التسجيل لموظف الحوالة فقط.", frappe.PermissionError)
    row = frappe.db.get_value("Kamra Transfer Review", {
        "name": review_name, "property": property, "collector": actor,
        "room_payment_kind": "Payment", "status": "Approved",
    }, ["source_folio", "source_reservation", "provider", "reference", "reference_key",
        "amount", "reviewer"], as_dict=True)
    if (not row or not row.reviewer or row.reviewer == actor or not row.source_folio
            or not row.source_reservation or not row.reference_key or not row.provider):
        frappe.throw("لا توجد حوالة معتمدة مؤهلة لهذا الموظف.")
    if _posted(row.reference_key, property, company):
        return {"status": "Posted", "replay": True}
    from kamra.api import add_folio_payment
    key = hashlib.sha256(("approved-transfer:" + row.reference_key).encode()).hexdigest()
    add_folio_payment(folio=row.source_folio, mode="Bank Transfer", amount=float(row.amount),
                      kind="Payment", reference=row.reference, transfer_provider=row.provider,
                      idempotency_key=key)
    if not _posted(row.reference_key, property, company, lock=True):
        frappe.throw("لم يتأكد ترحيل الحوالة. راجع المالية قبل المحاولة مجددًا.")
    return {"status": "Posted"}
