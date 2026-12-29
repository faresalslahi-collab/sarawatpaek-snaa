"""Official hotel only. Retry held audits for yesterday only, under the property lock."""
from contextvars import ContextVar
from datetime import timedelta
from decimal import Decimal

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def _target(now):
    # Allow four minutes of queue latency per quarter-hour in Aden.
    if now.hour >= 11 and now.minute % 15 < 5:
        return (now.date() - timedelta(days=1)).isoformat()


_carry = ContextVar("sarawat_scheduled_carry", default=None)


def _snapshot(day, checks):
    """Lock the actual set, including older shifts. Never write a count or refresh stored totals."""
    groups = [c for c in checks if c["key"] == "open_tills"]
    if len(groups) != 1:
        return None
    group = groups[0]
    rows = group.get("items", [])
    by_id = {r["session"]: r for r in rows}
    if group.get("truncated") or not group["count"] == len(rows) == len(by_id):
        return None
    names = frappe.db.sql("""SELECT name FROM `tabCashier Session`
        WHERE property=%s AND status='Open' ORDER BY name FOR UPDATE""", (PROPERTY,))
    if sorted(x[0] for x in names) != sorted(by_id):
        return None
    result = []
    for name in sorted(by_id):
        from kamra.cashier import _recompute_session_totals
        row = by_id[name]
        doc = frappe.get_doc("Cashier Session", name, for_update=True)
        if (doc.status != "Open" or doc.property != PROPERTY or doc.closed_at or not doc.user
                or not doc.cashier or not row["cashier_id"] or doc.user != row["user"]
                or not doc.business_date or str(doc.business_date) != row["business_date"]
                or str(doc.business_date) > day or doc.variance or doc.counted_cash):
            return None
        tx = frappe.db.sql("""SELECT name, modified, business_date, property, kind, mode, amount
            FROM `tabCashier Transaction` WHERE session=%s ORDER BY name FOR UPDATE""", (name,))
        if len(tx) != row["transactions"] or any(
                str(x[2]) != str(doc.business_date) or x[3] != PROPERTY for x in tx):
            return None
        totals = _recompute_session_totals(name, persist=False)
        expected = totals["expected_cash"]
        if (expected < 0 or totals["cash"] != row["cash_taken"]
                or totals["opening_float"] != row["opening_float"]
                or Decimal(str(doc.expected_cash or 0)) != Decimal(str(expected))):
            return None
        result.append((name, row["business_date"], row["cashier_id"], doc.user, doc.modified,
                       totals, tx, doc.cashier, doc.opening_float, doc.expected_cash))
    return result


def validate_carry(day, checks):
    from kamra.sarawat_close import morning_active
    saved = _carry.get()
    if (not morning_active(PROPERTY, day) or saved is None
            or any(c["severity"] == "block" and c["count"] and c["key"] != "open_tills" for c in checks)
            or _snapshot(day, checks) != saved):
        frappe.throw("تغيرت الورديات أو ظهرت موانع. توقف الإقفال التلقائي.")
    return saved


def acknowledgements(day, checks):
    from kamra.night_audit import acknowledgement_rows
    rows = validate_carry(day, checks)
    if not rows:
        return []
    details = "، ".join(f"{r[2]} ({r[0]}) يوم {r[1]} المتوقع {r[5]['expected_cash']} ريال" for r in rows)
    return acknowledgement_rows(checks, ["open_tills"],
        "ترحيل تلقائي للورديات دون تغيير تاريخها أو جردها أو استلام عهدتها · " + details,
        by="Administrator", auto=True)


