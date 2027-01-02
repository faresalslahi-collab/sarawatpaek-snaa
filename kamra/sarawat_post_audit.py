"""Owner-only reconciliation of completed audits. Never posts or changes an audit."""
import frappe
from frappe.utils import getdate, now_datetime

from kamra.sarawat_daily import COMPANY, CLOSED, _books, _money
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY

CACHE = "sarawat_closed_day_review_v5"


def _night_checks(p):
	return frappe.db.sql("""
		SELECT s.name AS stay, r.room_number AS unit, n.rate, COUNT(c.name) AS qty,
			SUM(c.amount) AS charged
		FROM `tabReservation` s
		LEFT JOIN `tabRoom` r ON r.name=s.room AND r.property=s.property
		LEFT JOIN `tabReservation Night Rate` n ON n.parent=s.name AND n.parenttype='Reservation'
			AND n.stay_date=%(day)s
		LEFT JOIN (`tabFolio Charge` c JOIN `tabFolio` f ON f.name=c.parent AND f.property=%(prop)s)
			ON COALESCE(NULLIF(c.reservation,''),f.reservation)=s.name AND c.parenttype='Folio'
			AND COALESCE(c.stay_date,c.posting_date)=%(day)s AND c.charge_type='Room' AND c.auto_posted=1
		WHERE s.property=%(prop)s AND s.status IN ('Checked In','Checked Out')
			AND s.check_in_date<=%(day)s AND COALESCE(s.check_out_business_date,s.check_out_date)>%(day)s
			AND COALESCE(s.is_day_use,0)=0
		GROUP BY s.name,r.room_number,n.rate ORDER BY s.name
	""", p, as_dict=True)


def _payments(p):
	# Include advances received before arrival, as well as receipts of the closed day.
	return frappe.db.sql("""
		SELECT a.name, a.amount, a.refund_of, a.posting_date, f.name AS folio, f.reservation AS stay,
			s.status, r.room_number AS unit, f.balance
		FROM `tabFolio Payment` a JOIN `tabFolio` f ON f.name=a.parent
		LEFT JOIN `tabReservation` s ON s.name=f.reservation AND s.property=f.property
		LEFT JOIN `tabRoom` r ON r.name=s.room AND r.property=f.property
		WHERE f.property=%(prop)s AND a.parenttype='Folio' AND a.payment_kind='Advance'
			AND a.posting_date<=%(day)s AND (a.posting_date=%(day)s OR
			(s.check_in_date<=%(day)s AND COALESCE(s.check_out_business_date,s.check_out_date)>=%(day)s))
		ORDER BY a.name
	""", p, as_dict=True)


def _manual_settlements(p, payments, proofs, account, result):
	"""Verify the owner's split settlement without inserting synthetic posting records."""
	if str(p["day"]) != "2026-12-20" or not _scope():
		return
	expected = {
		"FOLIO-2026-00068": ("RES-2026-00004", "702", "ACC-SINV-2026-00004", 8000),
		"FOLIO-2026-00054": ("RES-2026-00003", "707", "ACC-SINV-2026-00005", 8000),
	}
	_verify_split(p, payments, proofs, account, result, expected, "ACC-JV-2026-00010",
		{"ACC-JV-2026-00006", "ACC-JV-2026-00007"})
	rooms = {
		"FOLIO-2026-00027": ("RES-2026-00001", "612", "ACC-SINV-2026-00006", 10000, "ACC-JV-2026-00005"),
		"FOLIO-2026-00083": ("RES-2026-00005", "513", "ACC-SINV-2026-00003", 11250, "ACC-JV-2026-00008"),
	}
	_verify_split(p, payments, proofs, account, result, rooms, "ACC-JV-2026-00012",
		{v[4] for v in rooms.values()})


