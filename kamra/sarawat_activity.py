"""Read-only daily receipts by activity. Never sum them into recognised revenue."""
from decimal import Decimal

import frappe

MODES = ("Cash", "JIB", "KURAIMI", "ONE_CASH", "other")


def _tender(row):
	if row.mode == "Cash":
		return "Cash"
	if row.mode == "Bank Transfer" and row.wallet in MODES[1:4]:
		return row.wallet
	return "other"


def _summary(day, groups, rows, last=None):
	by_activity = {k: dict.fromkeys(MODES, Decimal(0)) for k in groups}
	seen = set()
	hall = []
	advances = Decimal(0)
	for row in rows:
		identity = (row.activity, row.receipt)
		if identity in seen:
			continue
		seen.add(identity)
		amount = Decimal(str(row.amount)).quantize(Decimal("0.01"))
		mode = _tender(row)
		if str(day) <= str(row.collected) <= str(last or day):
			by_activity[row.activity][mode] += amount
			if row.activity in ("rooms", "majlis") and getattr(row, "payment_kind", None) == "Advance":
				advances += amount
		if row.activity == "hall":
			hall.append(dict(event=row.booking, collected=str(row.collected), earned=row.earned,
				mode=mode, amount=float(amount)))
	by_activity["total"] = {mode: sum(item[mode] for item in by_activity.values()) for mode in MODES}
	receipts = {k: dict({m: float(a) for m, a in item.items()}, total=float(sum(item.values())))
		for k, item in by_activity.items()}
	revenue = sum(Decimal(str(g["amount"])) for g in groups.values())
	return dict(receipts=receipts, advances=float(advances), revenue=float(revenue), hall=hall)


def activity(params, books, events, collected=None):
	from kamra_erpnext_integration.hall_finance import key
	from kamra_erpnext_integration.official_counters import ADMISSION
	from kamra.sarawat_reception_discount import MAJLIS_CODES

	# Each base row is one receipt. A review may identify a tender but cannot
	# create another payment. Deposits held as security and refunds are excluded.
	args = dict(params, last=params.get("last", params["day"]), majlis=tuple(sorted(MAJLIS_CODES)), outlet=ADMISSION,
		events=tuple(events) or ("",))
	rows = frappe.db.sql("""
		SELECT fp.name AS receipt, s.name AS stay, fp.payment_kind, fp.parent AS folio, fp.posting_date AS collected, fp.mode, fp.amount,
			CASE WHEN rt.room_type_code IN %(rooms)s THEN 'rooms' ELSE 'majlis' END AS activity,
			(SELECT CASE WHEN COUNT(DISTINCT v.provider)=1 THEN MAX(v.provider) END
			 FROM `tabKamra Transfer Review` v WHERE v.property=f.property AND v.status='Approved'
			   AND v.source_reservation=s.name AND (v.source_folio=f.name OR COALESCE(v.source_folio,'')='')
			   AND v.reference=fp.reference AND v.amount=fp.amount AND v.currency='YER') AS wallet
		FROM `tabFolio Payment` fp JOIN `tabFolio` f ON f.name=fp.parent
		JOIN `tabReservation` s ON s.name=f.reservation AND s.property=f.property
		JOIN `tabRoom Type` rt ON rt.name=s.room_type AND rt.property=s.property
		WHERE fp.parenttype='Folio' AND f.property=%(prop)s AND fp.posting_date BETWEEN %(day)s AND %(last)s
		  AND fp.payment_kind IN ('Payment','Advance') AND fp.amount>0
		  AND (rt.room_type_code IN %(rooms)s OR rt.room_type_code IN %(majlis)s)
	""", args, as_dict=True)
	rows.extend(frappe.db.sql("""
		SELECT c.name AS receipt, c.pos_order, c.business_date AS collected, c.mode, c.amount, 'tickets' AS activity,
			(SELECT CASE WHEN COUNT(DISTINCT v.provider)=1 THEN MAX(v.provider) END
			 FROM `tabKamra Transfer Review` v WHERE v.property=c.property AND v.status='Approved'
			   AND v.source_order=c.pos_order AND v.collector=c.posted_by
			   AND v.reference=c.reference AND v.amount=c.amount AND v.currency='YER') AS wallet
		FROM `tabCashier Transaction` c
		JOIN `tabPOS Order` o ON o.name=c.pos_order AND o.property=c.property AND o.outlet=c.outlet
		WHERE c.property=%(prop)s AND c.outlet=%(outlet)s AND c.business_date BETWEEN %(day)s AND %(last)s
		  AND c.kind='Payment' AND c.amount>0 AND o.paid=1 AND o.status='Delivered'
	""", args, as_dict=True))
	hall = frappe.db.sql("""
		SELECT br.name AS receipt, br.parent AS booking, br.receipt_date AS collected,
			br.mode, br.amount, 'hall' AS activity,
			(SELECT CASE WHEN COUNT(DISTINCT v.provider)=1 THEN MAX(v.provider) END
			 FROM `tabKamra Transfer Review` v WHERE v.property=b.property AND v.status='Approved'
			   AND v.source_event=b.name AND v.collector=br.received_by AND v.currency='YER'
			   AND v.reference=br.reference AND v.amount=br.amount) AS wallet
		FROM `tabBanquet Receipt` br JOIN `tabVenue Booking` b ON b.name=br.parent
		WHERE b.property=%(prop)s AND br.parenttype='Venue Booking' AND br.parentfield='receipts'
		  AND br.kind IN ('Advance','Payment') AND br.amount>0
		  AND (br.receipt_date BETWEEN %(day)s AND %(last)s OR br.parent IN %(events)s)
		ORDER BY br.parent,br.receipt_date,br.name
	""", args, as_dict=True)
	if hall:
		keys = {r.booking:key(args["company"],args["prop"],r.booking,"invoice") for r in hall}
		dates = dict(frappe.db.sql("""
			SELECT p.source_key, si.posting_date FROM `tabKamra Posting Record` p
			JOIN `tabSales Invoice` si ON si.name=p.sales_invoice AND si.company=p.company AND si.docstatus=1
			WHERE p.company=%(company)s AND p.source_property=%(prop)s AND p.source_key IN %(invoice_keys)s
			  AND p.status IN ('Posted','Invoiced')
		""", dict(args, invoice_keys=tuple(keys.values()))))
		for row in hall:
			earned = dates.get(keys[row.booking])
			row.earned = str(earned) if earned else None
		rows.extend(hall)
	exclude = set()
	if getattr(getattr(frappe, "local", None), "site", None):
		from kamra_erpnext_integration.receipt_correction import posted
		exclude = {p["payment"] for p in posted(args["day"], args["last"])}
	rows = [r for r in rows if not (r.activity in ("rooms", "majlis") and r.receipt in exclude)]
	if collected is not None:
		collected.extend(row for row in rows if str(params["day"]) <= str(row.collected) <= str(args["last"]))
	return _summary(params["day"], books["groups"], rows, args["last"])
