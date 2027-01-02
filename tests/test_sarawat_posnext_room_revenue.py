import importlib
import json
import sys
import unittest
from unittest.mock import patch
from test_sarawat_posnext_room_charge_final import Fake,Row,PROPERTY
MOD="kamra.sarawat_posnext_room_revenue"
class RevenueTest(unittest.TestCase):
    def setUp(self):
        self.f=Fake();self.p=patch.dict(sys.modules,{"frappe":self.f});self.p.start()
        sys.modules.pop(MOD,None);sys.modules.pop("kamra.sarawat_posnext_retail",None)
        self.m=importlib.import_module(MOD)
        self.q=dict(context=dict(site=self.f.local.site,property=PROPERTY,company="sarawatpark",folio="F",
             reservation="RES",profile="PR",user="U",shift="SHIFT",ticket="POSNEXT-ROOM-ABC12345",
             business_date="2026-12-13"),amount="500",account_code="4115-01",center_code="SP-04",
             income_account="Shisha",cost_center="CC")
        self.q["fingerprint"]=self.m._digest(self.q)
        self.cart=Row(name="EPC-key",property=PROPERTY,folio="F",reservation="RES",outlet_name="PR",
                posted_by="U",posnext_shift="SHIFT",ticket_id=self.q["context"]["ticket"],amount=500,
                posnext_cart_hash=self.q["fingerprint"],posnext_cart_json=json.dumps(self.q))
        self.charge=Row(name="CH",parent="F",reservation="RES",idempotency_key="EPC-key",
                     total=500,gst_amount=0,posting_date="2026-12-13")
        self.mark=Row(review_reason="F",sales_invoice="INV",status="Invoiced")
        self.inv=Row(name="INV",company="sarawatpark",currency="YER",is_pos=0,is_return=0,
                    docstatus=1,posting_date="2026-12-13",remarks="Kamra folio charge: CH",
                    base_grand_total=500,base_net_total=500,debit_to="AR")
        self.gl=[Row(root_type="Income",account="Shisha",account_number="4115-01",cost_center="CC",center_number="SP-04",
                     account_currency="YER",debit=0,credit=500,posting_date="2026-12-13"),
                 Row(root_type="Asset",account="AR",account_number="1310",debit=500,credit=0,posting_date="2026-12-13")]
    def tearDown(self):
        sys.modules.pop(MOD,None);sys.modules.pop("kamra.sarawat_posnext_retail",None);self.p.stop()
    def report(self):return self.m.inspect_one(self.cart,self.charge,self.mark,self.inv,self.gl)
    def test_linked_room_revenue_never_has_tender(self):
        row,issue=self.report();self.assertIsNone(issue);self.assertEqual(row["revenue"],500)
        self.assertEqual(row["sector"],"الشيش");self.assertNotIn("payment",row)
        self.mark.status="Posted";row,issue=self.report();self.assertIsNone(issue);self.assertEqual(row["revenue"],500)
    def test_wrong_site_date_and_fingerprint_rejected(self):
        for key,value in [("posnext_cart_hash","tampered"),("ticket_id","OTHER"),("property","OTHER")]:
            old=self.cart[key];self.cart[key]=value
            self.assertIsNotNone(self.report()[1]);self.cart[key]=old
        self.inv.posting_date="2027-01-02"
        self.assertIsNotNone(self.report()[1])
    def test_native_pos_source_and_direct_invoices_excluded(self):
        self.charge.source_pos_order="ORDER"
        self.assertIsNotNone(self.report()[1])
        self.charge.source_pos_order=None;self.inv.is_pos=1
        self.assertIsNotNone(self.report()[1])
    def test_income_and_ar_mismatch_rejected(self):
        for key,value in [("credit",501),("cost_center","OTHER"),("account_number","4117-01")]:
            old=self.gl[0][key];self.gl[0][key]=value
            self.assertIsNotNone(self.report()[1]);self.gl[0][key]=old
        self.gl[1].debit=400;self.assertIsNotNone(self.report()[1])
    def test_canceled_no_active_ledger_zero(self):
        self.mark.status="Cancelled";self.inv.docstatus=2;self.gl=[]
        row,issue=self.report();self.assertIsNone(issue);self.assertEqual(row["revenue"],0)
        self.assertTrue(row["cancelled"])
        self.inv.docstatus=1;self.assertIsNotNone(self.report()[1])

    def test_merge_adds_once_to_sales_and_room_posts_only(self):
        from collections import Counter
        from decimal import Decimal
        sales={"الشيش":[1,Decimal(200)]};posts=Counter()
        row,_=self.report()
        self.m.merge_room_revenue(sales,posts,{"rows":[row,dict(row,cancelled=True)]})
        self.assertEqual(sales["الشيش"],[2,Decimal(700)])
        self.assertEqual(posts["الشيش"],500)


    def test_full_paid_return_same_day_net_zero_with_both_ledgers(self):
        self.mark.status="Cancelled"
        credit=Row(self.inv,name="CREDIT",is_return=1,return_against="INV",base_grand_total=-500,base_net_total=-500)
        credit_gl=[Row(self.gl[0],debit=500,credit=0),Row(self.gl[1],debit=0,credit=500)]
        row,issue=self.m.inspect_one(self.cart,self.charge,self.mark,self.inv,self.gl,credit,credit_gl)
        self.assertIsNone(issue);self.assertEqual(row["revenue"],0);self.assertEqual(row["returned"],500)
        self.assertNotIn("payment",row)
        credit_gl[0].debit=499
        self.assertIsNotNone(self.m.inspect_one(self.cart,self.charge,self.mark,self.inv,self.gl,credit,credit_gl)[1])
