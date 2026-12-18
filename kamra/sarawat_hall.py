"""Hall rental with the native Venue Booking sheet and numbered banquet receipts."""

from datetime import date, time
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from uuid import UUID
import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from kamra.authz import require_perm
from kamra.banquet import _record_receipt
from kamra.kamra.doctype.venue_booking.venue_booking import SESSIONS
from kamra.sarawat_retail import hall_rental_enabled, OFFICIAL_SITE, official_hall


def _require_profile():
	if not hall_rental_enabled():
		frappe.throw(_("Hall rental is unavailable for this site."), frappe.PermissionError)


def _booking_access(property, venue=None, deposit=0):
	_require_profile()
	if frappe.local.site != OFFICIAL_SITE:
		return
	from kamra.authz import assert_property_access
	assert_property_access(property)
	if "kamra_erpnext_integration" not in frappe.get_installed_apps():
		frappe.throw(_("Hall rental is unavailable for this site."), frappe.PermissionError)
	from kamra_erpnext_integration.hall_finance import scope
	target = frappe._dict(property=property, venue=venue or official_hall(), creation=now_datetime())
	if not scope(target):
		frappe.throw(_("Hall rental is unavailable for this site."), frappe.PermissionError)
	if _money(deposit or 0):
		frappe.throw(_("Record payments separately from the saved hall booking."))


def _money(value):
	try:
		result = Decimal(str(value))
		if not result.is_finite() or not 0 <= result < 10**12 or result != result.quantize(Decimal("0.01")):
			raise ValueError
	except (ValueError, InvalidOperation):
		frappe.throw(_("Enter a valid amount with at most two decimal places."))
	return result


def _cents(value):
	return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _attendance(value):
	if value in (None, ""):
		return 0
	try:
		count = int(str(value))
		if not 0 <= count <= 2147483647:
			raise ValueError
	except (TypeError, ValueError):
		frappe.throw(_("The attendee count must be a whole number of zero or more."))
	return count


def _contact(value):
	value = (value or "").strip()
	if not value or len(value) > 140:
		frappe.throw(_("Enter the booking contact's name (up to 140 characters)."))
	return value


def _slot(event_date, session, start_time, end_time):
	try:
		day = date.fromisoformat(str(event_date))
		if session not in SESSIONS:
			raise ValueError
		if session == "Custom Hours":
			start = time.fromisoformat(str(start_time))
			end = time.fromisoformat(str(end_time))
			if start == end or start.tzinfo or end.tzinfo:
				raise ValueError
			return dict(event_date=day.isoformat(), session=session,
			            start_time=start.isoformat(), end_time=end.isoformat())
	except ValueError:
		frappe.throw(_("Enter a valid booking date and session or start and end times."))
	return dict(event_date=day.isoformat(), session=session)


def _locked_booking(function):
	# The legacy retail profile is deliberately unchanged. The UAT and clean
	# official sites use the integration's strict, opt-in booking scope instead.
	# Never authorize generic banquet records or fall back to the old profile.
	scoped_site = getattr(frappe.local, "site", None) in (
		"sarawatpark-test.nvi.frappe.cloud", "sarawatpark-official.nvi.frappe.cloud",
	)
	if not scoped_site:
		_require_profile()
	property = frappe.db.get_value("Venue Booking", function, "property")
	if not property:
		frappe.throw(_("Booking not found."), frappe.DoesNotExistError)
	if scoped_site:
		from kamra.authz import assert_property_access
		assert_property_access(property)
	frappe.db.get_value("Property", property, "name", for_update=True)
	doc = frappe.get_doc("Venue Booking", function, for_update=True)
	if scoped_site:
		doc.check_permission("read")
		if "kamra_erpnext_integration" not in frappe.get_installed_apps():
			frappe.throw(_("Hall rental is unavailable for this site."), frappe.PermissionError)
		from kamra_erpnext_integration.hall_finance import scope
		if not scope(doc):
			frappe.throw(_("Hall rental is unavailable for this site."), frappe.PermissionError)
	return doc


def _request_key(action, request_id):
	try:
		token = str(UUID(str(request_id)))
	except ValueError:
		frappe.throw(_("A request identifier is required."))
	return "hall-" + sha256(f"{frappe.session.user}|{action}|{token}".encode()).hexdigest()