def _verify_split(p, payments, proofs, account, result, expected, voucher, sources):
	total = sum(v[3] for v in expected.values())
	pair = [a for a in payments if a.folio in expected]
	if len(pair) != 2 or {a.folio for a in pair} != set(expected):
		return
	receipts = set()
	for a in pair:
		if ((a.stay, str(a.unit)) != expected[a.folio][:2] or a.status != "Checked Out"
				or a.balance is None or _money(a.balance) or _money(a.amount) != expected[a.folio][3]
				or a.posting_date != p["day"] or proofs.get((a.name, "apply"))
				or result[a.name] != "مقدم بلا تسوية بعد انتهاء الإقامة"):
			return
		source = {g.voucher for g in proofs[(a.name, "receipt")]}
		if len(expected[a.folio]) > 4 and source != {expected[a.folio][4]}:
			return
		receipts.update(source)
	if receipts != sources:
		return

	# ERPNext can aggregate both receivable credits in the GL. Check individual
	# invoice allocations on the submitted journal as well as the live GL totals.
	params = dict(p, voucher=voucher)
	lines = frappe.db.sql("""
		SELECT a.account, a.debit, a.credit, a.reference_type, a.reference_name, a.user_remark,
			i.name AS invoice, i.debit_to, i.outstanding_amount, i.grand_total, m.review_reason AS folio,
			ac.account_number
		FROM `tabJournal Entry` j
		JOIN `tabJournal Entry Account` a ON a.parent=j.name AND a.parenttype='Journal Entry'
		JOIN `tabAccount` ac ON ac.name=a.account AND ac.company=j.company
		LEFT JOIN `tabSales Invoice` i ON i.name=a.reference_name AND a.reference_type='Sales Invoice'
			AND i.company=j.company AND i.docstatus=1 AND i.currency='YER' AND i.is_return=0
			AND i.posting_date=j.posting_date AND a.party_type='Customer' AND a.party=i.customer
		LEFT JOIN `tabKamra Posting Record` m ON m.sales_invoice=i.name AND m.company=j.company
			AND m.source_property=%(prop)s AND m.status IN ('Invoiced','Posted')
		WHERE j.company=%(company)s AND j.name=%(voucher)s AND j.docstatus=1 AND j.posting_date=%(day)s
	""", params, as_dict=True)
	if len(lines) != 3:
		return
	debits = [r for r in lines if r.account == account]
	if len(debits) != 1:
		return
	d = debits[0]
	if (_money(d.debit) != total or _money(d.credit) or d.reference_name
			or not all(v in (d.user_remark or "") for v in receipts)):
		return
	credits = [r for r in lines if r.account != account]
	if {r.folio for r in credits} != set(expected) or len({r.account for r in credits}) != 1:
		return
	for r in credits:
		if (r.invoice != expected[r.folio][2] or r.account_number != "1310" or r.account != r.debit_to
				or _money(r.credit) != expected[r.folio][3] or _money(r.debit) or _money(r.grand_total) != expected[r.folio][3]
				or r.outstanding_amount is None or _money(r.outstanding_amount)):
			return
	gl = frappe.db.sql("""
		SELECT account, debit, credit, against_voucher_type AS target, against_voucher AS invoice
		FROM `tabGL Entry` WHERE company=%(company)s AND voucher_no=%(voucher)s
			AND voucher_type='Journal Entry' AND posting_date=%(day)s AND is_cancelled=0
	""", params, as_dict=True)
	refs = set()
	for g in gl:
		if g.account == account and _money(g.debit) > 0 and not _money(g.credit):
			continue
		if (g.account != credits[0].account or _money(g.debit) or _money(g.credit) <= 0
				or g.target != "Sales Invoice"):
			return
		names = [v.strip() for v in (g.invoice or "").split(",")]
		if (len(names) != len(set(names)) or refs.intersection(names)
				or sum(_money(c.credit) for c in credits if c.invoice in names) != _money(g.credit)):
			return
		refs.update(names)
	if (refs == {r.invoice for r in credits}
			and sum(_money(g.debit) for g in gl) == sum(_money(g.credit) for g in gl) == total):
		for a in pair:
			result[a.name] = "matched"


def _verified_voids(payments, proofs, result):
	"""A cancelled advance has no sale to settle. Keep every unmatched leg visible."""
	if not any(_money(a.amount) < 0 for a in payments):
		return set()
	from kamra_erpnext_integration.advance_void import posted
	by_id = {a.name: a for a in payments}
	if len(by_id) != len(payments):
		return set()
	pairs = posted(min(a.posting_date for a in payments), max(a.posting_date for a in payments), None)
	seen = set()
	for pair in pairs:
		pay, rev = pair["payment"], pair["reversal"]
		if not pair.get("advance_void") or not rev or pay not in by_id or rev not in by_id:
			continue
		a, b = by_id[pay], by_id[rev]
		if (a.stay != pair["stay"] or a.stay != b.stay or a.folio != b.folio
				or a.posting_date != b.posting_date or b.refund_of != pay or a.refund_of
				or _money(a.amount) != _money(pair["amount"]) or _money(a.amount) != -_money(b.amount)
				or result[pay] != "مقدم بلا تسوية بعد انتهاء الإقامة"
				or proofs.get((rev, "receipt")) or proofs.get((rev, "apply"))):
			continue
		if seen.intersection((pay, rev, pair["journal"])):
			return set()
		seen.update((pay, rev, pair["journal"]))
	return seen.intersection(by_id)


