"""Whole unpaid correction request, independent approval and native rollback tests."""
import importlib
import sys
import unittest
from unittest.mock import patch
from decimal import Decimal
from types import SimpleNamespace
from test_sarawat_posnext_room_charge_final import Fake, Row, module, PROPERTY
from kamra.sarawat_posnext_room_release_policy import ScopeError

MOD="kamra.sarawat_posnext_room_release_correction"
CART="kamra.sarawat_posnext_room_release_cart"
SCOPE="kamra.sarawat_posnext_room_release_scope"
PROOF="kamra.sarawat_posnext_room_release_proof"
class CorrectionTest(unittest.TestCase):
    def setUp(self):
        self.f=Fake();f=self.f
        self.requester=f.session.user
        self.reviewer="correction-review@example.com"
        f.conf["sarawat_posnext_room_correction_v2"]={"enabled":1,"site":f.local.site,"company":"sarawatpark",
            "property":PROPERTY,"reviewers":[self.reviewer]}
        self.key="EPC-KEY";self.ticket="POSNEXT-ROOM-ABC12345"
        self.ctx=dict(site=f.local.site,company="sarawatpark",property=PROPERTY,user=self.requester,profile="PROFILE",
                      shift="SHIFT",folio="FOLIO",reservation="RES",business_date="2026-12-13",ticket=self.ticket)
        self.q=dict(context=self.ctx,amount="300.00",fingerprint="HASH",room="ROOM",guest="G",customer="Guest AR",
             stock=[dict(item_code="STOCK",warehouse="WH",qty="12")],
             items=[dict(item_code="STOCK",uom="Pack",qty="1")],transaction_code="2000")
        self.charge=Row(name="CHARGE",idempotency_key=self.key,total=300,amount=300)
        self.folio=Row(name="FOLIO",property=PROPERTY,status="Open",balance=500,charges=[self.charge],payments=[])
        self.inv=Row(name="INV",docstatus=1,outstanding_amount=300)
        self.marker=Row(name="MARKER",status="Invoiced")
        self.req=None;self.bin=Decimal(2);self.cancel_calls=0;self.pin_calls=0;self.rollback_calls=0
        self.bad_reversal=False;self.extra_payment=False;self.active_gl=False;self.wrong_stock=False
        self.rec=Row(name=self.key,posnext_cart_json=__import__("json").dumps(self.q),posnext_cart_hash="HASH",
                     ticket_id=self.ticket,folio="FOLIO")
        self.ledger=Row(ledger="Guest",debit=0,credit=300,business_date="2026-12-13",
                        reversal_of="ORIG-LEDGER",transaction_code="2000")
        self.f.get_roles=lambda u:["System Manager"] if u==self.reviewer else []
        self.f.utils=Row(now=lambda:"DATE")
        self.f.db.get_value=self.get_value;self.f.db.set_value=self.set_value
        self.f.db.exists=self.exists;self.f.db.rollback=self.rollback
        self.f.get_all=self.get_all;self.f.get_doc=self.get_doc
        self.native=module("kamra_erpnext_integration.native_cash",POSNEXT_ROOM_CART_CORRECTION_VERSION=2,
                           cancel_unpaid_folio_service=self.cancel,POSNEXT_ROOM_CART_PAID_CASH_VERSION=1,
                           refund_room_charge=self.refund)
        self.patch=patch.dict(sys.modules,{"frappe":f,"kamra.authz":module("kamra.authz",
            restricted_properties=lambda u:{PROPERTY},assert_property_access=lambda p:None,require_cashier_pin=self.pin),
            "kamra.pos_interface":module("kamra.pos_interface",_charge_name=lambda *a:self.key),
            "kamra_erpnext_integration":module("kamra_erpnext_integration"),
            "kamra_erpnext_integration.native_cash":self.native,
            "kamra_erpnext_integration.pos_posting_review":module("kamra_erpnext_integration.pos_posting_review",source_key=lambda *a:"SOURCE")})
        self.patch.start()
        for m in (MOD,CART,SCOPE,PROOF):sys.modules.pop(m,None)
        self.m=importlib.import_module(MOD)
        self.p2=patch.multiple(self.m,resolve_scope=lambda *a,**kw:None,_existing=lambda *a:self.q,
                _snapshot=self.snapshot,_fingerprint=lambda q:"HASH")
        self.p2.start()
    def tearDown(self):
        self.p2.stop()
        for m in (MOD,CART,SCOPE,PROOF):sys.modules.pop(m,None)
        self.patch.stop()
    def snapshot(self,*a,**kw):
        return self.key,self.q,self.folio,self.charge,self.inv,self.marker
    def exists(self,dt,filters):
        if dt==self.m.DOCTYPE:return self.req is not None
        if dt=="GL Entry":return self.active_gl
        return False
    def get_value(self,dt,name,field,**kw):
        if dt=="User":return 1
        if dt=="Sales Invoice":return self.inv.docstatus
        if dt=="Kamra Posting Record":return self.marker.status
        if dt=="Bin":return self.bin
        raise AssertionError((dt,name,field))
    def get_all(self,dt,**kw):
        if dt=="User Permission":return ["GRANT"]
        if dt=="Folio Ledger Entry":return ["ORIG-LEDGER"] if kw.get("pluck") else [self.ledger]
        if dt=="Kamra Posting Record":return [Row(name="MARKER",status=self.marker.status,sales_invoice="INV",review_reason="FOLIO")]
        raise AssertionError(dt)
    def get_doc(self,dt,name=None,**kw):
        if isinstance(dt,dict):
            doc=Row(dt,name=dt["request_id"])
            doc.insert=lambda **k:setattr(self,"req",doc)
            return doc
        return {"External POS Charge":self.rec,self.m.DOCTYPE:self.req,"Folio":self.folio}[dt]
    def set_value(self,dt,name,vals):
        assert dt==self.m.DOCTYPE and name==self.req.name
        self.req.update(vals)
    def pin(self,*a):self.pin_calls+=1
    def cancel(self,folio,row,reason,pin=None):
        self.cancel_calls+=1
        state=self.f.flags.get(self.m.FLAG)
        self.assertEqual(state["key"],self.key);self.assertEqual(state["operation"],"unpaid")
        self.assertTrue(self.f.flags.kamra_mute_webhooks)
        self.inv.docstatus=2;self.marker.status="Cancelled"
        self.folio.charges.append(Row(name="REV",reversal_of="CHARGE",total=-100 if self.bad_reversal else -300,
                                      amount=-300,gst_amount=0))
        self.folio.balance-=300
        if self.extra_payment:self.folio.payments.append(Row(name="PAY",amount=5,mode="Cash"))
        self.bin+=Decimal(0 if self.wrong_stock else 12)
        return dict(status="Cancelled",sales_invoice="INV")
    def refund(self,*args,**kwargs):
        self.cancel_calls+=1
        self.assertEqual(self.f.flags[self.m.FLAG]["operation"],"paid")
        return "CREDIT"
    def rollback(self,save_point):
        self.rollback_calls+=1
        self.inv.docstatus=1;self.marker.status="Invoiced";self.folio.charges=[self.charge];self.folio.balance=500
        self.folio.payments=[];self.bin=Decimal(2)
    def request(self,reason="Incorrect item"):
        return self.m.request_unpaid("PROFILE","SHIFT","RES","ROOM",self.ticket,reason)
    def approved(self):
        r=self.request()
        self.f.session.user=self.reviewer
        self.m.approve_unpaid(r["request_id"],r["digest"])
        return r
    def test_request_and_separate_approval_before_native_cancellation(self):
        r=self.request()
        self.assertEqual(r["status"],"Pending");self.assertEqual(self.cancel_calls,0)
        self.assertEqual(self.request(),r)
        with self.assertRaises(ScopeError):self.request("Different reason")
        with self.assertRaises(ScopeError):self.m.approve_unpaid(r["request_id"],r["digest"])
        self.f.session.user=self.reviewer
        with self.assertRaises(ScopeError):self.m.execute_unpaid(r["request_id"],r["digest"])
        self.m.approve_unpaid(r["request_id"],r["digest"])
        result=self.m.execute_unpaid(r["request_id"],r["digest"])
        self.assertEqual(result["status"],"Posted");self.assertEqual(self.req.reversal_row,"REV")
        self.assertEqual(self.cancel_calls,1);self.assertEqual(self.pin_calls,1)
        self.assertEqual(self.folio.balance,200);self.assertEqual(self.bin,14)
        self.assertFalse(self.f.flags.kamra_mute_webhooks);self.assertIsNone(self.f.flags.get(self.m.FLAG))
        # Native Currency fields can deserialize 300.00 as 300.0.
        self.req.amount=300.0
        replay=self.m.execute_unpaid(r["request_id"],r["digest"])
        self.assertTrue(replay["duplicate"])
        self.assertEqual(self.cancel_calls,1);self.assertEqual(self.pin_calls,1)
        self.ledger.credit=200
        with self.assertRaises(ScopeError):self.m.execute_unpaid(r["request_id"],r["digest"])
    def test_tampered_digest_version_and_actor_rejected_before_cancel(self):
        r=self.approved()
        with self.assertRaises(ScopeError):self.m.execute_unpaid(r["request_id"],"WRONG")
        self.native.POSNEXT_ROOM_CART_CORRECTION_VERSION=1
        with self.assertRaises(ScopeError):self.m.execute_unpaid(r["request_id"],r["digest"])
        self.native.POSNEXT_ROOM_CART_CORRECTION_VERSION=2
        self.req.approved_by=self.req.requested_by
        with self.assertRaises(ScopeError):self.m.execute_unpaid(r["request_id"],r["digest"])
        self.assertEqual(self.cancel_calls,0)
    def test_bad_native_output_rolls_back_before_approval_posted(self):
        r=self.approved()
        for attr in ("bad_reversal","extra_payment","active_gl","wrong_stock"):
            setattr(self,attr,True)
            with self.subTest(attr=attr),self.assertRaises(ScopeError):
                self.m.execute_unpaid(r["request_id"],r["digest"])
            setattr(self,attr,False)
            self.assertEqual(self.req.status,"Approved")
            self.assertEqual(self.inv.docstatus,1)
            self.assertEqual(self.bin,2)
            self.assertIsNone(self.f.flags.get(self.m.FLAG))
        self.assertEqual(self.rollback_calls,4)
    def test_no_config_no_request(self):
        self.f.conf["sarawat_posnext_room_correction_v2"]["enabled"]=0
        with self.assertRaises(ScopeError):self.request()
        self.assertIsNone(self.req)


    def test_paid_cash_requires_distinct_approval_and_actual_confirmation(self):
        from contextlib import ExitStack
        source=dict(receipt="PE",receipt_txn="TXN",folio_payment="FP",cash_account="TILL CASH",
                    refund_amount="300.00",source_amount="500.00")
        result=dict(credit="CREDIT",refund_entry="REFUND",refund_txn="RF-TXN",reversal="REV",folio_refund="RF-FOLIO",amount="300.00")
        self.f.conf[self.m.CONFIG]["paid_cash_enabled"]=1
        paidmodule=module("kamra.sarawat_posnext_room_paid_cash_proof",source_receipt=lambda *a,**k:source,
            current_cash_till=lambda *a:("TILL",Decimal(500)),txn_ids=lambda *a:{"TXN"},stock_bins=lambda *a:{},
            prove_paid_return=lambda *a,**k:result)
        with patch.dict(sys.modules,{"kamra.sarawat_posnext_room_paid_cash_proof":paidmodule}):
            r=self.m.request_paid_cash("PROFILE","SHIFT","RES","ROOM",self.ticket,"Wrong item")
            self.assertEqual(self.req.operation,"paid")
            with self.assertRaises(ScopeError):self.m.approve_paid_cash(r["request_id"],r["digest"])
            self.f.session.user=self.reviewer
            with self.assertRaises(ScopeError):self.m.approve_unpaid(r["request_id"],r["digest"])
            self.m.approve_paid_cash(r["request_id"],r["digest"])
            for confirm in (None,False,True,0):
                with self.subTest(confirm=confirm),self.assertRaises(ScopeError):
                    self.m.execute_paid_cash(r["request_id"],r["digest"],cash_handed_back=confirm)
            self.assertEqual(self.cancel_calls,0)
            self.native.POSNEXT_ROOM_CART_PAID_CASH_VERSION=0
            with self.assertRaises(ScopeError):
                self.m.execute_paid_cash(r["request_id"],r["digest"],cash_handed_back=1)
            self.native.POSNEXT_ROOM_CART_PAID_CASH_VERSION=1
            got=self.m.execute_paid_cash(r["request_id"],r["digest"],cash_handed_back=1)
            self.assertEqual(got["status"],"Posted");self.assertEqual(self.req.refund_entry,"REFUND")
            self.assertEqual(self.req.cash_confirmed_by,self.reviewer)
            self.assertEqual(self.cancel_calls,1)
            with patch.object(self.m,"_posted_paid_replay",return_value={"duplicate":True}):
                self.assertTrue(self.m.execute_paid_cash(r["request_id"],r["digest"])["duplicate"])
            self.assertEqual(self.cancel_calls,1)

    def test_paid_proof_failure_keeps_review_unposted(self):
        self.f.conf[self.m.CONFIG]["paid_cash_enabled"]=1
        source=dict(receipt="PE",receipt_txn="TXN",folio_payment="FP",cash_account="TILL CASH",
                    refund_amount="300.00",source_amount="300.00")
        def fail(*a,**k):raise ScopeError("wrong credit")
        paidmodule=module("kamra.sarawat_posnext_room_paid_cash_proof",source_receipt=lambda *a,**k:source,
            current_cash_till=lambda *a:("TILL",Decimal(500)),txn_ids=lambda *a:{"TXN"},stock_bins=lambda *a:{},prove_paid_return=fail)
        with patch.dict(sys.modules,{"kamra.sarawat_posnext_room_paid_cash_proof":paidmodule}):
            r=self.m.request_paid_cash("PROFILE","SHIFT","RES","ROOM",self.ticket,"Wrong item")
            self.f.session.user=self.reviewer;self.m.approve_paid_cash(r["request_id"],r["digest"])
            with self.assertRaises(ScopeError):self.m.execute_paid_cash(r["request_id"],r["digest"],cash_handed_back=1)
            self.assertEqual(self.req.status,"Approved");self.assertEqual(self.rollback_calls,1)
            self.assertIsNone(self.f.flags.get(self.m.FLAG))
