import unittest
from types import SimpleNamespace

from kamra.sarawat_daily import _compare, _split_closings


class ClosingReport(unittest.TestCase):
	def row(self, kind, net, confirmed=False):
		return SimpleNamespace(voucher_type=kind, voucher_no="V1", account="A",
			posting_date="2026-12-31", net=net, closing="V1" if confirmed else None)

	def test_closing_is_separate(self):
		ops, closed = _split_closings([self.row("Sales Invoice", 100),
			self.row("Period Closing Voucher", -600, True)])
		self.assertEqual(_compare(100, sum(r.net for r in ops), True)["state"], "equal")
		self.assertEqual(closed, [dict(voucher="V1", account="A", day="2026-12-31", net=-600)])

	def test_adjustment_still_counts(self):
		ops, closed = _split_closings([self.row("Journal Entry", -5),
			self.row("Period Closing Voucher", 90, True)])
		self.assertEqual(_compare(0, sum(r.net for r in ops), True)["delta"], -5)
		self.assertEqual(closed[0]["net"], 90)
		self.assertEqual(_compare(100, 100, True, 1)["state"], "review")

	def test_unconfirmed_stays_visible(self):
		row = self.row("Period Closing Voucher", -20)
		self.assertEqual(_split_closings([row]), ([row], []))
		self.assertEqual(_split_closings([]), ([], []))
