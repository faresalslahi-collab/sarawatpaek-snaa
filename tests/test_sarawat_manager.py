import ast
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock


class Manager(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        tree = ast.parse(Path("kamra/sarawat_manager.py").read_text())
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef)]
        for f in tree.body:
            f.decorator_list = []
        self.db = Mock()
        self.env = dict(frappe=self.db, _now=lambda:self.now, KEY="test", get_datetime=datetime.fromisoformat,
                        OFFICIAL="official", timedelta=timedelta)
        exec(compile(tree, "manager", "exec"), self.env)

    def test_site(self):
        self.db.local.site = "other"
        self.env["tick"]()
        self.db.db.get_value.assert_not_called()

    def test_private(self):
        self.env["_guard"] = Mock(side_effect=PermissionError)
        with self.assertRaises(PermissionError):
            self.env["panel"]("hotel")
        self.db.get_all.assert_not_called()

    def test_missing_punch_is_not_absence(self):
        warnings = self.env["_warnings"]({"active":0}, {"total":0})
        self.assertEqual(len(warnings), 2)
        self.assertNotIn("غياب", str(warnings))

    def test_partial(self):
        hr = dict(active=1,linked=1,duplicates=0,expiry=[],todayLate=0,absent=0,leave=0,advances=0)
        dev = dict(batch=(1,1,0),total=1,online=1,raw="2026-12-01 11:00",punch=None)
        self.assertEqual(len(self.env["_warnings"](hr, dev)), 1)
        dev.update(punch="2026-12-01 11:00")
        self.assertEqual(self.env["_warnings"](hr, dev), [])
        dev.update(online=0)
        self.assertTrue(self.env["_warnings"](hr, dev))

    def test_stale(self):
        self.db.cache.get_value.return_value = {"stamp":(self.now-timedelta(minutes=12)).isoformat(), "alerts":[]}
        self.assertTrue(self.env["pulse"]()["alerts"])

    def test_no_business_writes(self):
        tree = ast.parse(Path("kamra/sarawat_manager.py").read_text())
        for f in ast.walk(tree):
            if isinstance(f,ast.Attribute):
                self.assertNotIn(f.attr,["save","submit","insert","cancel","delete","commit","set_user"])
                if f.attr=="set_value":
                    self.assertEqual(ast.unparse(f.value),"frappe.cache")

    def test_batch_exact_match_and_duplicates(self):
        import json
        data = json.dumps([["1","2026-12-01 12:00:00"]]*2 + [["2","2026-12-01 12:00:00"]])
        fn = self.env["_match_batch"]
        proof = {("a", datetime(2026,12,1,12))}
        self.assertEqual(fn(data, {"1":["a"],"2":["b","c"]}, proof), (2,1,1))
        self.assertEqual(fn(data, {"1":["a"]}, set()), (2,0,1))
