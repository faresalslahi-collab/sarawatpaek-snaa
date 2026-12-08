"""Prove that the staging rehearsal always rolls back and cannot run live."""
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kamra.sarawat_cash_correction_uat import exercise_unbilled_cash_advance


class CashCorrectionRehearsalTest(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.frappe = SimpleNamespace(db=self.db,
            local=SimpleNamespace(site="sarawatpark-test.nvi.frappe.cloud"),
            conf={"sarawat_cash_correction_uat": 1}, only_for=Mock())
        self.addCleanup(patch.stopall)
        patch.dict(sys.modules, {"frappe": self.frappe}).start()
        self.inner = patch(
            "kamra.sarawat_cash_correction_uat._exercise", return_value={"verified": True}
        ).start()

    def test_successful_exercise_always_rolls_back(self):
        self.assertEqual(self.rehearse(), {"verified": True})
        self.frappe.only_for.assert_called_once_with("System Manager")
        self.db.rollback.assert_called_once_with(
            save_point=self.db.savepoint.call_args.args[0])
        self.db.commit.assert_not_called()

    def test_failed_exercise_always_rolls_back(self):
        self.inner.side_effect = RuntimeError("ERP submit did not pass")
        with self.assertRaisesRegex(RuntimeError, "ERP submit"):
            self.rehearse()
        self.db.rollback.assert_called_once_with(
            save_point=self.db.savepoint.call_args.args[0])
        self.db.commit.assert_not_called()

    def test_not_available_on_any_other_site_even_with_flag(self):
        self.frappe.local.site = "production.invalid"
        with self.assertRaisesRegex(ValueError, "isolated site"):
            self.rehearse()
        self.db.savepoint.assert_not_called()
        self.inner.assert_not_called()

    def rehearse(self):
        return exercise_unbilled_cash_advance("FOL", "ADV", "CASH", 18000)
