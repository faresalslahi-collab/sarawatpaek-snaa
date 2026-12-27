"""Isolated replica of 708, with a fictitious reference. No site, money or credentials."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as N
from unittest.mock import Mock, patch
import runpy
import unittest


class PriorShift(unittest.TestCase):
    def setUp(self):
        day = date(2026,12,20)
        self.r = N(name="R",property="P",source_folio="FOLIO-2026-00046",source_reservation="RES-2026-00002",
                   room_payment_kind="Payment",status="Approved",amount=6000,provider="JIB",currency="YER",
                   collector="ABDO",reviewer="owner",reference="SIM708",reference_key="K",decision_reason="matched",
                   reviewed_at=1,creation=1,modified=2)
        self.stay = N(name=self.r.source_reservation,room="708",amount_after_tax=6000,modified=1,
                      check_in_date=day,check_out_date=date(2026,12,21))
        self.bill = N(name=self.r.source_folio,modified=1,balance=0,charges=[],payments=[],payments_total=0,
                      grand_total=0,add_comment=Mock())
        self.projected = N(charges=[N(charge_type="Room",reservation=self.stay.name,auto_posted=1)],balance=6000)
        self.till = N(name="new",business_date=day)
        self.used = False
        self.old = [("closed",)]
        self.current = [("new",)]
        self.vouchers = [("PE1",)]
        def query(sql,args):
            self.assertTrue(sql.strip().startswith("SELECT"))
            if "status='Closed'" in sql:
                self.assertEqual(args,("P","ABDO",1))
                return self.old
            if "status='Open'" in sql:
                self.assertEqual(args,("P","owner"))
                return self.current
            self.assertIn("tabGL Entry",sql)
            if "tabJournal Entry" in sql:
                self.assertEqual(args,("K","C","P","SIM708",6000,"closed","owner",self.bill.name,"2026-12-20","1122",6000,"2160",6000))
                return self.vouchers
            self.assertEqual(args,("K","C","P","SIM708",6000,"1122","new","owner",self.bill.name,"2026-12-20"))
            return self.vouchers
        def get(dt,key,field,**kw):
            return {"Company":"YER","Property":day if field=="business_date" else 0,
                    "Kamra Transfer Review":self.r,"Reservation":self.stay.name,"Folio":self.bill.name}.get(dt)
        def throw(msg,*args):
            raise ValueError(msg)
        def post(stay):
            self.bill.charges = self.projected.charges
            self.bill.balance=6000
            return 1
        def pay(**kw):
            expected="new" if self.bill.charges else "closed"
            self.assertEqual(self.m._advance_source("owner","P",self.bill.name,"SIM708",6000),None if self.bill.charges else "closed")
            self.assertEqual(self.m._collector("owner","P",self.bill.name,"SIM708",6000,session=expected,review="R"),"ABDO")
            with self.assertRaises(ValueError):
                self.m._collector("owner","P",self.bill.name,"SIM708",6000,session="wrong")
            self.used=True
            self.bill.balance=0
            return {}
        self.post=Mock(side_effect=post)
        self.pay=Mock(side_effect=pay)
        deco=lambda *a,**kw:lambda f:f
        self.f=N(whitelist=deco,throw=throw,PermissionError=PermissionError,flags=N(),session=N(user="owner"),
                 conf={"kamra_native_folio_liabilities":{"Advance":"2160"},"kamra_finance_company":"C","kamra_native_room_receipt_accounts":{"providers":{"JIB":"1122"}}},
                 db=N(get_value=get,sql=query,savepoint=Mock(),rollback=Mock()),
                 get_doc=lambda dt,*a,**kw:N(name=a[0],business_date=day) if dt=="Cashier Session" else self.bill)
        bridge=N(CLOSED_ADVANCE_VERSION=1,closed_source=lambda *a:True,PRIOR_SHIFT_VERSION=1,FIELDS=[],_reference=lambda s:s,_reference_key=lambda *a:"K",
                 enabled_providers=lambda p:["JIB"],_named_till=lambda *a:True,
                 _stay=lambda *a,**kw:self.stay,_folio=lambda *a,**kw:self.bill)
        def unused(*args,**kw):
            if self.used and not kw["preview"]:
                raise ValueError("duplicate")
            return self.used
        context=patch.dict("sys.modules",{
            "frappe":self.f,"frappe.utils":N(getdate=lambda d:d if isinstance(d,date) else date.fromisoformat(d)),
            "kamra.authz":N(require_perm=deco,is_agent_identity=lambda:False,require_cashier_pin=Mock()),
            "kamra.sarawat_finance_scope":N(PROPERTY="P"),"kamra.sarawat_daily":N(COMPANY="C"),
            "kamra.sarawat_monitor":N(_guard=Mock()),"kamra.sarawat_room_alerts":N(is_monitor_owner=lambda a:a=="owner"),
            "kamra_erpnext_integration":N(live_room_transfer=bridge),
            "kamra_erpnext_integration.wallet_guard":N(ensure_unused=unused),
            "kamra.checkout_preview":N(project=lambda stay:N(docs={self.bill.name:self.projected})),
            "kamra.api":N(add_folio_payment=self.pay),"kamra.folio":N(post_remaining_nights=self.post)})
        context.start()
        self.addCleanup(context.stop)
        self.m=N(**runpy.run_path("kamra/sarawat_prior_shift.py"))

    def test_708_and_replay(self):
        plan=self.m.preview("P","R")
        self.post.assert_not_called()
        self.pay.assert_not_called()
        self.assertTrue(plan["advance"])
        self.assertEqual(self.m.settle("P","R",plan["digest"],1),{"voucher":"PE1"})
        with self.assertRaises(ValueError):
            self.m.settle("P","R",plan["digest"],1)
        self.post.assert_not_called()
        self.pay.assert_called_once()
        self.assertEqual(self.pay.call_args.kwargs["reference"],"SIM708")
        self.assertEqual(self.r.collector,"ABDO")
        self.assertIsNone(self.m._active.get())

    def test_no_second_charge(self):
        self.bill.charges=self.projected.charges
        self.bill.balance=6000
        plan=self.m.preview("P","R")
        self.assertFalse(plan["charge"])
        self.m.settle("P","R",plan["digest"],1)
        self.post.assert_not_called()

    def test_denied(self):
        for actor in ["ABDO","other","Administrator"]:
            self.f.session.user=actor
            with self.assertRaises(ValueError):
                self.m.preview("P","R")
        self.f.session.user="owner"
        self.f.flags.kamra_agent_call=True
        with self.assertRaises(ValueError):
            self.m.preview("P","R")

    def test_no_owner_till_or_ambiguous_origin(self):
        self.current=[]
        plan=self.m.preview("P","R")
        self.assertEqual(plan["target"],"closed")
        self.assertTrue(plan["advance"])
        self.bill.charges=self.projected.charges
        self.bill.balance=6000
        with self.assertRaises(ValueError):
            self.m.preview("P","R")
        self.current=[("new",)]
        self.old.append(("second",))
        with self.assertRaises(ValueError):
            self.m.preview("P","R")

    def test_no_consent_changed_or_mismatch(self):
        digest=self.m.preview("P","R")["digest"]
        with self.assertRaises(ValueError):
            self.m.settle("P","R",digest,0)
        self.bill.modified=7
        with self.assertRaises(ValueError):
            self.m.settle("P","R",digest,1)
        self.projected.balance=8000
        with self.assertRaises(ValueError):
            self.m.preview("P","R")
        self.post.assert_not_called()
        self.pay.assert_not_called()

    def test_gl_failure_requests_rollback(self):
        digest=self.m.preview("P","R")["digest"]
        self.vouchers=[]
        with self.assertRaises(ValueError):
            self.m.settle("P","R",digest,1)
        self.f.db.rollback.assert_called_once_with(save_point="prior_shift")
        self.assertIsNone(self.m._active.get())
        self.bill.add_comment.assert_not_called()

    def test_unrelated_charge_and_existing_payment(self):
        self.bill.charges = [N(charge_type="Laundry")]
        self.bill.balance = 6000
        with self.assertRaises(ValueError):
            self.m.preview("P","R")
        self.bill.charges = self.projected.charges
        self.bill.payments = [N(amount=6000)]
        with self.assertRaises(ValueError):
            self.m.preview("P","R")
        self.pay.assert_not_called()
