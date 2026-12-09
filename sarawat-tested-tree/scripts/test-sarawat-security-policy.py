"""Isolated regression contract for Sarawat's prospective security policy."""
import ast
import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
import unittest
import sys
from unittest.mock import patch

PROPERTY = "فندق ومنتجع السروات بارك"
FINAL = "sarawatpark-final.frappe.cloud"
UAT = "sarawatpark-test.nvi.frappe.cloud"
ROOT = Path(__file__).resolve().parents[1]


def function_source(path, name):
    source = (ROOT / path).read_text()
    node = next(n for n in ast.parse(source).body
                if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(source, node)


class Refused(Exception):
    pass


class SecurityPolicyTest(unittest.TestCase):
    def setUp(self):
        self.amount = 0
        self.row = None
        self.payments = []
        self.frappe = NS(local=NS(site=FINAL), throw=self.refuse,
                         get_cached_value=lambda *args: self.amount,
                         get_doc=lambda *args: self.folio, db=NS(get_value=self.get_value),
                         get_all=lambda doctype, **kw: self.payments if doctype == "Folio Payment" else [])
        self.folio = NS(name="FOLIO-test", property=PROPERTY, status="Open", balance=-5000)
        self.res = NS(name="RES-test", property=PROPERTY, status="Checked In")
        frappe = ModuleType("frappe")
        frappe.__dict__.update(vars(self.frappe), _=lambda x: x)
        utils = ModuleType("frappe.utils")
        utils.flt = lambda n: float(n or 0)
        spec = importlib.util.spec_from_file_location("sarawat_deposit_under_test", ROOT / "kamra/deposit.py")
        self.deposit = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils}):
            spec.loader.exec_module(self.deposit)
        self.deposit._has_doctype = lambda: True
        self.deposit._reservation = lambda _: self.res

    def get_value(self, doctype, *args, **kwargs):
        return self.row if doctype == "Security Deposit" else self.folio

    def refuse(self, message):
        raise Refused(message)

    def existing(self, collected=0, balance=0):
        self.row = NS(name="DEP-test", status="Held" if collected else "Required",
                      required_amount=5000, collected_amount=collected,
                      withheld_amount=0, refunded_amount=0, balance=balance, reason=None)

    def test_scope(self):
        enabled = self.deposit.security_collection_disabled
        self.assertTrue(enabled(PROPERTY))
        self.assertFalse(enabled("Different property"))
        self.frappe.local.site = UAT
        self.assertTrue(enabled(PROPERTY))
        self.frappe.local.site = "other.example"
        self.assertFalse(enabled(PROPERTY))
        self.frappe.local.site = FINAL
        self.amount = 5000
        self.assertFalse(enabled(PROPERTY))

    def test_collection_refused_and_folio_guard_precedes_payment_write(self):
        with self.assertRaisesRegex(Refused, "collection is disabled"):
            self.deposit.collect_deposit(self.res.name, 5000)
        writer = function_source("kamra/api.py", "add_folio_payment")
        guard = 'if kind == "Security Deposit":\n\t\tfrom kamra.deposit import assert_security_collection_enabled'
        self.assertIn(guard, writer)
        self.assertLess(writer.index("assert_security_collection_enabled(doc.property)"),
                        writer.index('doc.append("payments"'))

    def test_no_money_hidden_but_history_and_checkout_block_retained(self):
        self.existing()
        state = self.deposit.deposit_state(self.res)
        self.assertTrue(state["hide_from_workflow"])
        self.assertFalse(state["can_collect"])
        self.assertFalse(state["can_waive"])
        self.existing(5000, 5000)
        state = self.deposit.deposit_state(self.res)
        self.assertFalse(state["hide_from_workflow"])
        self.assertFalse(state["can_collect"])
        self.assertTrue(state["blocks_checkout"])
        self.assertTrue(state["can_refund"])

    def test_checkin_keeps_advance_due_condition(self):
        source = function_source("kamra/checkin.py", "_deposit")
        self.assertIn('not sec.get("hide_from_workflow")', source)
        self.assertIn('sec_applies or adv_due > 0.009', source)
        self.assertIn('"advance_due": adv_due', source)


if __name__ == "__main__":
    unittest.main()
