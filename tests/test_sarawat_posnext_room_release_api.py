"""Version mismatch, permissions and capability checks must fail before finance."""
import importlib
import sys
import unittest
from unittest.mock import patch
from test_sarawat_posnext_room_charge_final import Fake,Row,module,PROPERTY,Denied
from kamra.sarawat_posnext_room_release_policy import ScopeError,CONFIG_KEY
MOD="kamra.sarawat_posnext_room_release_api"
class ApiTest(unittest.TestCase):
    def setUp(self):
        self.f=Fake();self.operator=self.f.session.user;self.manager="manager@example.com";self.calls=[]
        self.f.conf[CONFIG_KEY]={"enabled":1}
        self.f.db.exists=lambda dt,key:True
        self.f.db.get_value=lambda dt,*a,**k:Row(allow_credit_sale=0,allow_partial_payment=0,allow_customer_credit_payment=0) if dt=="POS Next Settings" else 1
        self.f.get_roles=lambda u:["System Manager"] if u==self.manager else ["POSNext Cashier"]
        self.f.get_all=lambda *a,**k:["GRANT"]
        self.f.has_permission=lambda dt,perm,**k:dt!="Folio"
        self.scope=Row(user=self.operator)
        def delegate(*a,**k):self.calls.append(a);return {"ok":True}
        self.p=patch.dict(sys.modules,{"frappe":self.f,
          "kamra.sarawat_posnext_room_release_scope":module("kamra.sarawat_posnext_room_release_scope",_resolve_profile=lambda *a:(self.scope,None,None,None,None),lookup_exact_room=delegate),
          "kamra.sarawat_posnext_room_release_cart":module("kamra.sarawat_posnext_room_release_cart",_preview=delegate),
          "kamra.sarawat_posnext_room_release_intent":module("kamra.sarawat_posnext_room_release_intent",DOCTYPE="Intent",_pending=lambda *a:[],prepare=delegate,post_confirmed=delegate,pending_for_operator=delegate,acknowledge=delegate),
          "kamra.sarawat_posnext_room_release_correction":module("kamra.sarawat_posnext_room_release_correction",DOCTYPE="Correction",_config=lambda:{"reviewers":[self.manager]},request_unpaid=delegate,request_paid_cash=delegate,approve_unpaid=delegate,approve_paid_cash=delegate,execute_unpaid=delegate,execute_paid_cash=delegate),
          "kamra.sarawat_posnext_room_release_recovery":module("kamra.sarawat_posnext_room_release_recovery",inspect=delegate,recover=delegate),
          "kamra.authz":module("kamra.authz",restricted_properties=lambda u=None:{PROPERTY},assert_property_access=lambda *a:None),
          "kamra_erpnext_integration.native_cash":module("kamra_erpnext_integration.native_cash",POSNEXT_ROOM_CART_RELEASE_VERSION=2,POSNEXT_ROOM_CART_CORRECTION_VERSION=2,POSNEXT_ROOM_CART_PAID_CASH_VERSION=1),
          "pos_next.coexistence":module("pos_next.coexistence",POSNEXT_ROOM_INTENT_GUARD_VERSION=2)})
        self.p.start();sys.modules.pop(MOD,None);self.m=importlib.import_module(MOD)
    def tearDown(self):
        self.p.stop();sys.modules.pop(MOD,None)
    def test_version_mismatch_hides_and_blocks_before_post(self):
        sys.modules["pos_next.coexistence"].POSNEXT_ROOM_INTENT_GUARD_VERSION=0
        self.assertFalse(self.m.capability("P","S")["enabled"])
        with self.assertRaises(Denied):self.m.post_cart("P","S","RES","R","T",[],"H")
        self.assertEqual(self.calls,[])
    def test_permission_or_independent_reviewer_absent(self):
        self.f.has_permission=lambda *a,**k:False
        self.assertFalse(self.m.capability("P","S")["enabled"])
        with self.assertRaises(Denied):self.m.lookup("P","S","302","T")
        self.f.has_permission=lambda dt,perm,**k:dt!="Folio"
        self.f.get_roles=lambda u:[]
        self.assertFalse(self.m.capability("P","S")["enabled"])
        self.assertEqual(self.calls,[])
    def test_legacy_room_posting_permission_or_overbroad_role_is_refused(self):
        self.f.has_permission=lambda dt,perm,**k:True
        self.assertFalse(self.m.capability("P","S")["enabled"])
        with self.assertRaises(Denied):self.m.post_cart("P","S","RES","R","T",[],"H")
        self.f.has_permission=lambda dt,perm,**k:dt!="Folio"
        self.f.get_roles=lambda u:["System Manager"] if u==self.manager else ["POSNext Cashier","POS Integrator"]
        self.assertFalse(self.m.capability("P","S")["enabled"])
        self.assertEqual(self.calls,[])
    def test_direct_credit_settings_must_be_disabled(self):
        self.f.db.get_value=lambda dt,*a,**k:Row(allow_credit_sale=1,allow_partial_payment=0,allow_customer_credit_payment=0) if dt=="POS Next Settings" else 1
        self.assertFalse(self.m.capability("P","S")["enabled"])
        self.assertEqual(self.calls,[])
    def test_enabled_capability_and_exact_delegation(self):
        self.assertTrue(self.m.capability("P","S")["enabled"])
        self.assertEqual(self.calls,[])
        self.m.prepare_cart("P","S","RES","R","T",[],"H")
        self.assertEqual(self.calls,[("P","S","RES","R","T",[],"H")])
    def test_disabled_config_never_calls_business_operation(self):
        self.f.conf.pop(CONFIG_KEY)
        self.assertFalse(self.m.capability("P","S")["enabled"])
        self.assertEqual(self.calls,[])