def _proof(p, payments):
	from kamra_erpnext_integration.pos_posting_review import source_key

	if not payments:
		return {}
	account = (frappe.conf.get("kamra_native_folio_liabilities") or {}).get("Advance")
	if not account or not frappe.db.exists("Account", dict(name=account, company=COMPANY,
			account_number="2160", account_currency="YER", is_group=0, disabled=0)):
		raise ValueError("Advance mapping unavailable")
	keys = {source_key(COMPANY, PROPERTY, prefix+a.name): (a.name, kind)
		for a in payments for kind, prefix in (("receipt","held-receipt:"),("apply","applied-advance:"))}
	links = frappe.db.sql("""
		SELECT m.source_key, m.journal_entry AS voucher, j.posting_date, m.status,
			j.docstatus, g.account, g.debit, g.credit, g.against_voucher AS invoice,
			g.against_voucher_type AS target
		FROM `tabKamra Posting Record` m
		LEFT JOIN `tabJournal Entry` j ON j.name=m.journal_entry AND j.company=m.company
		LEFT JOIN `tabGL Entry` g ON g.company=j.company AND g.voucher_no=j.name AND g.is_cancelled=0
			AND g.voucher_type='Journal Entry' AND g.posting_date=j.posting_date
		WHERE m.company=%(company)s AND m.source_property=%(prop)s AND m.source_key IN %(keys)s
	""",dict(p,keys=tuple(keys)),as_dict=True)
	def targets(row):
		return tuple(v.strip() for v in (row.invoice or "").split(","))
	invoices = {name for row in links if row.target=="Sales Invoice" for name in targets(row) if name}
	invoice_map = {}
	if invoices:
		lines = frappe.db.sql("""
			SELECT m.source_key, i.name, i.debit_to, i.outstanding_amount
			FROM `tabKamra Posting Record` m JOIN `tabSales Invoice` i ON i.name=m.sales_invoice
				AND i.company=m.company AND i.docstatus=1
			WHERE m.company=%(company)s AND m.source_property=%(prop)s AND m.sales_invoice IN %(ids)s
				AND m.status IN ('Invoiced','Posted')
		""", dict(p,ids=tuple(invoices)),as_dict=True)
		charges = frappe.db.sql("""
			SELECT c.name,c.parent,c.source_pos_order FROM `tabFolio Charge` c
			JOIN `tabFolio` f ON f.name=c.parent AND f.property=%(prop)s
			WHERE c.parent IN %(folios)s
		""",dict(p,folios=tuple({a.folio for a in payments})),as_dict=True)
		owners = {source_key(COMPANY,PROPERTY,c.source_pos_order or "folio-charge:"+c.name):c.parent for c in charges}
		invoice_map = {(owners[i.source_key],i.name,i.debit_to):i for i in lines if i.source_key in owners}
	proofs = {}
	used = {}
	for row in links:
		key = keys[row.source_key]
		proofs.setdefault(key,[]).append(row)
		used.setdefault(row.voucher,set()).add(key)
	result = {}
	for a in payments:
		amount = _money(a.amount)
		def valid(rows):
			return (bool(rows) and amount>0 and len({g.voucher for g in rows})==1
				and all(g.status=="Posted" and g.docstatus==1 and g.account and len(used[g.voucher])==1 for g in rows)
				and sum(_money(g.debit) for g in rows)==sum(_money(g.credit) for g in rows)==amount)
		receipt = proofs.get((a.name,"receipt"),[])
		applied = proofs.get((a.name,"apply"),[])
		if not valid(receipt) or receipt[0].posting_date!=a.posting_date or sum(
				_money(g.credit) for g in receipt if g.account==account)!=amount:
			result[a.name]="سند المقدم غير مطابق"
		elif not applied:
			result[a.name]="pending" if a.status in ("Checked In","Confirmed") else "مقدم بلا تسوية بعد انتهاء الإقامة"
		elif (not valid(applied) or applied[0].posting_date<a.posting_date or sum(_money(g.debit) for g in applied if g.account==account)!=amount
				or any(g.target!="Sales Invoice" or len(set(targets(g))) != len(targets(g)) or any((a.folio,name,g.account) not in invoice_map for name in targets(g))
					for g in applied if _money(g.credit))):
			result[a.name]="قيد التسوية غير مطابق للفاتورة"
		elif _money(a.balance)<=0 and any(_money(invoice_map[a.folio,name,g.account].outstanding_amount)!=0
				for g in applied if _money(g.credit) for name in targets(g)):
			result[a.name]="فاتورة ERPNext ما زالت مفتوحة رغم تغطية حساب الإقامة"
		else:
			result[a.name]="matched"
	_manual_settlements(p, payments, proofs, account, result)
	for payment in _verified_voids(payments, proofs, result):
		result[payment] = "voided"
	return result


