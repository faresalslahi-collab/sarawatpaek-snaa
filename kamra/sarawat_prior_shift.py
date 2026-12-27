"""Fares-only settlement of an existing approved stay transfer. No new review or till."""
from contextvars import ContextVar
from decimal import Decimal
import hashlib
import json

import frappe
from frappe.utils import getdate

from kamra.authz import is_agent_identity, require_perm
from kamra.sarawat_daily import COMPANY
from kamra.sarawat_finance_scope import PROPERTY
from kamra.sarawat_monitor import _guard
from kamra.sarawat_room_alerts import is_monitor_owner

_active = ContextVar("prior_shift", default=None)


def _collector(actor, prop, folio, reference, amount, *, session=None, review=None):
	"""Server-only scope. Never infer authority from a client-supplied review ID."""
	ctx = _active.get()
	if not ctx:
		return actor
	if (not is_monitor_owner(actor) or (actor, prop, folio, reference, Decimal(str(amount))) != ctx[:5]
			or (session is not None and session != ctx[5]) or (review is not None and review != ctx[6])):
		frappe.throw("بيانات التسوية غير متطابقة.", frappe.PermissionError)
	return ctx[7]


def _advance_source(actor, prop, folio, reference, amount, **scope):
	ctx = _active.get()
	if not ctx or not ctx[8]:
		return None
	_check(actor == frappe.session.user and _collector(actor, prop, folio, reference, amount, **scope) != actor)
	return ctx[5]


def _check(ok, message="تعذر إثبات أهلية الحوالة. لا تكرر التحصيل."):
	if not ok:
		frappe.throw(message)


def _charge(stay, bill, day, amount):
	# Only a single unambiguous room night can be materialised with explicit consent.
	_check(not bill.payments and not bill.payments_total and amount > 0
		and Decimal(str(stay.amount_after_tax)) == amount)
	if bill.charges:
		_check(len(bill.charges) == 1 and bill.charges[0].charge_type == "Room"
			and bill.charges[0].reservation == stay.name and bill.charges[0].auto_posted
			and Decimal(str(bill.balance)) == amount, "رسم الإقامة المسجل لا يطابق الحوالة.")
		return False
	from kamra.checkout_preview import project
	_check(not bill.balance and not bill.grand_total and getdate(stay.check_in_date) == getdate(day)
		and (getdate(stay.check_out_date)-getdate(day)).days == 1,
		"لا يمكن إثبات رسم فترة سابقة أو عدة ليالٍ من هذه الشاشة.")
	docs = project(stay).docs
	_check(set(docs) == {bill.name})
	projected = docs[bill.name]
	_check(len(projected.charges) == 1 and projected.charges[0].charge_type == "Room"
		and Decimal(str(projected.balance)) == amount, "الرسم المتوقع لا يطابق مبلغ الحوالة.")
	return True


