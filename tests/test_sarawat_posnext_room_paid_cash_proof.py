"""Isolated full-cash return proof with original receipt shared by two invoices."""
import importlib
import sys
import unittest
from decimal import Decimal
from unittest.mock import patch
from types import SimpleNamespace
from test_sarawat_posnext_room_charge_final import Fake,Row,module,PROPERTY
from kamra.sarawat_posnext_room_release_policy import ScopeError
MOD="kamra.sarawat_posnext_room_paid_cash_proof"
PROOF="kamra.sarawat_posnext_room_release_proof"
DAY="2026-12-13";COMPANY="sarawatpark"
class PaidProof(unittest.TestCase):
    def setUp(self):
        self.f=Fake();f=self.f
        self.q=dict(context=dict(company=COMPANY,property=PROPERTY,business_date=DAY),amount="500",
            account_code="4116-01",income_account="Revenue",cost_center="CC",transaction_code="2000",
            stock=[dict(item_code="STOCK",warehouse="WH",qty="1")])
        self.charge=Row(name="CHARGE",total=500,amount=500)
        self.original_pay=Row(name="F-RECEIPT",payment_kind="Payment",mode="Cash",reference="CASH-800",
               amount=800,posting_date=DAY)
        self.folio=Row(name="FOLIO",reservation="RES",status="Open",balance=0,
                       payments=[self.original_pay],charges=[self.charge])
        fields=dict(company=COMPANY,customer="Guest AR",currency="YER",debit_to="AR",docstatus=1,
                    is_pos=0,update_stock=1,posting_date=DAY,total_taxes_and_charges=0,discount_amount=0,outstanding_amount=0)
        self.inv=SimpleNamespace(name="INV",is_return=0,grand_total=500,net_total=500,**fields)
        self.inv.items=[Row(name="I1",item_code="STOCK",uom="Nos",qty=1,rate=150,amount=150,conversion_factor=1,
                         warehouse="WH",income_account="Revenue",cost_center="CC"),
                        Row(name="I2",item_code="SERVICE",uom="Nos",qty=1,rate=350,amount=350,conversion_factor=1,
                         warehouse=None,income_account="Revenue",cost_center="CC")]
        self.credit=SimpleNamespace(name="CREDIT",is_return=1,return_against="INV",grand_total=-500,net_total=-500,
                          items=[Row(r,name="CR"+r.name,sales_invoice_item=r.name,qty=-r.qty,amount=-r.amount) for r in self.inv.items],**fields)
        self.marker=Row(name="ORIG-MARK",status="Posted")
        self.source=dict(receipt="PE",receipt_txn="TXN",folio_payment="F-RECEIPT",cash_account="Till Cash",
                         refund_amount="500.00",source_amount="800.00")
        self.receipt=Row(name="PE",docstatus=1,payment_type="Receive",party_type="Customer",company=COMPANY,
             party="Guest AR",paid_from="AR",paid_to="Till Cash",paid_amount=800,received_amount=800,
             unallocated_amount=0,posting_date=DAY,references=[Row(reference_doctype="Sales Invoice",reference_name="INV",allocated_amount=500),
               Row(reference_doctype="Sales Invoice",reference_name="OTHER",allocated_amount=300)])
        self.orig_txn=Row(name="TXN",folio="FOLIO",property=PROPERTY,kind="Payment",mode="Cash",amount=800,
                     reference="CASH-800",business_date=DAY,session="OLD-TILL",posted_by="original")
        self.orig_till=Row(name="OLD-TILL",property=PROPERTY,user="original",cashier="OLD-CASHIER")
        self.refund_till=Row(name="NEW-TILL",property=PROPERTY,user="reviewer",cashier="NEW-CASHIER",status="Open",business_date=DAY)
        self.account=Row(company=COMPANY,account_type="Cash",root_type="Asset",account_currency="YER",is_group=0,disabled=0)
        self.f.conf["kamra_native_room_receipt_accounts"]={"cashiers":{"OLD-CASHIER":"Till Cash","NEW-CASHIER":"Till Cash"}}
        self.links=[Row(parent="PE",allocated_amount=500)]
        self.receipt_marks=[Row(source_key="folio-receipt:TXN",review_reason="Folio receipt: TXN",transfer_key=None)]
        self.credit_marks=[Row(status="Posted",sales_invoice="CREDIT",review_reason="Room return: FOLIO")]
        self.refund_marks=[Row(status="Posted",payment_entry="REFUND",transfer_key=None,review_reason="Room refund of PE")]
        self.refund=Row(name="REFUND",docstatus=1,company=COMPANY,payment_type="Pay",party_type="Customer",
              party="Guest AR",paid_from="Till Cash",paid_to="AR",paid_amount=500,received_amount=500,
              unallocated_amount=0,difference_amount=0,posting_date=DAY,
              references=[Row(reference_doctype="Sales Invoice",reference_name="CREDIT",allocated_amount=-500)])
        self.newpay=Row(name="F-REFUND",payment_kind="Refund",mode="Cash",refund_of="F-RECEIPT",reference="Correction",
                       amount=-500,posting_date=DAY)
        self.reversal=Row(name="REV",reversal_of="CHARGE",amount=-500,total=-500,gst_amount=0)
        self.cashrefund=Row(name="REF-TXN",session="NEW-TILL",property=PROPERTY,amount=-500,reference="Correction",posted_by="reviewer")
        self.reversal_ledger=Row(ledger="Guest",debit=0,credit=500,business_date=DAY,reversal_of="L-ORIG",transaction_code="2000")
        self.refund_ledger=Row(ledger="Guest",debit=500,credit=0,business_date=DAY,session="NEW-TILL")
        self.bin=1;self.expected=800
        self.prior=[];self.txn_names=["TXN"];self.active_stock_receipt=False
        self.sle={"INV":[Row(item_code="STOCK",warehouse="WH",actual_qty=-1,stock_value_difference=-50,posting_date=DAY)],
                  "CREDIT":[Row(item_code="STOCK",warehouse="WH",actual_qty=1,stock_value_difference=50,posting_date=DAY)]}
        def leg(account,debit,credit,ref=None,center=None):
            return Row(account=account,debit=debit,credit=credit,posting_date=DAY,party_type="Customer" if ref else None,
                       party="Guest AR" if ref else None,against_voucher_type="Sales Invoice" if ref else None,
                       against_voucher=ref,cost_center=center)
        self.gl={"INV":[leg("AR",500,0,"INV"),leg("Revenue",0,500,center="CC"),leg("COGS",50,0,center="CC"),leg("Stock",0,50)],
            "CREDIT":[leg("AR",0,500,"CREDIT"),leg("Revenue",500,0,center="CC"),leg("COGS",0,50,center="CC"),leg("Stock",50,0)],
            "PE":[leg("Till Cash",800,0),leg("AR",0,500,"INV"),leg("AR",0,300,"OTHER")],
            "REFUND":[leg("AR",500,0,"CREDIT"),leg("Till Cash",0,500)]}
        self.f.db.get_value=self.get_value;self.f.db.exists=self.exists;self.f.get_doc=self.get_doc;self.f.get_all=self.get_all
        self.p=patch.dict(sys.modules,{"frappe":f,"kamra_erpnext_integration":module("kamra_erpnext_integration"),
            "kamra_erpnext_integration.pos_posting_review":module("kamra_erpnext_integration.pos_posting_review",source_key=lambda c,p,k:k),
            "kamra.cashier":module("kamra.cashier",require_open_session=lambda *a,**kw:"NEW-TILL",
                 _recompute_session_totals=lambda *a,**kw:{"expected_cash":self.expected}),
            "kamra.sarawat_posnext_room_release_correction":module("kamra.sarawat_posnext_room_release_correction",
                 _payments=lambda doc:[(r.name,str(r.amount),r.mode,r.reference,r.payment_kind) for r in doc.payments])})
        self.p.start()
        for m in (MOD,PROOF):sys.modules.pop(m,None)
        self.m=importlib.import_module(MOD)
    def tearDown(self):
        self.p.stop();sys.modules.pop(MOD,None);sys.modules.pop(PROOF,None)
    def get_value(self,dt,name,field,**kw):
        if dt=="Account":return "Receivable"
        if dt=="Bin":return self.bin
        if dt=="Kamra Posting Record":return self.marker.status
        raise AssertionError(dt)
    def exists(self,dt,filters):
        return self.active_stock_receipt if dt=="Stock Ledger Entry" else False
    def get_doc(self,dt,name,**kw):
        return {"Payment Entry":{"PE":self.receipt,"REFUND":self.refund},"Cashier Transaction":{"TXN":self.orig_txn},
                "Cashier Session":{"OLD-TILL":self.orig_till,"NEW-TILL":self.refund_till},"Account":{"Till Cash":self.account},
                "Folio":{"FOLIO":self.folio},"Sales Invoice":{"INV":self.inv,"CREDIT":self.credit}}[dt][name]
    def get_all(self,dt,filters=None,**kw):
        if dt=="Payment Entry Reference":return self.links
        if dt=="Kamra Posting Record":
            if filters.get("payment_entry"):return self.receipt_marks
            if filters.get("source_key","").startswith("room-return:"):return self.credit_marks
            return self.refund_marks
        if dt=="Folio Payment":return self.prior
        if dt=="GL Entry":return self.gl[filters["voucher_no"]]
        if dt=="Stock Ledger Entry":return self.sle[filters["voucher_no"]]
        if dt=="Account":return [{"1310":"AR","4116-01":"Revenue","5111":"COGS","1410":"Stock"}[filters["account_number"]]]
        if dt=="Folio Ledger Entry":
            if kw.get("pluck"):return ["L-ORIG"]
            return [self.reversal_ledger if filters["source_name"]=="REV" else self.refund_ledger]
        if dt=="Cashier Transaction":return self.txn_names if kw.get("pluck") else [self.cashrefund]
        if dt=="Sales Invoice":return ["CREDIT"]
        raise AssertionError(dt)
    def snapshot(self):return "EPC",self.q,self.folio,self.charge,self.inv,self.marker
    def posted(self):
        self.folio.charges=[self.charge,self.reversal];self.folio.payments=[self.original_pay,self.newpay]
        self.marker.status="Cancelled";self.prior=["F-REFUND"];self.txn_names=["TXN","REF-TXN"];self.expected=300;self.bin=2
    def proof(self):
        return self.m.prove_paid_return(self.snapshot(),"CREDIT",self.source,
            before_payments=[("F-RECEIPT","800","Cash","CASH-800","Payment")],
            before_txns={"TXN"},till_id="NEW-TILL",expected_cash=Decimal(800),
            bins={("STOCK","WH"):(Decimal(1),Decimal(1))},expected_actor="reviewer")
    def test_exact_original_shared_receipt_and_real_till_scope(self):
        self.assertEqual(self.m.source_receipt(self.snapshot()),self.source)
        self.assertEqual(self.m.current_cash_till(PROPERTY,"reviewer",DAY,self.source),("NEW-TILL",Decimal(800)))
        self.expected=200
        with self.assertRaises(ScopeError):self.m.current_cash_till(PROPERTY,"reviewer",DAY,self.source)
    def test_original_receipt_wrong_allocation_or_bank_denied(self):
        self.links[0].allocated_amount=400
        with self.assertRaises(ScopeError):self.m.source_receipt(self.snapshot())
        self.links[0].allocated_amount=500;self.orig_txn.mode="Bank Transfer"
        with self.assertRaises(ScopeError):self.m.source_receipt(self.snapshot())
    def test_full_return_exact_credit_stock_gl_and_one_refund(self):
        self.posted()
        self.assertEqual(self.proof()["credit"],"CREDIT")
        self.assertEqual(self.proof()["refund_entry"],"REFUND")
        self.assertEqual(self.m.source_receipt(self.snapshot(),expected_refund="F-REFUND"),self.source)
        replay=self.m.prove_paid_return(self.snapshot(),"CREDIT",self.source,till_id="NEW-TILL",expected_txn="REF-TXN",expected_actor="reviewer")
        self.assertEqual(replay["refund_txn"],"REF-TXN")
    def test_mismatched_credit_line_stock_and_refund_gl_rejected(self):
        self.posted()
        self.credit.items[0].sales_invoice_item="WRONG"
        with self.assertRaises(ScopeError):self.proof()
        self.credit.items[0].sales_invoice_item="I1";self.sle["CREDIT"][0].actual_qty=2
        with self.assertRaises(ScopeError):self.proof()
        self.sle["CREDIT"][0].actual_qty=1;self.gl["REFUND"][0].against_voucher="OTHER"
        with self.assertRaises(ScopeError):self.proof()
    def test_duplicate_till_movement_refund_link_and_missing_ledger_rejected(self):
        self.posted();self.txn_names.append("DUP")
        with self.assertRaises(ScopeError):self.proof()
        self.txn_names.pop();self.newpay.refund_of="OTHER"
        with self.assertRaises(ScopeError):self.proof()
        self.newpay.refund_of="F-RECEIPT";self.refund_ledger.debit=400
        with self.assertRaises(ScopeError):self.proof()
    def test_wrong_cash_account_or_valuation_rejected(self):
        self.posted();self.refund.paid_from="OTHER"
        with self.assertRaises(ScopeError):self.proof()
        self.refund.paid_from="Till Cash";self.sle["CREDIT"][0].stock_value_difference=49
        with self.assertRaises(ScopeError):self.proof()
