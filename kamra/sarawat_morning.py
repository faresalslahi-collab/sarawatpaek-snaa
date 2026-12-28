"""Official hotel only. One unattended attempt for yesterday, never a catch-up."""
from datetime import timedelta

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def _target(now):
    # Allow the scheduler four minutes of queue latency, never a late retry.
    if now.hour == 11 and now.minute < 5:
        return (now.date() - timedelta(days=1)).isoformat()


def _reasons(day):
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
    blocked = [c["title"] for c in open_blockers(checks)]
    if next(c for c in checks if c["key"] == "open_tills")["count"]:
        return ["توجد ورديات مفتوحة اليوم أو من أيام سابقة"]
    if blocked:
        return blocked
    summary = _summary(PROPERTY)
    if str(summary["date"]) != day:
        return ["تغيّر يوم العمل"]
    params = dict(prop=PROPERTY, day=getdate(day), company=COMPANY, rooms=tuple(sorted(ROOM_CODES)))
    reasons = holds(_stays(params), _books(params, []), summary["counts"])
    reasons.extend(_receipt_alerts(day))
    if outstanding(COMPANY):
        reasons.append("حوالات بانتظار الترحيل")
    return reasons


def _attempt(day):
    from kamra.sarawat_close import _morning_day
    from kamra.sarawat_departures import _now
    from kamra.folio import run_night_audit
    reasons = _reasons(day)
    if _target(_now()) != day:
        reasons.append("انتهت مهلة الإقفال الصباحي")
    if reasons:
        return dict(held=True, business_date=day, message=" · ".join(reasons)[:900])
    token = _morning_day.set(day)
    try:
        return run_night_audit(PROPERTY, day, mode="scheduled")
    finally:
        _morning_day.reset(token)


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
    # Serialize with manual approval. Read the log under the same lock to
    # suppress even a second held/failed attempt by another worker.
    current = frappe.db.get_value("Property", PROPERTY, "business_date", for_update=True)
    if str(current) != day or not _valid():
        return
    if frappe.db.get_value("Night Audit Log", dict(property=PROPERTY, business_date=day,
            run_trigger="Scheduled"), "name", for_update=True):
        return
    # Prevent another open session on this property during the checklist.
    if frappe.db.sql("""SELECT name FROM `tabCashier Session` WHERE property=%s
            AND status='Open' AND (business_date<=%s OR business_date IS NULL)
            LIMIT 1 FOR UPDATE""", (PROPERTY, day)):
        return record_run(PROPERTY, "Scheduled", lambda: dict(held=True, business_date=day,
            message="توجد ورديات مفتوحة اليوم أو من أيام سابقة. طابق العهد وأقفل الورديات."))
    return record_run(PROPERTY, "Scheduled", lambda: _attempt(day))
