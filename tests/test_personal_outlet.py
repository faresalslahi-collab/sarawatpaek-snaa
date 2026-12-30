import runpy
import unittest
from types import SimpleNamespace as Row
from unittest.mock import patch


class Outlet(unittest.TestCase):
    def setUp(self):
        def deny(msg, exc=ValueError):
            raise exc(msg)
        self.f = Row(local=Row(site='official'), throw=deny, PermissionError=PermissionError,
                     get_roles=lambda user: ["Sarawat Outlet Cashier"], session=Row(user="u"),
                     conf=dict(kamra_finance_company="sarawatpark", kamra_finance_property="P"),
                     db=Row(exists=lambda *args: True), _dict=Row)
        self.data = {"Cashier":[Row(name="HILMI",cashier_id="HILMI",property="P",is_floating=0,max_cash_refund=0)],
                     "User Permission":self.grants("البقالة"), "Cashier Session":[Row(name="S",cashier="HILMI",
                     outlet="P-البقالة",cashier_terminal="P-صندوق البقالة",business_date="today")]}
        self.f.get_all=lambda dt, **kw:self.data[dt]
        mock=patch.dict('sys.modules',{"frappe":self.f,"kamra.sarawat_finance_scope":Row(OFFICIAL='official',PROPERTY='P'),
            "kamra.business_date":Row(get_business_date=lambda prop:"today")})
        mock.start()
        self.addCleanup(mock.stop)
        self.m=runpy.run_path("kamra/sarawat_outlet.py")

    def grants(self,title):
        return [Row(allow=dt, for_value="P-"+prefix+title, applicable_for="Cashier Session",apply_to_all_doctypes=0)
                for dt,prefix in [("POS Outlet",""),("Cashier Terminal","صندوق ")]]

    def test_exact_pairs(self):
        resolve=self.m["resolve"]
        for name,title,activity in [("HILMI","البقالة","grocery"),("NOUREDDIN","الشيش","shisha")]:
            self.assertEqual(resolve(name,self.grants(title))[0],activity)
            other=self.grants("الشيش" if activity=="grocery" else "البقالة")
            for bad in [[],other,self.grants(title)[:1],self.grants(title)+other,
                        [other[0],self.grants(title)[1]],self.grants("الاستقبال")]:
                self.assertRaises(PermissionError,resolve,name,bad)

    def test_no_broad_grants(self):
        self.data["User Permission"][0].apply_to_all_doctypes=1
        self.assertRaises(PermissionError,self.m["assignment"])

    def test_admin_with_all_roles_is_not_a_seller(self):
        self.assertFalse(self.m["limited"]("Administrator"))
        self.assertFalse(self.m["limited"]("Guest"))

    def test_no_wrong_site_or_role(self):
        self.f.local.site="other"
        self.assertRaises(PermissionError,self.m["assignment"])
        self.f.local.site="official"
        self.f.get_roles=lambda u:[]
        self.assertRaises(PermissionError,self.m["assignment"])

    def test_own_session_only(self):
        check=self.m["require_session"]
        self.assertEqual(check("P-البقالة","S"),"S")
        self.assertRaises(PermissionError,check,"P-الشيش")
        self.assertRaises(PermissionError,check,"P-البقالة","foreign")
        row=self.data["Cashier Session"][0]
        row.business_date="yesterday"
        self.assertRaises(ValueError,check,"P-البقالة")
        row.cashier_terminal="P-FARES"
        self.assertRaises(PermissionError,check,"P-البقالة")

    def test_open_with_lock_and_prevent_duplicate(self):
        self.f.db.get_value=lambda *a,**kw:"P"
        calls=[]
        def sql(stmt, args, as_dict):
            self.assertIn("FOR UPDATE",stmt)
            self.assertEqual(args, ("P","u"))
            return self.data["Cashier Session"] if calls else []
        self.f.db.sql=sql
        self.f.get_all=lambda dt,filters,fields:self.data[dt]
        with patch.dict("sys.modules",{"kamra":Row(cashier=Row(_open_session=lambda *a:calls.append(a))),
                "kamra.authz":Row(require_cashier_pin=lambda prop:None)}):
            self.assertTrue(self.m["shift"]("open","","")["ok"])
            self.assertRaises(PermissionError,self.m["shift"],"open","","")
            self.assertEqual(calls,[("P",0,None,"P-صندوق البقالة")])

    def test_preflight(self):
        self.f.db.sql=lambda *a,**kw:[]
        self.f.db.exists=lambda dt,*a:dt!="Cashier Session"
        with patch.dict('sys.modules',{'kamra.sarawat_current_till':Row(require_reception_day=lambda p:None)}):
            a=self.m["assignment"]()
            self.assertIsNone(self.m["readiness"](a))
            self.f.db.exists=lambda *args:True
            self.assertRaises(ValueError,self.m["readiness"],a)
