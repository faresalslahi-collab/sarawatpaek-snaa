import copy
import importlib
import sys
import unittest
from unittest.mock import patch
from test_sarawat_posnext_room_charge_final import Fake, Row, Denied, PROPERTY

MOD="kamra.sarawat_posnext_room_release_mutations"
class MutationTest(unittest.TestCase):
    def setUp(self):
        self.f=Fake()
        self.row=Row(name="ROW",idempotency_key="EPC-new",reservation="RES",charge_type="Laundry",
            transaction_code="3000",description="POSNext",amount=300,qty=1,rate=300,total=300,gst_rate=0)
        self.old=Row(name="FOLIO",property=PROPERTY,reservation="RES",guest="G",folio_type="Guest",
                     status="Open",charges=[self.row],payments=[])
        self.doc=copy.deepcopy(self.old)
        self.doc.get_doc_before_save=lambda:self.old
        self.f.db.get_value=lambda *a,**k:Row(ticket_id="POSNEXT-ROOM-ABCDE12345",posnext_cart_hash="HASH")
        self.patch=patch.dict(sys.modules,{"frappe":self.f});self.patch.start();sys.modules.pop(MOD,None)
        self.m=importlib.import_module(MOD)
    def tearDown(self):
        self.patch.stop();sys.modules.pop(MOD,None)
    def test_pay_and_normal_close_are_not_blocked(self):
        self.doc.payments=[Row(amount=300)]
        self.doc.status="Closed"
        self.m.guard_folio(self.doc)
    def test_move_delete_split_corruption_blocked(self):
        for field,value in [("amount",150),("description","changed"),("idempotency_key","other"),("reservation","OTHER")]:
            self.doc.charges=[Row(self.row,**{field:value})]
            with self.subTest(field=field),self.assertRaises(Denied):self.m.guard_folio(self.doc)
        self.doc.charges=[]
        with self.assertRaises(Denied):self.m.guard_folio(self.doc)
        self.doc.charges=[self.row]
        with self.assertRaises(Denied):self.m.guard_delete(self.doc)
    def test_reversal_correction_blocked(self):
        for key in ("reversal_of","corrects_row"):
            self.doc.charges=[self.row,Row(name="REV",amount=-300,**{key:"ROW"})]
            with self.subTest(key=key),self.assertRaises(Denied):self.m.guard_folio(self.doc)
    def test_reassignment_and_reopen_blocked(self):
        for key,value in [("reservation","OTHER"),("property","OTHER"),("guest","OTHER"),("folio_type","Company")]:
            self.doc[key]=value
            with self.subTest(key=key),self.assertRaises(Denied):self.m.guard_folio(self.doc)
            self.doc[key]=self.old[key]
        self.old.status="Closed"
        with self.assertRaises(Denied):self.m.guard_folio(self.doc)
    def test_new_row_only_from_native_flag(self):
        self.old.charges=[]
        with self.assertRaises(Denied):self.m.guard_folio(self.doc)
        self.f.flags[self.m.FLAG]={"key":"EPC-new"}
        self.m.guard_folio(self.doc)
    def test_exact_approved_native_unpaid_reversal_and_normal_close_afterward(self):
        req=Row(name="PCR",status="Approved",operation="unpaid",approved_by=self.f.session.user,requested_by="another",
                approved_at="date",site=self.f.local.site,property=PROPERTY,folio="FOLIO",original_charge="ROW",amount=300)
        self.f.get_doc=lambda *a:req
        self.f.flags[self.m.CORRECTION_FLAG]=dict(request="PCR",key="EPC-new",folio="FOLIO",charge="ROW",
                                              amount=300,actor=self.f.session.user,operation="unpaid")
        self.f.flags["sarawat_room_void"]=("FOLIO","ROW")
        reversal=Row(name="REV",reversal_of="ROW",amount=-300,total=-300,gst_amount=0,
                     reservation="RES",charge_type="Laundry",transaction_code="3000")
        self.doc.charges=[self.row,reversal]
        self.m.guard_folio(self.doc)
        with self.assertRaises(Denied):self.m.require_native_correction(self.doc,self.row,"paid")
        # A subsequent legitimate payment/close does not need the correction flag.
        self.old.charges=[self.row,reversal];self.f.flags.clear()
        self.doc.status="Closed";self.m.guard_folio(self.doc)
        self.doc.charges=[self.row,Row(reversal,amount=-100)]
        with self.assertRaises(Denied):self.m.guard_folio(self.doc)
    def test_approval_cannot_authorize_partial_or_self(self):
        req=Row(name="PCR",status="Approved",operation="unpaid",approved_by=self.f.session.user,requested_by=self.f.session.user,
                approved_at="date",site=self.f.local.site,property=PROPERTY,folio="FOLIO",original_charge="ROW",amount=300)
        self.f.get_doc=lambda *a:req
        self.f.flags[self.m.CORRECTION_FLAG]=dict(request="PCR",key="EPC-new",folio="FOLIO",charge="ROW",
                                              amount=300,actor=self.f.session.user,operation="unpaid")
        self.f.flags["sarawat_room_void"]=("FOLIO","ROW")
        with self.assertRaises(Denied):self.m.require_native_correction(self.doc,self.row,"unpaid")
        req.requested_by="another"
        self.doc.charges=[self.row,Row(name="REV",reversal_of="ROW",amount=-100,total=-100,gst_amount=0,
                         reservation="RES",charge_type="Laundry",transaction_code="3000")]
        with self.assertRaises(Denied):self.m.guard_folio(self.doc)
    def test_previous_final_route_and_unrelated_folio_untouched(self):
        self.f.db.get_value=lambda *a,**k:Row(ticket_id="POSNEXT-FINAL-ROOM-ABCDE12345")
        self.doc.charges=[]
        self.m.guard_folio(self.doc)
        self.doc.charges=[self.row]
        self.m.guard_delete(self.doc)




    def test_approved_paid_guard_and_partial_denial(self):
        req=Row(name="PCR",status="Approved",operation="paid",approved_by=self.f.session.user,requested_by="other",
                approved_at="date",site=self.f.local.site,property=PROPERTY,folio="FOLIO",original_charge="ROW",amount=300,
                receipt="PE",cash_account="Till",folio_payment="PAY",refund_amount=300)
        self.f.get_doc=lambda *a:req
        self.f.flags[self.m.CORRECTION_FLAG]=dict(request="PCR",key="EPC-new",folio="FOLIO",charge="ROW",
                                              amount=300,actor=self.f.session.user,operation="paid")
        self.f.flags["sarawat_room_void"]=("FOLIO","ROW")
        self.assertTrue(self.m.require_native_correction(self.doc,self.row,"paid"))
        with self.assertRaises(Denied):self.m.require_native_correction(self.doc,self.row,"partial")
        self.doc.charges=[self.row,Row(name="REV",reversal_of="ROW",amount=-300,total=-300,gst_amount=0,
                         reservation="RES",charge_type="Laundry",transaction_code="3000")]
        self.m.guard_folio(self.doc)
        req.cash_account=None
        with self.assertRaises(Denied):self.m.guard_folio(self.doc)

if __name__=="__main__":unittest.main()
