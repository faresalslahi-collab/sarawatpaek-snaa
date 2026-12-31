"""Exercise the real decision function with isolated records and a mock ledger."""
import ast
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
API = ast.parse((ROOT / 'kamra/api.py').read_text())
DECIDE = next(f for f in API.body if getattr(f, 'name', '') == 'decide_allowance')
DECIDE.decorator_list = []
SITE = 'sarawatpark-official.nvi.frappe.cloud'
PROP = 'فندق ومنتجع السروات بارك'


class Record(NS):
    def get(self, key):
        return getattr(self, key, None)


class OwnerPin(unittest.TestCase):
    def setUp(self):
        self.req = r = Record(name='R', property=PROP, folio='F', reservation='S', amount=100,
            gst_rate=0, kind='Allowance', requested_by='owner', channel='Desk', reason='تعطل المكيف',
            status='Pending', flags=NS(), serial=None, save=Mock())
        self.bill = Record(property=PROP, folio_type='Guest', reservation='S', status='Open',
                           invoice_number=None, charges=[Record(charge_type='Room')])
        self.other = None
        def lookup(dt, key, field, **kw):
            if dt == 'Allowance Request':
                return self.other if isinstance(key, dict) else r
            return self.bill.status if field == 'status' else 'F'
        self.f = f = NS(local=NS(site=SITE), flags=NS(), session=NS(user='owner'),
            PermissionError=PermissionError, throw=Mock(side_effect=PermissionError),
            get_doc=lambda dt,*a,**kw: {'Allowance Request':r, 'Folio':self.bill,
                'Reservation':NS(property=PROP,status='Checked In',room='A',group_booking=None,name='S')}[dt],
            db=NS(get_value=lookup,count=lambda *a:1))
        self.auth = NS(is_agent_identity=lambda:False, verify_supervisor=Mock())
        mods = {'frappe':f, 'kamra.authz':self.auth,
            'kamra.credit':NS(_is_agent=lambda:False), 'kamra.localization':NS(money_text=str),
            'kamra.sarawat_reception_discount':NS(is_scoped_property=lambda p:False),
            'kamra.sarawat_room_alerts':NS(is_monitor_owner=lambda user:user=='owner'),
            'kamra.sarawat_departures':NS(estimate=lambda stay:dict(due=100)),
            'kamra.webhooks':NS(emit_approval=Mock())}
        context = patch.dict(sys.modules, mods)
        context.start()
        self.addCleanup(context.stop)
        for name in ['kamra.sarawat_stay_allowance', 'kamra.sarawat_finance_scope']:
            sys.modules.pop(name, None)
        self.writer = Mock()
        self.role = Mock(return_value=True)
        scope = dict(frappe=f,cint=int,flt=float,_=str,assert_property_access=Mock(),
                     now_datetime=Mock(),_may_approve_allowance=self.role,
                     _allowance_approver_roles=lambda prop:(),_post_allowance=self.writer)
        exec(compile(ast.Module(body=[DECIDE],type_ignores=[]),'api.py','exec'),scope)
        self.decide = scope['decide_allowance']

    def denied(self, **kwargs):
        with self.assertRaises(PermissionError):
            self.decide('R', **kwargs)
        self.writer.assert_not_called()
        self.req.save.assert_not_called()

    def test_reason_before_pin_or_writer(self):
        self.req.requested_by = 'desk'
        for value in ('خصم', 'خـصم ٥٠٪', 'خَصْم فقط', 'خصم خصم', 'خصم استثنائي',
                      'خصم حسب طلب المدير', '...', 'discount only', '١٢٣٤', 'بدون سبب'):
            self.req.reason = value
            self.denied(pin='1234')
        self.auth.verify_supervisor.assert_not_called()

    def test_document_checks_before_insert(self):
        import runpy
        with patch.dict(sys.modules, {'frappe.model.document':NS(Document=object)}), patch.object(self.f, '_', str, create=True):
            model = runpy.run_path('kamra/kamra/doctype/allowance_request/allowance_request.py')['AllowanceRequest']
            self.req.is_new = lambda: True
            self.req.reason = 'خصم'
            with self.assertRaises(PermissionError):
                model.validate(self.req)
            self.req.reason = 'انقطاع المياه'
            model.validate(self.req)
            self.req.requested_by = 'somebody else'
            with self.assertRaises(PermissionError):
                model.validate(self.req)
            self.req.requested_by = self.req.decided_by = self.f.session.user = 'manager'
            self.req.status = 'Approved'
            self.req.flags.kamra_decision = True
            with self.assertRaises(PermissionError):
                model.validate(self.req)
            self.writer.assert_not_called()

    def test_same_session_only(self):
        self.req.requested_by = 'desk'
        self.f.session.user = 'manager'
        self.denied(supervisor='owner',supervisor_pin='1234')
        self.denied(pin='1234')

    def test_reason_examples(self):
        from kamra.sarawat_discount_reason import clear_reason, require_reason
        for reason in ['تعطل المكيف', 'تأخر تسليم الغرفة', 'انقطاع المياه', 'عكس قبض غير مستلم', 'AC stopped working']:
            self.assertTrue(clear_reason(reason))
        require_reason('other','خصم')
        with self.assertRaises(PermissionError):
            require_reason(PROP,'خصم')

    def test_owner_and_retry(self):
        self.decide('R', pin='1234')
        self.auth.verify_supervisor.assert_called_once_with(PROP,'owner','1234')
        self.assertEqual(self.req.decided_by,'owner')
        self.assertNotIn('1234', self.req.decision_note)
        with self.assertRaises(PermissionError):
            self.decide('R',pin='1234')
        self.writer.assert_called_once()
        self.req.save.assert_called_once()

    def test_pin_and_delegation(self):
        self.denied()
        self.denied(supervisor='owner',supervisor_pin='1234')
        self.auth.verify_supervisor.side_effect = PermissionError
        self.denied(pin='9999')
        self.auth.verify_supervisor.assert_called_once()

    def test_not_owner(self):
        self.f.session.user = self.req.requested_by = 'manager'
        self.denied(pin='1234')

    def test_scope(self):
        for obj, key, value in [(self.f.local,'site','other'),(self.req,'property','other'),
                (self.req,'kind','Write Off'),(self.req,'kind','Closed Folio Correction'),
                (self.req,'channel','MCP'),(self.req,'reason','عكس قبض غير مستلم'),
                (self.bill,'folio_type','Company'),(self.bill,'reservation','other'),
                (self.bill,'status','Closed'),(self.req,'amount',101),(self.req,'serial','existing')]:
            with self.subTest(key=key,value=value), patch.object(obj,key,value):
                self.denied(pin='1234')
        self.f.flags.kamra_agent_call = 'Chat'
        self.denied(pin='1234')

    def test_duplicate(self):
        self.other = 'previous'
        self.denied(pin='1234')

    def test_role(self):
        self.role.return_value = False
        self.denied(pin='1234')

    def test_regular_review(self):
        self.req.requested_by = 'desk'
        self.decide('R',pin='1234')
        self.writer.assert_called_once()
        self.assertEqual(self.req.decision_note,'')


