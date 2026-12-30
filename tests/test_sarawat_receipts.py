from pathlib import Path
from types import SimpleNamespace as N
from unittest import TestCase
from unittest.mock import Mock, patch

import test_sarawat_hall_serial


class Receipts(TestCase):
    def setUp(self):
        fixture = test_sarawat_hall_serial.HallSerial()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.db, self.f = fixture.db, fixture.f
        self.db.create_function("CONCAT",-1,lambda *a: "".join(map(str,a)))
        self.f.throw = lambda msg,*a: (_ for _ in ()).throw(ValueError(msg))
        self.db.executescript("""
        INSERT INTO `tabSarawat Hall Serial` VALUES ('abc','A','202600001');
        CREATE TABLE `tabFolio`(name,property,reservation);
        INSERT INTO `tabFolio` VALUES ('f','P','res'),('other','elsewhere','other');
        CREATE TABLE `tabFolio Payment`(name, parent,posting_date,creation,parenttype DEFAULT 'Folio',
           parentfield DEFAULT 'payments',payment_kind DEFAULT 'Advance',amount DEFAULT 100,mode DEFAULT 'Cash',
           idempotency_key,refund_of);
        INSERT INTO `tabFolio Payment` (name,parent,posting_date,amount,idempotency_key,refund_of) VALUES
          ('valid','f','2026-12-01',100,NULL,NULL),('mirror','f','2026-12-01',200,'banquet:A:abc',NULL),
          ('void','f','2026-12-01',100,NULL,NULL),('rev','f','2026-12-01',-100,NULL,'void'),
          ('invalid','other','2026-12-01',100,NULL,NULL);
        CREATE TABLE `tabPOS Order`(name,property,status,paid,outlet,payment_mode,paid_amount);
        INSERT INTO `tabPOS Order` VALUES ('ticket','P','Delivered',1,'T','Cash',200),('unpaid','P','Delivered',0,'T','Cash',100);
        CREATE TABLE `tabCashier Transaction`(pos_order,property,kind,amount,folio,creation,business_date);
        INSERT INTO `tabCashier Transaction` VALUES
          ('ticket','P','Payment',100,NULL,'2026-12-02','2026-12-02'),
          ('ticket','P','Payment',100,NULL,'2026-12-02','2026-12-02'),
          ('unpaid','P','Payment',100,NULL,'2026-12-02','2026-12-02'),
          (NULL,'P','Payment',100,'f','2026-12-01','2026-12-01');
        CREATE TABLE `tabRecreation Visit`(name,property,payment_mode,amount,started_at,creation);
        INSERT INTO `tabRecreation Visit` VALUES ('spa','P','Cash',100,'2026-12-03',NULL),
           ('pool','P','Folio',100,'2026-12-03',NULL);
        CREATE TABLE `tabRecreation Membership`(name,property,paid,amount,creation);
        INSERT INTO `tabRecreation Membership` VALUES ('gym','P',1,50,'2027-01-01');
        """)
        sql = self.f.db.sql
        self.f.db.sql = lambda query,params:sql(query.replace('%(prop)s',':prop'),params)
        self.f.whitelist = lambda **kwargs: lambda f:f
        self.f.session = N(user='clerk')
        self.f.get_roles = lambda user: []
        self.f.flags = {}
        self.f.PermissionError = PermissionError
        self.f._dict = lambda p:N(**p)
        self.env = {}
        ctx=patch.dict('sys.modules',{'frappe':self.f,
            'kamra.localization.words':N(amount_in_words=lambda amount,currency:f'{amount} {currency}'),
            'kamra.authz':N(require_perm=lambda *args:lambda fn:fn, is_agent_identity=lambda:False),
            'kamra.sarawat_finance_scope':N(OFFICIAL='official',PROPERTY='P'),
            'kamra.sarawat_hall_serial':N(**fixture.env),
            'kamra.sarawat_room_alerts':N(is_monitor_owner=lambda user:user=='owner'),
            'kamra.sarawat_reception':N(limited=lambda:True),
            'kamra_erpnext_integration.official_counters':N(activity_of=lambda outlet:outlet)})
        ctx.start()
        self.addCleanup(ctx.stop)
        exec(Path('kamra/sarawat_receipts.py').read_text(),self.env)

    def test_shared_sequence_and_repeated_migration(self):
        self.env['backfill']()
        n=self.db.total_changes
        self.env['backfill']()
        self.assertEqual(n,self.db.total_changes)
        self.assertEqual(self.db.execute('SELECT name,serial_no FROM `tabSarawat Hall Serial` ORDER BY serial_no').fetchall(),
            [('abc','202600001'),('FP-valid','202600002'),('POS-ticket','202600003'),('RV-spa','202600004'),('RM-gym','202700001')])

    def test_folio_repeated_save(self):
        p=N(name='valid',refund_of=None,posting_date='2026-12-01',payment_kind='Advance',amount=100,mode='Cash',idempotency_key=None)
        doc=N(name='f',property='P',doctype='Folio',reservation='r',payments=[p],get_doc_before_save=lambda:None)
        self.env['assign'](doc)
        n=self.db.total_changes
        self.env['assign'](doc)
        doc.get_doc_before_save=lambda:doc
        self.env['assign'](doc)
        self.assertEqual(n,self.db.total_changes)
        self.f.db.get_value=Mock(side_effect=['PMJ-A','705'])
        with patch.dict('sys.modules',{'kamra.sarawat_reception_discount':N(MAJLIS_CODES={'PMJ-A'})}):
            data=self.env['decorate_folio'](dict(name='f',payments=[vars(p)]),N(property='P',room='unit',room_type='rt'))
        self.assertEqual(data['payments'][0]['serial_no'],'202600002')
        self.assertEqual(data['payments'][0]['receipt_activity'],'إيجار مجلس')
        self.assertEqual(n,self.db.total_changes)

    def test_order_reprint_access(self):
        row=N(serial_no='202600003',paid_amount=200,amount=200,mode='Cash',payment_mode='Cash',
              posted_by='clerk',outlet='admission',business_date='2026-12-02')
        self.f.db.sql=Mock(return_value=[row])
        self.assertEqual(self.env['order_slip']('ticket')['number'],'202600003')
        self.f.get_doc=Mock(return_value=N(refunded_amount=0))
        bill=dict(grand_total=200,discount_amount=0,tax_parts=[],levy=None,
                  items=[dict(item_name='Entry',rate=100,qty=2,amount=200)],cashier='private@example.org')
        with patch.dict('sys.modules',{'kamra.pos':N(_bill_data=lambda doc:bill)}):
            count=self.db.total_changes
            view=self.env['order_slip']('ticket',1)
            self.assertEqual(view,self.env['order_slip']('ticket',1))
            self.assertEqual(view['number'],'202600003')
            self.assertEqual(view['items'][0]['qty'],2)
            self.assertNotIn('@',str(view))
            self.assertEqual(count,self.db.total_changes)
        row.posted_by='another'
        self.assertRaises(ValueError,self.env['order_slip'],'ticket')
        row.posted_by='clerk'
        row.outlet='grocery'
        self.assertRaises(ValueError,self.env['order_slip'],'ticket')

    def test_other_site(self):
        self.f.local.site='elsewhere'
        n=self.db.total_changes
        self.env['backfill']()
        self.env['assign'](N(property='P'))
        self.assertEqual(n,self.db.total_changes)
