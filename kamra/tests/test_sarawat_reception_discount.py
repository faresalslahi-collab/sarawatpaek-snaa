"""The Sarawat front desk quotes and books each eligible room at its approved nightly price."""

import unittest
from decimal import Decimal
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from kamra import api, folio, sarawat_reception_discount as policy
from kamra.tests.audit_fixtures import AuditTestCase, ensure_user, make_property, make_room, make_room_type


class ReceptionDiscountAmountTest(unittest.TestCase):
	def setUp(self):
		# These arithmetic tests also run without an initialized site.
		def reject(message, exc=frappe.ValidationError, **kwargs):
			raise exc(message)

		throw = patch.object(frappe, "throw", side_effect=reject)
		throw.start()
		self.addCleanup(throw.stop)

	def test_nightly_ranges_and_intermediate_amounts(self):
		for price, minimum, middle, maximum in (
			(40_000, 5000, 6000, 10_000),
			(20_000, 2500, 4000, 5000),
			(15_000, 1875, 3000, 3750),
		):
			for amount in (0, minimum, middle, maximum):
				with self.subTest(tariff=price, amount=amount):
					self.assertEqual(policy.validate_discount_amount(amount, price), Decimal(amount))
			for amount in (1, minimum - 1, maximum + 1):
				with self.subTest(tariff=price, amount=amount), self.assertRaises(frappe.ValidationError):
					policy.validate_discount_amount(amount, price)

	def test_double_discount_cap_is_scoped_to_the_approved_tariff(self):
		self.assertEqual(policy.validate_discount_amount(5000, 15000, "DBL"), Decimal(5000))
		for amount, tariff, code in ((5001, 15000, "DBL"), (5000, 15000, "TWN"), (4001, 16000, "DBL")):
			with self.subTest(amount=amount, tariff=tariff, code=code), self.assertRaises(frappe.ValidationError):
				policy.validate_discount_amount(amount, tariff, code)

	def test_official_twin_cap(self):
		with patch.object(policy, "OFFICIAL", getattr(frappe.local, "site", None)):
			self.assertEqual(policy.validate_discount_amount(5000, 15000, "TWN"), 5000)
			for amount, tariff in ((5001, 15000), (5000, 16000)):
				with self.assertRaises(frappe.ValidationError):
					policy.validate_discount_amount(amount, tariff, "TWN")

	def test_malformed_values_cannot_become_discounts(self):
		for amount in (-1, "free", "NaN", "Infinity", "5000.25"):
			with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
				policy.validate_discount_amount(amount, 40_000)


