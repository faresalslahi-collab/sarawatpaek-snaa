"""Scoped direct-sale actions for the Sarawat shisha counter."""
from hashlib import sha256
from uuid import UUID

import frappe
from frappe import _

from kamra import cashier, pos
from kamra.authz import require_perm
from kamra.sarawat_shisha_shift import assigned_shisha_till


def _basket(items):
	if isinstance(items, str):
		items = frappe.parse_json(items)
	if not isinstance(items, list) or not items or len(items) > 100:
		frappe.throw(_("Choose at least one menu item."))
	amounts = {}
	for row in items:
		if not isinstance(row, dict):
			frappe.throw(_("Invalid menu item."))
		key, qty = row.get("menu_item"), row.get("qty")
		if not isinstance(key, str) or not key or key in amounts or type(qty) is not int or not 1 <= qty <= 999:
			frappe.throw(_("Invalid menu item or quantity."))
		amounts[key] = qty
	return amounts


def _own_filters(till):
	return {"property": till.property, "outlet": till.outlet, "captain": frappe.session.user,
		"order_type": "Takeaway", "source": "Manual"}


def _posted(doc):
	from kamra_erpnext_integration.pos_posting_review import source_key
	key = source_key(frappe.conf.get("kamra_finance_company"), doc.property, doc.name)
	link = frappe.db.get_value("Kamra Posting Record", {"source_key": key},
		["status", "sales_invoice", "payment_entry"], as_dict=True)
	return bool(link and link.status == "Posted" and link.sales_invoice and link.payment_entry
		and frappe.db.get_value("Sales Invoice", link.sales_invoice, "docstatus") == 1
		and frappe.db.get_value("Payment Entry", link.payment_entry, "docstatus") == 1)


def _assigned_session(till, name, lock=False):
	row = frappe.db.get_value("Cashier Session", name, ["cashier", "cashier_terminal"], as_dict=True,
		for_update=lock)
	return row and row.cashier == till.cashier and row.cashier_terminal == till.name


def _require_own_shift(till):
	name = cashier._require_outlet_session(till.property, till.outlet)
	if not _assigned_session(till, name, lock=True):
		frappe.throw(_("Open your assigned shisha till for the current business date."))


def _receipt(doc, till):
	out = {"order": doc.name, "paid": bool(doc.paid),
		"total": round(float(doc.order_total) + pos._bill_tax(doc)[1], 2),
		"items": [{"name": row.item_name, "qty": row.qty, "amount": row.amount} for row in doc.items]}
	if doc.paid:
		receipts = frappe.get_all("Cashier Transaction", filters={"property": till.property,
			"outlet": till.outlet, "pos_order": doc.name, "kind": "Payment", "mode": "Cash",
			"posted_by": frappe.session.user}, fields=["session", "amount"], limit_page_length=2)
		if (doc.settled_by != frappe.session.user or doc.payment_mode != "Cash" or len(receipts) != 1
				or not _assigned_session(till, receipts[0].session)):
			frappe.throw(_("This bill requires cashier reconciliation."))
		out["total"] = float(receipts[0].amount)
		out["posted"] = _posted(doc)
	return out


@frappe.whitelist(methods=["GET", "POST"])
@require_perm("Cashier Session", "use_pin")
def counter():
	till = assigned_shisha_till()
	items = frappe.get_all("Menu Item", filters={"outlet": till.outlet, "available": 1, "price": [">", 0]},
		fields=["name", "item_name", "price"], order_by="category, item_name")
	day = cashier.get_business_date(till.property)
	pending = frappe.get_all("POS Order", filters={**_own_filters(till), "business_date": day,
		"name": ["like", "POS-SH-%"], "status": "Confirmed", "paid": 0}, pluck="name", order_by="creation")
	paid = frappe.db.sql("""
		SELECT txn.pos_order
		FROM `tabCashier Transaction` txn
		JOIN `tabCashier Session` shift ON shift.name = txn.session
		JOIN `tabPOS Order` bill ON bill.name = txn.pos_order
		WHERE txn.property = %s AND txn.outlet = %s AND txn.posted_by = %s
			AND txn.kind = 'Payment' AND txn.mode = 'Cash'
			AND shift.cashier_terminal = %s AND shift.cashier = %s
			AND bill.name LIKE %s AND bill.property = txn.property AND bill.outlet = txn.outlet
			AND bill.captain = txn.posted_by AND bill.settled_by = txn.posted_by
			AND bill.order_type = 'Takeaway' AND bill.source = 'Manual'
			AND bill.status = 'Delivered' AND bill.paid = 1 AND bill.payment_mode = 'Cash'
		ORDER BY txn.posted_at DESC, txn.creation DESC LIMIT 1
	""", (till.property, till.outlet, frappe.session.user, till.name, till.cashier, "POS-SH-%"))
	return {"items": items, "pending": pending, "last_paid": paid[0][0] if paid else None}


