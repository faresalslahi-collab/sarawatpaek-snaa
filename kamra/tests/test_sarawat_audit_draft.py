import json
import unittest

from kamra.sarawat_audit_draft import COUNTERS, eligible


class DraftPolicy(unittest.TestCase):
    def setUp(self):
        self.row = dict.fromkeys(COUNTERS, 0)
        self.row.update(status="Draft", docstatus=0, report_pack=None, run_trigger="Manual",
                        run_by="owner", auditor_notes="", eod_step=1, eod_state=None,
                        log="End of Day started.", acknowledgements=None)
        self.ack = dict(key="open_tills", by="owner", count=1, note="review", at="yesterday", auto=0)

    def test_empty(self):
        self.assertTrue(eligible(None))
        self.assertTrue(eligible(self.row))

    def test_in_progress(self):
        for field, value in (("auditor_notes", "stop"), ("eod_state", '{"a":1}'), ("eod_step", 2)):
            self.assertFalse(eligible(dict(self.row, **{field: value})))

    def test_no_repeat(self):
        for key in (*COUNTERS, "report_pack", "docstatus"):
            self.assertFalse(eligible(dict(self.row, **{key: 1}), "owner", 1))
        for status in ("Completed", "Completed with Warnings", "Failed"):
            self.assertFalse(eligible(dict(self.row, status=status), "owner", 1))

    def test_requires_new_matching_owner_review(self):
        row = dict(self.row, acknowledgements=json.dumps([self.ack]))
        self.assertFalse(eligible(row))
        self.assertTrue(eligible(row, "owner", 1))
        for user, n in (("other", 1), ("owner", 2), ("owner", 0)):
            self.assertFalse(eligible(row, user, n))

    def test_other_overrides_and_malformed(self):
        for raw in ("bad", "null", "{}", "[1]", json.dumps([self.ack]*2),
                    *[json.dumps([dict(self.ack, **change)]) for change in
                      (dict(auto=1),dict(key="departures_due"),dict(by="other"),dict(count=2))]):
            self.assertFalse(eligible(dict(self.row, acknowledgements=raw), "owner", 1))
