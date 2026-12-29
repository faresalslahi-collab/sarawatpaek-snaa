"""Exercise the walk-in writer without a live booking, till or payment."""
import ast
from contextvars import ContextVar
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class WalkInTest(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).parents[1] / "kamra" / "api.py"
        node = next(n for n in ast.parse(source.read_text()).body if getattr(n, "name", "") == "walk_in")
        node.decorator_list = []
        self.advance = Mock(return_value={"folio": "F"})
        self.review = Mock(return_value={"status": "Pending", "name": "X"})
        self.book = Mock(return_value={"reservation": "R"})
        db = Mock()
        db.get_value.side_effect = lambda dt, *a, **kw: (
            "2026-01-01" if dt == "Property" else NS(property="P", room_type="D"))
        env = dict(_walk_in_scope=ContextVar("day", default=None), frappe=NS(db=db, get_doc=Mock(), local=NS(site="official"),
                            throw=Mock(side_effect=ValueError)), cint=int, nowdate=lambda: "2026-01-01",
                   create_booking=self.book, record_advance=self.advance, _=str)
        self.enterContext(patch.dict(sys.modules, {
            "kamra.sarawat_current_till": NS(require_reception_day=Mock()),
            "kamra.crs": NS(assert_property_access=Mock()),
            "kamra.localization": NS(pack_for=Mock(), payment_modes=lambda p: ["Bank Transfer", "Cash"], validate_id_type=Mock()),
            "kamra.sarawat_finance_scope": NS(OFFICIAL="official", independent_finance=lambda p: p=="P"),
            "kamra.authz": NS(require_cashier_pin=Mock()),
            "kamra.cashier": NS(require_open_session=Mock()),
            "kamra.checkin": NS(record_step=Mock()),
            "kamra_erpnext_integration.live_room_transfer": NS(
                enabled_providers=lambda p: ["JIB", "ONE_CASH", "KURAIMI"], request_walk_in=self.review),
        }))
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), env)
        self.walk = env["walk_in"]
        self.args = dict(property="P", room_type="D", room="1", check_out_date="2026-01-02",
                         guest_name="Fixture", payment_mode="Bank Transfer", payment_amount=25,
                         payment_reference="ABC1", defer_check_in=1)

    def test_each_provider_only_creates_review(self):
        for provider in ["JIB", "KURAIMI", "ONE_CASH"]:
            result = self.walk(**self.args, transfer_provider=provider)
            self.review.assert_called_with("R", provider, "ABC1", 25)
            self.assertEqual((result["paid"], result["transfer_review"]), (0, "X"))
        self.advance.assert_not_called()

    def test_generic_and_unknown_blocked(self):
        for provider in [None, "Other"]:
            with self.assertRaises(ValueError):
                self.walk(**self.args, transfer_provider=provider)
        self.book.assert_not_called()

    def test_cash_unchanged(self):
        result = self.walk(**dict(self.args, payment_mode="Cash", payment_reference=None))
        self.assertEqual(result["paid"], 25)
        self.advance.assert_called_once()
        self.review.assert_not_called()

    def test_replayed_booking_cannot_create_a_second_review(self):
        self.book.return_value["idempotent_replay"] = True
        with self.assertRaises(ValueError):
            self.walk(**self.args, transfer_provider="JIB")
        self.advance.assert_not_called()
        self.review.assert_not_called()
