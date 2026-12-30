"""One departed open bill. Only the existing allowance and receipt writers post."""
from decimal import Decimal

import frappe
from kamra.authz import assert_property_access, require_perm
from kamra.sarawat_finance_scope import PROPERTY
from kamra.sarawat_stay_allowance import scoped, signed_owner, valid_input

BILL = "FOLIO-2026-00691"
STAY = "RES-2026-00050"
REASON = "تصحيح سعر مجلس 801 بعد المغادرة إلى 9000 ريال"
HELD = "مقدم بلا تسوية بعد انتهاء الإقامة"


class Conflict(ValueError):
	pass


def check(ok, why):
	if not ok:
		raise Conflict(why)


def applies(name, prop):
	return name == BILL and scoped(prop)


def inspect(doc, lock=False):
	from kamra.sarawat_manager import COMPANY, _valid
	from kamra.sarawat_post_audit import _proof
	from kamra_erpnext_integration.folio_allowance import enabled, posted_marker
	from kamra_erpnext_integration.folio_binding import for_folio
	from kamra_erpnext_integration.pos_posting_review import source_key

	check(applies(doc.name, doc.property) and _valid() and doc.reservation == STAY
		and doc.status == "Open" and doc.folio_type == "Guest" and not doc.invoice_number,
		"راجع حالة الحساب والموقع.")
	stay = frappe.db.get_value("Reservation", dict(name=STAY, property=PROPERTY, status="Checked Out"),
		"room", for_update=lock)
	check(stay and str(frappe.db.get_value("Room", stay, "room_number")) == "801"
		and frappe.db.count("Folio", dict(reservation=STAY)) == 1, "راجع ربط المجلس بالمغادرة.")
	check(doc.payments and doc.charges, "راجع رسوم المجلس ومقدمه.")
	pay, room = doc.payments[0], doc.charges[0]
	check(pay.payment_kind == "Advance" and pay.mode == "Cash" and pay.amount == 4000
		and not pay.get("refund_of") and room.charge_type == "Room" and not room.get("reversal_of")
		and room.transaction_code == "1000" and (room.total or room.amount) == 11250,
		"تغيرت الرسوم أو الدفعة المقدمة.")

	def marker(key, field, **filters):
		return frappe.db.get_value("Kamra Posting Record", dict(company=COMPANY, source_property=PROPERTY,
			source_key=source_key(COMPANY, PROPERTY, key), **filters), field, for_update=lock)

	journal = marker("held-receipt:" + pay.name, "journal_entry", status="Posted")
	check(journal == "ACC-JV-2026-00086", "راجع قيد المقدم الأصلي.")
	entry = frappe._dict(name=pay.name, amount=pay.amount, folio=BILL, posting_date=pay.posting_date,
		status="Checked Out", balance=doc.balance, stay=STAY)
	proof = _proof(dict(company=COMPANY, prop=PROPERTY, day=pay.posting_date), [entry]).get(pay.name)
	check(proof in (HELD, "matched"), "لم تتطابق قيود المقدم مع دفتر الأستاذ.")
	applied = proof == "matched"
	check(applied or not marker("applied-advance:" + pay.name, "name"), "راجع قيد تسوية سابق.")
	check(frappe.db.exists("Folio Ledger Entry", dict(source_doctype="Folio Payment", source_name=pay.name,
		folio=BILL, ledger="Guest", credit=4000)), "المقدم مثبت لكن ربطه بدفتر النزيل يحتاج مراجعة.")
	invoice = marker("folio-charge:" + room.name, "sales_invoice", review_reason=BILL,
		status=["in", ["Invoiced", "Posted"]])
	binding = for_folio(doc)
	check(invoice and binding and binding.get("customer") and enabled(PROPERTY, BILL),
		"راجع فاتورة ERPNext وربط العميل وصلاحية الخصم.")
	outstanding = frappe.db.get_value("Sales Invoice", dict(name=invoice, company=COMPANY, docstatus=1,
		is_return=0, customer=binding.get("customer"), currency="YER", grand_total=11250),
		"outstanding_amount", for_update=lock)
	check(len(doc.charges) in (1, 2) and len(doc.payments) in (1, 2), "توجد حركات إضافية.")
	discount = len(doc.charges) == 2
	paid = len(doc.payments) == 2
	requests = frappe.get_all("Allowance Request", filters=dict(folio=BILL, status=["in", ["Pending","Approved"]]),
		fields=["status", "amount", "serial", "reason"])
	check(len(requests) == int(discount), "راجع طلبات الخصم السابقة.")
	if discount:
		row, req = doc.charges[1], requests[0]
		check(row.amount == -2250 and req.amount == 2250 and req.status == "Approved" and req.reason == REASON
			and req.serial and req.serial == row.allowance_serial and posted_marker(COMPANY, PROPERTY, BILL, row),
			"تعذرت مطابقة سند الخصم مع ERPNext.")
	tx = frappe.get_all("Cashier Transaction", filters=dict(property=PROPERTY, folio=BILL, kind="Payment",
		amount=5000), pluck="name")
	check(len(tx) == int(paid), "راجع سندات الخمسة آلاف قبل التحصيل.")
	if paid:
		pe = marker("folio-receipt:" + tx[0], "payment_entry", status="Posted")
		check(discount and applied and doc.payments[1].payment_kind == "Payment" and doc.payments[1].amount == 5000
			and pe and frappe.db.exists("Payment Entry", dict(name=pe, company=COMPANY, docstatus=1, paid_amount=5000))
			and frappe.db.exists("Payment Entry Reference", dict(parent=pe, reference_doctype="Sales Invoice",
				reference_name=invoice, allocated_amount=5000)), "راجع السند وتخصيص المقدم في ERPNext.")
	total = 9000 if discount else 11250
	due = total - 4000 - (5000 if paid else 0)
	check(doc.grand_total == total and doc.balance == due and outstanding == due + (0 if applied else 4000),
		"الرصيد لا يطابق فاتورة ERPNext. راجع أي تسوية سابقة.")
	return dict(ready=not discount, due=due, note=f"ERPNext · {invoice} · {journal} · " + (
		"تمت تسوية مقدم 4,000 ريال." if applied else "مقدم 4,000 ريال مثبت بانتظار التسوية عند تسجيل الدفعة الأخيرة."))


