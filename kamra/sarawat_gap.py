"""Read-only owner explanation. Match by source, never assume equal values identify a voucher."""
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal



LABELS = {"rooms": "الغرف", "hall": "القاعة", "tickets": "التذاكر", "majlis": "المجالس"}


def asks_gap(text):
    return (bool(re.search(r"فرق|فارق|تفاوت|الزياده|الفرق|ليش.*تحصيل|فسر.*ايراد", text))
            and bool(re.search(r"تحصيل|ايراد|سندات|الف|\d{3,}|مقبوض", text))
            and bool(re.search(r"سند|امس|اليوم|البارح|\d|اسبوع|شهر", text))
            and not re.search("عهد|ورديه|غرفه|صندوق|حاسب|قارن|مقارنه|موظف|اقفال", text))


def gap_dates(text, day, bounds):
    if bounds:
        if len(bounds) != 1:
            raise ValueError
        return bounds[0]
    match = re.findall(r"(?<!\w)(?:ليوم|بيوم|يوم|تاريخ|اليوم)\s*(\d{1,2})(?!\d)", text)
    if len(match) > 1 or re.search(r"بكره|غدا|منذ|شهر|اسبوع|\d+[/-]\d+", text):
        raise ValueError
    if not match:
        return day, day
    today = date.fromisoformat(day)
    num = int(match[0])
    month = today if num <= today.day else today.replace(day=1) - timedelta(days=1)
    target = month.replace(day=num).isoformat()
    return target, target


