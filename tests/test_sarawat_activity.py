import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as Row
from unittest.mock import patch
import re


class Activity(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
        CREATE TABLE `tabFolio Payment`(name,posting_date,mode,amount,parent,parenttype,payment_kind,reference);
        CREATE TABLE tabFolio(name,reservation,property);
        CREATE TABLE tabReservation(name,room_type,property);
        CREATE TABLE `tabRoom Type`(name,property,room_type_code);
        CREATE TABLE `tabKamra Transfer Review`(property,status,provider,source_reservation,source_folio,
            reference,amount,currency,source_order,collector,source_event);
        CREATE TABLE `tabCashier Transaction`(name,business_date,mode,amount,property,pos_order,posted_by,
            reference,outlet,kind);
        CREATE TABLE `tabPOS Order`(name,property,outlet,paid,status);
        CREATE TABLE `tabBanquet Receipt`(name,parent,receipt_date,mode,amount,received_by,reference,parenttype,parentfield,kind);
        CREATE TABLE `tabVenue Booking`(name,property);
        CREATE TABLE `tabKamra Posting Record`(source_key,sales_invoice,company,source_property,status);
        CREATE TABLE `tabSales Invoice`(name,company,docstatus,posting_date);
        INSERT INTO `tabVenue Booking` VALUES ('e','hotel');
        INSERT INTO `tabBanquet Receipt` VALUES
        ('a','e','17','Cash',50000,'f',NULL,'Venue Booking','receipts','Payment'),
        ('b','e','19','Bank Transfer',50000,'a','x','Venue Booking','receipts','Payment');
        INSERT INTO `tabKamra Transfer Review` VALUES ('hotel','Approved','JIB',NULL,NULL,'x',50000,'YER',NULL,'a','e');
        INSERT INTO `tabKamra Transfer Review` SELECT * FROM `tabKamra Transfer Review`;
        INSERT INTO `tabKamra Posting Record` VALUES ('einvoice','inv','co','hotel','Posted'),('eapply','inv','co','hotel','Posted');
        INSERT INTO `tabSales Invoice` VALUES ('inv','co',1,'19');
        """)
        def sql(query,args,as_dict=False):
            self.assertTrue(query.strip().startswith('SELECT'))
            query=re.sub(r'%\((\w+)\)s',lambda m: '('+','.join(map(repr,args[m[1]]))+')' if isinstance(args[m[1]],tuple) else repr(args[m[1]]),query)
            cur=self.db.execute(query)
            if as_dict:
                return [Row(**dict(zip([d[0] for d in cur.description],r))) for r in cur]
            return cur.fetchall()
        ctx=patch.dict(sys.modules,{'frappe':Row(db=Row(sql=sql)),
            'kamra_erpnext_integration.hall_finance':Row(key=lambda c,p,e,a:e+a),
            'kamra_erpnext_integration.official_counters':Row(ADMISSION='tickets'),
            'kamra.sarawat_reception_discount':Row(MAJLIS_CODES={'PMJ'})})
        ctx.start()
        self.addCleanup(ctx.stop)
        env={}
        exec(Path('kamra/sarawat_activity.py').read_text(),env)
        self.activity=env['activity']

    def report(self,day):
        groups={k:dict(amount=100000 if day=='19' and k=='hall' else 0) for k in ('rooms','majlis','tickets','hall')}
        return self.activity(dict(day=day,rooms=('DBL',),prop='hotel',company='co'),dict(groups=groups),['e'] if day=='19' else [])

    def test_separate_days(self):
        past=self.report('17')
        now=self.report('19')
        self.assertEqual(past['revenue'],0)
        self.assertEqual(past['receipts']['hall']['Cash'],50000)
        self.assertEqual(now['revenue'],100000)
        self.assertEqual(now['receipts']['total']['total'],50000)
        self.assertEqual(now['receipts']['hall']['JIB'],50000)
        self.assertEqual([(r['collected'],r['earned']) for r in now['hall']],[('17','19'),('19','19')])
        self.assertEqual(self.report('18')['hall'],[])

    def test_channels(self):
        self.db.executescript("""
        INSERT INTO `tabRoom Type` VALUES ('r','hotel','DBL'),('m','hotel','PMJ');
        INSERT INTO tabReservation VALUES ('s','r','hotel'),('p','m','hotel');
        INSERT INTO tabFolio VALUES ('f','s','hotel'),('g','p','hotel');
        INSERT INTO `tabFolio Payment` VALUES ('1','19','Cash',100,'f','Folio','Advance',NULL),
        ('2','19','Bank Transfer',200,'g','Folio','Payment','y'),('3','19','Cash',500,'g','Folio','Security Deposit',NULL);
        INSERT INTO `tabPOS Order` VALUES ('o','hotel','tickets',1,'Delivered');
        INSERT INTO `tabCashier Transaction` VALUES ('4','19','Bank Transfer',300,'hotel','o','a','z','tickets','Payment');
        INSERT INTO `tabKamra Transfer Review` VALUES ('hotel','Approved','KURAIMI','p','g','y',200,'YER',NULL,'a',NULL),
        ('hotel','Approved','ONE_CASH',NULL,NULL,'z',300,'YER','o','a',NULL);
        """)
        self.assertEqual(self.report('19')['advances'],100)
        r=self.report('19')['receipts']
        self.assertEqual((r['rooms']['Cash'],r['majlis']['KURAIMI'],r['tickets']['ONE_CASH'],r['total']['total']),(100,200,300,50600))
        self.db.execute("UPDATE `tabKamra Transfer Review` SET status='Pending'")
        self.assertEqual(self.report('19')['receipts']['total']['other'],50500)

    def test_period_receipt_gl(self):
        import ast
        from decimal import Decimal
        self.db.executescript("""
        ALTER TABLE `tabCashier Transaction` ADD COLUMN folio;
        ALTER TABLE `tabKamra Posting Record` ADD COLUMN journal_entry;
        ALTER TABLE `tabKamra Posting Record` ADD COLUMN payment_entry;
        ALTER TABLE `tabKamra Posting Record` ADD COLUMN posting_date;
        CREATE TABLE `tabGL Entry`(company,voucher_type,voucher_no,posting_date,account,is_cancelled,debit);
        CREATE TABLE tabAccount(name,company,root_type,account_type);
        INSERT INTO tabAccount VALUES ('drawer','co','Asset','Cash'),('wallet','co','Asset','Bank');
        INSERT INTO `tabKamra Posting Record` VALUES
          ('ereceipt:a',NULL,'co','hotel','Posted','J1',NULL,'17'),
          ('ereceipt:b',NULL,'co','hotel','Posted','J2',NULL,'19'),
          ('eapply:a',NULL,'co','hotel','Posted','J3',NULL,'19');
        INSERT INTO `tabGL Entry` VALUES
          ('co','Journal Entry','J1','17','drawer',0,50000),
          ('co','Journal Entry','J2','19','wallet',0,50000),
          ('co','Journal Entry','J2','19','wallet',1,50000),
          ('co','Journal Entry','J3','19','drawer',0,50000);
        """)
        env={'Decimal':Decimal}
        tree=ast.parse(Path('kamra/sarawat_daily.py').read_text())
        tree.body=[fn for fn in tree.body if getattr(fn,'name','') in ('_money','_compare')]
        exec(compile(tree,'day','exec'),env)
        sys.modules['kamra.sarawat_daily']=Row(_money=env['_money'],_compare=env['_compare'])
        sys.modules['kamra_erpnext_integration.pos_posting_review']=Row(source_key=lambda c,p,x:x)
        sys.modules['frappe'].conf={'kamra_native_room_receipt_accounts':{'cashiers':{'a':'drawer'},'providers':{'JIB':'wallet'}}}
        sys.modules['kamra.sarawat_activity']=Row(_tender=self.activity.__globals__['_tender'])
        exec(Path('kamra/sarawat_receipt_check.py').read_text(),env)
        books=dict(verified=True,groups={'hall':dict(amount=100000)})
        params=dict(day='17',last='19',rooms=('DBL',),prop='hotel',company='co')
        rows=[]
        summary=self.activity(params,books,['e'],rows)
        self.assertEqual(summary['receipts']['total']['total'],100000)
        self.assertEqual(len(summary['hall']),2)
        def check():
            return env['reconcile'](params,rows,summary,books)['hall']
        self.assertEqual(check(),dict(amount=100000,ledger=100000,delta=0,state='equal'))
        self.db.execute("UPDATE `tabGL Entry` SET account='drawer' WHERE voucher_no='J2'")
        self.assertEqual(check()['state'],'review')
        self.db.execute("UPDATE `tabGL Entry` SET is_cancelled=1 WHERE voucher_no='J2'")
        self.assertEqual(check()['delta'],-50000)
        books['verified']=False
        self.assertEqual(check()['state'],'unavailable')
