"""No credentials, external calls or actual financial writes."""
import json
import runpy
import unittest
from types import SimpleNamespace as N
from unittest.mock import Mock, patch


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.day="2026-12-31"
        self.db=Mock()
        self.db.get_value.return_value=self.day
        self.read=Mock(return_value="مصدر محلي")
        self.network=Mock()
        self.network.return_value.status_code=200
        self.network.return_value.json.return_value={"choices":[{"message":{"content":
            json.dumps(dict(reports=["money"],actions=["report"]))}}]}
        self.key="sk-"+"a"*28
        self.write=Mock()
        self.keyread=Mock(return_value=self.key)
        self.verify=Mock()
        self.access=Mock()
        self.period=Mock(return_value=dict(current=self.day,books={},payments={}))
        self.alert=Mock(return_value=[])
        deco=lambda *a,**kw:lambda f:f
        self.env=patch.dict("sys.modules",{
            "frappe":N(whitelist=deco,db=self.db,session=N(user="owner"),PermissionError=PermissionError),
            "frappe.rate_limiter":N(rate_limit=deco),
            "kamra.authz":N(require_perm=deco),
            "kamra.sarawat_worklist":N(_access=self.access),
            "kamra.sarawat_owner_command":N(_gate=self.verify),
            "kamra.sarawat_monitor":N(_provider=lambda p:None),
            "kamra.sarawat_advisor":N(inquiry=self.read,_cash_question=lambda t:"باقي" in t and "عبدالواحد" in t,_normalize=lambda x:x.replace("إ","ا").replace("أ","ا")),
            "kamra.sarawat_daily":N(period=self.period),
            "kamra.sarawat_insights":N(ledger_alerts=self.alert),
            "kamra.sarawat_followup":N(windows=lambda *a:[],staff=lambda s:"عبدالواحد" in s,red_flags=lambda *a:[]),
            "frappe.utils.password":N(set_encrypted_password=self.write,get_decrypted_password=self.keyread),
            "requests":N(post=self.network)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.a=N(**runpy.run_path("kamra/sarawat_finance_ai.py"))

    def test_local_evidence(self):
        r=self.a.assist("P","فسر فرق عبدالواحد غرفة ٥١٢")
        self.assertTrue(r["online"])
        self.assertEqual(r["answer"],"مصدر محلي")
        self.assertEqual(r["actions"][0]["code"],"report")
        self.period.assert_called_once_with("P",self.day,self.day)
        req=self.network.call_args.kwargs
        self.assertFalse(req["allow_redirects"])
        self.assertFalse(req["json"]["store"])
        self.assertNotIn("عبدالواحد",req["json"]["messages"][1]["content"])
        self.assertNotIn("٥١٢",req["json"]["messages"][1]["content"])
        self.write.assert_not_called()

    def test_staff_overrides_generic_plan(self):
        q = "كم باقي على عبدالواحد"
        result = self.a.assist("P", q)
        self.read.assert_called_once_with("P", q, 0)
        self.assertEqual([a["code"] for a in result["actions"]], ["custody"])
        self.write.assert_not_called()

    def test_invalid_plan(self):
        for obj in [dict(reports=["money"],actions=["post_payment"]),
                    dict(reports=["money"],amount=1,actions=[]),
                    dict(reports=["money","money"],actions=[]),None]:
            with self.assertRaises(ValueError):
                self.a._parse(json.dumps(obj))

    def test_no_legacy_key(self):
        self.keyread.return_value=None
        self.assertFalse(self.a.status("P")["configured"])
        self.assertFalse(self.a.connect("P")["ok"])
        self.network.assert_not_called()

    def test_no_authority(self):
        self.verify.side_effect=PermissionError
        for fn,args in [(self.a.assist,("P","فحص")),(self.a.connect,("P",self.key,1)),(self.a.status,("P",))]:
            with self.assertRaises(PermissionError): fn(*args)
        self.network.assert_not_called()
        self.write.assert_not_called()
        self.keyread.assert_not_called()

    def test_key_test_before_store(self):
        self.network.return_value.status_code=401
        self.assertFalse(self.a.connect("P",self.key,1)["ok"])
        self.write.assert_not_called()
        self.network.return_value.status_code=200
        self.assertTrue(self.a.connect("P",self.key,1)["ok"])
        self.write.assert_called_once_with("User","owner",self.key,self.a.FIELD)
        self.assertNotIn(self.key,str(self.a.status("P")))

    def test_secret_never_in_prompt(self):
        for x in ["PIN 1234","رقم ٧٧٧٧٧٧٧٧٧",self.key,"a@b","مفتاح"]:
            self.assertFalse(self.a.assist("P",x)["online"])
        self.network.assert_not_called()

    def test_timeout_local_only(self):
        self.network.side_effect=TimeoutError
        r=self.a.assist("P","تحصيل")
        self.assertEqual(self.network.call_count,1)
        self.assertFalse(r["online"])
        self.assertFalse(r["actions"])

    def test_audit_independent(self):
        self.alert.return_value=["راجع السندات"]
        r=self.a.assist("P","فسر الفرق")
        self.assertEqual(r["actions"][0]["code"],"audit")
        self.assertIn("راجع السندات",r["checks"])
        self.period.side_effect=ValueError
        self.assertIn("لم تثبت",self.a.assist("P","تحصيل")["checks"][0])

    def test_stale(self):
        self.db.get_value.side_effect=[self.day,"2027-01-01"]
        r=self.a.assist("P","تحصيل")
        self.assertFalse(r["actions"])
        self.assertIn("تغير",r["answer"])

    def test_model_cannot_close(self):
        self.network.return_value.json.return_value={"choices":[{"message":{"content":
            json.dumps(dict(reports=["money"],actions=["close"]))}}]}
        self.assertFalse(self.a.assist("P","تحصيل")["actions"])
        self.write.assert_not_called()

    def test_previous_period(self):
        self.network.return_value.json.return_value={"choices":[{"message":{"content":
            json.dumps(dict(reports=["prior"],actions=["close"]))}}]}
        r=self.a.assist("P","راجع إقفال أمس")
        self.assertFalse(r["actions"])
        self.period.assert_called_once_with("P","2026-12-30","2026-12-30")
