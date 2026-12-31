"""Policy tests with an in-memory clock and synthetic folios only."""
import json
import runpy
import unittest
from datetime import datetime, date
from types import SimpleNamespace as N
from unittest.mock import Mock, patch


class Departures(unittest.TestCase):
    def setUp(self):
        self.day=date(2026,12,21)
        self.now=datetime(2026,12,21,12,0)
        self.f=N(local=N(site="official"),session=N(user="clerk"),flags=N(),db=Mock())
        self.f.throw=Mock(side_effect=ValueError)
        self.f.whitelist=lambda **kw:lambda f:f
        self.f.db.sql.return_value=[]
        self.bell=Mock()
        m=patch.dict("sys.modules",{
          "frappe":self.f,"frappe.utils":N(getdate=lambda x:date.fromisoformat(str(x))),
          "kamra.authz":N(require_perm=lambda *a:lambda f:f,is_agent_identity=lambda:False),
          "kamra.sarawat_room_alerts":N(is_monitor_owner=lambda u:u=="owner"),
          "kamra.sarawat_finance_scope":N(OFFICIAL="official",PROPERTY="P"),
          "kamra.notifications":N(record=self.bell),
          "kamra.api":N(amend_stay_preview=lambda *a:dict(current_amount=15000,new_amount=30000,difference=15000))
        })
        m.start()
        self.addCleanup(m.stop)
        self.api=N(**runpy.run_path("kamra/sarawat_departures.py"))
        self.g=self.api.board.__globals__
        self.g["_now"]=lambda:self.now
        self.doc=N(name="R",room="708",status="Checked In",property="P",check_out_date=self.day,
            planned_check_out_time=None,is_day_use=0,amount_after_tax=15000,group_booking=None,company=None,modified=1)
        self.new=N(**vars(self.doc))
        self.new.check_out_date=date(2026,12,22)
        self.new.amount_after_tax=30000
        self.g["_position"]=lambda d:dict(due=15000,credit=0,gross=15000,paid=0)

    def test_invoice_preview_never_adds_posted_nights(self):
        class Line(N):
            def get(self, key):
                return getattr(self, key, None)
        def room(day, name=None):
            return Line(name=name, posting_date=day, reservation="R", charge_type="Room",
                        auto_posted=1, amount=10000, total=10000, reception_discount_amount=5000)
        first, second = room("2026-12-27", "posted"), room("2026-12-28")
        invoice = N(name="F", reservation="R", charges=[first])
        preview = N(charges=[first, second, Line(name=None, charge_type="Laundry")])
        pending = self.api._pending_nights
        for _ in range(2):
            self.assertEqual(pending(invoice, preview), [
                dict(day="2026-12-28", before=15000, discount=5000, total=10000)])
            self.assertEqual(invoice.charges, [first])
        self.assertIsNone(pending(invoice, N(charges=[second, second])))
        self.assertIsNone(pending(invoice, N(charges=[room(first.posting_date)])))
        second.name = "posted2"
        invoice.charges.append(second)
        self.assertEqual(pending(invoice, preview), [])

    def test_invoice_projects_once_and_isolates_split_bills(self):
        bill = N(name="F", charges=[])
        row = N(name="F", folio_type="Guest", grand_total=20000, payments_total=3000, balance=17000)
        view = N(docs={"F":bill})
        project = Mock(return_value=view)
        rows = [row]
        with patch.dict("sys.modules", {
            "kamra.checkout_preview":N(project=project),
            "kamra.deposit":N(deposit_state=lambda _:{}),
            "kamra.checkout":N(_folio_positions=lambda *a, **k:rows),
        }):
            result = self.api._position(self.doc, invoice=bill)
            project.assert_called_once_with(self.doc)
            self.assertEqual((result["pending_nights"],result["due"]), ([],17000))
            rows.append(N(name="G", folio_type="Extra", grand_total=500, payments_total=0, balance=500))
            result = self.api._position(self.doc, invoice=bill)
            self.assertTrue(result["multiple"])
            self.assertNotIn("pending_nights",result)
            self.assertEqual(result["due"],17500)

    def test_unpaid_partial_paid_and_deposit(self):
        for payment,held,due in [(0,0,15000),(5000,0,10000),(15000,0,0),(15000,5000,5000),(18000,0,0)]:
            r=N(folio_type="Guest",payments_total=payment,balance=15000-payment,grand_total=15000)
            result=self.api._totals([r],held)
            self.assertEqual(result["due"],due)
            self.assertEqual(result["paid"],payment-held)
            self.assertEqual(result["credit"],max(0,payment-held-15000))

    def test_unknown_amount_is_not_zero(self):
        self.g["_position"]=Mock(side_effect=ValueError)
        self.assertIsNone(self.api.estimate(self.doc)["due"])

    def test_extension_requires_bound_consent(self):
        with self.assertRaises(ValueError):
            self.api.validate_change(self.new,self.doc)
        self.api._consent.set(("R","extend","2026-12-22",30000))
        with self.assertRaises(ValueError):
            self.api.validate_change(self.new,self.doc)
        self.f.session.user="owner"
        self.api.validate_change(self.new,self.doc)
        self.new.amount_after_tax=31000
        with self.assertRaises(ValueError):
            self.api.validate_change(self.new,self.doc)

    def test_held_date_blocks_new_arrival_not_existing_stay(self):
        guard=Mock(side_effect=ValueError)
        with patch.dict("sys.modules",{"kamra.sarawat_current_till":N(require_reception_day=guard)}):
            for previous in (None,N(status="Confirmed")):
                with self.assertRaises(ValueError):
                    self.api.validate_change(self.doc,previous)
            guard.reset_mock()
            self.api.validate_change(self.doc,self.doc)
            guard.assert_not_called()

    def test_paid_extension_and_conflicts(self):
        self.g["_position"]=lambda d:dict(due=0,credit=15000 if d is self.doc else 0)
        self.api.validate_change(self.new,self.doc)
        self.f.db.sql.return_value=[("other",)]
        with self.assertRaises(ValueError):
            self.api.validate_change(self.new,self.doc)

    def test_checkout_requires_zero_even_for_owner_and_stale_consent(self):
        pos=dict(to_city_ledger=[],group_bill=None,owed=0,refund_due=0,folios=[dict(balance=0)])
        for user in ("clerk","owner"):
            self.f.session.user=user
            self.api._consent.set(("R","debt","",7250))
            self.api.require_settled(self.doc,pos)
            for change in ({"owed":7250},{"refund_due":1},{"group_bill":{"owed":8}},
                           {"folios":[dict(balance=-7250),dict(balance=7250)]},
                           {"to_city_ledger":[("bill","company",7250)]}):
                with self.assertRaises(ValueError):
                    self.api.require_settled(self.doc,dict(pos,**change))

    def test_alerts_and_private_snapshot_once(self):
        saved={}
        self.g["_events"]=lambda day,kind: saved.get(kind,[])
        def log(day,kind,stay="",data=None,single=False):
            self.assertTrue(single)
            self.assertNotIn(kind,saved)
            saved[kind]=[N(payload=json.dumps(data))]
        self.g["_log"]=log
        self.g["_due"]=lambda day:[self.doc]
        self.g["_rows"]=lambda now:[dict(state="مستحق",late=None),dict(state="غادر",late=None)]
        for h,m in ((9,59),(10,0),(11,0),(12,0),(12,1),(12,30),(12,31)):
            self.now=self.now.replace(hour=h,minute=m)
            self.api.tick()
            if h<12:self.assertNotIn("noon",saved)
        self.bell.assert_not_called()
        self.g["_shift"]=lambda:None
        self.g["_access"]=lambda p:None
        self.assertNotIn("noon",self.api.board("P"))
        self.f.session.user="owner"
        b=self.api.board("P")
        self.assertEqual((b["stamp"],len(b["noon"]),b["escalation"]),("12:00",2,1))

    def test_reminder_is_scoped_to_previous_open_shift_before_noon(self):
        from datetime import timedelta
        self.g.update(_rows=lambda now:[], _due=lambda *a:[], _access=lambda p:None, _events=lambda *args:[])
        for hours, offset, shift, expected in [(11,1,"S","S"), (12,1,"S",None),
                (10,0,"S",None),(10,2,"S",None),(10,1,None,None)]:
            self.now=self.now.replace(hour=hours, minute=59)
            self.g["_shift"]=lambda:shift
            self.f.db.get_value.return_value=self.day-timedelta(days=offset)
            result=self.api.board("P")
            self.assertEqual(result["handoverShift"], expected)
            self.assertEqual(result["untilNoon"], 60 if expected else 0)

    def test_late_checkout_and_handover(self):
        self.g["_due"]=lambda *a:[self.doc]
        events=[]
        self.g["_events"]=lambda *a,**kw:events
        till=N(name="S",property="P",outlet=None)
        self.now=self.now.replace(hour=11)
        self.api.guard_shift(till)
        self.now=self.now.replace(hour=12)
        with self.assertRaises(ValueError):self.api.guard_shift(till)
        events.append(N(kind="late",payload='{"time":"13:00"}'))
        self.api.guard_shift(till)
        self.now=self.now.replace(hour=13)
        with self.assertRaises(ValueError):self.api.guard_shift(till)
        events.insert(0,N(kind="offer",payload='{"from":"S"}'))
        with self.assertRaises(ValueError):self.api.guard_shift(till)
        events.insert(0,N(kind="accept",payload='{"from":"S","to":"T"}'))
        self.f.db.get_value.return_value="Open"
        self.api.guard_shift(till)
        till.name="T"
        with self.assertRaises(ValueError):self.api.guard_shift(till)

    def test_majlis_clock_and_no_extension(self):
        self.g["_majlis"]=lambda row:True
        self.assertFalse(self.api._deadline(self.doc,self.now.replace(hour=3,minute=59)))
        self.assertTrue(self.api._deadline(self.doc,self.now.replace(hour=4)))
        self.f.session.user="owner"
        for action in ("late","extend"):
            self.assertRaises(ValueError,self.api._plan,self.doc,action,"2026-12-22",0)

    def test_staff_cannot_change_deadline(self):
        with self.assertRaises(ValueError):self.api.guard_time(self.doc,"14:00")
        self.f.session.user="owner"
        self.api._consent.set(("R","late","840",0))
        self.api.guard_time(self.doc,"14:00")
        with self.assertRaises(ValueError):self.api.guard_time(self.doc,"14:10")

    def test_old_debt_action_refused_and_late_quote_bound_to_amount(self):
        self.f.session.user="owner"
        self.g["_position"]=lambda d:dict(due=6000,credit=0)
        with self.assertRaises(ValueError):self.api._plan(self.doc,"debt","",0)
        self.g["_events"]=lambda *a:[]
        self.g["_read"]=lambda *a,**kw:[]
        plan,_=self.api._plan(self.doc,"late","14:00",0)
        self.g["_position"]=lambda d:dict(due=5000,credit=0)
        later,_=self.api._plan(self.doc,"late","14:00",0)
        self.assertNotEqual(plan["digest"],later["digest"])

    def test_no_other_site(self):
        self.f.local.site="different"
        self.api.tick()
        self.api.validate_change(self.new,self.doc)
        self.f.db.sql.assert_not_called()

