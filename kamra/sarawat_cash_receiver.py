"""Sarawat UAT: a cash transfer inbox without cashier/session privileges."""

from decimal import Decimal, InvalidOperation

import frappe

from kamra.authz import _check_user_pin, assert_property_access, is_agent_identity
from frappe.utils import now_datetime

ROLE = "Sarawat Main Cash Receiver"
UAT_SITE = "sarawatpark-test.nvi.frappe.cloud"
UAT_PROPERTY = "Sarawat Park UAT"


def _scope():
	user = frappe.session.user
	site = frappe.local.site
	property_name = frappe.conf.get("sarawat_cash_receiver_uat_property")
	destination = frappe.conf.get("sarawat_cash_receiver_uat_terminal")
	receiver = frappe.conf.get("sarawat_cash_receiver_uat_user")
	if (
		site != UAT_SITE or not user or user in {"Guest", "Administrator"}
		or user != receiver or ROLE not in frappe.get_roles() or is_agent_identity()
		or property_name != UAT_PROPERTY or not destination
	):
		frappe.throw("Cash receipt inbox is not available for this user.", frappe.PermissionError)
	assert_property_access(property_name)
	if not frappe.db.exists("Property", {"name": property_name, "disabled": 0}):
		frappe.throw("Cash receipt inbox is not available for this property.", frappe.PermissionError)
	if not frappe.db.exists("Cashier Terminal", {
		"name": destination, "property": property_name, "kind": "Cash Office", "disabled": 0,
	}):
		frappe.throw("Cash receipt inbox is not available for this destination.", frappe.PermissionError)
	return user, property_name, destination


@frappe.whitelist(methods=["GET"])
def pending_main_cash():
	user, property_name, destination = _scope()
	return frappe.get_all(
		"Cash Transfer",
		filters={
			"property": property_name, "to_terminal": destination,
			"kind": "Drop", "status": "Pending", "requested_by": ["!=", user],
		},
		fields=["name", "amount", "from_terminal", "requested_at"],
		order_by="requested_at asc, name asc", limit_page_length=100,
	)


def _exact_amount(expected, counted):
	try:
		expected, counted = Decimal(str(expected)), Decimal(str(counted))
		return expected.is_finite() and counted.is_finite() and expected > 0 and counted == expected
	except (InvalidOperation, ValueError):
		return False


@frappe.whitelist(methods=["POST"])
def receive_main_cash(transfer: str, counted_amount: str, pin: str):
	user, property_name, destination = _scope()
	# Take the same row lock as the general receipt endpoint before status is read.
	# Frappe retains it through commit/rollback of this POST request.
	if not frappe.db.get_value("Cash Transfer", {
		"name": transfer, "kind": "Drop", "property": property_name,
		"to_terminal": destination, "requested_by": ["!=", user],
	}, "name", for_update=True):
		frappe.throw("Cash transfer is not in this inbox.", frappe.PermissionError)
	doc = frappe.get_doc("Cash Transfer", transfer, for_update=True)
	if doc.status != "Pending":
		frappe.throw("Cash transfer is not pending. Refresh the inbox.")
	if not _exact_amount(doc.amount, counted_amount):
		frappe.throw("Counted cash does not match the transfer amount.")
	_check_user_pin(user, pin, property_name)
	doc.status = "Received"
	doc.received_by = user
	doc.received_at = now_datetime()
	doc.save(ignore_permissions=True)
	return {"name": doc.name, "status": doc.status}