def _request(action, request_id, fields):
	key = _request_key(action, request_id)
	digest = sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()
	row = frappe.db.get_value("Agent Action Log", key,
	                          ["reference_name", "after_snapshot"], as_dict=True, for_update=True)
	previous = None
	if row:
		previous = json.loads(row.after_snapshot)
		if previous["digest"] != digest:
			frappe.throw(_("This request was already used with different booking details."))
		previous["function"] = row.reference_name
	return key, digest, previous


def _remember(doc, action, key, digest, receipt):
	frappe.get_doc({
		"doctype": "Agent Action Log", "action_type": action, "agent_name": "human",
		"actor": frappe.session.user, "property": doc.property, "action_channel": "Desk",
		"reference_doctype": doc.doctype, "reference_name": doc.name, "executed_at": now_datetime(),
		"after_snapshot": json.dumps({"digest": digest, "receipt": receipt}),
	}).insert(ignore_permissions=True, set_name=key)


def _result(doc, receipt=None):
	return dict(function=doc.name, status=doc.status, grand_total=doc.grand_total,
	            received=doc.advance_received or 0, balance_due=doc.balance_due, receipt=receipt)


def _venue(property, venue):
	row = frappe.db.get_value("Venue", {"property": property, "name": venue, "disabled": 0},
	                         ["venue_name", "gst_rate"], as_dict=True)
	if not row:
		frappe.throw(_("Choose an active hall belonging to this property."))
	return row


def _add_charge(doc, venue, agreed):
	rate = Decimal(str(venue.gst_rate or 0))
	if not rate.is_finite() or rate < 0:
		frappe.throw(_("Check the hall's configured tax rate."))
	net = agreed / (1 + rate / 100)
	doc.append("items", dict(item_type="Venue Rental", item_name=venue.venue_name, uom="Lot",
	                         qty=1, rate=float(net), list_rate=float(net), chargeable=1,
	                         gst_rate=float(rate), tax_exempt=int(rate == 0)))


def _check_total(doc, expected):
	if _cents(doc.grand_total) != expected:
		frappe.throw(_("The booking total has changed. Review its pricing before continuing."))


def _take_payment(doc, amount, mode, kind, reference):
	if doc.status not in ("Confirmed", "Completed") or doc.posted_to_folio:
		frappe.throw(_("Payments cannot be recorded on this booking."))
	if not mode or not 0 < amount <= _cents(doc.balance_due):
		frappe.throw(_("Choose a payment mode and an amount within the outstanding balance."))
	if doc.advance_received and not doc.receipts:
		frappe.throw(_("Reconcile the existing advance with its receipt before recording another payment."))
	total = _cents(doc.grand_total)
	paid = _cents(doc.advance_received)
	# Legacy bookings can already carry an agreed installment schedule.
	matching = [term.name for term in doc.payment_terms
	            if term.status in ("Pending", "Overdue") and _cents(term.amount) == amount]
	settle_term = matching[0] if len(matching) == 1 else None
	receipt = _record_receipt(doc, float(amount), mode, kind, reference, settle_term=settle_term)["receipt"]
	_check_total(doc, total)
	if _cents(doc.advance_received) != paid + amount:
		frappe.throw(_("The saved payment does not match the existing receipt balance."))
	return receipt


