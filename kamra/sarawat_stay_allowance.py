"""Owner-reviewed concessions for active guest stays, through the standard allowance API."""
from decimal import Decimal, InvalidOperation

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def scoped(prop):
	return frappe.local.site == OFFICIAL and prop == PROPERTY


def signed_owner(prop, actor):
	from kamra.authz import is_agent_identity
	from kamra.sarawat_room_alerts import is_monitor_owner
	return (scoped(prop) and actor == frappe.session.user and is_monitor_owner(actor)
	        and not is_agent_identity() and not getattr(frappe.flags, "kamra_agent_call", False))


def valid_input(amount, tax, reason):
	try:
		number = Decimal(str(amount))
		return (number.is_finite() and 0 < number < 10**10 and number == number.quantize(Decimal("0.01"))
		        and Decimal(str(tax)) == 0 and isinstance(reason, str) and 0 < len(reason.strip()) <= 180
		        and "عكس قبض غير مستلم" not in reason)
	except InvalidOperation:
		return False


def reception_request(args):
	from kamra.authz import is_agent_identity
	from kamra.sarawat_reception import limited, scope
	if not limited() or "Front Desk" not in frappe.get_roles() or is_agent_identity() or getattr(
			frappe.flags, "kamra_agent_call", False):
		return False
	name = args.get("folio")
	if not isinstance(name, str) or not name or args.get("reason_code"):
		return False
	if not valid_input(args.get("amount"), args.get("gst_rate", 0), args.get("reason")):
		return False
	return bool(scope(PROPERTY) and frappe.db.exists("Folio", dict(name=name, property=PROPERTY,
		folio_type="Guest", status="Open", reservation=["is", "set"], invoice_number=["is", "not set"])))


def check_bill(doc, amount, deciding=False):
	from kamra.sarawat_departures import estimate
	if not (doc.property == PROPERTY and doc.status == "Open" and doc.folio_type == "Guest"
	        and doc.reservation and not doc.invoice_number):
		frappe.throw("يلزم حساب إقامة مفتوح.")
	stay = frappe.get_doc("Reservation", doc.reservation, for_update=True)
	if stay.property != doc.property or stay.status != "Checked In" or not stay.room or stay.group_booking:
		frappe.throw("راجع الإقامة النشطة والغرفة قبل طلب الخصم.")
	if frappe.db.count("Folio", dict(property=PROPERTY, reservation=stay.name, status="Open")) != 1:
		frappe.throw("راجع توزيع الفواتير قبل تقديم الخصم.")
	due = estimate(stay).get("due")
	if due is None or not 0 < Decimal(str(amount)) <= Decimal(str(due)):
		frappe.throw("الخصم يتجاوز المتبقي المتوقع أو تعذر التحقق منه. راجع الحساب دون تحصيل جديد.")
	if deciding and not any(c.charge_type == "Room" and not c.get("reversal_of") for c in doc.charges):
		frappe.throw("الطلب محفوظ. انتظر إثبات رسم الإقامة وربطه بفاتورة ERPNext قبل الاعتماد. لا تسجّل دفعة.")


def check_request(doc, amount, tax, reason, code):
	from kamra.sarawat_reception import limited
	if not scoped(doc.property) or doc.folio_type != "Guest":
		return
	if "عكس قبض غير مستلم" in reason:
		from kamra.sarawat_reception import _pending_correction
		if not _pending_correction(dict(folio=doc.name, amount=amount, gst_rate=tax, reason=reason)):
			frappe.throw("عكس القبض له مسار مستقل.")
		return
	if not valid_input(amount, tax, reason) or (limited() and code):
		frappe.throw("يلزم مبلغ صحيح وسبب واضح للخصم.")
	check_bill(doc, amount)
	if frappe.db.get_value("Allowance Request", dict(property=PROPERTY, folio=doc.name,
			status=["in", ["Pending", "Approved"]]), "name", for_update=True):
		frappe.throw("يوجد طلب معلق أو خصم معتمد لهذا الحساب. لا تكرر الإرسال.")
