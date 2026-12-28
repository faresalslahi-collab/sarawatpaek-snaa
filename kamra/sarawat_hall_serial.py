"""Permanent public numbers, never used as receipt or accounting keys."""
from datetime import date

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_retail import official_hall

REGISTRY = "Sarawat Hall Serial"


def _venue():
	if getattr(frappe.local, "site", None) == OFFICIAL:
		return official_hall()


def _scope(doc):
	return doc.property == PROPERTY and doc.venue and doc.venue == _venue()


def _allocate(key, booking, received):
	# Called under the property lock in the same transaction as the receipt.
	existing = frappe.db.get_value(REGISTRY, key, ["booking", "serial_no"], for_update=True)
	if existing:
		if existing[0] != booking:
			frappe.throw("تعذر مطابقة السند بالحجز.")
		return existing[1]
	year = str(date.fromisoformat(str(received)).year)
	rows = frappe.db.sql("""SELECT serial_no FROM `tabSarawat Hall Serial`
		WHERE serial_no LIKE %s ORDER BY serial_no DESC LIMIT 1 FOR UPDATE""", (year + "%",))
	index = int(rows[0][0][4:]) + 1 if rows else 1
	if index > 99999:
		frappe.throw("اكتمل نطاق أرقام سندات القاعة لهذه السنة.")
	number = f"{year}{index:05d}"
	frappe.get_doc(dict(doctype=REGISTRY, receipt_key=key, booking=booking,
		serial_no=number)).insert(ignore_permissions=True)
	return number


def _lock():
	if not frappe.db.get_value("Property", PROPERTY, "name", for_update=True):
		frappe.throw("تعذر تحديد منشأة القاعة.")


def assign(doc, method=None):
	if not doc.receipts or not _scope(doc):
		return
	_lock()
	for row in doc.receipts:
		_allocate(row.name, doc.name, row.receipt_date or str(row.creation)[:10])


def backfill():
	venue = _venue()
	if not venue:
		return
	_lock()
	rows = frappe.db.sql("""SELECT r.name, r.parent, COALESCE(r.receipt_date, DATE(r.creation))
		FROM `tabBanquet Receipt` r JOIN `tabVenue Booking` b ON b.name=r.parent
		LEFT JOIN `tabSarawat Hall Serial` n ON n.name=r.name
		WHERE b.property=%s AND b.venue=%s AND r.parenttype='Venue Booking'
		  AND r.parentfield='receipts' AND n.name IS NULL
		ORDER BY COALESCE(r.receipt_date, DATE(r.creation)), r.creation, r.parent, r.idx, r.name""",
		(PROPERTY, venue))
	for key, booking, received in rows:
		_allocate(key, booking, received)


def numbers(doc):
	if not doc.receipts or not _scope(doc):
		return {}
	return {r.name: r.serial_no for r in frappe.get_all(REGISTRY, filters={"booking": doc.name},
		fields=["name", "serial_no"], limit_page_length=0)}


def printed_number(doc, row):
	if not _scope(doc):
		return row.name
	number = numbers(doc).get(row.name)
	if not number:
		frappe.throw("تعذر قراءة رقم السند. راجع الإدارة ولا تعد التحصيل.")
	return number
