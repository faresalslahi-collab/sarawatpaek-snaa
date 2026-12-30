import ast
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class Daily(unittest.TestCase):
    def setUp(self):
        tree=ast.parse(Path("kamra/sarawat_daily.py").read_text())
        self.calls={n.func.attr for n in ast.walk(tree)
                    if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef)]
        for f in tree.body:
            f.decorator_list=[]
        self.db=Mock()
        self.env={"Decimal":Decimal,"frappe":SimpleNamespace(db=self.db)}
        exec(compile(tree,"daily","exec"), self.env)

    def test_discount_follows_original_stay_without_new_rental(self):
        self.env.update(ROOM_CODES={"DBL"}, MAJLIS_CODES={"VMJ-A"},
            _room_allowances=lambda p:[("M",Decimal(2250)),("D",Decimal(400))])
        self.db.sql.return_value=[("M","VMJ-A"),("D","DBL")]
        values=dict(rooms=Decimal(400),majlis=Decimal(0))
        self.assertEqual(self.env["_apply_allowances"]({"prop":"p"},values),0)
        self.assertEqual(values,{"rooms":0,"majlis":-2250})
        self.assertEqual(self.env["_compare"](values["majlis"],-2250,True)["state"],"equal")
        self.assertEqual(self.env["_compare"](values["majlis"],0,True)["state"],"review")
        self.db.sql.return_value=[("D","DBL")]
        values=dict(rooms=Decimal(400),majlis=Decimal(0))
        self.assertEqual(self.env["_apply_allowances"]({"prop":"p"},values),1)
        self.assertEqual(values,{"rooms":0,"majlis":0})

    def test_only_reads_and_deny_before_report(self):
        self.assertFalse(self.calls & {"commit","insert","post","send","submit","set_value","save","delete","enqueue"})
        self.env["_guard"]=Mock(side_effect=PermissionError)
        with self.assertRaises(PermissionError):
            self.env["daily"]("test")
        self.assertFalse(self.db.mock_calls)

    def test_majlis_timing_is_calendar_based(self):
        from datetime import date, datetime
        self.env["getdate"] = date.fromisoformat
        timing = self.env["_majlis_timing"]
        now = datetime(2026,12,30,0,36)
        self.assertEqual(timing("2026-12-29", now)["timing"], "overdue")
        self.assertEqual(timing("2026-12-30", now.replace(hour=3,minute=59))["timing"], "scheduled")
        self.assertEqual(timing("2026-12-30", now.replace(hour=4,minute=0))["timing"], "review")
        self.assertEqual(timing(None,now)["timing"], "unknown")

    def test_states(self):
        compare=self.env["_compare"]
        self.assertEqual(compare(150,150,True)["state"],"equal")
        self.assertEqual(compare(150,150,True,1)["state"],"review")
        self.assertEqual(compare(100,95,True)["delta"],-5)
        self.assertEqual(compare(0,0,True)["state"],"empty")
        self.assertIsNone(compare(100,0,False)["ledger"])

    def test_split_folios_and_multiple_payments(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.create_function("GREATEST",2,max)
        db.row_factory=sqlite3.Row
        db.executescript("""
        CREATE TABLE tabReservation(name,property,room,room_type,check_in_date,check_out_date,check_out_business_date,is_day_use,status);
        CREATE TABLE tabRoom(name,property,room_number);
        CREATE TABLE "tabRoom Type"(name,property,room_type_code);
        CREATE TABLE "tabReservation Night Rate"(parent,parenttype,stay_date,rate,reception_discount_amount);
        CREATE TABLE tabFolio(name,property,reservation,grand_total,payments_total,balance);
        CREATE TABLE "tabFolio Charge"(parent,parenttype,posting_date,amount,charge_type,reception_discount_amount);
        CREATE TABLE "tabFolio Payment"(parent,parenttype,posting_date,amount,payment_kind);
        INSERT INTO tabRoom VALUES('x','p','302');
        INSERT INTO "tabRoom Type" VALUES('double','p','DBL'),('lounge','p','PMJ-A');
        INSERT INTO tabReservation VALUES ('a','p','x','double',1,3,NULL,0,'Checked In'),('m','p','x','lounge',1,3,NULL,0,'Checked In');
        INSERT INTO "tabReservation Night Rate" VALUES('a','Reservation',2,130,20);
        INSERT INTO tabFolio VALUES ('one','p','a',130,80,50),('two','p','a',10,30,-20);
        INSERT INTO "tabFolio Charge" VALUES ('one','Folio',2,130,'Room',20),('one','Folio',2,10,'Other',0),('one','Folio',2,-10,'Allowance',0);
        INSERT INTO "tabFolio Payment" VALUES ('one','Folio',2,50,'Payment'),('one','Folio',2,35,'Advance'),('one','Folio',2,-5,'Refund'),('two','Folio',1,30,'Payment'),('one','Folio',2,10,'Security Deposit');
        """)
        def query(sql,params,as_dict):
            self.assertTrue(sql.strip().startswith("SELECT"))
            sql=re.sub(r"%\((\w+)\)s",r":\1",sql.replace("%(rooms)s","('DBL')"))
            return [dict(r) for r in db.execute(sql,params)]
        self.db.sql=query
        rows=self.env["_stays"]({"prop":"p","day":2})
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["rental"],rows[0]["nightly"],rows[0]["occupied"]),(130,130,1))
        self.assertEqual(self.env["_totals"](rows),dict(received=85,refund=5,due=50,credit=20,allowance=10,discount=20))
