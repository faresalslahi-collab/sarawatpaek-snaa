"""Official departure desk. Scheduling snapshots never changes stays or payments."""
from contextvars import ContextVar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import hashlib
import json

import frappe
from frappe.utils import getdate
from kamra.authz import require_perm
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY

LOG = "Sarawat Departure Log"
_owner_rates = ContextVar("departure_owner_rates", default=None)
_consent = ContextVar("departure_consent", default=None)


def _now():
	return datetime.now(ZoneInfo("Asia/Aden"))


def _official(prop):
	return getattr(frappe.local, "site", None) == OFFICIAL and prop == PROPERTY


def _check(ok, msg="القرار غير متاح. حدّث بيانات المغادرة."):
	if not ok:
		frappe.throw(msg)


def _owner():
	from kamra.authz import is_agent_identity
	from kamra.sarawat_room_alerts import is_monitor_owner
	return (is_monitor_owner(frappe.session.user) and not is_agent_identity()
		and not getattr(frappe.flags, "kamra_agent_call", False))


def _access(prop):
	from kamra.crs import assert_property_access
	_check(_official(prop))
	assert_property_access(prop)


def _read(dt, filters, fields=None, pluck=None, order_by=None, for_update=False):
	options={"order_by":order_by} if order_by else {}
	rows=frappe.qb.get_query(dt, filters=filters, fields=fields or [pluck], ignore_permissions=True,
		for_update=for_update, **options).run(as_dict=True)
	return [row[pluck] for row in rows] if pluck else rows


def _events(day, kind=None, stay=None, lock=False):
	filters = {"day":day}
	if kind:
		filters["kind"] = kind
	if stay:
		filters["stay"] = stay
	return _read(LOG, filters=filters, fields=["name","stay","actor","kind","payload"],
		order_by="creation desc", for_update=lock)


def _log(day, kind, stay="", data=None, single=False):
	key = f"{day}-{kind}" if single else frappe.generate_hash(length=24)
	frappe.get_doc(dict(doctype=LOG,event_key=key,day=day,kind=kind,stay=stay,
		actor=frappe.session.user,payload=json.dumps(data,ensure_ascii=False,default=str))).insert(ignore_permissions=True)


def _position(doc, *, invoice=None):
	from kamra.checkout_preview import project
	from kamra.deposit import deposit_state
	view = project(doc) if doc.status == "Checked In" else None
	from kamra.checkout import _folio_positions
	rows = _folio_positions(view,reservation=doc.name)
	_check(rows and not doc.group_booking, "تحتاج الفاتورة الجماعية إلى مراجعة مدير الحسابات.")
	held = float(deposit_state(doc).get("held") or 0)
	guest = [r for r in rows if r.folio_type=="Guest"]
	_check(not held or len(guest)==1)
	result = _totals(rows,held)
	if invoice is not None:
		# The departure total covers the entire stay, even when split across bills.
		result["multiple"] = len(rows) != 1 or rows[0].name != invoice.name
		if not result["multiple"] and not doc.is_day_use:
			result["pending_nights"] = _pending_nights(invoice, view.docs.get(invoice.name))
	return result


def _pending_nights(invoice, projected):
	"""Display only unsaved room rows from the same checkout preview. Never post."""
	if projected is None:
		return []
	def night(line):
		return str(line.get("stay_date") or line.posting_date)
	seen = {night(c) for c in invoice.charges if c.charge_type == "Room" and c.auto_posted}
	pending = []
	for c in projected.charges:
		if c.name or c.charge_type != "Room" or not c.auto_posted or c.reservation != invoice.reservation:
			continue
		day = night(c)
		if day in seen or c.total is None:
			return None  # ambiguous preview, do not present duplicate nights
		seen.add(day)
		pending.append(dict(day=day, total=c.total, discount=c.get("reception_discount_amount") or 0,
			before=round(float(c.amount) + float(c.get("reception_discount_amount") or 0), 2)))
	return sorted(pending, key=lambda row: row["day"])


def _totals(rows, held):
	gross=paid=due=credit=0
	for row in rows:
		deposit = held if row.folio_type=="Guest" else 0
		gross += float(row.grand_total or 0)
		paid += float(row.payments_total or 0)-deposit
		balance = round(float(row.balance or 0)+deposit,2)
		due += max(0,balance)
		credit += max(0,-balance)
	return {k:round(v,2) for k,v in dict(gross=gross,paid=paid,due=due,credit=credit).items()}


