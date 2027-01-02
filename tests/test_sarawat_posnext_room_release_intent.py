"""Durable room intent survives lost responses; prevents duplicate new ticket."""
import importlib
import sys
import unittest
from unittest.mock import patch
from test_sarawat_posnext_room_charge_final import Fake,Row,module,PROPERTY
from kamra.sarawat_posnext_room_release_policy import ScopeError
MOD="kamra.sarawat_posnext_room_release_intent"
class IntentTest(unittest.TestCase):
    def setUp(self):
        self.f=Fake();self.f.utils=Row(now=lambda:"NOW")
        self.ticket="POSNEXT-ROOM-ABCDE12345";self.items=[dict(item_code="X",uom="Nos",qty="1")]
        self.policy=Row(site=self.f.local.site,property=PROPERTY,company="sarawatpark",user=self.f.session.user,profile="P")
        self.ctx=dict(ticket=self.ticket,shift="SHIFT",reservation="RES",folio="FOLIO",business_date="2026-12-13")
        self.bound=Row(policy=self.policy,context=self.ctx,reservation=Row(room="ROOM"),folio=Row(name="FOLIO"),binding={})
        self.q=dict(amount="300",fingerprint="HASH")
        self.intents={};self.old=None;self.writes=0;self.fail=False;self.rollbacks=0
        self.f.db.exists=lambda dt,key:key in self.intents
        self.f.get_doc=self.get_doc;self.f.get_all=lambda *a,**k:[key for key,row in self.intents.items() if row.status in ("Pending","Posted")]
        self.f.db.set_value=lambda dt,key,vals:self.intents[key].update(vals)
        self.f.db.rollback=lambda **kw:setattr(self,"rollbacks",self.rollbacks+1)
        self.p=patch.dict(sys.modules,{"frappe":self.f,
            "kamra.sarawat_posnext_room_release_scope":module("kamra.sarawat_posnext_room_release_scope",
                 resolve_scope=lambda *a,**k:self.bound,_resolve_profile=lambda *a:(self.policy,None,None,None,None)),
            "kamra.sarawat_posnext_room_release_cart":module("kamra.sarawat_posnext_room_release_cart",
                 _quote=lambda *a:self.q,_post=self.post,_existing=lambda *a:self.old,_request=lambda v:__import__('json').loads(v) if isinstance(v,str) else v,_canonical=lambda v:__import__("json").dumps(v,sort_keys=True)),
            "kamra.sarawat_posnext_room_release_proof":module("kamra.sarawat_posnext_room_release_proof",
                 money=lambda x:__import__("decimal").Decimal(str(x)),prove=lambda *a,**k:self.result()),
            "kamra.pos_interface":module("kamra.pos_interface",_charge_name=lambda *a:"KEY")})
        self.p.start();sys.modules.pop(MOD,None);self.m=importlib.import_module(MOD)
    def tearDown(self):
        self.p.stop();sys.modules.pop(MOD,None)
    def get_doc(self,dt,name=None,**kw):
        if isinstance(dt,dict):
            row=Row(dt,name=dt["ticket"]);row.insert=lambda **k:self.intents.update({row.name:row});return row
        return self.intents[name]
    def result(self):return dict(invoice="INV",fingerprint="HASH",ticket_id=self.ticket)
    def post(self,*args):
        if self.fail:raise ScopeError("proof failure")
        self.writes+=1;self.old=self.q
        return self.result()
    def args(self):return ("P","SHIFT","RES","ROOM",self.ticket,self.items,"HASH")
    def test_intent_persisted_before_write_and_replay_and_ack(self):
        self.assertEqual(self.m.prepare(*self.args())["status"],"Pending")
        self.assertEqual(self.writes,0)
        self.assertEqual(self.m.post_confirmed(*self.args())["invoice"],"INV")
        self.assertEqual(self.intents[self.ticket].status,"Posted");self.assertEqual(self.writes,1)
        self.assertEqual(self.m.post_confirmed(*self.args())["invoice"],"INV");self.assertEqual(self.writes,1)
        self.assertEqual(self.m.pending_for_operator("P","NEW-SHIFT")["recovery_required"],True)
        self.assertEqual(self.m.acknowledge(*self.args())["status"],"Acknowledged")
        self.assertIsNone(self.m.pending_for_operator("P","SHIFT"))
    def test_failing_post_stays_pending_and_no_other_ticket(self):
        self.m.prepare(*self.args());self.fail=True
        with self.assertRaises(ScopeError):self.m.post_confirmed(*self.args())
        self.assertEqual(self.rollbacks,1);self.assertEqual(self.intents[self.ticket].status,"Pending")
        self.ctx["ticket"]="POSNEXT-ROOM-NEW12345"
        args=list(self.args());args[4]=self.ctx["ticket"]
        with self.assertRaises(ScopeError):self.m.prepare(*args)
    def test_price_or_cart_changed_denies_and_cant_ack_pending(self):
        self.m.prepare(*self.args())
        self.q["fingerprint"]="OTHER"
        with self.assertRaises(ScopeError):self.m.post_confirmed(*self.args())
        self.q["fingerprint"]="HASH";self.items=[dict(item_code="X",uom="Nos",qty="2")]
        with self.assertRaises(ScopeError):self.m.post_confirmed(*self.args())
        with self.assertRaises(ScopeError):self.m.acknowledge(*self.args())
        self.assertEqual(self.writes,0)
