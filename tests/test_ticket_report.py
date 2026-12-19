"""Run the production report query against an isolated in-memory database."""
import runpy
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get


class TicketReport(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE 'tabCashier Transaction'(pos_order,session,property,outlet,business_date,kind,amount);
        CREATE TABLE 'tabPOS Order'(name,property,outlet,business_date,paid,status);
        CREATE TABLE 'tabKamra Admission Ticket'(name,pos_order,order_line,hall,property,admission_day);
        CREATE TABLE 'tabPOS Order Item'(name,parent,rate,voided);
        """)
        def sql(query, args, as_dict):
            self.assertTrue(query.strip().startswith("SELECT"))
            for key in args:
                query = query.replace("%("+key+")s", ":"+key)
            return [Row(x) for x in self.db.execute(query,args)]
        self.site = NS(site="official")
        mocks = patch.dict("sys.modules", {
            "frappe": NS(local=self.site,db=NS(sql=sql)),
            "kamra.sarawat_finance_scope": NS(OFFICIAL="official",PROPERTY="hotel"),
            "kamra_erpnext_integration.official_counters": NS(ADMISSION="tickets"),
        })
        mocks.start()
        self.addCleanup(mocks.stop)
        path = Path(__file__).resolve().parents[1]/"kamra/sarawat_ticket_report.py"
        self.attach = runpy.run_path(str(path))["attach_ticket_sales"]

    def sale(self, order, hall, qty, rate, session="a", day="2026-12-19",
             outlet="tickets", paid=1, voided=0, prop="hotel"):
        self.db.execute("INSERT INTO 'tabCashier Transaction' VALUES(?,?,?,?,?,?,?)",
                        (order,session,prop,outlet,day,"Payment",qty*rate))
        self.db.execute("INSERT INTO 'tabPOS Order' VALUES(?,?,?,?,?,?)",
                        (order,prop,outlet,day,paid,"Delivered"))
        self.db.execute("INSERT INTO 'tabPOS Order Item' VALUES(?,?,?,?)",
                        ("line"+order,order,rate,voided))
        for num in range(qty):
            self.db.execute("INSERT INTO 'tabKamra Admission Ticket' VALUES(?,?,?,?,?,?)",
                            (order+str(num),order,"line"+order,hall,prop,day))

    def report(self, amount, session="a"):
        s = Row(name=session,activities={"التذاكر":amount,"إيجار المجالس":30000},system_cash=amount)
        self.attach("hotel","2026-12-19","2026-12-19",[s])
        self.assertEqual(s.system_cash,amount)
        self.assertEqual(s.activities,{"التذاكر":amount,"إيجار المجالس":30000})
        return s.ticket_sales

    def test_one_each(self):
        self.sale("x","705",1,1500)
        self.sale("y","808 VIP",1,2000)
        self.assertEqual(self.report(3500),dict(count=2,amount=3500,matched=True,halls=[
            dict(hall="705",count=1,amount=1500),dict(hall="808 VIP",count=1,amount=2000)]))

    def test_multiple_seats_and_duplicate_receipt_link(self):
        self.sale("x","705",3,1500)
        self.db.execute("INSERT INTO 'tabCashier Transaction' SELECT * FROM 'tabCashier Transaction'")
        self.sale("y","808 VIP",2,2000)
        r = self.report(8500)
        self.assertEqual((r["count"],r["amount"],r["matched"]),(5,8500,True))
        self.assertEqual([(x["count"],x["amount"]) for x in r["halls"]],[(3,4500),(2,4000)])
        self.assertFalse(self.report(13000)["matched"])

    def test_exclusions_and_zero(self):
        for key,kwargs in enumerate([dict(session="b"),dict(day="2026-12-18"),dict(prop="elsewhere"),
                                     dict(voided=1),dict(paid=0),dict(outlet="other")]):
            self.sale(str(key),"705",1,1500,**kwargs)
        self.assertEqual(self.report(0)["count"],0)
        self.assertEqual(self.report(1500,"b")["count"],1)
        self.site.site="other"
        self.assertIsNone(self.report(0))

    def test_sale_time_price(self):
        self.sale("x","705",2,1400)
        self.assertEqual(self.report(2800)["amount"],2800)
