"""Sarawat: a cash transfer inbox without general cashier/session privileges."""

from decimal import Decimal, InvalidOperation

import frappe

from kamra.authz import _check_user_pin, assert_property_access, is_agent_identity
from frappe.utils import now_datetime

ROLE = "Sarawat Main Cash Receiver"
UAT_SITE = "sarawatpark-test.nvi.frappe.cloud"
UAT_PROPERTY = "Sarawat Park UAT"


FINAL_SITE = "sarawatpark-final.frappe.cloud"
FINAL_PROPERTY = "فندق ومنتجع السروات بارك"


def _final_config():
	"""Disabled unless the owner configures the exact final-site audience."""
	if frappe.local.site != FINAL_SITE:
		return {}
	cfg = frappe.conf.get("sarawat_main_cash_receiver")
	if (
		not isinstance(cfg, dict) or cfg.get("enabled") != 1
		or cfg.get("property") != FINAL_PROPERTY
		or not isinstance(cfg.get("terminal"), str) or not cfg["terminal"].strip()
		or not isinstance(cfg.get("user"), str) or not cfg["user"].strip()
		or cfg["user"] in {"Guest", "Administrator"}
	):
		return {}
	return cfg


RELEASE_KEY = "sarawat_main_cash_receiver_release_scope"


def _release_config():
	"""The release has no receiver until the deployment and audience agree."""
	cfg = frappe.conf.get(RELEASE_KEY)
	if (
		not isinstance(cfg, dict) or type(cfg.get("enabled")) is not int
		or cfg["enabled"] != 1 or not frappe.local.site
		or cfg.get("site") != frappe.local.site
		or not isinstance(cfg.get("property"), str) or not cfg["property"].strip()
		or cfg["property"] != frappe.conf.get("kamra_finance_property")
		or not isinstance(cfg.get("terminal"), str) or not cfg["terminal"].strip()
		or not isinstance(cfg.get("user"), str) or not cfg["user"].strip()
		or cfg["user"] in {"Guest", "Administrator"}
	):
		return {}
	return cfg


def protected_main_drop(property_name, destination):
	"""The ordinary cashier screen must not receive a protected main drop."""
	if frappe.local.site not in {FINAL_SITE, UAT_SITE} and RELEASE_KEY in frappe.conf:
		# A staged deployment must never send the protected drop through the
		# ordinary flow when its receipt authorization is unavailable.
		cfg = frappe.conf.get(RELEASE_KEY)
		target = cfg.get("terminal") if isinstance(cfg, dict) else None
		# A malformed terminal selector blocks ordinary receipt on this
		# opted-in deployment until the intended terminal can be identified.
		return not isinstance(target, str) or not target.strip() or destination == target
	cfg = _final_config()
	return bool(cfg and property_name == cfg["property"] and destination == cfg["terminal"])


def _scope():
	user = frappe.session.user
	site = frappe.local.site
	if site == UAT_SITE:
		property_name = frappe.conf.get("sarawat_cash_receiver_uat_property")
		destination = frappe.conf.get("sarawat_cash_receiver_uat_terminal")
		receiver = frappe.conf.get("sarawat_cash_receiver_uat_user")
		expected_property = UAT_PROPERTY
	elif site == FINAL_SITE:
		cfg = _final_config()
		property_name, destination, receiver = (cfg.get(k) for k in ("property", "terminal", "user"))
		expected_property = FINAL_PROPERTY
	else:
		cfg = _release_config()
		property_name, destination, receiver = (cfg.get(k) for k in ("property", "terminal", "user"))
		expected_property = cfg.get("property")
	if (
		not user or user in {"Guest", "Administrator"}
		or user != receiver or ROLE not in frappe.get_roles() or is_agent_identity()
		or property_name != expected_property or not destination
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


def needs_pin_enrollment(user):
	doc = frappe.db.get_value("Cashier PIN", user, ["user", "must_reset"], as_dict=True)
	return not doc or bool(doc.must_reset)


@frappe.whitelist(methods=["POST"])
def enroll_main_cash_pin(pin: str):
	"""Enroll only the signed-in scoped receiver, without general till access."""
	user, _, _ = _scope()
	pin = str(pin or "").strip()
	if not pin.isascii() or not pin.isdecimal() or not 4 <= len(pin) <= 8:
		frappe.throw("The PIN must be 4 to 8 digits.")
	# The User row exists even for first enrollment. Lock it before looking
	# at the PIN so parallel enrollment attempts cannot replace one another.
	frappe.db.get_value("User", user, "name", for_update=True)
	if frappe.db.get_value("Cashier PIN", user, "user", for_update=True):
		doc = frappe.get_doc("Cashier PIN", user, for_update=True)
		if not doc.must_reset:
			frappe.throw("A cashier PIN is already enrolled. Ask the administrator to reset it if needed.")
		doc.pin = pin
		doc.must_reset = 0
		doc.pin_attempts = 0
		doc.locked_until = None
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": "Cashier PIN", "user": user, "pin": pin}).insert(ignore_permissions=True)
	frappe.cache.delete_value(f"kamra_supervisor_pin_fails:{user}")
	frappe.cache.delete_value(f"kamra_cashier_unlock:{user}")
	return {"enrolled": True}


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
