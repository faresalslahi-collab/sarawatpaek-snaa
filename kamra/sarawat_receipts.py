"""One public number per original payment, independent of accounting mirrors."""
import frappe

from kamra.sarawat_outlet import personal_or_permission
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_hall_serial import REGISTRY, _allocate, _lock


def _active(prop):
	return getattr(frappe.local, "site", None) == OFFICIAL and prop == PROPERTY


def _eligible(p):
	return (p.payment_kind in ("Payment", "Advance", "Security Deposit")
		and (p.amount or 0) > 0 and p.mode not in ("Company Credit", "OTA Prepaid")
		and not (p.idempotency_key or "").lower().startswith("banquet:"))


def _reversed(rows):
	return {r.refund_of for r in rows if r.refund_of and (r.amount or 0) < 0}


def _new(doc):
	# Re-saving a folio (e.g. during audit) must not issue another number.
	if doc.doctype == "Folio":
		if not doc.reservation:
			return []
		before = doc.get_doc_before_save()
		old = {p.name for p in before.payments} if before else set()
		reversed_ids = _reversed(doc.payments)
		return [("FP-" + p.name, "F-" + doc.name, p.posting_date or str(p.creation)[:10])
			for p in doc.payments if p.name not in old | reversed_ids and _eligible(p)]
	if doc.doctype == "Cashier Transaction":
		# A table, split tender or several QR tickets may all refer to one paid order.
		if doc.kind == "Payment" and doc.pos_order and not doc.folio and (doc.amount or 0) > 0:
			if frappe.db.exists("POS Order", dict(name=doc.pos_order, property=PROPERTY,
					paid=1, status="Delivered")):
				key = "POS-" + doc.pos_order
				return [(key, key, doc.business_date or str(doc.creation)[:10])]
	elif doc.doctype == "Recreation Visit" and doc.payment_mode == "Cash" and (doc.amount or 0) > 0:
		return [("RV-" + doc.name, "RV-" + doc.name, str(doc.started_at or doc.creation)[:10])]
	elif doc.doctype == "Recreation Membership" and doc.paid and (doc.amount or 0) > 0:
		return [("RM-" + doc.name, "RM-" + doc.name, str(doc.creation)[:10])]
	return []


def assign(doc, method=None):
	if not _active(doc.property):
		return
	items = _new(doc)
	if items:
		_lock()
		for item in items:
			_allocate(*item)


def backfill():
	"""Migration allocates metadata only. Never save or re-submit a source document."""
	if not _active(PROPERTY):
		return
	_lock()
	rows = frappe.db.sql("""
		SELECT src.receipt_key, src.source_id, src.received FROM (
			SELECT CONCAT('FP-',p.name) receipt_key, CONCAT('F-',f.name) source_id,
				COALESCE(p.posting_date,DATE(p.creation)) received, p.creation created
			FROM `tabFolio Payment` p JOIN `tabFolio` f ON p.parent=f.name
			WHERE f.property=%(prop)s AND COALESCE(f.reservation,'')<>''
				AND p.parenttype='Folio' AND p.parentfield='payments'
				AND p.payment_kind IN ('Payment','Advance','Security Deposit') AND p.amount>0
				AND COALESCE(p.mode,'') NOT IN ('Company Credit','OTA Prepaid')
				AND SUBSTR(LOWER(COALESCE(p.idempotency_key,'')),1,8)<>'banquet:'
				AND NOT EXISTS (SELECT 1 FROM `tabFolio Payment` rev
					WHERE rev.parent=f.name AND rev.refund_of=p.name AND rev.amount<0)
			UNION ALL
			SELECT CONCAT('POS-',o.name),CONCAT('POS-',o.name),
				MIN(COALESCE(c.business_date,DATE(c.creation))),MIN(c.creation)
			FROM `tabPOS Order` o JOIN `tabCashier Transaction` c ON c.pos_order=o.name AND c.property=o.property
			WHERE o.property=%(prop)s AND o.status='Delivered' AND o.paid=1
				AND c.kind='Payment' AND c.amount>0 AND COALESCE(c.folio,'')=''
			GROUP BY o.name
			UNION ALL
			SELECT CONCAT('RV-',name),CONCAT('RV-',name),DATE(COALESCE(started_at,creation)),creation
			FROM `tabRecreation Visit` WHERE property=%(prop)s AND payment_mode='Cash' AND amount>0
			UNION ALL
			SELECT CONCAT('RM-',name),CONCAT('RM-',name),DATE(creation),creation
			FROM `tabRecreation Membership` WHERE property=%(prop)s AND paid=1 AND amount>0
		) src LEFT JOIN `tabSarawat Hall Serial` n ON n.name=src.receipt_key
		WHERE n.name IS NULL ORDER BY src.received,src.created,src.receipt_key
	""", {"prop": PROPERTY})
	for row in rows:
		_allocate(*row)


