"""Isolated checks of the counter's normal sale and replay paths."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from kamra import authz, sarawat_shisha_sale as sale


class Order(SimpleNamespace):
	def get(self, key):
		return getattr(self, key, None)


class ShishaSaleTest(TestCase):
	def setUp(self):
		patches = ExitStack()
		self.addCleanup(patches.close)
		add = lambda obj, name, **args: patches.enter_context(patch.object(obj, name, **args))
		self.till = SimpleNamespace(name="test-terminal", property="Test Property", outlet="test-shisha", cashier="test-cashier")
		self.row = SimpleNamespace(item_name="Item", menu_item="item", qty=2, amount=4000)
		self.doc = Order(name=None, status="Placed", paid=0, settled_by=None, payment_mode=None,
			outlet=self.till.outlet, property=self.till.property, business_date=None,
			captain="worker@example.test", source="Manual", order_type="Takeaway",
			room=None, reservation=None, nc=0, posted_to_folio=0, order_total=4000, items=[self.row])
		self.doc.insert = Mock(side_effect=lambda **kw: setattr(self.doc, "name", kw["set_name"]))
		self.conf = frappe._dict(kamra_native_pos_cash_enabled=1, kamra_native_pos_cash_outlets={
			self.till.outlet: {"cashiers": {self.till.cashier: "cash"}, "items": {"item": {"item_code": "stock"}}}})
		self.db = Mock()
		self.shift = SimpleNamespace(cashier=self.till.cashier, cashier_terminal=self.till.name)
		self.receipt = SimpleNamespace(amount=4000, session="session")
		def value(doctype, *args, **kw):
			if doctype == "Cashier Session": return self.shift
			return self.doc.name
		self.db.get_value.side_effect = value
		def latest(query, params):
			self.assertEqual(params, (self.till.property, self.till.outlet, self.doc.captain, self.till.name,
				self.till.cashier, "POS-SH-%"))
			return [(self.doc.name,)] if self.doc.paid else []
		self.db.sql.side_effect = latest
		add(frappe, "db", new=self.db)
		add(frappe, "conf", new=self.conf)
		add(frappe, "session", new=SimpleNamespace(user=self.doc.captain))
		add(frappe, "get_doc", return_value=self.doc, create=True)
		def rows(doctype, filters, **kw):
			if doctype == "Cashier Transaction":
				self.assertEqual(filters, {"property": self.till.property, "outlet": self.till.outlet,
					"pos_order": self.doc.name, "kind": "Payment", "mode": "Cash", "posted_by": self.doc.captain})
				return [self.receipt]
			if doctype == "POS Order":
				self.assertEqual(filters["captain"], self.doc.captain)
				self.assertEqual(filters["property"], self.till.property)
				self.assertEqual(filters["outlet"], self.till.outlet)
				if filters["paid"] == self.doc.paid and filters["status"] == self.doc.status:
					return [self.doc.name]
				return []
			return ["item"]
		add(frappe, "get_all", side_effect=rows)
		add(frappe, "has_permission", side_effect=lambda dt, key, **kw: (dt, key) == ("Cashier Session", "use_pin"))
		add(authz, "_enforce_property_scope", return_value=None)
		add(frappe, "throw", side_effect=lambda msg, exc=frappe.ValidationError: self.fail_with(exc, msg))
		add(sale, "assigned_shisha_till", return_value=self.till)
		add(sale.cashier, "get_business_date", return_value="2026-12-03")
		self.require_open = add(sale.cashier, "_require_outlet_session", return_value="session")
		add(sale.pos, "_build_order", return_value=self.doc)
		add(sale.pos, "_bill_tax", return_value=(0, 0))
		add(sale, "_posted", return_value=True)
		def settle(doc, mode, pin):
			self.assertEqual((mode, pin), ("Cash", None))
			doc.paid, doc.settled_by, doc.payment_mode, doc.status = 1, doc.captain, mode, "Delivered"
		self.settle = add(sale.pos, "_settle_outlet_order", side_effect=settle)
		self.token = "f83c1c41-824f-4981-a044-b8b675bf16f3"
		self.basket = [{"menu_item": "item", "qty": 2}]

	@staticmethod
	def fail_with(exc, msg):
		raise exc(msg)

	def test_repeat_same_preview_and_receipt_uses_one_order_and_one_settlement(self):
		bill = sale.prepare(self.basket, self.token)
		self.assertEqual(bill, sale.prepare(self.basket, self.token))
		self.doc.insert.assert_called_once()
		self.assertEqual(self.doc.business_date, "2026-12-03")
		self.assertEqual(bill["total"], 4000)
		self.assertFalse(bill["paid"])
		self.assertEqual(sale.review(bill["order"]), bill)
		paid = sale.collect(bill["order"], 4000)
		self.assertTrue(paid["paid"])
		self.assertTrue(paid["posted"])
		self.assertEqual(sale.collect(bill["order"], 4000), paid)
		self.settle.assert_called_once()

	def test_changed_basket_and_outdated_total_require_a_new_review(self):
		bill = sale.prepare(self.basket, self.token)
		with self.assertRaises(frappe.ValidationError):
			sale.prepare([{"menu_item": "item", "qty": 1}], self.token)
		with self.assertRaises(frappe.ValidationError):
			sale.collect(bill["order"], 2500)
		self.settle.assert_not_called()

	def test_missing_outlet_cash_account_keeps_review_unpaid(self):
		bill = sale.prepare(self.basket, self.token)
		self.conf.kamra_native_pos_cash_outlets[self.till.outlet]["cashiers"].clear()
		with self.assertRaises(frappe.ValidationError):
			sale.collect(bill["order"], bill["total"])
		self.settle.assert_not_called()

	def test_reload_recovers_open_order_then_actual_receipt_after_shift_close(self):
		bill = sale.prepare(self.basket, self.token)
		self.assertEqual(sale.counter()["pending"], [bill["order"]])
		self.assertIsNone(sale.counter()["last_paid"])
		paid = sale.collect(bill["order"], bill["total"])
		self.require_open.side_effect = frappe.ValidationError("Shift closed")
		catalog = sale.counter()
		self.assertEqual(catalog["pending"], [])
		self.assertEqual(catalog["last_paid"], paid["order"])
		self.assertEqual(sale.review(catalog["last_paid"]), paid)
		self.assertEqual(sale.collect(bill["order"], bill["total"]), paid)
		self.settle.assert_called_once()

	def test_cashier_session_must_match_assigned_cashier_during_sale(self):
		self.shift.cashier = "previous-cashier"
		with self.assertRaises(frappe.ValidationError):
			sale.prepare(self.basket, self.token)
		self.doc.insert.assert_not_called()
		self.shift.cashier = self.till.cashier
		bill = sale.prepare(self.basket, self.token)
		self.shift.cashier = "previous-cashier"
		with self.assertRaises(frappe.ValidationError):
			sale.collect(bill["order"], bill["total"])
		self.settle.assert_not_called()

	def test_reprint_uses_native_bill_with_recorded_cash_total(self):
		from kamra import printing
		bill = sale.prepare(self.basket, self.token)
		sale.collect(bill["order"], bill["total"])
		printed = {"grand_total": 4000}
		with patch.object(sale.pos, "_bill_data", return_value=printed), \
				patch.object(printing, "_bill_printer", return_value=None):
			self.assertEqual(sale.print_receipt(bill["order"]), {"unrouted": True, "bill": printed})
			printed["grand_total"] = 4100
			with self.assertRaises(frappe.ValidationError):
				sale.print_receipt(bill["order"])
		self.settle.assert_called_once()
