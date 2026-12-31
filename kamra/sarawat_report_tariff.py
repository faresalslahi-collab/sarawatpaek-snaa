"""Descriptive snapshot on new night rows only. Never set a selling price."""
import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def remember(doc, method=None):
    if frappe.local.site != OFFICIAL or doc.property != PROPERTY or not doc.get("night_rates"):
        return
    if not frappe.db.has_column("Reservation Night Rate", "report_tariff"):
        return
    old = doc.get_doc_before_save()
    saved = {str(n.stay_date): n.get("report_tariff") for n in (old.get("night_rates") or [])} if old else {}
    # Existing dates, including those with no evidence, must keep their original history.
    new = any(str(n.stay_date) not in saved for n in doc.night_rates)
    tariff = None
    if new:
        tariff = doc.get("reception_tariff") or frappe.db.get_value(
            "Room Type", {"property": PROPERTY, "name": doc.room_type}, "base_price")
    for n in doc.night_rates:
        n.report_tariff = saved.get(str(n.stay_date), tariff)