def estimate(doc, *, invoice=None):
	try:
		return _position(doc) if invoice is None else _position(doc, invoice=invoice)
	except Exception:
		return dict(gross=None,paid=None,due=None,credit=None)


def _active_estimates(names):
	"""One current preview per authorized stay. Never add these to receipts."""
	ids = sorted(set(filter(None, names)))
	if not ids or not _official(PROPERTY):
		return {}
	rows = frappe.get_all("Reservation", filters={"property": PROPERTY,
		"name": ["in", ids], "status": "Checked In"}, fields=["name", "room"], order_by="room asc")
	result = {}
	for row in rows:
		unit = frappe.db.get_value("Room", row.room, "room_number") if row.room else None
		result[row.name] = dict(stay=row.name, unit=unit or "—",
			due=estimate(frappe.get_doc("Reservation", row.name))["due"])
	return result


@frappe.whitelist(methods=["POST"])
@require_perm("Property", "view_snapshot")
def residents(property: str, date: str = ""):
	from kamra.api import front_desk_snapshot
	_access(property)
	snap = front_desk_snapshot(property=property, date=date or None)
	rows = snap["in_house"] + snap["departures"]
	values = _active_estimates(r["name"] for r in rows)
	for row in rows:
		row["expected_due"] = values.get(row["name"], {}).get("due")
	return snap


def _phase(now):
	m = now.hour*60 + now.minute
	return ("حسم المغادرات" if m>=720 else "تواصل مع النزلاء" if m>=660
		else "مغادرات اليوم" if m>=600 else "")


def _due(day, lock=False):
	return _read("Reservation", filters={"property":PROPERTY,"status":"Checked In",
		"check_out_date":["<=",day]}, fields=["name","room","room_type","check_out_date","is_day_use","planned_check_out_time"],
		for_update=lock)


def _majlis(row):
	if not getattr(row,"room_type",None):
		return False
	from kamra.sarawat_majlis_close import _official_majlis
	return _official_majlis({"property":PROPERTY,"room_type":row.room_type})


def _deadline(row,now):
	if getdate(row.check_out_date)<now.date():
		return True
	if _majlis(row):
		return now.hour >= 4
	if row.is_day_use and row.planned_check_out_time:
		return _minutes(row.planned_check_out_time)<=now.hour*60+now.minute
	return now.hour>=12


def _minutes(value):
	h,m = str(value).split(":")[:2]
	return int(h)*60+int(m)


def _late(event,now):
	if event:
		time=json.loads(event.payload)["time"]
		if _minutes(time)>now.hour*60+now.minute:
			return time
	return None


def _label(user):
	return frappe.db.get_value("User", user, "full_name") if user else None


def _rows(now):
	day=now.date()
	events=_events(day)
	ids={r.name for r in _due(day)}
	ids.update(e.stay for e in events if e.kind in ("extended","departed"))
	result=[]
	for name in sorted(ids):
		doc=frappe.get_doc("Reservation",name)
		if not _official(doc.property):
			continue
		history=[e for e in events if e.stay==name]
		state="غادر" if doc.status=="Checked Out" else "مدّد" if getdate(doc.check_out_date)>day else "مستحق"
		latest=next((e for e in history if e.kind in ("offer","accept","late","extended","departed")),None)
		if latest and latest.kind=="offer":
			source=json.loads(latest.payload)["from"]
			if frappe.db.get_value("Cashier Session",source,"status")!="Open":
				latest=None
		late=_late(next((e for e in history if e.kind=="late"),None),now)
		staff=(_label(latest.actor) if latest else _label(doc.checked_in_by)) or "أنشأ الحجز "+(_label(doc.owner) or "—")
		result.append(dict(id=name,unit=frappe.db.get_value("Room",doc.room,"room_number") if doc.room else "—",
			type=doc.room_type,majlis=_majlis(doc),end=str(doc.check_out_date),state=state,staff=staff,late=late,
			offer=latest.name if latest and latest.kind=="offer" else None,
			mine=bool(latest and latest.actor==frappe.session.user), **estimate(doc)))
	return result


