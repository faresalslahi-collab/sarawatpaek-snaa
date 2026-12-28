import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class LateInvoice(unittest.TestCase):
    def setUp(self):
        self.saved = {}
        self.req = NS(path="/api/method/kamra.sarawat_late_invoice.preview", method="POST",
                      cookies={"sid":"abc"}, headers={})
        self.f = f = NS(db=Mock(), local=NS(site="official",request=self.req),
            session=NS(user="owner",sid="abc",data={}), flags={}, PermissionError=PermissionError,
            whitelist=lambda **kw:lambda fn:fn, throw=Mock(side_effect=PermissionError),
            cache=NS(get_value=self.saved.get,delete_value=self.saved.pop,
                     set_value=lambda k,v,**kw:self.saved.update({k:v})))
        f.db.get_value.return_value = "2026-12-29"
        self.writer = Mock(return_value={"invoice_number":"INV"})
        def owner():
            if f.session.user != "owner":
                raise PermissionError()
        modules = {"frappe":f,"kamra.authz":NS(require_perm=lambda *args:lambda fn:fn),
            "kamra.sarawat_close":NS(owner_only=owner,protected=lambda:True),
            "kamra.sarawat_finance_scope":NS(PROPERTY="P",OFFICIAL="official"),
            "kamra.sarawat_reception_discount":NS(ROOM_CODES={"DBL"}),
            "kamra.sarawat_receipts":NS(REGISTRY="registry",_eligible=lambda p:p.amount>0),
            "kamra.folio":NS(_recalculate=lambda d:None),
            "kamra.api":NS(close_folio=self.writer)}
        ctx = patch.dict("sys.modules",modules)
        ctx.start()
        self.addCleanup(ctx.stop)
        gate = {}
        exec(Path("kamra/sarawat_owner_command.py").read_text(),gate)
        modules["kamra.sarawat_owner_command"]=NS(_gate=gate["_gate"])
        ctx2=patch.dict("sys.modules",modules)
        ctx2.start()
        self.addCleanup(ctx2.stop)
        self.env = {}
        exec(Path("kamra/sarawat_late_invoice.py").read_text(),self.env)
        self.state = (dict(reservation="S"),"v1",[])
        self.env["_snapshot"]=lambda *a:self.state

    def plan(self):
        r = self.env["preview"]("P","F")
        self.writer.assert_not_called()
        self.req.path=self.req.path.replace(".preview",".confirm")
        return ("P","F",r["token"],r["phrase"])

    def test_one_issue_only(self):
        args=self.plan()
        self.env["confirm"](*args)
        self.assertIsNone(self.env["_approved"].get())
        with self.assertRaises(PermissionError):
            self.env["confirm"](*args)
        self.writer.assert_called_once_with("F",pin=None)

    def test_actor_and_session(self):
        args=self.plan()
        self.f.session.user="desk"
        with self.assertRaises(PermissionError):self.env["confirm"](*args)
        self.f.session.user="owner"
        self.f.session.sid=self.req.cookies["sid"]="xyz"
        with self.assertRaises(PermissionError):self.env["confirm"](*args)
        self.writer.assert_not_called()

    def test_changes_and_mistyped(self):
        args=self.plan()
        with self.assertRaises(PermissionError):self.env["confirm"](*args[:3],"yes")
        self.state=({"reservation":"S"},"new",[])
        with self.assertRaises(PermissionError):self.env["confirm"](*args)
        self.writer.assert_not_called()

    def test_expired(self):
        args=self.plan()
        with patch("time.time",return_value=9999999999), self.assertRaises(PermissionError):
            self.env["confirm"](*args)
        self.writer.assert_not_called()

    def test_agent_blocked(self):
        self.f.flags["kamra_agent_call"]=True
        with self.assertRaises(PermissionError):self.plan()

    def test_departure(self):
        r=NS(status="Checked In",departed=None,out_day=None,group_booking=None,
             company=None,other_bill=False,invoice_number=None,closed_on=None)
        check=lambda:self.env["_reason"](r,"2026-12-29")
        self.assertTrue(check())
        r.status="Checked Out"
        self.assertTrue(check())
        r.departed=r.out_day="2026-12-28"
        self.assertFalse(check())
        r.other_bill=True
        self.assertTrue(check())

    def test_old_guest_bill_guard(self):
        d=NS(property="P",status="Closed",reservation="S",name="F",folio_type="Guest",
             get_doc_before_save=lambda:NS(status="Open"))
        self.f.db.get_value.side_effect=[NS(status="Checked Out",room_type="T",
            check_out_business_date="2026-12-28"),"DBL","2026-12-29"]
        with self.assertRaises(PermissionError):self.env["guard"](d)

    def test_evidence(self):
        d=NS(property="P",status="Open",closed_on=None,invoice_number=None,group_booking=None,
             name="F",balance=0,grand_total=100,payments_total=100,rounding_adjustment=0,
             charges=[1],payments=[NS(name="pay",payment_kind="Payment",amount=100,refund_of=None)])
        self.f.db.get_value.side_effect=["123",None,"123",None]
        self.f.db.sql.side_effect=[[],[("1","Guest",100,0,"Folio Charge","charge"),("2","Guest",0,100,"Folio Payment","pay")],[],[("1","Guest",100,0,"Folio Charge","charge")]]
        check=lambda:self.env["_evidence"](d,True)
        self.assertEqual(check()[0],["123"])
        with self.assertRaises(PermissionError):check()
        d.balance=100
        with self.assertRaises(PermissionError):check()
        d.status="Closed"
        with self.assertRaises(PermissionError):check()
