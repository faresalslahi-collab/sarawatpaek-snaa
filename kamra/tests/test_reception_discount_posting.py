"""The agreed room price is net on the guest bill; the concession is reported once."""

from unittest.mock import patch

import frappe

from kamra import api, folio, reports
from kamra.tests.audit_fixtures import (
	PROP_A, TODAY, AuditTestCase, d, guest_folio, make_property, make_reservation, make_room, make_room_type,
)


class ReceptionDiscountPostingTests(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger")
		make_property(PROP_A, business_date=TODAY, currency="YER", country="Yemen")
		room_type = make_room_type(PROP_A, "DBL", base_price=15000)
		self.stay = make_reservation(PROP_A, room_type, TODAY, d(2), status="Checked In",
		                             room=make_room(PROP_A, room_type, "101"))
		self.bill = guest_folio(self.stay.name)
		# The booking tests cover the tariff calculation. Freeze this valid net rate
		# and concession to exercise posting independently of the logged-in role.
		first = folio.locked_night(self.stay, TODAY)
		first.rate, first.reception_discount_amount = 12000, 3000

	def day(self):
		return reports._day_stats(PROP_A, TODAY, 1)

	def test_posted_night_carries_discount_through_split_transfer_and_void(self):
		self.assertEqual(self.day()["reception_discounts"], 0)
		self.assertTrue(folio.post_room_night(self.stay, TODAY))
		self.assertFalse(folio.post_room_night(self.stay, TODAY))
		self.assertEqual(self.day()["room_revenue"], 12000)
		self.assertEqual(self.day()["total_revenue"], 12000)
		self.assertEqual(self.day()["reception_discounts"], 3000)

		original = frappe.get_doc("Folio", self.bill).charges[0]
		other = folio.split_folio(self.stay.name)
		folio.split_charge(self.bill, original.name, other, percent=25)
		part = frappe.get_doc("Folio", other).charges[0]
		self.assertEqual(part.reception_discount_amount, 750)
		folio.transfer_charge(other, part.name, self.bill)
		self.assertEqual(self.day()["reception_discounts"], 3000)
		moved = frappe.get_doc("Folio", self.bill).charges[-1]
		self.assertEqual(moved.reception_discount_amount, 750)
		self.assertEqual(self.day()["room_revenue"], 12000)
		# Yesterday stays closed; the reversal dates the returned concession today.
		frappe.db.set_value("Property", PROP_A, "business_date", d(1))
		frappe.clear_document_cache("Property", PROP_A)
		folio.void_charge(self.bill, moved.name, reason="Incorrect allocation")
		self.assertEqual(self.day()["reception_discounts"], 3000)
		reversed_day = reports._day_stats(PROP_A, d(1), 1)
		self.assertEqual(reversed_day["reception_discounts"], -750)
		self.assertEqual(reversed_day["total_revenue"], -3000)
		self.assertEqual(reports._sum_days([self.day(), reversed_day], 1)["reception_discounts"], 2250)

	def test_rate_correction_changes_the_displayed_concession_without_posting_it_twice(self):
		folio.post_room_night(self.stay, TODAY)
		folio.post_rate_lines(self.stay, [
			{"folio": self.bill, "night": TODAY, "amount": -12000, "gst_rate": 0,
			 "description": "Reverse original rate", "reception_discount_amount": -3000},
			{"folio": self.bill, "night": TODAY, "amount": 11250, "gst_rate": 0,
			 "description": "Corrected net rate", "reception_discount_amount": 3750},
		])
		self.assertEqual(self.day()["room_revenue"], 11250)
		self.assertEqual(self.day()["total_revenue"], 11250)
		self.assertEqual(self.day()["reception_discounts"], 3750)

	def test_controlled_room_discounts_and_billing_adjustments(self):
		folio.post_room_night(self.stay, TODAY)
		with patch("kamra.sarawat_folio_discount.is_scoped_receptionist", return_value=True), \
		     patch("kamra.sarawat_folio_discount.is_eligible_room", return_value=True):
			self.assertTrue(api.folio_invoice(self.bill)["booking_discount_only"])
			with self.assertRaises(frappe.PermissionError):
				api.post_discount(self.bill, kind="Percent", value=30, preview=1)
			with self.assertRaises(frappe.PermissionError):
				api.post_discount(self.bill, kind="Amount", value=500, reason="Another reduction")
			with self.assertRaises(frappe.PermissionError):
				api.add_folio_charge(self.bill, "Room", "Room rate", 50)
			row = frappe.get_doc("Folio", self.bill).charges[0]
			with self.assertRaises(frappe.PermissionError):
				folio.void_charge(self.bill, row.name, "Please review")
			out = api.post_allowance(self.bill, 500, reason="Service issue")
			self.assertTrue(out["pending"])
			self.assertEqual(frappe.db.get_value("Allowance Request", out["request"], "status"), "Pending")
			self.assertEqual(self.day()["room_revenue"], 12000)
			self.assertEqual(self.day()["allowances"], 0)
			api.add_folio_charge(self.bill, "Misc", "Laundry bag", 100)
			self.assertEqual(self.day()["other_revenue"], 100)
