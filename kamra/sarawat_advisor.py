"""One owner, read-only live reports. No model-generated figures, SQL or actions."""
import re
from decimal import Decimal

import frappe

from kamra.sarawat_insights import ledger_alerts, room_summary, shift_priorities, variance
from kamra.authz import is_agent_identity, require_perm
from kamra.sarawat_daily import COMPANY, _report, period
from kamra.sarawat_departures import _active_estimates, _now
from kamra.sarawat_manager import _valid, panel
from kamra.sarawat_monitor import _guard, _provider

SECTORS = {"rooms": "الغرف", "majlis": "المجالس", "tickets": "التذاكر", "hall": "القاعة"}
TENDERS = {"Cash": "نقد", "JIB": "جيب", "KURAIMI": "الكريمي", "ONE_CASH": "ون كاش", "other": "أخرى"}
STATES = {"open": "مفتوحة والتسليم تقديري", "received": "تم الاستلام", "pending": "بانتظار التسليم",
          "empty": "بلا عهدة", "corrected": "مصَحّحة", "review": "تحتاج مطابقة", "conflict": "تعارض"}
PHASES = {"posted": "مرحّلة", "pending": "بانتظار الاعتماد", "approved": "بانتظار الترحيل",
          "rejected": "مرفوضة", "review": "تحتاج مطابقة"}
TOPICS = {
    "money": "تحصيل|حصل|مقدم|دفعه|دفعات|ايراد|كم معنا|كم جبنا|مقبوض|دخل|مصروف|مصاريف|صرف|ربح|ارباح|خسار|مبيعات|جمعنا",
    "audit": "خطر|مخاطر|ملاحظات|مخالفات|سرقه|خلل|عجز|ناقص|نصيحه|توصي|مشاكل|اخطاء|مشكله|تدقيق|دقق|اغلق|اقفل|موانع|راجع|مطابق|طابق|فرق|فروق|ترحيل|اقفال|اغلاق|معلق|تكرار|مكرر|تلاعب|erp",
    "custody": "عهد|وردي|قبض|متسلم|صندوق|استلم|تسليم|ايمن|عبد ?الواحد|حوال|تحويل|جيب|كريمي|كاش|نقد|abdo|aymen|قيد",
    "rooms": "غرف|سكن|اشغال|نزلاء|نزيل|خصم|خصومات|حجز|حجوز|اقام|متبقي|باقي|رصيد|ارصد|ديون|مديون",
    "hr": "حضور|غياب|دوام|بصم|حضر|تاخير|موظف|موارد|اجازات",
}


def _number(value):
    if value is None:
        return "غير متاح"
    return f"{Decimal(str(value)):,.2f}".removesuffix(".00")


def _normalize(message):
    value = message.lower().translate(str.maketrans("أإآة٠١٢٣٤٥٦٧٨٩", "اااه0123456789"))
    return re.sub("[ً-ْـ]", "", value)


def _topics(text):
    if re.search("ملخص|تقرير شامل|كل شي|كيف الوضع|حلل|تحليل|تنبيهات|اولويات|ماذا افعل|ماذا اراجع|ايش اعمل|بماذا تنصح|وش باقي|ايش المطلوب|وضع الفندق|ما المتبقي|ايش باقي|ماذا بقي", text) and not re.search(r"\d", text):
        return set(TOPICS)
    return {key for key, pattern in TOPICS.items() if re.search(pattern, text)}