def _reasons(day, carry):
    from kamra.folio import audit_clock
    from kamra.night_audit import run_checks, open_blockers
    from kamra.sarawat_manager import _receipt_alerts
    from kamra.sarawat_shift_guard import outstanding
    from kamra.sarawat_daily import COMPANY, _books, _stays, ROOM_CODES
    from kamra.sarawat_close import holds
    from kamra.sarawat_monitor import _summary
    from kamra.settings import get_setting
    from frappe.utils import getdate

    if int(get_setting(PROPERTY, "night_audit_auto") or 0):
        return ["يوجد جدول تدقيق آخر مفعّل"]
    if frappe.db.exists("Night Audit Run", dict(property=PROPERTY, business_date=day)):
        return ["توجد مسودة أو عملية تدقيق سابقة"]
    checks = run_checks(PROPERTY, day, audit_clock(PROPERTY))
    blocked = [c["title"] for c in open_blockers(checks) if c.get("key") != "open_tills"]
    snapshot = _snapshot(day, checks)
    if snapshot is None:
        return ["تعذر مطابقة الورديات المفتوحة أو حركاتها مع رصيد الصندوق"]
    carry.extend(snapshot)
    if blocked:
        return blocked
    summary = _summary(PROPERTY)
    if str(summary["date"]) != day:
        return ["تغيّر يوم العمل"]
    params = dict(prop=PROPERTY, day=getdate(day), company=COMPANY, rooms=tuple(sorted(ROOM_CODES)))
    counts = dict(summary["counts"])
    if counts.get("open", 0) != sum(r[1] == day for r in carry):
        return ["اختلاف عدد الصناديق المفتوحة عن تقرير اليوم"]
    counts["open"] = 0  # only the locked, reconciled shifts are eligible
    reasons = holds(_stays(params), _books(params, []), counts)
    reasons.extend(_receipt_alerts(day))
    if outstanding(COMPANY):
        reasons.append("حوالات بانتظار الترحيل")
    return reasons


def _attempt(day):
    from kamra.sarawat_close import _morning_day
    from kamra.sarawat_departures import _now
    from kamra.folio import run_night_audit
    carry = []
    reasons = _reasons(day, carry)
    if _target(_now()) != day:
        reasons.append("انتهت مهلة محاولة الإقفال")
    if reasons:
        return dict(held=True, business_date=day, message=" · ".join(reasons)[:900])
    context = _carry.set(carry)
    token = _morning_day.set(day)
    try:
        return run_night_audit(PROPERTY, day, mode="scheduled")
    finally:
        _morning_day.reset(token)
        _carry.reset(context)


def tick():
    if (frappe.local.site != OFFICIAL or getattr(frappe.local, "request", None)
            or frappe.session.user != "Administrator" or frappe.flags.get("kamra_agent_call")):
        return
    from kamra.sarawat_departures import _now
    now = _now()
    frappe.cache.set_value("kamra:morning:alive", now.isoformat(timespec="seconds"), expires_in_sec=360)
    day = _target(now)
    if not day:
        return
    from kamra.sarawat_manager import _valid
    from kamra.night_audit import record_run
    # Both the first attempt and retries serialize with owner approval.
    current = frappe.db.get_value("Property", PROPERTY, "business_date", for_update=True)
    now = _now()
    if str(current) != day or _target(now) != day or not _valid():
        return
    last = frappe.db.get_value("Night Audit Log", dict(property=PROPERTY, business_date=day),
        ["status", "run_trigger", "started_at", "audit"], as_dict=True,
        order_by="started_at desc, creation desc", for_update=True)
    if not last:
        if now.hour != 11 or now.minute >= 5:
            return
    else:
        if (getattr(last, "status", None) != "Held" or last.run_trigger != "Scheduled"
                or last.audit or not last.started_at):
            return
        # Log timestamps use the site's clock, which may differ from Aden.
        from frappe.utils import now_datetime
        elapsed = now_datetime() - last.started_at
        slot_age = timedelta(minutes=now.minute % 15, seconds=now.second, microseconds=now.microsecond)
        if elapsed <= slot_age or elapsed > now - now.replace(hour=11, minute=0, second=0, microsecond=0):
            return
        if frappe.db.exists("Night Audit Run", dict(property=PROPERTY, business_date=day)):
            return
    return record_run(PROPERTY, "Scheduled", lambda: _attempt(day))
