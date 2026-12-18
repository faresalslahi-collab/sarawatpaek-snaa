import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kamra.sarawat_retail import OFFICIAL_SITE, hall_rental_enabled, official_hall, retail_counters_only


class OfficialHall(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(site=OFFICIAL_SITE, enabled=1, property="hotel", company="hotel",
                        venue="hall", not_before="2026-12-17")
        self.f = SimpleNamespace(local=SimpleNamespace(site=OFFICIAL_SITE),
            conf=dict(sarawat_hall_finance=self.cfg, kamra_finance_property="hotel",
                      kamra_finance_company="hotel"))
        modules = patch.dict(sys.modules, {"frappe": self.f})
        modules.start()
        self.addCleanup(modules.stop)

    def test_only_hall_enabled(self):
        self.assertEqual(official_hall(), "hall")
        self.assertTrue(hall_rental_enabled())
        self.assertFalse(retail_counters_only(OFFICIAL_SITE))

    def test_fail_closed(self):
        for field in self.cfg:
            with self.subTest(field=field), patch.dict(self.cfg, {field: None}):
                self.assertFalse(hall_rental_enabled())
        self.f.local.site = "other"
        self.assertFalse(hall_rental_enabled())

    def test_no_deposit_or_foreign_venue(self):
        from decimal import Decimal
        def deny(message, *args):
            raise PermissionError(message)
        f = self.f
        f.throw, f.PermissionError, f._dict = deny, PermissionError, SimpleNamespace
        f.get_installed_apps = lambda: ["kamra_erpnext_integration"]
        source = ast.parse(Path("kamra/sarawat_hall.py").read_text())
        source.body = [node for node in source.body if isinstance(node, ast.FunctionDef)
                       and node.name in {"_require_profile", "_booking_access", "_money"}]
        ns = dict(globals(), frappe=f, Decimal=Decimal, now_datetime=lambda: 1, _=str)
        exec(compile(source, "sarawat_hall.py", "exec"), ns)
        with patch.dict(sys.modules, {
            "kamra.authz": SimpleNamespace(assert_property_access=lambda prop: None),
            "kamra_erpnext_integration.hall_finance": SimpleNamespace(
                scope=lambda doc: doc.venue == "hall" and doc.property == "hotel")}):
            check = ns["_booking_access"]
            check("hotel", "hall")
            for args in [("other", "hall"), ("hotel", "other"), ("hotel", "hall", 50000)]:
                with self.assertRaises(PermissionError):
                    check(*args)