@require_perm("Copilot Conversation", "ask_agent")
def _classify(property, message):
    import requests
    provider = _provider(property)
    if not provider:
        return set()
    prompt = ("Select applicable hotel reports for this user question. Return only comma-separated "
              "codes: money (collections/revenue/expenses), audit (reconciliation/closing), "
              "custody (till/transfer/shift), rooms (balances/discounts), hr (attendance). "
              "Return none for commands or unsupported topics.")
    try:
        response = requests.post("https://api.openai.com/v1/chat/completions",
            headers={"Authorization": "Bearer " + provider.get_password("api_key")},
            json={"model": provider.model or "gpt-4o-mini", "store": False, "max_completion_tokens": 100,
                  "messages": [{"role":"system","content":prompt},{"role":"user","content":message}]},
            timeout=(4, 12), allow_redirects=False)
        if response.status_code == 200:
            codes = response.json()["choices"][0]["message"]["content"]
            return {s.strip() for s in codes.split(",")} & set(TOPICS)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass
    return set()


def _finance(report):
    totals = report["activity"]["receipts"]["total"]
    return [f"تحصيل الأنشطة في كامرا {_number(totals['total'])}",
            " · ".join(f"{label} {_number(totals[key])}" for key, label in TENDERS.items()),
            f"إيراد الأنشطة المثبت في كامرا {_number(report['activity']['revenue'])} · لا يُضاف إلى التحصيل"]


def _ledger(day):
    rows = frappe.db.sql("""
        SELECT a.root_type, SUM(g.debit-g.credit)
        FROM `tabGL Entry` g JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company
        WHERE g.company=%s AND g.posting_date=%s AND g.is_cancelled=0
          AND a.root_type IN ('Income','Expense') AND g.voucher_type!='Period Closing Voucher'
        GROUP BY a.root_type
    """, (COMPANY, day))
    amounts = dict(rows)
    income, cost = -amounts.get("Income", 0), amounts.get("Expense", 0)
    return [f"دفتر ERPNext حتى الآن · إيراد {_number(income)} · مصروف {_number(cost)}",
            f"صافي الدفتر المؤقت {_number(income-cost)} · يتأثر بالقيود غير المرحلة والتدقيق الليلي"]


def _audit(report):
    books = report["books"]
    if not books["verified"]:
        return ["تعذر إثبات مطابقة ERPNext. راجع ربط الشركة قبل الاعتماد."]
    lines = []
    for label, groups in (("الإيرادات", books["groups"]), ("المقبوضات", report["payments"])):
        issues = []
        for key, title in SECTORS.items():
            g = groups.get(key)
            if not g or g["state"] == "unavailable":
                issues.append(title + " · المطابقة غير متاحة")
            elif g["state"] not in ("equal", "empty"):
                issues.append(f"{title} · راجع السندات حتى لو تساوت المجاميع · كامرا {_number(g['amount'])} · الدفتر {_number(g['ledger'])}")
        lines.extend([label + " · " + item for item in issues] or [label+" · تطابقت الأنشطة الأربعة المشمولة"])
    if books["unknown"] or books["pending"] or books["other"] is None or books["other"]:
        lines.append("راجع الترحيلات المعلقة أو الإيرادات خارج نطاق المطابقة قبل الإقفال.")
    return lines


def _shifts(rows, day, text):
    from collections import Counter
    refs = Counter(t["reference"] for row in rows for t in row["transfers"]
                   if t["phase"] != "rejected" and t["reference"])
    lines = []
    selected = {code for code, pattern in (("AYMEN","ايمن|aymen"),("ABDO","عبد ?الواحد|abdo")) if re.search(pattern,text)}
    for row in rows:
        if row["day"] != day or (selected and row["cashier"] not in selected):
            continue
        c = row["collection"]
        lines.append(f"{row['cashier']} · {STATES[row['state']]} · {row['session']}")
        lines.append(f"التحصيل {_number(c['total'])} · نقد محصل {_number(c['cash'])} · استلمت {_number(row['received'])} · مطلوب تسليمه {_number(c['due'])}")
        if c.get("approved") or c.get("pending"):
            lines.append(f"خارج التحصيل · بانتظار الاعتماد {_number(c['pending'])} · بانتظار الترحيل {_number(c['approved'])}")
        if row["state"] == "pending":
            lines.append("راجع طلب التسليم وطابق النقد الفعلي." if row.get("requested") else "بانتظار إرسال طلب التسليم من الموظف.")
        if row["voucher"]:
            lines.append("قيد العهدة " + row["voucher"])
        if c["review"] or row["state"] in ("review","conflict"):
            lines.append("راجع العهدة والمراجع قبل الاعتماد. لا تكرر التحصيل.")
        for t in row["transfers"]:
            if t["phase"] != "rejected" and refs[t["reference"]] > 1:
                lines.append("مرجع متكرر بين الطلبات المعروضة بالمنظومة. تحقق من السندات دون إعادة القبض.")
            lines.append(f"{TENDERS.get(t['provider'],'أخرى')} · {t['room'] or t['source']} · {_number(t['amount'])} {t['currency']} · {PHASES[t['phase']]} · مرجع {t['reference'] or 'غير متاح'}")
    return (["العهد · الحوالات المعلقة خارج التحصيل والتسليم نقدي فقط"] + lines
            if lines else ["لم أجد وردية مطابقة في يوم العمل الحالي."])


