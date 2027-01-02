"""Owner-only business-day statement. Internal reads only, with no close or posting path."""
from decimal import Decimal

import frappe
from frappe.utils import getdate

from kamra.authz import require_perm
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_monitor import _guard
from kamra.sarawat_reception_discount import ROOM_CODES, MAJLIS_CODES

COMPANY = "sarawatpark"
CLOSED = ("Completed", "Completed with Warnings")


def _money(value):
	return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _compare(expected, ledger, valid, missing=0):
	expected = _money(expected)
	if not valid:
		return dict(amount=float(expected), ledger=None, delta=None, state="unavailable")
	delta = _money(ledger) - expected
	state = "review" if missing or delta else ("equal" if expected else "empty")
	return dict(amount=float(expected), ledger=float(_money(ledger)), delta=float(delta), state=state)


def _totals(rows):
	# Separate receivables and guest credits. A credit on one folio cannot clear another.
	keys = ("received", "refund", "due", "credit", "discount", "allowance")
	return {key: float(sum(_money(r[key]) for r in rows)) for key in keys}


def _corrections(first, last=None):
	if getattr(getattr(frappe, "local", None), "site", None):
		from kamra_erpnext_integration.receipt_correction import posted
		return posted(first, last)
	return []


def _stays(params):
	rows = frappe.db.sql("""
		SELECT COALESCE(r.room_number,'—') AS unit, rt.room_type_code AS code,
		  s.name AS stay, s.status AS stay_status,
		  CASE WHEN s.status IN ('Checked In','Checked Out') AND s.check_in_date<=%(day)s
		    AND (COALESCE(s.check_out_business_date,s.check_out_date)>%(day)s
		         OR (s.is_day_use=1 AND s.check_in_date=%(day)s)) THEN 1 ELSE 0 END AS occupied,
		  (SELECT MAX(n.reception_discount_amount) FROM `tabReservation Night Rate` n WHERE n.parent=s.name
		   AND n.parenttype='Reservation' AND n.stay_date=%(day)s) AS offered,
		  (SELECT MAX(n.rate) FROM `tabReservation Night Rate` n WHERE n.parent=s.name
		   AND n.parenttype='Reservation' AND n.stay_date=%(day)s) AS nightly,
		  SUM(COALESCE(p.received,0)) AS received, SUM(COALESCE(p.refund,0)) AS refund,
		  SUM(GREATEST(COALESCE(f.balance,0),0)) AS due,
		  SUM(GREATEST(-COALESCE(f.balance,0),0)) AS credit,
		  SUM(COALESCE(c.discount,0)) AS discount, SUM(COALESCE(c.allowance,0)) AS allowance,
		  SUM(COALESCE(c.rental,0)) AS rental, COUNT(f.name) AS folios,
		  SUM(CASE WHEN ABS(f.grand_total-f.payments_total-f.balance)>=0.01 THEN 1 ELSE 0 END) AS discrepancies
		FROM `tabReservation` s
		JOIN `tabRoom Type` rt ON rt.name=s.room_type AND rt.property=s.property
		LEFT JOIN `tabRoom` r ON r.name=s.room AND r.property=s.property
		LEFT JOIN `tabFolio` f ON f.reservation=s.name AND f.property=s.property
		LEFT JOIN (
			SELECT parent, SUM(GREATEST(amount,0)) AS received, SUM(GREATEST(-amount,0)) AS refund
			FROM `tabFolio Payment` WHERE parenttype='Folio' AND posting_date=%(day)s
			AND payment_kind IN ('Payment','Advance','Refund') GROUP BY parent
		) p ON p.parent=f.name
		LEFT JOIN (
			SELECT parent, SUM(COALESCE(reception_discount_amount,0)) AS discount,
			  SUM(CASE WHEN charge_type IN ('Discount','Allowance') THEN -amount ELSE 0 END) AS allowance,
			  SUM(CASE WHEN charge_type IN ('Room','Rate Adjustment') THEN amount ELSE 0 END) AS rental
			FROM `tabFolio Charge` WHERE parenttype='Folio' AND posting_date=%(day)s GROUP BY parent
		) c ON c.parent=f.name
		WHERE s.property=%(prop)s AND rt.room_type_code IN %(rooms)s
		  AND ((s.status IN ('Checked In','Checked Out') AND s.check_in_date<=%(day)s
		    AND COALESCE(s.check_out_business_date,s.check_out_date)>=%(day)s)
		    OR s.name IN (SELECT x.reservation FROM `tabFolio` x
		      WHERE x.property=%(prop)s AND (EXISTS (SELECT 1 FROM `tabFolio Payment` fp
		        WHERE fp.parent=x.name AND fp.posting_date=%(day)s)
		      OR EXISTS (SELECT 1 FROM `tabFolio Charge` fc
		        WHERE fc.parent=x.name AND fc.posting_date=%(day)s))))
		GROUP BY s.name, r.room_number, rt.room_type_code, s.status,s.check_in_date,s.check_out_business_date,s.check_out_date,s.is_day_use
		ORDER BY r.room_number, s.name
	""", params, as_dict=True)

	for pair in _corrections(params["day"]):
		for row in rows:
			if row.stay == pair["stay"]:
				row.received = _money(row.received) - pair["amount"]
				if pair.get("room_pair"):
					row.rental = _money(row.rental) - pair["amount"]
					row.allowance = _money(row.allowance) + pair["amount"]
				else:
					row.refund = _money(row.refund) - pair["amount"]
	for stay, amount in _room_allowances(params):
		for row in rows:
			if row.stay == stay:
				row.rental = _money(row.rental) - amount
	return rows


