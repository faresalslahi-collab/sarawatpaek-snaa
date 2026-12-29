from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch


class Morning(TestCase):
    def setUp(self):
        self.day = '2026-12-28'
        self.now = datetime(2026, 12, 29, 11)
        self.f = NS(local=NS(site='live'), session=NS(user='Administrator'), flags={}, db=Mock(), cache=Mock(),
                    throw=Mock(side_effect=PermissionError), PermissionError=PermissionError)
        self.log = None
        self.f.db.get_value.side_effect = lambda dt,*a,**kw: self.day if dt=='Property' else self.log
        self.f.db.sql.return_value = []
        self.f.db.exists.return_value = False
        self.run = Mock(side_effect=self.perform)
        self.checks = [dict(key='open_tills', count=0, severity='block', items=[])]
        self.ledger = Mock(return_value=[])
        self.modules = {
            'frappe':self.f, 'frappe.utils':NS(getdate=lambda d:d, now_datetime=lambda:self.now),
            'kamra.sarawat_finance_scope':NS(OFFICIAL='live',PROPERTY='P'),
            'kamra.sarawat_room_alerts':NS(is_monitor_owner=lambda actor:False),
            'kamra.sarawat_departures':NS(_now=lambda:self.now),
            'kamra.night_audit':NS(record_run=self.record,run_checks=lambda *a:self.checks,open_blockers=lambda c:c[1:]),
            'kamra.folio':NS(run_night_audit=self.run,audit_clock=lambda p:self.now),
            'kamra.sarawat_manager':NS(_valid=lambda:True,_receipt_alerts=self.ledger),
            'kamra.sarawat_shift_guard':NS(outstanding=lambda c:[]),
            'kamra.sarawat_monitor':NS(_summary=lambda p:dict(date=self.day,counts={})),
            'kamra.sarawat_daily':NS(COMPANY='C',ROOM_CODES=[],_books=lambda *a:{},_stays=lambda p:[]),
            'kamra.settings':NS(get_setting=lambda *a:0)}
        context = patch.dict('sys.modules',self.modules)
        context.start()
        self.addCleanup(context.stop)
        env = {}
        exec(Path('kamra/sarawat_close.py').read_text(),env)
        self.guard = env['require_approval']
        self.active = env['morning_active']
        self.holds = Mock(return_value=[])
        context = patch.dict('sys.modules',{'kamra.sarawat_close':NS(_morning_day=env['_morning_day'],holds=self.holds,morning_active=self.active)})
        context.start()
        self.addCleanup(context.stop)
        env = {}
        exec(Path('kamra/sarawat_morning.py').read_text(),env)
        self.env = env
        self.tick = env['tick']

    def record(self,p,trigger,fn):
        self.assertEqual((p,trigger),('P','Scheduled'))
        self.log='attempt'
        return fn()

    def perform(self,prop,day,mode):
        self.assertEqual((prop,day,mode),('P','2026-12-28','scheduled'))
        self.guard(prop,day,mode)
        self.guard(prop,day,'advance')
        self.assertRaises(PermissionError,self.guard,prop,day,'manual')
        self.assertRaises(PermissionError,self.guard,prop,'2026-12-27','scheduled')
        return {'audit':'test'}

    def test_once_and_scope_cleanup(self):
        self.assertRaises(PermissionError,self.guard,'P',self.day,'scheduled')
        self.assertEqual(self.tick(),{'audit':'test'})
        self.tick()
        self.run.assert_called_once()
        self.assertFalse(self.active('P',self.day))
        self.assertRaises(PermissionError,self.guard,'P',self.day,'advance')

    def test_no_request_or_other_site(self):
        self.f.local.request = object()
        self.tick()
        self.f.local.request = None
        self.f.local.site='elsewhere'
        self.tick()
        self.f.local.site='live'
        self.f.session.user='owner'
        self.tick()
        self.run.assert_not_called()

    def test_no_backlog_current_or_late(self):
        for d,h,m in [(29,10,59),(29,11,5),(29,12,0),(28,11,0),(30,11,0)]:
            self.now=datetime(2026,12,d,h,m)
            self.tick()
        self.run.assert_not_called()

    def test_prior_till_blocks_even_if_unlisted(self):
        self.f.db.sql.return_value=[('old',)]
        self.assertTrue(self.tick()['held'])
        self.f.db.sql.return_value=[]
        self.tick()
        self.run.assert_not_called()

    def test_no_overrides(self):
        for check in [self.ledger,self.holds]:
            self.log=None
            check.return_value=['mismatch']
            self.assertTrue(self.tick()['held'])
            check.return_value=[]
        self.log=None
        self.checks.append(dict(title='departures',key='departures',count=1,severity='block'))
        self.assertTrue(self.tick()['held'])
        self.log=None
        self.f.db.exists.return_value=True
        self.assertTrue(self.tick()['held'])
        self.run.assert_not_called()

    def test_reset_on_failure(self):
        self.run.side_effect=RuntimeError
        self.assertRaises(RuntimeError,self.tick)
        self.assertFalse(self.active('P',self.day))

    def setup_carry(self):
        self.rows = [dict(session="new",business_date=self.day,user="desk",cashier_id="A",
                          cash_taken=10000,opening_float=1,transactions=1),
                     dict(session="previous",business_date="2026-12-27",user="desk2",cashier_id="B",
                          cash_taken=0,opening_float=0,transactions=0)]
        self.checks[0].update(count=2,items=self.rows)
        self.modules["kamra.sarawat_monitor"]._summary=lambda p:dict(date=self.day,counts=dict(open=1))
        self.modules["kamra.night_audit"].open_blockers=lambda checks:checks
        self.modules["kamra.night_audit"].acknowledgement_rows=lambda c,k,n,**kw:[(k,n,kw)]
        self.sessions={r["session"]:NS(status="Open",property="P",closed_at=None,user=r["user"],
            cashier=r["cashier_id"],business_date=r["business_date"],variance=0,counted_cash=None,
            expected_cash=r["cash_taken"]+r["opening_float"],opening_float=r["opening_float"],
            modified="v1") for r in self.rows}
        self.f.get_doc=lambda dt,name,for_update:self.sessions[name]
        self.tx="tx1"
        def query(sql,args):
            self.assertIn("FOR UPDATE",sql)
            if "tabCashier Session" in sql:
                return [(n,) for n in self.sessions]
            return [(self.tx,"v1",self.day,"P","Payment","Cash",10000)] if args[0]=="new" else []
        self.f.db.sql.side_effect=query
        def calc(name,persist=True):
            self.assertFalse(persist)
            return dict(expected_cash=10001,cash=10000,opening_float=1) if name=="new" else dict(
                expected_cash=0,cash=0,opening_float=0)
        ctx=patch.dict("sys.modules",{"kamra.cashier":NS(_recompute_session_totals=calc)})
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_multi_day_carry_no_change_or_repeat(self):
        self.setup_carry()
        before=repr(self.sessions)
        def audit(prop,day,mode):
            self.perform(prop,day,mode)
            keys,note,kwargs=self.env["acknowledgements"](day,self.checks)[0]
            self.assertEqual(keys,["open_tills"])
            self.assertTrue(kwargs["auto"])
            self.assertIn("10001",note)
            self.assertIn("previous",note)
            self.env["validate_carry"](day,self.checks)
            return {"audit":"ok"}
        self.run.side_effect=audit
        self.assertEqual(self.tick(),{"audit":"ok"})
        self.tick()
        self.run.assert_called_once()
        self.assertEqual(before,repr(self.sessions))
        self.assertIsNone(self.env["_carry"].get())

    def test_open_with_other_blocker(self):
        self.setup_carry()
        self.checks.append(dict(key="open_pos",count=1,title="POS",severity="block"))
        self.assertTrue(self.tick()["held"])
        self.run.assert_not_called()

    def test_mismatch_held(self):
        self.setup_carry()
        self.sessions["new"].expected_cash=10000
        self.assertTrue(self.tick()["held"])
        self.run.assert_not_called()

    def test_same_price_replaced_movement_aborts(self):
        self.setup_carry()
        def audit(prop,day,mode):
            self.tx="replacement"
            self.env["validate_carry"](day,self.checks)
        self.run.side_effect=audit
        self.assertRaises(PermissionError,self.tick)
        self.assertFalse(self.active("P",self.day))

    def test_no_ledger_override(self):
        self.setup_carry()
        self.ledger.return_value=["unmatched receipt"]
        self.assertTrue(self.tick()["held"])
        self.run.assert_not_called()

    def test_truncated(self):
        self.setup_carry()
        self.checks[0]["truncated"]=True
        self.assertTrue(self.tick()["held"])
        self.run.assert_not_called()

    def test_single_yesterday_with_float_and_one_payment(self):
        self.setup_carry()
        del self.sessions["previous"]
        self.rows.pop()
        self.checks[0]["count"]=1
        def audit(prop,day,mode):
            self.perform(prop,day,mode)
            rows=self.env["validate_carry"](day,self.checks)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0][5],dict(expected_cash=10001,cash=10000,opening_float=1))
            self.assertEqual(len(rows[0][6]),1)
            self.assertEqual(rows[0][1],self.day)
            return {"audit":"once"}
        self.run.side_effect=audit
        self.assertEqual(self.tick(),{"audit":"once"})
        self.tick()
        self.run.assert_called_once()
        self.assertEqual(self.sessions["new"].status,"Open")
        self.assertIsNone(self.sessions["new"].counted_cash)
        self.assertEqual(self.sessions["new"].business_date,self.day)

    def held_log(self):
        self.log = NS(status='Held', run_trigger='Scheduled', audit=None,
                      started_at=datetime(2026,12,29,11,0,25))

    def test_recheck_hold_and_close_once_after_clearance(self):
        self.held_log()
        self.now=datetime(2026,12,29,11,3)
        self.assertIsNone(self.tick())
        self.now=datetime(2026,12,29,11,15)
        self.holds.return_value=['variance']
        self.assertTrue(self.tick()['held'])
        self.run.assert_not_called()
        self.held_log()
        self.log.started_at=self.now
        self.holds.return_value=[]
        self.assertIsNone(self.tick())
        self.now=datetime(2026,12,29,11,30)
        self.assertEqual(self.tick(),{'audit':'test'})
        self.tick()
        self.run.assert_called_once()

    def test_never_retry_terminal_manual_or_existing_runs(self):
        self.now=datetime(2026,12,29,18,15)
        for field, value in [('status','Failed'),('status','Closed'),('status','Skipped'),
                            ('run_trigger','Manual'),('audit','existing'),('started_at',None),
                            ('started_at',datetime(2026,12,29,10))]:
            self.held_log()
            setattr(self.log,field,value)
            self.assertIsNone(self.tick())
        self.held_log()
        self.f.db.exists.return_value=True
        self.assertIsNone(self.tick())
        self.run.assert_not_called()

    def test_retry_stops_at_midnight(self):
        self.held_log()
        self.now=datetime(2026,12,30,0)
        self.assertIsNone(self.tick())
        self.now=datetime(2026,12,29,23,45)
        self.assertEqual(self.tick(),{'audit':'test'})
