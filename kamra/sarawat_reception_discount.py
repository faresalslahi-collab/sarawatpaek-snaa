"""Sarawat's room-tariff policy for room and private-majlis reservations made at reception."""

from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from kamra.authz import ADMIN
from kamra.sarawat_finance_scope import OFFICIAL
from kamra.sarawat_retail import FINAL_SITE, UAT_SITE

PROPERTY = "فندق ومنتجع السروات بارك"
ROOM_CODES = frozenset({"DBL", "TWN", "TRP", "DLUX", "MSUT", "LSUT"})
MAJLIS_CODES = frozenset({"PMJ-A", "PMJ-B", "PMJ-C", "VMJ-A", "VMJ-B", "VMJ-C", "VMJ-G", "PMJ-705"})
RECEPTION_CODES = ROOM_CODES | MAJLIS_CODES
MIN_PERCENT = Decimal("12.5")
MAX_PERCENT = Decimal("25")
DBL_DISCOUNT_TARIFF = Decimal("15000")
DBL_DISCOUNT_MAX = Decimal("5000")


def _explicit_release_scope(site, property):
	release = frappe.conf.get("kamra_sarawat_reception_discount_release_scope")
	return bool(
		isinstance(release, dict) and type(release.get("enabled")) is int and release["enabled"] == 1
		and site and release.get("site") == site
		and release.get("property") == property == frappe.conf.get("kamra_finance_property")
		and isinstance(release.get("company"), str) and release["company"].strip()
		and release["company"] == frappe.conf.get("kamra_finance_company")
	)


def is_scoped_property(property):
	site = getattr(frappe.local, "site", "") or ""
	# The financial UAT property is deliberately separate from the Arabic
	# operational mirror. Require an explicit exact-site/company/property opt-in.
	if property == "Sarawat Park UAT":
		return site == UAT_SITE and _explicit_release_scope(site, property)
	if property != PROPERTY:
		return False
	test_site = site.startswith("test_") and frappe.conf.get("kamra_reception_discount_test_property") == property
	if site in (UAT_SITE, FINAL_SITE) or test_site:
		return True
	return _explicit_release_scope(site, property)


def is_scoped_receptionist(property):
	if not is_scoped_property(property):
		return False
	roles = set(frappe.get_roles())
	return "Front Desk" in roles and not roles.intersection((*ADMIN, "Revenue Manager"))


def room_code(property, room_type):
	if is_scoped_property(property) and room_type:
		return frappe.db.get_value("Room Type", {"name": room_type, "property": property}, "room_type_code")
	return None


def is_eligible_room(property, room_type):
	return room_code(property, room_type) in RECEPTION_CODES


def is_majlis(property, room_type):
	return room_code(property, room_type) in MAJLIS_CODES


def eligible_stay(code, first, last):
	if code not in RECEPTION_CODES or not first or not last:
		return False
	first, last = getdate(first), getdate(last)
	return first < last or (first == last and code in MAJLIS_CODES)


def _special_double(code):
	return code == "DBL" or (code == "TWN" and getattr(frappe.local, "site", None) == OFFICIAL)


def _max_discount(tariff, code):
	if code == "PMJ-705" and tariff == 30000:
		return Decimal("10000")
	if _special_double(code) and tariff == DBL_DISCOUNT_TARIFF:
		return DBL_DISCOUNT_MAX
	return tariff * MAX_PERCENT / 100


def _request_only(prop):
	return getattr(frappe.local, "site", None) == OFFICIAL and prop == PROPERTY


def _check_reception_amount(prop, amount, previous=0):
	if _request_only(prop) and flt(amount) and flt(amount) != flt(previous):
		frappe.throw(_("الخصم يحتاج اعتماد المالك. أرسل طلب خصم الإقامة من الفاتورة مع توضيح السبب."))


def policy_options(property, rooms):
	if not is_scoped_receptionist(property):
		return None
	return {
		"request_only": _request_only(property),
		"min_percent": float(MIN_PERCENT), "max_percent": float(MAX_PERCENT),
		"daily_majlis": [r.name for r in rooms if r.room_type_code in MAJLIS_CODES],
		"tariffs": {r.name: float(r.base_price or 0) for r in rooms if r.room_type_code in RECEPTION_CODES},
		"min_amounts": {r.name: 1 for r in rooms if r.room_type_code == "PMJ-705" and flt(r.base_price) == 30000},
		"max_amounts": {r.name: int(_max_discount(Decimal(str(r.base_price)), r.room_type_code)) for r in rooms
		                if (r.room_type_code == "PMJ-705" and flt(r.base_price) == 30000) or (_special_double(r.room_type_code) and flt(r.base_price) == float(DBL_DISCOUNT_TARIFF))},
	}


