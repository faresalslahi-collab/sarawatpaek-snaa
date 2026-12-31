import unittest
from kamra.sarawat_gap import asks_gap, gap_dates, explain
from kamra.sarawat_followup import windows


class Row(dict):
    __getattr__ = dict.__getitem__


class Gap(unittest.TestCase):
    def setUp(self):
        groups = {k:dict(amount=0,state="equal") for k in ("rooms","hall","tickets","majlis")}
        self.report = dict(start="2026-12-30",end="2026-12-30",
            activity=dict(receipts=dict(total=dict(total=127000)), revenue=53000),
            payments=groups, books=dict(groups=groups,prior_room_corrections=20000,
                pending=0,unknown=0,verified=True,other=0))
        self.trace = dict(receipts=[
            Row(activity="rooms",stay="RES-a",receipt="a",amount=97000),
            Row(activity="hall",booking="EVT-b",receipt="b",amount=30000)],
            earned=[("rooms","RES-a","INV-a",73000)],ledger=[("hall","JV-b",30000)],
            discounts=0,corrections=[("JV-c",20000,"2026-12-29")])

    def test_owner_day(self):
        for day in ("2026-12-31","2027-01-01"):
            q="اشرح لي فرق 74 الف ليوم 30 من السندات باختصار"
            self.assertTrue(asks_gap(q))
            self.assertEqual(gap_dates(q,day,windows(q,day)),("2026-12-30",)*2)
        self.assertFalse(asks_gap("فرق صندوق 3000 يوم 30"))

    def test_bad_day(self):
        with self.assertRaises(ValueError):
            gap_dates("يوم 0","2026-12-31",[])

    def test_bridge(self):
        self.trace["receipts"].append(self.trace["receipts"][0])
        answer = explain(self.report,self.trace)
        for term in ("74,000","54,000","24,000","30,000","20,000","JV-c","JV-b","INV-a","سندات التحصيل (2)"):
            self.assertIn(term,answer)

    def test_incomplete(self):
        self.trace["receipts"].pop()
        self.assertIn("لم تتطابق",explain(self.report,self.trace))

    def test_negative(self):
        self.report["activity"]["revenue"]=150000
        self.trace["earned"]=[("rooms","RES-a","INV-a",170000)]
        self.assertIn("أقل من الإيراد بـ23,000",explain(self.report,self.trace))