class ReceptionDiscountBookingTest(AuditTestCase):
	# Use new, synthetic configurations only. The actual Sarawat property and
	# its rates are never created, edited or booked by this test suite.
	property_name = "TEST Reception Discount"
	properties = (property_name,)

	def setUp(self):
		super().setUp()
		self._stack.enter_context(patch.object(policy, "PROPERTY", self.property_name))
		self._stack.enter_context(patch.object(policy, "UAT_SITE", frappe.local.site))
		make_property(self.property_name, country="Yemen", currency="YER", rates_include_tax=1)
		self.types = {}
		self.rooms = {}
		for code, price in (("LSUT", 40_000), ("DLUX", 20_000), ("DBL", 15_000),
		                    ("MSUT", 30_000), ("TWN", 15_000), ("TRP", 26_000),
		                    ("VMJ", 40_000), ("PMJ", 15_000)):
			room_type = make_room_type(self.property_name, code=code, base_price=price)
			self.types[code] = room_type
			self.rooms[code] = make_room(self.property_name, room_type, code + "-101")
		self.ci = str(add_days(nowdate(), 10))
		self.co = str(add_days(nowdate(), 12))
		self.reception = ensure_user("reception-discounts@example.invalid", ["Front Desk"])
		frappe.set_user(self.reception)  # nosemgrep: frappe-setuser -- isolated reception test persona

	def stay(self, code="LSUT", **kwargs):
		return {"property": self.property_name, "room_type": self.types[code],
		        "check_in_date": self.ci, "check_out_date": self.co, **kwargs}

	def test_twin_existing_price(self):
		out = api.create_booking(**self.stay("TWN", reception_discount_amount=3750), guest_name="UT Existing Twin")
		with patch.object(policy, "OFFICIAL", frappe.local.site):
			stay = frappe.get_doc("Reservation", out["reservation"])
			stay.reception_discount_amount = 5000
			with self.assertRaises(frappe.PermissionError):
				stay.save()
			stay.reload()
			self.assertEqual(stay.amount_after_tax, 22500)

	def test_new_twin(self):
		with patch.object(policy, "OFFICIAL", frappe.local.site):
			options = api.booking_options(self.property_name)["receptionist_discount_policy"]
			self.assertEqual(options["max_amounts"][self.types["TWN"]], 5000)
			stay = self.stay("TWN", reception_discount_amount=5000)
			self.assertEqual(api.get_quote(**stay)["amount_after_tax"], 20000)
			out = api.create_booking(**stay, guest_name="UT Twin New")
			self.assertEqual(frappe.get_doc("Reservation", out["reservation"]).amount_after_tax, 20000)

	def test_double_quote_and_booking_at_ten_thousand_per_night(self):
		stay = self.stay("DBL", reception_discount_amount=5000)
		self.assertEqual(api.get_quote(**stay)["amount_after_tax"], 20000)
		out = api.create_booking(**stay, guest_name="UT Double Discount Cap")
		self.assertEqual(frappe.get_doc("Reservation", out["reservation"]).amount_after_tax, 20000)

	def test_options_include_only_eligible_room_tariffs_for_front_desk(self):
		options = api.booking_options(self.property_name)
		allowed = options["receptionist_discount_policy"]
		self.assertEqual(set(options["hotel_room_type_defaults"]), set(allowed["tariffs"]))
		self.assertEqual(allowed["tariffs"], {self.types["LSUT"]: 40_000,
		                                     self.types["DLUX"]: 20_000,
		                                     self.types["DBL"]: 15_000,
		                                     self.types["MSUT"]: 30_000,
		                                     self.types["TWN"]: 15_000,
		                                     self.types["TRP"]: 26_000})
		self.assertEqual((allowed["min_percent"], allowed["max_percent"]), (12.5, 25))
		self.assertEqual(allowed["max_amounts"], {self.types["DBL"]: 5000})
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated reception test persona
		admin_options = api.booking_options(self.property_name)
		self.assertIsNone(admin_options["receptionist_discount_policy"])
		self.assertEqual(admin_options["hotel_room_type_defaults"], options["hotel_room_type_defaults"])

	def test_quote_and_booking_lock_the_same_discount_across_nights(self):
		request = self.stay("DLUX", reception_discount_amount=3000)
		quote = api.get_quote(**request)
		self.assertEqual(quote["amount_after_tax"], 34_000)
		self.assertEqual(quote["reception_discount"]["total"], 6000)
		out = api.create_booking(**request, guest_name="UT Discount Guest")
		stay = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(float(stay.amount_after_tax), quote["amount_after_tax"])
		self.assertEqual(float(stay.reception_tariff), 20_000)
		self.assertEqual(float(stay.reception_discount_amount), 3000)
		# An ordinary second save must not deduct the same amount a second time.
		stay.save()
		stay.reload()
		self.assertEqual(float(stay.amount_after_tax), 34_000)

	def test_zero_discount_remains_available(self):
		full = api.get_quote(**self.stay("DBL", reception_discount_amount=0))
		default = api.get_quote(**self.stay("DBL"))
		self.assertEqual(full["amount_after_tax"], 30_000)
		self.assertEqual(default["amount_after_tax"], full["amount_after_tax"])

	def test_invalid_booking_is_refused_before_a_reservation_is_created(self):
		before = frappe.db.count("Reservation", {"property": self.property_name})
		for amount in (4999, 10_001):
			with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
				api.create_booking(**self.stay(reception_discount_amount=amount), guest_name="UT Rejected Discount")
		self.assertEqual(frappe.db.count("Reservation", {"property": self.property_name}), before)

	def test_ineligible_type_and_day_use(self):
		for code, amount in (("VMJ", 5000), ("PMJ", 1875)):
			with self.subTest(code=code), self.assertRaises(frappe.PermissionError):
				api.get_quote(**self.stay(code, reception_discount_amount=amount))
		day_use = self.stay(check_out_date=self.ci, check_in_time="10:00", check_out_time="16:00")
		full = api.get_quote(**day_use)
		self.assertEqual(api.get_quote(**day_use, reception_discount_amount=0)["amount_after_tax"],
		                 full["amount_after_tax"])
		with self.assertRaises(frappe.PermissionError):
			api.get_quote(**day_use, reception_discount_amount=5000)

	def test_walk_in_uses_the_same_limits_and_saved_rate(self):
		request = {"property": self.property_name, "room_type": self.types["LSUT"],
		           "room": self.rooms["LSUT"], "check_out_date": str(add_days(nowdate(), 1)),
		           "guest_name": "UT Walk-in Discount"}
		with self.assertRaises(frappe.ValidationError):
			api.walk_in(**request, reception_discount_amount=10_001)
		out = api.walk_in(**request, reception_discount_amount=10_000)
		self.assertEqual(float(out["amount_after_tax"]), 30_000)
		stay = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(stay.status, "Checked In")
		self.assertEqual(float(stay.reception_discount_amount), 10_000)
		# Converting an in-house stay would also change the night already in service.
		with self.assertRaises(frappe.ValidationError):
			api.amend_stay_preview(stay.name, nowdate(), nowdate())

	def test_all_verified_majlis_codes_are_explicit_and_never_default_hotel_rooms(self):
		for code in ("PMJ-A", "PMJ-B", "PMJ-C", "VMJ-A", "VMJ-B", "VMJ-C", "VMJ-G"):
			room_type = make_room_type(self.property_name, code=code, base_price=20_000)
			opts = api.booking_options(self.property_name)
			self.assertIn(room_type, opts["daily_majlis_type_names"])
			self.assertIn(room_type, opts["receptionist_discount_policy"]["daily_majlis"])
			self.assertNotIn(room_type, opts["hotel_room_type_defaults"])
			self.assertEqual(opts["receptionist_discount_policy"]["tariffs"][room_type], 20_000)
		for code in ("PMJ-Z", "705", "808", "EVENT-HALL"):
			room_type = make_room_type(self.property_name, code=code, base_price=20_000)
			opts = api.booking_options(self.property_name)
			self.assertNotIn(room_type, opts["receptionist_discount_policy"]["tariffs"])
			with self.assertRaises(frappe.PermissionError):
				api.get_quote(**self.stay(room_type=room_type, reception_discount_amount=3000))

	def test_confirmed_same_day_private_majlis_uses_same_quote_and_no_second_discount(self):
		room_type = make_room_type(self.property_name, code="VMJ-B", base_price=20_000)
		make_room(self.property_name, room_type, "VMJ-B-101")
		request = self.stay(room_type=room_type, check_out_date=self.ci, check_in_time="12:00",
		                    check_out_time="16:00", reception_discount_amount=3000)
		quote = api.get_quote(**request)
		self.assertEqual((quote["amount_after_tax"], quote["reception_discount"]["total"]), (17_000, 3000))
		out = api.create_booking(**request, guest_name="UT Same-day Majlis Unpaid")
		stay = frappe.get_doc("Reservation", out["reservation"])
		self.assertTrue(stay.is_day_use)
		self.assertEqual(float(stay.amount_after_tax), 17_000)
		stay.save()
		stay.reload()
		self.assertEqual(float(stay.amount_after_tax), 17_000)

	def test_same_day_private_majlis_walk_in_posts_discount_once_without_payment(self):
		today = nowdate()
		room_type = make_room_type(self.property_name, code="PMJ-A", base_price=10_000)
		room = make_room(self.property_name, room_type, "PMJ-A-101")
		request = {"property": self.property_name, "room_type": room_type, "check_out_date": today,
		           "check_in_time": "12:00", "check_out_time": "16:00"}
		quote = api.get_quote(**request, check_in_date=today, reception_discount_amount=2500)
		self.assertEqual((quote["amount_after_tax"], quote["reception_discount"]["total"]), (7500, 2500))
		with self.assertRaises(frappe.ValidationError):
			api.walk_in(**request, room=room, guest_name="UT Daily Majlis", reception_discount_amount=2501)
		out = api.walk_in(**request, room=room, guest_name="UT Daily Majlis Unpaid",
		                  reception_discount_amount=2500, payment_amount=0)
		stay = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(stay.status, "Checked In")
		self.assertEqual(float(stay.amount_after_tax), 7500)
		folio.post_remaining_nights(stay)
		self.assertEqual(folio.post_remaining_nights(stay), 0)
		bill = frappe.get_doc("Folio", out["folio"])
		self.assertFalse(bill.payments)
		charges = [row for row in bill.charges if row.charge_type == "Room"]
		self.assertEqual(len(charges), 1)
		charge = charges[0]
		self.assertAlmostEqual(float(charge.amount), quote["amount_before_tax"], places=5)
		self.assertEqual(float(charge.gst_rate), quote["tax_percent"])
		self.assertEqual(float(charge.reception_discount_amount), 2500)
		with self.assertRaises(frappe.PermissionError):
			api.post_discount(out["folio"], kind="Amount", value=100, reason="Do not stack this discount")

	def test_group_keeps_each_rooms_own_discount(self):
		rooms = [{"room_type": self.types["DBL"], "reception_discount_amount": 1875},
		         {"room_type": self.types["DLUX"], "reception_discount_amount": 5000}]
		result = api.create_group_booking(self.property_name, "UT Discount Group",
		                                  self.ci, self.co, rooms, "UT Group Discount")
		self.assertFalse(result["skipped"])
		amounts = frappe.get_all("Reservation", filters={"group_booking": result["group_booking"]},
		                        fields=["room_type", "amount_after_tax"])
		self.assertEqual({row.room_type: float(row.amount_after_tax) for row in amounts},
		                 {self.types["DBL"]: 26_250, self.types["DLUX"]: 30_000})

	def test_manual_night_price_and_discount_cannot_be_combined(self):
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
			api.get_quote(**self.stay(reception_discount_amount=5000,
			                          night_prices=[{"date": self.ci, "price": 30_000}]))

	def test_staff_cannot_change_locked_rate_using_the_reservation_form(self):
		out = api.create_booking(**self.stay(reception_discount_amount=5000), guest_name="UT Locked Rate")
		stay = frappe.get_doc("Reservation", out["reservation"])
		stay.amount_after_tax = 50_000
		with self.assertRaises(frappe.PermissionError):
			stay.save()
		stay.reload()
		self.assertEqual(float(stay.amount_after_tax), 70_000)

	def test_older_booking_can_be_edited_without_changing_its_confirmed_rate(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated reception test persona
		out = api.create_booking(**self.stay(), guest_name="UT Existing Rate",
		                         night_prices=[{"date": self.ci, "price": 30_000}])
		stay = frappe.get_doc("Reservation", out["reservation"])
		original = float(stay.amount_after_tax)
		self.assertFalse(stay.reception_tariff)
		frappe.set_user(self.reception)  # nosemgrep: frappe-setuser -- isolated reception test persona
		stay.special_requests = "Late arrival"
		stay.save()
		stay.reload()
		self.assertEqual(stay.special_requests, "Late arrival")
		self.assertEqual(float(stay.amount_after_tax), original)

	def test_checked_in_double_extension_keeps_invoiced_night_and_posts_only_added_nights(self):
		# Reproduce the final hotel's tax-free invoice, not the fresh site's 5% default.
		frappe.db.set_value("Property", self.property_name, {"gst_rate_low": 0, "gst_rate_high": 0})
		frappe.clear_document_cache("Property", self.property_name)
		today = nowdate()
		original_out = str(add_days(today, 1))
		new_out = str(add_days(today, 3))
		out = api.walk_in(property=self.property_name, room_type=self.types["DBL"],
		                  room=self.rooms["DBL"], check_out_date=original_out,
		                  guest_name="UT Extension Split Bill", reception_discount_amount=3750)
		name = out["reservation"]
		stay = frappe.get_doc("Reservation", name)
		with self.assertRaises(frappe.PermissionError):
			api.amend_stay_preview(name, today, new_out, extension_nightly_rate=10000)
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated test persona
		self.assertTrue(folio.post_room_night(stay, today))
		first = frappe.get_doc("Folio", out["folio"])
		first.append("payments", {"posting_date": today, "mode": "Cash", "amount": 11250,
		                          "payment_kind": "Advance"})
		folio.save_folios({first.name: first})
		invoice = folio.close_folio(first.name)
		first.reload()
		unchanged = [(c.name, c.amount) for c in first.charges]
		payments = [(p.name, p.amount) for p in first.payments]
		from kamra.checkout_preview import guest_totals, project
		# No split bill is needed to preview departure from a fully settled stay.
		self.assertEqual(guest_totals(project(stay), name).due, 0)
		successor = folio.split_folio(name, "Guest")
		self.assertNotEqual(successor, first.name)
		self.assertEqual(api.amend_stay_preview(name, today, new_out)["difference"], 22500)
		preview = api.amend_stay_preview(name, today, new_out, extension_nightly_rate=10000)
		self.assertEqual((preview["current_amount"], preview["difference"], preview["new_amount"]),
		                 (11250, 20000, 31250))
		with self.assertRaises(api.PriceConfirmationRequired):
			api.amend_stay(name, today, new_out, confirm_price=1, extension_nightly_rate=10000,
			               expected_total=33750)
		self.assertEqual(str(frappe.db.get_value("Reservation", name, "check_out_date")), original_out)
		saved = api.amend_stay(name, today, new_out, confirm_price=1, extension_nightly_rate=10000,
		                      expected_total=31250)
		self.assertEqual(float(saved["amount_after_tax"]), 31250)
		stay.reload()
		self.assertEqual([float(r.rate) for r in stay.night_rates], [11250, 10000, 10000])
		projected = guest_totals(project(stay), name)
		self.assertEqual((projected.total, projected.paid, projected.due), (31250, 11250, 20000))
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": successor}), 0)
		self.assertEqual(folio.post_remaining_nights(stay), 2)
		self.assertEqual(folio.post_remaining_nights(stay), 0)
		first.reload()
		self.assertEqual((first.status, first.invoice_number), ("Closed", invoice))
		self.assertEqual([(c.name, c.amount) for c in first.charges], unchanged)
		self.assertEqual([(p.name, p.amount) for p in first.payments], payments)
		new = frappe.get_doc("Folio", successor)
		self.assertFalse(new.payments)
		self.assertEqual([(str(c.posting_date), float(c.amount)) for c in new.charges],
		                 [(original_out, 10_000), (str(add_days(today, 2)), 10_000)])

	def test_extension_keeps_the_original_tariff_after_a_rate_card_update(self):
		out = api.create_booking(**self.stay("DBL", reception_discount_amount=1875), guest_name="UT Extension")
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated reception test persona
		frappe.db.set_value("Room Type", self.types["DBL"], "base_price", 20_000)
		frappe.clear_document_cache("Room Type", self.types["DBL"])
		frappe.set_user(self.reception)  # nosemgrep: frappe-setuser -- isolated reception test persona
		longer = str(add_days(self.co, 1))
		preview = api.amend_stay_preview(out["reservation"], self.ci, longer)
		self.assertEqual(preview["new_amount"], 39_375)
		api.amend_stay(out["reservation"], self.ci, longer, confirm_price=1)
		stay = frappe.get_doc("Reservation", out["reservation"])
		self.assertEqual(float(stay.amount_after_tax), 39_375)
		self.assertEqual(float(stay.reception_tariff), 15_000)
		self.assertEqual(api.get_quote(**self.stay("DBL"))["amount_after_tax"], 40_000)

	def test_confirmed_booking_accepts_only_valid_discount_edits(self):
		out = api.create_booking(**self.stay("LSUT", reception_discount_amount=5000), guest_name="UT Edit Discount")
		stay = frappe.get_doc("Reservation", out["reservation"])
		stay.reception_discount_amount = 8000
		stay.save()
		stay.reload()
		self.assertEqual(float(stay.amount_after_tax), 64_000)
		stay.reception_discount_amount = 10_001
		with self.assertRaises(frappe.ValidationError):
			stay.save()
		stay.reload()
		self.assertEqual(float(stay.reception_discount_amount), 8000)
		stay.night_rates[0].rate = 1
		with self.assertRaises(frappe.PermissionError):
			stay.save()
		stay.reload()
		self.assertEqual(float(stay.amount_after_tax), 64_000)

	def test_room_category_change_uses_the_destination_tariff(self):
		out = api.create_booking(**self.stay("DBL", reception_discount_amount=1875), guest_name="UT Category Change")
		reservation = out["reservation"]
		suite = self.rooms["LSUT"]
		with self.assertRaises(frappe.ValidationError):
			api.room_move_preview(reservation, suite, rate_mode="source")
		preview = api.room_move_preview(reservation, suite)
		self.assertEqual(preview["new_amount"], 80_000)
		api.move_reservation(reservation, suite, confirm_price=1)
		stay = frappe.get_doc("Reservation", reservation)
		self.assertEqual((float(stay.reception_tariff), float(stay.reception_discount_amount)), (40_000, 0))
		self.assertEqual(float(stay.amount_after_tax), 80_000)

	def test_registered_day_rate_remains_available_without_other_discounts(self):
		frappe.set_user("Administrator")  # nosemgrep: frappe-setuser -- isolated reception test persona
		hourly = frappe.get_doc({
			"doctype": "Rate Plan", "property": self.property_name,
			"rate_plan_name": "UT Reception Hourly", "code": "UT-HOURLY", "modifier_type": "Percent",
			"modifier_value": 0, "billing_basis": "Hourly", "hourly_rate": 1000, "min_hours": 1,
		}).insert()
		night_plan = frappe.get_doc({
			"doctype": "Rate Plan", "property": self.property_name, "rate_plan_name": "UT Overnight",
			"code": "UT-NIGHT", "modifier_type": "Percent", "modifier_value": -50,
		}).insert()
		frappe.set_user(self.reception)  # nosemgrep: frappe-setuser -- isolated reception test persona
		day_use = self.stay(check_out_date=self.ci, check_in_time="10:00", check_out_time="14:00")
		self.assertEqual(api.get_quote(**day_use, rate_plan=hourly.name)["amount_after_tax"], 4000)
		with self.assertRaises(frappe.PermissionError):
			api.get_quote(**day_use, voucher_code="UT-EXTRA")
		with self.assertRaises(frappe.PermissionError):
			api.get_quote(**day_use, rate_plan=night_plan.name)

	def test_day_booking_extended_to_overnight_uses_the_full_nightly_tariff(self):
		day_use = self.stay("DBL", check_out_date=self.ci, check_in_time="10:00", check_out_time="14:00")
		out = api.create_booking(**day_use, guest_name="UT Day To Overnight")
		reservation = out["reservation"]
		tomorrow = str(add_days(self.ci, 1))
		preview = api.amend_stay_preview(reservation, self.ci, tomorrow)
		self.assertEqual(preview["new_amount"], 15_000)
		api.amend_stay(reservation, self.ci, tomorrow, confirm_price=1)
		stay = frappe.get_doc("Reservation", reservation)
		self.assertEqual((float(stay.reception_tariff), float(stay.reception_discount_amount)), (15_000, 0))
		self.assertEqual(float(stay.amount_after_tax), 15_000)