def _room_allowances(params):
	"""An integration may attest separately posted discounts without altering the invoice amount."""
	if not getattr(frappe, "local", None):
		return
	for path in frappe.get_hooks("kamra_verified_room_allowances") or ():
		yield from frappe.get_attr(path)(params.get("prop",PROPERTY), params["day"], params.get("last") or params["day"])


def _apply_allowances(params, values, trace=None):
	"""Use the same rental classification even if the charge predates the discount."""
	cuts = list(_room_allowances(params))
	if trace is not None:
		trace["cuts"] = cuts
	if not cuts:
		return 0
	codes = dict(frappe.db.sql("""
		SELECT s.name, rt.room_type_code
		FROM `tabReservation` s JOIN `tabRoom Type` rt
		  ON rt.name=s.room_type AND rt.property=s.property
		WHERE s.property=%(prop)s AND s.name IN %(stays)s
	""", dict(prop=params["prop"], stays=tuple({stay for stay, _ in cuts}))))
	unknown = 0
	for stay, amount in cuts:
		code = codes.get(stay)
		if code in ROOM_CODES:
			values["rooms"] -= amount
		elif code in MAJLIS_CODES:
			values["majlis"] -= amount
		else:
			unknown += 1
	return unknown


def _split_closings(rows):
	"""Keep unverified vouchers in reconciliation. Only separate completed ERPNext closings."""
	operations, closings = [], []
	for row in rows:
		if row.voucher_type != "Period Closing Voucher" or not row.closing:
			operations.append(row)
			continue
		closings.append(dict(day=str(row.posting_date), voucher=row.voucher_no,
			account=row.account, net=float(_money(row.net))))
	return operations, closings


