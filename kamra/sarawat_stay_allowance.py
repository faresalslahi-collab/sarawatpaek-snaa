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
	if deciding:
		if not signed_owner(doc.property, frappe.session.user):
			frappe.throw("اعتماد الخصم للمالك فقط.", frappe.PermissionError)
		if not any(c.charge_type == "Room" and not c.get("reversal_of") for c in doc.charges):
			return _post_current_night(doc, stay, amount, due)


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


def _ensure(ok):
	if not ok:
		frappe.throw("تعذرت مطابقة الليلة والخصم والمقدم. راجع الحساب دون تحصيل جديد.")


def _money(value):
	return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _receipts(bill):
	return sorted((p.name, p.payment_kind, p.mode, p.reference, _money(p.amount)) for p in bill.payments)


def _post_current_night(bill, stay, amount, due):
	"""Called after the owner PIN check with both the request and stay locked."""
	from frappe.utils import getdate, nowdate
	from kamra.business_date import get_business_date
	from kamra.folio import carried_forward_until, post_room_night, save_folios
	from kamra_erpnext_integration.folio_allowance import enabled

	business_day = frappe.db.get_value("Property", PROPERTY, "business_date", for_update=True)
	_ensure(business_day and stay.check_in_date and stay.check_out_date)
	day = getdate(business_day)
	start, end = getdate(stay.check_in_date), getdate(stay.check_out_date)
	cutoff = carried_forward_until(stay.name)
	_ensure(str(day) == str(get_business_date(PROPERTY)) and day <= getdate(nowdate())
	        and (start <= day < end or (stay.get("is_day_use") and start == end == day))
	        and (not cutoff or getdate(cutoff) <= day) and enabled(PROPERTY, bill.name))
	_ensure(not any(c.charge_type in ("Room", "Allowance") or c.get("reversal_of") for c in bill.charges))
	before = _receipts(bill)
	batch = {}
	_ensure(post_room_night(stay, str(day), batch) and set(batch) == {bill.name})
	target = batch[bill.name]
	added = [c for c in target.charges if not c.name]
	_ensure(len(added) == 1 and added[0].charge_type == "Room" and added[0].auto_posted
	        and added[0].reservation == stay.name and str(added[0].posting_date) == str(day)
	        and not _money(added[0].gst_rate) and _money(added[0].amount) >= _money(amount)
	        and _receipts(target) == before)
	save_folios(batch)
	return (day, before, _money(target.grand_total) - _money(amount), _money(due) - _money(amount))


def verify_early_approval(req, context):
	"""Verify the native discount and apply only already recorded, fully matching advances."""
	from kamra.sarawat_departures import estimate
	from kamra_erpnext_integration import folio_allowance, native_cash
	from kamra_erpnext_integration.pos_posting_review import source_key

	day, before, net, remaining = context
	_ensure(req.status == "Approved" and req.serial and signed_owner(req.property, req.decided_by))
	bill = frappe.get_doc("Folio", req.folio, for_update=True)
	stay = frappe.get_doc("Reservation", req.reservation, for_update=True)
	co = frappe.conf.get("kamra_finance_company")
	rooms = [c for c in bill.charges if c.charge_type == "Room"]
	discounts = [c for c in bill.charges if c.get("allowance_serial") == req.serial]
	_ensure(co and bill.property == PROPERTY and bill.reservation == stay.name and bill.status == "Open"
	        and _receipts(bill) == before and _money(bill.grand_total) == net
	        and len(rooms) == len(discounts) == 1 and _money(discounts[0].amount) == -_money(req.amount)
	        and folio_allowance.posted_marker(co, PROPERTY, bill.name, discounts[0]))
	current = estimate(stay).get("due")
	_ensure(current is not None and _money(current) == remaining)
	if (remaining or _money(bill.balance) or not before or len(bill.charges) != 2
	        or any(p.payment_kind != "Advance" or p.get("fx_amount") or _money(p.amount) <= 0
	               for p in bill.payments)):
		return
	marker = frappe.db.get_value("Kamra Posting Record", dict(company=co, source_property=PROPERTY,
		source_key=source_key(co, PROPERTY, "folio-charge:" + rooms[0].name), review_reason=bill.name),
		["name", "sales_invoice", "status"], as_dict=True, for_update=True)
	_ensure(marker and marker.sales_invoice and marker.status == "Invoiced")
	invoice = frappe.get_doc("Sales Invoice", marker.sales_invoice, for_update=True)
	_ensure(invoice.docstatus == 1 and not invoice.is_return and invoice.company == co
	        and str(invoice.posting_date) == str(day) and _money(invoice.outstanding_amount) == net
	        and _money(invoice.grand_total) == net + _money(req.amount)
	        and sum(_money(p.amount) for p in bill.payments) == net)
	with native_cash._posting_identity():
		native_cash._apply_recorded_held_funds(bill, [(marker, invoice)], co, str(day),
			float(net), checkout_advance=True)
	invoice.reload()
	_ensure(invoice.outstanding_amount is not None and not _money(invoice.outstanding_amount))
	frappe.db.set_value("Kamra Posting Record", marker.name, "status", "Posted")


def _notice(request):
	# The rejected checkout rolls back. Keep only a short-lived owner UI signal.
	try:
		frappe.cache.set_value("sarawat:blocked:" + request, 1, expires_in_sec=86400)
	except Exception:
		import logging
		logging.getLogger(__name__).warning("Could not cache pending allowance alert")


def show_blocked_room(row):
	try:
		if row.room and frappe.cache.get_value("sarawat:blocked:" + row.name):
			row.blocked_room = frappe.db.get_value("Room", row.room, "room_number") or row.room
	except Exception:
		import logging
		logging.getLogger(__name__).warning("Could not read pending allowance alert")


def guard_departure(stay):
	if scoped(stay.property) and stay.status == "Checked In":
		request = frappe.db.get_value("Allowance Request", dict(property=PROPERTY,
			reservation=stay.name, status="Pending", kind="Allowance"), "name", for_update=True)
		if request:
			_notice(request)
			frappe.throw("المغادرة متوقفة لحين حسم طلب الخصم المعلّق.")


def guard_pending_cash(doc):
	"""Serialize new guest cash or closure with the signed discount decision."""
	if not scoped(doc.property) or doc.folio_type != "Guest" or not doc.reservation or doc.is_new():
		return
	old = doc.get_doc_before_save()
	if not old or old.status != "Open":
		return
	existing = {p.name for p in old.payments}
	if doc.status != "Closed" and not any(
		p.name not in existing and p.mode == "Cash" and _money(p.amount) > 0
		for p in doc.payments
	):
		return
	frappe.db.get_value("Folio", doc.name, "name", for_update=True)
	request = frappe.db.get_value("Allowance Request", dict(property=PROPERTY, folio=doc.name,
			status="Pending", kind="Allowance"), "name", for_update=True)
	if request:
		if doc.status == "Closed":
			_notice(request)
		frappe.throw("يوجد خصم معلّق. اطلب من المالك حسمه قبل تسجيل النقد أو المغادرة. لا تسجّل مبلغًا لم تستلمه.")
