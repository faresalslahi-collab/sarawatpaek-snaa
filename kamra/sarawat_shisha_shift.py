"""Own-shift operations for the dedicated Sarawat shisha cashier."""

from math import isfinite

import frappe

from kamra import cashier
from kamra.authz import allowed_pos_records, require_cashier_pin, require_perm, restricted_properties, strict_pos_property
from kamra.sarawat_retail import FINAL_SITE, retail_counters_only

ROLE = "أمين صندوق شيش السروات"
PROPERTY = "فندق ومنتجع السروات بارك"


def _deny():
	frappe.throw(frappe._("This sales counter is not available to your account."), frappe.PermissionError)


def assigned_shisha_till(for_update=False):
	"""Resolve the named cashier's only authorized, active shisha terminal."""
	user = frappe.session.user
	if (frappe.local.site != FINAL_SITE or not retail_counters_only(frappe.local.site)
			or user in ("Guest", "Administrator") or ROLE not in frappe.get_roles(user)
			or not strict_pos_property(PROPERTY) or not cashier.named_terminal_required(PROPERTY)
			or restricted_properties(user) != {PROPERTY}
			or allowed_pos_records("Property", PROPERTY, user) != {PROPERTY}):
		_deny()

	outlets = allowed_pos_records("POS Outlet", PROPERTY, user) or set()
	terminals = allowed_pos_records("Cashier Terminal", PROPERTY, user) or set()
	if len(outlets) != 1 or len(terminals) != 1:
		_deny()
	outlet = next(iter(outlets))
	if not frappe.db.exists("POS Outlet", {
		"name": outlet, "property": PROPERTY, "outlet_name": "الشيش",
		"kot_mode": "No kitchen", "disabled": 0,
	}):
		_deny()
	terminal = frappe.db.get_value("Cashier Terminal", {
		"name": next(iter(terminals)), "property": PROPERTY, "outlet": outlet, "disabled": 0,
	}, ["name", "property", "outlet", "terminal_name", "kind", "default_float"],
		as_dict=True, for_update=for_update)
	cashiers = frappe.get_all("Cashier", filters={"property": PROPERTY, "user": user, "disabled": 0},
		pluck="name", limit_page_length=2)
	if not terminal or len(cashiers) != 1:
		_deny()
	terminal.cashier = cashiers[0]
	return terminal


def _occupant(terminal, for_update=False):
	sessions = frappe.db.get_values("Cashier Session", {"cashier_terminal": terminal.name, "status": "Open"},
		["name", "cashier", "user", "property", "outlet"], as_dict=True, limit=2, for_update=for_update)
	if len(sessions) > 1:
		_deny()
	return sessions[0] if sessions else None


def _is_own(session, terminal):
	return (session and session.user == frappe.session.user and session.cashier == terminal.cashier
		and session.property == terminal.property and session.outlet == terminal.outlet)


def _valid_amount(value):
	try:
		amount = float(value)
	except (TypeError, ValueError):
		amount = -1
	if not isfinite(amount) or amount < 0:
		frappe.throw(frappe._("Enter a non-negative cash amount."))
	return amount


@frappe.whitelist(methods=["GET", "POST"])
@require_perm("Cashier Session", "use_pin")
def current():
	terminal = assigned_shisha_till()
	occupant = _occupant(terminal)
	if _is_own(occupant, terminal):
		session = {"open": True, **cashier.session_as_dict(occupant.name, persist=False)}
	else:
		session = {"open": False, "business_date": str(cashier.get_business_date(terminal.property))}
	session["named_terminal_required"] = True
	# Expose availability, never the identity or transactions of another cashier.
	return {"session": session, "terminal": {"name": terminal.name, "terminal_name": terminal.terminal_name,
		"kind": terminal.kind, "default_float": terminal.default_float, "occupied": bool(occupant)}}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def open_shift(opening_float: float | None = None):
	terminal = assigned_shisha_till(for_update=True)
	occupant = _occupant(terminal, for_update=True)
	if occupant and not _is_own(occupant, terminal):
		_deny()
	require_cashier_pin(terminal.property)
	if opening_float is not None:
		opening_float = _valid_amount(opening_float)
	return cashier._open_session(terminal.property, opening_float, None, terminal.name)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "use_pin")
def close_shift(session: str, counted_cash: float, pin: str | None = None, cash_count=None):
	terminal = assigned_shisha_till(for_update=True)
	occupant = _occupant(terminal, for_update=True)
	if not _is_own(occupant, terminal) or occupant.name != session:
		_deny()
	return cashier._close_session(session, _valid_amount(counted_cash), None, pin, cash_count, sync_handover=False)
