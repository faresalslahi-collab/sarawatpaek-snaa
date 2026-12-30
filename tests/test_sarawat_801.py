import runpy
import sys
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch


class Row(dict):
    __getattr__ = dict.get


class DepartedBill(unittest.TestCase):
    def setUp(self):
        self.outstanding = 11250
        self.proof = "مقدم بلا تسوية بعد انتهاء الإقامة"
        self.req = []
        self.tx = []
        self.post = Mock()
        self.allowed = Mock(return_value=True)
        def lookup(table, filters, field, **kwargs):
            if table == "Kamra Posting Record":
                return {"held-receipt:p":"ACC-JV-2026-00086","folio-charge:r":"si","folio-receipt:t":"pe"}.get(filters["source_key"])
            return {"Room":"801","Reservation":"unit","Sales Invoice":self.outstanding,"Cashier Session":"till"}[table]
        decorate = lambda *a, **kw: lambda f:f
        self.db = Obj(get_value=lookup,count=lambda *a:1,exists=Mock(return_value=True))
        self.f = Obj(db=self.db,whitelist=decorate,_dict=Row,flags=Obj(),session=Obj(user="owner"),
            get_all=lambda t, **kw:self.req if t=="Allowance Request" else self.tx,
            get_doc=lambda *a, **kw:self.doc,PermissionError=PermissionError,throw=Mock(side_effect=PermissionError))
        prefix = "kamra_erpnext_integration."
        mods = {"frappe":self.f, "kamra.api":Obj(_may_approve_allowance=self.allowed,_post_allowance=self.post),
            "kamra.authz":Obj(require_perm=decorate,assert_property_access=Mock(),verify_supervisor=Mock(return_value="owner"),is_agent_identity=lambda:False),
            "kamra.sarawat_manager":Obj(COMPANY="co",_valid=lambda:True),
            "kamra.sarawat_finance_scope":Obj(PROPERTY="hotel"),
            "kamra.sarawat_stay_allowance":Obj(scoped=lambda p:p=="hotel",signed_owner=self.allowed,valid_input=lambda *a:True),
            "kamra.sarawat_post_audit":Obj(_proof=lambda *a:{"p":self.proof}),
            prefix+"pos_posting_review":Obj(source_key=lambda c,p,k:k),
            prefix+"folio_binding":Obj(for_folio=lambda d:dict(customer="guest")),
            prefix+"folio_allowance":Obj(enabled=lambda *a:True,posted_marker=lambda *a:True)}
        ctx = patch.dict(sys.modules, mods)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.m = runpy.run_path("kamra/sarawat_801.py")
        self.doc = Obj(name=self.m["BILL"],property="hotel",reservation=self.m["STAY"],status="Open",
            folio_type="Guest",invoice_number="",balance=7250,grand_total=11250,
            payments=[Row(name="p",amount=4000,mode="Cash",payment_kind="Advance")],
            charges=[Row(name="r",charge_type="Room",transaction_code="1000",total=11250)])

    def approve(self, amount=2250):
        return self.m["approve"](self.doc,amount,0,self.m["REASON"],"fixture",None)

    def apply(self,*args):
        self.doc.charges.append(Row(allowance_serial="s",amount=-2250))
        self.req.append(Row(serial="s",amount=2250,status="Approved",reason=self.m["REASON"]))
        self.outstanding -= 2250
        self.doc.grand_total,self.doc.balance = 9000,5000
        return "s"

    def test_preview_and_replay(self):
        self.assertTrue(self.m["preview"](self.doc.name)["ready"])
        self.post.assert_not_called()
        self.post.side_effect=self.apply
        self.assertEqual(self.approve()["serial"],"s")
        with self.assertRaises(PermissionError): self.approve()
        self.post.assert_called_once()

    def test_reject(self):
        with self.assertRaises(PermissionError): self.approve(2251)
        self.allowed.return_value=False
        with self.assertRaises(PermissionError): self.approve()
        self.allowed.return_value=True
        self.outstanding=7250
        with self.assertRaises(PermissionError): self.approve()
        self.post.assert_not_called()

    def test_receipt(self):
        pay=lambda amount:self.m["before_payment"](self.doc,"s","Payment",amount,None,"day")
        with self.assertRaises(PermissionError): pay(5000)
        self.apply()
        with self.assertRaises(PermissionError): pay(9000)
        pay(5000)
        self.doc.balance=self.outstanding=0
        self.tx.append("t")
        self.doc.payments.append(Row(amount=5000,payment_kind="Payment"))
        with self.assertRaises(PermissionError): self.m["verified"](self.doc)
        self.proof="matched"
        self.assertEqual(self.m["verified"](self.doc)["due"],0)
        with self.assertRaises(PermissionError): pay(5000)
