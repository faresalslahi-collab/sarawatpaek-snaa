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

    def test_discount_sources_are_not_interchangeable(self):
        categories=self.env["_categories"]
        price=self.price(self.row,7500)
        self.assertEqual(categories(price,False,True),dict(campaign=False,offer=0,exception=7500,unclassified=0))
        self.assertEqual(categories(price,False,False)["unclassified"],7500)
        self.assertIsNone(categories(price,True,True)["offer"])
        price.update(reception=0,official=30000,net=19000,extra=1000)
        self.assertEqual(categories(price,True,True)["offer"],10000)
        self.assertEqual(categories(price,False,True)["offer"],0)
        price["official"]=None
        self.assertIsNone(categories(price,True,True)["offer"])

    def test_snapshot_only_new_dates_preserves_history(self):
        tree=ast.parse(Path("kamra/sarawat_report_tariff.py").read_text())
        tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef)]
        db=Mock()
        db.get_value.return_value=15000
        env=dict(frappe=Row(local=Row(site="official"),db=db),OFFICIAL="official",PROPERTY="p")
        exec(compile(tree,"snapshot","exec"),env)
        class Doc(dict):
            __getattr__=dict.get
            __setattr__=dict.__setitem__
        old=Doc(night_rates=[Doc(stay_date="1",report_tariff=12000),Doc(stay_date="2")])
        nights=[Doc(stay_date=str(i),rate=8000,hand_price=8000,report_tariff=111) for i in range(1,4)]
        doc=Doc(get_doc_before_save=lambda:old,night_rates=nights,property="p",room_type="r")
        env["remember"](doc)
        self.assertEqual([n.report_tariff for n in nights],[12000,None,15000])
        self.assertTrue(all(n.rate==8000 and n.hand_price==8000 for n in nights))
        self.assertFalse(db.set_value.called)
        doc.property="other"
        db.reset_mock()
        env["remember"](doc)
        self.assertFalse(db.mock_calls)