def _books(params, events=None, trace=None):
	from kamra_erpnext_integration.owner_control_scope import company_is_verified_property
	from kamra_erpnext_integration.official_counters import ADMISSION
	from kamra_erpnext_integration.hall_finance import key
	from kamra_erpnext_integration.pos_posting_review import source_key

	day = params["day"]
	params = dict(params, last=params.get("last",day))
	verified = company_is_verified_property(COMPANY, PROPERTY)
	profiles = frappe.conf.get("kamra_native_folio_services") or {}
	accounts = {
		"rooms": {profiles.get(k, {}).get("income_account") for k in ("1000", "1010")},
		"majlis": {((frappe.conf.get("kamra_native_private_majlis_revenue") or {}).get("mapping") or {}).get("income_account")},
		"hall": {(frappe.conf.get("sarawat_hall_finance") or {}).get("income_account")},
		"tickets": {frappe.db.get_value("Account", {"company": COMPANY, "account_number":"4114-01",
			"is_group":0, "disabled":0, "root_type":"Income"}, "name")},
	}
	for group in accounts.values():
		group.discard(None)
		group.discard("")
	values = dict.fromkeys(accounts, Decimal(0))
	lines = frappe.db.sql("""
		SELECT fc.name, fc.source_pos_order, rt.room_type_code AS code, fc.amount, s.name AS stay
		FROM `tabFolio Charge` fc JOIN `tabFolio` f ON f.name=fc.parent
		LEFT JOIN `tabReservation` s ON s.name=COALESCE(NULLIF(fc.reservation,''),f.reservation)
		  AND s.property=f.property
		LEFT JOIN `tabRoom Type` rt ON rt.name=s.room_type AND rt.property=f.property
		WHERE f.property=%(prop)s AND fc.posting_date BETWEEN %(day)s AND %(last)s AND fc.charge_type IN ('Room','Rate Adjustment')
	""", params, as_dict=True)
	markers = frappe.get_all("Kamra Posting Record",
		filters={"company":COMPANY,"source_property":PROPERTY,"posting_date":["between",[day,params["last"]]]},
		fields=["source_key","sales_invoice","status"])
	links = {m.source_key:m.sales_invoice for m in markers if m.sales_invoice and m.status in ("Invoiced","Posted")}
	missing = dict.fromkeys(accounts, 0)
	unknown = 0
	prior = Decimal(0)
	for pair in _corrections(day, params["last"]):
		if pair.get("room_pair"):
			from kamra.sarawat_correction_view import invoice_day
			original = invoice_day(pair)
			if original and str(original) < str(day):
				prior += pair["amount"]
		if trace is not None:
			trace["corrections"].append((pair["journal"], pair["amount"], str(original) if pair.get("room_pair") and original else ""))
		values["rooms" if pair.get("room_pair") else "majlis"] -= pair["amount"]
	sources = {}
	for line in lines:
		if line.code not in ROOM_CODES and line.code not in MAJLIS_CODES:
			unknown += 1
			continue
		group = "rooms" if line.code in ROOM_CODES else "majlis"
		values[group] += _money(line.amount)
		k = source_key(COMPANY, PROPERTY, line.source_pos_order or "folio-charge:"+line.name)
		sources[k] = (group, _money(line.amount))
		if trace is not None:
			trace["earned"].append((group, line.stay, links.get(k) or line.name, line.amount))
	before = dict(values)
	unknown += _apply_allowances(params, values, trace)
	if trace is not None:
		trace["discounts"] = sum(before.values()) - sum(values.values())
	for event in frappe.get_all("Venue Booking", filters={"property":PROPERTY,"status":"Completed"},
			fields=["name","taxable_amount"]):
		k = key(COMPANY, PROPERTY, event.name, "invoice")
		if k in links:
			if events is not None:
				events.append(event.name)
			values["hall"] += _money(event.taxable_amount)
			sources[k] = ("hall", _money(event.taxable_amount))
			if trace is not None:
				trace["earned"].append(("hall", event.name, links[k], event.taxable_amount))
	values["tickets"] = _money(frappe.db.sql("""
		SELECT SUM(i.rate) FROM `tabKamra Admission Ticket` t
		JOIN `tabPOS Order` o ON o.name=t.pos_order AND o.property=t.property AND o.business_date=t.admission_day
		JOIN `tabPOS Order Item` i ON i.parent=o.name AND i.name=t.order_line AND i.voided=0
		WHERE t.property=%(prop)s AND t.admission_day BETWEEN %(day)s AND %(last)s AND o.outlet=%(outlet)s
		  AND o.paid=1 AND o.status='Delivered'
	""", dict(params,outlet=ADMISSION))[0][0])
	gl = frappe.db.sql("""
		SELECT g.account, g.voucher_type, g.voucher_no, g.posting_date, pc.name AS closing, SUM(g.credit-g.debit) AS net
		FROM `tabGL Entry` g JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company
		LEFT JOIN `tabPeriod Closing Voucher` pc ON g.voucher_type='Period Closing Voucher'
		  AND pc.name=g.voucher_no AND pc.company=g.company AND pc.docstatus=1
		  AND pc.period_end_date=g.posting_date AND pc.gle_processing_status='Completed'
		WHERE g.company=%(company)s AND g.posting_date BETWEEN %(day)s AND %(last)s AND g.is_cancelled=0 AND a.root_type='Income'
		GROUP BY g.account,g.voucher_type,g.voucher_no,g.posting_date,pc.name
		ORDER BY g.posting_date,g.voucher_no,g.account
	""", params, as_dict=True) if verified else []
	gl, closings = _split_closings(gl)
	valid = set(frappe.get_all("Account", filters={"company":COMPANY,"root_type":"Income","is_group":0,
		"disabled":0,"account_currency":"YER"}, pluck="name")) if verified else set()
	result = {}
	for group, names in accounts.items():
		available = bool(names) and names <= valid and all(not names.intersection(v) for k,v in accounts.items() if k!=group)
		entries = [g for g in gl if g.account in names]
		invoices = {}
		for g in entries:
			if g.voucher_type=="Sales Invoice":
				invoices[g.voucher_no] = invoices.get(g.voucher_no,Decimal(0)) + _money(g.net)
		for k,(kind, net) in sources.items():
			if group==kind and invoices.get(links.get(k)) != net:
				missing[group] += 1
		result[group] = _compare(values[group], sum(_money(g.net) for g in entries), available, missing[group])
		result[group]["unlinked"] = missing[group] if available else None
	return dict(prior_room_corrections=float(prior), before_prior=float(sum(values.values()) + prior),
		groups=result, closings=closings, unknown=unknown, verified=verified,
		other=float(sum(_money(g.net) for g in gl if not any(g.account in names for names in accounts.values()))) if verified else None,
		pending=sum(m.status in ("Needs Review","Draft Created","Failed") for m in markers))


