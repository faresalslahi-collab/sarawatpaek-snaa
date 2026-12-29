"""Opt-in 04:00 close for explicitly listed private/VIP majlis at Sarawat.

For the official daily slot, run ordinary checkout at expiry only on a
posted and settled bill. Preserve any earlier recorded departure time.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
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
	if getattr(frappe.local, "site", None) == OFFICIAL:
		return _official_majlis(res)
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


def _daily_slot(res):
	from kamra.sarawat_departures import _now

	old = None if res.is_new() else res.get_doc_before_save()
	first, end = getdate(res.check_in_date), getdate(res.check_out_date)
	entering = res.status == "Checked In" and (not old or old.status != "Checked In")
	if old and old.status == "Checked In" and res.status == "Checked In" and (
		getdate(old.check_in_date) != first or getdate(old.check_out_date) != end
	):
		frappe.throw("لا يمكن تمديد المجلس أو تغيير فترة الحجز بعد الدخول.")
	if res.status in ("Checked Out", "No Show", "Cancelled"):
		return
	if not res.get("check_in_date") or not res.get("check_out_date") or res.get("is_day_use") or (
		end != first + timedelta(days=1) or res.get("late_checkout")
	):
		frappe.throw("المجلس ليوم واحد فقط من 12 ظهرًا حتى 4 فجر اليوم التالي دون تمديد.")
	if entering:
		now = _now().replace(tzinfo=None)
		if not datetime.combine(first,time(12)) <= now < datetime.combine(end,CLOSE):
			frappe.throw("وقت الدخول خارج فترة المجلس. راجع تاريخ الحجز ويوم العمل.")
	res.planned_check_in_time = START
	res.planned_check_out_time = END


def set_slot_defaults(res):
	if getattr(frappe.local, "site", None) == OFFICIAL:
		if _official_majlis(res, include_day_use=True):
			_daily_slot(res)
		return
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
	if getattr(frappe.local, "site", None) == OFFICIAL:
		return _run_official()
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


OFFICIAL = "sarawatpark-official.nvi.frappe.cloud"


def _official_majlis(res, *, include_day_use=False):
	from kamra.sarawat_reception_discount import MAJLIS_CODES

	if res.get("property") != FINAL_PROPERTY or (res.get("is_day_use") and not include_day_use) or not res.get("room_type"):
		return False
	return frappe.db.get_value("Room Type", {
		"property": FINAL_PROPERTY, "name": res.get("room_type")
	}, "room_type_code") in MAJLIS_CODES


def _desk_alert(res, message):
	from kamra.notifications import record

	unit = frappe.db.get_value("Room", res.room, "room_number") if res.room else None
	subject = f"مجلس {unit or res.name} · {getdate(res.check_out_date)} · {message}"
	if not frappe.db.exists("Kamra Notification", {
		"property": FINAL_PROPERTY, "reference_doctype": "Reservation",
		"reference_name": res.name, "subject": subject
	}):
		record(FINAL_PROPERTY, "front-desk", subject, doctype="Reservation",
		       name=res.name, route="/reservations?" + urlencode({"open": res.name}))


def _verified_bill(res):
	from datetime import timedelta
	from kamra.checkout import _checkout_context
	from kamra.folio import _charge_posted

	first, end = getdate(res.check_in_date), getdate(res.check_out_date)
	if first >= end or not all(_charge_posted(res.name, "Room", str(first + timedelta(days=i)))
	                           for i in range((end-first).days)):
		return False
	ctx = _checkout_context(res.name)
	# A waiver is recorded as a document even when no money ever moved.
	# Normalize only a complete, zero-valued waiver in this preview.
	deposit = ctx.get("deposit") or {}
	if deposit.get("status") == "Waived" and all(deposit.get(key) == 0 for key in (
		"held", "balance", "collected_amount", "withheld_amount", "refunded_amount"
	)):
		ctx = dict(ctx, deposit=None)
	t = ctx.get("totals") or {}
	return (_settled_without_new_charges(ctx) and t["charges"] > 0
	        and t.get("paid") == t["charges"] and t.get("balance") == 0
	        and not ctx.get("pending_bills") and not ctx.get("collect") and not ctx.get("refunds"))


def _review_official(res, now):
	from frappe.utils import now_datetime
	from kamra.sarawat_departures import _events

	if (res.status != "Checked In" or not _official_majlis(res)
	    or not res.check_out_date or not res.check_in_date):
		return False
	end = getdate(res.check_out_date)
	if end > now.date():
		return False
	if end == now.date() and now.time() < CLOSE:
		if now.time() >= time(3, 30):
			_desk_alert(res, "تنتهي المدة 04:00. تحقّق من الإخلاء والسداد قبل المغادرة التلقائية.")
		return False
	if (end != now.date() or not res.room or res.get("late_checkout") or res.get("group_booking")
	    or res.get("company") or not res.get("actual_check_in")
	    or not datetime.combine(getdate(res.check_in_date),time(12)) <= get_datetime(res.actual_check_in) < datetime.combine(end,CLOSE)
	    or end != getdate(res.check_in_date) + timedelta(days=1)
	    or (res.get("actual_check_out") and not _departure_evidence(res, now_datetime()))
	    or _events(end, "late", res.name, lock=True)
	    or frappe.db.exists("Allowance Request", {"property": FINAL_PROPERTY,
	                       "reservation": res.name, "status": "Pending"})):
		_desk_alert(res, "لم تتم المغادرة التلقائية. راجع الإخلاء والاستثناءات مع فارس دون تمديد تلقائي.")
		return False
	if not _verified_bill(res):
		_desk_alert(res, "راجع الرسوم والدفعات مع فارس قبل المغادرة. لا تكرر التحصيل.")
		return False
	from kamra.api import check_out, set_actual_times
	departed = res.get("actual_check_out")
	check_out(res.name)
	if departed:
		set_actual_times(res.name, actual_check_out=str(departed))
	return True


def _run_official():
	from kamra.sarawat_departures import _now
	from kamra.kamra.doctype.reservation.reservation import lock_property_for_inventory
	from kamra.sarawat_reception_discount import MAJLIS_CODES

	if getattr(frappe.local, "site", None) != OFFICIAL or frappe.db.get_value("Property", FINAL_PROPERTY, "disabled") != 0:
		return []
	now = _now().replace(tzinfo=None)  # Asia/Aden, independent of server and business date
	if now.time() < time(3, 30):
		return []
	types = frappe.get_all("Room Type", filters={"property": FINAL_PROPERTY,
	                       "room_type_code": ["in", sorted(MAJLIS_CODES)]}, pluck="name")
	if not types:
		return []
	names = frappe.get_all("Reservation", filters={"property": FINAL_PROPERTY,
		"status": "Checked In", "room_type": ["in", types], "check_out_date": ["<=", now.date()]},
		pluck="name", order_by="name asc", limit_page_length=0)
	closed = []
	for name in names:
		point = "official_majlis"
		frappe.db.savepoint(point)
		try:
			lock_property_for_inventory(FINAL_PROPERTY)
			res = frappe.get_doc("Reservation", name, for_update=True)
			if _review_official(res, now):
				closed.append(name)
		except Exception:
			frappe.db.rollback(save_point=point)
			frappe.log_error(title="Official majlis departure requires review")
			doc = frappe.get_doc("Reservation", name)
			if doc.status == "Checked In" and _official_majlis(doc):
				_desk_alert(doc, "تعذرت المغادرة. أبلغ فارس وراجع السجل قبل أي إجراء.")
	return closed
