"""Owner worklist rebuilt from durable source documents. Never posts or marks a case paid."""
from collections import Counter
from datetime import date, timedelta

import frappe
from kamra.authz import require_perm, is_agent_identity
from kamra.sarawat_monitor import _guard
from kamra.sarawat_manager import _valid
from kamra.sarawat_insights import ledger_alerts, variance, show
from kamra.sarawat_advisor import _audit, _close_evidence, SECTORS, TENDERS


def task(group, title, ref, why, step, action, rank=1, **extra):
    return dict(group=group, title=title, ref=ref, why=why, step=step, action=action, rank=rank, **extra)


def shifts(rows, day):
    counts = Counter(t["reference"] for r in rows for t in r["transfers"]
                     if t["phase"] != "rejected" and t["reference"])
    for r in rows:
        ref = r["session"]
        who = f"{r['cashier']} · {r['day']}"
        c = r["collection"]
        conflict = c["review"] or r["state"] in ("review","conflict") or (
            r.get("variance") and r.get("opening_review") != "verified")
        for t in r["transfers"]:
            if t["phase"] == "rejected":
                continue
            key = t["reference"]
            issue = ("مرجع مكرر" if key and counts[key] > 1 else "مرجع مفقود" if not key else
                     {"pending":"بانتظار المراجعة", "approved":"اعتماد دون ترحيل مؤكد",
                      "posted":"", "review":"تحتاج مطابقة"}.get(t["phase"],"حالة غير معروفة"))
            if issue:
                yield task("حوالات", issue, t["id"], who+" · "+TENDERS.get(t["provider"],"أخرى")
                           +f" · {show(t['amount'])} {t['currency']} · المرجع {key or 'غير متاح'}",
                           "طابق المحفظة والسند قبل الاعتماد. لا تكرر القبض.", "transfers",0)
        if conflict:
            diff = r.get("variance")
            why = "راجع السندات وحساب الصندوق."
            if diff and r.get("opening_review") != "verified":
                why = f"المتوقع {show(r['closing_expected'])} · المعدود {show(r['counted'])} · الفرق {show(diff)} ريال"
            yield task("عهد","مطابقة غير مكتملة · "+who,ref,why,"افحص مستند الوردية قبل التسليم.","custody",0)
        elif r["state"] == "pending":
            waiting = r.get("needs_request") and not r.get("requested")
            yield task("عهد","عهدة معلقة · "+who,ref,"المطلوب نقدًا "+show(c["due"])+" ريال",
                       "بانتظار طلب الموظف." if waiting else "عدّ النقد أولًا ثم راجع طلب الاستلام.","custody")
        elif r["state"] == "open":
            yield task("عهد","وردية مفتوحة · "+who,ref,"تحصيل مسجل "+show(c["total"])+" ريال",
                       "راجع الحركات ولا تعتبر التقدير نقدًا مستلمًا.","custody",2)


def rooms(rows, dates, estimates, day):
    for r in rows:
        if r["stay_status"] != "Checked In":
            continue
        ref = r["stay"]
        end = dates.get(ref)
        due = estimates.get(ref,{}).get("due")
        problem = not r["folios"] or r["discrepancies"] or due is None or not end
        overdue = end and end <= day
        if not (problem or overdue or r["due"] or due):
            continue
        why = "المغادرة "+(end or "غير مؤكدة")+" · مسجل "+show(r["due"])+" · المتوقع حتى المغادرة "
        why += show(due)+" ريال" if due is not None else "غير متاح"
        yield task("غرف", "غرفة "+str(r["unit"])+(" · راجع الفاتورة" if problem else
                   " · مغادرة مستحقة" if overdue else " · رصيد للمراجعة"),ref,why,
                   "تحقق من الإقامة والمقدم. لا تجمع المسجل والمتوقع.","invoices",0 if problem or overdue else 2)


def _access(prop):
    _guard(prop)
    if is_agent_identity() or frappe.flags.get("kamra_agent_call") or not _valid():
        frappe.throw("للمالك فقط", frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session","view_tills")
def inspect_day(property: str):
    _access(property)
    from kamra.sarawat_custody import overview
    from kamra.sarawat_daily import period, _report
    from kamra.sarawat_followup import red_flags, exceptions
    from kamra.sarawat_departures import _active_estimates, _now
    def current():
        return str(frappe.db.get_value("Property",property,"business_date"))
    day = current()
    prior = (date.fromisoformat(day)-timedelta(days=1)).isoformat()
    items, errors, summary, witnesses = [], [], {}, []

    def check(label, fn):
        try:
            batch = list(fn())
            items.extend(batch)
        except frappe.PermissionError:
            raise
        except Exception:
            errors.append(label)

    def money():
        p = period(property,day,day)
        if p["current"] != day:
            raise ValueError
        a = p["activity"]
        alerts = ledger_alerts(p["books"],p["payments"])
        summary.update(total=a["receipts"]["total"],revenue=a["revenue"],
                       explanation=variance(p,SECTORS),audit=_audit(p),review=bool(alerts))
        for alert in alerts:
            yield task("تدقيق","مطابقة ERPNext",day,alert,"راجع التفاصيل قبل أي تصحيح.","audit",0)

    def people():
        rows = overview(property)["rows"]
        for r in rows:
            if r["state"] in ("received","corrected") and r.get("voucher"):
                witnesses.append(dict(ref=r["session"],who=r["cashier"],day=r["day"],voucher=r["voucher"],
                                      label="استلام" if r["state"]=="received" else "تصحيح"))
        yield from shifts(rows,day)

    def stays():
        report = _report(property,None,False)
        if report["day"] != day:
            raise ValueError
        active = [r["stay"] for r in report["rows"] if r["stay_status"]=="Checked In"]
        dates = {r.name:str(r.check_out_date) for r in frappe.get_all("Reservation",
                 filters={"property":property,"status":"Checked In"},fields=["name","check_out_date"],
                 limit_page_length=0) if r.check_out_date}
        yield from rooms(report["rows"],dates,_active_estimates(active),day)
        for hold in report["holds"]:
            yield task("تدقيق","قبل الإقفال",day,hold,"افحص قابلية الترحيل في المعاينة.","close",1)

    def requests():
        for r in frappe.get_all("Allowance Request",filters={"property":property,"status":"Pending","kind":"Allowance"},
                                fields=["name","folio","amount"],limit_page_length=0):
            yield task("خصومات","طلب خصم",r.name,f"{r.folio} · {show(r.amount)} ريال","راجع السبب وحالة الفاتورة.","allowances")

    def historical():
        for issue in exceptions(property,day):
            yield task("تدقيق","متابعة تسوية",day,issue,"طابق المستند قبل أي تصحيح.","audit",0)

    def receipts():
        for issue in red_flags(property,prior,day):
            yield task("تدقيق","مرجع أو خصم يحتاج مراجعة",prior+" — "+day,issue,"راجع أصل السند.","report",0)

    for label, fn in (("التحصيل والدفتر",money),("العهد والحوالات",people),("الغرف",stays),
                      ("الخصومات",requests),("التسويات السابقة",historical),("السندات",receipts)):
        check(label,fn)
    previous = _close_evidence(property,prior)
    if current() != day:
        frappe.throw("تغيّر يوم العمل. أعد الفحص.")
    return dict(day=day,stamp=_now().strftime("%H:%M:%S"),previous=previous,summary=summary,
                items=sorted(items,key=lambda x:x["rank"]),errors=errors,
                evidence=sorted(witnesses,key=lambda r:r["day"],reverse=True))