def receipt_words(value):
	from kamra.localization.words import amount_in_words
	return amount_in_words(value, "YER")


def decorate_folio(data, res):
	if not res or not _active(res.property) or not data.get("payments"):
		return data
	from kamra.sarawat_reception_discount import MAJLIS_CODES
	code = frappe.db.get_value("Room Type", res.room_type, "room_type_code")
	title = "إيجار مجلس" if code in MAJLIS_CODES else "إقامة"
	unit = frappe.db.get_value("Room", res.room, "room_number") if res.room else None
	numbers = {r.name:r.serial_no for r in frappe.get_all(REGISTRY,
		filters={"booking":"F-" + data["name"]}, fields=["name","serial_no"], limit_page_length=0)}
	rows = [frappe._dict(p) for p in data["payments"]]
	rev = _reversed(rows)
	for original, p in zip(data["payments"], rows):
		serial = numbers.get("FP-" + p.name)
		if serial and p.name not in rev and _eligible(p):
			original.update(dict(serial_no=serial, receipt_activity=title, receipt_unit=unit, receipt_words=receipt_words(p.amount)))
	if data.get("status") == "Closed":
		from kamra_erpnext_integration.closed_room_cash import CASES, posted
		if data["name"] in CASES:
			from kamra.sarawat_correction_view import folio_summary
			pairs = [p for p in posted() if p["stay"] == data.get("reservation")]
			data["correction"] = folio_summary(data, pairs, CASES[data["name"]][1])
	return data


def pos_number(doc):
	if _active(doc.property) and doc.paid and doc.status == "Delivered":
		return frappe.db.get_value(REGISTRY, "POS-" + doc.name, "serial_no")


def recreation_number(doc):
	if _active(doc.property):
		key = ("RV-" if doc.doctype == "Recreation Visit" else "RM-") + doc.name
		return frappe.db.get_value(REGISTRY, key, "serial_no")


@frappe.whitelist(methods=["POST"])
@personal_or_permission("view_tills")
def order_slip(order: str, invoice: int = 0):
	"""Read an existing paid order only. No free-form reference, user or guest data."""
	from kamra.sarawat_room_alerts import is_monitor_owner
	from kamra.authz import is_agent_identity
	if (not _active(PROPERTY) or not isinstance(order, str) or not order or len(order)>140
			or is_agent_identity() or frappe.flags.get("kamra_agent_call")):
		frappe.throw("السند غير متاح.", frappe.PermissionError)
	from kamra_erpnext_integration.official_counters import activity_of
	from kamra.sarawat_reception import limited
	rows = frappe.db.sql("""SELECT n.serial_no, o.outlet, o.payment_mode, o.paid_amount,
		c.business_date, c.mode, c.amount, c.posted_by
		FROM `tabPOS Order` o JOIN `tabCashier Transaction` c ON c.pos_order=o.name AND c.property=o.property
		JOIN `tabSarawat Hall Serial` n ON n.name=CONCAT('POS-',o.name)
		WHERE o.name=%s AND o.property=%s AND o.status='Delivered' AND o.paid=1
			AND c.kind='Payment' AND COALESCE(c.folio,'')=''
		ORDER BY c.creation,c.name""", (order, PROPERTY), as_dict=True)
	if not rows or (not is_monitor_owner(frappe.session.user)
			and any(r.posted_by != frappe.session.user for r in rows)):
		frappe.throw("السند غير متاح.", frappe.PermissionError)
	row = rows[0]
	activity = activity_of(row.outlet)
	if limited() and activity != "admission":
		frappe.throw("السند غير متاح.", frappe.PermissionError)
	amount = sum(r.amount for r in rows)
	if amount <= 0 or (row.paid_amount and round(amount,2) != round(row.paid_amount,2)):
		frappe.throw("راجع مطابقة سند التحصيل.")
	title = {"admission":"تذاكر المجالس","shisha":"الشيش","grocery":"البقالة"}.get(activity, "نقطة البيع")
	result = dict(number=row.serial_no, day=str(row.business_date), title=title, source=order,
		method=row.payment_mode or row.mode, amount=amount, words=receipt_words(amount))

	if invoice:
		from kamra.pos import _bill_data
		doc = frappe.get_doc("POS Order", order)
		bill = _bill_data(doc)
		result.update(total=bill["grand_total"], discount=bill["discount_amount"] or 0,
			refunded=doc.refunded_amount or 0, words=receipt_words(bill["grand_total"]),
			tax=sum(part["amount"] for part in bill["tax_parts"]), levy=(bill["levy"] or {}).get("amount", 0),
			items=[dict(name=i["item_name"], qty=i["qty"], rate=i["rate"], total=i["amount"])
				for i in bill["items"]])
	return result
