"""App-shell property discovery for an assigned counter cashier."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from kamra import api, sarawat_shisha_shift as shift


class ShishaBootstrapTest(TestCase):
	def setUp(self):
		patches = ExitStack()
		self.addCleanup(patches.close)
		def replace(obj, attr, **options):
			return patches.enter_context(patch.object(obj, attr, **options))
		self.roles = [shift.ROLE]
		self.property = frappe._dict(name=shift.PROPERTY, property_name="Assigned hotel", city="Test city")
		self.terminal = frappe._dict(name="assigned-terminal", property=shift.PROPERTY, outlet="shisha")
		grants = {"Property": shift.PROPERTY, "POS Outlet": "shisha", "Cashier Terminal": "assigned-terminal"}
		self.grants = {kind: [{"doc": name}] for kind, name in grants.items()}
		self.session = SimpleNamespace(user="cashier@example.test")
		replace(frappe, "session", new=self.session)
		replace(frappe, "local", new=SimpleNamespace(site=shift.FINAL_SITE))
		replace(frappe, "conf", new=frappe._dict(kamra_sarawat_retail_enabled=1,
			kamra_strict_pos_property=shift.PROPERTY, kamra_named_cashier_terminal_property=shift.PROPERTY))
		replace(frappe, "get_roles", return_value=self.roles)
		replace(frappe, "has_permission", side_effect=lambda dt, action, **kw:
			(dt, action) == ("Cashier Session", "use_pin"))
		patches.enter_context(patch("frappe.core.doctype.user_permission.user_permission.get_user_permissions",
			return_value=self.grants))
		self.property_query = Mock(return_value=self.property)
		def value(dt, filters, fields, **kw):
			if dt == "Cashier Terminal":
				self.assertEqual(filters, {"name": "assigned-terminal", "property": shift.PROPERTY,
					"outlet": "shisha", "disabled": 0})
				return self.terminal
			self.assertEqual(dt, "Property")
			return self.property_query(filters, fields, **kw)
		replace(frappe, "db", new=Mock(get_value=Mock(side_effect=value), exists=Mock(return_value=True)))
		replace(frappe, "get_all", return_value=["assigned-cashier"])
		self.standard_list = replace(frappe, "get_list", create=True, return_value=[{"name": "regular-property"}])
		def denied(msg, exc):
			raise exc(msg)
		replace(frappe, "throw", side_effect=denied)

	def test_regular_entry_returns_only_assigned_active_property_without_property_read(self):
		self.assertEqual(api.my_properties(), [self.property])
		self.property_query.assert_called_once_with({"name": shift.PROPERTY, "disabled": 0},
			["name", "property_name", "city"], as_dict=True)
		self.standard_list.assert_not_called()

	def test_assignment_and_enabled_property_required(self):
		for kind in ("Property", "POS Outlet", "Cashier Terminal"):
			with self.subTest(kind=kind), patch.dict(self.grants, {kind: []}):
				with self.assertRaises(frappe.PermissionError):
					api.my_properties()
		with patch.dict(self.grants["Property"][0], {"applicable_for": "Reservation"}):
			with self.assertRaises(frappe.PermissionError):
				api.my_properties()
		self.property_query.assert_not_called()
		self.property_query.return_value = None
		with self.assertRaises(frappe.PermissionError):
			api.my_properties()
		self.standard_list.assert_not_called()

	def test_ordinary_roles_and_administrator_keep_standard_frappe_listing(self):
		self.roles.clear()
		self.assertEqual(api.my_properties(), [{"name": "regular-property"}])
		self.roles.append(shift.ROLE)
		self.session.user = "Administrator"
		self.assertEqual(api.my_properties(), [{"name": "regular-property"}])
		self.assertEqual(self.standard_list.call_count, 2)
		self.property_query.assert_not_called()