def _prepare(property, review, lock):
	_guard(property)
	actor = frappe.session.user
	_check(is_monitor_owner(actor) and not is_agent_identity() and not getattr(frappe.flags, "kamra_agent_call", False)
		and isinstance(review, str) and review
		and frappe.conf.get("kamra_finance_company") == COMPANY)
	from kamra_erpnext_integration import live_room_transfer as transfers
	from kamra_erpnext_integration.wallet_guard import ensure_unused
	_check(getattr(transfers, "PRIOR_SHIFT_VERSION", None) == 1, "يلزم تحديث الربط المحاسبي أولًا.")
	get = frappe.db.get_value
	_check(get("Company", COMPANY, "default_currency", for_update=lock) == "YER")
	day = get("Property", PROPERTY, "business_date", for_update=lock)
	r = get("Kamra Transfer Review", review, transfers.FIELDS+["creation","modified"], as_dict=True, for_update=lock)
	_check(day and r and r.property == PROPERTY and r.status == "Approved" and r.collector
		and r.collector != actor and r.reviewer == actor and r.reviewed_at and r.decision_reason
		and r.room_payment_kind == "Payment" and r.currency == "YER" and r.source_reservation and r.source_folio
		and r.provider in transfers.enabled_providers(PROPERTY)
		and r.reference == transfers._reference(r.reference)
		and r.reference_key == transfers._reference_key(COMPANY, r.provider, r.reference))
	_check(not ensure_unused(PROPERTY, r.reference, approval=r.name, preview=not lock),
		"يوجد استخدام سابق للمرجع. لا تعد التحصيل.")
	for dt, filters in (
		("Journal Entry", {"company": COMPANY, "cheque_no": r.reference}),
		("Folio Payment", {"reference": r.reference}),
	):
		_check(not get(dt, filters, "name", for_update=lock), "يوجد سند بهذا المرجع. راجع المالية.")
	sql = """SELECT name FROM `tabCashier Session` WHERE property=%s AND user=%s
		AND COALESCE(outlet,'')='' AND """
	end = " LIMIT 2 FOR UPDATE" if lock else " LIMIT 2"
	old = frappe.db.sql(sql+"status='Closed' AND %s BETWEEN opened_at AND closed_at"+end,
		(PROPERTY, r.collector, r.creation))
	_check(len(old)==1, "لم تتحدد وردية مغلقة واحدة لطلب الحوالة.")
	if lock:
		for dt, name in (("Reservation",r.source_reservation), ("Folio",r.source_folio)):
			_check(get(dt, name, "name", for_update=True))
	stay = transfers._stay(r.source_reservation, PROPERTY, "Payment", check_permissions=True)
	bill = transfers._folio(stay, "Payment", check_permissions=True)
	_check(bill.name == r.source_folio)
	amount = Decimal(str(r.amount))
	advance = _charge(stay, bill, day, amount)
	if advance:
		_check(getattr(transfers, "CLOSED_ADVANCE_VERSION", None) == 1, "يلزم تحديث الربط المحاسبي أولًا.")
		till = frappe.get_doc("Cashier Session", old[0][0], for_update=lock)
		_check(transfers.closed_source(till, r.collector, PROPERTY) and getdate(till.business_date)==getdate(day))
	else:
		current = frappe.db.sql(sql+"status='Open'"+end, (PROPERTY, actor))
		_check(len(current)==1, "تحتاج إلى وردية استقبال واحدة مفتوحة باسم فارس.")
		till = frappe.get_doc("Cashier Session", current[0][0], for_update=lock)
		_check(transfers._named_till(till, actor, PROPERTY) and getdate(till.business_date)==getdate(day),
			"تحقق من ربط صندوق فارس ويوم العمل.")
	plan = dict(source=old[0][0], target=till.name, day=str(day), stay=stay.name, folio=bill.name,
		reference=r.reference, provider=r.provider, amount=str(amount), charge=False, advance=advance,
		pin_required=bool(get("Property", PROPERTY, "require_cashier_pin")))
	state = [plan, actor, review, r.modified, r.collector, stay.modified, bill.modified]
	plan["digest"] = hashlib.sha256(json.dumps(state,default=str,sort_keys=True).encode()).hexdigest()
	return plan, r, stay


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def preview(property: str, review: str):
	return _prepare(property,review,False)[0]


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def settle(property: str, review: str, digest: str, matched: int, pin: str | None = None):
	from kamra.api import add_folio_payment
	from kamra.authz import require_cashier_pin
	plan, r, stay = _prepare(property,review,True)
	_check(matched == 1 and digest == plan["digest"], "تغيرت البيانات أو لم تؤكد المطابقة. أعد المعاينة.")
	require_cashier_pin(property,pin)
	actor = frappe.session.user
	frappe.db.savepoint("prior_shift")
	try:
		token = _active.set((actor,property,r.source_folio,r.reference,Decimal(str(r.amount)),
			plan["target"],r.name,r.collector,plan["advance"]))
		try:
			result = add_folio_payment(folio=r.source_folio, mode="Bank Transfer", amount=float(r.amount),
				kind="Payment", reference=r.reference, transfer_provider=r.provider, pin=pin,
				idempotency_key=hashlib.sha256(("approved-transfer:"+r.reference_key).encode()).hexdigest())
			_check(not result.get("idempotent_replay"))
		finally:
			_active.reset(token)
		if plan["advance"]:
			vouchers = _advance_vouchers(r, plan, actor)
		else:
			vouchers = frappe.db.sql("""
				SELECT pe.name FROM `tabKamra Posting Record` p
				JOIN `tabPayment Entry` pe ON pe.name=p.payment_entry AND pe.company=p.company
				JOIN `tabCashier Transaction` c ON p.review_reason=CONCAT('Folio receipt: ',c.name)
				JOIN `tabFolio` f ON f.name=c.folio AND f.property=c.property
				WHERE p.transfer_key=%s AND p.status='Posted' AND p.company=%s AND p.source_property=%s
				AND pe.docstatus=1 AND pe.reference_no=%s AND pe.received_amount=%s AND pe.paid_to=%s
				AND c.session=%s AND c.posted_by=%s AND c.property=p.source_property AND c.folio=%s
				AND c.mode='Bank Transfer' AND c.kind='Payment' AND c.amount=pe.received_amount
				AND c.reference=pe.reference_no AND c.business_date=%s AND f.balance=0
				AND p.posting_date=c.business_date AND pe.posting_date=c.business_date
				AND pe.received_amount=(SELECT SUM(g.debit-g.credit) FROM `tabGL Entry` g
					WHERE g.company=p.company AND g.voucher_type='Payment Entry' AND g.voucher_no=pe.name
					AND g.account=pe.paid_to AND g.is_cancelled=0 AND g.posting_date=c.business_date)
				FOR UPDATE
			""",(r.reference_key,COMPANY,property,r.reference,r.amount,
				frappe.conf["kamra_native_room_receipt_accounts"]["providers"][r.provider],
				plan["target"],actor,r.source_folio,plan["day"]))
		_check(len(vouchers)==1, "تعذرت المطابقة. أُلغيت التسوية.")
		voucher = vouchers[0][0]
		frappe.get_doc("Folio",r.source_folio).add_comment("Info",
			"تسوية حوالة وردية سابقة · "+plan["source"]+(" · مقدم" if plan["advance"] else " → "+plan["target"])+" · "+voucher)
		return {"voucher":voucher}
	except Exception:
		frappe.db.rollback(save_point="prior_shift")
		raise

