import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch

class Command(unittest.TestCase):
    def setUp(self):
        self.day='2026-12-27'
        self.req=NS(method='POST',path='/api/method/kamra.sarawat_owner_command.preview',cookies={'sid':'session'},headers={})
        class Flags(dict):
            __setattr__=dict.__setitem__
        self.store={}
        f=self.f=NS(local=NS(request=self.req),session=NS(user='owner',sid='session',data={}),
            throw=Mock(side_effect=PermissionError),PermissionError=PermissionError,flags=Flags(),
            whitelist=lambda **kw:lambda fn:fn,db=Mock(),cache=NS(
                set_value=lambda k,v,**kw:self.store.update({k:v}),
                delete_value=self.store.pop,get_value=lambda k,**kw:self.store.get(k)))
        def read(sql,args):
            if 'tabCashier Session' in sql:
                return [(r['session'],) for r in self.checks[0]['items']]
            if 'tabCashier Transaction' in sql:
                return [(args[0],self.version)]
            return [(self.day,)]
        self.version='v1'
        f.db.sql.side_effect=read
        f.get_doc=Mock(return_value=NS(property='P',business_date=self.day,status='Open',closed_at=None,modified='v1'))
        self.row=dict(session='65itivnest',cashier_id='ABDO',opening_float=0,transactions=1,cash_taken=2000)
        self.checks=[dict(key='open_tills',severity='block',count=1,items=[self.row])]
        self.report=dict(day=self.day,auto=False,occupied=1,totals={},holds=['ورديات مفتوحة (1)'])
        def owner():
            if f.session.user!='owner':raise PermissionError()
        modules={'frappe':f,'kamra.authz':NS(require_perm=lambda *args:lambda fn:fn),
            'kamra.sarawat_close':NS(owner_only=owner,protected=lambda:True),
            'kamra.sarawat_finance_scope':NS(PROPERTY='P'),
            'kamra.cashier':NS(_recompute_session_totals=lambda *a,**kw:dict(cash=2000,expected_cash=2000)),
            'kamra.folio':NS(audit_clock=lambda p:None),
            'kamra.sarawat_daily':NS(daily=lambda p:self.report),
            'kamra.night_audit':NS(run_checks=lambda *a:self.checks,open_blockers=lambda c:c,draft_acknowledgements=lambda d:[])}
        ctx=patch.dict('sys.modules',modules)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.env={}
        exec(Path('kamra/sarawat_owner_command.py').read_text(),self.env)
    def plan(self):
        return self.env['preview']('P',self.day)
    def submit(self,t,phrase='اعتمد 27/12/2026 مع ترحيل 65itivnest'):
        self.req.path='/api/method/kamra.api.run_night_audit'
        return self.env['confirm']('P',self.day,phrase,t)
    def test_confirm_once(self):
        token=self.plan()['token']
        self.assertFalse(self.f.flags)
        with self.assertRaises(PermissionError):self.submit(token,'اعتمد')
        self.assertEqual(self.submit(token)[0],['open_tills'])
        with self.assertRaises(PermissionError):self.submit(token)
    def test_owner(self):
        self.f.session.user='Administrator'
        with self.assertRaises(PermissionError):self.plan()
    def test_stale(self):
        t=self.plan()['token']
        self.row['cash_taken']=2500
        with self.assertRaises(PermissionError):self.submit(t)
    def test_session(self):
        t=self.plan()['token']
        self.req.cookies['sid']=self.f.session.sid='new'
        with self.assertRaises(PermissionError):self.submit(t)
    def test_other_hold(self):
        self.report['holds'].append('pending')
        self.assertNotIn('token',self.plan())
    def test_date(self):
        t=self.plan()['token']
        self.f.db.sql.side_effect=lambda *a:[('2026-12-28',)]
        with self.assertRaises(PermissionError):self.submit(t)
    def test_expired(self):
        t=self.plan()['token']
        self.store.clear()
        with self.assertRaises(PermissionError):self.submit(t)
    def test_no_agent_or_impersonation(self):
        self.f.flags.kamra_agent_call=True
        with self.assertRaises(PermissionError):self.plan()
        self.f.flags.clear()
        self.f.session.data['impersonated_by']='someone'
        with self.assertRaises(PermissionError):self.plan()
    def test_another_till(self):
        p=self.plan()
        self.row['session']='other'
        with self.assertRaises(PermissionError):self.submit(p['token'],p['phrase'])
    def two(self):
        self.checks[0]['items'].append(dict(self.row,session='123second',cashier_id='AYMEN'))
        self.checks[0]['count']=2
        self.report['holds']=['ورديات مفتوحة (2)']
        return self.plan()
    def test_multi(self):
        p=self.two()
        self.assertEqual(p['phrase'],'اعتمد 27/12/2026 مع ترحيل 123second 65itivnest')
        with self.assertRaises(PermissionError):self.submit(p['token'])
        keys,note=self.submit(p['token'],p['phrase'])
        self.assertEqual(keys,['open_tills'])
        for item in ('123second','65itivnest','ABDO','AYMEN'):self.assertIn(item,note)
        with self.assertRaises(PermissionError):self.submit(p['token'],p['phrase'])
    def test_lock_new_session(self):
        p=self.two()
        self.f.db.sql.side_effect=[[(self.day,)], [('123second',),('65itivnest',),('third',)]]
        with self.assertRaises(PermissionError):self.submit(p['token'],p['phrase'])
    def test_changed_second(self):
        p=self.two()
        self.checks[0]['items'][1]['transactions']+=1
        with self.assertRaises(PermissionError):self.submit(p['token'],p['phrase'])
    def test_multi_hold(self):
        self.two()
        self.report['holds'].append('pending')
        self.assertNotIn('token',self.plan())
    def test_duplicate_session(self):
        self.two()
        self.checks[0]['items'][1]=self.row
        self.assertNotIn('token',self.plan())
    def test_owner_changed(self):
        p=self.two()
        self.f.session.user='Administrator'
        with self.assertRaises(PermissionError):self.submit(p['token'],p['phrase'])
    def test_truncation(self):
        self.two()
        self.checks[0]['truncated']=True
        self.assertNotIn('token',self.plan())
    def test_other_blocker(self):
        self.checks.append(dict(key='other',title='another',severity='block',count=1))
        self.assertNotIn('token',self.plan())

    def test_replaced_transaction(self):
        p=self.two()
        self.version='v2'
        with self.assertRaises(PermissionError):self.submit(p['token'],p['phrase'])
    def test_original_dates_preserved(self):
        self.two()
        self.f.get_doc.return_value.business_date='2026-12-26'
        self.report['holds']=[]
        p=self.plan()
        self.assertEqual([t['date'] for t in p['carry']],['2026-12-26']*2)
        self.assertEqual(self.submit(p['token'],p['phrase'])[0],['open_tills'])