def verified(doc):
	try:
		return inspect(doc, True)
	except Conflict as err:
		frappe.throw(str(err))


def owner():
	from kamra.api import _may_approve_allowance
	assert_property_access(PROPERTY)
	if not signed_owner(PROPERTY, frappe.session.user) or not _may_approve_allowance(PROPERTY):
		frappe.throw("للمالك فقط.", frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def preview(folio: str):
	owner()
	if folio != BILL:
		frappe.throw("حساب غير مطابق.")
	try:
		return inspect(frappe.get_doc("Folio", BILL))
	except Conflict as err:
		return dict(ready=False, note=str(err))


def approve(doc, amount, tax, reason, pin, code):
	from kamra.api import _post_allowance
	from kamra.authz import verify_supervisor
	owner()
	if (code or reason != REASON or not valid_input(amount, tax, reason) or Decimal(str(amount)) != 2250
			or not verified(doc)["ready"]):
		frappe.throw("راجع مبلغ الخصم وسنداته. لا تكرر الاعتماد.")
	actor = verify_supervisor(PROPERTY, frappe.session.user, pin)
	serial = _post_allowance(BILL, 2250, REASON, 0, actor)
	if not serial or verified(frappe.get_doc("Folio", BILL, for_update=True))["due"] != 5000:
		frappe.throw("تعذرت مطابقة الخصم.")
	return dict(ok=True, folio=BILL, approved_by=actor, serial=serial)


def before_payment(doc, sess, kind, amount, fx, day):
	from kamra.authz import is_agent_identity
	till = sess and frappe.db.get_value("Cashier Session", dict(name=sess, user=frappe.session.user,
		property=PROPERTY, business_date=day, status="Open"), "cashier", for_update=True)
	if (not till or is_agent_identity() or getattr(frappe.flags, "kamra_agent_call", False)
			or not frappe.db.exists("Cashier", dict(name=till, property=PROPERTY, cashier_id="AYMEN",
				user=frappe.session.user, disabled=0))):
		frappe.throw("يسجل أيمن المبلغ في وردية يوم العمل الحالي فقط.", frappe.PermissionError)
	if kind != "Payment" or fx or Decimal(str(amount)) != 5000 or verified(doc)["due"] != 5000:
		frappe.throw("بعد اعتماد فارس فقط، سجّل المبلغ المستلم 5,000 ريال مرة واحدة.")
