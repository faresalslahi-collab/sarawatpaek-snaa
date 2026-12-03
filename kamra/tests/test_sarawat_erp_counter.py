"""The two named ERP launches only expose the cashier's saved configuration."""

import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from kamra import sarawat_erp_counter as counter


class AssignedCounterTest(TestCase):
    def setUp(self):
        self.active_outlet = self.enterContext(patch.object(counter, "erp_outlet_enabled", return_value=True))
        self.user = "cashier@example.test"
        self.site = SimpleNamespace(site=counter.FINAL_SITE)
        self.profile = SimpleNamespace(name="Fixture grocery", company="Local company", disabled=False,
                                       payments=[SimpleNamespace(mode_of_payment="Till cash")])
        self.erp = Mock(check_opening_entry=Mock(return_value=[]))
        self.laundry = Mock(_scope=Mock(return_value={"company": "Local company", "profile": "Fixture laundry"}))
        self.db = Mock()
        self.db.get_single_value.return_value = 0
        self.db.exists.side_effect = lambda dt, filters: dt == "POS Profile User" and filters == {
            "parent": self.profile.name, "parenttype": "POS Profile", "parentfield": "applicable_for_users", "user": self.user,
        }
        self.enterContext(patch.dict(sys.modules, {
            "erpnext.selling.page.point_of_sale.point_of_sale": self.erp,
            "kamra_erpnext_integration.uat_grocery_room": SimpleNamespace(FINAL_PROFILE="Fixture grocery"),
            "kamra_erpnext_integration.laundry_counter_guard": self.laundry,
        }))
        for name, obj in {"local": self.site, "session": SimpleNamespace(user=self.user), "db": self.db,
                          "conf": {"kamra_finance_company": "Local company", "kamra_sarawat_retail_enabled": 1},
                          "get_roles": Mock(return_value=["Cashier"]), "get_doc": Mock(return_value=self.profile),
                          "get_installed_apps": Mock(return_value=["erpnext", "kamra_erpnext_integration"]),
                          "_": lambda text: text}.items():
            self.enterContext(patch.object(frappe, name, obj))
        def reject(message, exc=ValueError):
            raise exc(message)
        self.enterContext(patch.object(frappe, "throw", side_effect=reject))

    def test_saved_grocery_scope_exposes_only_profile_company_and_tenders(self):
        self.assertEqual(counter.opening_context("grocery"), {
            "allowed": True, "profile": "Fixture grocery", "company": "Local company", "modes": ["Till cash"], "allow_negative_stock": False,
        })
        self.db.get_single_value.assert_called_once_with("Stock Settings", "allow_negative_stock")
        self.erp.check_pos_profile_access.assert_called_once_with("Fixture grocery")
        self.erp.check_opening_entry.assert_called_once_with(self.user)
        self.assertEqual(counter.opening_context("laundry"), {"allowed": False})

    def test_bound_laundry_cashier_can_only_open_laundry(self):
        self.profile.name = "Fixture laundry"
        self.assertTrue(counter.opening_context("laundry")["allowed"])
        self.assertEqual(counter.opening_context("grocery"), {"allowed": False})
        self.laundry._scope.return_value = {}
        self.assertEqual(counter.opening_context("laundry"), {"allowed": False})

    def test_admin_guest_and_missing_integration_do_not_get_a_cashier_launch(self):
        for user in ("Guest", "Administrator"):
            frappe.session.user = user
            self.assertEqual(counter.opening_context("grocery"), {"allowed": False})
        frappe.session.user = self.user
        frappe.get_roles.return_value = ["System Manager"]
        self.assertEqual(counter.opening_context("grocery"), {"allowed": False})
        frappe.get_roles.return_value = ["Cashier"]
        frappe.get_installed_apps.return_value = ["erpnext"]
        self.assertEqual(counter.opening_context("laundry"), {"allowed": False})
        self.db.exists.assert_not_called()

    def test_other_opening_prevents_resuming_the_wrong_outlet(self):
        self.erp.check_opening_entry.return_value = [SimpleNamespace(pos_profile="Other profile", company="Local company")]
        self.assertEqual(counter.opening_context("grocery"), {"allowed": False, "different_opening": True})
        self.erp.check_opening_entry.return_value = [SimpleNamespace(pos_profile=self.profile.name, company=self.profile.company)]
        self.assertTrue(counter.opening_context("grocery")["allowed"])

    def test_inactive_kamra_outlet_does_not_start_native_pos(self):
        self.active_outlet.return_value = False
        self.assertEqual(counter.opening_context("grocery"), {"allowed": False, "inactive_outlet": True})
        self.erp.check_opening_entry.assert_not_called()

    def test_inactive_profile_or_other_site_never_launch(self):
        self.profile.disabled = True
        with self.assertRaises(ValueError):
            counter.opening_context("grocery")
        self.site.site = "different.example.test"
        with self.assertRaises(frappe.PermissionError):
            counter.opening_context("grocery")
