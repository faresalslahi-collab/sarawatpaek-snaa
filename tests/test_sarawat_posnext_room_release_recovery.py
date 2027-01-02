"""Recovery must never clear an ambiguous sale or allow a second posting."""
import importlib
import sys
import unittest
from unittest.mock import patch
from test_sarawat_posnext_room_charge_final import Fake,Row,module,PROPERTY
from kamra.sarawat_posnext_room_release_policy import ScopeError
MOD="kamra.sarawat_posnext_room_release_recovery"
class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.f=Fake();self.f.utils=Row(now=lambda:"NOW");self.ticket="POSNEXT-ROOM-ABCDEF1234"
        self.row=Row(name=self.ticket,ticket=self.ticket,site=self.f.local.site,property=PROPERTY,
            company="sarawatpark",operator="operator@example.com",profile="P",shift="S",amount="300",
            business_date="2026-12-13",status="Pending")
        self.actor="manager@example.com";self.present=set()
        self.f.db.get_value=lambda dt,name,*a,**k:name
        self.f.db.exists=lambda dt,filters:dt in self.present
        self.f.get_doc=lambda *a,**k:self.row
        self.f.db.set_value=lambda dt,key,vals:self.row.update(vals)
        self.p=patch.dict(sys.modules,{"frappe":self.f,
            "kamra.sarawat_posnext_room_release_intent":module("kamra.sarawat_posnext_room_release_intent",DOCTYPE="POSNext Room Cart Intent",_pending=lambda *a:[self.ticket]),
            "kamra.sarawat_posnext_room_release_cart":module("kamra.sarawat_posnext_room_release_cart",_fingerprint=lambda q:"HASH"),
            "kamra.sarawat_posnext_room_release_proof":module("kamra.sarawat_posnext_room_release_proof",money=lambda x:__import__("decimal").Decimal(str(x or 0)),prove=lambda *a,**k:{}),
            "kamra.sarawat_posnext_room_release_correction":module("kamra.sarawat_posnext_room_release_correction",DOCTYPE="Correction",_manager=lambda:self.actor,_key=lambda t:"KEY",_request_id=lambda t:"PCR",_posted_replay=lambda *a:{},_posted_paid_replay=lambda *a:{})})
        self.p.start();sys.modules.pop(MOD,None);self.m=importlib.import_module(MOD)
    def tearDown(self):
        self.p.stop();sys.modules.pop(MOD,None)
    def test_pending_requires_independent_manager_and_no_trace(self):
        self.assertTrue(self.m.inspect(self.ticket)["can_abandon"])
        for dt in ("External POS Charge","Folio Charge","Folio Ledger Entry","Correction"):
            self.present={dt}
            with self.assertRaises(ScopeError):self.m.recover(self.ticket,"Network lost","abandon")
            self.assertEqual(self.row.status,"Pending")
        self.present=set();self.actor=self.row.operator
        with self.assertRaises(ScopeError):self.m.recover(self.ticket,"Network lost","abandon")
        self.actor="manager@example.com"
        self.assertEqual(self.m.recover(self.ticket,"Network lost","abandon")["status"],"Abandoned")
        self.assertEqual(self.row.abandoned_by,self.actor)
        self.assertEqual(self.m.recover(self.ticket,"Network lost","abandon")["status"],"Abandoned")
    def test_prepared_with_invoice_or_wrong_site_not_abandonable(self):
        self.row.invoice="INV"
        with self.assertRaises(ScopeError):self.m.recover(self.ticket,"Network lost","abandon")
        self.row.invoice=None;self.row.site="wrong"
        with self.assertRaises(ScopeError):self.m.recover(self.ticket,"Network lost","abandon")
    def test_posted_recovery_requires_proof_and_no_financial_writer(self):
        self.row.update(status="Posted",invoice="INV",receipt_json="{}")
        with self.assertRaises(ScopeError):self.m.recover(self.ticket,"Network lost","abandon")
        with patch.object(self.m,"_posted_proof",side_effect=ScopeError("unproven")):
            with self.assertRaises(ScopeError):self.m.recover(self.ticket,"Receipt checked","acknowledge")
        self.assertEqual(self.row.status,"Posted")
        with patch.object(self.m,"_posted_proof",return_value={"invoice":"INV","corrected":False}) as proof:
            self.assertTrue(self.m.inspect(self.ticket)["can_acknowledge"])
            self.assertEqual(self.m.recover(self.ticket,"Receipt checked","acknowledge")["status"],"Acknowledged")
            self.assertEqual(self.row.acknowledged_by,self.actor)
            self.assertEqual(proof.call_count,2)
