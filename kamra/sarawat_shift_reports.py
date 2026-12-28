"""Private owner inbox. Each committed closed session is itself a durable report ID.
No duplicate notification records, outbound services, payment or closing calls.
"""
from collections import Counter
from decimal import Decimal

import frappe

from kamra.authz import require_perm
from kamra.sarawat_daily import COMPANY, _money
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_monitor import _guard

MODES = ("Cash", "JIB", "KURAIMI", "ONE_CASH", "other")
STATUS = {"Pending": "بانتظار الاعتماد", "Approved": "معتمدة", "Rejected": "مرفوضة"}


def _statement(s):
	return dict(name=s.name, cashier=s.cashier, day=str(s.business_date), closed=str(s.closed_at))


def _match(tx, post, account, verified):
	if not verified or not account:
		return "تعذّرت المطابقة"
	if not post:
		return "تعذر ربط السند تلقائيًا · راجع دفتر الأستاذ ولا تكرر القبض"
	if len(post) != 1:
		return "تعددت القيود أو الحسابات"
	p = post[0]
	if (p.lines_count != 1 or p.account != account or p.posted != tx.business_date
			or p.record_date != tx.business_date or _money(p.amount) != _money(tx.amount)
			or p.actor != tx.posted_by or not p.valid):
		return "يحتاج مراجعة"
	return "مطابق"


def _ledger(tx, params, accounts):
	from kamra_erpnext_integration.hall_finance import key
	from kamra_erpnext_integration.pos_posting_review import source_key

	keys = []
	if tx.folio:
		original = source_key(COMPANY, PROPERTY, "folio-receipt:" + tx.name)
		receipt = original
		if tx.mode == "Bank Transfer":
			from kamra_erpnext_integration.payment_reclass import proof
			from kamra_erpnext_integration.tender_correction import receipt_proof_key
			receipt = proof(COMPANY, PROPERTY, tx.name)
		keys.append(receipt)
		# Held payments are keyed by a child payment ID, not a cashier
		# transaction ID. Recover candidates from this folio only. Do not
		# depend on nullable cash references or select by amount alone.
		held = frappe.db.sql("""
			SELECT name FROM `tabFolio Payment`
			WHERE parenttype='Folio' AND parent=%s AND payment_kind IN ('Advance','Security Deposit')
		""", (tx.folio,))
		for row in held:
			held_key = source_key(COMPANY, PROPERTY, "held-receipt:" + row[0])
			if tx.mode == "Bank Transfer":
				held_key = receipt_proof_key(COMPANY, PROPERTY, row[0])
			keys.append(held_key)
	elif tx.pos_order:
		keys.append(source_key(COMPANY, PROPERTY, tx.pos_order))
	elif tx.event_id:
		keys.append(key(COMPANY, PROPERTY, tx.event_id, "receipt:" + tx.hall_receipt))
	if not keys or not accounts:
		return []
	data = dict(params, keys=tuple(keys), mapped=tuple(accounts),
		held_reason="Held receipt: " + tx.name, journal_note="Kamra held funds: " + tx.name,
		folio_reason="Folio receipt: " + tx.name, folio=int(bool(tx.folio)))
	if tx.folio and receipt != original:
		data.update(keys=(receipt,), held_reason="Tender correction: " + tx.name)
	result = []
	for kind, field, table in (("Journal Entry","journal_entry","Journal Entry"),
	                           ("Payment Entry","payment_entry","Payment Entry")):
		ref_field = "cheque_no" if kind == "Journal Entry" else "reference_no"
		# Never match equal cash amounts across unrelated stays. Require
		# both the original source key and the exact transaction marker.
		origin = ("(p.review_reason=%(held_reason)s OR v.user_remark=%(journal_note)s)"
			if kind == "Journal Entry" else "p.review_reason=%(folio_reason)s")
		result.extend(frappe.db.sql(f"""
			SELECT p.name, p.transfer_key, p.posting_date AS record_date, p.{field} AS voucher,
			       g.posting_date AS posted, g.account, COUNT(*) AS lines_count, SUM(g.debit) AS amount,
			       MAX(CASE WHEN %(bank)s=0 OR v.{ref_field}=%(ref)s THEN 1 ELSE 0 END) AS valid, %(actor)s AS actor
			FROM `tabKamra Posting Record` p
			JOIN `tab{table}` v ON v.name=p.{field} AND v.company=p.company AND v.docstatus=1
			JOIN `tabGL Entry` g ON g.voucher_type=%(kind)s AND g.voucher_no=v.name
			    AND g.company=p.company AND g.is_cancelled=0 AND g.debit>0
			JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company AND a.root_type='Asset'
			WHERE p.source_property=%(prop)s AND p.company=%(company)s AND p.status='Posted'
			    AND p.source_key IN %(keys)s AND (%(folio)s=0 OR {origin})
			    AND (a.account_type IN ('Cash','Bank') OR g.account IN %(mapped)s)
			GROUP BY p.name,p.transfer_key,p.posting_date,p.{field},g.posting_date,g.account
		""", dict(data, kind=kind, bank=int(tx.mode=="Bank Transfer"), ref=tx.reference), as_dict=True))
	return result


