import sqlite3
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch


class HallSerial(TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
        CREATE TABLE `tabVenue Booking`(name,property,venue);
        INSERT INTO `tabVenue Booking` VALUES ('A','P','Hall'),('B','P','Hall'),('C','P','Other');
        CREATE TABLE `tabBanquet Receipt`(name,parent,receipt_date,creation,idx,parenttype,parentfield);
        INSERT INTO `tabBanquet Receipt` VALUES
        ('abc','A','2026-12-28','2026-12-28',1,'Venue Booking','receipts'),
        ('def','B','2026-12-01','2026-12-02',1,'Venue Booking','receipts'),
        ('ghi','A','2027-01-01','2027-01-01',2,'Venue Booking','receipts'),
        ('xyz','C','2026-01-01','2026-01-01',1,'Venue Booking','receipts');
        CREATE TABLE `tabSarawat Hall Serial`(name TEXT PRIMARY KEY,booking TEXT,serial_no TEXT UNIQUE);
        """)
        def sql(query,params):
            return db.execute(query.replace('%s','?').replace(' FOR UPDATE',''),params).fetchall()
        def get(dt,key,fields,for_update=False):
            self.assertTrue(for_update)
            if dt == 'Property':
                return 'P'
            return db.execute('SELECT booking,serial_no FROM `tabSarawat Hall Serial` WHERE name=?',(key,)).fetchone()
        def insert(values):
            self.assertEqual(values['doctype'],'Sarawat Hall Serial')
            return NS(insert=lambda **kw:db.execute("INSERT INTO `tabSarawat Hall Serial` VALUES (?,?,?)",
                (values['receipt_key'],values['booking'],values['serial_no'])))
        def rows(dt,filters,**kw):
            return [NS(name=k,serial_no=n) for k,n in db.execute(
                "SELECT name,serial_no FROM `tabSarawat Hall Serial` WHERE booking=?",(filters['booking'],))]
        self.f = NS(local=NS(site='official'),db=NS(get_value=get,sql=sql),get_doc=insert,get_all=rows,
                    throw=lambda msg:(_ for _ in ()).throw(ValueError(msg)))
        self.env = {}
        with patch.dict('sys.modules',{'frappe':self.f,
                'kamra.sarawat_finance_scope':NS(OFFICIAL='official',PROPERTY='P'),
                'kamra.sarawat_retail':NS(official_hall=lambda:'Hall')}):
            exec(Path('kamra/sarawat_hall_serial.py').read_text(),self.env)
        self.doc = NS(property='P',venue='Hall',name='A',receipts=[NS(name='abc',receipt_date='2026-12-28')])

    def test_backfill_and_reprint(self):
        self.env['backfill']()
        changes = self.db.total_changes
        self.env['backfill']()
        self.env['assign'](self.doc)
        for _ in range(3):
            self.assertEqual(self.env['printed_number'](self.doc,self.doc.receipts[0]), '202600002')
        self.assertEqual(self.db.total_changes,changes)
        self.assertEqual(self.db.execute("SELECT name,serial_no FROM `tabSarawat Hall Serial` ORDER BY serial_no").fetchall(),
                         [('def','202600001'),('abc','202600002'),('ghi','202700001')])

    def test_late_entry_never_renumbers(self):
        self.env['backfill']()
        self.doc.receipts.append(NS(name='more', receipt_date='2026-11-30'))
        self.env['assign'](self.doc)
        self.assertEqual(self.env['numbers'](self.doc)['more'],'202600003')
        self.assertEqual(self.env['numbers'](self.doc)['abc'],'202600002')
        self.assertRaises(ValueError,self.env['_allocate'],'abc','B','2026-12-28')

    def test_other_site_untouched(self):
        self.f.local.site='other'
        changes=self.db.total_changes
        self.env['backfill']()
        self.env['assign'](self.doc)
        self.assertEqual(self.env['printed_number'](self.doc,self.doc.receipts[0]),'abc')
        self.assertEqual(self.db.total_changes,changes)

    def test_unassigned_never_created_by_print(self):
        changes=self.db.total_changes
        self.assertRaises(ValueError,self.env['printed_number'],self.doc,self.doc.receipts[0])
        self.assertEqual(self.db.total_changes,changes)