@frappe.whitelist()
@require_perm("Venue Booking", "manage_functions")
def recover_booking(property: str, request_id: str):
	"""Recover this operator's committed booking after a lost response."""
	_booking_access(property)
	key = _request_key("hall_booking", request_id)
	# A browser can reload before a previously submitted booking finishes.
	frappe.db.get_value("Property", property, "name", for_update=True)
	booking = frappe.db.get_value("Agent Action Log",
	                              {"name": key, "property": property, "actor": frappe.session.user,
	                               "action_type": "hall_booking"}, "reference_name", for_update=True)
	return {"function": booking}


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def create_booking(property: str, venue: str, event_date: str, session: str,
                   customer_name: str, request_id: str, agreed_total=None, deposit=0,
                   attendees=None, customer_phone=None, start_time=None, end_time=None,
                   mode=None, reference=None):
	_booking_access(property, venue, deposit)
	slot = _slot(event_date, session, start_time, end_time)
	frappe.db.get_value("Property", property, "name", for_update=True)
	place = _venue(property, venue)
	total = _money(agreed_total) if agreed_total not in (None, "") else Decimal(0)
	advance = _money(deposit or 0)
	if advance and not frappe.has_permission("Venue Booking", "bill_functions", ignore_share_permissions=True):
		frappe.throw(_("Permission to collect booking payments is required."), frappe.PermissionError)
	if advance > total:
		frappe.throw(_("The deposit cannot exceed the agreed total."))
	details = dict(property=property, venue=venue, customer_name=_contact(customer_name),
	               customer_phone=(customer_phone or "").strip(), attendees=_attendance(attendees), **slot)
	key, digest, previous = _request("hall_booking", request_id, dict(details, total=float(total),
	                                 advance=float(advance), mode=mode or "", reference=reference or ""))
	if previous:
		return _result(frappe.get_doc("Venue Booking", previous["function"], for_update=True), previous["receipt"])
	doc = frappe.get_doc(dict(doctype="Venue Booking", status="Confirmed", event_type="Wedding",
	                          hall_deal="Hall rent only", **details))
	if total:
		_add_charge(doc, place, total)
	doc.insert(ignore_permissions=True)
	_check_total(doc, total)
	receipt = _take_payment(doc, advance, mode, "Advance", reference) if advance else None
	_remember(doc, "hall_booking", key, digest, receipt)
	return _result(doc, receipt)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def record_payment(function: str, amount, mode: str, request_id: str, reference=None):
	doc = _locked_booking(function)
	amount = _money(amount)
	key, digest, previous = _request("hall_payment", request_id, dict(function=function, amount=float(amount),
	                                 mode=mode, reference=reference or ""))
	if previous:
		return _result(doc, previous["receipt"])
	receipt = _take_payment(doc, amount, mode, "Payment", reference)
	_remember(doc, "hall_payment", key, digest, receipt)
	return _result(doc, receipt)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def confirm_booking(function: str):
	doc = _locked_booking(function)
	if doc.status == "Confirmed":
		return _result(doc)
	if doc.status not in ("Enquiry", "Tentative"):
		frappe.throw(_("Only an enquiry or tentative booking can be confirmed."))
	total = _cents(doc.grand_total)
	doc.status = "Confirmed"
	doc.save(ignore_permissions=True)
	_check_total(doc, total)
	return _result(doc)


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "manage_functions")
def update_booking(function: str, customer_name=None, customer_phone=None, attendees=None,
                   event_date=None, session=None, start_time=None, end_time=None, agreed_total=None):
	doc = _locked_booking(function)
	if doc.status not in ("Enquiry", "Tentative", "Confirmed") or doc.posted_to_folio:
		frappe.throw(_("This booking can no longer be edited."))
	total = _cents(doc.grand_total)
	if agreed_total is not None:
		if total or doc.items or doc.receipts or doc.advance_received or doc.payment_terms:
			frappe.throw(_("This booking already has pricing or payment records."))
		total = _money(agreed_total)
		if not total:
			frappe.throw(_("Enter the agreed rental amount."))
		_add_charge(doc, _venue(doc.property, doc.venue), total)
	if customer_name is not None:
		doc.customer_name = _contact(customer_name)
	if customer_phone is not None:
		doc.customer_phone = customer_phone.strip()
	if attendees is not None:
		doc.attendees = _attendance(attendees)
	if any(value is not None for value in (event_date, session, start_time, end_time)):
		if doc.end_date and doc.end_date != doc.event_date:
			frappe.throw(_("Keep the dates of a multi-day booking when updating its details."))
		doc.update(_slot(event_date or doc.event_date, session or doc.session,
		                 start_time or doc.start_time, end_time or doc.end_time))
		if doc.end_date:
			doc.end_date = doc.event_date
	doc.save(ignore_permissions=True)
	_check_total(doc, total)
	return _result(doc)


