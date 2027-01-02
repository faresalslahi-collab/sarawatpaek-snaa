"""New release financial proof: isolated ledger, stock, and cash doubles."""
import importlib
import sys
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
from test_sarawat_posnext_room_charge_final import Fake, Row, module, PROPERTY
from kamra.sarawat_posnext_room_release_policy import ScopeError

MOD="kamra.sarawat_posnext_room_release_proof"
class ProofTests(TestCase):
    def setUp(self):
        self.f=Fake(); f=self.f
        self.ctx=dict(site=f.local.site,property=PROPERTY,company="sarawatpark",user=f.session.user,
             profile="PROFILE",shift="SHIFT",reservation="RES",folio="FOLIO",business_date="2026-12-13",ticket="POSNEXT-ROOM-ABCDE12345")
        self.q=dict(context=self.ctx,guest="G",room="ROOM",customer="Guest AR",account_code="4116-01",
             income_account="Grocery",cost_center="Grocery CC",charge_type="Food & Beverage",
             transaction_code="2000",amount="250",fingerprint="HASH",stock=[dict(item_code="Stock",warehouse="WH",qty="12")],
             items=[dict(item_code="Stock",uom="Pack",qty="1",conversion_factor="12",rate="150",amount="150",stock=True,warehouse="WH"),
                    dict(item_code="Service",uom="Nos",qty="1",conversion_factor="1",rate="100",amount="100",stock=False,warehouse=None)])
        self.row=Row(name="CHARGE",idempotency_key="KEY",reservation="RES",charge_type="Food & Beverage",
                     transaction_code="2000",amount=250,total=250,gst_amount=0,posting_date="2026-12-13")
        self.folio=Row(name="FOLIO",reservation="RES",property=PROPERTY,guest="G",balance=250,
                       charges=[self.row],payments=[])
        self.binding=Row(company="sarawatpark",property=PROPERTY,customer="Guest AR")
        self.ledger=[Row(ledger="Guest",debit=250,credit=0,transaction_code="2000",business_date="2026-12-13")]
        self.mark=[Row(status="Invoiced",sales_invoice="INV",payment_entry=None,review_reason="FOLIO")]
        self.inv=SimpleNamespace(name="INV",docstatus=1,company="sarawatpark",customer="Guest AR",currency="YER",
              debit_to="AR",is_pos=0,is_return=0,update_stock=1,payments=[],grand_total=250,net_total=250,
              outstanding_amount=250,total_taxes_and_charges=0,discount_amount=0,posting_date="2026-12-13",
              items=[Row(**{k:r[k] for k in ("item_code","qty","uom","conversion_factor","rate","amount","warehouse")},
                         income_account="Grocery",cost_center="Grocery CC") for r in self.q["items"]])
        self.inv.get=lambda k:getattr(self.inv,k,None)
        self.stock=[Row(item_code="Stock",warehouse="WH",actual_qty=-12,stock_value_difference=-50,
                       qty_after_transaction=12,posting_date="2026-12-13")]
        common=dict(posting_date="2026-12-13")
        self.gl=[Row(**common,account="AR",debit=250,credit=0,party_type="Customer",party="Guest AR",
                     against_voucher_type="Sales Invoice",against_voucher="INV",cost_center=None),
                 Row(**common,account="Grocery",debit=0,credit=250,cost_center="Grocery CC"),
                 Row(**common,account="Inventory",debit=0,credit=50),
                 Row(**common,account="COGS",debit=50,credit=0,cost_center="Grocery CC")]
        self.account_names={"1310":["AR"],"4116-01":["Grocery"],"1410":["Inventory"],"5111":["COGS"]}
        self.invoice_names=["INV"]
        self.links=[]
        self.pe_mark=[]
        f.get_all=self.get_all;f.get_doc=self.get_doc;f.db.get_value=self.get_value;f.db.exists=lambda *a:False
        self.patch=patch.dict(sys.modules,{"frappe":f,"kamra_erpnext_integration":module("kamra_erpnext_integration"),
            "kamra_erpnext_integration.pos_posting_review":module("kamra_erpnext_integration.pos_posting_review",source_key=lambda c,p,k:k),
            "kamra_erpnext_integration.uat_transfer_review":module("kamra_erpnext_integration.uat_transfer_review",_reference_key=lambda c,p,r:"REFKEY")})
        self.patch.start();sys.modules.pop(MOD,None);self.m=importlib.import_module(MOD)
    def tearDown(self):
        sys.modules.pop(MOD,None);self.patch.stop()
    def get_value(self,dt,name,fields,**kw):
        if dt=="Account":return "Bank" if name=="Bank" else "Receivable"
        if dt=="Bin":return 12
        raise AssertionError((dt,name,fields))
    def get_all(self,dt,filters=None,**kw):
        if dt=="Account":return self.account_names[filters["account_number"]]
        if dt=="Kamra Posting Record":
            if filters.get("payment_entry"):return self.pe_mark
            if filters.get("sales_invoice"):return self.mark
            return self.mark
        if dt=="GL Entry":return self.gl if filters["voucher_type"]=="Sales Invoice" else self.pe_gl
        if dt=="Kamra Transfer Review":return self.reviews
        return {"Folio Ledger Entry":self.ledger,"Sales Invoice":self.invoice_names,
                "Stock Ledger Entry":self.stock,"Payment Entry Reference":self.links}[dt]
    def get_doc(self,dt,name):
        return {"Sales Invoice":self.inv,"Payment Entry":getattr(self,"pe",None),
                "Cashier Transaction":getattr(self,"txn",None),"Cashier Session":getattr(self,"till",None),
                "Account":getattr(self,"cash",None)}[dt]
    def proof(self,**kw):
        return self.m.prove(self.folio,"KEY",self.q,self.binding,**kw)
    def test_initial_exact_stock_and_ledger(self):
        self.assertEqual(self.proof()["stock_cost"],"50")
        self.assertFalse(self.proof()["duplicate"])
    def test_duplicate_stock_and_wrong_account_names_fail(self):
        self.stock.append(self.stock[0])
        with self.assertRaises(ScopeError):self.proof()
        self.stock.pop();self.account_names["4116-01"]=["Grocery","Duplicate"]
        with self.assertRaises(ScopeError):self.proof()
        self.account_names["4116-01"]=["Grocery"];self.gl[1].account="Wrong"
        with self.assertRaises(ScopeError):self.proof()
    def test_folio_reversal_marker_or_invoice_mismatch_fails(self):
        self.folio.charges.append(Row(name="REV",reversal_of="CHARGE"))
        with self.assertRaises(ScopeError):self.proof()
        self.folio.charges.pop();self.mark[0].review_reason="Other"
        with self.assertRaises(ScopeError):self.proof()
        self.mark[0].review_reason="FOLIO";self.invoice_names=["INV","OTHER"]
        with self.assertRaises(ScopeError):self.proof()
    def test_service_no_stock(self):
        self.q.update(stock=[],items=self.q["items"][1:],amount="100")
        self.row.amount=self.row.total=100;self.ledger[0].debit=100
        self.inv.update_stock=0;self.inv.items=self.inv.items[1:];self.inv.grand_total=self.inv.net_total=self.inv.outstanding_amount=100
        self.stock=[];self.gl=self.gl[:2];self.gl[0].debit=100;self.gl[1].credit=100
        self.assertEqual(self.proof()["stock_cost"],"0")
    def settled(self,amount):
        self.inv.outstanding_amount=250-amount
        if amount==250:self.mark[0].status="Posted"
        self.pe=Row(name="PE",docstatus=1,company="sarawatpark",payment_type="Receive",party_type="Customer",
            party="Guest AR",paid_from="AR",paid_to="Cash",paid_amount=amount,received_amount=amount,unallocated_amount=0,
            difference_amount=0,posting_date="2026-12-13",references=[Row(reference_doctype="Sales Invoice",reference_name="INV",allocated_amount=amount)])
        self.links=[Row(parent="PE",allocated_amount=amount)]
        self.pe_mark=[Row(source_key="folio-receipt:TXN",review_reason="Folio receipt: TXN",transfer_key=None)]
        self.txn=Row(name="TXN",session="TILL",folio="FOLIO",property=PROPERTY,kind="Payment",mode="Cash",
                     amount=amount,business_date="2026-12-13",posted_by="cashier")
        self.till=Row(property=PROPERTY,user="cashier",cashier="RECEPTION")
        self.cash=Row(company="sarawatpark",account_type="Cash",root_type="Asset",account_currency="YER",disabled=0,is_group=0)
        self.f.conf["kamra_native_room_receipt_accounts"]={"cashiers":{"RECEPTION":"Cash"}}
        common=dict(posting_date="2026-12-13")
        self.pe_gl=[Row(**common,account="Cash",debit=amount,credit=0),Row(**common,account="AR",debit=0,credit=amount,
               party_type="Customer",party="Guest AR",against_voucher_type="Sales Invoice",against_voucher="INV")]
    def test_cash_full_and_partial_read_only_replay(self):
        for amount in (100,250):
            self.settled(amount)
            with self.assertRaises(ScopeError):self.proof()
            self.assertTrue(self.proof(replay=True)["duplicate"])
    def test_cash_scope_allocation_and_ledger_fail_closed(self):
        self.settled(250)
        self.pe_gl[1].against_voucher="OTHER"
        with self.assertRaises(ScopeError):self.proof(replay=True)
        self.pe_gl[1].against_voucher="INV";self.txn.folio="OTHER"
        with self.assertRaises(ScopeError):self.proof(replay=True)
        self.txn.folio="FOLIO";self.txn.mode="Bank Transfer"
        with self.assertRaises(ScopeError):self.proof(replay=True)


    def test_independently_approved_bank_transfer_replay(self):
        self.settled(250)
        self.txn.mode="Bank Transfer";self.txn.reference="REF-TEST"
        self.pe.reference_no="REF-TEST";self.pe.paid_to="Bank"
        self.pe_mark[0].transfer_key="REFKEY"
        self.cash.account_type="Bank";self.pe_gl[0].account="Bank"
        self.account_names["1120"]=["Bank"]
        self.f.conf["kamra_native_room_receipt_accounts"]["providers"]={"KURAIMI":"Bank"}
        self.reviews=[Row(source_folio="FOLIO",source_reservation="RES",room_payment_kind="Payment",property=PROPERTY,
                          collector="cashier",provider="KURAIMI",reference="REF-TEST",reference_key="REFKEY",
                          amount=250,currency="YER",status="Approved",reviewer="reviewer",reviewed_at="date",decision_reason="verified")]
        self.assertTrue(self.proof(replay=True)["duplicate"])
        for field,value in [("reviewer","cashier"),("amount",200),("status","Pending"),
                            ("source_folio","OTHER"),("reference","OTHER"),("provider","ONE_CASH")]:
            old=self.reviews[0][field];self.reviews[0][field]=value
            with self.subTest(field=field),self.assertRaises(ScopeError):self.proof(replay=True)
            self.reviews[0][field]=old
