# Copyright (c) 2026, HeyKoala and contributors
# For license information, please see license.txt

"""Verify the real deposit presentation helper without a Frappe test site."""

import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


def _load_deposit():
	frappe = ModuleType("frappe")
	utils = ModuleType("frappe.utils")
	frappe._ = lambda text: text
	frappe.get_all = Mock()
	utils.flt = lambda value, precision=None: round(float(value or 0), precision) if precision is not None else float(value or 0)
	path = Path(__file__).resolve().parents[1] / "deposit.py"
	spec = importlib.util.spec_from_file_location("_kamra_deposit_presentation_test", path)
	module = importlib.util.module_from_spec(spec)
	with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils}):
		spec.loader.exec_module(module)
	return module


class DepositPresentationTests(unittest.TestCase):
	def setUp(self):
		self.deposit = _load_deposit()
		self.res = SimpleNamespace(name="TEST-RESERVATION", property="TEST-PROPERTY", status="Checked Out")
		self.folio = SimpleNamespace(name="TEST-FOLIO", status="Closed", balance=0)
		self.row = SimpleNamespace(
			name="TEST-DEPOSIT", status="Withheld", required_amount=5000,
			collected_amount=5000, withheld_amount=5000, refunded_amount=0,
			balance=0, reason="Applied to the bill at check-out",
		)

	def test_application_is_separate_from_the_stored_total(self):
		frappe = self.deposit.frappe
		frappe.db = SimpleNamespace(get_value=Mock(side_effect=[self.row, self.folio]))
		frappe.get_all.side_effect = [[], [], [SimpleNamespace(name="TEST-LEDGER", debit=5000)], []]
		with patch.object(self.deposit, "_has_doctype", return_value=True), patch.object(
			self.deposit, "_policy_amount", return_value=5000
		):
			result = self.deposit.deposit_state(self.res)
		self.assertEqual(result["applied_to_bill"], 5000)
		self.assertEqual(result["withheld"], 5000)
		self.assertEqual(result["status"], "Withheld")
		self.assertFalse(result["can_withhold"])
		self.assertFalse(result["can_refund"])
		applied_query = frappe.get_all.call_args_list[2].kwargs["filters"]
		self.assertEqual(applied_query["folio"], self.folio.name)
		self.assertEqual(applied_query["ledger"], "Deposit")
		self.assertEqual(applied_query["source_doctype"], "Security Deposit")
		self.assertEqual(applied_query["source_name"], self.row.name)
		self.assertEqual(applied_query["property"], self.res.property)
		self.assertEqual(applied_query["description"], "Deposit applied to the bill")

	def test_partial_damage_remains_separate(self):
		self.deposit.frappe.get_all.side_effect = [[SimpleNamespace(name="TEST-LEDGER", debit=4000)], []]
		applied = self.deposit._deposit_applied_to_bill(self.res, self.folio, self.row)
		self.assertEqual(applied, 4000)
		self.assertEqual(self.row.withheld_amount - applied, 1000)

	def test_reversal_reduces_the_displayed_amount(self):
		self.deposit.frappe.get_all.side_effect = [
			[SimpleNamespace(name="TEST-LEDGER", debit=5000)],
			[SimpleNamespace(reversal_of="TEST-LEDGER", credit=1300)],
		]
		self.assertEqual(self.deposit._deposit_applied_to_bill(self.res, self.folio, self.row), 3700)

	def test_malformed_history_cannot_exceed_the_recorded_total(self):
		self.deposit.frappe.get_all.side_effect = [[SimpleNamespace(name="TEST-LEDGER", debit=10000)], []]
		self.assertEqual(self.deposit._deposit_applied_to_bill(self.res, self.folio, self.row), 5000)

	def test_damage_only_does_not_infer_bill_application_from_status(self):
		self.deposit.frappe.get_all.return_value = []
		self.assertEqual(self.deposit._deposit_applied_to_bill(self.res, self.folio, self.row), 0)

	def test_no_ledger_read_for_funds_still_held(self):
		self.row.withheld_amount = 0
		self.assertEqual(self.deposit._deposit_applied_to_bill(self.res, self.folio, self.row), 0)
		self.deposit.frappe.get_all.assert_not_called()
