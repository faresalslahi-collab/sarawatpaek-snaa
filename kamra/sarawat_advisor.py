"""One owner, read-only live reports. No model-generated figures, SQL or actions."""
import re
from kamra.sarawat_followup import attention, performance, staff, windows, selected_rows, exceptions, red_flags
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
    "money": "مقارنه|قارن|جبنا|دخلنا|حصلنا|تحصيل|حصل|مقدم|دفعه|دفعات|ايراد|كم معنا|كم جبنا|مقبوض|دخل|مصروف|مصاريف|صرف|ربح|ارباح|خسار|مبيعات|جمعنا",
    "audit": "خطر|مخاطر|ملاحظات|مخالفات|سرقه|خلل|عجز|ناقص|نصيحه|توصي|مشاكل|اخطاء|مشكله|تدقيق|دقق|اغلق|اقفل|موانع|راجع|مطابق|طابق|فرق|فروق|ترحيل|اقفال|اغلاق|معلق|تكرار|مكرر|تلاعب|erp",
    "custody": "اداء|فارس|عبده|عبدو|سلم|عهد|وردي|قبض|متسلم|صندوق|استلم|تسليم|ايمن|عبد ?الواحد|حوال|تحويل|جيب|كريمي|كاش|نقد|abdo|aymen|قيد",
    "rooms": "غادر|مغادر|عليه|غرف|سكن|اشغال|نزلاء|نزيل|خصم|خصومات|حجز|حجوز|اقام|متبقي|باقي|رصيد|ارصد|ديون|مديون",
    "hr": "حضور|غياب|دوام|بصم|حضر|تاخير|موظف|موارد|اجازات",
}


def _number(value):
    if value is None:
        return "غير متاح"
    return f"{Decimal(str(value)):,.2f}".removesuffix(".00")


def _normalize(message):
    value = message.lower().translate(str.maketrans("أإآة٠١٢٣٤٥٦٧٨٩", "اااه0123456789"))
    return " ".join(re.sub("[ً-ْـ]", "", value).split())


def _cash_question(text):
    if re.search("غرف|اقام|حجز|حضور|غياب|دوام|اداء|اخطاء|خصم|مصروف|تقييم|ايراد|مقارنه|قارن|كل الايام|من اول|من البدايه", text):
        return False
    return bool(staff(text) and re.search(
        "دخل|ادخل|سجل|حصل|تحصيل|قبض|جاب|ورد|سلم|عهد|باقي|بقي|بقى|تبق|متبق|عليه|ذمته|معه|فلوس|حاسب|كشف حساب|عمل|شغل|نقد|كاش|حوال", text))


def _cash_answer(prop, day, text, ranges):
    from kamra.sarawat_custody import overview
    names = staff(text)
    if len(names) != 1:
        return "تقصد أي موظف؟ اكتب اسمًا واحدًا لكشف عهدته."
    if (not ranges and re.search(r"\d|السابق|الماضي|بكره|غدا|منذ", text)) or (
            ("اليوم" in text and "امس" in text) or "اول امس" in text or re.search(r"\bمن (?:امس|البارح)", text)):
        return "أي يوم تقصد؟ اكتب التاريخ كاملًا أو حدّد بداية الفترة ونهايتها."
    start, end = ranges[0] if ranges else (day, day)
    span = start if start == end else f"{start} إلى {end}"
    name = {"AYMEN":"أيمن", "ABDO":"عبدالواحد", "FARES":"فارس",
            "HILMI":"حلمي", "NOUREDDIN":"نور الدين"}[next(iter(names))]
    rows = overview(prop)["rows"]
    group = selected_rows(rows, day, text, (start, end))
    if not group:
        return f"لم أجد وردية باسم {name} في {span}. لا أستطيع تأكيد المبلغ."
    if len({r["session"] for r in group}) != len(group):
        return f"تكررت وردية في كشف {name} في {span}. أوقفت الجمع حتى تراجعها."
    if any(r["state"] in ("review", "conflict") or r["collection"].get("review")
           or r["collection"].get("due") is None or (r["state"] == "received" and not r.get("voucher"))
           or (r.get("variance") and r.get("opening_review") != "verified") for r in group):
        summary = [f"عهدة {name} في {span} تحتاج مطابقة. لا أستطيع تأكيد المتبقي."]
    else:
        def total(field):
            return sum(Decimal(str(r["collection"][field])) for r in group)
        received = sum(Decimal(str(r["received"])) for r in group if r["state"] == "received")
        summary = [f"المتبقي على {name} للتسليم {_number(total('due'))} ريال.",
                   f"تحصيل {span} بلغ {_number(total('total'))} ريال، منه {_number(total('cash'))} نقدًا. استُلم من العهدة {_number(received)} ريال."]
        if any(r["state"] == "open" for r in group):
            summary.append("المتبقي تقديري لأن الوردية مفتوحة. يتأكد بعد عدّ النقد.")
        if any(r["state"] == "corrected" for r in group):
            summary.append("يشمل الكشف عهدة مصحّحة. التصحيح ليس تسليمًا نقديًا.")
        if any(r["collection"].get("pending") or r["collection"].get("approved") for r in group):
            summary.append("هناك حوالات غير مرحّلة خارج التحصيل.")
    return "\n".join(summary) + "\n\nالعهد والحوالات\n" + "\n".join(_shifts(rows, day, text, (start, end), prop))


