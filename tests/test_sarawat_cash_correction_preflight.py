"""Test preflight source binding without any live data or connection."""
import sys
import unittest
from types import SimpleNamespace, ModuleType
from unittest.mock import patch

from kamra.sarawat_cash_correction_preflight import preview_unbilled_cash_advance


class Row(SimpleNamespace):
    def get(self, key):
        return getattr(self, key, None)

    def check_permission(self, kind):
        assert kind == "read"


class CashCorrectionPreflightTest(unittest.TestCase):
    def setUp(self):
        day = "2000-01-01"
        self.pay = Row(name="ADV-A", amount=25000, payment_kind="Advance",
                       mode="Cash", reference="deposit:RES-A", posting_date=day)
        self.txn = Row(name="CASH-A", property="UAT", folio="FOL-A", kind="Payment",
                       mode="Cash", reference=self.pay.reference, amount=25000,
                       business_date=day, session="TILL-A")
        self.till = Row(property="UAT", business_date=day, status="Open", cashier="FIN-A")
        self.marker = Row(journal_entry="JV-A", status="Posted", company="CO", source_property="UAT",
                          review_reason="Held receipt: CASH-A")
        self.journal = Row(name="JV-A", company="CO", posting_date=day, docstatus=1,
                           user_remark="Kamra held funds: CASH-A", accounts=[
            Row(account="CASH", debit_in_account_currency=25000, credit_in_account_currency=0),
            Row(account="ADV", debit_in_account_currency=0, credit_in_account_currency=25000),
        ])
        self.docs = {
            ("Folio", "FOL-A"): Row(name="FOL-A", property="UAT", status="Open",
                                   folio_type="Guest", charges=[], payments=[self.pay],
                                   reservation="RES-A"),
            ("Reservation", "RES-A"): Row(name="RES-A", property="UAT", status="Checked In",
                                          advance_paid=25000, amount_after_tax=18000),
            ("Cashier Transaction", "CASH-A"): self.txn,
            ("Cashier Session", "TILL-A"): self.till,
            ("Journal Entry", "JV-A"): self.journal,
        }
        self.applied = False
        self.frappe = ModuleType("frappe")
        self.frappe.conf = {"sarawat_cash_correction_uat": 1, "kamra_finance_company": "CO",
            "kamra_finance_property": "UAT", "kamra_native_room_receipt_accounts": {
                "cashiers": {"FIN-A": "CASH"}}, "kamra_native_folio_liabilities": {"Advance": "ADV"}}
        self.frappe.only_for = lambda r: self.assertEqual(r, "System Manager")
        self.frappe.get_doc = lambda *args: self.docs[args]
        self.frappe.db = Row(get_value=self.get_marker, exists=lambda *_: self.applied)
        self.frappe.get_all = lambda *_, **kw: [
            Row(ledger=p, debit=d, credit=c, reversal_of=None)
            for p, d, c in [("Deposit", 0, 25000), ("Deposit", 25000, 0), ("Guest", 0, 25000)]
        ]
        bd = ModuleType("kamra.business_date")
        bd.get_business_date = lambda _: day
        base = ModuleType("kamra_erpnext_integration")
        posting = ModuleType("kamra_erpnext_integration.pos_posting_review")
        posting.source_key = lambda *args: ":".join(args)
        self.addCleanup(patch.stopall)
        patch.dict(sys.modules, {"frappe": self.frappe, bd.__name__: bd,
                                 base.__name__: base, posting.__name__: posting}).start()

    def get_marker(self, doctype, filters, *_args, **_kwargs):
        self.assertEqual(doctype, "Kamra Posting Record")
        self.assertEqual(filters["source_key"], "CO:UAT:held-receipt:ADV-A")
        return self.marker

    def test_reconciled_same_drawer_same_journal_and_zero_due(self):
        p = self.preview()
        self.assertEqual(p["till_delta"], -700000)
        self.assertEqual(p["checkout_balance"], 0)
        self.assertEqual(p["physical_cash_to_move"], 0)
        self.assertEqual(self.txn.amount, 25000)

    def test_refuse_receipt_applied_in_erp_already(self):
        self.applied = True
        with self.assertRaisesRegex(ValueError, "still hold unapplied"):
            self.preview()

    def test_refuse_wrong_same_amount_reference(self):
        self.txn.reference = "deposit:OTHER"
        with self.assertRaisesRegex(ValueError, "cash receipt"):
            self.preview()

    def test_refuse_closed_drawer(self):
        self.till.status = "Closed"
        with self.assertRaisesRegex(ValueError, "open cashier"):
            self.preview()

    def test_refuse_default_configuration(self):
        self.frappe.conf.pop("sarawat_cash_correction_uat")
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.preview()

    def preview(self):
        return preview_unbilled_cash_advance("FOL-A", "ADV-A", "CASH-A", 18000)