def _own_order(till, order, lock=False):
	if not isinstance(order, str) or not order.startswith("POS-SH-"):
		frappe.throw(_("Select a bill from your counter."), frappe.PermissionError)
	doc = frappe.get_doc("POS Order", order, for_update=lock)
	if (any(doc.get(k) != v for k, v in _own_filters(till).items())
			or doc.room or doc.reservation or doc.nc or doc.posted_to_folio):
		frappe.throw(_("Select a bill from your counter."), frappe.PermissionError)
	return doc


@frappe.whitelist(methods=["GET", "POST"])
@require_perm("Cashier Session", "use_pin")
def review(order: str):
	till = assigned_shisha_till()
	return _receipt(_own_order(till, order), till)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def print_receipt(order: str):
	from kamra import printing
	till = assigned_shisha_till()
	doc = _own_order(till, order)
	if not doc.paid or doc.settled_by != frappe.session.user:
		frappe.throw(_("Select a paid bill from your counter."))
	receipt = _receipt(doc, till)
	bill = pos._bill_data(doc)
	if bill["grand_total"] != receipt["total"]:
		frappe.throw(_("The printed bill differs from the recorded receipt. Please request reconciliation."))
	printer = printing._bill_printer(doc.property, doc.outlet, till.name)
	if printer:
		return printing._queue_bill(doc, printer, bill)
	return {"unrouted": True, "bill": bill}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def prepare(items, request_id: str):
	till = assigned_shisha_till(for_update=True)
	basket = _basket(items)
	try:
		token = str(UUID(request_id))
	except (ValueError, TypeError, AttributeError):
		frappe.throw(_("A valid request ID is required."))
	# A retry from this cashier resolves to the original Kamra order.
	name = "POS-SH-" + sha256(f"{frappe.session.user}|{token}".encode()).hexdigest()[:32]
	if frappe.db.get_value("POS Order", name, "name", for_update=True):
		doc = _own_order(till, name, lock=True)
		if {r.menu_item: r.qty for r in doc.items} != basket:
			frappe.throw(_("This request already has a different basket."))
		return _receipt(doc, till)
	_require_own_shift(till)
	available = frappe.get_all("Menu Item", filters={"outlet": till.outlet, "available": 1,
		"price": [">", 0], "name": ["in", list(basket)]}, pluck="name")
	if set(available) != set(basket):
		frappe.throw(_("An item is no longer available at this counter."))
	doc = pos._build_order(till.outlet, [{"menu_item": k, "qty": v} for k, v in basket.items()],
		property=till.property, order_type="Takeaway")
	if {r.menu_item: r.qty for r in doc.items} != basket:
		frappe.throw(_("The menu changed. Review the basket again."))
	doc.business_date = cashier.get_business_date(till.property)
	doc.status = "Confirmed"
	doc.insert(ignore_permissions=True, set_name=name)
	return _receipt(doc, till)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def collect(order: str, expected_total: float, pin: str | None = None):
	till = assigned_shisha_till(for_update=True)
	doc = _own_order(till, order, lock=True)
	if doc.paid:
		return _receipt(doc, till)
	if doc.status != "Confirmed" or str(doc.business_date) != str(cashier.get_business_date(till.property)):
		frappe.throw(_("Select an open bill for the current business date."))
	_require_own_shift(till)
	mapping = (frappe.conf.get("kamra_native_pos_cash_outlets") or {}).get(till.outlet) or {}
	if (frappe.conf.get("kamra_native_pos_cash_enabled") != 1
			or not (mapping.get("cashiers") or {}).get(till.cashier)
			or any(not (mapping.get("items") or {}).get(row.menu_item) for row in doc.items)):
		frappe.throw(_("Check the counter's accounting configuration before collecting."))
	if _receipt(doc, till)["total"] != expected_total:
		frappe.throw(_("The bill total changed. Review the amount before collecting."))
	pos._settle_outlet_order(doc, "Cash", pin)
	return _receipt(doc, till)