def _topics(text):
    if re.search("ملخص|تقرير شامل|كل شي|كيف الوضع|حلل|تحليل|تنبيهات|اولويات|ماذا افعل|ماذا اراجع|ايش اعمل|بماذا تنصح|وش باقي|ايش المطلوب|وضع الفندق|ما المتبقي|ايش باقي|ماذا بقي", text) and not re.search(r"\d", text):
        return set(TOPICS)
    found = {key for key, pattern in TOPICS.items() if re.search(pattern, text)}
    if re.search("فلوس|المبالغ|راحت الفلوس|المدخول|المدفوعات", text):
        found.add("money")
    if re.search("حاسب|حسابات الموظفين|ما سلم|لم يسلم|حلمي|نور *الدين|hilmi|noureddin", text):
        found.add("custody")
    if re.search("مين عليه|من عليه|مديون|تمديد|مدد|ساكن|الغرفتين",text):
        found.add("rooms")
    return found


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


def _close_evidence(prop, day):
    try:
        runs = frappe.get_list("Night Audit Run", filters={"property": prop, "business_date": day},
                               fields=["name", "status"], page_length=2)
    except Exception:
        return "تعذرت قراءة سجل التدقيق الليلي. حالة الإقفال غير مؤكدة."
    if not runs:
        return "لم يظهر سجل تدقيق لهذا اليوم. تحقّق من السجل قبل أي إجراء."
    if len(runs) > 1:
        return "ظهر أكثر من سجل تدقيق لهذا اليوم. راجع المراجع قبل أي إجراء."
    run = runs[0]
    state = {"Completed": "مكتمل", "Completed with Warnings": "مكتمل مع تحذيرات تستدعي المراجعة",
             "Draft": "مسودة لا تثبت الإقفال"}.get(run["status"], "غير مؤكدة")
    return f"التدقيق الليلي ليوم {day} · {run['name']} · {state}"


def _finance(report):
    totals = report["activity"]["receipts"]["total"]
    prior = Decimal(str(report.get("books", {}).get("prior_room_corrections", 0)))
    detail = []
    if prior:
        net = Decimal(str(report["activity"]["revenue"]))
        detail = [f"إيراد الفترة قبل تصحيحات الأيام السابقة {_number(net + prior)} ريال",
                  f"يُخصم {_number(prior)} ريال لتصحيح قبض غرف عن فواتير سابقة. لا يوجد صرف نقدي. الصافي للمطابقة {_number(net)} ريال."]
    return detail + [f"تحصيل الأنشطة في كامرا {_number(totals['total'])}",
            " · ".join(f"{label} {_number(totals[key])}" for key, label in TENDERS.items()),
            f"إيراد الأنشطة المثبت في كامرا {_number(report['activity']['revenue'])} · لا يُضاف إلى التحصيل"]


