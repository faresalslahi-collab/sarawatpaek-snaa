import ast
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as Row
import unittest
from unittest.mock import Mock


class Rentals(unittest.TestCase):
    def setUp(self):
        tree = ast.parse(Path("kamra/sarawat_rentals.py").read_text())
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef)]
        for f in tree.body:
            f.decorator_list = []
        self.env = dict(Decimal=Decimal, _money=lambda x:Decimal(str(x or 0)),
                        _max_discount=lambda price, code:price/4)
        exec(compile(tree, "rentals", "exec"), self.env)
        self.row = Row(lines=1, occupied=True, rental=22500, discount=7500, tariff=30000,
                       code="DLUX", nightly=22500, offered=7500)
        self.price = self.env["_pricing"]
        self.tree = tree

    def test_discount_once(self):
        x = self.price(self.row,7500)
        self.assertEqual((x["official"],x["net"],x["reception"],x["extra"]),(30000,15000,7500,7500))
        self.assertTrue(x["warning"])
        self.assertFalse(self.price(self.row,0)["warning"])

    def test_payment_only(self):
        self.row.lines = 0
        self.row.occupied = False
        x = self.price(self.row,0)
        self.assertIsNone(x["net"])
        self.assertIsNone(x["official"])

    def test_unposted(self):
        self.row.lines = 0
        x = self.price(self.row,0)
        self.assertFalse(x["posted"])
        self.assertEqual(x["net"],22500)
        self.assertIsNone(self.price(self.row,1000)["net"])

    def test_no_fake_tariff(self):
        self.row.tariff = self.row.discount = 0
        self.assertIsNone(self.price(self.row,0)["official"])

    def test_read_only(self):
        calls={n.func.attr for n in ast.walk(self.tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(calls & {"save","submit","commit","set_value","insert","delete","enqueue","send"})
        self.env["_guard"]=Mock(side_effect=PermissionError)
        with self.assertRaises(PermissionError):
            self.env["report"]("other")

    def test_comparison_separates_unavailable_income_from_real_zero(self):
        from unittest.mock import patch
        import sys
        db = Mock()
        db.sql.return_value = [("rent", 43000), ("majlis",None)]
        self.env.update(frappe=Row(conf={"kamra_native_folio_services":{"1000":{"income_account":"rent"}},
            "kamra_native_private_majlis_revenue":{"mapping":{"income_account":"majlis"}}},
            db=db,PermissionError=PermissionError),COMPANY="house",ROOM_CODES={"DBL"})
        activity = Mock(return_value={"receipts":{k:{"total":100} for k in ("rooms","majlis","hall")}})
        with patch.dict(sys.modules,{"kamra.sarawat_activity":Row(activity=activity)}):
            values=self.env["_comparison"]("p","2026-12-24","2026-12-30")["values"]
            self.assertEqual(values["rooms"],dict(earned=43000,paid=100))
            self.assertEqual(values["majlis"]["earned"],0)
            self.assertIsNone(values["hall"]["earned"])
            db.sql.side_effect=PermissionError
            with self.assertRaises(PermissionError):
                self.env["_comparison"]("p","2026-12-24","2026-12-30")