def tick():
	if not _official(PROPERTY):
		return
	now=_now()
	if now.hour<10:
		return
	day=now.date()
	for kind,minute in (("noon",720),("escalation",750)):
		if now.hour*60+now.minute<minute or _events(day,kind):
			continue
		rows=_rows(now)
		if kind=="escalation":
			rows=[r for r in rows if r["state"]=="مستحق" and not r["late"]]
		_log(day,kind,data=dict(stamp=now.strftime("%H:%M"),rows=rows),single=True)


def _shift(lock=False):
	rows=_read("Cashier Session",filters=dict(property=PROPERTY,user=frappe.session.user,
		status="Open",outlet=["is","not set"]),pluck="name",for_update=lock)
	return rows[0] if len(rows)==1 else None


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation","handle_stays")
def board(property: str):
	_access(property)
	now=_now()
	shift = _shift()
	# Never broadcast a departure reminder. The form opts in only when handing over.
	previous = False
	if shift and now.hour < 12:
		day = frappe.db.get_value("Cashier Session", shift, "business_date")
		previous = bool(day and getdate(day) == now.date() - timedelta(days=1))
	result=dict(owner=_owner(),day=str(now.date()),phase=_phase(now),rows=_rows(now),
		shift=bool(shift),handoverShift=shift if previous else None,
		untilNoon=(12-now.hour)*3600-now.minute*60-now.second if previous else 0)
	if result["owner"]:
		coverage = _owner_cover(shift, now.date())
		if coverage:
			result["hallCover"], result["emptyShift"] = coverage
		for kind in ("noon","escalation"):
			items=_events(now.date(),kind)
			if items:
				snapshot=json.loads(items[0].payload)
				if kind=="noon":
					result.update(noon=snapshot["rows"],stamp=snapshot["stamp"])
				else:
					result["escalation"]=len(snapshot["rows"])
					if result["escalation"]:
						result["phase"]="تنبيه تأخر المغادرة"
	if shift:
		result["reviewShift"] = shift
		result["blockingRooms"] = [] if result.get("hallCover") else _blocking_rooms(shift, now, False)
	return result


def _owner_cover(session, day, lock=False):
	"""Owner-only empty shift or verified hall receipts. The reception shift remains subject to every departure."""
	if not session or not _owner():
		return
	from kamra.sarawat_retail import official_hall
	venue = official_hall()
	actor = frappe.session.user
	suffix = " FOR UPDATE" if lock else ""
	desks = frappe.db.sql("""
		SELECT s.name, c.cashier_id FROM `tabCashier Session` s
		JOIN `tabCashier` c ON c.name=s.cashier AND c.property=s.property AND c.user=s.user
		JOIN `tabUser` u ON u.name=s.user AND u.enabled=1
		JOIN `tabProperty` p ON p.name=s.property AND p.business_date=s.business_date
		WHERE s.property=%s AND s.status='Open' AND COALESCE(s.outlet,'')=''
		  AND c.disabled=0 AND ((s.name=%s AND s.user=%s AND c.cashier_id='FARES')
		    OR (s.user<>%s AND c.cashier_id IN ('AYMEN','ABDO')))
		ORDER BY s.name""" + suffix, (PROPERTY, session, actor, actor))
	if (session, "FARES") not in desks:
		return
	cover = [cid for sid, cid in desks if sid != session]
	if not cover:
		return
	receipts = frappe.db.sql("""
		SELECT t.name, b.name FROM `tabCashier Transaction` t
		JOIN `tabCashier Session` s ON s.name=t.session
		LEFT JOIN `tabBanquet Receipt` r ON t.notes=CONCAT('Hall receipt: ',r.parent,' / ',r.name)
		  AND r.parenttype='Venue Booking' AND r.parentfield='receipts'
		  AND r.amount=t.amount AND r.mode=t.mode AND r.received_by=t.posted_by
		LEFT JOIN `tabVenue Booking` b ON b.name=r.parent AND b.property=s.property AND b.venue=%s
		  AND t.property=s.property AND t.business_date=s.business_date AND t.posted_by=s.user
		  AND t.kind='Payment' AND t.amount>0 AND t.mode IN ('Cash','Bank Transfer')
		  AND COALESCE(t.folio,'')='' AND COALESCE(t.pos_order,'')=''
		WHERE t.session=%s""" + suffix, (venue, session))
	if receipts:
		if not venue or not all(booking for _, booking in receipts):
			return
	else:
		# A net zero after sales or reversals is not an empty shift.
		fields = ["opening_float", "system_cash", "system_card", "system_upi", "system_other",
		          "paid_outs", "drops", "petty_cash", "expected_cash", "counted_cash", "variance"]
		values = frappe.db.get_value("Cashier Session", session, fields, as_dict=True, for_update=lock)
		if not isinstance(values, dict) or any(key not in values or (values[key] or 0) != 0 for key in fields):
			return
	for row in _due(day, lock):
		event = next((e for e in _events(day, stay=row.name, lock=lock) if e.kind=="accept"), None)
		if event and json.loads(event.payload)["to"] == session:
			return
	return " / ".join(cover), not receipts


