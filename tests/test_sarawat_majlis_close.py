"""Tests for the guarded Sarawat majlis scheduler; no database writes."""
import importlib.util
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class Row(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__

    def is_new(self):
        return self.get("new", False)


def parse(value):
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


class MajlisClose(unittest.TestCase):
    def test_booking_and_confirmation_use_only_the_scoped_slot(self):
        self.assertEqual(self.m.booking_slots("Sarawat Park UAT", ["UAT-STD", "UAT-VMJ"]),
                         {"UAT-VMJ": {"from": "12:00", "to": "04:00"}})
        self.res.update(planned_check_in_time="12:00:00", planned_check_out_time="4:00:00")
        self.assertEqual(self.m.booked_slot(self.res),
                         {"majlis_slot": {"from": "12:00", "to": "04:00"}})
        self.res.is_day_use = 1
        self.assertEqual(self.m.booked_slot(self.res), {})
        self.fr.local.site = "sarawatpark-final.frappe.cloud"
        self.assertEqual(self.m.booking_slots("Sarawat Park UAT", ["UAT-VMJ"]), {})

    def setUp(self):
        self.clock = datetime(2026, 12, 12, 4)
        self.fr = types.ModuleType("frappe")
        self.cfg = {
            "enabled": 1, "property": "Sarawat Park UAT",
            "room_types": ["UAT-VMJ"], "not_before": "2026-12-11 09:00:00",
        }
        self.fr.conf = {"sarawat_majlis_close_uat": self.cfg}
        self.fr.local = types.SimpleNamespace(site="sarawatpark-test.nvi.frappe.cloud")
        self.fr.db = mock.Mock()
        self.fr.db.get_value.return_value = 0
        self.fr.db.exists.return_value = False
        self.fr.log_error = mock.Mock()
        self.fr.get_doc = mock.Mock()
        self.fr.get_all = mock.Mock(return_value=["UAT-SYNTH"])
        utils = types.ModuleType("frappe.utils")
        utils.get_datetime = parse
        utils.getdate = lambda value: value if type(value) is date else parse(value).date()
        utils.now_datetime = lambda: self.clock
        self.preview = mock.Mock(return_value={
            "actions": {"can_checkout": True}, "settled": True,
            "bill_split": {"will_post_lines": [], "pending_not_on_folio": 0},
            "totals": {"charges": 10000, "owed": 0, "refund_due": 0, "to_city_ledger": 0},
        })
        self.saves = mock.Mock()
        self.out = mock.Mock()
        self.notice = mock.Mock()
        no_show = types.ModuleType("kamra.no_show")
        no_show.property_now = lambda _p: self.clock
        api = types.ModuleType("kamra.api")
        api.check_out, api.set_actual_times = self.out, self.saves
        checkout = types.ModuleType("kamra.checkout")
        checkout._checkout_context = self.preview
        notices = types.ModuleType("kamra.notifications")
        notices.record = self.notice
        controller = types.ModuleType("kamra.kamra.doctype.reservation.reservation")
        controller.lock_property_for_inventory = mock.Mock()
        self.stack = mock.patch.dict(sys.modules, {
            "frappe": self.fr, "frappe.utils": utils, "kamra.no_show": no_show,
            "kamra.api": api, "kamra.checkout": checkout, "kamra.notifications": notices,
            "kamra.kamra.doctype.reservation.reservation": controller,
        })
        self.stack.start()
        self.addCleanup(self.stack.stop)
        spec = importlib.util.spec_from_file_location(
            "majlis_under_test", ROOT / "kamra" / "sarawat_majlis_close.py")
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)
        self.res = Row(name="UAT-SYNTH", property="Sarawat Park UAT", room_type="UAT-VMJ",
                       status="Checked In", check_in_date="2026-12-11",
                       check_out_date="2026-12-12", creation="2026-12-11 12:00:00",
                       actual_check_in="2026-12-11 12:30:00",
                       actual_check_out="2026-12-12 03:52:00")
        self.fr.get_doc.return_value = self.res

    def official_setup(self):
        self.fr.local.site = self.m.OFFICIAL
        self.fr.throw = mock.Mock(side_effect=ValueError)
        self.fr.db.get_value.return_value = "PMJ-A"
        self.res.update(property=self.m.FINAL_PROPERTY, room="701", new=True, actual_check_out=None)
        sys.modules["kamra.sarawat_reception_discount"] = types.SimpleNamespace(MAJLIS_CODES={"PMJ-A"})
        sys.modules["kamra.sarawat_departures"] = types.SimpleNamespace(
            _events=lambda *a, **kw: [], _now=lambda: self.clock)
        sys.modules["kamra.folio"] = types.SimpleNamespace(_charge_posted=lambda *a: True)
        self.preview.return_value["totals"].update(paid=10000,balance=0)

    def test_official_single_slot(self):
        self.official_setup()
        for stamp,ok in [("2026-12-11 11:59",False),("2026-12-11 12:00",True),
                         ("2026-12-12 03:59",True),("2026-12-12 04:00",False),
                         ("2026-12-12 18:36",False)]:
            self.clock=parse(stamp)
            if ok:
                self.m.set_slot_defaults(self.res)
                self.assertEqual((self.res.planned_check_in_time,self.res.planned_check_out_time),("12:00","04:00"))
            else:
                self.assertRaises(ValueError,self.m.set_slot_defaults,self.res)
        self.res.status="Confirmed"
        for end in ("2026-12-11","2026-12-13"):
            self.res.check_out_date=end
            self.assertRaises(ValueError,self.m.set_slot_defaults,self.res)
        self.res.update(check_out_date="2026-12-12",is_day_use=1)
        self.assertRaises(ValueError,self.m.set_slot_defaults,self.res)

    def test_official_scheduler_warns_then_checks_out_only_once(self):
        self.official_setup()
        self.fr.db.get_value.side_effect = lambda kind, *args: {
            "Property": 0, "Room Type": "PMJ-A", "Room": "701"
        }[kind]
        self.out.side_effect = lambda name: self.res.update(status="Checked Out")
        self.clock = self.clock.replace(hour=3, minute=30)
        self.assertEqual(self.m.run_close(), [])
        self.notice.assert_called_once()
        self.out.assert_not_called()
        self.clock = self.clock.replace(hour=4, minute=0)
        self.assertEqual(self.m.run_close(), [self.res.name])
        self.clock = self.clock.replace(minute=15)
        self.assertEqual(self.m.run_close(), [])
        self.out.assert_called_once_with(self.res.name)
        self.fr.db.rollback.assert_not_called()

    def test_official_stale_reservation_is_review_only(self):
        self.official_setup()
        self.assertFalse(self.m._review_official(self.res, self.clock.replace(day=13)))
        self.notice.assert_called_once()
        self.out.assert_not_called()

    def test_official_expiry_without_manual_timestamp(self):
        self.official_setup()
        self.assertFalse(self.m._review_official(self.res,self.clock.replace(hour=3,minute=59)))
        self.out.assert_not_called()
        self.assertTrue(self.m._review_official(self.res,self.clock))
        self.out.assert_called_once_with(self.res.name)
        self.saves.assert_not_called()

    def test_official_block_unpaid_or_unposted(self):
        self.official_setup()
        self.preview.return_value["totals"].update(paid=4000,balance=6000)
        self.assertFalse(self.m._review_official(self.res,self.clock))
        self.preview.return_value["totals"].update(paid=10000,balance=0)
        sys.modules["kamra.folio"]._charge_posted=lambda *a: False
        self.assertFalse(self.m._review_official(self.res,self.clock))
        self.out.assert_not_called()

    def test_final_and_ordinary_rooms_unaffected(self):
        self.fr.local.site = "sarawatpark-final.frappe.cloud"
        self.assertEqual(self.m.run_close(), [])
        self.fr.get_all.assert_not_called()
        self.fr.local.site = self.m.UAT_SITE
        for change in ({"room_type": "ROOM-SUITE"}, {"room_type": "TICKET"},
                       {"property": "Another Hotel"}, {"creation": "2026-12-10 12:00:00"},
                       {"is_day_use": 1}):
            with self.subTest(change=change):
                self.assertFalse(self.m.applies(Row({**self.res, **change})))

    def test_new_booking_uses_noon_to_four_next_day(self):
        self.res.new = True
        self.m.set_slot_defaults(self.res)
        self.assertEqual((self.res.planned_check_in_time, self.res.planned_check_out_time),
                         ("12:00", "04:00"))

    def test_0359_does_not_close_or_alert(self):
        self.clock = datetime(2026, 12, 12, 3, 59)
        self.assertEqual(self.m.run_close(), [])
        self.out.assert_not_called()
        self.notice.assert_not_called()

    def test_0400_settled_departure_uses_ordinary_checkout_once(self):
        self.assertEqual(self.m.run_close(), ["UAT-SYNTH"])
        self.out.assert_called_once_with("UAT-SYNTH")
        self.saves.assert_called_once_with("UAT-SYNTH",
                                           actual_check_out="2026-12-12 03:52:00")
        self.res.status = "Checked Out"
        self.assertEqual(self.m.run_close(), [])
        self.assertEqual(self.out.call_count, 1)

    def test_no_departure_evidence_alerts_only_once(self):
        self.res.actual_check_out = None
        self.assertEqual(self.m.run_close(), [])
        self.notice.assert_called_once()
        self.fr.db.exists.return_value = True
        self.assertEqual(self.m.run_close(), [])
        self.assertEqual(self.notice.call_count, 1)
        self.out.assert_not_called()

    def test_due_balances_refunds_and_unposted_nights_never_close(self):
        base = self.preview.return_value
        for changes in ({"totals": {**base["totals"], "owed": 1250}},
                        {"totals": {**base["totals"], "refund_due": 500}},
                        {"bill_split": {**base["bill_split"], "will_post_lines": [{"amount": 11250}]}},
                        {"bill_split": {**base["bill_split"], "pending_not_on_folio": 2000}},
                        {"deposit": {"held": 1000}}, {"group_bill": {"owed": 0}}):
            with self.subTest(changes=changes):
                self.preview.return_value = {**base, **changes}
                self.assertEqual(self.m.run_close(), [])
        self.out.assert_not_called()

    def test_normal_checkout_failure_is_rolled_back(self):
        self.out.side_effect = ValueError("refused")
        self.assertEqual(self.m.run_close(), [])
        self.fr.db.rollback.assert_called_once_with(save_point="sarawat_majlis_close")
        self.saves.assert_not_called()


if __name__ == "__main__":
    unittest.main()