def _rooms(report, text):
    units = set(re.findall(r"(?<!\d)\d{1,4}(?!\d)", text))
    rows = [r for r in report["rows"] if not units or str(r["unit"]) in units]
    estimates = _active_estimates(r["stay"] for r in rows if r["stay_status"] == "Checked In")
    lines = [f"الغرف المشغولة بحسب التقرير اليومي {report['occupied']}"]
    lines.extend(room_summary(rows, estimates))
    for r in rows:
        expected = estimates.get(r["stay"], {}).get("due")
        line = f"غرفة {r['unit']} · {r['stay']} · متبقٍ مسجل {_number(r['due'])} · دائن {_number(r['credit'])}"
        if r["stay_status"] == "Checked In":
            line += f" · متبقٍ متوقع حتى المغادرة {_number(expected)}"
        if r["discount"] or r["allowance"] or r["offered"]:
            line += f" · خصم الاستقبال {_number(r['offered'])} · خصم مسجل {_number(r['discount'])} · سماح {_number(r['allowance'])}"
        if not r["folios"] or r["discrepancies"]:
            line += " · راجع الفاتورة قبل التحصيل"
        if expected is not None and expected > 0 and not r["due"]:
            line += " · راجع رسوم الإقامة والمقدم قبل طلب أي مبلغ"
        lines.append(line)
    if not rows:
        lines.append("لا توجد إقامة مطابقة في تقرير اليوم. لا يمكن استنتاج السداد.")
    return lines


