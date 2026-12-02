"""Checkout eligibility uses the same party resolver as native ERP posting."""

import ast
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get


class CheckoutBindingTests(unittest.TestCase):
    def setUp(self):
        api = Path(__file__).resolve().parents[1] / "api.py"
        fn = next(n for n in ast.parse(api.read_text()).body
                  if isinstance(n, ast.FunctionDef) and n.name == "_prepare_native_checkout_collection")
        self.calls = []
        self.conf = {
            "kamra_native_pos_room_enabled": 1,
            "kamra_native_folio_services": {"1000": {}},
            "kamra_finance_property": "HOTEL",
            "kamra_finance_company": "CO",
        }
        self.stay = Row(name="R-1", property="HOTEL", status="Checked In")
        self.folio = Row(name="F-1", reservation="R-1", guest="G-1", property="HOTEL",
                         folio_type="Guest", status="Open", creation="2026-12-02 10:00:00")
        self.prior = None
        self.match = {"company": "CO", "property": "HOTEL", "customer": "PARTY"}
        self.receipts = [{"folio": "F-1", "mode": "Cash", "amount": 50, "idempotency_key": "leg-1"}]

        def reject(message):
            raise ValueError(message)

        def value(doctype, key, fields, as_dict, for_update):
            self.assertTrue(as_dict and for_update)
            if doctype == "Folio":
                return Row({field: self.folio.get(field) for field in fields})
            return self.prior

        def resolve(row):
            self.calls.append(("resolve", row.name, row.guest))
            return self.match

        def mod(name, **items):
            m = types.ModuleType(name)
            m.__dict__.update(items)
            return m

        self.imports = {
            "kamra.crs": mod("kamra.crs", assert_property_access=lambda p: self.calls.append(("access", p))),
            "kamra.folio": mod("kamra.folio", post_remaining_nights=lambda r: self.calls.append(("nights", r.name))),
            "kamra_erpnext_integration.folio_binding": mod("kamra_erpnext_integration.folio_binding", for_folio=resolve),
        }
        context = {
            "frappe": types.SimpleNamespace(conf=self.conf, db=types.SimpleNamespace(get_value=value),
                                           get_doc=lambda *a, **k: self.stay, throw=reject),
            "_": lambda s: s,
            "_pin_guard": lambda f, pin: self.calls.append(("pin", f)),
            "flt": lambda val, precision: round(float(val), precision),
        }
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(api), "exec"), context)
        self.prepare = context[fn.name]

    def run_checkout(self):
        with patch.dict(sys.modules, self.imports):
            return self.prepare("R-1", self.receipts, None)

    def test_fixed_party_when_policy_is_off(self):
        self.conf["kamra_finance_approved_folios"] = {"F-1": self.match}
        self.assertFalse(self.run_checkout())
        self.assertNotIn(("resolve", "F-1", "G-1"), self.calls)
        self.assertIn(("nights", "R-1"), self.calls)

    def test_new_stay_uses_the_policy_resolver(self):
        self.conf["kamra_finance_immediate_settlement"] = {"property": "HOTEL"}
        self.assertFalse(self.run_checkout())
        self.assertEqual(self.calls, [("access", "HOTEL"), ("resolve", "F-1", "G-1"),
                                      ("pin", "F-1"), ("nights", "R-1")])

    def test_wrong_stay_never_calls_party_resolver(self):
        self.conf["kamra_finance_immediate_settlement"] = {"property": "HOTEL"}
        self.folio["reservation"] = "OTHER"
        with self.assertRaisesRegex(ValueError, "approved guest folio"):
            self.run_checkout()
        self.assertEqual(self.calls, [("access", "HOTEL")])

    def test_no_party_blocks_folio_before_receipt(self):
        self.conf["kamra_finance_immediate_settlement"] = {"property": "HOTEL"}
        self.match = None
        with self.assertRaisesRegex(ValueError, "approved guest folio"):
            self.run_checkout()
        self.assertNotIn(("nights", "R-1"), self.calls)

    def test_replay_uses_original_amount_and_does_not_post_again(self):
        self.conf["kamra_finance_immediate_settlement"] = {"property": "HOTEL"}
        self.prior = Row(payment_kind="Payment", mode="Cash", amount=50, reference=None)
        self.assertTrue(self.run_checkout())
        self.assertNotIn(("nights", "R-1"), self.calls)
        self.receipts[0]["amount"] = 51
        with self.assertRaisesRegex(ValueError, "original request"):
            self.run_checkout()


if __name__ == "__main__":
    unittest.main()
