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
    from kamra.night_audit import run_checks, open_blockers
    from kamra.sarawat_daily import daily
    report = daily(PROPERTY)
    _check(report["day"] == day)
    checks = run_checks(PROPERTY, day, audit_clock(PROPERTY))
    tills = next(c for c in checks if c["key"] == "open_tills")
    blocked = [c["key"] for c in open_blockers(checks)]
    reasons = list(report["holds"])
    carry = []
    balances = []
    items = sorted(tills["items"], key=lambda row: row["session"])
    ids = [row["session"] for row in items]
    if tills.get("truncated") or len(ids) != tills["count"] or len(set(ids)) != len(ids):
        reasons.append("قائمة الورديات غير مكتملة أو مكررة. راجع الصناديق.")
    if lock:
        # Lock the actual set, including sessions opened since the preview.
        live = frappe.db.sql("""
            SELECT name FROM `tabCashier Session`
            WHERE property=%s AND status='Open' AND (business_date<=%s OR business_date IS NULL)
            ORDER BY name FOR UPDATE
        """, (PROPERTY, day))
        _check(sorted(r[0] for r in live) == ids)
    for row in items:
        session = row["session"]
        doc = frappe.get_doc("Cashier Session", session, for_update=lock)
        totals = _recompute_session_totals(session, persist=False)
        expected = totals["expected_cash"]
        # Detect even a replacement transaction with the same amount and count.
        movements = frappe.db.sql("""
            SELECT name, modified, mode, kind, amount FROM `tabCashier Transaction`
            WHERE session=%s ORDER BY name
        """ + (" FOR UPDATE" if lock else ""), (session,))
        _check(len(movements) == row["transactions"])
        balances.append((totals, movements))
        cashier = row["cashier_id"] or row["user_name"]
        carry.append(dict(session=session, cashier=cashier, date=str(doc.business_date),
                          opening=row["opening_float"], cash=row["cash_taken"], expected=expected,
                          transactions=row["transactions"], modified=str(doc.modified)))
        if (not cashier or doc.property != PROPERTY or doc.status != "Open" or doc.closed_at
                or not doc.business_date or str(doc.business_date) > day
                or expected < 0 or totals["cash"] != row["cash_taken"]):
            reasons.append(f"راجع بيانات ورصيد الوردية {session}")
    # Daily counts only today's shifts. The audit also includes earlier open shifts.
    today = sum(t["date"] == day for t in carry)
    if carry and blocked == ["open_tills"] and reasons == ([f"ورديات مفتوحة ({today})"] if today else []):
        reasons = []
        blocked = []
    elif carry and not reasons:
        reasons.append("تعذر مطابقة الورديات المفتوحة مع التدقيق")
    reasons.extend(blocked)
    if report["auto"]:
        reasons.append("التدقيق التلقائي مفعّل")
    from kamra.sarawat_audit_draft import inspect_draft
    from kamra.sarawat_manager import _receipt_alerts
    from kamra.sarawat_shift_guard import outstanding
    from kamra.sarawat_daily import COMPANY
    from kamra.sarawat_morning import _snapshot
    valid, draft = inspect_draft(day, lock, frappe.session.user, len(carry))
    if not valid:
        reasons.append("يوجد تدقيق سابق أو مسودة تحتاج مراجعة. لم يُرحّل شيء من هذه المعاينة.")
    reasons.extend(_receipt_alerts(day))
    if outstanding(COMPANY):
        reasons.append("حوالات بانتظار الترحيل")
    if lock and _snapshot(day, checks) is None:
        reasons.append("تعذرت مطابقة الورديات عند الاعتماد")
    summary = dict(day=day, tomorrow=str(date.fromisoformat(day)+timedelta(days=1)),
                   carry=carry, reasons=reasons, occupied=report["occupied"],
                   alerts=[c["title"] for c in checks if c["count"] and c["key"]!="open_tills"])
    if valid and draft and draft[2] and carry:
        summary["alerts"].append("سيُحفظ الاستثناء السابق ويُسجّل اعتماد جديد للوردية المعروضة.")
    return summary, [(c["key"], c["count"], c["severity"]) for c in checks], report["totals"], balances, draft


def _phrase(day, carry):
    label = date.fromisoformat(day).strftime("%d/%m/%Y")
    return "اعتمد " + label + (" مع ترحيل " + " ".join(t["session"] for t in carry) if carry else "")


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
        result["phrase"] = _phrase(day, result["carry"])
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
    phrase = _phrase(day, carry)
    _check(not preview["reasons"] and snapshot == saved[1] and typed == phrase)
    frappe.cache.delete_value(key)
    frappe.flags.sarawat_approval = (frappe.session.user, prop, day)
    if carry:
        frappe.flags.sarawat_reviewed_tills = (prop, day, [t["session"] for t in carry])
        detail = "، ".join(f"{t['cashier']} ({t['session']}) نقد {t['cash']} متوقع {t['expected']}" for t in carry)
        return ["open_tills"], f"اعتمد فارس استمرار الورديات دون جرد أو استلام عهدة · {detail} ريال"
    return [], "اعتماد فارس من المدير المالي"