def _advance_vouchers(r, plan, actor):
	bank = frappe.conf["kamra_native_room_receipt_accounts"]["providers"][r.provider]
	held = frappe.conf["kamra_native_folio_liabilities"]["Advance"]
	return frappe.db.sql("""
		SELECT j.name FROM `tabKamra Posting Record` p
		JOIN `tabJournal Entry` j ON j.name=p.journal_entry AND j.company=p.company
		JOIN `tabCashier Transaction` c ON p.review_reason=CONCAT('Held receipt: ',c.name)
		JOIN `tabFolio` f ON f.name=c.folio AND f.property=c.property
		JOIN `tabFolio Payment` a ON a.parent=f.name AND a.reference=c.reference
		JOIN `tabGL Entry` g ON g.company=p.company AND g.voucher_type='Journal Entry'
			AND g.voucher_no=j.name AND g.is_cancelled=0 AND g.posting_date=j.posting_date
		WHERE p.transfer_key=%s AND p.status='Posted' AND p.company=%s AND p.source_property=%s
		AND j.docstatus=1 AND j.cheque_no=%s AND c.amount=%s AND c.reference=j.cheque_no
		AND c.session=%s AND c.posted_by=%s AND c.property=p.source_property AND c.folio=%s
		AND c.mode='Bank Transfer' AND c.kind='Payment' AND c.business_date=%s
		AND p.posting_date=c.business_date AND j.posting_date=c.business_date
		AND a.payment_kind='Advance' AND a.mode=c.mode AND a.amount=c.amount
		AND f.payments_total=c.amount AND f.grand_total=0 AND a.posting_date=c.business_date
		GROUP BY j.name HAVING COUNT(*)=2
		AND SUM(CASE WHEN g.account=%s AND g.debit=%s AND g.credit=0 THEN 1 ELSE 0 END)=1
		AND SUM(CASE WHEN g.account=%s AND g.credit=%s AND g.debit=0 THEN 1 ELSE 0 END)=1
	""", (r.reference_key, COMPANY, PROPERTY, r.reference, r.amount, plan["source"], actor,
		r.source_folio, plan["day"], bank, r.amount, held, r.amount))
