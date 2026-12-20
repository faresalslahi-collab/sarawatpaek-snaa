"""Read-only attribution of prior-shift receipts. Never change till or ledger totals."""
from collections import Counter, defaultdict

import frappe

from kamra.sarawat_daily import COMPANY, _money
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_room_alerts import is_monitor_owner


def summaries(prop, sessions):
	if (not sessions or frappe.local.site != OFFICIAL or prop != PROPERTY
			or frappe.conf.get("kamra_finance_company") != COMPANY):
		return {}
	providers = (frappe.conf.get("kamra_native_room_receipt_accounts") or {}).get("providers") or {}
	params = dict(prop=prop, company=COMPANY, ids=tuple(sessions))
	rows = frappe.db.sql("""
		SELECT a.name AS original_id, z.name AS paid_id, z.user AS settled_by,
		       ca.cashier_id AS entered_by, r.provider, r.amount, r.reference_key,
		       pe.name AS voucher, pe.paid_to, rm.room_number AS unit
		FROM `tabKamra Transfer Review` r
		JOIN `tabCashier Session` a ON a.property=r.property AND a.user=r.collector
		  AND a.status='Closed' AND COALESCE(a.outlet,'')=''
		  AND r.creation BETWEEN a.opened_at AND a.closed_at
		JOIN `tabCashier` ca ON ca.name=a.cashier
		JOIN `tabKamra Posting Record` p ON p.transfer_key=r.reference_key AND p.status='Posted'
		  AND p.company=%(company)s AND p.source_property=r.property
		JOIN `tabPayment Entry` pe ON pe.name=p.payment_entry AND pe.docstatus=1
		  AND pe.company=p.company AND pe.reference_no=r.reference AND pe.received_amount=r.amount
		JOIN `tabCashier Transaction` c ON c.property=r.property AND c.folio=r.source_folio
		  AND c.reference=r.reference AND c.amount=r.amount AND c.posted_by=r.reviewer
		  AND c.kind='Payment' AND c.mode='Bank Transfer'
		  AND p.review_reason=CONCAT('Folio receipt: ',c.name)
		  AND c.business_date=pe.posting_date AND c.business_date=p.posting_date
		JOIN `tabCashier Session` z ON z.name=c.session AND z.property=r.property
		  AND z.user=c.posted_by AND z.name<>a.name AND z.opened_at>=a.closed_at
		JOIN `tabFolio` f ON f.name=c.folio AND f.property=r.property AND f.reservation=r.source_reservation
		JOIN `tabReservation` s ON s.name=f.reservation AND s.property=f.property
		LEFT JOIN `tabRoom` rm ON rm.name=s.room AND rm.property=s.property
		WHERE r.property=%(prop)s AND r.status='Approved' AND r.room_payment_kind='Payment'
		  AND r.currency='YER' AND r.amount>0 AND r.collector<>r.reviewer AND r.reference<>''
		  AND (a.name IN %(ids)s OR z.name IN %(ids)s)
		  AND 1=(SELECT COUNT(*) FROM `tabCashier Session` x WHERE x.property=r.property
		    AND x.user=r.collector AND COALESCE(x.outlet,'')='' AND x.status='Closed'
		    AND r.creation BETWEEN x.opened_at AND x.closed_at)
		  AND 1=(SELECT COUNT(*) FROM `tabCashier Transaction` t WHERE t.property=r.property
		    AND t.kind='Payment' AND t.mode='Bank Transfer' AND t.reference=r.reference)
		  AND r.amount=(SELECT SUM(g.debit-g.credit) FROM `tabGL Entry` g
		    WHERE g.company=p.company AND g.voucher_type='Payment Entry' AND g.voucher_no=pe.name
		    AND g.account=pe.paid_to AND g.is_cancelled=0 AND g.posting_date=c.business_date)
	""", params, as_dict=True)
	if not rows:
		return {}
	links = defaultdict(list)
	keys = Counter(r.reference_key for r in rows)
	vouchers = Counter(r.voucher for r in rows)
	for r in rows:
		if (not r.reference_key or keys[r.reference_key]!=1 or vouchers[r.voucher]!=1
				or not is_monitor_owner(r.settled_by) or not r.paid_to or providers.get(r.provider)!=r.paid_to):
			continue
		for sid in (r.original_id,r.paid_id):
			if sid in sessions:
				origin = sid == r.original_id
				links[sid].append(dict(origin=origin, by="فارس" if origin else r.entered_by,
					unit=r.unit or "—", amount=float(r.amount), provider=r.provider, voucher=r.voucher))
	if not links:
		return {}
	result = {}
	for row in frappe.db.sql("""
		SELECT s.name, s.expected_cash, COALESCE(SUM(c.amount),0) AS received,
		       SUM(CASE WHEN c.mode='Cash' THEN c.amount ELSE 0 END) AS cash
		FROM `tabCashier Session` s LEFT JOIN `tabCashier Transaction` c
		  ON c.session=s.name AND c.property=s.property AND c.kind='Payment' AND c.amount>0
		WHERE s.property=%(prop)s AND s.status='Closed' AND s.name IN %(ids)s
		GROUP BY s.name,s.expected_cash
	""", dict(prop=prop,ids=tuple(links)),as_dict=True):
		items = links[row.name]
		delta = sum(_money(i["amount"]) * (1 if i["origin"] else -1) for i in items)
		result[row.name] = dict(cash=float(row.cash), operations=float(_money(row.received)+delta),
			handover=float(row.expected_cash or 0), items=items)
	return result