def _majlis_preview():
	"""Live owner view only. Never feed estimates into revenue, receipts or holds."""
	from kamra.sarawat_departures import _active_estimates, _now
	names = frappe.db.sql("""
		SELECT s.name, s.check_out_date FROM `tabReservation` s
		JOIN `tabRoom Type` rt ON rt.name=s.room_type AND rt.property=s.property
		WHERE s.property=%s AND s.status='Checked In' AND rt.room_type_code IN %s
	""", (PROPERTY, tuple(sorted(MAJLIS_CODES))))
	ends = dict(names)
	values = _active_estimates(ends)
	now = _now()
	for stay, row in values.items():
		row.update(_majlis_timing(ends.get(stay), now))
	return _preview_summary(values)


def _majlis_timing(end, now):
	if not end:
		return dict(end=None, timing="unknown")
	end = getdate(end)
	if end < now.date():
		state = "overdue"
	elif end == now.date() and now.hour >= 4:
		state = "review"
	else:
		state = "scheduled"
	return dict(end=str(end), timing=state)


def _preview_summary(values):
	rows = list(values.values())
	total = None if any(row["due"] is None for row in rows) else float(
		sum((_money(row["due"]) for row in rows), Decimal(0)))
	return dict(rows=rows, total=total)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def daily(property: str, day: str | None = None, include_review: int = 0):
	report = _report(property, day, True)
	if report["day"] == report["dates"][0]:
		report["majlisPreview"] = _majlis_preview()
	if not include_review:
		return report
	from kamra.sarawat_post_audit import review
	report["postAudit"] = review(report["dates"], day)
	return report


