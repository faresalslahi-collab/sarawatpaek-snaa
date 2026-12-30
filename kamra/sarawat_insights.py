"""Pure analysis of authorized report snapshots. Balances and flows stay separate."""
from decimal import Decimal


def amount(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("invalid amount")
    return result.quantize(Decimal("0.01"))


def show(value):
    return f"{amount(value):,.2f}".removesuffix(".00")


def variance(report, sectors):
    activity, books = report["activity"], report["books"]
    receipts = activity["receipts"]
    gap = amount(receipts["total"]["total"]) - amount(activity["revenue"])
    rows = []
    if gap:
        direction = "أعلى" if gap > 0 else "أقل"
        rows.append(f"التحصيل {direction} من إيراد الأنشطة بمبلغ {show(abs(gap))} ريال.")
    else:
        rows.append("تساوى إجمالي التحصيل والإيراد. افحص كل نشاط على حدة.")
    for key, label in sectors.items():
        if key not in receipts or key not in books["groups"]:
            rows.append(label + " · تعذر تفصيل الفرق")
            continue
        paid = amount(receipts[key]["total"])
        earned = amount(books["groups"][key]["amount"])
        if paid != earned:
            rows.append(f"{label} · تحصيل {show(paid)} · إيراد {show(earned)} · الفرق {show(paid-earned)}")
    advances = activity.get("advances")
    if advances is not None:
        rows.append(f"ضمن التحصيل · سندات مقدّم الغرف والمجالس اليوم {show(advances)}. قد يكون جزء منها قد سُوّي.")
    if gap:
        rows.append("راجع تاريخ إثبات رسوم الإقامة وتسوية المقدّم بعد التدقيق الليلي. الفرق وحده لا يثبت عجزًا أو ربحًا.")
    return rows


def room_summary(rows, estimates):
    active = [r for r in rows if r["stay_status"] == "Checked In"]
    if not active:
        return []
    balances = [(r["unit"], estimates.get(r["stay"], {}).get("due")) for r in active]
    due = [(unit, amount(v)) for unit, v in balances if v is not None and amount(v) > 0]
    missing = sum(v is None for _, v in balances)
    due.sort(key=lambda item: -item[1])
    result = []
    if missing:
        result.append(f"التوقع غير مكتمل لعدد {missing} من الإقامات. راجع الفواتير قبل تحديد الإجمالي.")
    else:
        result.append(f"المتبقي المتوقع حتى المغادرة {show(sum(v for _,v in due))} ريال على {len(due)} إقامة.")
    if due:
        result.append("الأعلى أولًا · " + "، ".join(f"غرفة {u} ({show(v)})" for u,v in due))
        result.append("تحقق من الرسوم والمدفوعات قبل المطالبة. التوقع يشمل الرصيد المسجل ولا يُضاف إليه.")
    if all(r.get("credit") is not None for r in active):
        credit = sum(amount(r["credit"]) for r in active)
        result.append(f"رصيد دائن للإقامات الحالية {show(credit)} · قد يشمل دفعات من أيام أخرى.")
    return result


def ledger_alerts(books, payments):
    alerts = []
    sectors = {"rooms", "tickets", "majlis", "hall"}
    if not books.get("verified"):
        return ["تعذرت مطابقة الشركة في ERPNext. تحقّق من الربط قبل الاعتماد."]
    for label, checks in (("الإيرادات", books["groups"]), ("المقبوضات", payments)):
        if set(checks) != sectors or any(g["state"] == "unavailable" for g in checks.values()):
            alerts.append(f"مطابقة {label} ناقصة. راجع الحسابات المرتبطة.")
        if any(g["state"] not in ("equal", "empty", "unavailable") for g in checks.values()):
            alerts.append(f"راجع سندات {label} في ERPNext قبل الإقفال حتى لو تساوت المجاميع.")
    if books["pending"] or books["unknown"] or books["other"] is None or books["other"]:
        alerts.append("راجع الترحيلات المعلقة والإيرادات خارج نطاق المطابقة.")
    return alerts


def shift_priorities(rows, day):
    from collections import Counter
    refs = Counter(t["reference"] for row in rows for t in row["transfers"]
                   if t["phase"] != "rejected" and t["reference"])
    urgent, later = [], []
    for row in rows:
        if row["day"] > day:
            continue
        state = row["state"]
        who = f"{row['cashier']} · {row['day']}"
        if row.get("shift_no"):
            who += f" · وردية {row['shift_no']}"
        c = row["collection"]
        duplicate = any(t["phase"] != "rejected" and refs[t["reference"]] > 1 for t in row["transfers"])
        if duplicate or c["review"] or state in ("review", "conflict"):
            issue = "مرجع متكرر" if duplicate else "مطابقة غير مكتملة"
            if (row.get("variance") and row.get("opening_review") != "verified"):
                issue += f" · فرق {show(row['variance'])} ريال · افتتاحي {show(row['opening'])} · المتوقع {show(row['closing_expected'])} · المعدود {show(row['counted'])}"
            urgent.append(f"{who} · {issue}. راجع السندات دون إعادة التحصيل.")
        if c.get("approved") or c.get("pending"):
            waiting = " · ".join(f"{label} {show(c[key])}" for key, label in
                                (("pending", "بانتظار الاعتماد"), ("approved", "بانتظار الترحيل")) if c.get(key))
            urgent.append(f"{who} · {waiting}. تحقق من المحفظة والقيد.")
        if state == "pending" and c["due"] is not None:
            task = "طابق النقد فعليًا قبل تأكيد الاستلام" if row.get("requested") else ("بانتظار طلب الموظف" if row.get("needs_request") else "راجع استلام العهدة")
            urgent.append(f"{who} · {task} · {show(c['due'])} ريال.")
        if state == "open" and c["due"] is not None:
            estimate = f" · المطلوب تقديريًا {show(c['due'])} ريال" if c["due"] else ""
            later.append(f"{who} · مفتوحة، طابق النقد عند الانتهاء{estimate}.")
    return list(dict.fromkeys(urgent)), later