def explain(report, trace):
    from kamra.sarawat_insights import amount, show, ledger_alerts
    paid = amount(report["activity"]["receipts"]["total"]["total"])
    earned = amount(report["activity"]["revenue"])
    delta = paid - earned
    span = report["start"] if report["start"] == report["end"] else f'{report["start"]} إلى {report["end"]}'
    headline = (f"التحصيل {'أعلى' if delta>0 else 'أقل'} من الإيراد بـ{show(abs(delta))} ريال"
                if delta else "التحصيل يساوي الإيراد")
    lead = [f"{headline} في {span}.", f"حصّلنا {show(paid)} ريال. الإيراد المثبت {show(earned)} ريال."]
    seen, receipts, invoices, entries = set(), [], [], []
    totals = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for row in trace["receipts"]:
        key = (row.activity, row.receipt)
        if key in seen:
            continue
        seen.add(key)
        source = {"hall":row.get("booking"), "tickets":"التذاكر"}.get(row.activity, row.get("stay"))
        if not source:
            raise ValueError
        totals[row.activity, source][0] += amount(row.amount)
        kind = "مقدّم" if row.get("payment_kind") == "Advance" else "قبض"
        label = row.get("pos_order") or source
        note = ""
        if row.activity == "hall":
            note = " · تاريخ الفاتورة " + (row.get("earned") or "غير مثبت")
        receipts.append(f"{label} · {kind} {show(row.amount)} · {row.receipt}{note}")
    for group, source, ref, value in trace["earned"]:
        if not source or not ref:
            raise ValueError
        totals[group, source][1] += amount(value)
        invoices.append(f"{source} · {ref} · {show(value)}")
    tickets = amount(report["books"]["groups"]["tickets"]["amount"])
    if tickets:
        totals["tickets","التذاكر"][1] += tickets
        invoices.append(f"التذاكر مجمعة · {show(tickets)}")
    adjustments = amount(trace["discounts"])
    for journal, value, original in trace["corrections"]:
        adjustments += amount(value)
        invoices.append(f"تصحيح · {journal} · خصم {show(value)}" + (f" · فاتورة {original}" if original else ""))
    if trace["discounts"]:
        invoices.append(f"خصومات مثبتة · {show(trace['discounts'])}")
    if sum(x for x,y in totals.values()) != paid or sum(y for x,y in totals.values())-adjustments != earned:
        return "\n".join(lead + ["لم تتطابق تفاصيل المستندات مع الإجمالي. راجع السندات قبل أي اعتماد."])
    changes = defaultdict(Decimal)
    detail = []
    for (group, source),(x,y) in sorted(totals.items()):
        changes[group] += x-y
        if x!=y:
            detail.append(f"{LABELS[group]} · {source} · تحصيل {show(x)} · رسوم {show(y)} · الفرق {show(x-y)}")
    pieces = []
    for k,v in changes.items():
        if not v:
            continue
        if v > 0 and not any(y for (sector,_),(x,y) in totals.items() if sector == k):
            pieces.append(f"{show(v)} قبض {LABELS[k]} بلا إيراد مقابل في الفترة")
        else:
            pieces.append(f"{show(abs(v))} {'زيادة تحصيل على رسوم' if v>0 else 'زيادة رسوم على تحصيل'} {LABELS[k]}")
    if pieces:
        lead.append("قبل التسويات: " + "، ".join(pieces) + " ريال.")
    if changes["rooms"] and len(detail)>1:
        extra = sum(x-y for (k,_),(x,y) in totals.items() if k=="rooms" and x>y)
        missing = extra - changes["rooms"]
        if extra and missing:
            lead.append(f"في الغرف، تجاوز القبض الرسوم بـ{show(extra)} في حجوزات، وتجاوزت الرسوم القبض بـ{show(missing)} في أخرى.")
    if adjustments:
        prior = amount(report["books"].get("prior_room_corrections", 0))
        reason = "تصحيح فواتير غرف سابقة" if prior == adjustments else "التصحيحات والخصومات"
        lead.append(f"كان الفرق {show(delta-adjustments)} ريال. زاد {show(adjustments)} ريال بسبب {reason} دون صرف نقدي.")
    if not delta and not pieces and not adjustments:
        lead.append("لا يوجد فرق إجمالي بين التحصيل والإيراد.")
    notes = ledger_alerts(report["books"], report["payments"])
    seen_refs = set()
    for group, ref, value in sorted(trace["ledger"]):
        if ref in seen_refs:
            notes.append("ظهر مرجع متكرر. راجع المطابقة قبل أي اعتماد.")
            continue
        seen_refs.add(ref)
        entries.append(f"{LABELS[group]} · {ref} · {show(value)}")
    if notes:
        lead.append("المطابقة تحتاج مراجعة. " + notes[0])
    elif changes["hall"]:
        lead.append("راجع تاريخ فاتورة القاعة مقابل تاريخ القبض. الفرق وحده لا يثبت عجزًا.")
    else:
        lead.append("طابق تاريخ كل سند مع رسوم الحجز قبل التسوية. الفرق وحده لا يثبت عجزًا.")
    receipts.sort()
    invoices.sort()
    summary = lead[:2]
    if pieces:
        summary.append("قبل التسويات · " + "، ".join(pieces))
    if adjustments:
        summary.append(f"تصحيحات {show(adjustments-amount(trace['discounts']))} وخصومات {show(trace['discounts'])} ريال دون صرف نقدي.")
    summary.append(lead[-1])
    sections = [summary, ["شرح الحساب", *lead[2:]]]
    for title, values in (("فروق الحجوزات قبل التصحيح", detail),
                          ("سندات التحصيل", receipts), ("الفواتير والتصحيحات", invoices),
                          ("مراجع ERPNext حسب النشاط", entries), ("ملاحظات المطابقة", notes)):
        if values:
            sections.append([f"{title} ({len(values)})", *values])
    return "\n\n".join("\n".join(section) for section in sections)


def read_gap(prop, text, day, bounds, discounts=False):
    import frappe
    from kamra.sarawat_daily import _period_read
    try:
        first, last = gap_dates(text, day, bounds)
    except ValueError:
        return "أي يوم تقصد؟ اكتب التاريخ كاملًا، مثل 2026-12-30."
    if (date.fromisoformat(last)-date.fromisoformat(first)).days > 30:
        return "حدّد فترة لا تتجاوز 31 يومًا لمراجعة السندات بالتفصيل."
    trace = {"earned":[], "corrections":[]}
    try:
        report = _period_read(prop,first,last,trace)
        if report["current"] != day or str(frappe.db.get_value("Property",prop,"business_date")) != day:
            return "تغيّر يوم العمل. أعد السؤال."
        if discounts:
            if first != last:
                return "حدّد يومًا واحدًا لمراجعة الخصومات."
            query = re.sub(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}|يوم\s*\d{1,2}(?!\d)", "", text)
            numbers = re.findall(r"\d+(?:\.\d+)?",re.sub(r"(?<=\d)[,٬،](?=\d{3})","",query))
            if len(numbers)>1:
                return "حدّد مبلغًا واحدًا أو اسأل عن كل الخصومات."
            value = Decimal(numbers[0]) if numbers else None
            if value and "الف " in query+" ":
                value *= 1000
            return explain_discounts(first, trace, discount_rows(prop, first), value)
        return explain(report, trace)
    except frappe.PermissionError:
        raise
    except Exception:
        return "تعذر إكمال فحص السندات. راجع تقرير الفترة قبل أي اعتماد."


