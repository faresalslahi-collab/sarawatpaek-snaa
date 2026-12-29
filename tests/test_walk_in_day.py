"""Exercise actual date selection with a stop before the first booking writer."""
import ast
import sys
import unittest
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class StopBeforeBooking(Exception):
    pass


class WalkInDay(unittest.TestCase):
    def setUp(self):
        api = Path(__file__).resolve().parents[1] / "kamra/api.py"
        tree = ast.parse(api.read_text())
        tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and n.name in ("walk_in", "_ready_today")]
        for node in tree.body:
            node.decorator_list = []
        self.day = "2026-12-20"
        self.site = SimpleNamespace(site="official")
        self.writer = Mock(side_effect=StopBeforeBooking)
        self.scope = ContextVar("test_walk_in", default=None)
        def read(dt, *args, **kw):
            if dt == "Property":
                self.assertTrue(kw.get("for_update"))
                return self.day
            return SimpleNamespace(property="hotel", room_type=self.kind)
        def reject(msg):
            raise ValueError(msg)
        self.env = dict(frappe=SimpleNamespace(local=self.site, throw=reject,
                                               db=SimpleNamespace(get_value=read)),
                        nowdate=lambda: "2026-12-19", getdate=str, _=str,
                        _walk_in_scope=self.scope, create_booking=self.writer)
        exec(compile(tree, str(api), "exec"), self.env)
        modules = {"kamra.crs": SimpleNamespace(assert_property_access=Mock()),
                   "kamra.localization": SimpleNamespace(pack_for=Mock(), payment_modes=Mock(), validate_id_type=Mock()),
                   "kamra.sarawat_current_till": SimpleNamespace(require_reception_day=Mock()),
                   "kamra.sarawat_finance_scope": SimpleNamespace(
                       OFFICIAL="official", independent_finance=lambda p: p == "hotel"),
                   "kamra.business_date": SimpleNamespace(get_business_date=lambda p: self.day)}
        ctx = patch.dict(sys.modules, modules)
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_held_audit_blocks_even_matching_old_day(self):
        sys.modules["kamra.sarawat_current_till"].require_reception_day.side_effect = ValueError
        with self.assertRaises(ValueError):
            self.env["walk_in"]("hotel", "DBL", "unit", self.day, "test", expected_business_date=self.day)
        self.writer.assert_not_called()

    def test_dates(self):
        for self.kind in ("DBL", "MSUT", "LSUT", "PMJ-705", "VMJ-C"):
            for end in (self.day, "2026-12-21"):
                with self.assertRaises(StopBeforeBooking):
                    self.env["walk_in"]("hotel", self.kind, "unit", end, "test",
                                        expected_business_date=self.day)
                args = self.writer.call_args.kwargs
                self.assertEqual((args["check_in_date"], args["check_out_date"]), (self.day, end))
                self.assertIsNone(self.scope.get())

    def test_reject_stale_and_legacy_before_write(self):
        for expected in ("2026-12-19", None):
            with self.assertRaisesRegex(ValueError, "يوم العمل"):
                self.env["walk_in"]("hotel", "DBL", "unit", self.day, "test",
                                    expected_business_date=expected)
        self.writer.assert_not_called()

    def test_ready_filter_and_other_site(self):
        self.assertTrue(self.env["_ready_today"]("hotel", self.day))
        self.assertFalse(self.env["_ready_today"]("hotel", "2026-12-21"))
        self.site.site = "test"
        self.assertFalse(self.env["_ready_today"]("hotel", self.day))
        self.kind = "DBL"
        with self.assertRaises(StopBeforeBooking):
            self.env["walk_in"]("hotel", self.kind, "unit", self.day, "test")
        self.assertEqual(self.writer.call_args.kwargs["check_in_date"], "2026-12-19")
