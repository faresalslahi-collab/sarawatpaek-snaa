"""Owner-only rental analysis. All dates are property business dates."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

import frappe
from kamra.authz import is_agent_identity, require_perm
from kamra.sarawat_daily import CLOSED, COMPANY, _money, _period_read
from kamra.sarawat_manager import _valid
from kamra.sarawat_monitor import _guard
from kamra.sarawat_reception_discount import ROOM_CODES, MAJLIS_CODES, _max_discount


def _pricing(row, extra):
    # The locked night already includes reception concessions.
    posted = bool(row.lines)
    priced = posted or (row.occupied and row.nightly is not None)
    offered = _money(row.discount if posted else row.offered) if priced else Decimal(0)
    rate = _money(row.rental if posted else row.nightly) if priced else None
    official = None
    if priced and (not posted or row.lines == 1):
        official = _money(row.tariff) or (rate + offered if offered else None)
    net = rate - extra if priced else None
    warning = ""
    if official and net is not None and net < official - _max_discount(official, row.code):
        warning = "دون حد الاستقبال · راجع الاعتماد"
    if extra and not posted:
        warning = "تسوية بلا رسم مرحّل في اليوم"
        net = None
    return dict(official=official, net=net, reception=offered, extra=extra,
                posted=posted, warning=warning, priced=bool(priced))


def _categories(pricing, campaign, approved):
    # Source and amount are separate facts. No inference from a similar price.
    reception, extra = pricing["reception"], pricing["extra"]
    gross, net = pricing["official"], pricing["net"]
    offer = None if campaign and pricing["priced"] else Decimal(0)
    if offer is None and gross and net is not None and not reception and 0 <= net + extra <= gross:
        offer = gross - net - extra
    return dict(campaign=campaign, offer=offer, exception=extra if approved else 0,
                unclassified=0 if approved else extra)


def _data(prop, day, report, trace, *, breakdown=False):
    from kamra.sarawat_room_allocations import load_refs, split
    from kamra.sarawat_activity import _tender
    from kamra.sarawat_campaign_capacity import is_campaign_record
    args = dict(prop=prop, day=day, codes=tuple(sorted(ROOM_CODES | MAJLIS_CODES)))
    stays = frappe.db.sql("""
        SELECT s.name AS stay, r.room_number AS unit, rt.room_type_code AS code,
          s.property,s.source,s.idempotency_key,
          s.reception_tariff AS tariff, u.full_name AS creator, i.full_name AS clerk,
          (s.status IN ('Checked In','Checked Out') AND s.check_in_date<=%(day)s AND
           (COALESCE(s.check_out_business_date,s.check_out_date)>%(day)s OR
           (s.is_day_use=1 AND s.check_in_date=%(day)s))) AS occupied,
          (SELECT MAX(n.rate) FROM `tabReservation Night Rate` n WHERE n.parent=s.name
            AND n.parenttype='Reservation' AND n.stay_date=%(day)s) AS nightly,
          (SELECT MAX(n.reception_discount_amount) FROM `tabReservation Night Rate` n
            WHERE n.parent=s.name AND n.parenttype='Reservation' AND n.stay_date=%(day)s) AS offered
        FROM `tabReservation` s JOIN `tabRoom Type` rt ON rt.name=s.room_type AND rt.property=s.property
        LEFT JOIN `tabRoom` r ON r.name=s.room AND r.property=s.property
        LEFT JOIN `tabUser` u ON u.name=s.owner LEFT JOIN `tabUser` i ON i.name=s.checked_in_by
        WHERE s.property=%(prop)s AND rt.room_type_code IN %(codes)s AND s.docstatus<2
        AND ((s.check_in_date<=%(day)s AND COALESCE(s.check_out_business_date,s.check_out_date)>=%(day)s)
          OR EXISTS (SELECT 1 FROM `tabFolio` f WHERE f.reservation=s.name AND f.property=s.property
            AND (EXISTS (SELECT 1 FROM `tabFolio Payment` p WHERE p.parent=f.name AND p.posting_date=%(day)s)
              OR EXISTS (SELECT 1 FROM `tabFolio Charge` c WHERE c.parent=f.name AND c.posting_date=%(day)s))))
        ORDER BY r.room_number,s.name
    """,args,as_dict=True)
    ids = tuple(s.stay for s in stays) or ("",)
    tariffs = {}
    if frappe.db.has_column("Reservation Night Rate", "report_tariff"):
        tariffs = dict(frappe.db.sql("""
            SELECT parent,report_tariff FROM `tabReservation Night Rate`
            WHERE parenttype='Reservation' AND parent IN %(ids)s AND stay_date=%(day)s
              AND report_tariff>0
        """,dict(args,ids=ids)))
    bills, cuts, payments = defaultdict(list), defaultdict(list), defaultdict(list)
    for f in frappe.db.sql("""
        SELECT f.name, f.reservation AS stay, f.balance FROM `tabFolio` f
        WHERE f.property=%(prop)s AND f.docstatus<2 AND f.reservation IN %(ids)s
    """,dict(args,ids=tuple(s.stay for s in stays) or ("",)),as_dict=True):
        bills[f.stay].append(f)
    charges = defaultdict(list)
    for c in frappe.db.sql("""
        SELECT COALESCE(NULLIF(c.reservation,''),f.reservation) AS stay,c.parent,c.amount,
          c.charge_type,c.reception_discount_amount AS discount,c.allowance_serial,a.reason_code,
          u.full_name AS approved
        FROM `tabFolio Charge` c JOIN `tabFolio` f ON f.name=c.parent
        LEFT JOIN `tabAllowance Request` a ON a.folio=f.name AND a.property=f.property
          AND a.serial=c.allowance_serial AND a.status='Approved' AND a.serial!=''
        LEFT JOIN `tabUser` u ON u.name=a.decided_by
        WHERE f.property=%(prop)s AND c.posting_date=%(day)s AND c.parenttype='Folio'
          AND c.charge_type IN ('Room','Rate Adjustment','Discount','Allowance')
    """,args,as_dict=True):
        if c.charge_type in ("Room","Rate Adjustment"):
            charges[c.stay].append(c)
        elif c.allowance_serial and c.approved:
            cuts[c.stay].append(c)
    extra = defaultdict(Decimal)
    for stay, value in trace["cuts"]:
        extra[stay] += _money(value)
    seen = set()
    hall = []
    for p in trace["receipts"]:
        key = (p.activity,p.receipt)
        if key in seen:
            continue
        seen.add(key)
        if p.activity == "hall":
            hall.append(dict(booking=p.booking, paid=p.amount, mode=_tender(p), invoice=p.earned))
        elif p.activity in ("rooms","majlis"):
            payments[p.stay].append(p)
    refs = load_refs(prop, COMPANY, day, payments) if breakdown else {}
    references = {}
    for prior in frappe.db.sql("""
        SELECT COALESCE(NULLIF(c.reservation,''),f.reservation) AS stay, c.posting_date,
            c.amount+c.reception_discount_amount AS price
        FROM `tabFolio Charge` c JOIN `tabFolio` f ON f.name=c.parent
        WHERE f.property=%(prop)s AND c.parenttype='Folio' AND c.posting_date<%(day)s
          AND c.charge_type='Room' AND c.reception_discount_amount>0 AND c.amount>0
          AND COALESCE(NULLIF(c.reservation,''),f.reservation) IN %(ids)s
        ORDER BY c.posting_date DESC,c.name
    """,dict(args,ids=tuple(s.stay for s in stays if not s.tariff) or ("",)),as_dict=True):
        references.setdefault(prior.stay, f"قبل الخصم في {prior.posting_date} كان {_money(prior.price):,.0f} ريال")
    result = []
    for s in stays:
        items = charges[s.stay]
        if not (s.occupied or items or payments[s.stay] or extra[s.stay]):
            continue
        s.lines = len(items)
        s.rental = sum(_money(c.amount) for c in items)
        s.discount = sum(_money(c.discount) for c in items)
        s.tariff = tariffs.get(s.stay) or s.tariff
        pricing = _pricing(s, extra[s.stay])
        tender = defaultdict(Decimal)
        for p in payments[s.stay]:
            tender[_tender(p)] += _money(p.amount)
        vouchers = cuts[s.stay]
        if not extra[s.stay] or sum(-_money(c.amount) for c in vouchers) != extra[s.stay]:
            vouchers = []
        campaign = is_campaign_record(s)
        categories = _categories(pricing,campaign,bool(vouchers))
        if campaign and not extra[s.stay] and pricing["warning"].startswith("دون"):
            pricing["warning"] = ""
        result.append(dict(**pricing, **categories, receipts=[dict(id=p.receipt,mode=_tender(p),amount=p.amount) for p in payments[s.stay]],
            reference=references.get(s.stay,"") if pricing["priced"] and not pricing["official"] else "", unit=s.unit, stay=s.stay, creator=s.creator, clerk=s.clerk,
            sector="rooms" if s.code in ROOM_CODES else "majlis", occupied=bool(s.occupied),
            allocation=split(day, payments[s.stay], refs) if breakdown and s.code in ROOM_CODES else None,
            bills=sorted({f.name for f in bills[s.stay]} | {c.parent for c in items}),
            due=sum(max(_money(f.balance),0) for f in bills[s.stay]) if bills[s.stay] else None,
            vouchers=[dict(id=c.allowance_serial, by=c.approved, reason=c.reason_code) for c in vouchers],
            paid=sum(tender.values()), cash=tender["Cash"], transfer=sum(tender.values())-tender["Cash"]-tender["other"],
            other=tender["other"]))
    inventory = frappe.db.sql("""
        SELECT r.room_number AS unit,r.housekeeping_status AS housekeeping,
          EXISTS(SELECT 1 FROM `tabRoom Block` b WHERE b.room=r.name AND b.property=r.property
            AND b.block_status='Active' AND b.from_date<=%(day)s AND b.to_date>%(day)s) AS blocked,
          EXISTS(SELECT 1 FROM `tabReservation` a WHERE a.room=r.name AND a.property=r.property
            AND a.status='Confirmed' AND a.check_in_date<=%(day)s
            AND (a.check_out_date>%(day)s OR (a.is_day_use=1 AND a.check_in_date=%(day)s))) AS held
        FROM `tabRoom` r JOIN `tabRoom Type` rt ON r.room_type=rt.name AND r.property=rt.property
        WHERE r.property=%(prop)s AND rt.room_type_code IN %(rooms)s
    """,dict(args,rooms=tuple(sorted(ROOM_CODES))),as_dict=True)
    current = str(day)==report["current"]
    occupied = {s.unit for s in stays if s.occupied and s.code in ROOM_CODES and s.unit}
    stock = {r.unit for r in inventory if not r.blocked and (not current or r.housekeeping!="Out of Order")}
    available = stock - occupied - {r.unit for r in inventory if r.held}
    return dict(rows=result,occupied=len(occupied),capacity=len(stock|occupied),
        vacant=len(available) if current else None,
        corrections=[dict(journal=j,amount=v,original=d) for j,v,d in trace["corrections"]],
        hall=hall,hallRevenue=report["books"]["groups"]["hall"]["amount"],
        adjustments=report["books"]["prior_room_corrections"])


def _comparison(prop, first, last):
    """Use a separate read of posted income and receipts. No historic allowance replay."""
    from kamra.sarawat_activity import activity
    profiles = frappe.conf.get("kamra_native_folio_services") or {}
    accounts = {
        "rooms": {profiles.get(k, {}).get("income_account") for k in ("1000","1010")},
        "majlis": {((frappe.conf.get("kamra_native_private_majlis_revenue") or {}).get("mapping") or {}).get("income_account")},
        "hall": {(frappe.conf.get("sarawat_hall_finance") or {}).get("income_account")},
    }
    for group in accounts.values():
        group.discard(None)
        group.discard("")
    params = dict(prop=prop,day=first,last=last,company=COMPANY,rooms=tuple(sorted(ROOM_CODES)))
    values = {k:dict(earned=None,paid=None) for k in accounts}
    try:
        income = dict(frappe.db.sql("""
            SELECT a.name,SUM(g.credit-g.debit)
            FROM `tabAccount` a LEFT JOIN `tabGL Entry` g ON g.company=a.company AND g.account=a.name
              AND g.posting_date BETWEEN %(day)s AND %(last)s AND g.is_cancelled=0
            WHERE a.company=%(company)s AND a.root_type='Income' AND a.is_group=0
              AND a.account_currency='YER' AND a.disabled=0 GROUP BY a.name
        """,params))
        for k, names in accounts.items():
            if names and names <= income.keys() and not any(names & v for other,v in accounts.items() if other!=k):
                values[k]["earned"] = sum(_money(income[n]) for n in names)
    except frappe.PermissionError:
        raise
    except Exception:
        pass  # Unavailable remains null, never zero.
    try:
        groups = {key:dict(amount=0) for key in (*accounts, "tickets")}
        payments = activity(params,dict(groups=groups),[])["receipts"]
        for k in accounts:
            values[k]["paid"] = payments[k]["total"]
    except frappe.PermissionError:
        raise
    except Exception:
        pass
    return dict(start=str(first),end=str(last),source="دفتر ERPNext وسندات كامرا",values=values)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session","view_tills")
def report(property: str, day: str = "", span: int = 1, brief: int = 0):
    _guard(property)
    if is_agent_identity() or frappe.flags.get("kamra_agent_call") or not _valid():
        frappe.throw("للمالك فقط",frappe.PermissionError)
    current = str(frappe.db.get_value("Property",property,"business_date"))
    last = frappe.get_all("Night Audit Run",filters={"property":property,"business_date":["<",current],
        "status":["in",CLOSED]},pluck="business_date",order_by="business_date desc",limit_page_length=1)
    selected = date.fromisoformat(day or str(last[0] if last else current))
    if selected.isoformat()>current or int(span) not in (1,7,30):
        frappe.throw("تحقق من تاريخ التقرير.")
    trace = dict(earned=[],corrections=[],cuts=[])
    iso = selected.isoformat()
    if int(brief) and (iso >= current or not frappe.db.exists("Night Audit Run",
            dict(property=property,business_date=iso,status=["in",CLOSED]))):
        return dict(day=iso, closed=False)
    data = _period_read(property,iso,iso,trace)
    result = _data(property,selected,data,trace,breakdown=True)
    if int(brief):
        from kamra.sarawat_brief import details
        return dict(**result,day=iso,closed=True,**details(iso,data,result["rows"]))
    previous = selected-timedelta(days=1)
    result["previous"] = None
    try:
        history = dict(earned=[],corrections=[],cuts=[])
        prior = _period_read(property,str(previous),str(previous),history)
        previous_rows = _data(property,previous,prior,history)["rows"]
        result["previous"] = {}
        for k in ("rooms","majlis"):
            priced = [r for r in previous_rows if r["sector"]==k and r["priced"]]
            if priced and all(r["net"] is not None for r in priced):
                result["previous"][k] = sum(r["net"] for r in priced)/len(priced)
    except frappe.PermissionError:
        raise
    except Exception:
        result["previous"] = None
    periods = []
    duration = timedelta(days=int(span))
    for end in (selected,selected-duration):
        first = end-duration+timedelta(days=1)
        periods.append(_comparison(property,first,end))
    return dict(**result,day=iso,current=current,periods=periods,closed=bool(frappe.db.exists(
        "Night Audit Run",dict(property=property,business_date=iso,status=["in",CLOSED]))))


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session","view_tills")
def send_dec30(property: str):
    """Single closed-day owner request. No configurable destination or date."""
    _guard(property)
    if is_agent_identity() or frappe.flags.get("kamra_agent_call") or not _valid():
        frappe.throw("للمالك فقط", frappe.PermissionError)
    from kamra.sarawat_digest import _block, _deliver, _key, _now, _recipient
    day = date(2026, 12, 30)
    if day >= _now().date() or str(frappe.db.get_value("Property", property, "business_date")) <= str(day):
        return "يوم العمل لم ينتهِ"
    if frappe.db.exists("Integration Request", _key(day)):
        return "يوجد طلب سابق لهذا اليوم. لم يتكرر الإرسال."
    blocked = _block()
    if blocked or not (_recipient() or "").endswith("1664"):
        return blocked or "راجع رقم المالك"
    result = _deliver(day)
    if result is True:
        return "قبلت ميتا طلب إرسال تقرير 30 ديسمبر. التسليم غير مؤكد."
    if result is False:
        return "تعذر تأكيد الإرسال. راجع سجل الطلب قبل أي محاولة أخرى."
    return "لم يُرسل التقرير. راجع إقفال اليوم وسجل الإرسال."


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session","view_tills")
def send_dec30_pdf(property: str):
    _guard(property)
    if is_agent_identity() or frappe.flags.get("kamra_agent_call") or not _valid():
        frappe.throw("للمالك فقط", frappe.PermissionError)
    from kamra.sarawat_pdf import deliver
    return deliver(date(2026, 12, 30))