def validate_discount_amount(amount, tariff, code=None):
	"""Whole Yemeni rials. Zero means the full tariff, independently of the positive range."""
	try:
		value = Decimal(0) if amount is None or amount == "" else Decimal(str(amount))
		base = Decimal(str(tariff))
	except (InvalidOperation, ValueError, TypeError):
		frappe.throw(_("أدخل مبلغ الخصم بالريال اليمني."))
	if not base.is_finite() or base <= 0:
		frappe.throw(_("تعرفة هذا النوع غير محددة. راجع إدارة الفندق."))
	maximum = _max_discount(base, code)
	if code == "PMJ-705" and base == 30000:
		if not value.is_finite() or value != value.to_integral_value() or not 0 <= value <= maximum:
			frappe.throw(_("خصم مجلس 705 من صفر إلى 10,000 ريال صحيح."))
		return value
	if (not value.is_finite() or value != value.to_integral_value() or value < 0
			or (value and not base * MIN_PERCENT / 100 <= value <= maximum)):
		if _special_double(code) and base == DBL_DISCOUNT_TARIFF:
			frappe.throw(_("يمكن بيع الغرفة المزدوجة بالتعرفة الكاملة، أو بخصم من ١٬٨٧٥ إلى ٥٬٠٠٠ ريال لليلة."))
		frappe.throw(_("يمكن البيع بالتعرفة الكاملة، أو بخصم من ١٢٫٥٪ إلى ٢٥٪ من تعرفة الليلة، بالريال الصحيح."))
	return value


def _no_custom_price():
	frappe.throw(_("اختر التعرفة المعتمدة أو خصم الاستقبال المسموح لهذا النوع."), frappe.PermissionError)


def _conflicting_terms(property, room_type, rate_plan, voucher, company, group_booking):
	from kamra.group_blocks import group_rate
	from kamra.pricing import negotiated_rate_plan
	return (rate_plan or voucher or (company and negotiated_rate_plan(property, company))
	        or (group_booking and group_rate(group_booking, room_type)))


def _day_plan(property, rate_plan):
	if not rate_plan:
		return True
	return bool(frappe.db.exists("Rate Plan", {"name": rate_plan, "property": property, "disabled": 0,
	                                          "billing_basis": ["in", ["Hourly", "Block"]]}))


def booking_terms(property, room_type, first, last, amount=None, *, night_prices=None,
                  rate_plan=None, voucher=None, company=None, group_booking=None, ota_total=0):
	"""Return pricing inputs for a covered booking. Every endpoint checks before writing."""
	from kamra.sarawat_campaign_price import permits_nights
	if permits_nights(property, room_type, first, last, night_prices):
		if amount not in (None, "", 0, "0") or flt(ota_total) or any((rate_plan, voucher, company, group_booking)):
			_no_custom_price()
		return {}
	_check_reception_amount(property, amount)
	code = room_code(property, room_type) if is_scoped_receptionist(property) else None
	if code not in RECEPTION_CODES:
		if amount not in (None, "", 0, "0"):
			_no_custom_price()
		return {}
	covered = eligible_stay(code, first, last)
	explicit_plan = rate_plan if covered or not _day_plan(property, rate_plan) else None
	if (night_prices not in (None, "", [], {}, "[]") or flt(ota_total) != 0
			or _conflicting_terms(property, room_type, explicit_plan, voucher, company, group_booking)):
		_no_custom_price()
	if not covered:
		if amount not in (None, "", 0, "0"):
			_no_custom_price()
		return {}
	tariff = frappe.db.get_value("Room Type", room_type, "base_price")
	return {"reception_tariff": float(tariff or 0),
	        "reception_discount_amount": float(validate_discount_amount(amount, tariff, code))}


def _locked_rows(doc):
	return [
		(str(row.stay_date), *(flt(row.get(k)) for k in
		 ("rate", "gst_rate", "meal_amount", "hand_price", "demand_premium_pct", "reception_discount_amount")))
		for row in doc.get("night_rates") or []
	]


def _changed(doc, old, field):
	return (doc.get(field) or None) != (old.get(field) or None)


