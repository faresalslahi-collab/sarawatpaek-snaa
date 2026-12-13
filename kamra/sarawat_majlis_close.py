"""Opt-in 04:00 close for explicitly listed private/VIP majlis at Sarawat UAT.

A rental deadline is not evidence of vacancy. Staff may record actual
departure on the registration card; the scheduler completes the ordinary
checkout only when the bill is already posted and settled.
"""
from __future__ import annotations

from datetime import datetime, time
from urllib.parse import urlencode

import frappe
from frappe.utils import get_datetime, getdate

UAT_SITE = "sarawatpark-test.nvi.frappe.cloud"
FINAL_SITE = "sarawatpark-final.frappe.cloud"
FINAL_PROPERTY = "فندق ومنتجع السروات بارك"
CLOSE = time(4)
START = "12:00"
END = "04:00"
ALERT = "انتهى وقت المجلس (04:00). تحقق من المغادرة وتسوية الفاتورة."


def _final_config(cfg):
	"""Keep historical and test settings outside the final cohort."""
	if (not isinstance(cfg, dict) or type(cfg.get("enabled")) is not int
	    or cfg["enabled"] != 1 or cfg.get("property") != FINAL_PROPERTY):
		return {}
	types = cfg.get("room_types")
	if (not isinstance(types, list) or not types
	    or any(not isinstance(rt, str) or not rt or rt != rt.strip() for rt in types)
	    or len(set(types)) != len(types)):
		return {}

	def stamp(key):
		value = cfg.get(key)
		if not isinstance(value, str):
			raise ValueError(key)
		result = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
		if result.strftime("%Y-%m-%d %H:%M:%S") != value:
			raise ValueError(key)
		return result

	try:
		approval, starts = stamp("approved_at"), stamp("not_before")
	except ValueError:
		return {}
	from frappe.utils import now_datetime

	if starts <= approval or approval > now_datetime():
		return {}
	return cfg


def _config():
	site = getattr(frappe.local, "site", None)
	if site == FINAL_SITE:
		return _final_config(frappe.conf.get("sarawat_majlis_close_final"))
	if site != UAT_SITE:
		return {}
	cfg = frappe.conf.get("sarawat_majlis_close_uat")
	if not isinstance(cfg, dict) or not isinstance(cfg.get("not_before"), str):
		return {}
	try:
		# A date without a time is allowed; an invalid or zone-aware cutoff is not.
		if datetime.fromisoformat(cfg["not_before"]).tzinfo is not None:
			return {}
	except ValueError:
		return {}
	return cfg


def applies(res):
	cfg = _config()
	types = cfg.get("room_types")
	if (cfg.get("enabled") != 1 or not cfg.get("property")
	    or not isinstance(types, list) or not types or not cfg.get("not_before")
	    or res.get("property") != cfg["property"] or res.get("room_type") not in types
	    or res.get("is_day_use")):
		return False
	# Existing stays are excluded, even when clocks or options change.
	created = res.get("creation")
	return bool(created and get_datetime(created) >= get_datetime(cfg["not_before"]))


def booking_slots(property, room_names):
	"""Advertise the guarded policy only for new, eligible desk bookings."""
	from frappe.utils import now_datetime

	now = now_datetime()
	return {
		room: {"from": START, "to": END} for room in room_names
		if applies({"property": property, "room_type": room, "creation": now})
	}


def booked_slot(res):
	"""Use the persisted times in the confirmation, not the draft form."""
	if not applies(res) or not res.get("planned_check_in_time") or not res.get("planned_check_out_time"):
		return {}
	def hhmm(value):
		return ":".join(f"{int(part):02d}" for part in str(value).split(":")[:2])
	return {"majlis_slot": {
		"from": hhmm(res.planned_check_in_time), "to": hhmm(res.planned_check_out_time),
	}}


def set_slot_defaults(res):
	if applies(res) and res.is_new() and res.get("check_out_date") and (
	    getdate(res.check_out_date) > getdate(res.check_in_date)
	):
		res.planned_check_in_time = START
		res.planned_check_out_time = END


def due(res, local_now):
	return bool(res.get("check_out_date")) and local_now >= datetime.combine(
		getdate(res.check_out_date), CLOSE)


def _departure_evidence(res, site_now):
	# Actual arrival/departure timestamps are stored in the site's clock.
	if not res.get("actual_check_in") or not res.get("actual_check_out"):
		return False
	return get_datetime(res.actual_check_in) <= get_datetime(res.actual_check_out) <= site_now


def _settled_without_new_charges(context):
	totals = context.get("totals") or {}
	split = context.get("bill_split") or {}
	return (
		context.get("actions", {}).get("can_checkout") is True
		and context.get("settled") is True
		and not context.get("blockers")
		and not context.get("early_departure")
		and bool(totals.get("charges"))
		and "will_post_lines" in split and not split["will_post_lines"]
		and split.get("pending_not_on_folio") == 0
		and all(totals.get(key) == 0 for key in ("owed", "refund_due", "to_city_ledger"))
		and not context.get("deposit") and not context.get("group_bill")
	)


def _notify(res):
	key = {"property": res.property, "reference_doctype": "Reservation",
	       "reference_name": res.name, "subject": ALERT}
	if not frappe.db.exists("Kamra Notification", key):
		from kamra.notifications import record
		record(res.property, "front-desk", ALERT, doctype="Reservation", name=res.name,
		       route="/reservations?" + urlencode({"open": res.name}))


def run_close():
	cfg = _config()
	if cfg.get("enabled") != 1 or not cfg.get("property") or not cfg.get("not_before"):
		return []
	from frappe.utils import now_datetime
	from kamra.no_show import property_now
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory

	prop = cfg["property"]
	if frappe.db.get_value("Property", prop, "disabled") != 0:
		return []
	now = property_now(prop)
	closed = []
	names = frappe.get_all("Reservation", filters={
		"property": prop, "status": "Checked In", "check_out_date": ("<=", now.date()),
		"creation": (">=", cfg["not_before"]),
	}, pluck="name")
	for name in names:
		point = "sarawat_majlis_close"
		frappe.db.savepoint(point)
		try:
			lock_property_for_inventory(prop)
			res = frappe.get_doc("Reservation", name, for_update=True)
			if res.status != "Checked In" or not applies(res) or not res.get("check_out_date"):
				continue
			if not due(res, now):
				continue
			if (res.get("late_checkout") or res.get("group_booking") or res.get("company")
			    or not _departure_evidence(res, now_datetime())
			    or frappe.db.exists("Allowance Request", {
				    "property": res.property, "reservation": name, "status": "Pending"})):
				_notify(res)
				continue
			from kamra.checkout import _checkout_context
			# No retry variant: it can discard the reservation lock and savepoint.
			if not _settled_without_new_charges(_checkout_context(name)):
				_notify(res)
				continue
			from kamra.api import check_out, set_actual_times
			departed = str(res.actual_check_out)
			# No payment, credit override, force-settlement or date amendment.
			check_out(name)
			set_actual_times(name, actual_check_out=departed)
			closed.append(name)
		except Exception:
			frappe.db.rollback(save_point=point)
			frappe.log_error(title="Sarawat majlis checkout was not completed")
	return closed
