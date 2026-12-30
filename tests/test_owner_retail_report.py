import runpy
import sqlite3
import unittest
from types import SimpleNamespace as Row
from unittest.mock import patch


class RetailReport(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
        create table `tabCashier Transaction`(name,posted_by,pos_order,kind,mode,amount,posted_at,property,business_date,docstatus);
        create table `tabUser`(name,full_name);
        create table `tabPOS Order`(name,property,outlet,paid,status,docstatus);
        insert into `tabPOS Order` values ('A','P','P-البقالة',1,'Delivered',0),('B','P','P-الشيش',1,'Delivered',0),
         ('C','P','P-الشيش',0,'Confirmed',0),('D','P','Other',1,'Delivered',0);
        insert into `tabUser` values ('one','First'),('two','Second');
        """)
        for n,(order,who,kind,mode,value) in enumerate([
                ('A','one','Payment','Cash',700),('A','two','Refund','Cash',-100),
                ('B','two','Payment','Bank Transfer',2500),('C','one','Payment','Bank Transfer',2000),
                ('D','one','Payment','Cash',900)]):
            db.execute("INSERT INTO `tabCashier Transaction` VALUES (?,?,?,?,?,?,'2026-12-30 20:00','P','2026-12-30',0)",
                       (n,who,order,kind,mode,value))
        for field in "owner creation order_total posted_to_folio notes business_date nc".split():
            db.execute("ALTER TABLE `tabPOS Order` ADD COLUMN "+field)
        self.db=db
        db.row_factory=sqlite3.Row
        def query(sql,params,as_dict):
            return [Row(**dict(r)) for r in db.execute(sql.replace('%s','?'),params)]
        def deny(msg,exc=ValueError):
            raise exc(msg)
        self.f=Row(local=Row(site='official'), session=Row(user='owner'), throw=deny,
                   whitelist=lambda methods:lambda fn:fn, PermissionError=PermissionError,
                   conf=dict(kamra_finance_company='sarawatpark',kamra_finance_property='P'),
                   db=Row(sql=query,get_value=lambda *args:None))
        with patch.dict('sys.modules',{'frappe':self.f,
            'kamra.authz':Row(assert_property_access=lambda p:self.assertEqual(p,'P')),
            'kamra.sarawat_finance_scope':Row(OFFICIAL='official',PROPERTY='P'),
            'kamra.business_date':Row(get_business_date=lambda p:'2026-12-30'),
            'kamra.sarawat_room_alerts':Row(is_monitor_owner=lambda user:user=='owner')}):
            self.sales=runpy.run_path("kamra/sarawat_retail_report.py")["sales"]

    def test_ledger(self):
        report=self.sales()
        self.assertEqual(report['net'],3100)
        grocery,shisha=report['outlets']
        self.assertEqual([grocery['net'],grocery['count'],shisha['count']],[600,1,1])
        self.assertEqual(shisha['employees'][0]['transfers'],2500)
        self.assertEqual({e['employee']:e['net'] for e in grocery['employees']},{'First':700,'Second':-100})
        self.assertEqual(self.sales('2026-12-29')['net'],0)
        for day in ('2026-12-31','bad'):
            self.assertRaises(ValueError,self.sales,day)

    def test_access(self):
        for user in ('Guest','Administrator','employee'):
            self.f.session.user=user
            self.assertRaises(PermissionError,self.sales)
        self.f.session.user='owner'
        self.f.local.site='another'
        self.assertRaises(PermissionError,self.sales)

    def test_non_cash(self):
        for i,n in enumerate(["Retail:Credit","Retail:Advance","Room"]):
            self.db.execute("INSERT INTO `tabPOS Order` VALUES (?,'P','P-البقالة',0,'Delivered',0,'one','',500,?,?,'2026-12-30',0)",(str(i),int(i==2),n))
        r=self.sales()
        self.assertEqual(r['net'],4600)
        a=next(x for x in r['outlets'][0]['employees'] if x['employee']=="First")
        self.assertEqual((a['cash'],a['credit'],a['advance'],a['room']),(700,500,500,500))

    def test_partial_counted_once(self):
        self.db.execute("INSERT INTO `tabPOS Order` VALUES ('E','P','P-البقالة',0,'Delivered',0,'one','',500,0,'Retail:Credit','2026-12-30',0)")
        self.db.execute("INSERT INTO `tabCashier Transaction` VALUES (88,'one','E','Payment','Cash',200,'','P','2026-12-30',0)")
        report=self.sales()
        self.assertEqual(report['net'],3600)
        a=next(x for x in report['outlets'][0]['employees'] if x['employee']=="First")
        self.assertEqual((a['cash'],a['credit'],a['count']),(900,300,2))
