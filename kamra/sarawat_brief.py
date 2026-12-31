"""Prepare the last audited day's rental and activity figures in site cache."""
from datetime import timedelta
import frappe
from frappe.utils import getdate
from kamra.sarawat_daily import COMPANY, PROPERTY, ROOM_CODES, _books

def prepare(day):
    from kamra.sarawat_activity import activity
    from kamra.sarawat_rentals import _data
    from kamra.sarawat_manager import _now
    day = getdate(day)
    key = "sarawat:brief:v1:" + str(day)
    if frappe.cache.get_value(key):
        return
    params = dict(prop=PROPERTY, day=day, last=day, company=COMPANY, rooms=tuple(sorted(ROOM_CODES)))
    events = []
    trace = dict(earned=[], corrections=[], cuts=[])
    books = _books(params, events, trace)
    trace["receipts"] = []
    summary = activity(params, books, events, trace["receipts"])
    report = dict(current=str(day + timedelta(days=1)), books=books, activity=summary)
    base = _data(PROPERTY, day, report, trace)
    frappe.cache.set_value(key, dict(stamp=_now().isoformat(timespec="minutes"),
        rows=len(base["rows"]), revenue=summary["revenue"], paid=summary["receipts"]["total"]["total"],
        report=base), expires_in_sec=172800)

def details(day, data, rows):
    from kamra.sarawat_advisor import _ledger_values
    from kamra.sarawat_custody import _collection_rows
    from kamra.sarawat_followup import performance
    from kamra.sarawat_insights import ledger_alerts
    from kamra.sarawat_digest import status
    income, expense = _ledger_values(day)
    shifts = [r for r in _collection_rows() if r["day"] == day]
    staff = [[name, performance([r for r in shifts if r["cashier"] == name])]
             for name in sorted({r["cashier"] for r in shifts})]
    activity = data["activity"]
    cached = frappe.cache.get_value("sarawat:brief:v1:" + day)
    alerts = ledger_alerts(data["books"], data["payments"])
    if cached and (cached["rows"], cached["revenue"], cached["paid"]) != (
            len(rows), activity["revenue"], activity["receipts"]["total"]["total"]):
        alerts = [*alerts, "تغيّرت المجاميع منذ التجهيز. المعروض من السجلات الحالية."]
    return dict(income=income, expense=expense, receipts=activity["receipts"],
        earned={k:v["amount"] for k,v in data["books"]["groups"].items()},
        revenue=activity["revenue"], staff=staff, alerts=alerts, whatsapp=status(),
        prepared=cached["stamp"] if cached else "")
