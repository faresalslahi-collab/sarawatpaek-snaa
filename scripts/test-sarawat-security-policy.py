"""Isolated regression contract for Sarawat's prospective security policy."""
import ast
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import patch

PROPERTY = "فندق ومنتجع السروات بارك"
FINAL = "sarawatpark-final.frappe.cloud"
UAT = "sarawatpark-test.nvi.frappe.cloud"
ROOT = Path(__file__).resolve().parents[1]


def load_functions(path, namespace, *names):
    nodes = ast.parse((ROOT / path).read_text()).body
    chosen = []
    for node in nodes:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            node.decorator_list = []
            chosen.append(node)
    assert len(chosen) == len(names)
    exec(compile(ast.Module(body=chosen, type_ignores=[]), path, "exec"), namespace)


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
        self.deposit = ModuleType("kamra.deposit")
        self.env = self.deposit.__dict__
        self.env.update(frappe=self.frappe, _=lambda x: x, flt=lambda n: float(n or 0),
                        _has_doctype=lambda: True, COLLECT_STATUSES=("Checked In",),
                        REFUND_REASON="Security deposit refund", WITHHOLD_PREFIX="Damage",
                        _reservation=lambda _: self.res)
        load_functions("kamra/deposit.py", self.env, "_policy_amount",
                       "security_collection_disabled", "assert_security_collection_enabled",
                       "deposit_state", "collect_deposit")
        self.api = dict(self.env, _pin_guard=lambda *args: None)
        load_functions("kamra/api.py", self.api, "add_folio_payment")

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

    def test_refuse_both_room_receipt_entry_points_before_writes(self):
        with self.assertRaisesRegex(Refused, "collection is disabled"):
            self.deposit.collect_deposit(self.res.name, 5000)
        with patch.dict("sys.modules", {"kamra.deposit": self.deposit}):
            with self.assertRaisesRegex(Refused, "collection is disabled"):
                self.api["add_folio_payment"](self.folio.name, "Cash", 5000, kind="Security Deposit")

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

    def test_advance_still_controls_checkin_step(self):
        self.existing()
        api = ModuleType("kamra.api")
        api._deposit_state = lambda _: {"due": 2500, "can_take": True}
        self.deposit.deposit_satisfied = lambda _: True
        load_functions("kamra/checkin.py", self.env, "_deposit")
        with patch.dict("sys.modules", {"kamra.api": api, "kamra.deposit": self.deposit}):
            step = self.env["_deposit"](self.res)
            self.assertTrue(step["applies"])
            self.assertEqual(step["advance_due"], 2500)
            self.assertEqual(step["security_due"], 0)
            api._deposit_state = lambda _: {"due": 0, "can_take": False}
            self.assertFalse(self.env["_deposit"](self.res)["applies"])


if __name__ == "__main__":
    unittest.main()