class HallOnly(unittest.TestCase):
    setUp=Departures.setUp
    def test_cover_only_for_verified_hall_and_live_desk(self):
        self.f.session.user="owner"
        self.g["_due"]=lambda *a:[self.doc]
        events=[]
        self.g["_events"]=lambda *a,**kw:events
        till=N(name="S",property="P",outlet=None,user="owner")
        desks=[("S","FARES"),("D","ABDO")]
        rows=[("T","H")]
        self.f.db.sql.side_effect=lambda q,*a:desks if "cashier_id" in q else rows
        with patch.dict("sys.modules",{"kamra.sarawat_retail":N(official_hall=lambda:"H")}):
            self.api.guard_shift(till)
            for bad in ([],[("T",None)],[("T","H"),("R",None)]):
                rows=bad
                with self.assertRaises(ValueError):self.api.guard_shift(till)
            rows=[("T","H")]
            desks.pop()
            with self.assertRaises(ValueError):self.api.guard_shift(till)
            desks.append(("D","AYMEN"))
            events.append(N(kind="accept",payload='{"from":"D","to":"S"}'))
            with self.assertRaises(ValueError):self.api.guard_shift(till)
            events.clear()
            self.f.session.user="clerk"
            with self.assertRaises(ValueError):self.api.guard_shift(till)

