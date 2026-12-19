"""Read-only breakdown of gross admission receipts for the official shift report."""

from decimal import Decimal

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def attach_ticket_sales(property_id, start, end, sessions):
	"""Each issued seat carries its original line rate, including multi-seat orders.

	Group receipts before joining tickets. Wallet reviews and payment allocations
	must never multiply seats. Keep this detail out of all cashier totals.
	"""
	if frappe.local.site != OFFICIAL or property_id != PROPERTY or not sessions:
		return
	from kamra_erpnext_integration.official_counters import ADMISSION

	rows = frappe.db.sql("""
		SELECT paid.session, t.hall, COUNT(*) AS seats, SUM(i.rate) AS amount
		FROM (
			SELECT c.pos_order, c.business_date, MIN(c.session) AS session
			FROM `tabCashier Transaction` c
			WHERE c.property = %(prop)s AND c.outlet = %(outlet)s
			  AND c.business_date BETWEEN %(start)s AND %(end)s
			  AND c.kind = 'Payment' AND c.amount > 0 AND c.pos_order != ''
			GROUP BY c.pos_order, c.business_date
			HAVING COUNT(DISTINCT c.session) = 1
		) paid
		JOIN `tabPOS Order` o ON o.name = paid.pos_order AND o.property = %(prop)s
		  AND o.outlet = %(outlet)s AND o.business_date = paid.business_date
		  AND o.paid = 1 AND o.status = 'Delivered'
		JOIN `tabKamra Admission Ticket` t ON t.pos_order = o.name
		  AND t.property = o.property AND t.admission_day = paid.business_date
		JOIN `tabPOS Order Item` i ON i.name = t.order_line AND i.parent = o.name
		  AND i.voided = 0
		WHERE t.hall IN ('705', '808 VIP')
		GROUP BY paid.session, t.hall
	""", {"prop": property_id, "outlet": ADMISSION, "start": start, "end": end}, as_dict=True)
	by_session = {}
	for row in rows:
		by_session.setdefault(row.session, {})[row.hall] = (int(row.seats), Decimal(str(row.amount)))
	for session in sessions:
		halls = by_session.get(session.name, {})
		detail = []
		total = Decimal(0)
		for hall in ("705", "808 VIP"):
			count, amount = halls.get(hall, (0, Decimal(0)))
			detail.append({"hall": hall, "count": count, "amount": float(amount)})
			total += amount
		collected = Decimal(str(session["activities"].get("التذاكر", 0)))
		session["ticket_sales"] = {
			"halls": detail, "count": sum(item["count"] for item in detail),
			"amount": float(total), "matched": total == collected,
		}