def _ledger_values(day, last=None):
    rows = frappe.db.sql("""
        SELECT a.root_type, SUM(g.debit-g.credit)
        FROM `tabGL Entry` g JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company
        WHERE g.company=%s AND g.posting_date BETWEEN %s AND %s AND g.is_cancelled=0
          AND a.root_type IN ('Income','Expense') AND g.voucher_type!='Period Closing Voucher'
        GROUP BY a.root_type
    """, (COMPANY, day, last or day))
    amounts = dict(rows)
    income, cost = -amounts.get("Income", 0), amounts.get("Expense", 0)
    return income, cost


def _ledger(day, last=None):
    income, cost = _ledger_values(day, last)
    return [f"دفتر ERPNext حتى الآن · إيراد {_number(income)} · مصروف {_number(cost)}",
            f"صافي الدفتر المؤقت {_number(income-cost)} · يتأثر بالقيود غير المرحلة والتدقيق الليلي"]


def _comparison(prop, ranges):
    """Compare posted GL and PMS activity independently of voucher matching."""
    from kamra.sarawat_daily import _books, ROOM_CODES
    from kamra.sarawat_activity import activity
    from datetime import date
    result = ["مقارنة الفترات · ريال يمني · قراءة فقط · المطابقة التفصيلية في تقرير التدقيق"]
    values = []
    for first, last in ranges:
        result.append(f"من {first} إلى {last}")
        item = {}
        try:
            income, expense = _ledger_values(first, last)
            item.update({"إيراد الدفتر":income, "المصروف":expense, "صافي الدفتر":income-expense})
        except frappe.PermissionError:
            raise
        except Exception:
            result.append("تعذرت قراءة دفتر الأستاذ لهذه الفترة.")
        try:
            params = dict(prop=prop, company=COMPANY, day=date.fromisoformat(first),
                          last=date.fromisoformat(last), rooms=tuple(sorted(ROOM_CODES)))
            events = []
            books = _books(params, events)
            data = activity(params, books, events)
            item["تحصيل الأنشطة"] = Decimal(str(data["receipts"]["total"]["total"]))
            item["إيراد الأنشطة"] = Decimal(str(data["revenue"]))
        except frappe.PermissionError:
            raise
        except Exception:
            result.append("تعذرت قراءة أنشطة كامرا لهذه الفترة.")
        values.append(item)
        if item:
            result.append(" · ".join(f"{k} {_number(v)}" for k,v in item.items()))
    if len(values) == 2:
        current, previous = values
        diff = [f"{k} {_number(v-previous[k])}" for k,v in current.items() if k in previous]
        if diff:
            result.append("التغيّر عن الفترة السابقة · " + " · ".join(diff))
    result.append("التحصيل مستقل عن الإيراد. الفترة الجارية تشمل ما سُجل حتى الآن.")
    return "\n".join(result)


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