def guard_shift(doc, counted_cash=None):
	if not _official(doc.property) or doc.outlet:
		return
	now=_now()
	if getattr(doc,"user",None) == frappe.session.user:
		coverage = _owner_cover(doc.name, now.date(), True)
		if coverage:
			if coverage[1] and (counted_cash is None or float(counted_cash) != 0):
				frappe.throw("يشترط أن يكون النقد المحسوب صفراً للوردية الفارغة. راجع العدّ الفعلي.")
			return
	rooms = _blocking_rooms(doc.name, now, True)
	if rooms:
		from html import escape
		frappe.throw("مغادرات مستحقة دون تسليم مقبول لوردية مفتوحة (" +
		             escape("، ".join(rooms)) + "). راجع متابعة المغادرات قبل الإقفال.")


def _blocking_rooms(session, now, lock):
	rooms = []
	for row in _due(now.date(), lock):
		if not _deadline(row, now):
			continue
		events = _events(now.date(), stay=row.name, lock=lock)
		if _late(next((e for e in events if e.kind == "late"), None), now):
			continue
		accepted = next((e for e in events if e.kind == "accept"), None)
		if accepted:
			data = json.loads(accepted.payload)
			if data["from"] == session and frappe.db.get_value(
				"Cashier Session", data["to"], "status", for_update=lock) == "Open":
				continue
		unit = frappe.db.get_value("Room", row.room, "room_number") if row.room else None
		rooms.append(str(unit or row.name))
	return sorted(set(rooms))


def _handover(doc,action,target,day):
	shift=_shift(True)
	_check(shift and getdate(doc.check_out_date)<=day)
	events=_events(day,stay=doc.name,lock=True)
	previous=next((e for e in events if e.kind in ("offer","accept")),None)
	if action=="offer":
		if previous:
			last=json.loads(previous.payload)
			other=last.get("to") or last["from"]
			_check((previous.kind=="accept" and other==shift) or
				frappe.db.get_value("Cashier Session",other,"status",for_update=True)!="Open")
		_log(day,"offer",doc.name,{"from":shift})
	else:
		_check(previous and previous.kind=="offer" and previous.name==target and previous.actor!=frappe.session.user)
		source=json.loads(previous.payload)["from"]
		_check(source!=shift and frappe.db.get_value("Cashier Session",source,"status",for_update=True)=="Open")
		_log(day,"accept",doc.name,{"from":source,"to":shift})
	return {"ok":True}


def _extension_due(totals, before, after):
	# No credit on a different folio can offset a guest debt.
	return round(totals["due"]+max(0,float(after)-float(before)-totals["credit"]),2)


def _authorized(doc,action,target,value):
	return (_consent.get()==(doc.name,action,str(target),round(float(value),2)) and _owner())


def guard_time(doc,etd):
	if not _official(doc.property) or doc.status!="Checked In":
		return
	if _majlis(doc):
		_check(etd and _minutes(etd)==240,"موعد نهاية المجلس 4 فجرًا دون تمديد.")
		return
	if _minutes(etd or "12:00")>_minutes(doc.planned_check_out_time or "12:00"):
		_check(_authorized(doc,"late",_minutes(etd or "12:00"),0),"تأخير المغادرة يحتاج موافقة فارس.")


