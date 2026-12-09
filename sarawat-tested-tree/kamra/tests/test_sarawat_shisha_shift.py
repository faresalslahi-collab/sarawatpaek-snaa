"""Regression cases for the limited counter role. No sales or journals are posted."""

from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import frappe
from kamra import cashier, sarawat_shisha_shift as shift


class ShishaShiftTest(unittest.TestCase):
	def setUp(self):
		patches = ExitStack()
		self.addCleanup(patches.close)
		self.user = "shisha-cashier@example.test"
		self.terminal = frappe._dict(name="shisha-1", property=shift.PROPERTY, outlet="shisha",
			terminal_name="Shisha till", kind="Other", default_float=0)
		self.allowed = {"Property": [frappe._dict(doc=shift.PROPERTY)],
			"POS Outlet": [frappe._dict(doc="shisha")], "Cashier Terminal": [frappe._dict(doc="shisha-1")]}
		self.sessions = []
		self.people = ["shisha-cashier"]
		self.active_outlet = True
		self.active_till = True

		def item(doctype, name, fieldname="name", **kw):
			if doctype == "Cashier Terminal" and isinstance(name, dict):
				expected = {"name": "shisha-1", "property": shift.PROPERTY, "outlet": "shisha", "disabled": 0}
				self.assertEqual(name, expected)
				return self.terminal if self.active_till else None
			if doctype == "Cashier Session" and isinstance(name, str):
				for row in self.sessions:
					if name == row.name:
						return row if kw.get("as_dict") else row.get(fieldname)
			return None

		def get_people(doctype, *, filters, **kw):
			self.assertEqual((doctype, filters), ("Cashier", {
				"property": shift.PROPERTY, "user": self.user, "disabled": 0}))
			return self.people

		def get_sessions(doctype, filters, fieldname, **kw):
			self.assertEqual((doctype, filters), ("Cashier Session", {"cashier_terminal": "shisha-1",
				"status": "Open"}))
			return self.sessions

		def exists(doctype, filters):
			return self.active_outlet and doctype == "POS Outlet" and filters == {"name": "shisha",
				"property": shift.PROPERTY, "outlet_name": "الشيش", "kot_mode": "No kitchen", "disabled": 0}

		self.db = Mock(get_value=Mock(side_effect=item), get_values=Mock(side_effect=get_sessions),
			exists=Mock(side_effect=exists))
		self.roles = [shift.ROLE]
		def allow(doctype, perm, **kw):
			self.assertTrue(kw.get("ignore_share_permissions"))
			return (doctype, perm) == ("Cashier Session", "use_pin")

		patches.enter_context(patch.object(frappe, "session", SimpleNamespace(user=self.user)))
		patches.enter_context(patch.object(frappe, "local", SimpleNamespace(site=shift.FINAL_SITE)))
		patches.enter_context(patch.object(frappe, "db", self.db))
		patches.enter_context(patch.object(frappe, "get_all", side_effect=get_people))
		patches.enter_context(patch.object(frappe, "conf", frappe._dict(
			kamra_strict_pos_property=shift.PROPERTY, kamra_named_cashier_terminal_property=shift.PROPERTY,
			kamra_sarawat_retail_enabled=1)))
		patches.enter_context(patch.object(frappe, "get_roles", return_value=self.roles))
		patches.enter_context(patch.object(frappe, "has_permission", side_effect=allow))
		patches.enter_context(patch.object(frappe, "get_meta", return_value=SimpleNamespace(permissions=[])))
		patches.enter_context(patch("frappe.core.doctype.user_permission.user_permission.get_user_permissions",
			side_effect=lambda user: self.allowed))
		patches.enter_context(patch.object(frappe, "_", side_effect=lambda msg: msg))
		def throw(msg, exc=frappe.ValidationError):
			raise exc(msg)
		patches.enter_context(patch.object(frappe, "throw", side_effect=throw))
		patches.enter_context(patch.object(cashier, "get_business_date", return_value="2026-12-03"))
		self.open = patches.enter_context(patch.object(cashier, "_open_session", side_effect=self.open_session))
		self.close = patches.enter_context(patch.object(cashier, "_close_session", side_effect=self.close_session))
		self.check_pin = patches.enter_context(patch.object(shift, "require_cashier_pin"))
		self.detail = patches.enter_context(patch.object(cashier, "session_as_dict",
			side_effect=lambda name, persist: {"name": name, "expected_cash": 2000}))

	def open_session(self, prop, opening_float, label, terminal):
		if not self.sessions:
			self.sessions.append(frappe._dict(name="own-shift", user=self.user, cashier=self.people[0],
				property=prop, outlet="shisha", cashier_terminal=terminal))
		return self.sessions[0]

	def close_session(self, session, count, notes, pin, cash_count, *, sync_handover):
		self.assertFalse(sync_handover)
		self.sessions.clear()
		return {"status": "Closed"}

	def test_open_view_and_close_own_till(self):
		initial = shift.current()
		self.assertFalse(initial["session"]["open"])
		self.assertEqual(initial["terminal"]["name"], "shisha-1")
		shift.open_shift(0)
		self.check_pin.assert_called_once_with(shift.PROPERTY)
		self.open.assert_called_once_with(shift.PROPERTY, 0, None, "shisha-1")
		self.assertTrue(any(call.kwargs.get("for_update") for call in self.db.get_values.call_args_list))
		self.assertEqual(shift.current()["session"]["expected_cash"], 2000)
		self.detail.assert_called_once_with("own-shift", persist=False)
		self.assertEqual(shift.close_shift("own-shift", 2000, "test-pin")["status"], "Closed")
		self.close.assert_called_once_with("own-shift", 2000, None, "test-pin", None, sync_handover=False)
		self.assertFalse(shift.current()["session"]["open"])

	def test_another_cashier_only_exposes_till_availability(self):
		self.open_session(shift.PROPERTY, 0, None, "shisha-1")
		self.sessions[0].user = "another-worker@example.test"
		view = shift.current()
		self.assertTrue(view["terminal"]["occupied"])
		self.assertFalse(view["session"]["open"])
		self.assertNotIn("another-worker", str(view))
		self.detail.assert_not_called()
		for method, args in ((shift.open_shift, ()), (shift.close_shift, ("own-shift", 2000))):
			with self.assertRaises(frappe.PermissionError):
				method(*args)
		self.close.assert_not_called()
		self.open.assert_not_called()

	def test_roles_site_and_terminal_permissions_fail_closed(self):
		for kind in ("POS Outlet", "Cashier Terminal", "Property"):
			with self.subTest(kind=kind):
				grants = self.allowed.pop(kind)
				with self.assertRaises(frappe.PermissionError):
					shift.current()
				self.allowed[kind] = grants
				grants.append(frappe._dict(doc="another"))
				with self.assertRaises(frappe.PermissionError):
					shift.current()
				grants.pop()
		with patch.object(frappe.local, "site", "another.example.test"):
			with self.assertRaises(frappe.PermissionError):
				shift.current()
		self.roles.clear()
		with self.assertRaises(frappe.PermissionError):
			shift.open_shift(0)

	def test_role_alone_and_disabled_site_flags_do_not_grant_access(self):
		with patch.object(frappe, "has_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				shift.open_shift(0)
		for key in ("kamra_sarawat_retail_enabled", "kamra_named_cashier_terminal_property",
				"kamra_strict_pos_property"):
			with self.subTest(key=key), patch.dict(frappe.conf, {key: None}):
				with self.assertRaises(frappe.PermissionError):
					shift.current()
		self.check_pin.side_effect = frappe.PermissionError("PIN required")
		with self.assertRaises(frappe.PermissionError):
			shift.open_shift(0)
		self.open.assert_not_called()

	def test_mismatched_historical_outlet_or_cashier_blocks_close(self):
		self.open_session(shift.PROPERTY, 0, None, "shisha-1")
		for key in ("property", "outlet", "cashier"):
			with self.subTest(key=key), patch.dict(self.sessions[0], {key: "reassigned"}):
				self.assertFalse(shift.current()["session"]["open"])
				with self.assertRaises(frappe.PermissionError):
					shift.close_shift("own-shift", 0)
		self.close.assert_not_called()
		self.detail.assert_not_called()

	def test_inactive_or_ambiguous_records_are_denied(self):
		for attr in ("active_till", "active_outlet"):
			with self.subTest(attr=attr):
				setattr(self, attr, False)
				with self.assertRaises(frappe.PermissionError):
					shift.open_shift(0)
				setattr(self, attr, True)
		for names in ([], ["one", "two"]):
			self.people = names
			with self.assertRaises(frappe.PermissionError):
				shift.open_shift(0)
		self.open.assert_not_called()

	def test_other_session_id_and_invalid_amount_are_denied(self):
		shift.open_shift(0)
		with self.assertRaises(frappe.PermissionError):
			shift.close_shift("reception-shift", 100)
		for number in (-1, "nan", float("inf")):
			with self.assertRaises(frappe.ValidationError):
				shift.close_shift("own-shift", number)
		self.close.assert_not_called()

	def test_general_reports_and_disbursements_stay_forbidden(self):
		for method, params in (
			(cashier.list_sessions, (shift.PROPERTY,)),
			(cashier.shift_report, (shift.PROPERTY,)),
			(cashier.petty_cash_report, (shift.PROPERTY,)),
			(cashier.post_paid_out, (shift.PROPERTY, 10, "test")),
			(cashier.cash_drop, (shift.PROPERTY, 10)),
			(cashier.post_petty_cash, (shift.PROPERTY, 10, "test", "test", "test")),
			(cashier.open_session, (shift.PROPERTY, 0)),
			(cashier.close_session, ("another-till", 0)),
		):
			with self.subTest(fn=method.__name__), self.assertRaises(frappe.PermissionError):
				method(*params)
