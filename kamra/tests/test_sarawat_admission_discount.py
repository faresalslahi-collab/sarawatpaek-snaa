"""Sarawat public tickets remain full price without changing other sales."""

from unittest.mock import patch

import frappe

from kamra import pos
from kamra.sarawat_retail import ADMISSION_COUNTER
from kamra.tests.audit_fixtures import PROP_A, PROP_B, AuditTestCase, make_property


class TestSarawatAdmissionDiscount(AuditTestCase):
	def setUp(self):
		super().setUp()
		for prop in self.properties:
			make_property(prop)
		self.public = self.make_outlet(PROP_A, ADMISSION_COUNTER)
		self.shisha = self.make_outlet(PROP_A, "الشيش")
		self.other_public = self.make_outlet(PROP_B, ADMISSION_COUNTER)
		self.tickets = [self.make_item(PROP_A, self.public, f"UT Ticket {hall}", price)
		                for hall, price in ((705, 1500), (808, 2000))]
		self.shisha_item = self.make_item(PROP_A, self.shisha, "UT Shisha", 2000)
		self.other_ticket = self.make_item(PROP_B, self.other_public, "UT Other Ticket", 2000)
		self.config = {"kamra_admission_outlet": self.public, "kamra_strict_pos_property": ""}
		# Keep the test site/DB connection intact while exercising the site's policy.
		self._stack.enter_context(patch("kamra.pos.retail_counters_only", return_value=True))
		self._stack.enter_context(patch("kamra.sarawat_retail.retail_counters_only", return_value=True))
		self._stack.enter_context(patch.dict(frappe.conf, self.config))

	def make_outlet(self, prop, label):
		return frappe.get_doc({
			"doctype": "POS Outlet", "property": prop, "outlet_name": label,
			"outlet_type": "Restaurant", "kot_mode": "No kitchen", "gst_rate": 0,
		}).insert(ignore_permissions=True).name

	def make_item(self, prop, outlet, label, price):
		return frappe.get_doc({
			"doctype": "Menu Item", "property": prop, "outlet": outlet,
			"item_name": label, "category": "Food", "price": price, "available": 1,
		}).insert(ignore_permissions=True).name

	def lines(self):
		return [{"menu_item": name, "qty": 1} for name in self.tickets]

	def test_till_sale_prices_and_capability(self):
		flags = {r.name: r.fixed_admission_prices for r in pos.outlets(PROP_A)}
		self.assertTrue(flags[self.public])
		self.assertFalse(flags[self.shisha])
		for line, price in zip(self.lines(), (1500, 2000)):
			result = pos.create_order(self.public, [line], order_type="Takeaway")
			pos.confirm_order(result["order"])
			self.assertEqual(frappe.get_doc("POS Order", result["order"]).order_total, price)

	def test_discount_and_complimentary_rejected_on_public_orders(self):
		order = pos.create_order(self.public, self.lines())["order"]
		with self.assertRaises(frappe.ValidationError):
			pos.apply_discount(order, 100, "test")
		with self.assertRaises(frappe.ValidationError):
			pos.mark_nc(order, "Manager")
		with self.assertRaises(frappe.ValidationError):
			pos.send_order(self.public, self.lines(), discount=100)
		doc = frappe.get_doc("POS Order", order)
		self.assertEqual(doc.order_total, 3500)
		self.assertFalse(doc.discount_amount)
		self.assertFalse(doc.nc)
		doc.discount_amount = 100
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_other_outlet_and_property_discount_unchanged(self):
		for outlet, item in ((self.shisha, self.shisha_item),
		                     (self.other_public, self.other_ticket)):
			order = pos.create_order(outlet, [{"menu_item": item, "qty": 1}])["order"]
			self.assertEqual(pos.apply_discount(order, 100)["order_total"], 1900)

	def test_historical_discount_preserved_without_allowing_a_new_one(self):
		with patch("kamra.sarawat_retail.retail_counters_only", return_value=False):
			order = pos.create_order(self.public, self.lines())["order"]
			pos.apply_discount(order, 300, "before policy")
		pos.confirm_order(order)
		doc = frappe.get_doc("POS Order", order)
		self.assertEqual(doc.discount_amount, 300)
		self.assertEqual(doc.order_total, 3200)
		with self.assertRaises(frappe.ValidationError):
			pos.apply_discount(order, 400, "after policy")