def validate_change(doc,old):
	if doc.status=="Checked In" and (not old or old.status!="Checked In") and _official(doc.property):
		from kamra.sarawat_current_till import require_reception_day
		require_reception_day(doc.property)
	if not old or old.status!="Checked In" or not _official(old.property):
		return
	_check(doc.property==old.property)
	if str(doc.planned_check_out_time)!=str(old.planned_check_out_time):
		guard_time(old,doc.planned_check_out_time)
	if getdate(doc.check_out_date)<=getdate(old.check_out_date):
		return
	_check(doc.status=="Checked In" and doc.room and doc.room==old.room and not doc.group_booking)
	conflict=frappe.db.sql("""
		SELECT name FROM `tabReservation` WHERE property=%s AND room=%s AND name<>%s
		AND status NOT IN ('Cancelled','No Show','Checked Out','Waitlist','Inquiry','Quoted')
		AND check_in_date<%s AND check_out_date>=%s LIMIT 1 FOR UPDATE
	""",(PROPERTY,doc.room,doc.name,doc.check_out_date,old.check_out_date))
	_check(not conflict,"يوجد حجز لاحق يتعارض مع التمديد.")
	if not _authorized(doc,"extend",doc.check_out_date,doc.amount_after_tax):
		_check(float(doc.amount_after_tax)>float(old.amount_after_tax)
			and not _position(doc)["due"] and not doc.company
			and not _extension_due(_position(old),old.amount_after_tax,doc.amount_after_tax),
			"يلزم سداد كامل المتبقي والتمديد أو موافقة فارس من شاشة المغادرات.")


def record_change(doc,old):
	if not old or not _official(doc.property) or old.status!="Checked In":
		return
	day=_now().date()
	if doc.status=="Checked Out":
		_log(day,"departed",doc.name,{"end":str(old.check_out_date)})
	elif getdate(doc.check_out_date)>getdate(old.check_out_date):
		_log(day,"extended",doc.name,{"original":str(old.check_out_date),"end":str(doc.check_out_date)})


def require_settled(doc, position):
	"""No owner/agent exception. Check each folio so credits cannot mask debt."""
	if not _official(doc.property):
		return
	_check(not position["to_city_ledger"] and not (position["group_bill"] or {}).get("owed"),
		"تحتاج مديونية الشركات والمجموعات إلى مراجعة منفصلة من فارس.")
	_check(not position["owed"] and not position["refund_due"]
		and not any(float(row["balance"]) != 0 for row in position["folios"]),
		"تعذرت المغادرة. راجع رصيد كل فاتورة والمقدمات والحوالات حتى يصبح الرصيد صفرًا. لا تكرر التحصيل.")


def _stay(name,lock):
	_check(isinstance(name,str) and name)
	if lock:
		frappe.db.get_value("Property",PROPERTY,"name",for_update=True)
	doc=frappe.get_doc("Reservation",name,for_update=lock)
	_check(doc.property==PROPERTY and doc.status=="Checked In")
	doc.check_permission("read")
	return doc


def guard_fee(folio):
	if getattr(frappe.local,"site",None)!=OFFICIAL:
		return
	bill=frappe.db.get_value("Folio",folio,["property","reservation"],as_dict=True)
	if bill and _official(bill.property):
		ctx=_consent.get()
		_check(ctx and ctx[:2]==(bill.reservation,"late") and _owner(),
			"رسوم التأخير تُعتمد من حساب فارس في شاشة المغادرات.")