def prepare_reservation(doc):
	"""Protect Desk/REST document saves as well as the booking APIs, before automatic pricing.

	A legacy reservation keeps its confirmed price on unrelated saves. On a new booking
	or a category change the server determines the tariff. Existing stays retain their
	booked tariff across rate-card changes, extensions and operational saves.
	"""
	from kamra.sarawat_campaign_price import guard_new_reservation
	if guard_new_reservation(doc):
		return
	old = None if doc.is_new() else doc.get_doc_before_save()
	if old and old.property != doc.property and is_scoped_receptionist(old.property):
		_no_custom_price()
	if old and getattr(frappe.local, "site", None) == OFFICIAL:
		from kamra.sarawat_departures import approved_extension_rates
		if approved_extension_rates(doc, old):
			return
	if not is_scoped_receptionist(doc.property):
		# A revenue manager may intentionally choose a different pricing method.
		switch_method = old and old.get("reception_tariff") and (
			any(_changed(doc, old, k) for k in ("agreed_rate", "voucher", "rate_plan", "auto_price"))
			or (old.room_type != doc.room_type and not doc.get("reception_tariff"))
			or any(flt(r.get("hand_price")) for r in doc.get("night_rates") or [])
		)
		if switch_method:
			doc.reception_tariff = doc.reception_discount_amount = 0
		elif any(flt(doc.get(k)) != (flt(old.get(k)) if old else 0) for k in
		         ("reception_tariff", "reception_discount_amount")):
			_no_custom_price()
		return
	_check_reception_amount(doc.property, doc.get("reception_discount_amount"),
	                        old.get("reception_discount_amount") if old else 0)
	code = room_code(doc.property, doc.room_type)
	eligible = code in RECEPTION_CODES
	covered = eligible_stay(code, doc.check_in_date, doc.check_out_date)
	if old and old.get("reception_tariff") and not covered:
		doc.reception_tariff = doc.reception_discount_amount = 0
	if not eligible:
		if doc.get("reception_tariff") or doc.get("reception_discount_amount"):
			_no_custom_price()
		return
	if flt(doc.get("over_capacity_charge")) < 0 and (
			not old or _changed(doc, old, "over_capacity_charge")):
		_no_custom_price()
	if old:
		# Keep the old cap on edits. An already discounted stay can retain its agreed price.
		if (code == "TWN" and _special_double(code) and flt(old.get("reception_tariff") or frappe.db.get_value("Room Type", doc.room_type, "base_price")) == 15000
				and flt(doc.get("reception_discount_amount")) > max(3750, flt(old.get("reception_discount_amount")) if old.room_type == doc.room_type else 0)):
			_no_custom_price()
		if old.status in ("Checked Out", "Cancelled", "No Show") and (
				flt(doc.get("reception_discount_amount")) != flt(old.get("reception_discount_amount"))):
			_no_custom_price()
		if (any(_changed(doc, old, k) for k in ("quote_snapshot", "rate_lock_key"))
				or any(flt(doc.get(k)) != flt(old.get(k)) for k in
				       ("amount_before_tax", "tax_amount", "amount_after_tax", "discount_amount"))
				or _locked_rows(doc) != _locked_rows(old)):
			_no_custom_price()
		if (covered and flt(doc.get("reception_tariff")) != flt(old.get("reception_tariff"))
				and doc.room_type == old.room_type and eligible_stay(code, old.check_in_date, old.check_out_date)):
			_no_custom_price()
		# Non-price edits to historical manual or negotiated stays keep their rate source.
		if (not old.get("reception_tariff") and not doc.get("reception_tariff") and doc.room_type == old.room_type
				and (getdate(doc.check_in_date) < getdate(doc.check_out_date))
				    == (getdate(old.check_in_date) < getdate(old.check_out_date))
				and not doc.get("reception_discount_amount")
				and not any(_changed(doc, old, k) for k in
					("auto_price", "agreed_rate", "rate_plan", "voucher", "company", "group_booking"))):
			return
	plan = doc.get("rate_plan")
	explicit_plan = plan if covered or not _day_plan(doc.property, plan) else None
	if (not cint(doc.auto_price) or flt(doc.get("agreed_rate")) != 0
			or _conflicting_terms(doc.property, doc.room_type, explicit_plan, doc.get("voucher"),
			                      doc.get("company"), doc.get("group_booking"))
			or (not old and doc.get("night_rates"))):
		_no_custom_price()
	if not covered:
		if doc.get("reception_tariff") or doc.get("reception_discount_amount"):
			_no_custom_price()
		return
	same_type = old and old.room_type == doc.room_type
	tariff = (old.get("reception_tariff") if same_type else None) or frappe.db.get_value(
		"Room Type", doc.room_type, "base_price")
	if not old and doc.get("reception_tariff") and flt(doc.reception_tariff) != flt(tariff):
		_no_custom_price()
	amount = doc.get("reception_discount_amount") if not old or same_type else 0
	doc.reception_discount_amount = float(validate_discount_amount(amount, tariff, code))
	doc.reception_tariff = float(tariff)
