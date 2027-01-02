import unittest
from kamra.sarawat_posnext_room_contract import quote_cart, clean_request

CTX = dict(site='sarawatpark-final.frappe.cloud', property='Hotel', company='sarawatpark', user='cashier',
           profile='Grocery', shift='SHIFT', reservation='RES-SYNTHETIC', folio='FOLIO-SYNTHETIC',
           business_date='2027-01-02', ticket='POSNEXT-FINAL-ROOM-GROCERY-20270102-01')
ROWS = [dict(item_code='test-stock', uom='pack', qty='1'), dict(item_code='test-service', uom='each', qty=2)]


def resolver(code, uom):
    return dict(rate='150' if code=='test-stock' else '100', conversion_factor=12 if code=='test-stock' else 1,
                stock=code=='test-stock', stock_uom='each')


class TestRoomContract(unittest.TestCase):
    def quote(self, rows=ROWS, resolve=resolver, acc='4116-01', cc='SP-05', wh='Test Warehouse', ctx=CTX):
        return quote_cart(rows, resolve, acc, cc, wh, ctx)

    def test_mixed_cart(self):
        r=self.quote(); self.assertEqual(r['amount'],'350.00'); self.assertEqual(r['stock'],[dict(item_code='test-stock',warehouse='Test Warehouse',qty='12')]); self.assertEqual(r['transaction_code'],'2000')

    def test_order_independent_and_qty_normalization(self):
        self.assertEqual(self.quote()['fingerprint'],self.quote(list(reversed(ROWS)))['fingerprint'])
        self.assertEqual(self.quote()['fingerprint'],self.quote([dict(ROWS[0],qty='1.000'),ROWS[1]])['fingerprint'])

    def test_identity_binding(self):
        original=self.quote()['fingerprint']
        for key in ('user','shift','profile','reservation','folio','business_date'):
            self.assertNotEqual(original,self.quote(ctx=dict(CTX,**{key:'different'}))['fingerprint'])
        self.assertNotEqual(original,self.quote(wh='Other Warehouse')['fingerprint'])

    def test_price_change(self):
        self.assertNotEqual(self.quote()['fingerprint'],self.quote(resolve=lambda c,u:dict(resolver(c,u),rate=42))['fingerprint'])

    def test_no_stock_shisha_or_laundry(self):
        for account,center in [('4115-01','SP-04'),('4117-01','SP-07')]:
            with self.assertRaises(ValueError): self.quote(acc=account,cc=center)
            r=self.quote([ROWS[1]],acc=account,cc=center); self.assertEqual(r['stock'],[]); self.assertEqual(r['amount'],'200.00')

    def test_cross_outlet_center(self):
        with self.assertRaises(ValueError): self.quote(cc='SP-04')

    def test_wrong_site_or_ticket(self):
        for ctx in (dict(CTX,site='sarawatpark-official.nvi.frappe.cloud'),dict(CTX,ticket='arbitrary')):
            with self.assertRaises(ValueError): self.quote(ctx=ctx)

    def test_client_cannot_submit_rate_or_warehouse(self):
        for k in ('rate','warehouse','account','discount','tax','payment'):
            with self.assertRaises(ValueError): self.quote([dict(ROWS[0],**{k:0})])

    def test_quantity_guard(self):
        for qty in ('-1','0','NaN','Infinity','1.00001','1001',True):
            with self.assertRaises(ValueError): clean_request([dict(ROWS[0],qty=qty)])
        with self.assertRaises(ValueError): clean_request([ROWS[0],ROWS[0]])

    def test_invalid_price_or_conversion(self):
        for x in (dict(rate='0'),dict(rate='1.001'),dict(conversion_factor=0),dict(conversion_factor='NaN')):
            with self.assertRaises(ValueError): self.quote(resolve=lambda c,u:dict(resolver(c,u),**x))
        with self.assertRaises(ValueError): self.quote(wh=None)

    def test_no_silent_rounding(self):
        with self.assertRaises(ValueError): self.quote([dict(ROWS[1],qty='0.001')],resolve=lambda c,u:dict(resolver(c,u),rate='0.01'))

    def test_bound(self):
        with self.assertRaises(ValueError): self.quote([dict(ROWS[1],qty=1000)],resolve=lambda c,u:dict(resolver(c,u),rate=1001))
