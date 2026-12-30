"""Display only. Callers supply verified posted corrections, never draft requests."""
from decimal import Decimal


def folio_summary(data, pairs, serial):
    payments = data["payments"]
    if len(pairs) != 1 or len(payments) != 2 or data.get("balance") != 0:
        return
    pair = pairs[0]
    matched = [p for p in payments if p["name"] == pair["payment"] and p["mode"] == "Cash"
               and str(p.get("serial_no")) == serial and Decimal(str(p["amount"])) == pair["amount"]]
    if not matched:
        return
    total = sum(Decimal(str(p["amount"])) for p in payments)
    if total != Decimal(str(data["payments_total"])) or total < pair["amount"]:
        return
    return dict(paid=float(total - pair["amount"]), amount=float(pair["amount"]),
                serial=serial, journal=pair["journal"])


def shift_detail(rows, payments, pairs, rooms):
    shifts = {p.name: p.session for p in payments if p.mode == "Cash"}
    for row in rows:
        items = {p["tx"]: p for p in pairs if p.get("room_pair") and shifts.get(p["tx"]) == row["session"]}
        if items:
            after = Decimal(str(row["expected"]))
            row["corrections"] = dict(
                before=float(after + sum(p["amount"] for p in items.values())), after=float(after),
                items=[dict(room=rooms[p["payment"]], amount=float(p["amount"]), journal=p["journal"])
                       for p in items.values()])


def invoice_day(pair):
    import frappe
    from kamra_erpnext_integration.closed_room_cash import marker
    link = marker("folio-receipt:" + pair["tx"])
    if link and link.payment_entry:
        invoice = frappe.db.get_value("Payment Entry Reference",
            dict(parent=link.payment_entry, parenttype="Payment Entry", reference_doctype="Sales Invoice"),
            "reference_name")
        if invoice:
            return frappe.db.get_value("Sales Invoice", dict(name=invoice, docstatus=1), "posting_date")
