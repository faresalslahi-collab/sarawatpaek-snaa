import copy
import unittest
from kamra.sarawat_posnext_room_release_policy import (
    FINAL, OFFICIAL, COMPANY, PROPERTY, ScopeError, authorize, validate_profile, validate_stay,
)

class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.user="posnext-room@example.com"
        self.profile="POSNEXT-TEST-SHISHA"
        self.ticket="POSNEXT-ROOM-ABC123456"
        self.config=dict(enabled=1,site=FINAL,mode="synthetic",property=PROPERTY,company=COMPANY,
              profiles={self.profile:dict(users=[self.user], income_code="4115-01", center_code="SP-04",
                     warehouse="Shisha - S",price_list="Shisha",item_groups=["Shisha services"],
                     test_reservations=["RES-TEST"])})
        self.p=dict(name=self.profile,company=COMPANY,currency="YER",warehouse="Shisha - S",
                    price_list="Shisha",item_groups=["Shisha services"],income_code="4115-01",center_code="SP-04",
                    enabled=True,user_assigned=True,shift_count=1,shift_user=self.user,shift_profile=self.profile,
                    shift_company=COMPANY,shift_open=True)
        self.stay=dict(reservation="RES-TEST",property=PROPERTY,room="307",room_property=PROPERTY,
                       status="Checked In",charges_allowed=True,company_booking=None,group_booking=None,
                       cutover_excluded=False,open_guest_folios=1,guest="G-TEST",folio="F-TEST",
                       folio_property=PROPERTY,folio_reservation="RES-TEST",folio_guest="G-TEST",
                       folio_status="Open",folio_type="Guest",folio_bill_to=None,folio_group=None,
                       binding_company=COMPANY,binding_property=PROPERTY,binding_customer="Guest AR",
                       business_date="2026-12-13",synthetic=True)

    def scope(self):
        return authorize(self.config,FINAL,self.profile,self.user,self.ticket)

    def test_positive(self):
        self.assertIsNone(validate_profile(self.scope(),self.p))
        self.assertEqual(validate_stay(self.scope(),"RES-TEST","307",self.stay),"F-TEST")

    def test_reject_default_disabled_and_wrong_configuration(self):
        for cfg in [None, {}, dict(self.config,enabled=0), dict(self.config,enabled=True),
                    dict(self.config,site=OFFICIAL), dict(self.config,mode="live"),
                    dict(self.config,company="Wrong"),dict(self.config,property="Wrong")]:
            with self.subTest(cfg=cfg), self.assertRaises(ScopeError):
                authorize(cfg,FINAL,self.profile,self.user,self.ticket)

    def test_reject_operator_site_and_ticket_mismatch(self):
        for site,profile,user,ticket in [(OFFICIAL,self.profile,self.user,self.ticket),
                (FINAL,"Other",self.user,self.ticket),(FINAL,self.profile,"Administrator",self.ticket),
                (FINAL,self.profile,"Guest",self.ticket),(FINAL,self.profile,"other@example.com",self.ticket),
                (FINAL,self.profile,self.user,"POSNEXT-FINAL-ROOM-ABC123456")]:
            with self.subTest(user=user), self.assertRaises(ScopeError):
                authorize(self.config,site,profile,user,ticket)

    def test_duplicate_outlet_and_malformed_profile_denied(self):
        cfg=copy.deepcopy(self.config)
        cfg["profiles"]["Duplicate"]=copy.deepcopy(cfg["profiles"][self.profile])
        with self.assertRaises(ScopeError):
            authorize(cfg,FINAL,self.profile,self.user,self.ticket)
        for key,value in [("users",["Administrator"]),("center_code","SP-05"),("warehouse",""),("item_groups",[]),
                          ("test_reservations",[]),("users",["someone@hotel.example"])]:
            cfg=copy.deepcopy(self.config);cfg["profiles"][self.profile][key]=value
            with self.subTest(key=key),self.assertRaises(ScopeError):
                authorize(cfg,FINAL,self.profile,self.user,self.ticket)

    def test_live_requires_explicit_exact_live_config(self):
        cfg=copy.deepcopy(self.config)
        cfg["site"]=OFFICIAL;cfg["mode"]="live"
        with self.assertRaises(ScopeError):
            authorize(cfg,OFFICIAL,self.profile,self.user,self.ticket)
        p=cfg["profiles"].pop(self.profile);p["users"]=["operator@example.org"];p["test_reservations"]=[]
        cfg["profiles"]["Sarawat Shisha"]=p
        scope=authorize(cfg,OFFICIAL,"Sarawat Shisha","operator@example.org",self.ticket)
        self.assertEqual(scope.mode,"live")
        with self.assertRaises(ScopeError):
            validate_stay(scope,"RES-TEST","307",self.stay)

    def test_profile_guard(self):
        for key,value in [("name","wrong"),("company","other"),("currency","USD"),("warehouse","wrong"),
                          ("item_groups",["Hotel supplies"]),("price_list","other"),("income_code","4117-01"),
                          ("center_code","SP-07"),("enabled",False),("user_assigned",False),("shift_count",2),
                          ("shift_user","other"),("shift_profile","other"),("shift_company","other"),("shift_open",False)]:
            with self.subTest(key=key), self.assertRaises(ScopeError):
                validate_profile(self.scope(),dict(self.p,**{key:value}))

    def test_stay_guard(self):
        for key,value in [("status","Checked Out"),("room","308"),("room_property","Other"),("charges_allowed",False),
                          ("company_booking","COMP"),("group_booking","GROUP"),("cutover_excluded",True),
                          ("open_guest_folios",2),("guest",""),("folio_guest","Other"),
                          ("folio_property","Other"),("folio_reservation","Other"),("folio_status","Closed"),
                          ("folio_type","Company"),("folio_bill_to","Other"),("folio_group","Other"),
                          ("binding_company","other"),("binding_property","other"),("binding_customer",""),
                          ("business_date","2027-13-01"),("synthetic",False)]:
            with self.subTest(key=key),self.assertRaises(ScopeError):
                validate_stay(self.scope(),"RES-TEST","307",dict(self.stay,**{key:value}))
        with self.assertRaises(ScopeError):
            validate_stay(self.scope(),"RES-OTHER","307",dict(self.stay,reservation="RES-OTHER",folio_reservation="RES-OTHER"))

if __name__=="__main__":unittest.main()
