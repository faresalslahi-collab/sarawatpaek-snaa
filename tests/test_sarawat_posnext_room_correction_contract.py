import unittest
from kamra.sarawat_posnext_room_correction_contract import return_plan
from kamra.sarawat_posnext_room_release_policy import ScopeError

class PlanTest(unittest.TestCase):
    def setUp(self):
        self.lines=[dict(line="A",item_code="GROC",uom="Pack",qty="2",rate="100",amount="200",stock=True,
                         conversion_factor="12",warehouse="WH"),
                    dict(line="B",item_code="SERVICE",uom="Nos",qty="2",rate="50",amount="100",stock=False,
                         conversion_factor="1",warehouse=None)]
    def plan(self,req,prior=(),unpaid="300",receipts=()):
        return return_plan(self.lines,req,list(prior),unpaid,list(receipts))
    def test_unpaid_partial_stock_and_service(self):
        p=self.plan([dict(line="A",qty=1),dict(line="B",qty=1)])
        self.assertEqual(p["total"],"150.00");self.assertEqual(p["unpaid_offset"],"150.00")
        self.assertEqual(p["refund"],"0.00");self.assertEqual(p["stock"],[dict(item_code="GROC",warehouse="WH",qty="12")])
    def test_paid_partial_allocations_original_accounts_only(self):
        receipts=[dict(receipt="P1",account="Till",mode="Cash",remaining=70),
                  dict(receipt="P2",account="Bank",mode="Bank Transfer",remaining=230)]
        p=self.plan([dict(line="A",qty=1),dict(line="B",qty=1)],unpaid=0,receipts=receipts)
        self.assertEqual(p["refund"],"150.00")
        self.assertEqual(p["refunds"],[dict(receipt="P1",account="Till",mode="Cash",amount="70.00"),
                                      dict(receipt="P2",account="Bank",mode="Bank Transfer",amount="80.00")])
    def test_partial_paid_offsets_before_refund(self):
        p=self.plan([dict(line="A",qty=2)],unpaid=125,
                    receipts=[dict(receipt="P",account="Till",mode="Cash",remaining=175)])
        self.assertEqual(p["unpaid_offset"],"125.00");self.assertEqual(p["refund"],"75.00")
    def test_prior_return_limits_and_refund_remaining(self):
        p=self.plan([dict(line="A",qty=1)],prior=[dict(line="A",qty=1)],unpaid=200)
        self.assertEqual(p["remaining_invoice"],"100.00")
        with self.assertRaises(ScopeError):self.plan([dict(line="A",qty=2)],prior=[dict(line="A",qty=1)],unpaid=200)
    def test_reject_client_rate_tax_account_and_duplicate_line(self):
        for field in ("rate","account","tax","amount"):
            with self.subTest(field=field),self.assertRaises(ScopeError):
                self.plan([dict(line="A",qty=1,**{field:1})])
        with self.assertRaises(ScopeError):self.plan([dict(line="A",qty=1)]*2)
    def test_reject_inconsistent_prior_or_receipts(self):
        for receipts in [[],[dict(receipt="A",account="T",mode="Cash",remaining=301)],
                         [dict(receipt="A",account="T",mode="Cash",remaining=150)]*2]:
            with self.assertRaises(ScopeError):self.plan([dict(line="A",qty=1)],unpaid=0,receipts=receipts)
        with self.assertRaises(ScopeError):self.plan([dict(line="A",qty=1)],prior=[dict(line="B",qty=3)])
    def test_fractional_qty_with_exact_amount(self):
        p=self.plan([dict(line="A",qty="0.5")])
        self.assertEqual(p["total"],"50.00");self.assertEqual(p["stock"][0]["qty"],"6")
        self.lines[1].update(rate="50.01",amount="100.02")
        with self.assertRaises(ValueError):self.plan([dict(line="B",qty="0.001")],unpaid="300.02")
    def test_full_cancel_matches_original_total(self):
        p=self.plan([dict(line="A",qty=2),dict(line="B",qty=2)])
        self.assertEqual(p["total"],"300.00");self.assertEqual(p["remaining_invoice"],"0.00")
