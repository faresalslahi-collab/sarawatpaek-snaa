import ast
import unittest
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace


class Majlis705(unittest.TestCase):
    def test_tariff_and_cap(self):
        source = Path(__file__).resolve().parents[1] / "kamra/sarawat_reception_discount.py"
        tree = ast.parse(source.read_text())
        tree.body = [n for n in tree.body if isinstance(n, ast.Assign) or
                     getattr(n, "name", None) in ("validate_discount_amount", "_special_double", "_max_discount", "policy_options")]
        def reject(message):
            raise ValueError(message)
        ns = dict(Decimal=Decimal, InvalidOperation=InvalidOperation, frappe=SimpleNamespace(throw=reject),
                  _=str, flt=float, is_scoped_receptionist=lambda p: True)
        exec(compile(tree, str(source), "exec"), ns)
        validate = ns["validate_discount_amount"]
        for amount in (0, 1, 7500, 10000):
            self.assertEqual(validate(amount, 30000, "PMJ-705"), amount)
        for amount in (-1, 10001, "4.5", "NaN"):
            with self.assertRaises(ValueError):
                validate(amount, 30000, "PMJ-705")
        with self.assertRaises(ValueError):
            validate(10000, 30000, "VMJ-B")
        room = SimpleNamespace(room_type_code="PMJ-705", name="705", base_price=30000)
        policy = ns["policy_options"]("test", [room])
        self.assertEqual(policy["max_amounts"], {"705":10000})
        self.assertIn("705",policy["daily_majlis"])
