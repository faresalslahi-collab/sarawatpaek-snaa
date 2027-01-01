"""Owner-only local control panel. No accounting, payroll or attendance writes."""
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from kamra.authz import is_agent_identity, require_perm
from kamra.sarawat_daily import COMPANY, CLOSED, ROOM_CODES, _books, _stays, _totals
from kamra.sarawat_departures import _now
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_monitor import _guard

KEY = "kamra:manager:v1:"


def _valid():
    if (frappe.local.site != OFFICIAL or frappe.conf.get("kamra_finance_property") != PROPERTY
            or frappe.conf.get("kamra_finance_company") != COMPANY):
        return False
    from kamra_erpnext_integration.owner_control_scope import company_is_verified_property
    return (company_is_verified_property(COMPANY, PROPERTY)
            and frappe.db.get_value("Company", COMPANY, "default_currency") == "YER")


def _staff(first, last):
    # Only HRMS-submitted attendance counts. Missing punches never imply absence.
    people = frappe.get_all("Employee", filters={"company": COMPANY, "status": "Active"},
        fields=["name", "employee_name", "attendance_device_id", "contract_end_date", "valid_upto", "default_shift"],
        limit_page_length=0)
    ids = [str(p.attendance_device_id).strip() for p in people if p.attendance_device_id]
    span = ["between", [first, last]]
    records = frappe.get_all("Attendance", filters=dict(company=COMPANY, docstatus=1, attendance_date=span),
        fields=["employee", "status", "late_entry", "early_exit", "actual_overtime_duration", "attendance_date"],
        limit_page_length=0)
    by_person = {}
    for a in records:
        row = by_person.setdefault(a.employee, dict(present=0, absent=0, leave=0, late=0, early=0, extra=0))
        row["present"] += a.status in ("Present", "Work From Home")
        row["absent"] += a.status == "Absent"
        row["leave"] += a.status == "On Leave"
        row["late"] += int(a.late_entry or 0)
        row["early"] += int(a.early_exit or 0)
        row["extra"] += float(a.actual_overtime_duration or 0)
    today = _now().date()
    expiry = []
    for p in people:
        for label, date in (("عقد", p.contract_end_date), ("جواز", p.valid_upto)):
            if date and getdate(date) <= today + timedelta(days=30):
                expiry.append([p.employee_name, label, str(date)])
    slips = frappe.get_all("Salary Slip", filters=dict(company=COMPANY, docstatus=["<", 2], end_date=span),
        fields=["docstatus", "currency", "net_pay"], limit_page_length=0)
    pay = {}
    for slip in slips:
        key = ("مسودة" if not slip.docstatus else "معتمد") + " · " + str(slip.currency or "—")
        pay[key] = pay.get(key, 0) + float(slip.net_pay or 0)
    return dict(active=len(people), linked=len(set(ids)), duplicates=len(ids)-len(set(ids)),
        unassigned=sum(not p.default_shift for p in people), expiry=expiry, pay=pay,
        attendance=len(records), todayLate=sum(int(a.late_entry or 0) for a in records if getdate(a.attendance_date)==today),
        absent=sum(a.status=="Absent" and getdate(a.attendance_date)==today for a in records),
        leave=frappe.db.count("Leave Application", dict(company=COMPANY, status="Open", docstatus=0)),
        advances=frappe.db.count("Employee Advance", dict(company=COMPANY, docstatus=0)),
        rows=[dict(label=p.employee_name, stats=by_person.get(p.name)) for p in people])


def _match_batch(data, mapping, evidence):
    import json
    from datetime import datetime
    rows = json.loads(data)
    if not isinstance(rows, list) or not rows or len(rows)>5000:
        return None
    matched, unknown = 0, 0
    seen = set()
    for row in rows:
        if not isinstance(row, list) or len(row)<2:
            return None
        when = datetime.strptime(str(row[1]).strip(), "%Y-%m-%d %H:%M:%S")
        number = str(row[0]).strip()
        key = (number, when)
        if key in seen:
            continue
        seen.add(key)
        employees = mapping.get(number, [])
        if len(employees)!=1:
            unknown += 1
        elif (employees[0], when) in evidence:
            matched += 1
    return len(seen), matched, unknown


