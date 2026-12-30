"""Read-only outlet receipts, attributed to the employee posting each transaction."""
from datetime import date
from decimal import Decimal

import frappe

from kamra.authz import assert_property_access
from kamra.business_date import get_business_date
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_room_alerts import is_monitor_owner


def _summary(rows):
    employees = {}
    orders = set()
    for row in rows:
        employee = employees.setdefault(row.posted_by, dict(
            employee=row.employee or row.posted_by or "غير محدد", count=0, gross=0, refunds=0,
            cash=0, transfers=0, other=0, net=0, receipts=[]))
        amount = Decimal(str(row.amount))
        if row.kind == "Payment":
            if row.pos_order not in orders:
                employee["count"] += 1
                orders.add(row.pos_order)
            employee["gross"] += amount
            key = {"Cash": "cash", "Bank Transfer": "transfers"}.get(row.mode, "other")
            employee[key] += amount
        else:
            employee["refunds"] -= amount
        employee["net"] += amount
        employee["receipts"].append(dict(order=row.pos_order, time=str(row.posted_at)[11:16],
                                         mode=row.mode, amount=amount, refund=row.kind == "Refund"))
    return dict(count=len(orders), net=sum(e["net"] for e in employees.values()),
                employees=list(employees.values()))


@frappe.whitelist(methods=["GET"])
def sales(day: str = ""):
    if (frappe.local.site != OFFICIAL or not is_monitor_owner(frappe.session.user)
            or frappe.conf.get("kamra_finance_property") != PROPERTY
            or frappe.conf.get("kamra_finance_company") != "sarawatpark"):
        frappe.throw("هذه الشاشة مخصصة للمالك.", frappe.PermissionError)
    assert_property_access(PROPERTY)
    current = get_business_date(PROPERTY)
    try:
        selected = date.fromisoformat(day or current).isoformat()
    except (TypeError, ValueError):
        frappe.throw("اختر تاريخًا صحيحًا.")
    if selected > current:
        frappe.throw("اختر يوم عمل حاليًا أو سابقًا.")
    outlets = []
    for title, cashier_id in (("البقالة", "HILMI"), ("الشيش", "NOUREDDIN")):
        outlet = PROPERTY + "-" + title
        rows = frappe.db.sql("""
            SELECT c.posted_by, u.full_name AS employee, c.pos_order, c.kind, c.mode, c.amount, c.posted_at
            FROM `tabCashier Transaction` c
            INNER JOIN `tabPOS Order` o ON o.name=c.pos_order AND o.property=c.property
            LEFT JOIN `tabUser` u ON u.name=c.posted_by
            WHERE c.property=%s AND c.business_date=%s AND o.outlet=%s
              AND c.kind IN ('Payment','Refund') AND o.paid=1 AND o.status!='Cancelled'
              AND c.docstatus<2 AND o.docstatus<2
            ORDER BY c.posted_at DESC, c.name DESC
        """, (PROPERTY, selected, outlet), as_dict=True)
        user = frappe.db.get_value("Cashier", dict(property=PROPERTY, cashier_id=cashier_id, disabled=0), "user")
        assigned = frappe.db.get_value("User", user, "full_name") if user else None
        outlets.append(dict(title=title, assigned=assigned, **_summary(rows)))
    return dict(current=current, day=selected, outlets=outlets, net=sum(o["net"] for o in outlets))