def _prepare_owner_rate(doc, target, nightly, lock=False):
	"""Prepare a direct double-room extension in memory, never post a charge."""
	from kamra.folio import _business_date, _charge_posted, charged_nights
	_check(_official(doc.property) and _owner() and doc.status == "Checked In")
	_check(type(nightly) in (int, float) and 0 < nightly <= 100000000 and int(nightly) == nightly,
		"أدخل سعر الليلة بالريال الصحيح.")
	code = frappe.db.get_value("Room Type", {"property":PROPERTY, "name":doc.room_type}, "room_type_code")
	_check(doc.room and code == "DBL"
		and doc.source in ("Manual", "Walk-in", "Phone", "PMS")
		and not any(doc.get(k) for k in ("is_day_use", "company", "group_booking", "meal_plan",
			"agreed_rate", "rate_plan", "voucher", "ota_ref", "channel", "pets", "over_capacity_charge")),
		"السعر الخاص متاح للإقامة المباشرة في الغرفة المزدوجة فقط.")
	start, end, until = map(getdate, (doc.check_in_date, doc.check_out_date, target))
	_check(start < end and end >= getdate(_business_date(doc.property)) and 0 < (until-end).days <= 365)
	prior = {str(start + timedelta(days=i)) for i in range((end-start).days)}
	rows = {str(r.stay_date):r for r in doc.night_rates}
	held = charged_nights(doc.name)
	_check(len(rows) == len(doc.night_rates) and set(rows) == set(held) == prior,
		"راجع الليالي السابقة. لا يمكن تعديل ليلة سبق ترحيلها.")
	_check(all(not h["tax"] and not h["levy_base"] and not h["levy_tax"]
		and h["base"] == float(rows[d].rate) and _charge_posted(doc.name, "Room", d)
		for d,h in held.items()) and sum(h["base"] for h in held.values()) == float(doc.amount_after_tax),
		"رسوم الليالي السابقة لا تطابق الحجز.")
	bills = _read("Folio", filters=dict(property=PROPERTY, reservation=doc.name,
		folio_type="Guest", status="Open"), pluck="name", for_update=lock)
	_check(len(bills) == 1, "يلزم حساب نزيل مفتوح واحد للتمديد.")
	expected = {d:h["base"] for d,h in held.items()}
	for d,row in rows.items():
		row.hand_price = expected[d]
	for i in range((until-end).days):
		day = str(end + timedelta(days=i))
		doc.append("night_rates", {"stay_date":day, "hand_price":nightly})
		expected[day] = nightly
	doc.auto_price = 0
	doc.reception_tariff = doc.reception_discount_amount = 0
	return expected


def approved_extension_rates(doc, old):
	"""Only the locked document inside decide(), with the exact reviewed nightly map."""
	scope = _owner_rates.get()
	if not scope or scope[0] is not doc:
		return False
	expected = scope[1]
	_check(old and _official(doc.property) and old.property == doc.property
		and old.name == doc.name and old.room == doc.room and old.room_type == doc.room_type
		and old.status == doc.status == "Checked In"
		and getdate(old.check_in_date) == getdate(doc.check_in_date)
		and getdate(old.check_out_date) < getdate(doc.check_out_date)
		and not doc.auto_price and not doc.reception_tariff and not doc.reception_discount_amount
		and _authorized(doc, "extend", doc.check_out_date, sum(expected.values()))
		and len(doc.night_rates) == len(expected)
		and {str(r.stay_date):r.hand_price for r in doc.night_rates} == expected)
	return True


def _match_rates(rows, expected, total):
	_check(len(rows) == len(expected) and rows == expected and float(total) == sum(expected.values()),
		"اختلاف في سعر الليالي. لم يُحفظ التمديد.")