def discount_rows(prop, day):
    import frappe
    return frappe.db.sql("""
        SELECT f.reservation AS stay, f.name AS folio, r.room_number AS unit,
          c.allowance_serial AS serial, -c.amount AS value,
          req.full_name AS requester, decider.full_name AS approver,
          a.reason, a.reason_code, a.decision_note
        FROM `tabFolio Charge` c
        JOIN `tabFolio` f ON f.name=c.parent AND f.folio_type='Guest'
        JOIN `tabReservation` s ON s.name=f.reservation AND s.property=f.property
        LEFT JOIN `tabRoom` r ON r.name=s.room AND r.property=f.property
        JOIN `tabAllowance Request` a ON a.property=f.property AND a.folio=f.name
          AND a.serial=c.allowance_serial AND a.serial!='' AND a.reservation=f.reservation
          AND a.kind='Allowance' AND a.status='Approved' AND a.amount=-c.amount
        LEFT JOIN `tabUser` req ON req.name=a.requested_by
        LEFT JOIN `tabUser` decider ON decider.name=a.decided_by
        WHERE f.property=%s AND c.posting_date=%s AND c.parenttype='Folio'
          AND c.charge_type='Allowance' AND c.amount<0 AND COALESCE(c.reversal_of,'')=''
          AND NOT EXISTS (SELECT 1 FROM `tabFolio Charge` rev
                          WHERE rev.parent=c.parent AND rev.reversal_of=c.name)
        ORDER BY c.allowance_serial
    """, (prop,day), as_dict=True)


def explain_discounts(day, trace, rows, requested=None):
    from collections import Counter
    from kamra.sarawat_insights import amount, show
    total = amount(trace["discounts"])
    heading = f"خصومات {day} · {show(total)} ريال."
    if not total:
        return heading + "\nلا تظهر خصومات منفصلة مثبتة لهذا اليوم. راجع التاريخ أو سعر الحجز."
    expected = Counter((stay, amount(value)) for stay,value in trace["cuts"])
    found = Counter((r.stay, amount(r.value)) for r in rows)
    if (expected != found or sum(amount(r.value) for r in rows) != total
            or len({(r.folio,r.serial) for r in rows}) != len(rows)):
        return heading + "\nلم تتطابق طلبات الخصم مع السندات. راجع الطلبات قبل نسبة الخصم لأي شخص."
    if requested is not None and requested != total:
        rows = [r for r in rows if amount(r.value) == requested]
        if len(rows)!=1:
            return heading + "\nالمبلغ لا يحدد سندًا واحدًا. تأكد من اليوم والمبلغ."
    def clean(s):
        return " ".join((s or "").split()) or "غير مسجّل"
    lines = [heading]
    proofs = []
    for r in rows:
        line = (f"{show(r.value)} · {r.unit or r.stay} · طلبه {clean(r.requester)}"
                f" واعتمده {clean(r.approver)}. السبب المسجّل «{clean(r.reason)}»")
        if len(lines)<=3:
            lines.append(line if len(line)<=155 else line[:150]+"…")
        proofs.extend([f"{r.serial} · {r.stay} · {r.folio}",line])
        if r.reason_code or r.decision_note:
            proofs.append(" · ".join(clean(v) for v in (r.reason_code,r.decision_note) if v))
    if len(rows)>3:
        lines.append(f"وباقي الطلبات ({len(rows)-3}) في التفاصيل.")
    lines.append("الخصم خفّض الإيراد دون صرف نقدي. راجع السبب مع طلب الخصم.")
    return "\n".join(lines)+"\n\nطلبات الخصم المعتمدة\n"+"\n".join(proofs)
