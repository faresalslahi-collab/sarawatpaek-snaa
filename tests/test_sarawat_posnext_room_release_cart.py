"""Candidate transaction boundary; mocked native hook and proof (not live)."""
import importlib
import sys
from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import patch
from test_sarawat_posnext_room_charge_final import Fake, Row, module, PROPERTY
from kamra.sarawat_posnext_room_release_policy import CONFIG_KEY, authorize, ScopeError

MOD="kamra.sarawat_posnext_room_release_cart"
SCOPE="kamra.sarawat_posnext_room_release_scope"
PROOF="kamra.sarawat_posnext_room_release_proof"

class CartTests(TestCase):
    def setUp(self):
        self.f=Fake();f=self.f
        f.profile.update(warehouse="WH",selling_price_list="Laundry")
        self.args=(f.profile.name,"SHIFT",f.res.name,f.res.room,"POSNEXT-ROOM-ABCDE12345")
        self.items=[dict(item_code="SRW-LDR-015",uom="Nos",qty="1")]
        f.conf[CONFIG_KEY]=dict(enabled=1,site=f.local.site,mode="synthetic",property=PROPERTY,company="sarawatpark",
            profiles={f.profile.name:dict(users=[f.session.user],income_code="4117-01",center_code="SP-07",
                warehouse="WH",price_list="Laundry",item_groups=["Laundry"],test_reservations=[f.res.name])})
        self.policy=authorize(f.conf[CONFIG_KEY],f.local.site,f.profile.name,f.session.user,self.args[-1])
        self.ctx=dict(site=f.local.site,property=PROPERTY,company="sarawatpark",user=f.session.user,profile=f.profile.name,
            shift="SHIFT",reservation=f.res.name,folio=f.folio.name,business_date="2026-12-13",ticket=self.args[-1])
        f.folio.payments=[]
        self.binding=Row(company="sarawatpark",property=PROPERTY,customer="Guest AR")
        self.item=Row(stock_uom="Nos",uoms=[],has_serial_no=0,has_batch_no=0)
        self.price=Row(price_list_rate=300,valid_from="2026-12-01",valid_upto=None,customer=None,supplier=None,batch_no=None)
        self.price_rows=[self.price]
        self.scope_locks=[];self.writer_calls=0;self.proof_calls=[];self.fail_proof=False
        self.limit=0;self.tax=0;self.native_version=module("kamra_erpnext_integration.native_cash",POSNEXT_ROOM_CART_RELEASE_VERSION=2)
        self.f.get_doc=self.get_doc;self.f.get_all=lambda *a,**kw:self.price_rows
        self.f.db.exists=lambda dt,key:self.f.rec is not None
        self.f.db.rollback=self.rollback
        self.patch=patch.dict(sys.modules,{"frappe":f,
            "pos_next":module("pos_next"),
            "pos_next.coexistence":module("pos_next.coexistence",_allowed_item=lambda *a:Row(is_stock_item=False)),
            "kamra.settings":module("kamra.settings",get_setting=lambda *a:self.limit),
            "kamra.api":module("kamra.api",_check_charge_amount_and_tax=lambda *a:None,
                _resolve_charge_gst=lambda *a:self.tax,_post_folio_charge=self.writer),
            "kamra.authz":module("kamra.authz",act_as=lambda *a:nullcontext()),
            "kamra.install":module("kamra.install",AGENT_EMAIL="agent@kamra.local"),
            "kamra.pos_interface":module("kamra.pos_interface",_charge_name=lambda *a:"EPC-key"),
            "kamra_erpnext_integration":module("kamra_erpnext_integration"),
            "kamra_erpnext_integration.native_cash":self.native_version})
        self.patch.start()
        for m in (MOD,SCOPE,PROOF):sys.modules.pop(m,None)
        scope_module=importlib.import_module(SCOPE)
        self.bound=scope_module.BoundScope(self.policy,f.profile,f.res,f.folio,self.binding,"Laundry Income","Laundry CC",self.ctx)
        self.m=importlib.import_module(MOD)
        self.localpatch=patch.multiple(self.m,resolve_scope=self.resolve,prove=self.prove)
        self.localpatch.start()
    def tearDown(self):
        self.localpatch.stop()
        for m in (MOD,SCOPE,PROOF):sys.modules.pop(m,None)
        self.patch.stop()
    def resolve(self,*args,lock=False):
        self.scope_locks.append(lock);return self.bound
    def get_doc(self,dt,name=None):
        if isinstance(dt,dict):
            rec=Row(dt)
            rec.insert=lambda **k:setattr(self.f,"rec",rec)
            rec.db_set=lambda field,value,**k:rec.update({field:value})
            return rec
        return {"Item":self.item,"External POS Charge":self.f.rec,"Folio":self.f.folio}[dt]
    def writer(self,folio,kind,desc,total,**kw):
        self.writer_calls+=1
        self.assertTrue(self.f.flags.kamra_mute_webhooks)
        r=Row(name="NEW",reservation=self.ctx["reservation"],charge_type=kind,transaction_code="3000",
              idempotency_key=kw["key"],posting_date=kw["posting_date"],total=total,gst_amount=0)
        payload=self.m.posting_payload(self.f.folio,r,Row(name="sarawatpark"),self.binding)
        self.assertEqual(payload["update_stock"],0);self.assertEqual(payload["items"][0]["rate"],"300.00")
        self.f.folio.charges.append(r);self.f.folio.balance+=total
    def prove(self,*args,replay=False):
        self.proof_calls.append(replay)
        if self.fail_proof:raise ScopeError("unbalanced")
        return dict(invoice="INV",duplicate=replay)
    def rollback(self,save_point):
        self.f.rolled_back+=1;self.f.rec=None;self.f.folio.charges=[];self.f.folio.balance=700
    def preview(self):
        return self.m._preview(*self.args,self.items)
    def post(self,finger):
        return self.m._post(*self.args,self.items,finger)
    def test_preview_only_no_contact_data_and_native_post_once(self):
        q=self.preview();self.assertEqual(q["amount"],"300.00")
        self.assertFalse(set(q)&{"guest","customer","phone","email","stock","income_account"})
        self.assertEqual(self.scope_locks,[False]);self.assertEqual(self.writer_calls,0)
        result=self.post(q["fingerprint"])
        self.assertEqual(result["invoice"],"INV");self.assertTrue(self.scope_locks[-1])
        self.assertEqual(self.writer_calls,1);self.assertIsNone(self.f.flags.get(self.m.FLAG))
        self.assertFalse(self.f.flags.kamra_mute_webhooks)
        self.assertTrue(self.post(q["fingerprint"])["duplicate"]);self.assertEqual(self.writer_calls,1)
    def test_changed_price_rejected_and_no_write(self):
        q=self.preview();self.price.price_list_rate=400
        with self.assertRaises(ScopeError):self.post(q["fingerprint"])
        self.assertEqual(self.writer_calls,0);self.assertIsNone(self.f.rec)
    def test_duplicate_or_invalid_price_tax_and_limit(self):
        self.price_rows.append(self.price)
        with self.assertRaises(ScopeError):self.preview()
        self.price_rows.pop()
        self.tax=5
        with self.assertRaises(ScopeError):self.preview()
        self.tax=0;self.limit=299
        with self.assertRaises(ScopeError):self.preview()
    def test_mismatched_integration_version_rejects_before_insert(self):
        q=self.preview();self.native_version.POSNEXT_ROOM_CART_RELEASE_VERSION=1
        with self.assertRaises(ScopeError):self.post(q["fingerprint"])
        self.assertEqual(self.writer_calls,0);self.assertIsNone(self.f.rec)
    def test_transaction_proof_failure_rolls_back_and_clears_flag(self):
        q=self.preview();self.fail_proof=True
        with self.assertRaises(ScopeError):self.post(q["fingerprint"])
        self.assertEqual(self.f.rolled_back,1);self.assertIsNone(self.f.rec)
        self.assertFalse(self.f.folio.charges);self.assertIsNone(self.f.flags.get(self.m.FLAG))
        self.assertFalse(self.f.flags.kamra_mute_webhooks)
    def test_tampered_marker_or_changed_request_cannot_repost(self):
        q=self.preview();self.post(q["fingerprint"])
        self.items=[dict(self.items[0],qty="2")]
        with self.assertRaises(ScopeError):self.post(q["fingerprint"])
        self.items=[dict(self.items[0],qty="1")]
        self.f.rec.posnext_cart_hash="TAMPER"
        with self.assertRaises(ScopeError):self.post(q["fingerprint"])
        self.assertEqual(self.writer_calls,1)
    def test_other_flag_prevents_transaction(self):
        q=self.preview();self.f.flags["sarawat_posnext_room_cart"]={"old":True}
        with self.assertRaises(ScopeError):self.post(q["fingerprint"])
        self.assertEqual(self.writer_calls,0)
