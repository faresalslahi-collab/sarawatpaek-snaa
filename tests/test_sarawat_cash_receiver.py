"""Focused contract tests with an isolated Frappe boundary; hosted UAT is separate."""

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class PermissionError(Exception):
    pass


def throw(message, exc=ValueError):
    raise exc(message)


class MainCashReceiverTests(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe.whitelist = lambda **kwargs: lambda fn: fn
        self.frappe.throw = throw
        self.frappe.PermissionError = PermissionError
        self.frappe.local = SimpleNamespace(site="sarawatpark-test.nvi.frappe.cloud")
        self.frappe.session = SimpleNamespace(user="synthetic-receiver@example.invalid")
        self.frappe.conf = {
            "sarawat_cash_receiver_uat_property": "Sarawat Park UAT",
            "sarawat_cash_receiver_uat_terminal": "MAIN-UAT",
            "sarawat_cash_receiver_uat_user": self.frappe.session.user,
        }
        self.frappe.get_roles = Mock(return_value=["Sarawat Main Cash Receiver"])
        self.frappe.db = SimpleNamespace(exists=Mock(return_value=True), get_value=Mock(return_value="drop-1"))
        self.frappe.cache = SimpleNamespace(delete_value=Mock())
        self.frappe.get_all = Mock(return_value=[])
        self.doc = SimpleNamespace(name="drop-1", amount=5000, status="Pending", save=Mock())
        self.frappe.get_doc = Mock(return_value=self.doc)
        self.auth = ModuleType("kamra.authz")
        self.auth._check_user_pin = Mock()
        self.auth.assert_property_access = Mock()
        self.auth.is_agent_identity = Mock(return_value=False)
        util = ModuleType("frappe.utils")
        util.now_datetime = lambda: "now"
        path = Path(__file__).resolve().parents[1] / "kamra" / "sarawat_cash_receiver.py"
        spec = importlib.util.spec_from_file_location("receiver_under_test", path)
        self.receiver = importlib.util.module_from_spec(spec)
        with patch.dict("sys.modules", {"frappe": self.frappe, "frappe.utils": util, "kamra.authz": self.auth}):
            spec.loader.exec_module(self.receiver)

    def test_final_site_denied_even_with_valid_role_and_config(self):
        self.frappe.local.site = "sarawatpark-final.frappe.cloud"
        with self.assertRaises(PermissionError):
            self.receiver.pending_main_cash()
        self.frappe.db.exists.assert_not_called()
        self.frappe.get_all.assert_not_called()

    def test_final_site_only_grants_the_configured_main_receipt(self):
        self.frappe.local.site = self.receiver.FINAL_SITE
        key = "sarawat_main_cash_receiver"
        self.frappe.conf[key] = {
            "enabled": 1, "property": self.receiver.FINAL_PROPERTY,
            "terminal": "FINAL-MAIN", "user": self.frappe.session.user,
        }
        self.receiver.pending_main_cash()
        lookup = self.frappe.db.exists.call_args.args[1]
        self.assertEqual(lookup, {"name": "FINAL-MAIN", "property": self.receiver.FINAL_PROPERTY,
                                  "kind": "Cash Office", "disabled": 0})
        self.assertTrue(self.receiver.protected_main_drop(self.receiver.FINAL_PROPERTY, "FINAL-MAIN"))
        self.assertFalse(self.receiver.protected_main_drop(self.receiver.FINAL_PROPERTY, "OTHER"))
        self.frappe.session.user = "not-the-configured-receiver@example.invalid"
        with self.assertRaises(PermissionError):
            self.receiver.pending_main_cash()
        self.frappe.local.site = "other.example.invalid"
        self.frappe.session.user = self.frappe.conf[key]["user"]
        with self.assertRaises(PermissionError):
            self.receiver.pending_main_cash()
        self.assertFalse(self.receiver.protected_main_drop(self.receiver.FINAL_PROPERTY, "FINAL-MAIN"))

    def test_role_alone_does_not_authorize_another_user(self):
        self.frappe.session.user = "somebody-else@example.invalid"
        with self.assertRaises(PermissionError):
            self.receiver.pending_main_cash()

    def test_unauthorized_property_and_inactive_terminal_denied(self):
        self.auth.assert_property_access.side_effect = PermissionError
        with self.assertRaises(PermissionError):
            self.receiver.pending_main_cash()
        self.frappe.get_all.assert_not_called()
        self.auth.assert_property_access.side_effect = None
        self.frappe.db.exists.side_effect = (True, False)
        with self.assertRaises(PermissionError):
            self.receiver.pending_main_cash()
        self.frappe.get_all.assert_not_called()

    def test_inbox_leaks_no_balances_or_other_drawers(self):
        self.receiver.pending_main_cash()
        kwargs = self.frappe.get_all.call_args.kwargs
        self.assertEqual(kwargs["filters"], {"property": "Sarawat Park UAT", "to_terminal": "MAIN-UAT",
                                            "kind": "Drop", "status": "Pending",
                                            "requested_by": ["!=", self.frappe.session.user]})
        self.assertEqual(kwargs["fields"], ["name", "amount", "from_terminal", "requested_at"])

    def test_other_destination_sender_property_or_kind_fails_locked_lookup(self):
        self.frappe.db.get_value.return_value = None
        with self.assertRaises(PermissionError):
            self.receiver.receive_main_cash("elsewhere", "5000", "dummy")
        args, kwargs = self.frappe.db.get_value.call_args
        self.assertEqual(args[1], {"name": "elsewhere", "kind": "Drop", "property": "Sarawat Park UAT",
                                   "to_terminal": "MAIN-UAT", "requested_by": ["!=", self.frappe.session.user]})
        self.assertTrue(kwargs["for_update"])
        self.doc.save.assert_not_called()

    def test_wrong_count_or_pin_never_posts(self):
        for count in ("4999.99", "5000.01", "NaN", "Infinity", "-1"):
            with self.assertRaises(ValueError):
                self.receiver.receive_main_cash("drop-1", count, "dummy")
        self.auth._check_user_pin.assert_not_called()
        self.auth._check_user_pin.side_effect = PermissionError
        with self.assertRaises(PermissionError):
            self.receiver.receive_main_cash("drop-1", "5000.00", "dummy")
        self.assertEqual(self.doc.status, "Pending")
        self.doc.save.assert_not_called()

    def test_first_enrollment_locks_identity_and_cannot_overwrite_existing_pin(self):
        self.frappe.db.get_value.side_effect = [self.frappe.session.user, None]
        created = Mock()
        self.frappe.get_doc.return_value = created
        self.assertEqual(self.receiver.enroll_main_cash_pin("128459"), {"enrolled": True})
        self.assertEqual(self.frappe.db.get_value.call_args_list[0].args[:2],
                         ("User", self.frappe.session.user))
        self.assertTrue(self.frappe.db.get_value.call_args_list[0].kwargs["for_update"])
        created.insert.assert_called_once_with(ignore_permissions=True)
        self.frappe.db.get_value.side_effect = None
        created.must_reset = 0
        with self.assertRaises(ValueError):
            self.receiver.enroll_main_cash_pin("192865")
        created.save.assert_not_called()

    def test_enrollment_rejects_unscoped_users(self):
        self.frappe.session.user = "not-synthetic@example.invalid"
        with self.assertRaises(PermissionError):
            self.receiver.enroll_main_cash_pin("128459")
        self.frappe.get_doc.assert_not_called()

    def test_single_receipt_and_replay_rejected(self):
        result = self.receiver.receive_main_cash("drop-1", "5000.00", "dummy")
        self.frappe.get_doc.assert_called_once_with("Cash Transfer", "drop-1", for_update=True)
        self.auth._check_user_pin.assert_called_once_with(self.frappe.session.user, "dummy", "Sarawat Park UAT")
        self.assertEqual(result, {"name": "drop-1", "status": "Received"})
        self.assertEqual(self.doc.received_by, self.frappe.session.user)
        with self.assertRaises(ValueError):
            self.receiver.receive_main_cash("drop-1", "5000", "dummy")
        self.doc.save.assert_called_once_with(ignore_permissions=True)


if __name__ == "__main__":
    unittest.main()