def _detail(s, verified):
	params = dict(prop=PROPERTY, company=COMPANY, session=s.name, actor=s.user,
		start=s.opened_at, end=s.closed_at)
	txns = frappe.db.sql("""
		SELECT c.name,c.amount,c.kind,c.mode,c.reference,c.business_date,c.posted_by,
		       c.folio,c.pos_order,f.reservation,b.parent AS event_id,b.name AS hall_receipt
		FROM `tabCashier Transaction` c
		LEFT JOIN `tabFolio` f ON f.name=c.folio AND f.property=c.property
		LEFT JOIN `tabBanquet Receipt` b ON b.name=SUBSTRING_INDEX(c.notes,' / ',-1)
		  AND b.parenttype='Venue Booking' AND b.parentfield='receipts'
		  AND c.notes=CONCAT('Hall receipt: ',b.parent,' / ',b.name)
		  AND b.amount=c.amount AND b.mode=c.mode AND b.received_by=c.posted_by
		WHERE c.property=%(prop)s AND c.session=%(session)s ORDER BY c.posted_at,c.name
	""", params, as_dict=True)
	refs = tuple({t.reference for t in txns if t.mode=="Bank Transfer" and t.reference}) or ("",)
	reviews = frappe.db.sql("""
		SELECT r.collector,r.provider,r.reference,r.reference_key,r.amount,r.status,r.reviewer,r.source_folio,
		  r.source_reservation,r.source_event,r.source_order,r.currency,
		  (SELECT COUNT(*) FROM `tabKamra Posting Record` p WHERE p.transfer_key=r.reference_key
		    AND p.company=%(company)s AND p.source_property=r.property AND p.status='Posted') AS posted,
		  (SELECT COUNT(*) FROM `tabCashier Transaction` c WHERE c.property=r.property
		    AND c.reference=r.reference AND c.mode='Bank Transfer' AND c.kind='Payment') AS uses_count
		FROM `tabKamra Transfer Review` r WHERE r.property=%(prop)s
		  AND ((r.collector=%(actor)s AND r.creation BETWEEN %(start)s AND %(end)s)
		      OR (r.reference<>'' AND r.reference IN %(refs)s AND
		          (r.collector=%(actor)s OR (r.reviewer=%(actor)s AND r.room_payment_kind='Payment'))))
		ORDER BY r.creation
	""", dict(params, refs=refs), as_dict=True)
	stays = frappe.db.sql("""
		SELECT s.name AS stay,COALESCE(r.room_number,'—') AS unit,s.amount_after_tax AS price,
		  (s.owner=%(actor)s AND s.creation BETWEEN %(start)s AND %(end)s) AS created_here,
		  (SELECT COALESCE(SUM(n.reception_discount_amount),0) FROM `tabReservation Night Rate` n
		    WHERE n.parent=s.name AND n.parenttype='Reservation') AS discount,
		  (SELECT SUM(GREATEST(f.balance,0)) FROM `tabFolio` f
		    WHERE f.reservation=s.name AND f.property=s.property) AS due
		FROM `tabReservation` s LEFT JOIN `tabRoom` r ON r.name=s.room AND r.property=s.property
		WHERE s.property=%(prop)s AND ((s.owner=%(actor)s AND s.creation BETWEEN %(start)s AND %(end)s)
		   OR s.name IN %(stays)s) ORDER BY s.creation
	""", dict(params,stays=tuple({t.reservation for t in txns if t.reservation} |
		{r.source_reservation for r in reviews if r.source_reservation}) or ("",)), as_dict=True)
	cfg = frappe.conf.get("kamra_native_room_receipt_accounts") or {}
	cashiers, providers = cfg.get("cashiers") or {}, cfg.get("providers") or {}
	accounts = set(cashiers.values()) | set(providers.values())
	accounts.discard(None)
	receipts, exceptions, transfers = [], [], []
	totals = dict.fromkeys(MODES,Decimal(0))
	vouchers = Counter()
	from kamra_erpnext_integration.receipt_correction import posted
	pairs = posted(session=s.name)
	exclude = {k for p in pairs for k in (p["tx"], p["contra"])}
	for t in txns:
		if t.name in exclude:
			continue
		if t.kind != "Payment" or t.amount <= 0:
			exceptions.append(dict(kind=t.kind,amount=t.amount))
			continue
		mode = "Cash" if t.mode=="Cash" else "other"
		post = _ledger(t,params,accounts) if verified else []
		if t.mode == "Bank Transfer":
			found = [r for r in reviews if r.reference==t.reference and r.amount==t.amount
				and r.status=="Approved" and r.reviewer and r.reviewer!=getattr(r,"collector",s.user) and r.currency=="YER"
				and ((t.folio and (r.source_folio==t.folio or (not r.source_folio and r.source_reservation==t.reservation)))
					or (t.pos_order and r.source_order==t.pos_order) or (t.event_id and r.source_event==t.event_id))]
			if len(found)==1 and found[0].provider in MODES[1:4]:
				mode = found[0].provider
				for line in post:
					line.valid = (line.valid and line.transfer_key==found[0].reference_key
						and found[0].posted==1 and found[0].uses_count==1)
		account = cashiers.get(s.cashier) if mode=="Cash" else providers.get(mode) if mode!="other" else None
		state = _match(t,post,account,verified)
		totals[mode] += _money(t.amount)
		voucher = "، ".join(p.voucher for p in post)
		vouchers.update(p.voucher for p in post)
		receipts.append(dict(id=t.name, order=getattr(t,"pos_order",None), folio=t.folio, source=t.reservation or t.pos_order or t.event_id or t.folio or "—",
			mode=mode, amount=t.amount, voucher=voucher or "—", account=account or "غير محدد", state=state))
	for row in receipts:
		if vouchers[row["voucher"]]>1:
			row["state"]="سند مرتبط بأكثر من حركة"
	for r in reviews:
		posting = ("يلزم فحص التكرار" if r.posted>1 or r.uses_count>1 else
			"يوجد سجل ترحيل" if r.posted else "لم يثبت الترحيل")
		transfers.append(dict(provider=r.provider,reference=r.reference,amount=r.amount,
			source=r.source_reservation or r.source_event or r.source_order or "—",
			status=STATUS.get(r.status,r.status),posting=posting))
	return dict(**_statement(s), opened=str(s.opened_at), opening=s.opening_float, expected=s.expected_cash,
		counted=s.counted_cash, variance=s.variance, totals={k:float(v) for k,v in totals.items()},
		total=float(sum(totals.values())), verified=verified, receipts=receipts, stays=stays,
		reviews=transfers, exceptions=exceptions)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def inbox(property: str, session: str | None = None):
	_guard(property)
	if (frappe.local.site!=OFFICIAL or property!=PROPERTY or frappe.conf.get("kamra_finance_company")!=COMPANY
			or frappe.db.get_value("Company",COMPANY,"default_currency")!="YER"):
		frappe.throw("تعذر التحقق من الموقع والشركة",frappe.PermissionError)
	filters = dict(property=PROPERTY,status="Closed",closed_at=["is","set"])
	if session is None:
		return [_statement(s) for s in frappe.get_all("Cashier Session",filters=filters,
			fields=["name","cashier","business_date","closed_at"],order_by="closed_at desc, name desc",limit_page_length=100)]
	if not isinstance(session,str) or not session:
		frappe.throw("الوردية غير متاحة",frappe.PermissionError)
	s = frappe.db.get_value("Cashier Session",dict(filters,name=session),
		["name","cashier","user","business_date","opened_at","closed_at","opening_float",
		 "expected_cash","counted_cash","variance"],as_dict=True)
	if not s:
		frappe.throw("الوردية غير متاحة",frappe.PermissionError)
	from kamra_erpnext_integration.owner_control_scope import company_is_verified_property
	result = _detail(s,company_is_verified_property(COMPANY,PROPERTY))
	from kamra.sarawat_departures import _active_estimates
	values = _active_estimates(row["stay"] for row in result["stays"])
	for row in result["stays"]:
		if row["stay"] in values:
			row["expected_due"] = values[row["stay"]]["due"]
	if result["verified"]:
		from kamra.sarawat_attribution import summaries
		result["attribution"] = summaries(property, [s.name]).get(s.name)
	return result


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def transfer_alerts(property: str):
	_guard(property)
	if frappe.conf.get("kamra_finance_company") != COMPANY:
		frappe.throw("تعذر التحقق من الشركة", frappe.PermissionError)
	from kamra.sarawat_shift_guard import outstanding
	rows = outstanding(COMPANY)
	for row in rows:
		actor = row.pop("collector")
		row["eligible"] = int(bool(frappe.db.sql("""
			SELECT r.name FROM `tabKamra Transfer Review` r
			JOIN `tabCashier Session` s ON s.property=r.property AND s.user=r.collector
			  AND r.creation BETWEEN s.opened_at AND s.closed_at
			WHERE r.name=%s AND r.room_payment_kind='Payment' AND r.reviewer=%s
			  AND s.status='Closed' AND COALESCE(s.outlet,'')='' LIMIT 1
		""", (row["review"],frappe.session.user))))
		row["cashier"] = frappe.db.get_value("User", actor, "full_name") if actor else None
	return rows
