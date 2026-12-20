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


def is_monitor_owner(actor):
    # Pin the existing designated account by its immutable session identifier,
    # never by display name, browser state, role, or any request parameter.
    return (frappe.local.site == OFFICIAL and isinstance(actor, str)
            and hashlib.sha256(actor.encode()).hexdigest() ==
            "34028b70af184c5a799b77f33680c768e8e30f15e02de12a54192211c1f94c45")


def _preview_key(actor, mode):
    if mode == "reviewer" and is_monitor_owner(actor):
        return "kamra:jib-alert-preview:" + hashlib.sha256(actor.encode()).hexdigest()
    return None


# Temporary rehearsal for the designated reviewer and a single named desk account.
_PAIR = "kamra:jib-pair:v1"
_RECIPIENT = "24c033bf99462dca41b49a7b00707dfbf79ccb7ebc993e34f301800bfc4f5702"


def _recipient(actor):
    return isinstance(actor, str) and hashlib.sha256(actor.encode()).hexdigest() == _RECIPIENT


def _eligible():
    from kamra.authz import restricted_properties
    from kamra_erpnext_integration.live_room_transfer import KEY, _reviewer
    names = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"}, pluck="name")
    user = next((name for name in names if _recipient(name)), None)
    if (not user or user == frappe.conf.get("kamra_native_pos_posting_user")
            or "Front Desk" not in frappe.get_roles(user)
            or _reviewer(user, frappe.conf.get(KEY))):
        return False
    allowed = restricted_properties(user)
    return allowed is None or PROPERTY in allowed


def _pair_state(actor, mode):
    owner = _preview_key(actor, mode)
    if not owner and not (mode == "collector" and _recipient(actor)):
        return None
    state = frappe.cache.get_value(_PAIR)
    if owner and state:
        return {**state, "shown": bool(frappe.cache.get_value(_PAIR + ":" + state["token"]))}
    if state and state["stage"] == "approved":
        return state
    return None


@frappe.whitelist(methods=["POST"])
def pair_preview(property: str, action: str, token: str = ""):
    """Only cache test messages. Render acknowledgements come from the recipient session."""
    actor, _, mode = _access(property)
    current = _pair_state(actor, mode)
    if not _preview_key(actor, mode):
        if action == "shown" and current and current["token"] == token:
            frappe.cache.set_value(_PAIR + ":" + token, 1, expires_in_sec=1800)
            return {"ok": True}
        frappe.throw("غير مصرح بهذا الاختبار.", frappe.PermissionError)
    if action == "start" and not current:
        if not _eligible():
            frappe.throw("الحساب المحدد غير مؤهل لاستقبال إشعار الاختبار في هذا الفندق.")
        state = {"stage": "pending", "token": secrets.token_hex(16)}
    elif current and token == current["token"] and action == "end":
        frappe.cache.delete_value(_PAIR)
        frappe.cache.delete_value(_PAIR + ":" + token)
        return {"ok": True}
    elif (current and token == current["token"] and current["stage"] == "pending"
          and action == "approve" and _eligible()):
        state = {"stage": "approved", "token": token}
    else:
        frappe.throw("تحقق من حالة الاختبار وصلاحية حساب الاستقبال.")
    frappe.cache.set_value(_PAIR, state, expires_in_sec=1800)
    return {"ok": True}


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
        actor, _, mode = _access(property)
    except frappe.PermissionError:
        return {"mode": "none", "rows": []}
    if mode == "reviewer" and not is_monitor_owner(actor) and "Front Desk" in frappe.get_roles(actor):
        mode = "collector"
    rows = frappe.db.sql("""
        SELECT r.name, r.source_reservation, r.source_folio, r.provider, r.reference,
               r.amount, r.currency, r.collector,
               r.status
        FROM `tabKamra Transfer Review` r
        LEFT JOIN `tabKamra Posting Record` p ON p.transfer_key=r.reference_key
        WHERE r.property=%(property)s AND r.room_payment_kind='Payment'
          AND r.source_reservation <> ''
          AND ((%(mode)s='reviewer' AND r.collector<>%(actor)s
                AND r.status='Pending' AND p.name IS NULL)
               OR (%(mode)s='collector' AND r.collector=%(actor)s
                   AND r.status='Approved' AND p.name IS NULL))
        ORDER BY r.modified DESC, r.name DESC
    """, dict(property=property, actor=actor, mode=mode), as_dict=True)
    if mode == "collector":
        rows = [r for r in rows if r.status == "Approved" and r.collector == actor]
    result = {"mode": mode, "rows": rows}
    key = _preview_key(actor, mode)
    if key:
        result["preview"] = frappe.cache.get_value(key) or {"stage": "idle", "token": ""}
    result["pair"] = _pair_state(actor, mode)
    return result


def _posted(key, prop, company, lock=False):
    record = frappe.db.get_value("Kamra Posting Record", {"transfer_key": key},
        ["status", "payment_entry", "journal_entry", "review_reason", "source_property", "company"], as_dict=True, for_update=lock)
    if not record:
        return False
    journal = getattr(record, "journal_entry", None)
    held = (journal and not record.payment_entry and (record.review_reason or "").startswith("Held receipt: ")
            and frappe.db.get_value("Journal Entry", {"name": journal, "company": company, "docstatus": 1},
                                    "name", for_update=lock))
    if (record.status != "Posted" or not (held or (record.payment_entry and not journal))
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
