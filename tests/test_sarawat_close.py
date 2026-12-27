import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class Flags(dict):
    __setattr__ = dict.__setitem__


class Close(unittest.TestCase):
    def setUp(self):
        self.day = '2026-12-19'
        self.request = NS(method='POST',path='/api/method/kamra.api.run_night_audit',
                          cookies={'sid':'mock'},headers={})
        self.f = NS(local=NS(site='live',request=self.request), session=NS(user='owner'),
                    db=Mock(),flags=Flags(),PermissionError=PermissionError,
                    throw=Mock(side_effect=PermissionError))
        self.f.db.sql.return_value = [(self.day,)]
        self.report = dict(day=self.day,auto=False,holds=[])
        self.daily = Mock(return_value=self.report)
        self.tills = Mock(return_value={'count':0})
        modules = {'frappe': self.f, 'kamra.night_audit': NS(check_open_tills=self.tills),'kamra.sarawat_finance_scope': NS(OFFICIAL='live',PROPERTY='P'),
                   'kamra.sarawat_room_alerts':NS(is_monitor_owner=lambda u:u=='owner'),
                   'kamra.sarawat_daily':NS(daily=self.daily)}
        ctx = patch.dict('sys.modules',modules)
        ctx.start()
        self.addCleanup(ctx.stop)
        env = {}
        exec(Path('kamra/sarawat_close.py').read_text(),env)
        self.authorize = env['authorize']
        self.guard = env['require_approval']
        self.holds = env['holds']

    def test_owner_day_only(self):
        with self.assertRaises(PermissionError):
            self.guard('P',self.day)
        self.authorize('P',self.day,self.day)
        self.guard('P',self.day)
        for args in [('P',self.day,'scheduled'),('P','2026-12-20'),('Q',self.day)]:
            with self.assertRaises(PermissionError):
                self.guard(*args)

    def test_hidden_open_shifts_block_close(self):
        self.tills.return_value = {'count':2}
        with self.assertRaises(PermissionError):
            self.authorize('P',self.day,self.day)
        self.assertFalse(self.f.flags)

    def test_nonowner(self):
        for user in ('desk','Administrator','agent','فارس'):
            self.f.session.user=user
            with self.assertRaises(PermissionError):
                self.authorize('P',self.day,self.day)
        self.f.db.sql.assert_not_called()

    def test_stale_missing_or_agent(self):
        for day in ('2026-12-18',None):
            with self.assertRaises(PermissionError):
                self.authorize('P',day,day)
        with self.assertRaises(PermissionError):
            self.authorize('P',self.day,None)
        self.f.flags.kamra_agent_call=True
        with self.assertRaises(PermissionError):
            self.authorize('P',self.day,self.day)
        self.daily.assert_not_called()

    def test_no_override(self):
        self.report['holds']=['open']
        with self.assertRaises(PermissionError):
            self.authorize('P',self.day,self.day)
        self.assertFalse(self.f.flags)

    def test_finance(self):
        counts=dict.fromkeys(('open','variance','tickets','pending','approved'),0)
        books=dict(verified=True,groups={k:dict(state='equal') for k in ('rooms','majlis','tickets','hall')},
                   unknown=0,pending=0,other=0)
        self.assertFalse(self.holds([],books,counts))
        for key in counts:
            self.assertTrue(self.holds([],books,{**counts,key:1}))
        self.assertTrue(self.holds([NS(folios=1,discrepancies=1)],books,counts))
        books['groups']['rooms']['state']='unavailable'
        self.assertTrue(self.holds([],books,counts))