def wallet_breakdown(property, start, end, rooms):
	"""Detail only. A posted transfer key contributes once, even across joins."""
	from kamra.sarawat_retail import official_hall
	result = {name: dict(values) for name, values in rooms.items()}
	venue = official_hall()
	if not venue or property != frappe.conf.get("kamra_finance_property"):
		return result
	# Bind each receipt to its immutable posting key. Free-form remarks are
	# not an accounting identifier and can change independently of a receipt.
	from kamra_erpnext_integration.hall_finance import key
	company = frappe.conf.get("kamra_finance_company")
	rows = frappe.db.sql("""
		SELECT ct.name AS txn, ct.session, ct.amount, r.reference_key,
		       r.provider AS wallet_code, br.name AS receipt, br.parent AS event_id,
		       p.source_key AS posting_key
		FROM `tabCashier Transaction` ct
		JOIN `tabBanquet Receipt` br ON br.reference = ct.reference
		 AND br.parenttype = 'Venue Booking' AND br.parentfield = 'receipts'
		 AND br.amount = ct.amount AND br.mode = ct.mode AND br.received_by = ct.posted_by
		JOIN `tabVenue Booking` b ON b.name = br.parent
		 AND b.property = ct.property AND b.venue = %(venue)s
		JOIN `tabKamra Transfer Review` r
		  ON r.property = ct.property AND r.source_event = br.parent
		 AND r.reference = ct.reference AND r.amount = ct.amount AND r.collector = ct.posted_by
		 AND r.status = 'Approved' AND r.reviewer <> r.collector AND r.currency = 'YER'
		JOIN `tabKamra Posting Record` p ON p.transfer_key = r.reference_key
		 AND p.company = %(company)s AND p.source_property = ct.property
		 AND p.status = 'Posted' AND p.posting_date = ct.business_date
		JOIN `tabJournal Entry` j ON j.name = p.journal_entry AND j.docstatus = 1 AND j.company = p.company
		WHERE ct.property = %(property)s AND ct.business_date BETWEEN %(start)s AND %(end)s
		  AND ct.kind = 'Payment' AND ct.mode = 'Bank Transfer' AND ct.amount > 0
		  AND COALESCE(ct.folio, '') = '' AND COALESCE(ct.pos_order, '') = ''
		  AND ct.notes = CONCAT('Hall receipt: ', br.parent, ' / ', br.name)
	""", dict(property=property, start=start, end=end, venue=venue, company=company), as_dict=True)
	seen = {}
	for row in rows:
		code = str(row.wallet_code or "").strip().upper()
		if (not row.reference_key or code not in ("JIB", "KURAIMI", "ONE_CASH")
			or row.posting_key != key(company, property, row.event_id, "receipt:" + row.receipt)):
			frappe.throw(_("Hall transfer requires reconciliation."))
		identity = (row.txn, row.session, code, row.amount)
		if row.reference_key in seen:
			if seen[row.reference_key] != identity:
				frappe.throw(_("Conflicting hall transfers require reconciliation."))
			continue
		seen[row.reference_key] = identity
		values = result.setdefault(row.session, {})
		values[code] = float(_cents(values.get(code)) + _cents(row.amount))
	return result


@frappe.whitelist(methods=["POST"])
@require_perm("Venue Booking", "bill_functions")
def close_paid_rental(function: str, expected_total):
	"""Only settle a completed service against previously posted receipts."""
	if frappe.local.site != OFFICIAL_SITE or not official_hall():
		frappe.throw(_("Hall rental unavailable."), frappe.PermissionError)
	doc = _locked_booking(function)
	from kamra.banquet import close_out
	from kamra.business_date import get_business_date
	from kamra_erpnext_integration.hall_finance import scope, _marker, _original
	from kamra_erpnext_integration.hall_review import _reviewer
	from frappe.utils import getdate
	cfg = scope(doc)
	if not cfg or not _reviewer(frappe.session.user, cfg):
		frappe.throw(_("Finance review required."), frappe.PermissionError)
	total = _money(expected_total)
	if (doc.status != "Confirmed" or doc.closed_out_on or doc.folio or doc.posted_to_folio
			or getdate(doc.end_date or doc.event_date) >= getdate(get_business_date(doc.property))
			or total <= 0 or _cents(doc.grand_total) != total or _cents(doc.balance_due)
			or _cents(doc.deposit_held) or _cents(doc.advance_received) != total
			or not doc.receipts or sum(_cents(r.amount) for r in doc.receipts) != total
			or _marker(cfg, doc, "invoice")):
		frappe.throw(_("Refresh and verify the completed rental and its payments."))
	for row in doc.receipts:
		_original(cfg, doc, row)
	result = close_out(function=function, refund_deposit=0)
	invoice = _marker(cfg, doc, "invoice")
	if (not invoice or not invoice.sales_invoice or result.get("status") != "Completed"
			or _cents(result["grand_total"]) != total or _cents(result["balance_due"])
			or not frappe.db.exists("Sales Invoice", {"name": invoice.sales_invoice,
				"docstatus": 1, "outstanding_amount": 0, "grand_total": total})
			or not all(_marker(cfg, doc, "apply:" + row.name) for row in doc.receipts)):
		frappe.throw(_("Hall invoice settlement could not be verified."))
	return {"invoice": invoice.sales_invoice}
