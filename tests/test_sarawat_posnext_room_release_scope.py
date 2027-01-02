"""Adapter tests with an explicitly controlled database double, no live writes."""
import importlib
import sys
import unittest
from unittest.mock import patch

from test_sarawat_posnext_room_charge_final import Fake, Row, Denied, module
from kamra.sarawat_posnext_room_release_policy import CONFIG_KEY, COMPANY, PROPERTY, FINAL, ScopeError

MOD = "kamra.sarawat_posnext_room_release_scope"

class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.f=Fake()
        f=self.f
        f.profile.update(warehouse="WH - S",disabled=0,item_groups=[Row(item_group="Laundry")])
        self.args=(f.profile.name,"SHIFT",f.res.name,f.res.room,"POSNEXT-ROOM-ABCDE12345")
        f.conf[CONFIG_KEY]=dict(enabled=1,site=FINAL,mode="synthetic",property=PROPERTY,company=COMPANY,
            profiles={f.profile.name:dict(users=[f.session.user],income_code="4117-01",center_code="SP-07",
                warehouse=f.profile.warehouse,price_list=f.profile.selling_price_list,
                item_groups=["Laundry"],test_reservations=[f.res.name])})
        self.properties={PROPERTY}
        self.notifications=False
        self.gl=False
        self.cutover=False
        self.enabled=1
        self.warehouse=Row(company=COMPANY,is_group=0,disabled=0)
        self.price_list=Row(selling=1,enabled=1,currency="YER")
        self.business_date="2026-12-13"
        self.binding=Row(company=COMPANY,property=PROPERTY,customer="Guest AR")
        self.shift=Row(user=f.session.user,pos_profile=f.profile.name,company=COMPANY,docstatus=1,status="Open")
        self.profile_allowed=True
        self.reads=[]
        self.locks=[]
        self.duplicates=set()
        self.room_property=PROPERTY
        self.center="SP-07"
        self.income="4117-01"
        self.company_currency="YER"
        self.property_currency="YER"
        f.db.get_value=self.get_value
        f.get_all=self.get_all
        self.patch=patch.dict(sys.modules,{
            "frappe":f,
            "kamra.authz":module("kamra.authz",restricted_properties=lambda user:self.properties,
                                assert_property_access=lambda p:None),
            "kamra.business_date":module("kamra.business_date",get_business_date=lambda p:self.business_date or "2027-01-02"),
            "kamra.erpnext_bridge":module("kamra.erpnext_bridge",gl_posting_on=lambda p:self.gl),
            "kamra.settings":module("kamra.settings",get_setting=lambda *a:self.notifications),
            "kamra_erpnext_integration":module("kamra_erpnext_integration"),
            "kamra_erpnext_integration.folio_binding":module("kamra_erpnext_integration.folio_binding",
                for_folio=lambda *a,**k:self.binding,cutover_excludes_reservation=lambda *a:self.cutover),
            "pos_next":module("pos_next"),
            "pos_next.coexistence":module("pos_next.coexistence",require_profile=self.require_profile,
                require_shift=lambda *a:self.shift,ledger_mapping=lambda p:("Income","Center")),
        })
        self.patch.start()
        sys.modules.pop(MOD,None)
        self.m=importlib.import_module(MOD)

    def tearDown(self):
        sys.modules.pop(MOD,None)
        self.patch.stop()

    def require_profile(self,*args):
        if not self.profile_allowed: raise Denied("not assigned")
        return self.f.profile

    def get_value(self,dt,name,fields,**kw):
        self.reads.append(dt)
        if kw.get("for_update"):
            self.locks.append((dt,name))
        if fields=="name":return name
        if dt=="User":return self.enabled
        if dt=="Warehouse":return self.warehouse
        if dt=="Price List":return self.price_list
        if dt=="Property":return self.business_date if fields=="business_date" else self.property_currency
        if dt=="Company":return self.company_currency
        if dt=="Room":return self.room_property
        if dt=="Guest":return self.f.guest
        if dt=="Reservation":return self.f.res
        if dt=="Account":return self.income
        if dt=="Cost Center":return self.center
        raise AssertionError((dt,name,fields,kw))

    def get_all(self,dt,**kw):
        self.reads.append(dt)
        name={"Property":PROPERTY,"POS Next Settings":"SETTING","POS Opening Shift":"SHIFT",
              "Reservation":self.f.res.name,"Folio":self.f.folio.name,"Room":self.f.res.room,"User Permission":"GRANT"}[dt]
        if dt in self.duplicates:return [name,name+"-OTHER"]
        return [name]

    def resolve(self,**kw):
        return self.m.resolve_scope(*self.args,**kw)

    def test_exact_scope_and_no_read_locks_in_preview(self):
        scope=self.resolve()
        self.assertEqual(scope.folio.name,self.f.folio.name)
        self.assertEqual(scope.context["business_date"],"2026-12-13")
        self.assertEqual(scope.context["user"],self.f.session.user)
        self.assertEqual(self.locks,[])

    def test_one_exact_room_lookup_no_contact_or_name(self):
        result=self.m.lookup_exact_room(self.args[0],self.args[1],"302",self.args[-1])
        self.assertEqual(result["reservation"],self.f.res.name)
        self.assertEqual(result["room"],self.f.res.room)
        self.assertEqual(set(result),{"room","room_number","reservation","folio","business_date"})
        self.duplicates={"Room"}
        with self.assertRaises(ScopeError):
            self.m.lookup_exact_room(self.args[0],self.args[1],"302",self.args[-1])
        self.duplicates=set();self.properties=None;self.reads.clear()
        with self.assertRaises(ScopeError):
            self.m.lookup_exact_room(self.args[0],self.args[1],"302",self.args[-1])
        self.assertNotIn("Room",self.reads)
    def test_post_locks_exact_property_company_profile_shift_stay_and_folio(self):
        self.resolve(lock=True)
        self.assertEqual(self.locks,[("Property",PROPERTY),("Company",COMPANY),
            ("POS Profile",self.f.profile.name),("POS Opening Shift","SHIFT"),
            ("Reservation",self.f.res.name),("Folio",self.f.folio.name)])

    def test_disabled_config_and_cross_site_deny_before_database_reads(self):
        self.f.conf[CONFIG_KEY]["enabled"]=0
        with self.assertRaises(ScopeError):self.resolve()
        self.assertEqual(self.reads,[])
        self.f.conf[CONFIG_KEY]["enabled"]=1
        self.f.local.site="sarawatpark-official.nvi.frappe.cloud"
        with self.assertRaises(ScopeError):self.resolve()
        self.assertEqual(self.reads,[])

    def test_user_and_property_permissions_fail_before_guest_access(self):
        for properties in [None,set(),{"Wrong"},{PROPERTY,"Wrong"}]:
            self.properties=properties
            self.reads.clear()
            with self.assertRaises(ScopeError):self.resolve()
            self.assertNotIn("Guest",self.reads)
        self.properties={PROPERTY};self.duplicates={"User Permission"}
        with self.assertRaises(ScopeError):self.resolve()
        self.duplicates=set();self.enabled=0
        with self.assertRaises(ScopeError):self.resolve()
        self.assertNotIn("Guest",self.reads)

    def test_existing_native_profile_permission_remains_mandatory(self):
        self.profile_allowed=False
        with self.assertRaises(Denied): self.resolve()
        self.assertNotIn("Guest",self.reads)

    def test_multiple_settings_shifts_stays_or_folios_fail_closed(self):
        for dt in ["POS Next Settings","POS Opening Shift","Reservation","Folio"]:
            self.duplicates={dt}
            with self.subTest(dt=dt),self.assertRaises(ScopeError):self.resolve()

    def test_mismatch_shift_mapping_warehouse_and_price(self):
        for row,key,value in [(self.shift,"user","OTHER"),(self.shift,"status","Closed"),
             (self.shift,"docstatus",0),(self.shift,"company","OTHER"),
             (self.warehouse,"company","OTHER"),(self.warehouse,"disabled",1),
             (self.price_list,"currency","USD"),(self.price_list,"enabled",0)]:
            old=row[key];row[key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ScopeError):self.resolve()
            row[key]=old
        self.center="SP-04"
        with self.assertRaises(ScopeError):self.resolve()

    def test_wrong_actual_room_folio_guest_and_business_date(self):
        for row,key,value in [(self.f.res,"room","OTHER"),(self.f.res,"status","Checked Out"),
            (self.f.res,"room_charges_allowed",0),(self.f.folio,"guest","OTHER"),
            (self.f.folio,"status","Closed"),(self.f.folio,"property","OTHER"),
            (self.f.guest,"email","real@example.com"),(self.binding,"company","OTHER")]:
            old=row.get(key);row[key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ScopeError):self.resolve()
            row[key]=old
        self.room_property="OTHER"
        with self.assertRaises(ScopeError):self.resolve()
        self.room_property=PROPERTY;self.business_date=None
        with self.assertRaises(ScopeError):self.resolve()

    def test_disabled_native_routes_and_cutover(self):
        for field in ["notifications","gl","cutover"]:
            setattr(self,field,True)
            with self.subTest(field=field),self.assertRaises(ScopeError):self.resolve()
            setattr(self,field,False)
        self.f.conf["kamra_finance_draft_api_enabled"]=1
        with self.assertRaises(ScopeError):self.resolve()

if __name__=="__main__":unittest.main()