def _shifts(rows, day, text, bounds=None, prop=None):
    from collections import Counter
    refs = Counter(t["reference"] for row in rows for t in row["transfers"]
                   if t["phase"] != "rejected" and t["reference"])
    lines = []
    chosen = selected_rows(rows, day, text, bounds)
    if re.search("اداء|احصاء|تقييم|اخطاء|غلط|اغلاط", text):
        names = staff(text) or {"ABDO", "AYMEN"}
        if not bounds and "كل الايام" not in text:
            chosen = [r for r in chosen if r["day"] == day]
        chosen = [r for r in chosen if r["cashier"] in names]
        lines.append("أداء الاستقبال المالي · الفروقات للمراجعة ولا تثبت مسؤولية الموظف.")
        for name in sorted(names):
            group = [r for r in chosen if r["cashier"] == name]
            lines.append(f"{name} · {performance(group)}")
        chosen = [r for r in chosen if attention(r) or r["state"] == "corrected"
                  or any(t["phase"] == "rejected" for t in r["transfers"])]
    inspected = 0
    if chosen and re.search("حاسب|كشف حساب|من بدايه|من اول|حسابات الموظفين", text):
        for cashier in sorted(set(r["cashier"] for r in chosen)):
            group = [r for r in chosen if r["cashier"] == cashier]
            if len(set(r["session"] for r in group)) != len(group):
                lines.append(f"{cashier} · تكررت وردية في التقرير. أوقفت التجميع.")
                continue
            def total(key):
                return _number(sum(Decimal(str(r["collection"][key])) for r in group))
            lines.append(f"{cashier} · {len(group)} وردية · تحصيل مسجل {total('total')} ريال")
            lines.append(" · ".join(f"{label} {total(k)}" for k,label in
                (("cash","نقد"),("JIB","جيب"),("KURAIMI","الكريمي"),("ONE_CASH","ون كاش"))
                if all(k in r["collection"] for r in group)))
            pending = [r for r in group if r["state"]=="pending" and not r["collection"]["review"]]
            due = sum(Decimal(str(r["collection"]["due"])) for r in pending)
            received = sum(Decimal(str(r["received"])) for r in group if r["state"]=="received" and r["voucher"])
            lines.append(f"عهد مستلمة بقيد {_number(received)} · بانتظار تسليم نقدي {_number(due)} · لا يشمل المفتوح أو المتعارض")
            if any(r["collection"]["review"] or r["state"] in ("review","conflict") for r in group):
                lines.append("المجاميع أولية. توجد سندات أو عهد تحتاج مطابقة.")
    for row in chosen:
        c = row["collection"]
        lines.append(f"{row['cashier']} · {row['day']} · وردية {row.get('shift_no','—')} · {STATES[row['state']]}")
        if (row.get("variance") and row.get("opening_review") != "verified"):
            lines.append(f"فرق العدّ {_number(row['variance'])} ريال · افتتاحي {_number(row.get('opening'))} · المتوقع مع الافتتاحي {_number(row.get('closing_expected'))} · المعدود {_number(row.get('counted'))}. راجع الرصيد الافتتاحي والعدّ.")
        if prop and row.get("closed") and row["state"] in ("review","conflict") and inspected<5:
            inspected += 1
            try:
                from kamra.sarawat_shift_reports import inbox
                receipts = inbox(prop,row["session"])["receipts"]
                for item in receipts:
                    lines.append(f"{item['source']} · {_number(item['amount'])} · {item['voucher']} · {item['state']}")
            except Exception:
                lines.append("تعذرت قراءة السندات. افتح تقرير الوردية للمراجعة.")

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
    return (["العهد حسب يوم العمل · الحوالات المعلقة خارج التحصيل والتسليم نقدي فقط"] + lines
            if lines else ["لا توجد وردية مطابقة ضمن النطاق المحدد."])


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
    if "واتساب" in text or "واتس اب" in text:
        from kamra.sarawat_digest import status
        return status()
    review_previous = bool(re.fullmatch(r"(?:راجع|دقق|افحص) (?:اقفال|اغلاق) (?:امس|البارح|يوم العمل السابق)[؟?]?", text.strip()))
    if re.fullmatch(r"(?:راجع|دقق|افحص) (?:اغلاق اليوم السابق|اقفال اليوم السابق|اخر اقفال)",text.strip()):
        review_previous = True
    if review_previous:
        text = "تدقيق التحصيل والايراد والعهد والحوالات امس"
    if not staff(text) and re.search("كم (باقي|تبقي|بقى) (عليه|معه)|كم سلم هو|كم سلم[؟?]?$", text) and not re.search("غرف|نزيل",text):
        return "تقصد أي موظف؟ اكتب اسمه ويوم العمل."
    from kamra.sarawat_gap import asks_gap, read_gap
    discounts = bool(re.search(r"خصم|خصومات|تخفيض",text) and re.search(r"مين|من |ليش|سبب|خصمها|اعتمدها|تفاصيل الخصومات|راجع الخصومات",text))
    gap = discounts or (not review_previous and not staff(text) and asks_gap(text))
    topics = {"money"} if gap else ({"custody"} if _cash_question(text) else _topics(text))
    lines = []
    if smart == 1 and not review_previous:
        try:
            extra = _classify(property, message)
        except Exception:
            extra = set()
        topics.update(extra)
        if not extra:
            lines.append("تعذر اختيار تقرير عبر OpenAI، استخدمت البحث المحلي.")
    if re.search("اداء|احصاء|تقييم|اخطاء|غلط|اغلاط", text) and (staff(text) or re.search("موظف|استقبال|وردي", text)):
        topics = {"custody"}
    if not topics and re.search("امس|البارح|شهر|اسبوع",text):
        topics.add("money")
    if not topics:
        return "اختر تقريرًا أو اسأل عن التحصيل أو التدقيق أو العهد أو الغرف أو الحضور. لم أنفذ أي إجراء."
    if re.search(r"حاسب(?: لي)? ",text) and not staff(text) and not re.search("الموظفين|الكل|الاستقبال",text):
        return "لم أحدد صندوق الموظف. اكتب اسم الصندوق أو راجع قائمة الورديات."
    day = frappe.db.get_value("Property", property, "business_date")
    if not day:
        frappe.throw("تعذر تحديد يوم العمل")
    day = str(day)
    try:
        ranges = windows(text, day)
    except ValueError:
        return "تحقق من التاريخين. اختر فترة لا تتجاوز 366 يومًا وتنتهي في يوم العمل أو قبله."
    if discounts:
        if not ranges and not re.search(r"اليوم|يوم\s*\d",text):
            return "خصومات أي يوم؟ اكتب مثلًا «من خصمها يوم 30؟» أو افتح فرق أمس ثم اسأل."
        return read_gap(property, text, day, ranges, discounts=True)
    if gap:
        return read_gap(property, text, day, ranges)
    if _cash_question(text):
        try:
            answer = _cash_answer(property, day, text, ranges)
        except frappe.PermissionError:
            raise
        except Exception:
            return "تعذرت قراءة العهدة كاملة. راجع كشف الوردية قبل اعتماد أي مبلغ."
        if str(frappe.db.get_value("Property", property, "business_date")) != day:
            return "تغيّر يوم العمل. أعد السؤال."
        return answer
    if len(ranges) == 2 and topics == {"money"}:
        result = _comparison(property, ranges)
        if str(frappe.db.get_value("Property", property, "business_date")) != day:
            return "تغيّر يوم العمل. أعد السؤال."
        return result
    if not ranges and "custody" in topics and staff(text) and re.search("حاسب|كشف حساب",text):
        topics = {"custody"}
    if ranges:
        parts = ["الفترة حسب يوم العمل · ريال يمني · قراءة فقط"]
        try:
            for first,last in ranges:
                parts.append(f"الفترة {first} إلى {last}")
                if topics & {"money","audit"} and not (staff(text) and "custody" in topics):
                    report = period(property,first,last)
                    if report["current"]!=day:
                        return "تغيّر يوم العمل. أعد السؤال."
                    parts.extend(_finance(report)+_ledger(first,last)+_audit(report))
                    if review_previous:
                        parts.extend(variance(report,SECTORS))
                if "custody" in topics:
                    from kamra.sarawat_custody import overview
                    parts.extend(_shifts(overview(property)["rows"],day,text,(first,last),property))
                if topics & {"rooms","audit"}:
                    parts.extend(red_flags(property,first,last))
                if not topics & {"money","custody","audit"}:
                    parts.append("للتفاصيل التاريخية افتح تقارير الفترة. أرصدة الغرف تعرض الحالة الحالية فقط.")
        except frappe.PermissionError:
            raise
        except Exception:
            if topics == {"money"}:
                return _comparison(property, ranges) + "\nتعذرت مطابقة السندات التفصيلية."
            return "تعذرت قراءة الفترة كاملة. راجع تقارير الفترة قبل الاعتماد."
        if review_previous:
            if str(frappe.db.get_value("Property", property, "business_date")) != day:
                return "تغيّر يوم العمل. أعد السؤال."
            parts.insert(0, "مراجعة يوم العمل السابق · " + _close_evidence(property, ranges[0][0]))
        return "\n".join(parts)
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
            amounts = _finance(p)
            differences = variance(p, SECTORS)
            if not brief and not staff(text) and differences and "money" in topics:
                if explain:
                    lines.insert(0, differences[0])
                elif re.search("تحصيل|حصلنا|جبنا|دخلنا", text):
                    lines.insert(0, f"تحصيل اليوم {_number(p['activity']['receipts']['total']['total'])} ريال.")
                elif "ايراد" in text:
                    lines.insert(0, f"إيراد اليوم {_number(p['activity']['revenue'])} ريال.")
            return amounts + differences + _audit(p)
        section("التحصيل والإيراد", accounts)
        section("دفتر الأستاذ", lambda: _ledger(day))
    if "custody" in topics:
        from kamra.sarawat_custody import overview
        def shifts():
            rows = overview(property)["rows"]
            if not staff(text) and not re.search("اداء|اخطاء|غلط|تقييم",text):
                urgent, later = shift_priorities(rows, day)
                critical.extend(urgent)
                followup.extend(later)
            return [] if brief and not staff(text) else _shifts(rows, day, text, prop=property)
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
    if ("audit" in topics or re.search("مقدم|مغادر|غادر|خصم|تكرار|مكرر",text)) and not staff(text):
        def review():
            critical.extend(exceptions(property,day))
            critical.extend(red_flags(property,day,day))
        section("مراجعة المغادرات والمقدمات والخصومات",review)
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


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def snapshot(property: str):
    """Owner-only dashboard. Never infer who performed an action from the till balance."""
    _guard(property)
    if is_agent_identity() or frappe.flags.get("kamra_agent_call") or not _valid():
        frappe.throw("للمالك فقط", frappe.PermissionError)
    day = str(frappe.db.get_value("Property", property, "business_date"))
    result = {"day": day}

    def read(key, fn):
        try:
            result[key] = fn()
        except frappe.PermissionError:
            raise
        except Exception:
            result[key] = None

    def ledger():
        income, expense = _ledger_values(day)
        return {"expense": expense, "net": income - expense, "income": income}

    def custody():
        from kamra.sarawat_custody import overview
        rows = [r for r in overview(property)["rows"] if r["day"] <= day]
        names = {"AYMEN", "ABDO"}
        stats = {name: performance([r for r in rows if r["cashier"] == name and r["day"] == day])
                 for name in sorted(names)}
        issues, done, follow = [], [], []
        for r in rows:
            c = r["collection"]
            label = f"{r['cashier']} · {r['day']} · وردية {r['shift_no']}"
            if (r.get("variance") and r.get("opening_review") != "verified") or r["state"] in ("review", "conflict") or c["review"]:
                reason = (f"فرق عدّ {_number(r['variance'])} ريال" if (r.get("variance") and r.get("opening_review") != "verified")
                          else "راجع مطابقة الحوالة" if c["review"] else "طابق العهدة مع السندات")
                issues.append(label + " · " + reason)
            elif r["state"] == "pending":
                target = issues if r.get("requested") else follow
                target.append(label + (" · راجع طلب الاستلام" if r.get("requested") else " · بانتظار طلب التسليم")
                              + f" · {_number(c['due'])} ريال")
            elif r["state"] == "open":
                follow.append(label + " · مفتوحة، طابق النقد عند الانتهاء")
            elif r["state"] in ("received", "corrected") and r.get("voucher"):
                done.append(label + " · " + STATES[r["state"]] + " · " + r["voucher"])
        return dict(stats=stats, issues=issues, follow=follow, done=done[:5])

    read("ledger", ledger)
    read("desk", custody)
    read("departed", lambda: frappe.db.sql("""
        SELECT f.name, f.balance, room.room_number AS unit FROM `tabFolio` f
        JOIN `tabReservation` r ON f.reservation=r.name AND f.property=r.property
        LEFT JOIN `tabRoom` room ON room.name=r.room AND room.property=r.property
        WHERE f.property=%s AND r.status='Checked Out' AND f.balance>0
        ORDER BY f.balance DESC""", (property,), as_dict=True))
    read("log", lambda: frappe.get_all("Night Audit Log",
        filters=dict(property=property, run_trigger="Scheduled"),
        fields=["business_date", "started_at", "status"], order_by="started_at desc", limit_page_length=5))
    if day != str(frappe.db.get_value("Property", property, "business_date")):
        frappe.throw("تغيّر يوم العمل. حدّث الشاشة.")
    return result
