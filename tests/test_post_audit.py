"""Checks for the read-only review of completed business days."""
import ast
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as Row
import unittest
from unittest.mock import Mock


class PostAudit(unittest.TestCase):
    def setUp(self):
        tree = ast.parse(Path("kamra/sarawat_post_audit.py").read_text())
        self.calls = {n.func.attr for n in ast.walk(tree)
                      if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef)]
        self.frappe = Mock()
        self.env = dict(frappe=self.frappe, CACHE="test", PROPERTY="p", COMPANY="c",
                        getdate=str, now_datetime=datetime.now, _money=lambda v: Decimal(str(v or 0)))
        exec(compile(tree, "review", "exec"), self.env)
        self.books = dict(verified=True, pending=0, unknown=0, other=0,
                          groups={k:dict(state="equal", amount=0)
                                  for k in ("rooms","majlis","hall","tickets")})
        self.env.update(_books=lambda p:self.books, _night_checks=lambda p:[],
                        _payments=lambda p:[], _proof=lambda p, a:{})

    def test_no_execution_or_current_day(self):
        self.assertFalse(self.calls & {"insert","save","commit","submit","delete","cancel","enqueue","send"})
        self.assertEqual(self.env["review"](["20"]), [])
        self.assertEqual(self.env["review"](["20","19"], "20"), [])
        self.env["_scope"] = lambda:False
        self.env["tick"]()
        self.assertFalse(self.frappe.mock_calls)

    def test_missing_on_both_sides(self):
        self.env["_night_checks"] = lambda p:[Row(unit="612",qty=0,rate=10000,charged=None)]
        self.assertIn("612", self.env["_check"]("20")["issues"][0])

    def test_unlinked_and_duplicates(self):
        self.books["groups"]["rooms"].update(state="review",delta=0,unlinked=1)
        self.env["_night_checks"] = lambda p:[Row(unit="708",qty=2,rate=6000,charged=12000)]
        self.assertEqual(len(self.env["_check"]("20")["issues"]),2)

    def test_advance_not_income(self):
        self.env["_payments"] = lambda p:[Row(name="a",amount=8000,unit="707")]
        self.env["_proof"] = lambda p, a:{"a":"pending"}
        result = self.env["_check"]("20")
        self.assertEqual((result["advances"],result["settled"],result["revenue"]),(8000,0,0))
        self.assertTrue(result["pending"])
        self.env["_proof"] = lambda p, a:{"a":"matched"}
        self.assertEqual(self.env["_check"]("20")["settled"],8000)

    def test_unverified_never_green(self):
        self.books["verified"] = False
        self.assertTrue(self.env["_safe"]("20")["issues"])

    def test_previous_unresolved_survives_next_close(self):
        self.frappe.cache.get_value.return_value = None
        self.env["_safe"] = lambda day:dict(day=day,issues=[],pending=["707"] if day=="18" else [])
        rows = self.env["review"](["21","20","19","18","18"])
        self.assertEqual([r["day"] for r in rows],["20","18"])
