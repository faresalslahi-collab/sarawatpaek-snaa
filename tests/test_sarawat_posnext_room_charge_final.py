"""Mocked integration boundary checks (live database acceptance is separate)."""
import importlib
import sys
import types
import unittest
from decimal import Decimal
from unittest.mock import patch
from contextlib import nullcontext

MODULE="kamra.sarawat_posnext_room_charge_final"
PROPERTY="فندق ومنتجع السروات بارك"


class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class Denied(Exception):
    pass


class Fake(types.ModuleType):
    def __init__(self):
        super().__init__("frappe")
        self.local=Row(site="sarawatpark-final.frappe.cloud")
        self.session=Row(user="posnext-tenders-test-20270102@example.com")
        self.flags=Row(kamra_mute_webhooks=False)
        self.conf=Row(kamra_finance_company="sarawatpark",kamra_finance_property=PROPERTY,
            kamra_native_pos_room_enabled=1,kamra_finance_draft_api_enabled=0,
            kamra_native_folio_services={"3000":{"income_account":"Laundry","cost_center":"Laundry CC",
                "item_code":"Laundry Service","selling_price_list":"Standard Selling"}})
        self.profile=Row(name="POSNEXT-TEST-LAUNDRY-TENDERS-20270102",company="sarawatpark",currency="YER",
            selling_price_list="تسعيرة مغسلة السروات")
        self.guest=Row(full_name="UAT-SRW-POS-20261228 اختبار نقاط البيع فقط",phone="",email="")
        self.res=Row(name="RES-2026-00116",property=PROPERTY,guest="G-02012",guest_name=self.guest.full_name,
            status="Checked In",room="Room-302",room_charges_allowed=1)
        self.folio=Row(name="FOLIO-2026-02016",reservation=self.res.name,property=PROPERTY,guest="G-02012",
            folio_type="Guest",status="Open",balance=700,charges=[])
        self.price=Row(price_list_rate=300,valid_from="2026-12-01",valid_upto=None)
        self.invoice=Row(name="INV",company="sarawatpark",docstatus=1,customer="Guest AR",is_pos=0,
            update_stock=0,payments=[],grand_total=300,outstanding_amount=300,total_taxes_and_charges=0,
            items=[Row(income_account="Laundry",cost_center="Laundry CC")],debit_to="AR")
        # Row.items is a method; use plain object for invoice child table.
        self.invoice=types.SimpleNamespace(**self.invoice)
        self.invoice.get=lambda k: getattr(self.invoice,k,None)
        self.ledger=[Row(debit=300,credit=0,ledger="Guest",transaction_code="3000",business_date="2026-12-13")]
        self.markers=[Row(name="M",sales_invoice="INV",status="Invoiced")]
        self.gl=[Row(account="AR",debit=300,credit=0,cost_center=None,party_type="Customer",
                     party="Guest AR",against_voucher_type="Sales Invoice",against_voucher="INV",posting_date="2026-12-13"),
                 Row(account="Laundry",debit=0,credit=300,cost_center="Laundry CC",posting_date="2026-12-13")]
        self.rec=None
        self.posted=0
        self.rolled_back=0
        self.db=types.SimpleNamespace(get_value=self.get_value,exists=self.exists,
            savepoint=lambda k:None,rollback=self.rollback)
        self.PermissionError=Denied
        self.whitelist=lambda **kw:lambda fn:fn
        self.throw=lambda reason,*args: (_ for _ in ()).throw(Denied(reason))
    def rollback(self,save_point):
        self.rolled_back+=1
        self.rec=None
        self.folio.charges=[]
        self.folio.balance=700
    def get_value(self,dt,name,fields,**kw):
        if dt=="Guest": return self.guest
        if dt=="Reservation": return self.res
        if dt=="Room": return PROPERTY if fields=="property" else "302"
        if dt=="Property": return "YER"
        if dt=="Account": return "1310" if name=="AR" else "4117-01"
        if dt=="Cost Center": return "SP-07"
        if dt=="Item": return "حبة"
        return name
    def exists(self,dt,filters): return self.rec is not None if dt=="External POS Charge" else False
    def get_all(self,dt,**kw):
        return {"Property":[PROPERTY],"Item Price":[self.price],"Folio Ledger Entry":self.ledger,
                "Kamra Posting Record":self.markers,"GL Entry":self.gl}[dt]
    def get_doc(self,dt,name=None):
        if isinstance(dt,dict):
            rec=Row(dt)
            rec.insert=lambda **kw:setattr(self,"rec",rec)
            rec.db_set=lambda vals,**kw:rec.update(vals)
            return rec
        return {"Folio":self.folio,"External POS Charge":self.rec,"Sales Invoice":self.invoice}[dt]
    def charge(self,folio,kind,desc,total,**kw):
        assert self.flags.kamra_mute_webhooks
        self.posted+=1
        self.folio.charges.append(Row(name="CHARGE",idempotency_key=kw["key"],charge_type="Laundry",
            transaction_code="3000",amount=total,total=total,gst_amount=0,posting_date="2026-12-13"))
        self.folio.balance+=total


