"""Isolated tests for Final-only reference catalog migration (not a live DB)."""
import copy
import importlib
import sys
import types
import unittest
from unittest.mock import patch

MODULE = "kamra.patches.v48.sarawat_posnext_shisha_catalog_final"
PROPERTY = "فندق ومنتجع السروات بارك"


class Record(dict):
    def __getattr__(self, key):
        return self.get(key)


class Database:
    def __init__(self, service):
        self.service = service
        self.saved = None
        self.rollbacks = 0

    def exists(self, dt, criteria):
        return bool(self.service.find(dt, criteria))

    def get_value(self, dt, criteria, field):
        rows = self.service.find(dt, criteria)
        return rows[0].get(field) if rows else None

    def savepoint(self, name):
        self.saved = copy.deepcopy(self.service.docs)

    def rollback(self, save_point):
        self.service.docs = self.saved
        self.rollbacks += 1


class Doc(Record):
    def __init__(self, service, row):
        super().__init__(row)
        object.__setattr__(self, "_service", service)

    def insert(self):
        f = self._service
        dt = self.doctype
        key = {"Item": self.item_code, "Price List": self.price_list_name,
               "Item Price": f"price-{len(f.docs['Item Price'])+1}"}[dt]
        if f.fail_at is not None and f.inserts == f.fail_at:
            raise RuntimeError("synthetic insertion failure")
        assert dt in ("Item", "Price List", "Item Price")
        assert not any(key in self for key in ("opening_stock", "valuation_rate", "standard_rate"))
        assert key not in f.docs[dt]
        row = Record(self)
        row["name"] = key
        if dt == "Item":
            row["uoms"] = [Record(x) for x in row["uoms"]]
        f.docs[dt][key] = row
        f.inserts += 1
        return row


class Fake(types.ModuleType):
    def __init__(self):
        super().__init__("frappe")
        self.local = types.SimpleNamespace(site="sarawatpark-final.frappe.cloud")
        self.conf = {"kamra_finance_company": "sarawatpark", "kamra_finance_property": PROPERTY}
        self.docs = {dt: {} for dt in ("Item", "Price List", "Item Price", "Stock Ledger Entry")}
        self.docs.update({
            "Property": {PROPERTY: Record(name=PROPERTY)},
            "Company": {"sarawatpark": Record(name="sarawatpark", default_currency="YER")},
            "Item Group": {"أصناف الشيش - اختبار POSNext": Record(name="أصناف الشيش - اختبار POSNext", is_group=0)},
            "UOM": {u: Record(name=u, enabled=1) for u in ("حبة", "باكت", "كرتون", "شدة", "عروسة", "كيلو", "نص كيلو", "ربع كيلو")},
        })
        self.inserts = 0
        self.fail_at = None
        self.db = Database(self)

    def find(self, dt, criteria):
        if isinstance(criteria, str):
            return [self.docs[dt][criteria]] if criteria in self.docs[dt] else []
        return [x for x in self.docs[dt].values() if all(x.get(k)==v for k,v in (criteria or {}).items())]

    def get_all(self, dt, filters=None, pluck=None, limit_page_length=None):
        out = self.find(dt, filters)
        return [x[pluck] for x in out[:limit_page_length]]

    def get_doc(self, dt, name=None):
        return Doc(self, dt) if isinstance(dt, dict) else self.docs[dt][name]


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.f = Fake()
        scope=types.ModuleType("kamra.sarawat_finance_scope")
        scope.PROPERTY=PROPERTY
        self.patch = patch.dict(sys.modules, {"frappe": self.f, "kamra.sarawat_finance_scope": scope})
        self.patch.start()
        sys.modules.pop(MODULE, None)
        self.m=importlib.import_module(MODULE)

    def tearDown(self):
        sys.modules.pop(MODULE, None)
        self.patch.stop()

    def test_insert_and_replay(self):
        self.m.execute()
        self.assertEqual(len(self.f.docs["Item"]), 65)
        self.assertEqual(len(self.f.docs["Item Price"]), 65)
        self.assertEqual(len(self.f.docs["Price List"]), 2)
        self.assertEqual(self.f.inserts, 132)
        self.assertEqual(sum(d.is_stock_item for d in self.f.docs["Item"].values()), 39)
        self.assertEqual(sum(d.is_sales_item for d in self.f.docs["Item"].values()), 26)
        self.assertFalse(self.f.docs["Stock Ledger Entry"])
        snapshot=copy.deepcopy(self.f.docs)
        self.m.execute()
        self.assertEqual(self.f.docs,snapshot)
        self.assertEqual(self.f.inserts,132)

    def test_wrong_site_no_write(self):
        self.f.local.site="sarawatpark-official.nvi.frappe.cloud"
        self.m.execute()
        self.assertEqual(self.f.inserts,0)

    def test_property_scope(self):
        self.f.conf["kamra_finance_company"]="wrong"
        with self.assertRaisesRegex(ValueError,"scope"): self.m.execute()
        self.assertEqual(self.f.inserts,0)

    def test_missing_unit(self):
        self.f.docs["UOM"].pop("كيلو")
        with self.assertRaisesRegex(ValueError,"unit"): self.m.execute()
        self.assertEqual(self.f.inserts,0)

    def test_stock_movement_conflict(self):
        self.f.docs["Stock Ledger Entry"]["x"]=Record(name="x",item_code=self.m.ROWS[0][0])
        with self.assertRaisesRegex(ValueError,"stock movement"): self.m.execute()
        self.assertEqual(self.f.inserts,0)

    def test_code_conflict_preserves_item(self):
        code,name,*_=self.m.ROWS[0]
        self.f.docs["Item"][code]=Record(name=code,item_code=code,item_name=name,item_group="Services")
        with self.assertRaisesRegex(ValueError,"item conflict"): self.m.execute()
        self.assertEqual(self.f.inserts,0)
        self.assertEqual(self.f.docs["Item"][code].item_group,"Services")

    def test_name_conflict(self):
        _,name,*_=self.m.ROWS[0]
        self.f.docs["Item"]["different"]=Record(name="different",item_code="different",item_name=name)
        with self.assertRaisesRegex(ValueError,"name conflict"): self.m.execute()
        self.assertEqual(self.f.inserts,0)

    def test_price_list_conflict(self):
        self.f.docs["Price List"][self.m.BUY]=Record(name=self.m.BUY,currency="USD",enabled=1,buying=1,selling=0)
        with self.assertRaisesRegex(ValueError,"price list collision"): self.m.execute()
        self.assertEqual(self.f.inserts,0)

    def test_price_conflict_after_replay(self):
        self.m.execute()
        price = next(iter(self.f.docs["Item Price"].values()))
        price["price_list_rate"]="1"
        with self.assertRaisesRegex(ValueError,"price conflict"): self.m.execute()
        self.assertEqual(self.f.inserts,132)

    def test_rollback_if_any_insert_fails(self):
        self.f.fail_at=78
        before=copy.deepcopy(self.f.docs)
        with self.assertRaisesRegex(RuntimeError,"insertion failure"): self.m.execute()
        self.assertEqual(self.f.docs,before)
        self.assertEqual(self.f.db.rollbacks,1)

    def test_manifest_counts(self):
        with self.assertRaisesRegex(ValueError,"catalog counts"):
            self.m._verified_rows(self.m.ROWS[:-1])


if __name__ == "__main__":
    unittest.main()
