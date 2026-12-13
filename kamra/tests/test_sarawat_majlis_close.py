"""Synthetic Frappe-site check of the scoped Sarawat majlis checkout."""
from datetime import datetime
from unittest.mock import patch

import frappe

from kamra import api, folio, sarawat_majlis_close as policy
from kamra.tests.audit_fixtures import (
	AuditTestCase, TODAY, YESTERDAY, guest_folio, make_property,
	make_reservation, make_room, make_room_type,
)

PROP = "UT Sarawat Majlis Clock"


class SarawatMajlisCloseTest(AuditTestCase):
	properties = (PROP,)

	def setUp(self):
		super().setUp()
		self.at(TODAY, "kamra.folio", "kamra.business_date", "kamra.checkout", "kamra.ledger")
		make_property(PROP, business_date=TODAY, checkout_time="12:00:00")
		self.rt = make_room_type(PROP, "VMJ-UAT", base_price=1000)
		self.room = make_room(PROP, self.rt, "VMJ-UAT-1")
		self._stack.enter_context(patch.object(policy, "UAT_SITE", frappe.local.site))
		self._stack.enter_context(patch.dict(frappe.conf, {
			"sarawat_majlis_close_uat": {"enabled": 1, "property": PROP,
			                             "room_types": [self.rt], "not_before": "2000-01-01"},
		}))

	def test_financially_settled_stay_does_not_close_until_four_and_does_not_double_count(self):
		res = make_reservation(PROP, self.rt, YESTERDAY, TODAY,
		                       room=self.room, status="Checked In")
		name = guest_folio(res.name)
		folio.post_room_night(res, YESTERDAY)
		amount = frappe.db.get_value("Folio", name, "balance")
		self.assertGreater(amount, 0)
		api.add_folio_payment(name, "Cash", amount)
		actual = datetime.fromisoformat(f"{TODAY} 03:50:00")
		frappe.db.set_value("Reservation", res.name, {
			"actual_check_in": datetime.fromisoformat(f"{YESTERDAY} 12:30:00"),
			"actual_check_out": actual,
		})

		def snapshot():
			doc = frappe.get_doc("Folio", name)
			return ([(c.name, c.total) for c in doc.charges],
			        [(p.name, p.amount) for p in doc.payments], doc.balance,
			        frappe.db.count("Cashier Transaction", {"folio": name}))

		before = snapshot()
		self.assertEqual(len(before[1]), 1)
		with patch("kamra.no_show.property_now", return_value=datetime.fromisoformat(f"{TODAY} 03:59:00")):
			self.assertEqual(policy.run_close(), [])
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Checked In")
		now = datetime.fromisoformat(f"{TODAY} 04:00:00")
		with patch("kamra.no_show.property_now", return_value=now), 		     patch("frappe.utils.now_datetime", return_value=now):
			self.assertEqual(policy.run_close(), [res.name])
			self.assertEqual(policy.run_close(), [])
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "status"), "Checked Out")
		self.assertEqual(frappe.db.get_value("Reservation", res.name, "actual_check_out"), actual)
		self.assertEqual(frappe.db.get_value("Room", self.room, "housekeeping_status"), "Dirty")
		self.assertEqual(snapshot(), before)