def _check(day):
	p = dict(day=getdate(day), company=COMPANY, prop=PROPERTY)
	books = _books(p)
	if not books["verified"]:
		raise ValueError("Unverified ledger scope")
	notes = []
	labels = {"rooms":"الغرف والأجنحة","majlis":"المجالس","hall":"القاعة","tickets":"التذاكر"}
	for group,label in labels.items():
		g = books["groups"][group]
		if g["state"]=="unavailable":
			notes.append(f"{label} · تعذرت قراءة حساب الإيراد")
		elif g["state"]=="review":
			notes.append(f"{label} · فرق الأستاذ {g['delta']:,} · بنود غير مطابقة {g['unlinked']}")
	if books["pending"] or books["unknown"] or books["other"]:
		notes.append(f"ترحيل للمراجعة {books['pending']} · رسوم غير مصنفة {books['unknown']} · إيرادات أخرى {books['other']:,}")
	for n in _night_checks(p):
		if n.qty!=1 or n.rate is None or _money(n.charged)!=_money(n.rate):
			notes.append(f"{n.unit or n.stay} · راجع رسم الليلة · عدد الرسوم {n.qty} · المسجل {_money(n.charged):,} · المتوقع {format(_money(n.rate), ',') if n.rate is not None else 'غير متاح'}")
	payments = _payments(p)
	state = _proof(p,payments)
	total = cleared = _money(0)
	pending = []
	for a in payments:
		flag = state[a.name]
		if flag == "voided":
			continue
		total += _money(a.amount)
		if flag=="matched":
			cleared += _money(a.amount)
		else:
			item = f"{a.unit or a.stay or a.folio} · {_money(a.amount):,}"
			if flag=="pending":
				pending.append(item)
			else:
				notes.append(item+" · "+flag)
	return dict(day=str(day), issues=notes, closings=books["closings"], pending=pending, advances=float(total), settled=float(cleared),
		revenue=float(sum(_money(g["amount"]) for g in books["groups"].values())),
		checked=now_datetime().strftime("%Y-%m-%d %H:%M"))


def _scope():
	return (frappe.local.site==OFFICIAL and frappe.conf.get("kamra_finance_company")==COMPANY
		and frappe.db.get_value("Company",COMPANY,"default_currency")=="YER")


def _safe(day):
	try:
		return _check(day)
	except Exception:
		frappe.logger("sarawat_post_audit").exception("Could not verify closed day %s", day)
		return dict(day=str(day),issues=["تعذرت مطابقة ERPNext · راجع الربط قبل أي إجراء"],pending=[])


def tick():
	"""Scheduled independently of close. Only a short-lived site cache is written."""
	if not _scope():
		return
	current = frappe.db.get_value("Property",PROPERTY,"business_date")
	if not current:
		return
	days = frappe.get_all("Night Audit Run", filters={"property":PROPERTY,
		"business_date":["<",current],"status":["in",CLOSED]},pluck="business_date",
		order_by="business_date desc",limit_page_length=90)
	for day in dict.fromkeys(map(str,days)):
		key = CACHE+day
		# Recheck open items and the latest day each run. Older clean reports expire daily.
		old = frappe.cache.get_value(key)
		if day!=str(days[0]) and old and not old["issues"] and not old["pending"]:
			continue
		report = _safe(day)
		frappe.cache.set_value(key,report,expires_in_sec=900 if report["issues"] or report["pending"] or day==str(days[0]) else 86400)


def review(dates, selected=None):
	"""Called only after the finance dashboard's owner guard, never from close authorization."""
	days = list(dict.fromkeys(dates[1:]))
	if not days:
		return []
	if selected:
		return [_safe(selected)] if selected in days else []
	reports = []
	for day in days:
		row = frappe.cache.get_value(CACHE+day)
		if not row:
			row = _safe(day)
			frappe.cache.set_value(CACHE+day,row,expires_in_sec=300)
		if day==days[0] or row["issues"] or row["pending"] or row.get("closings"):
			reports.append(row)
	return reports
