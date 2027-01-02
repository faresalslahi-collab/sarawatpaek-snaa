"""Isolated mocked row/ledger acceptance; not a real MariaDB/ERPNext test."""
import importlib
import sys
import types
import unittest
from unittest.mock import patch
from decimal import Decimal
from collections import Counter
import json
from hashlib import sha256

from test_sarawat_posnext_room_charge_final import Row, Denied, Fake, module, PROPERTY

MOD='kamra.sarawat_posnext_room_cart_final'
OLD='kamra.sarawat_posnext_room_charge_final'

class CartTests(unittest.TestCase):
    def setUp(self):
        self.f=Fake()
        self.f.session.user='posnext-grocery-room-test-20270102@example.com'
        self.patcher=patch.dict(sys.modules,{
            'frappe':self.f,
            'kamra.pos_interface':module('kamra.pos_interface',_charge_name=lambda *a:'KEY'),
            'kamra_erpnext_integration':module('kamra_erpnext_integration'),
            'kamra_erpnext_integration.pos_posting_review':module('kamra_erpnext_integration.pos_posting_review',source_key=lambda *a:'MARKER'),
        }); self.patcher.start()
        sys.modules.pop(OLD,None);sys.modules.pop(MOD,None)
        self.m=importlib.import_module(MOD)
        self.ctx=dict(site=self.m.SITE,property=PROPERTY,company='sarawatpark',user=self.f.session.user,profile='POSNEXT-TEST-GROCERY-ROOM-20270102',shift='TEST-SHIFT',reservation=self.m.RESERVATION,folio=self.m.FOLIO,business_date='2026-12-13',ticket='POSNEXT-FINAL-ROOM-TEST-GROCERY')
        self.binding={'customer':'Guest AR','company':'sarawatpark','property':PROPERTY}
        self.q=dict(context=self.ctx,charge_type='Food & Beverage',transaction_code='2000',account_code='4116-01',center_code='SP-05',income_account='Grocery',cost_center='Grocery CC',selling_price_list='Standard Selling',amount='250.00',fingerprint='HASH',
            items=[dict(item_code='Stock',qty='1',uom='Nos',rate='150',amount='150',conversion_factor='1',stock=True,warehouse='WH'),dict(item_code='Service',qty='1',uom='Nos',rate='100',amount='100',conversion_factor='1',stock=False,warehouse=None)],
            stock=[dict(item_code='Stock',warehouse='WH',qty='1')])
        self.q['fingerprint']=sha256(json.dumps({k:v for k,v in self.q.items() if k!='fingerprint'},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        self.row=Row(name='CHARGE',idempotency_key='KEY',charge_type='Food & Beverage',transaction_code='2000',amount=250,total=250,gst_amount=0,posting_date='2026-12-13')
        self.folio=Row(name=self.m.FOLIO,reservation=self.m.RESERVATION,property=PROPERTY,balance=1250,charges=[self.row],payments=[])
        self.rec=Row(property=PROPERTY,reservation=self.m.RESERVATION,folio=self.m.FOLIO,posted_by=self.ctx['user'],outlet_name=self.ctx['profile'],ticket_id=self.ctx['ticket'],posnext_shift=self.ctx['shift'],posnext_cart_hash=self.q['fingerprint'],posnext_cart_json=json.dumps(self.q),amount=250)
        self.ledger=[Row(ledger='Guest',debit=250,credit=0,transaction_code='2000',business_date='2026-12-13')]
        self.markers=[Row(status='Invoiced',sales_invoice='INV',payment_entry=None)]
        self.inv=types.SimpleNamespace(name='INV',company='sarawatpark',docstatus=1,customer='Guest AR',is_pos=0,update_stock=1,payments=[],grand_total=250,outstanding_amount=250,total_taxes_and_charges=0,posting_date='2026-12-13',debit_to='AR',items=[Row(**{k:r[k] for k in ('item_code','uom','qty','conversion_factor','rate','amount')},income_account='Grocery',cost_center='Grocery CC') for r in self.q['items']])
        self.inv.get=lambda k:getattr(self.inv,k,None)
        self.stock=[Row(item_code='Stock',warehouse='WH',actual_qty=-1,stock_value_difference=-50,qty_after_transaction=1,posting_date='2026-12-13')]
        self.gl=[Row(account='AR',debit=250,credit=0,cost_center=None,party_type='Customer',party='Guest AR',against_voucher_type='Sales Invoice',against_voucher='INV',posting_date='2026-12-13'),Row(account='Grocery',debit=0,credit=250,cost_center='Grocery CC',posting_date='2026-12-13'),Row(account='COGS',debit=50,credit=0,cost_center='Grocery CC',posting_date='2026-12-13'),Row(account='Inventory',debit=0,credit=50,cost_center=None,posting_date='2026-12-13')]
        self.f.get_all=lambda dt,**kw:{'Folio Ledger Entry':self.ledger,'Kamra Posting Record':self.markers,'Stock Ledger Entry':self.stock,'GL Entry':self.gl,'Sales Invoice':['INV']}[dt]
        self.f.get_doc=lambda dt,name=None:{'External POS Charge':self.rec,'Sales Invoice':self.inv,'Warehouse':Row(name='WH',company='sarawatpark',disabled=0,is_group=0)}[dt]
        self.f.db.get_value=lambda dt,name,fields,**kw: (1 if dt=='Bin' else ('COGS' if isinstance(name,dict) else {'AR':'1310','Grocery':'4116-01','COGS':'5111','Inventory':'1410','Cash':'1114'}[name]))
        self.f.db.exists=lambda *a:True
        self.f.flags[self.m.FLAG]=self.q

    def tearDown(self):
        sys.modules.pop(MOD,None);sys.modules.pop(OLD,None);self.patcher.stop()

    def proof(self,replay=False):return self.m._proof(self.folio,'KEY',self.q,self.binding,replay=replay)
    def payload(self):return self.m.posting_payload(self.folio,self.row,Row(name='sarawatpark'),self.binding)

    def test_payload_stock_invoice(self):
        p=self.payload(); self.assertEqual(p['update_stock'],1);self.assertEqual(p['items'][0]['expense_account'],'COGS');self.assertEqual(p['items'][0]['warehouse'],'WH');self.assertNotIn('warehouse',p['items'][1]);self.assertEqual(p['taxes'],[])
    def test_payload_absent_flag_falls_through(self):
        self.f.flags[self.m.FLAG]=None;self.assertIsNone(self.payload())
    def test_payload_marker_tamper(self):
        self.rec.posnext_cart_hash='different'
        with self.assertRaises(Denied):self.payload()
    def test_payload_other_charge_denied(self):
        self.row.idempotency_key='different'
        with self.assertRaises(Denied):self.payload()
    def test_payload_wrong_site_denied(self):
        self.f.local.site='sarawatpark-official.nvi.frappe.cloud'
        with self.assertRaises(Denied):self.payload()
    def test_exact_mixed_proof(self):
        r=self.proof();self.assertEqual(r['invoice'],'INV');self.assertEqual(Decimal(r['stock_cost']),50);self.assertFalse(r['duplicate'])
    def test_stock_double_issue_denied(self):
        self.stock.append(self.stock[0])
        with self.assertRaises(Denied):self.proof()
    def test_negative_stock_denied(self):
        self.stock[0].qty_after_transaction=-1
        with self.assertRaises(Denied):self.proof()
    def test_wrong_stock_cost_denied(self):
        self.stock[0].stock_value_difference=-40
        with self.assertRaises(Denied):self.proof()
    def test_wrong_income_or_cash_denied(self):
        for account in ('Cash','Inventory'):
            old=self.gl[1].account;self.gl[1].account=account
            with self.assertRaises(Denied):self.proof()
            self.gl[1].account=old
    def test_wrong_invoice_item_denied(self):
        self.inv.items[0].uom='Carton'
        with self.assertRaises(Denied):self.proof()
    def test_duplicate_marker_denied(self):
        self.markers.append(self.markers[0])
        with self.assertRaises(Denied):self.proof()
    def test_payment_disallowed_post_and_unproven_replay(self):
        self.inv.outstanding_amount=0
        with self.assertRaises(Denied):self.proof()
        with self.assertRaises(Denied):self.proof(replay=True)
        self.markers[0].status="Posted"
        with self.assertRaises(Denied):self.proof(replay=True) # protected Jaib fixture
        self.inv.outstanding_amount=250
        self.markers[0].status="Invoiced"
        self.assertTrue(self.proof(replay=True)['duplicate'])
        self.inv.payments=[Row(amount=250)]
        with self.assertRaises(Denied):self.proof(replay=True)

    def test_second_fixture_scope_exact(self):
        self.assertEqual(self.m._fixture("POSNEXT-TEST-SHISHA-20270102", self.m.CASH_RESERVATION),
                         (self.m.CASH_GUEST,self.m.CASH_GUEST_NAME,self.m.CASH_FOLIO))
        self.assertEqual(self.m._fixture(self.ctx['profile'],self.m.RESERVATION),(self.m.GUEST,self.m.GUEST_NAME,self.m.FOLIO))
        for profile,res in [(self.ctx['profile'],self.m.CASH_RESERVATION),("POSNEXT-TEST-SHISHA-20270102","RES-2027-00002"),("Administrator",self.m.CASH_RESERVATION)]:
            with self.assertRaises(Denied):self.m._fixture(profile,res)

    def test_payload_second_fixture_requires_bound_context(self):
        profile="POSNEXT-TEST-SHISHA-20270102"
        self.ctx.update(profile=profile,user=self.m.PROFILES[profile][0],reservation=self.m.CASH_RESERVATION,folio=self.m.CASH_FOLIO)
        self.folio.name=self.m.CASH_FOLIO;self.folio.reservation=self.m.CASH_RESERVATION
        self.rec.folio=self.m.CASH_FOLIO;self.rec.reservation=self.m.CASH_RESERVATION
        self.q["stock"]=[];self.q["items"]=[self.q["items"][1]];self.q["account_code"]="4115-01";self.q["center_code"]="SP-04";self.rec.outlet_name=profile;self.rec.posted_by=self.ctx['user'];self.rec.posnext_cart_json=json.dumps(self.q)
        self.assertEqual(self.payload()['update_stock'],0)
        self.folio.name=self.m.FOLIO
        with self.assertRaises(Denied):self.payload()

    def cash_fixture(self):
        self.folio.name=self.m.CASH_FOLIO; self.folio.reservation=self.m.CASH_RESERVATION
        self.inv.outstanding_amount=0
        self.txn=Row(name='TXN',folio=self.m.CASH_FOLIO,property=PROPERTY,kind='Payment',mode='Cash',amount=300,business_date='2026-12-13',session='TILL',posted_by='synthetic@example.com')
        self.till=Row(name='TILL',property=PROPERTY,cashier='TEST-CASH',user='synthetic@example.com',outlet=None)
        self.pe=types.SimpleNamespace(name='PE',docstatus=1,company='sarawatpark',payment_type='Receive',party_type='Customer',party='Guest AR',paid_from='AR',paid_to='TEST-CASH-ACCOUNT',paid_amount=300,received_amount=300,unallocated_amount=0,posting_date='2026-12-13',references=[Row(reference_doctype='Sales Invoice',reference_name='INV',allocated_amount=250),Row(reference_doctype='Sales Invoice',reference_name='OTHER',allocated_amount=50)])
        self.links=[Row(parent='PE',allocated_amount=250)]
        self.receipt_markers=[Row(source_key='MARKER',review_reason='Folio receipt: TXN')]
        self.receipt_gl=[Row(account='TEST-CASH-ACCOUNT',debit=300,credit=0,posting_date='2026-12-13'),Row(account='AR',debit=0,credit=250,posting_date='2026-12-13'),Row(account='AR',debit=0,credit=50,posting_date='2026-12-13')]
        self.f.conf['kamra_native_room_receipt_accounts']={'cashiers':{'TEST-CASH':'TEST-CASH-ACCOUNT'}}
        self.f.get_all=lambda dt,**kw:{'Payment Entry Reference':self.links,'Kamra Posting Record':self.receipt_markers,'GL Entry':self.receipt_gl}[dt]
        self.f.get_doc=lambda dt,name=None:{'Payment Entry':self.pe,'Cashier Transaction':self.txn,'Cashier Session':self.till}[dt]
        self.f.db.exists=lambda *a:False

    def cash_proof(self):self.m._cash_replay_proof(self.folio,self.inv,Decimal(250),Decimal(0),self.binding)
    def test_settled_replay_precise_native_cash_allocation(self):
        self.cash_fixture();self.cash_proof()
    def test_settled_replay_rejects_wrong_folio_operator_and_account(self):
        self.cash_fixture()
        for row,k,v in [(self.txn,'folio',self.m.FOLIO),(self.txn,'posted_by','actual_staff@example.com'),(self.till,'cashier','OTHER-TILL')]:
            old=row[k];row[k]=v
            with self.assertRaises(Denied):self.cash_proof()
            row[k]=old
    def test_settled_replay_rejects_missing_duplicate_or_wrong_receipt(self):
        self.cash_fixture()
        self.receipt_markers=[]
        with self.assertRaises(Denied):self.cash_proof()
        self.receipt_markers=[Row(source_key='MARKER',review_reason='Folio receipt: TXN')]*2
        with self.assertRaises(Denied):self.cash_proof()
        self.receipt_markers=[Row(source_key='WRONG',review_reason='Folio receipt: TXN')]
        with self.assertRaises(Denied):self.cash_proof()
    def test_settled_replay_rejects_wrong_allocations_and_income(self):
        self.cash_fixture();self.links[0].allocated_amount=200
        with self.assertRaises(Denied):self.cash_proof()
        self.links[0].allocated_amount=250;self.receipt_gl[2].account='Revenue'
        with self.assertRaises(Denied):self.cash_proof()
    def test_settled_replay_rejects_stock_post(self):
        self.cash_fixture();self.f.db.exists=lambda *a:True
        with self.assertRaises(Denied):self.cash_proof()
    def test_existing_immutable_request(self):
        scope=(Row(name=self.ctx['profile']),None,self.folio,self.binding,None,None,None,self.ctx)
        req=[{k:r[k] for k in ('item_code','uom','qty')} for r in self.q['items']]
        self.assertEqual(self.m._existing(scope,'KEY',req),self.q)
        req[0]['qty']='2'
        with self.assertRaises(Denied):self.m._existing(scope,'KEY',req)
    def test_scope_wrong_site_and_operator_denied_before_other_reads(self):
        self.f.local.site='official'
        with self.assertRaises(Denied):self.m._scope(self.ctx['profile'],self.ctx['shift'],self.ctx['reservation'],self.ctx['ticket'])
        self.f.local.site=self.m.SITE;self.f.session.user='Administrator'
        with self.assertRaises(Denied):self.m._scope(self.ctx['profile'],self.ctx['shift'],self.ctx['reservation'],self.ctx['ticket'])
