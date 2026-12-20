"""Verify read-only cross-session allocation with a synthetic, in-memory ledger."""
import re
import runpy
import sqlite3
import unittest
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import patch


class Allocation(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.create_function("CONCAT", 2, lambda x,y:x+y)
        self.db.executescript("""
        CREATE TABLE `tabCashier Session` (name,property,user,status,outlet,opened_at,closed_at,cashier,expected_cash);
        INSERT INTO `tabCashier Session` VALUES ('A','P','clerk','Closed',NULL,1,3,'C',26000),('B','P','owner','Closed',NULL,5,7,'D',0);
        CREATE TABLE `tabCashier` (name,cashier_id);
        INSERT INTO `tabCashier` VALUES ('C','ABDO');
        CREATE TABLE `tabKamra Transfer Review` (property,collector,creation,reference_key,reference,amount,provider,source_folio,source_reservation,reviewer,status,room_payment_kind,currency);
        INSERT INTO `tabKamra Transfer Review` VALUES ('P','clerk',2,'key','ref',6000,'JIB','F','R','owner','Approved','Payment','YER');
        CREATE TABLE `tabKamra Posting Record` (company,source_property,transfer_key,status,payment_entry,review_reason,posting_date);
        INSERT INTO `tabKamra Posting Record` VALUES ('Co','P','key','Posted','PE','Folio receipt: TX',20);
        CREATE TABLE `tabPayment Entry` (name,company,docstatus,reference_no,received_amount,posting_date,paid_to);
        INSERT INTO `tabPayment Entry` VALUES ('PE','Co',1,'ref',6000,20,'1122');
        CREATE TABLE `tabCashier Transaction` (name,property,session,folio,reference,amount,posted_by,kind,mode,business_date);
        INSERT INTO `tabCashier Transaction` VALUES ('TX','P','B','F','ref',6000,'owner','Payment','Bank Transfer',20);
        CREATE TABLE `tabFolio` (name,property,reservation);
        INSERT INTO `tabFolio` VALUES ('F','P','R');
        CREATE TABLE `tabReservation` (name,property,room);
        INSERT INTO `tabReservation` VALUES ('R','P','Room');
        CREATE TABLE `tabRoom` (name,property,room_number);
        INSERT INTO `tabRoom` VALUES ('Room','P','708');
        CREATE TABLE `tabGL Entry` (company,voucher_type,voucher_no,account,is_cancelled,posting_date,debit,credit);
        INSERT INTO `tabGL Entry` VALUES ('Co','Payment Entry','PE','1122',0,20,6000,0);
        """)
        for i,x in enumerate((10000,8000,8000)):
            self.db.execute("INSERT INTO `tabCashier Transaction` VALUES (?,'P','A',NULL,NULL,?,'clerk','Payment','Cash',20)",(i,x))
        self.db.row_factory=sqlite3.Row
        def sql(query,params,as_dict):
            self.assertTrue(query.strip().startswith("SELECT"))
            query=query.replace("%(ids)s","("+",".join(":s%d"%i for i in range(len(params["ids"])))+")")
            params.update({"s%d"%i:x for i,x in enumerate(params["ids"])})
            return [NS(**dict(r)) for r in self.db.execute(re.sub(r"%\((\w+)\)s",r":\1",query),params)]
        with patch.dict("sys.modules",{
            "frappe":NS(local=NS(site="official"),conf=dict(kamra_finance_company="Co",kamra_native_room_receipt_accounts=dict(providers={"JIB":"1122"})),db=NS(sql=sql)),
            "kamra.sarawat_daily":NS(COMPANY="Co",_money=lambda x:Decimal(str(x))),
            "kamra.sarawat_finance_scope":NS(OFFICIAL="official",PROPERTY="P"),
            "kamra.sarawat_room_alerts":NS(is_monitor_owner=lambda actor:actor=="owner")}):
            self.report=runpy.run_path("kamra/sarawat_attribution.py")["summaries"]

    def test_combined_and_individual(self):
        for _ in range(2):
            both=self.report("P",["A","B"])
            self.assertEqual(self.report("P",["A"]),{"A":both["A"]})
            self.assertEqual(self.report("P",["B"]),{"B":both["B"]})
            self.assertEqual([both["A"][k] for k in ("cash","operations","handover")],[26000,32000,26000])
            self.assertEqual(both["A"]["items"][0]["by"],"فارس")
            self.assertEqual(both["B"]["operations"],0)
            self.assertEqual(sum(x["operations"] for x in both.values()),32000)
        self.assertEqual(self.report("P",["other"]),{})

    def test_no_unproven_attribution(self):
        for query in ("UPDATE `tabGL Entry` SET is_cancelled=1","UPDATE `tabPayment Entry` SET docstatus=2",
                      "UPDATE `tabKamra Transfer Review` SET status='Pending'",
                      "UPDATE `tabKamra Transfer Review` SET creation=8",
                      "INSERT INTO `tabCashier Transaction` SELECT * FROM `tabCashier Transaction` WHERE name='TX'",
                      "INSERT INTO `tabKamra Posting Record` SELECT * FROM `tabKamra Posting Record`"):
            with self.subTest(query=query):
                self.db.execute("SAVEPOINT one")
                self.db.execute(query)
                self.assertEqual(self.report("P",["A","B"]),{})
                self.db.execute("ROLLBACK TO one")
