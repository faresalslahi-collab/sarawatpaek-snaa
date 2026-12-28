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
        self.checks = [dict(key='open_tills', count=0)]
        self.ledger = Mock(return_value=[])
        self.modules = {
            'frappe':self.f, 'frappe.utils':NS(getdate=lambda d:d),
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
        context = patch.dict('sys.modules',{'kamra.sarawat_close':NS(_morning_day=env['_morning_day'],holds=self.holds)})
        context.start()
        self.addCleanup(context.stop)
        env = {}
        exec(Path('kamra/sarawat_morning.py').read_text(),env)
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
        self.checks.append(dict(title='departures'))
        self.assertTrue(self.tick()['held'])
        self.log=None
        self.f.db.exists.return_value=True
        self.assertTrue(self.tick()['held'])
        self.run.assert_not_called()

    def test_reset_on_failure(self):
        self.run.side_effect=RuntimeError
        self.assertRaises(RuntimeError,self.tick)
        self.assertFalse(self.active('P',self.day))