class EmptyOwnerShift(unittest.TestCase):
    setUp = Departures.setUp

    def test_empty_owner_only_requires_live_cover_and_zero_count(self):
        self.f.throw.side_effect = lambda msg: (_ for _ in ()).throw(ValueError(msg))
        till = N(name="S", property="P", outlet=None, user="owner")
        self.f.session.user = "owner"
        self.g["_due"] = lambda *a: [self.doc]
        events = []
        self.g["_events"] = lambda *a, **kw: events
        desks = [("S", "FARES"), ("D", "ABDO")]
        rows = []
        self.f.db.sql.side_effect = lambda q,*a: desks if "cashier_id" in q else rows
        balances = {}
        def value(dt, name, fields, **kw):
            if dt == "Room":
                return "512"
            return {key: balances.get(key, 0) for key in fields}
        self.f.db.get_value.side_effect = value
        with patch.dict("sys.modules", {"kamra.sarawat_retail":N(official_hall=lambda:"H")}):
            self.api.guard_shift(till, 0)
            with self.assertRaises(ValueError):
                self.api.guard_shift(till, 10)
            for key in ("opening_float", "system_other", "expected_cash", "drops"):
                balances[key] = 100
                with self.assertRaisesRegex(ValueError,"512"):
                    self.api.guard_shift(till, 0)
                balances.clear()
            rows.extend([("T",None), ("R",None)])
            with self.assertRaisesRegex(ValueError,"512"):
                self.api.guard_shift(till, 0)
            rows.clear()
            desks.pop()
            with self.assertRaisesRegex(ValueError,"512"):
                self.api.guard_shift(till, 0)
            desks.append(("D","AYMEN"))
            self.api.guard_shift(till, 0)
            events.append(N(kind="accept",payload='{"from":"D","to":"S"}'))
            with self.assertRaisesRegex(ValueError,"512"):
                self.api.guard_shift(till, 0)
            events.clear()
            self.f.session.user = till.user = "clerk"
            with self.assertRaisesRegex(ValueError,"512"):
                self.api.guard_shift(till, 0)

    def test_all_rooms_and_accepted_handoff(self):
        self.g["_due"] = lambda *a: [self.doc,N(**{**vars(self.doc),"name":"R2","room":"612"})]
        self.f.db.get_value.side_effect = lambda dt,name,*a,**kw: name if dt=="Room" else "Open"
        self.g["_events"] = lambda *a, **kw: []
        self.assertEqual(self.api._blocking_rooms("S",self.now,False),["612","708"])
        self.g["_events"] = lambda *a,**kw: [N(kind="accept",payload='{"from":"S","to":"D"}')] if kw["stay"]=="R" else []
        self.assertEqual(self.api._blocking_rooms("S",self.now,True),["612"])

