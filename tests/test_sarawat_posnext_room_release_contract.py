import unittest
from kamra.sarawat_posnext_room_contract import quote_release_cart, quote_cart
from kamra.sarawat_posnext_room_release_policy import authorize, COMPANY, PROPERTY, FINAL, OFFICIAL
from test_sarawat_posnext_room_contract import ROWS, resolver

class ReleaseCartTest(unittest.TestCase):
    def setUp(self):
        self.user="posnext-test@example.com";self.profile="POSNEXT-TEST-GROCERY"
        self.config=dict(enabled=1,site=FINAL,mode="synthetic",property=PROPERTY,company=COMPANY,
           profiles={self.profile:dict(users=[self.user],income_code="4116-01",center_code="SP-05",
             warehouse="Grocery WH",price_list="Grocery Price",item_groups=["Grocery"],test_reservations=["RES-TEST"])})
        self.ctx=dict(site=FINAL,property=PROPERTY,company=COMPANY,user=self.user,profile=self.profile,
             shift="SHIFT",reservation="RES-TEST",folio="FOLIO-TEST",business_date="2026-12-13",
             ticket="POSNEXT-ROOM-ABCDE12345")
        self.scope=authorize(self.config,FINAL,self.profile,self.user,self.ctx["ticket"])

    def test_canonical_release_quote(self):
        q=quote_release_cart(ROWS,resolver,self.scope,self.ctx)
        self.assertEqual(q["amount"],"350.00")
        self.assertEqual(q["stock"],[dict(item_code="test-stock",warehouse="Grocery WH",qty="12")])
        self.assertEqual(q["fingerprint"],quote_release_cart(list(reversed(ROWS)),resolver,self.scope,self.ctx)["fingerprint"])

    def test_previous_final_route_still_rejects_release_ticket(self):
        with self.assertRaises(ValueError):quote_cart(ROWS,resolver,"4116-01","SP-05","WH",self.ctx)

    def test_release_scope_mismatch(self):
        for key,value in [("site",OFFICIAL),("property","OTHER"),("company","OTHER"),("user","OTHER"),
                          ("profile","OTHER"),("reservation","OTHER"),("ticket","POSNEXT-FINAL-ROOM-ABCDE12345")]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                quote_release_cart(ROWS,resolver,self.scope,dict(self.ctx,**{key:value}))
        with self.assertRaises(ValueError):quote_release_cart(ROWS,resolver,None,self.ctx)

    def test_no_client_price_or_account_or_wrong_uom(self):
        for field in ["rate","tax","warehouse","amount","income_account"]:
            with self.assertRaises(ValueError):quote_release_cart([dict(ROWS[0],**{field:999})],resolver,self.scope,self.ctx)

    def test_price_date_change_changes_fingerprint(self):
        q=quote_release_cart(ROWS,resolver,self.scope,self.ctx)
        self.assertNotEqual(q["fingerprint"],quote_release_cart(ROWS,resolver,self.scope,
                            dict(self.ctx,business_date="2026-12-14"))["fingerprint"])
        self.assertNotEqual(q["fingerprint"],quote_release_cart(ROWS,lambda c,u:dict(resolver(c,u),rate=42),
                            self.scope,self.ctx)["fingerprint"])

if __name__=="__main__":unittest.main()
