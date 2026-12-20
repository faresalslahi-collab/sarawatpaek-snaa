"""No database writes. Run the actual cashier endpoints against two isolated tills."""
import runpy
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
import kamra


class Row(dict):
    __getattr__ = dict.get


class StopBeforeCount(Exception):
    pass


def stop(*args, **kw):
    raise StopBeforeCount


class Reception(unittest.TestCase):
    def setUp(self):
        self.sessions = {u: Row(user=u, name="S"+u, cashier="C"+u, property="P",
                                status="Open", outlet="") for u in ("A", "B")}
        def get(dt, key, *args, **kw):
            if dt == "Cashier Session":
                return next((r for r in self.sessions.values() if r.name == key), None)
            return "C"+key["user"] if isinstance(key, dict) else key
        def listing(dt, filters, **kw):
            self.assertEqual(dt, "Cashier Session")
            self.assertEqual(filters["cashier"], "C"+self.f.session.user)
            self.assertEqual(filters["user"], self.f.session.user)
            return [self.sessions[filters["user"]]]
        def query(sql, args, **kw):
            self.assertIn("ct.session IN %(visible)s", sql)
            self.assertEqual(args["all_tills"], 0)
            self.assertEqual(args["visible"], ("S"+self.f.session.user,))
            return list(args["visible"])
        def throw(message, error):
            raise error(message)
        deco = lambda *a, **kw: lambda fn: fn
        self.f = NS(session=NS(user="A"), local=NS(site="official"), whitelist=deco,
                    get_roles=lambda: ["Front Desk","Sarawat Reception Limited"],
                    get_all=listing, get_doc=get, throw=throw, PermissionError=PermissionError,
                    db=NS(get_value=get, sql=query, exists=lambda dt, f: f["name"] == "C"+f["user"]))
        modules = patch.dict("sys.modules", {
            "frappe": self.f, "frappe.utils": NS(now_datetime=stop),
            "kamra.authz": NS(is_agent_identity=lambda: False, require_perm=deco, require_cashier_pin=stop),
            "kamra.business_date": NS(ensure_business_date=stop, get_business_date=lambda p:"today",
                                      report_range_end=lambda a,b:a),
            "kamra.settings": NS(get_setting=stop), "kamra.sarawat_close": NS(protected=lambda: True),
            "kamra.sarawat_finance_scope": NS(OFFICIAL="official", PROPERTY="P", independent_finance=lambda p:False)
        })
        modules.start()
        self.addCleanup(modules.stop)
        self.policy = NS(**runpy.run_path("kamra/sarawat_reception.py"))
        with patch.object(kamra, "sarawat_reception", self.policy, create=True):
            self.api = NS(**runpy.run_path("kamra/cashier.py"))

    def test_both_cashiers(self):
        for actor, other in (("A","B"), ("B","A")):
            self.f.session.user = actor
            self.assertEqual(self.api.list_sessions("P")["sessions"], [self.sessions[actor]])
            report = self.api.shift_report("P")
            self.assertEqual(report["journal"], ["S"+actor])
            self.assertEqual(report["sessions"], [self.sessions[actor]])
            for fn in (self.api.session_report, self.api.close_session):
                for name in ("S"+other, "unknown", {"user": actor}):
                    with self.assertRaises(PermissionError):
                        fn(name)
            with self.assertRaises(StopBeforeCount):
                self.api.close_session("S"+actor)
            self.sessions[actor].cashier = "C"+other
            with self.assertRaises(PermissionError):
                self.api.close_session("S"+actor)
            self.sessions[actor].cashier = "C"+actor

    def test_gate(self):
        check = self.policy.permitted
        route = "/api/method/kamra_erpnext_integration.live_room_transfer.request"
        self.assertTrue(check(route,"POST",{"payment_kind":"Payment"}))
        self.assertFalse(check(route,"GET",{"payment_kind":"Payment"}))
        self.assertFalse(check(route,"POST",{"payment_kind":"Advance"}))
        self.assertFalse(check(route.replace(".request",".decide"),"POST",{"payment_kind":"Payment"}))
        for m in ("cashier.open_session","cashier.close_session","api.walk_in",
                  "sarawat_hall.record_payment","sarawat_room_alerts.settle"):
            self.assertTrue(check("/api/method/kamra."+m, "POST", {}))
        for m in ("cashier.tills_board","cashier.cash_drop","cashier.post_paid_out",
                  "cashier.petty_cash_report","api.run_night_audit","api.refund_folio_payment",
                  "sarawat_daily.period","sarawat_monitor.question"):
            self.assertFalse(check("/api/method/kamra."+m,"POST",{}))
        for path in ("/api/resource/Cashier Session", "/api/resource/Cashier Transaction",
                     "/api/v2/document/Cashier", "/desk", "/api/method/frappe.client.get_list"):
            self.assertFalse(check(path, "GET", {}))
        self.assertFalse(check("/kamra", "POST", {"cmd":"kamra.cashier.tills_board"}))
        tickets = "/api/method/kamra_erpnext_integration.official_counters.sell"
        self.assertTrue(check(tickets, "POST", {"activity":"admission"}))
        self.assertFalse(check(tickets, "POST", {"activity":"shisha"}))
        self.f.session.user = "Administrator"
        self.assertFalse(self.policy.limited())
        self.f.session.user = "A"
        self.f.get_roles = lambda: ["Front Desk"]
        self.assertFalse(self.policy.limited())

    def test_close_checks_unposted_approval_before_counting(self):
        import sys
        seen = []
        def guard(doc):
            seen.append(doc.user)
            raise StopBeforeCount()
        with patch.object(sys.modules["kamra.authz"], "require_cashier_pin", lambda *a: None), \
             patch.dict("sys.modules", {"kamra.sarawat_shift_guard":NS(guard_close=guard)}):
            with self.assertRaises(StopBeforeCount):
                self.api.close_session("SA", counted_cash=0)
        self.assertEqual(seen, ["A"])
        self.assertEqual(self.sessions["A"].status, "Open")
