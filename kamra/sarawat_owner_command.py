"""Short-lived interactive proposals. Only the existing audit endpoint can write."""
import secrets
from datetime import date, timedelta

import frappe
from kamra.authz import require_perm
from kamra.sarawat_close import owner_only, protected
from kamra.sarawat_finance_scope import PROPERTY


def _check(ok):
    if not ok:
        frappe.throw("تعذر الاعتماد. راجع يوم العمل والصندوق واطلب معاينة جديدة.", frappe.PermissionError)


def _gate(prop, day, method):
    _check(protected() and prop == PROPERTY and day and date.fromisoformat(day).isoformat() == day)
    owner_only()
    req = frappe.local.request
    _check(req and req.method == "POST" and req.path.rstrip("/") == "/api/method/" + method
           and not frappe.flags.get("kamra_agent_call") and not req.headers.get("Authorization")
           and req.cookies.get("sid") and req.cookies.get("sid") == frappe.session.sid
           and not frappe.session.data.get("impersonated_by") and not frappe.session.data.get("audit_user"))
    return (frappe.session.user, frappe.session.sid, prop, day)


def _review(day, lock=False):
    from kamra.cashier import _recompute_session_totals
    from kamra.folio import audit_clock
    from kamra.night_audit import run_checks, open_blockers, draft_acknowledgements
    from kamra.sarawat_daily import daily
    report = daily(PROPERTY)
    _check(report["day"] == day)
    checks = run_checks(PROPERTY, day, audit_clock(PROPERTY))
    tills = next(c for c in checks if c["key"] == "open_tills")
    blocked = [c["key"] for c in open_blockers(checks)]
    reasons = list(report["holds"])
    carry = None
    if tills["count"] == 1:
        row = tills["items"][0]
        session = row["session"]
        doc = frappe.get_doc("Cashier Session", session, for_update=lock)
        expected = _recompute_session_totals(session, persist=False)["expected_cash"]
        carry = dict(session=session, cashier=row["cashier_id"] or row["user_name"],
                     cash=row["cash_taken"], expected=expected, transactions=row["transactions"],
                     modified=str(doc.modified))
        # Only the owner's specifically reviewed exception. No blanket future overrides.
        if (day == "2026-12-27" and session == "65itivnest" and doc.property == PROPERTY
                and str(doc.business_date) == day and doc.status == "Open" and not doc.closed_at
                and not row["opening_float"] and row["transactions"] == 1
                and expected == row["cash_taken"] == 2000 and blocked == ["open_tills"]
                and reasons == ["ورديات مفتوحة (1)"]):
            reasons = []
            blocked = []
        else:
            reasons.append("يلزم جرد الصندوق المفتوح وإقفاله من المالية")
    elif tills["count"]:
        reasons.append("توجد عدة صناديق مفتوحة")
    reasons.extend(blocked)
    if report["auto"]:
        reasons.append("التدقيق التلقائي مفعّل")
    draft = frappe.db.get_value("Night Audit Run", dict(property=PROPERTY,business_date=day,status="Draft"), "name")
    if draft_acknowledgements(draft):
        reasons.append("توجد استثناءات سابقة في مسودة التدقيق. راجعها أولًا")
    summary = dict(day=day, tomorrow=str(date.fromisoformat(day)+timedelta(days=1)),
                   carry=carry, reasons=reasons, occupied=report["occupied"],
                   alerts=[c["title"] for c in checks if c["count"] and c["key"]!="open_tills"])
    return summary, [(c["key"], c["count"], c["severity"]) for c in checks], report["totals"]


@frappe.whitelist(methods=["POST"])
@require_perm("Night Audit Run", "run_audit")
def preview(property: str, day: str):
    actor = _gate(property, day, "kamra.sarawat_owner_command.preview")
    snapshot = _review(day)
    result = dict(snapshot[0])
    if not result["reasons"]:
        token = secrets.token_hex(24)
        frappe.cache.set_value("owner-close:" + token, (actor, snapshot), expires_in_sec=180)
        result["token"] = token
    return result


def confirm(prop, day, typed, token):
    actor = _gate(prop, day, "kamra.api.run_night_audit")
    _check(isinstance(token,str) and len(token)==48)
    current = frappe.db.sql("SELECT business_date FROM `tabProperty` WHERE name=%s FOR UPDATE", (prop,))
    _check(current and str(current[0][0]) == day)
    key = "owner-close:" + token
    saved = frappe.cache.get_value(key, expires=True)
    _check(saved and saved[0] == actor)
    snapshot = _review(day, lock=True)
    preview = snapshot[0]
    carry = preview["carry"]
    phrase = "اعتمد " + day + (" مع ترحيل " + carry["session"] if carry else "")
    _check(not preview["reasons"] and snapshot == saved[1] and typed == phrase)
    frappe.cache.delete_value(key)
    frappe.flags.sarawat_approval = (frappe.session.user, prop, day)
    if carry:
        return ["open_tills"], f"اعتمد فارس استمرار الوردية {carry['session']} بنقد {carry['cash']} ريال دون جرد أو استلام عهدة"
    return [], "اعتماد فارس من المدير المالي"
