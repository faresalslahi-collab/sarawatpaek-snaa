"""Projection and real checkout agree without any speculative writes."""

from contextlib import ExitStack, contextmanager
from decimal import Decimal
from unittest.mock import patch

import frappe

from kamra import api, checkout, credit, folio
from kamra.tests.audit_fixtures import (
	PROP_A, TODAY, AuditTestCase, d, guest_folio, make_property, make_reservation,
	make_room, make_room_type,
)
from kamra.tests.test_bill_settlement import _corp


@contextmanager
def _read_only():
	"""Refuse SQL mutations even when a caller would eventually roll them back."""
	db = frappe.db
	sql = db.sql

	def check(query, *args, **kwargs):
		word = str(query).lstrip().split(None, 1)[0].upper()
		if word not in {"SELECT", "SHOW", "DESCRIBE", "EXPLAIN", "WITH"} or "FOR UPDATE" in str(query).upper():
			raise AssertionError(f"Unexpected SQL in checkout preview: {query}")
		return sql(query, *args, **kwargs)

	with ExitStack() as stack:
		stack.enter_context(patch.object(db, "sql", side_effect=check))
		for method in ("savepoint", "rollback", "commit", "set_value"):
			stack.enter_context(patch.object(db, method, side_effect=AssertionError(method)))
		yield


class CheckoutPreviewTests(AuditTestCase):
	properties = (PROP_A,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.ledger", "kamra.api")
		make_property(PROP_A, business_date=TODAY, country="Yemen", currency="YER")
		# Isolate the zero-tax fixture from localization-pack defaults.
		self.enterContext(patch("kamra.pricing.room_gst_rate", return_value=Decimal(0)))
		self.rt = make_room_type(PROP_A, "STD", base_price=15000, tax_percent=0)
		self.room = make_room(PROP_A, self.rt, "101")

	def stay(self, **kw):
		return make_reservation(PROP_A, self.rt, d(-2), TODAY,
		                        status="Checked In", room=self.room, **kw)

	def test_two_reads_no_writes_and_same_total_as_real_post(self):
		res = self.stay()
		name = guest_folio(res.name)
		folio.post_room_night(res, d(-2))
		api.add_folio_payment(name, "Cash", 25000)
		cash_before = frappe.db.count("Cashier Transaction", {"property": PROP_A})
		with _read_only():
			first = api.checkout_context(res.name)
			second = api.checkout_context(res.name)
			today = api._stay_balances([res.name])[res.name]
		self.assertEqual(frappe.db.count("Cashier Transaction", {"property": PROP_A}), cash_before)
		self.assertEqual(first["bill_split"], second["bill_split"])
		self.assertEqual(first["totals"]["paid"], 25000)
		self.assertEqual(first["totals"]["owed"], 5000)
		self.assertEqual(today["due"], 5000)
		self.assertEqual(len(first["bill_split"]["will_post_lines"]), 1)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": name}), 1)
		folio.post_remaining_nights(res)
		folio.post_remaining_nights(res)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": name}), 2)
		self.assertEqual(checkout.settlement_position(res.name)["owed"], 5000)

	def test_rate_adjustment_uses_new_guest_balance_without_saving(self):
		res = self.stay()
		name = guest_folio(res.name)
		folio.post_room_night(res, d(-2))
		res.flags.rate_change_lines = [{
			"folio": name, "night": d(-2), "description": "UT repricing",
			"amount": -1250, "gst_rate": 0,
		}]
		with _read_only():
			shown = api._checkout_projection([res.name], {res.name: res})[res.name]
		self.assertEqual(shown.due, 28750)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": name}), 1)
		folio.post_rate_lines(res, res.flags.rate_change_lines)
		folio.post_remaining_nights(res)
		self.assertEqual(checkout.settlement_position(res.name)["owed"], 28750)

	def test_new_company_folio_is_not_inserted_by_preview(self):
		company = _corp("UT Preview Corp")
		res = self.stay(company=company, booking_type="Corporate")
		filters = {"reservation": res.name, "folio_type": "Company"}
		self.assertFalse(frappe.db.exists("Folio", filters))
		with _read_only():
			shown = api.checkout_context(res.name)
			credit.checkout_credit_preview(res.name)
		self.assertEqual(shown["totals"]["owed"], 0)
		self.assertEqual(shown["totals"]["to_city_ledger"], 30000)
		self.assertFalse(frappe.db.exists("Folio", filters))
		folio.post_remaining_nights(res)
		after = checkout.settlement_position(res.name)
		self.assertEqual([(c, b) for _, c, b in after["to_city_ledger"]], [(company, 30000)])

	def test_shared_bill_routes_only_to_group_without_duplicate_night(self):
		group = frappe.get_doc({
			"doctype": "Group Booking", "property": PROP_A, "group_name": "UT preview group",
			"check_in_date": d(-2), "check_out_date": TODAY, "status": "Confirmed",
		}).insert(ignore_permissions=True)
		res = self.stay(group_booking=group.name)
		group.db_set({"master_reservation": res.name, "master_pays": "Room only"})
		folio.post_room_night(res, d(-2))
		name = frappe.db.get_value("Folio", {"group_booking": group.name, "folio_type": "Group"})
		with _read_only():
			shown = api.checkout_context(res.name)
		self.assertEqual(shown["totals"]["owed"], 0)
		self.assertEqual(shown["totals"]["group_owed"], 30000)
		self.assertEqual(shown["collect"][0]["folio"], name)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": name}), 1)
		folio.post_remaining_nights(res)
		self.assertEqual(checkout.group_bill_position(res.name)["owed"], 30000)
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": name}), 2)

	def test_closed_folio_remains_frozen(self):
		res = self.stay()
		name = guest_folio(res.name)
		folio.post_room_night(res, d(-2))
		api.add_folio_payment(name, "Cash", 15000)
		folio.close_folio(name)
		with _read_only():
			shown = api.checkout_context(res.name)
		self.assertIn("nights_not_posted", [b["code"] for b in shown["blockers"]])
		self.assertFalse(shown["actions"]["can_checkout"])
		self.assertEqual(frappe.db.count("Folio Charge", {"parent": name}), 1)