class OwnerNightlyExtension(unittest.TestCase):
    def setUp(self):
        Departures.setUp(self)
        self.f.session.user = "owner"
        self.f.db.get_value.return_value = "DBL"
        self.doc.source = "Walk-in"
        self.doc.room_type = "DBL"
        self.doc.check_in_date = date(2026, 12, 27)
        self.doc.check_out_date = date(2026, 12, 30)
        self.doc.amount_after_tax = 30000
        self.doc.get = lambda k: getattr(self.doc, k, None)
        self.doc.night_rates = [N(stay_date=f"2026-12-{d}",rate=10000) for d in (27,28,29)]
        self.doc.append = lambda k, row: getattr(self.doc,k).append(N(**row))
        self.held = {r.stay_date:dict(base=10000,tax=0,levy_base=0,levy_tax=0) for r in self.doc.night_rates}
        self.g["_read"] = lambda *a, **kw:["F"]
        stub = patch.dict("sys.modules",{
            "kamra.folio":N(_business_date=lambda p:"2026-12-30",_charge_posted=lambda *a:True,
                            charged_nights=lambda n:self.held)})
        stub.start()
        self.addCleanup(stub.stop)

    def prepare(self, price=8000):
        return self.api._prepare_owner_rate(self.doc,"2027-01-01",price)

    def test_previous_prices_and_total(self):
        self.assertEqual(self.prepare(),{**{d:10000 for d in self.held},"2026-12-30":8000,"2026-12-31":8000})
        self.assertEqual([n.hand_price for n in self.doc.night_rates],[10000]*3+[8000]*2)
        with self.assertRaises(ValueError): self.prepare()

    def test_owner_direct_only(self):
        self.f.session.user = "clerk"
        with self.assertRaises(ValueError): self.prepare()
        self.f.session.user = "owner"
        self.doc.source = "Website"
        with self.assertRaises(ValueError): self.prepare()

    def test_preserve_posted_amounts(self):
        for rate in (0,-1,0.5,float("nan"),float("inf")):
            with self.assertRaises(ValueError): self.prepare(rate)
        self.held["2026-12-29"]["base"] = 8000
        with self.assertRaises(ValueError): self.prepare()
        self.held["2026-12-30"] = self.held["2026-12-27"]
        with self.assertRaises(ValueError): self.prepare()

    def test_reject_wrong_distribution_and_total(self):
        with self.assertRaises(ValueError): self.api._match_rates({"A":9000,"B":9000},{"A":10000,"B":8000},18000)
        with self.assertRaises(ValueError): self.api._match_rates({"A":8000},{"A":8000},10000)

    def test_tariff_guard_only_accepts_exact_locked_owner_extension(self):
        old = N(**vars(self.doc))
        expected = self.prepare()
        self.doc.check_out_date = "2027-01-01"
        allowed = self.api.approved_extension_rates
        self.assertFalse(allowed(self.doc,old))
        rates = self.api._owner_rates.set((self.doc,expected))
        self.addCleanup(self.api._owner_rates.reset,rates)
        with self.assertRaises(ValueError): allowed(self.doc,old)
        token = self.api._consent.set(("R","extend","2027-01-01",46000))
        self.addCleanup(self.api._consent.reset,token)
        self.assertTrue(allowed(self.doc,old))
        self.assertFalse(allowed(N(**vars(self.doc)),old))
        self.f.session.user = "clerk"
        with self.assertRaises(ValueError): allowed(self.doc,old)
        self.f.session.user = "owner"
        self.doc.night_rates[-1].hand_price = 9000
        with self.assertRaises(ValueError): allowed(self.doc,old)

    def test_document_save_policy_preserves_reception_limits(self):
        import sys
        from copy import copy
        old = copy(self.doc)
        old.get = lambda key: getattr(old,key,None)
        old.night_rates = [N(get=lambda key: 0,stay_date=r.stay_date) for r in self.doc.night_rates]
        expected = self.prepare()
        self.doc.check_out_date = "2027-01-01"
        self.doc.is_new = lambda: False
        self.doc.get_doc_before_save = lambda: old
        for row in self.doc.night_rates:
            row.get = lambda key,row=row: getattr(row,key,None)
        self.f._ = lambda text:text
        self.f.PermissionError = PermissionError
        sys.modules["frappe.utils"].flt = lambda x: float(x or 0)
        sys.modules["frappe.utils"].cint = int
        sys.modules["kamra.authz"].ADMIN = ()
        with patch.dict(sys.modules,{"kamra.sarawat_departures":self.api,
                "kamra.sarawat_retail":N(FINAL_SITE="f",UAT_SITE="u"),
                "kamra.sarawat_campaign_price":N(guard_new_reservation=lambda d:False)}):
            guard = runpy.run_path("kamra/sarawat_reception_discount.py")["prepare_reservation"]
            guard.__globals__.update(is_scoped_receptionist=lambda p:True,room_code=lambda *a:"DBL")
            with self.assertRaises(ValueError): guard(self.doc)
            token = self.api._consent.set(("R","extend","2027-01-01",46000))
            self.addCleanup(self.api._consent.reset,token)
            rates = self.api._owner_rates.set((self.doc,expected))
            guard(self.doc)
            self.api._owner_rates.reset(rates)
            with self.assertRaises(ValueError): guard(self.doc)