def _plan(doc,action,target,fee,nightly=None):
	from kamra.api import amend_stay_preview
	_check(not _majlis(doc),"لا تمديد ولا تأخير للمجالس. تنتهي الفترة الساعة 4 فجرًا.")
	_check(action in ("extend","late") and isinstance(target,str))
	fee=float(fee)
	now=_now()
	p=_position(doc)
	due=p["due"]
	amount=0
	if action=="extend":
		_check(target and getdate(target)>getdate(doc.check_out_date) and str(getdate(target))==target)
		if nightly is None:
			quote=amend_stay_preview(doc.name,str(doc.check_in_date),target)
		else:
			from kamra.api import _reprice_preview
			_check(_owner() and not fee)
			shadow = _stay(doc.name, False)
			expected = _prepare_owner_rate(shadow, target, nightly)
			quote = _reprice_preview(shadow, check_out_date=target)
			_check(not quote.get("charged_nights", {}).get("credit_total"))
			_match_rates({n["date"]:float(n["rate"]) for n in quote["nights"]}, expected, quote["new_amount"])
		amount=quote["new_amount"]
		remaining=_extension_due(p,quote["current_amount"],amount)
		_check(_owner() or not remaining,
			f"المتبقي السابق {due:,.0f} والتغيير {quote['difference']:,.0f} ريال. يلزم السداد أو اعتماد فارس.")
		message=f"تمديد حتى {target} · تغير السعر {quote['difference']:,.0f} · المتبقي المتوقع {remaining:,.0f} ريال"
	else:
		_check(_owner(),"هذا القرار لحساب فارس فقط.")
		_check(not doc.is_day_use and now.date()==getdate(doc.check_out_date) and doc.room)
		_check(len(target)==5 and datetime.strptime(target,"%H:%M").strftime("%H:%M")==target
			and _minutes(target)>max(720,now.hour*60+now.minute))
		_check(isinstance(fee,(float,int)) and 0<=fee<=100000000 and int(fee)==fee)
		_check(not _events(now.date(),"late",doc.name,True),"سبق اعتماد تأخير لهذه الإقامة.")
		for arrival in _read("Reservation",filters={"property":PROPERTY,"room":doc.room,
				"check_in_date":now.date(),"name":["!=",doc.name],"status":["not in",["Cancelled","No Show","Waitlist"]]},
				fields=["planned_check_in_time"],for_update=True):
			_check(arrival.planned_check_in_time and _minutes(arrival.planned_check_in_time)>=_minutes(target),
				"تحقق من موعد وصول الحجز التالي.")
		message=f"تأخير المغادرة حتى {target} برسوم {fee:,.0f} ريال قبل الضريبة. لن تمدد الإقامة تلقائيًا."
	plan=dict(id=doc.name,action=action,target=target,fee=fee,message=message)
	if nightly is not None:
		_check(action == "extend")
		plan["nightly"] = nightly
		plan["message"] += f" · سعر الليلة المضافة {nightly:,.0f} · إجمالي الإقامة {amount:,.0f} ريال دون تحصيل"
	state=[plan,amount,doc.modified,doc.room,p,now.date(),frappe.session.user]
	plan["digest"]=hashlib.sha256(json.dumps(state,default=str,sort_keys=True).encode()).hexdigest()
	return plan,amount


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation","handle_stays")
def preview(property:str,id:str,action:str,target:str="",fee:float=0,digest:str="",nightly:float | None=None):
	_access(property)
	return _plan(_stay(id,False),action,target,fee,nightly)[0]


@frappe.whitelist(methods=["POST"])
@require_perm("Reservation","handle_stays")
def decide(property:str,id:str,action:str,target:str="",fee:float=0,digest:str="",nightly:float | None=None):
	from kamra.api import amend_stay, add_folio_charge
	_access(property)
	doc=_stay(id,True)
	day=_now().date()
	if action in ("offer","accept"):
		return _handover(doc,action,target,day)
	plan,amount=_plan(doc,action,target,fee,nightly)
	fee=plan["fee"]
	_check(digest==plan["digest"],"تغيرت بيانات القرار. أعد المعاينة.")
	scope=(id,action,str(_minutes(target)) if action=="late" else target,round(float(amount),2))
	token=_consent.set(scope if _owner() else None)
	try:
		if action=="extend":
			if nightly is None:
				change=amend_stay(id,str(doc.check_in_date),target,confirm_price=1)
			else:
				from kamra.api import _amend_dates
				expected = _prepare_owner_rate(doc, target, nightly, lock=True)
				rate_token = _owner_rates.set((doc, expected.copy()))
				try:
					change = _amend_dates(doc, str(doc.check_in_date), target, confirm_price=1,
						note=f"Owner extension at {nightly:,.0f} YER per added night")
				finally:
					_owner_rates.reset(rate_token)
				_match_rates({str(r.stay_date):float(r.rate) for r in doc.night_rates}, expected, doc.amount_after_tax)
			_check(float(change["amount_after_tax"])==float(amount))
		else:
			if fee:
				bills=_read("Folio",filters=dict(property=PROPERTY,reservation=id,
					status="Open",folio_type="Guest"),pluck="name",for_update=True)
				_check(len(bills)==1 and not frappe.db.exists("Folio Charge",dict(parent=bills[0],charge_type="Late Checkout")),
					"راجع حساب النزيل ورسوم التأخير السابقة.")
				add_folio_charge(bills[0],"Late Checkout","تأخير المغادرة حتى "+target,fee,reservation=id)
			doc.planned_check_out_time=target+":00"
			doc.save()
		_log(day,"late" if action=="late" else "decision",id,dict(plan,time=target,amount=amount))
		return {"ok":True}
	finally:
		_consent.reset(token)


def private_log_query(user=None, **kwargs):
	"""Only the guarded board may expose departure snapshots."""
	return "1=0"


def private_log_permission(doc, **kwargs):
	return False