def _staff(data):
    h = data["hr"]
    if not h:
        return ["تعذرت قراءة سجلات الموارد البشرية."]
    lines = [f"الموارد البشرية · {data['end']} · نشطون {h['active']} · طلبات إجازة مفتوحة {h['leave']}"]
    if h["attendance"]:
        lines.append(f"المسجل لليوم · غياب {h['absent']} · تأخير {h['todayLate']} · لا يثبت اكتمال الحضور")
    else:
        lines.append("لا توجد سجلات حضور للفترة. لا يمكن إثبات الحضور أو الغياب.")
    return lines + data["warnings"]


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def inquiry(property: str, message: str, smart: int = 0):
    _guard(property)
    if is_agent_identity() or frappe.flags.get("kamra_agent_call") or not _valid():
        frappe.throw("للمالك فقط", frappe.PermissionError)
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 500 or "sk-" in message.lower():
        frappe.throw("اكتب سؤالًا دون أسرار.")
    text = _normalize(message)
    if re.search(r"امس|البارح|اسبوع|شهر|السابق|الماضي|\d+[/-]\d+[/-]\d+", text):
        return "الأسئلة تخص يوم العمل الحالي. استخدم تقرير من تاريخ إلى تاريخ للفترات الأخرى."
    topics = _topics(text)
    lines = []
    if smart == 1:
        try:
            extra = _classify(property, message)
        except Exception:
            extra = set()
        topics.update(extra)
        if not extra:
            lines.append("تعذر اختيار تقرير عبر OpenAI، استخدمت البحث المحلي.")
    if not topics:
        return "اختر تقريرًا أو اسأل عن التحصيل أو التدقيق أو العهد أو الغرف أو الحضور. لم أنفذ أي إجراء."
    day = frappe.db.get_value("Property", property, "business_date")
    if not day:
        frappe.throw("تعذر تحديد يوم العمل")
    day = str(day)
    brief = bool(re.search("اولويات|ماذا افعل|ماذا اراجع|ايش اعمل|بماذا تنصح|ايش المطلوب", text))
    explain = bool(re.search("فرق|فسر|ليش|لماذا|مقدم|دفعات", text) and "money" in topics)
    critical, followup, details = [], [], []
    lines.append(f"يوم العمل {day} · {_now():%H:%M} بتوقيت اليمن · ريال يمني · قراءة فقط")

    def section(label, read):
        try:
            values = read()
        except frappe.PermissionError:
            raise
        except Exception:
            critical.append(label + " · تعذرت القراءة. راجع التقرير قبل الاعتماد.")
        else:
            if values:
                details.append([label, *values])

    if "audit" in topics and not explain:
        topics.add("custody")
    if topics & {"money", "audit"}:
        def accounts():
            p = period(property, day, day)
            if p["current"] != day:
                raise ValueError("day changed")
            critical.extend(ledger_alerts(p["books"], p["payments"]))
            if p["activity"]["receipts"]["total"]["other"]:
                critical.append("توجد مقبوضات بطريقة أخرى. طابق طريقة الدفع مع السند.")
            return _finance(p) + variance(p, SECTORS) + _audit(p)
        section("التحصيل والإيراد", accounts)
        section("دفتر الأستاذ", lambda: _ledger(day))
    if "custody" in topics:
        from kamra.sarawat_custody import overview
        def shifts():
            rows = overview(property)["rows"]
            if not re.search("ايمن|aymen|عبد ?الواحد|abdo", text):
                urgent, later = shift_priorities(rows, day)
                critical.extend(urgent)
                followup.extend(later)
            return [] if brief else _shifts(rows, day, text)
        section("العهد والحوالات", shifts)
    if "rooms" in topics or ("audit" in topics and not explain):
        def stays():
            report = _report(property, None, False)
            if report["day"] != day:
                raise ValueError("day changed")
            if "audit" in topics:
                stops = [h for h in report["holds"] if not re.fullmatch(r"ورديات مفتوحة [(][0-9]+[)]", h)]
                if len(stops) < len(report["holds"]) and not report.get("auto"):
                    followup.append("تُرحّل الورديات المفتوحة عند مطابقتها الساعة 11 صباحًا دون تغيير العهدة.")
                if stops:
                    critical.append("موانع الإقفال · " + "، ".join(stops))
                elif not brief:
                    followup.append("لم تظهر موانع في فحص الإقفال الأولي. لم يُقفل اليوم.")
            if "rooms" not in topics:
                return []
            result = _rooms(report, text)
            if brief:
                return [line for line in result if not line.startswith("غرفة ")]
            return result
        section("الإقامات والإقفال", stays)
    if "hr" in topics:
        section("الحضور", lambda: _staff(panel(property)))
    if str(frappe.db.get_value("Property", property, "business_date")) != day:
        return "تغير يوم العمل. أعد السؤال."
    parts = [lines]
    if critical or followup:
        parts.append(["أولويات المراجعة", *dict.fromkeys(critical + followup)])
    if brief:
        details = [d for d in details if d[0] in ("الإقامات والإقفال", "الحضور")]
        if not critical and not followup:
            parts.append(["لم يظهر تنبيه مالي ضمن الفحوص المتاحة. راجع ملخص اليوم للتفاصيل."])
    return "\n\n".join("\n".join(part) for part in parts + details)