def _batch():
    import json
    from datetime import datetime
    batch = frappe.db.sql("""SELECT l.data, l.serial_number FROM `tabFingerprint Attendance Log` l
        INNER JOIN `tabFingerprint Device` d ON d.name=l.serial_number
        WHERE l.docstatus<2 ORDER BY l.creation DESC LIMIT 1""", as_dict=True)
    if not batch or not batch[0].data or len(batch[0].data)>1000000:
        return None
    mapping = {}
    for e in frappe.get_all("Employee", filters={"company":COMPANY,"status":"Active"},
                            fields=["name","attendance_device_id"], limit_page_length=0):
        if e.attendance_device_id:
            mapping.setdefault(str(e.attendance_device_id).strip(), []).append(e.name)
    data = batch[0].data
    rows = json.loads(data)
    if not isinstance(rows,list) or not rows or len(rows)>5000:
        return None
    times = tuple({datetime.strptime(str(r[1]).strip(), "%Y-%m-%d %H:%M:%S") for r in rows})
    evidence = set(frappe.db.sql("""SELECT c.employee, c.time FROM `tabEmployee Checkin` c
        INNER JOIN `tabEmployee` e ON e.name=c.employee
        WHERE e.company=%s AND c.docstatus<2 AND c.device_id=%s AND c.time IN %s""",
        (COMPANY, batch[0].serial_number, times)))
    return _match_batch(data, mapping, evidence)


def _devices():
    # Device logs are site-level. Do not read biometric payloads, IPs or device serials.
    if frappe.db.count("Company") != 1 or "iclock" not in frappe.get_installed_apps():
        return None
    devices = frappe.get_all("Fingerprint Device", fields=["last_activity", "status"], limit_page_length=0)
    stamp = now_datetime()
    live = [d for d in devices if d.last_activity and d.status=="Online"
            and 0 <= (stamp-get_datetime(d.last_activity)).total_seconds() <= 600]
    log = frappe.db.get_value("Fingerprint Attendance Log", {}, "creation", order_by="creation desc")
    punch = frappe.db.sql("""SELECT MAX(c.time) FROM `tabEmployee Checkin` c
        JOIN `tabEmployee` e ON c.employee=e.name WHERE e.company=%s AND c.docstatus<2
        AND COALESCE(c.device_id,'')!=''""", (COMPANY,))[0][0]
    return dict(batch=_safe(_batch) if log else None, total=len(devices), online=len(live),
        last=max((str(d.last_activity) for d in devices if d.last_activity), default=None),
        raw=str(log) if log else None, punch=str(punch) if punch else None)


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:
        frappe.logger("kamra_manager").exception("Manager check unavailable: %s", fn.__name__)
        return None


def _warnings(hr, devices):
    alerts = []
    if not hr:
        alerts.append("تعذرت قراءة الموارد البشرية")
    elif not hr["active"]:
        alerts.append("لا توجد ملفات موظفين نشطة في HRMS")
    else:
        if hr["linked"] != hr["active"] or hr["duplicates"]:
            alerts.append("راجع أرقام ربط الموظفين بجهاز الحضور")
        if hr["expiry"]:
            alerts.append("عقود أو جوازات منتهية أو تنتهي خلال 30 يومًا")
        if hr["todayLate"] or hr["absent"]:
            alerts.append("سجّل HRMS تأخيرًا أو غيابًا اليوم")
        if hr["leave"] or hr["advances"]:
            alerts.append("راجع طلبات الإجازات ومسودات السلف")
    if devices is None:
        alerts.append("تعذّر التحقق من أجهزة الموقع")
    elif not devices["total"]:
        alerts.append("لا يوجد جهاز بصمة مسجل")
    elif devices["online"] != devices["total"]:
        alerts.append("اتصال جهاز البصمة غير مؤكد خلال آخر عشر دقائق")
    elif not devices["raw"] or not devices["punch"]:
        alerts.append("لم تكتمل أدلة وصول البصمة إلى HRMS")
    elif (get_datetime(devices["raw"])-get_datetime(devices["punch"])).total_seconds()>900:
        alerts.append("راجع مزامنة آخر دفعة بصمات مع سجلات الموظفين")
    if devices and devices.get("raw"):
        batch = devices.get("batch")
        if not batch:
            alerts.append("تعذرت مطابقة آخر دفعة بصمات مع HRMS")
        else:
            total, matched, unknown = batch
            if matched != total:
                alerts.append(f"آخر دفعة بصمات · تطابق الجهاز والموظف والوقت {matched} من {total} · أرقام غير مرتبطة أو مكررة {unknown}")
    return alerts


def _finance(day):
    params = dict(prop=PROPERTY, day=getdate(day), company=COMPANY, rooms=tuple(sorted(ROOM_CODES)))
    totals = _totals(_stays(params))
    books = _books(params)
    return dict(day=str(day), totals=totals, review=sum(g["state"] in ("unavailable","review")
        for g in books["groups"].values()), pending=books["pending"], verified=books["verified"])


