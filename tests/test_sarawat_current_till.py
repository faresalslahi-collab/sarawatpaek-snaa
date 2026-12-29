import sys
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class CurrentTill(unittest.TestCase):
    def setUp(self):
        self.day = "2026-12-28"
        self.row = NS(status="Open", business_date=self.day)
        self.db = Mock()
        self.db.get_value.side_effect = lambda doctype, *a, **kw: self.day if doctype == "Property" else self.row
        f = NS(local=NS(), db=self.db, throw=Mock(side_effect=ValueError))
        with patch.dict(sys.modules, {"frappe": f}):
            from kamra import sarawat_current_till as guard
        self.guard = guard
        api = patch.object(guard, "frappe", f)
        api.start()
        self.addCleanup(api.stop)
        f.local.site = guard.OFFICIAL
        self.row.property = guard.PROPERTY
        self.payment = NS(business_date=self.day, mode="Cash")

    def check(self):
        return self.guard.current(self.guard.PROPERTY, "S", payment=self.payment)

    def test_today_only_with_locks(self):
        self.assertEqual(self.check(), "S")
        self.assertEqual(self.db.get_value.call_count, 2)
        for call in self.db.get_value.call_args_list:
            self.assertTrue(call.kwargs["for_update"])

    def test_stale_all_channels_and_implicit(self):
        self.row.business_date = "2026-12-27"
        for mode in ("Cash", "Bank Transfer", "JIB", "KURAIMI", "ONE_CASH"):
            self.payment.mode = mode
            self.assertRaises(ValueError, self.check)
        self.assertRaises(ValueError, self.guard.current, self.guard.PROPERTY, "S")

    def test_rollover_and_missing_dates(self):
        for self.day in ("2026-12-29", None):
            self.assertRaises(ValueError, self.check)

    def test_mismatch(self):
        self.payment.business_date = "2026-12-27"
        self.assertRaises(ValueError, self.check)
        self.payment.business_date = self.day
        self.row.status = "Closed"
        self.assertRaises(ValueError, self.check)
        self.row.status = "Open"
        self.row.property = "different"
        self.assertRaises(ValueError, self.check)

    def test_other_sites(self):
        self.guard.frappe.local.site = "example.invalid"
        self.assertEqual(self.check(), "S")
        self.db.get_value.assert_not_called()

    def test_new_reception_work_cutoff_in_aden(self):
        check = self.guard.require_reception_day
        for hour, minute, day, ok in [
            (10,59,"2026-12-28",True), (11,0,"2026-12-28",False),
            (18,35,"2026-12-28",False), (18,36,"2026-12-29",True),
            (0,5,"2026-12-27",False), (1,0,None,False), (10,0,"2026-12-30",False)]:
            self.day = day
            with patch.object(self.guard,"_aden_now",return_value=datetime(2026,12,29,hour,minute)):
                if ok:
                    check(self.guard.PROPERTY)
                else:
                    self.assertRaises(ValueError,check,self.guard.PROPERTY)
                self.assertTrue(self.db.get_value.call_args.kwargs["for_update"])
        self.db.reset_mock()
        check("unrelated")
        self.db.get_value.assert_not_called()

    def test_notice_only_for_outstanding_day(self):
        notice = self.guard.morning_notice
        self.assertIsNone(notice(datetime(2026, 12, 29, 10, 59), self.day))
        self.assertIn(self.day, notice(datetime(2026, 12, 29, 11), self.day))
        self.assertIsNone(notice(datetime(2026, 12, 28, 11), self.day))
