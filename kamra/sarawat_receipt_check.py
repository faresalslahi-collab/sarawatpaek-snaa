"""Reconcile only original receipts to debits in the hotel's ERPNext cash and bank accounts."""
from collections import Counter
from decimal import Decimal

import frappe


def _check(groups, expected, targets, entries, modes, verified):
	from kamra.sarawat_daily import _money, _compare

	# Compare multisets, not just totals: two equal receipts can be legitimate,
	# and discrepancies on different dates must never cancel one another.
	actual = {k: Counter() for k in groups}
	seen = {}
	problems = set()
	for entry in entries:
		sector = targets.get(entry.source_key)
		if not sector:
			continue
		voucher = (entry.voucher_type, entry.voucher_no)
		if voucher in seen:
			problems.update((sector,seen[voucher]))
			continue
		seen[voucher] = sector
		mode = modes.get(entry.account)
		if not mode or entry.lines_count != 1 or str(entry.posted) != str(entry.record_date):
			problems.add(sector)
		actual[sector][str(entry.posted),mode,_money(entry.amount)] += 1
	result = {}
	for sector in groups:
		want = expected[sector]
		got = actual[sector]
		amount = sum((v[2]*n for v,n in want.items()),Decimal(0))
		ledger = sum((v[2]*n for v,n in got.items()),Decimal(0))
		review = sector in problems or want != got
		result[sector] = _compare(amount, ledger, verified, review)
	return result


def reconcile(params, rows, summary, books, trace=None):
	from kamra.sarawat_activity import _tender
	from kamra.sarawat_daily import _money
	from kamra.sarawat_reception_discount import MAJLIS_CODES
	from kamra_erpnext_integration.hall_finance import key
	from kamra_erpnext_integration.pos_posting_review import source_key

	groups = books["groups"]
	targets = {}
	expected = {k: Counter() for k in groups}
	company, prop = params["company"], params["prop"]
	seen = set()
	for row in rows:
		sector = row.activity
		identity = (sector,row.receipt)
		if identity in seen:
			continue
		seen.add(identity)
		expected[sector][str(row.collected),_tender(row),_money(row.amount)] += 1
		if sector == "hall":
			targets[key(company,prop,row.booking,"receipt:"+row.receipt)] = sector
		elif sector == "tickets":
			targets[source_key(company,prop,row.pos_order)] = sector
		elif row.payment_kind == "Advance":
			targets[source_key(company,prop,"held-receipt:"+row.receipt)] = sector

	accounts = frappe.conf.get("kamra_native_room_receipt_accounts") or {}
	modes = {v:"Cash" for v in (accounts.get("cashiers") or {}).values() if v}
	for code, name in (accounts.get("providers") or {}).items():
		if name:
			modes[name] = None if name in modes else code
	verified = books["verified"] and bool(modes)
	entries = []
	if verified:
		exclude = set()
		if getattr(getattr(frappe, "local", None), "site", None):
			from kamra_erpnext_integration.receipt_correction import posted
			exclude = {p["tx"] for p in posted(params["day"], params["last"])}
		for txn in frappe.db.sql("""
			SELECT c.name, rt.room_type_code AS code FROM `tabCashier Transaction` c
			JOIN `tabFolio` f ON f.name=c.folio AND f.property=c.property
			JOIN `tabReservation` s ON s.name=f.reservation AND s.property=c.property
			JOIN `tabRoom Type` rt ON rt.name=s.room_type AND rt.property=s.property
			WHERE c.property=%(prop)s AND c.kind='Payment' AND c.amount>0
			  AND c.business_date BETWEEN %(day)s AND %(last)s
		""",params,as_dict=True):
			if txn.name in exclude:
				continue
			if txn.code in params["rooms"] or txn.code in MAJLIS_CODES:
				targets[source_key(company,prop,"folio-receipt:"+txn.name)] = (
					"rooms" if txn.code in params["rooms"] else "majlis")

		# A settlement may point to the same invoice but has a different
		# source key. Only the original source keys above are accepted.
		for kind, field in (("Journal Entry","journal_entry"),("Payment Entry","payment_entry")):
			entries.extend(frappe.db.sql(f"""
				SELECT p.source_key, p.posting_date AS record_date, g.voucher_type, g.voucher_no,
				       g.posting_date AS posted, MIN(g.account) AS account, COUNT(*) AS lines_count,
				       SUM(g.debit) AS amount
				FROM `tabKamra Posting Record` p
				JOIN `tabGL Entry` g ON g.company=p.company AND g.voucher_type=%(kind)s
				  AND g.voucher_no=p.{field} AND g.is_cancelled=0 AND g.debit>0
				JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company AND a.root_type='Asset'
				WHERE p.source_property=%(prop)s AND p.company=%(company)s AND p.status='Posted'
				  AND p.posting_date BETWEEN %(day)s AND %(last)s
				  AND g.posting_date BETWEEN %(day)s AND %(last)s
				  AND (a.account_type IN ('Cash','Bank') OR g.account IN %(mapped)s)
				GROUP BY p.source_key,p.posting_date,g.voucher_type,g.voucher_no,g.posting_date
			""", dict(params,kind=kind,mapped=tuple(modes)),as_dict=True))
	if trace is not None:
		trace["ledger"] = [(targets[e.source_key], e.voucher_no, e.amount)
			for e in entries if e.source_key in targets]
	result = _check(groups, expected, targets, entries, modes, verified)
	for sector, check in result.items():
		if _money(check["amount"]) != _money(summary["receipts"][sector]["total"]):
			check["state"] = "review"
	return result