def _report(property, day, detail):
	_guard(property)
	if (frappe.local.site != OFFICIAL or frappe.conf.get("kamra_finance_company") != COMPANY
			or frappe.db.get_value("Company", COMPANY, "default_currency") != "YER"):
		frappe.throw("تعذر التحقق من الشركة والعملة.", frappe.PermissionError)
	current = frappe.db.get_value("Property", PROPERTY, "business_date")
	if not current:
		frappe.throw("يوم العمل غير محدد.")
	dates = [str(current)] + [str(d) for d in frappe.get_all("Night Audit Run",
		filters={"property":PROPERTY,"business_date":["<",current],"status":["in",CLOSED]},
		pluck="business_date", order_by="business_date desc", limit_page_length=90)]
	if day and day not in dates:
		frappe.throw("التاريخ خارج أيام التقرير.")
	params = dict(prop=PROPERTY,day=getdate(day or current),company=COMPANY,rooms=tuple(sorted(ROOM_CODES)))
	rows = _stays(params)
	from kamra.settings import get_setting
	from kamra.sarawat_close import holds
	from kamra.sarawat_monitor import _summary
	from kamra.sarawat_activity import activity
	events = []
	books = _books(params, events)
	summary = _summary(property, include_open=detail) if not day else {}
	issues = holds(rows, books, summary["counts"]) if not day else []
	return dict(activity=activity(params, books, events) if detail else None,
		holds=issues, openShifts=summary.get("openShifts", []), occupied=len({r.unit for r in rows if r.occupied and r.unit!="—"}), day=str(params["day"]), dates=dates, rows=rows, totals=_totals(rows),
		books=books, auto=bool(int(get_setting(PROPERTY,"night_audit_auto") or 0)))


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def alerts(property: str):
	from kamra.sarawat_manager import pulse
	report = _report(property, None, False)
	from kamra.sarawat_post_audit import review
	rows = review(report["dates"])
	return {"day": report["day"], "holds": report["holds"], "manager": len(pulse()["alerts"]),
		"custody": frappe.db.count("Kamra Custody Request", {"voucher": ["is", "not set"]}),
		"differences": sum(len(r["issues"]) for r in rows), "pending": sum(len(r["pending"]) for r in rows)}


def _bounds(start, end, current):
	from datetime import date
	first, last = date.fromisoformat(start), date.fromisoformat(end)
	if not current or first > last or last > getdate(current):
		frappe.throw("تحقق من ترتيب التاريخين ويوم العمل الجاري.")
	return first, last


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def period(property: str, start: str, end: str):
	return _period_read(property, start, end)


def _period_read(property, start, end, trace=None):
	"""Owner-only read. Each source is selected once over inclusive business dates."""
	_guard(property)
	if (frappe.local.site != OFFICIAL or frappe.conf.get("kamra_finance_company") != COMPANY
			or frappe.db.get_value("Company", COMPANY, "default_currency") != "YER"):
		frappe.throw("تعذر التحقق من الشركة والعملة.", frappe.PermissionError)
	from kamra.sarawat_activity import activity
	from kamra.sarawat_receipt_check import reconcile
	current = frappe.db.get_value("Property", PROPERTY, "business_date")
	first, last = _bounds(start, end, current)
	params = dict(prop=PROPERTY,day=first,last=last,company=COMPANY,rooms=tuple(sorted(ROOM_CODES)))
	events, receipts = [], []
	books = _books(params, events, trace)
	summary = activity(params, books, events, receipts)
	if trace is not None:
		trace["receipts"] = receipts
	return dict(start=str(first), end=str(last), current=str(current), books=books, activity=summary,
		payments=reconcile(params, receipts, summary, books, trace))