def module(name,**kw):
    m=types.ModuleType(name)
    m.__dict__.update(kw)
    return m


class TestRoomCharge(unittest.TestCase):
    def setUp(self):
        self.f=Fake()
        self.room_notify=False
        self.stock=False
        self.allowed=True
        binding=Row(company="sarawatpark",property=PROPERTY,customer="Guest AR")
        def require_profile(profile,company):
            if not self.allowed: raise Denied("cashier denied")
            return self.f.profile
        self.p=patch.dict(sys.modules,{
            "frappe":self.f,
            "frappe.utils":module("frappe.utils",nowdate=lambda:"2027-01-02"),
            "pos_next":module("pos_next"),
            "pos_next.coexistence":module("pos_next.coexistence",require_profile=require_profile,
                require_shift=lambda *args:True,ledger_mapping=lambda p:("Laundry","Laundry CC"),
                _allowed_item=lambda p,item:Row(is_stock_item=self.stock,item_group="أصناف المغسلة")),
            "kamra.settings":module("kamra.settings",get_setting=lambda *a:self.room_notify),
            "kamra.erpnext_bridge":module("kamra.erpnext_bridge",gl_posting_on=lambda p:False),
            "kamra_erpnext_integration":module("kamra_erpnext_integration"),
            "kamra_erpnext_integration.folio_binding":module("kamra_erpnext_integration.folio_binding",
                for_folio=lambda *a,**kw:binding,cutover_excludes_reservation=lambda *a:False),
            "kamra_erpnext_integration.pos_posting_review":module("kamra_erpnext_integration.pos_posting_review",
                source_key=lambda *a:"posting-key"),
            "kamra.pos_interface":module("kamra.pos_interface",_charge_name=lambda *a:"ticket-key"),
            "kamra.api":module("kamra.api",_check_charge_amount_and_tax=lambda *a:None,_post_folio_charge=self.f.charge),
            "kamra.authz":module("kamra.authz",act_as=lambda u:nullcontext()),
            "kamra.install":module("kamra.install",AGENT_EMAIL="agent@kamra.local")})
        self.p.start()
        sys.modules.pop(MODULE,None)
        self.m=importlib.import_module(MODULE)
        self.args=(self.m.PROFILE,self.m.SHIFT,self.m.RESERVATION)
    def tearDown(self):
        sys.modules.pop(MODULE,None)
        self.p.stop()
    def test_quote_read_only(self):
        r=self.m.preview(*self.args)
        self.assertEqual(r["amount"],"300")
        self.assertIsNone(self.f.rec)
        self.assertEqual(self.f.posted,0)
    def test_post_and_replay(self):
        result=self.m.post(*self.args,confirmed_amount=300)
        self.assertEqual(result["invoice"],"INV")
        self.assertFalse(result["duplicate"])
        self.assertEqual(self.f.folio.balance,1000)
        self.assertFalse(self.f.flags.kamra_mute_webhooks)
        self.assertTrue(self.m.post(*self.args,confirmed_amount=300)["duplicate"])
        self.assertEqual(self.f.posted,1)
    def test_wrong_site(self):
        self.f.local.site="sarawatpark-official.nvi.frappe.cloud"
        with self.assertRaises(Denied):self.m.preview(*self.args)
    def test_wrong_user_profile_shift_reservation(self):
        for args in [(self.m.PROFILE,"WRONG",self.m.RESERVATION),("WRONG",self.m.SHIFT,self.m.RESERVATION),
                     (self.m.PROFILE,self.m.SHIFT,"WRONG")]:
            with self.assertRaises(Denied):self.m.post(*args,confirmed_amount=300)
        self.f.session.user="Guest"
        with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
        self.assertEqual(self.f.posted,0)
    def test_profile_assignment_denial(self):
        self.allowed=False
        with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
        self.assertEqual(self.f.posted,0)
    def test_blocked_or_checked_out(self):
        self.f.res.room_charges_allowed=0
        with self.assertRaises(Denied):self.m.preview(*self.args)
        self.f.res.room_charges_allowed=1
        self.f.res.status="Checked Out"
        with self.assertRaises(Denied):self.m.preview(*self.args)
    def test_contact_or_notification_denies(self):
        self.f.guest.phone="nonempty"
        with self.assertRaises(Denied):self.m.preview(*self.args)
        self.f.guest.phone=""
        self.room_notify=True
        with self.assertRaises(Denied):self.m.preview(*self.args)
    def test_stock_and_wrong_mapping(self):
        self.stock=True
        with self.assertRaises(Denied):self.m.preview(*self.args)
        self.stock=False
        self.f.conf.kamra_native_folio_services["3000"]["income_account"]="wrong"
        with self.assertRaises(Denied):self.m.preview(*self.args)
    def test_price_tampering_or_change(self):
        with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=301)
        self.f.price.price_list_rate=301
        with self.assertRaises(Denied):self.m.preview(*self.args)
        self.assertEqual(self.f.posted,0)
    def test_missing_posting_rolls_back(self):
        self.f.markers=[]
        with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
        self.assertEqual(self.f.rolled_back,1)
        self.assertIsNone(self.f.rec)
        self.assertEqual(self.f.folio.balance,700)
        self.assertFalse(self.f.flags.kamra_mute_webhooks)
    def test_wrong_gl_or_duplicate_rolls_back(self):
        self.f.gl[1].credit=301
        with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
        self.assertEqual(self.f.rolled_back,1)
        self.assertEqual(self.f.folio.balance,700)
    def test_ar_explicit_matching_center_is_valid(self):
        self.f.gl[0].cost_center="Laundry CC"
        self.assertEqual(self.m.post(*self.args,confirmed_amount=300)["folio_balance"],"1000.0")
    def test_ar_wrong_center_party_reference_and_date_denied(self):
        original=self.f.gl[0].copy()
        for field,bad in [("cost_center","Other CC"),("party_type","Supplier"),("party","Wrong AR"),
                          ("against_voucher_type","Journal Entry"),("against_voucher","WRONG"),("posting_date","2027-01-02")]:
            self.f.gl[0].update(original)
            self.f.gl[0][field]=bad
            with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
            self.assertIsNone(self.f.rec)
            self.assertEqual(self.f.folio.balance,700)
    def test_missing_or_wrong_income_center_denied(self):
        for center in (None,"Other CC"):
            self.f.gl[1].cost_center=center
            with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
            self.assertEqual(self.f.folio.balance,700)
    def test_competing_financial_routes_deny(self):
        self.f.conf.kamra_finance_draft_api_enabled=1
        with self.assertRaises(Denied):self.m.preview(*self.args)
        self.assertEqual(self.f.posted,0)
    def test_duplicate_wrong_identity_denies(self):
        self.m.post(*self.args,confirmed_amount=300)
        self.f.rec.amount=350
        with self.assertRaises(Denied):self.m.post(*self.args,confirmed_amount=300)
        self.assertEqual(self.f.posted,1)

if __name__=="__main__":
    unittest.main()