class ClosedCash(unittest.TestCase):
    setUp = OwnerPin.setUp
    denied = OwnerPin.denied
    def test_correction_requires_request_and_pin(self):
        self.bill.status = 'Closed'
        bridge = Mock(return_value='تصحيح قبض / J1')
        self.decide.__globals__['_allowance_serial'] = lambda prop: 'one'
        with patch.dict(sys.modules, {'kamra_erpnext_integration.closed_room_cash':NS(post=bridge)}):
            self.denied(receipt_confirmation='proof')
            self.denied(pin='1234')
            self.denied(pin='1234', supervisor='owner', receipt_confirmation='proof')
            bridge.assert_not_called()
            self.decide('R',pin='1234',receipt_confirmation='proof')
            self.assertEqual(self.req.status,'Approved')
            with self.assertRaises(PermissionError):
                self.decide('R',pin='1234',receipt_confirmation='proof')
            bridge.assert_called_once_with(self.req,'proof')
            self.writer.assert_not_called()

    def test_pending_guard(self):
        self.other="pending"
        from kamra.sarawat_stay_allowance import guard_pending_cash
        self.bill.is_new=lambda:False
        self.bill.name='F'
        self.bill.get_doc_before_save=lambda:Record(status='Open',payments=[])
        self.bill.payments=[Record(name='cash',mode='Cash',amount=100)]
        with self.assertRaises(PermissionError):
            guard_pending_cash(self.bill)
        self.other=None
        guard_pending_cash(self.bill)
        self.other="pending"
        self.bill.payments=[]
        guard_pending_cash(self.bill)
        self.bill.status='Closed'
        with self.assertRaises(PermissionError):
            guard_pending_cash(self.bill)
        self.f.local.site='other'
        guard_pending_cash(self.bill)

    def test_pending_departure_notice(self):
        from kamra.sarawat_stay_allowance import guard_departure, show_blocked_room
        self.f.cache = Mock()
        self.other = "pending"
        stay = NS(property=PROP, status="Checked In", name="S")
        with self.assertRaises(PermissionError):
            guard_departure(stay)
        self.f.cache.set_value.assert_called_once_with("sarawat:blocked:pending",1,expires_in_sec=86400)
        row = NS(room="R", name="pending")
        show_blocked_room(row)
        self.assertEqual(row.blocked_room, "F")
        self.f.cache.set_value.side_effect = RuntimeError
        with self.assertRaises(PermissionError):
            guard_departure(stay)
        self.other = None
        guard_departure(stay)