def _receipt_alerts(day):
    from kamra.sarawat_activity import activity
    from kamra.sarawat_receipt_check import reconcile
    from kamra.sarawat_insights import ledger_alerts
    params = dict(prop=PROPERTY, day=getdate(day), last=getdate(day),
                  company=COMPANY, rooms=tuple(sorted(ROOM_CODES)))
    events, receipts = [], []
    books = _books(params, events)
    summary = activity(params, books, events, receipts)
    checks = reconcile(params, receipts, summary, books)
    return ledger_alerts(books, checks)


def tick():
    """Site scheduler only. Store summaries in site-scoped cache, never trigger a close."""
    if not _valid():
        return
    day = frappe.db.get_value("Property", PROPERTY, "business_date")
    if not day:
        return
    now = _now()
    from kamra.sarawat_digest import schedule
    _safe(schedule, now)
    from kamra.sarawat_pdf import schedule as schedule_pdf
    _safe(schedule_pdf, now)
    today = now.date()
    hr = _safe(_staff, today.replace(day=1), today)
    devices = _safe(_devices)
    alerts = _warnings(hr, devices)
    from kamra.sarawat_current_till import morning_notice
    notice = morning_notice(now, day)
    if notice:
        result = frappe.db.get_value("Night Audit Log",
            dict(property=PROPERTY, business_date=day, run_trigger="Scheduled"),
            ["status", "message"], as_dict=True, order_by="started_at desc")
        if result and result.status == "Held":
            notice = f"توقف الإقفال التلقائي ليوم {day} · {result.message} راجع الموانع. يعاد الفحص كل ربع ساعة حتى نهاية اليوم لمحاولة إقفال يوم أمس فقط."
        elif result and result.status == "Failed":
            notice = f"فشل الإقفال التلقائي ليوم {day}. راجع سجل التدقيق قبل أي إجراء."
        alerts = [notice, *alerts]
    checks = _safe(_receipt_alerts, day)
    alerts.extend(checks if checks is not None else ["تعذرت مطابقة الإيرادات والمقبوضات مع ERPNext"])
    from kamra.sarawat_shift_guard import outstanding
    outstanding_rows = _safe(outstanding, COMPANY)
    if outstanding_rows is None or outstanding_rows:
        alerts.append("راجع ترحيل الحوالات المعتمدة")
    closed = frappe.get_all("Night Audit Run", filters=dict(property=PROPERTY, status=["in", CLOSED],
        business_date=["<", day]), pluck="business_date", order_by="business_date desc", limit_page_length=1)
    last = None
    if closed:
        from kamra.sarawat_brief import prepare
        _safe(prepare, closed[0])
        if str(closed[0]) == str(today - timedelta(days=1)):
            run = frappe.db.get_value("Night Audit Run", dict(property=PROPERTY, business_date=closed[0],
                run_trigger="Scheduled", status=["in", CLOSED]), "name")
            if run:
                alerts.append(f"تم الإقفال التلقائي ليوم {closed[0]} · {run} · راجع الورديات المرحلة قبل التحصيل.")
        key = KEY+"closed:"+str(closed[0])
        last = frappe.cache.get_value(key)
        if not last:
            last = _safe(_finance, closed[0])
            if last:
                frappe.cache.set_value(key, last, expires_in_sec=86400)
    frappe.cache.set_value(KEY+"pulse", dict(stamp=now.isoformat(timespec="seconds"),
        day=str(day), alerts=alerts, last=last), expires_in_sec=86400)


def pulse():
    val = frappe.cache.get_value(KEY+"pulse")
    from datetime import datetime
    if not val:
        return dict(alerts=["بانتظار أول فحص مجدول"], stamp=None, last=None)
    seconds = (_now()-datetime.fromisoformat(val["stamp"])).total_seconds()
    if seconds < 0 or seconds > 660:
        return dict(alerts=["تأخر الفحص المجدول. راجع سجل المهام"], stamp=val["stamp"], last=None)
    return val


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def panel(property: str, previous: int = 0):
    _guard(property)
    if is_agent_identity() or frappe.flags.kamra_agent_call or not _valid():
        frappe.throw("للمالك فقط", frappe.PermissionError)
    today = _now().date()
    last = today.replace(day=1)-timedelta(days=1) if int(previous) else today
    first = last.replace(day=1)
    hr = _safe(_staff, first, last)
    devices = _safe(_devices)
    return dict(start=str(first), end=str(last), hr=hr, devices=devices, monitor=pulse(),
        morning=frappe.cache.get_value("kamra:morning:alive"),
        warnings=_warnings(hr, devices))
