"""Mocked regression checks for isolated grocery reference-only migration."""
import copy
import importlib
import sys
import types
import unittest
from unittest.mock import patch

from test_sarawat_posnext_catalog_final import Fake, Doc, Record, PROPERTY
from kamra.patches.v48.sarawat_posnext_grocery_reference_data import ROWS

MODULE="kamra.patches.v48.sarawat_posnext_grocery_reference_final"


class GroceryDoc(Doc):
    def append(self,key,row):
        self[key].append(Record(row))
    def save(self):
        f=self._service
        if f.fail_at is not None and f.inserts==f.fail_at:
            raise RuntimeError("synthetic save failure")
        assert self.doctype=="Item"
        f.docs["Item"][self.name]=Record(self)
        f.inserts+=1
        return self


class GroceryFake(Fake):
    def __init__(self):
        super().__init__()
        self.docs["GL Entry"]={}
        self.docs["Item Group"]["أصناف البقالة"]=Record(name="أصناف البقالة",is_group=0)
        for code,name,stock,sell,base,extra,buy,old_date,rate in ROWS:
            self.docs["Item"][code]=Record(doctype="Item",name=code,item_code=code,item_name=name,
               item_group="أصناف البقالة",stock_uom=stock,disabled=0,is_stock_item=1,
               is_purchase_item=1,is_sales_item=sell,uoms=[Record(uom=u,conversion_factor=v) for u,v in base])
            if rate is not None:
                key="sale-"+code
                self.docs["Item Price"][key]=Record(name=key,item_code=code,price_list="Standard Selling",
                    price_list_rate=rate,uom=stock,currency="YER",valid_from="2026-10-01")
            # An existing buying price must be preserved whether or not it matches.
            if len(self.docs["Item Price"])%3==0:
                key="buy-"+code
                self.docs["Item Price"][key]=Record(name=key,item_code=code,price_list="Standard Buying",
                    price_list_rate="12345",uom=stock,currency="YER",valid_from="2026-10-01")
        self.db.count=lambda dt,filters:len(self.docs[dt])
    def get_doc(self,dt,name=None):
        return GroceryDoc(self,dt) if isinstance(dt,dict) else GroceryDoc(self,self.docs[dt][name])


class TestGroceryReference(unittest.TestCase):
    def setUp(self):
        self.f=GroceryFake()
        scope=types.ModuleType("kamra.sarawat_finance_scope")
        scope.PROPERTY=PROPERTY
        self.patch=patch.dict(sys.modules,{"frappe":self.f,"kamra.sarawat_finance_scope":scope})
        self.patch.start()
        sys.modules.pop(MODULE,None)
        self.m=importlib.import_module(MODULE)
    def tearDown(self):
        sys.modules.pop(MODULE,None)
        self.patch.stop()
    def test_reference_and_replay(self):
        old=copy.deepcopy(self.f.docs)
        self.m.execute()
        self.assertEqual(len(self.f.docs["Item"]),60)
        self.assertEqual(sum(len(x.uoms) for x in self.f.docs["Item"].values()),
                         sum(len(r[4]) for r in ROWS)+57)
        ref=[d for d in self.f.docs["Item Price"].values() if d.price_list==self.m.REFERENCE]
        self.assertEqual(len(ref),60)
        self.assertEqual(self.f.inserts,118)
        for k,v in old["Item Price"].items(): self.assertEqual(self.f.docs["Item Price"][k],v)
        self.assertFalse(self.f.docs["Stock Ledger Entry"])
        self.assertFalse(self.f.docs["GL Entry"])
        self.assertEqual(self.f.docs["Item"]["اقفال رقم 64"],old["Item"]["اقفال رقم 64"])
        first=copy.deepcopy(self.f.docs)
        self.m.execute()
        self.assertEqual(self.f.inserts,118)
        self.assertEqual(first,self.f.docs)
    def test_wrong_site(self):
        self.f.local.site="sarawatpark-official.nvi.frappe.cloud"
        self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_wrong_property(self):
        self.f.conf["kamra_finance_property"]="Other"
        with self.assertRaisesRegex(ValueError,"scope"):self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_existing_conversion_conflict(self):
        r=next(r for r in ROWS if r[5])
        self.f.docs["Item"][r[0]].uoms.append(Record(uom=r[5][0][0],conversion_factor="999"))
        with self.assertRaisesRegex(ValueError,"conversion conflict"):self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_default_unit_or_flags_changed(self):
        r=ROWS[0]
        self.f.docs["Item"][r[0]]["purchase_uom"]="باكت"
        with self.assertRaisesRegex(ValueError,"flags or default units"):self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_selling_price_conflict(self):
        r=next(r for r in ROWS if r[-1] is not None)
        self.f.docs["Item Price"]["sale-"+r[0]]["price_list_rate"]="9999999"
        with self.assertRaisesRegex(ValueError,"selling price differs"):self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_rollback_on_save_failure(self):
        old=copy.deepcopy(self.f.docs)
        self.f.fail_at=30
        with self.assertRaises(RuntimeError):self.m.execute()
        self.assertEqual(self.f.docs,old)
        self.assertEqual(self.f.db.rollbacks,1)
    def test_reference_list_collision(self):
        self.f.docs["Price List"][self.m.REFERENCE]=Record(currency="USD",buying=1,selling=0,enabled=1)
        with self.assertRaisesRegex(ValueError,"price-list collision"):self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_reference_price_collision(self):
        r=ROWS[0]
        self.f.docs["Item Price"]["ref-other"]=Record(name="ref-other",item_code=r[0],price_list=self.m.REFERENCE,
                price_list_rate="3",uom=r[2],currency="YER",valid_from=self.m.START)
        with self.assertRaisesRegex(ValueError,"reference price collision"):self.m.execute()
        self.assertEqual(self.f.inserts,0)
    def test_missing_uom(self):
        self.f.docs["UOM"]["كرتون"]["enabled"]=0
        with self.assertRaisesRegex(ValueError,"disabled UOM"):self.m.execute()
        self.assertEqual(self.f.inserts,0)

if __name__=="__main__":
    unittest.main()
