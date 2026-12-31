"""Read-only owner report selection. All boundaries use the property's business date."""
import re
from datetime import date, timedelta

STAFF = {"NOUREDDIN": r"نور\s*الدين|noureddin", "HILMI": r"حلمي|hilmi", "AYMEN": r"ايمن|aymen|ayman", "ABDO": r"عبد\s*الواحد|عبدو|عبده|abdo|عبد واحد", "FARES": r"فارس|fares"}


def staff(text):
    return {name for name, pattern in STAFF.items() if re.search(pattern, text)}


def windows(text, day):
    current = date.fromisoformat(day)
    dates = re.findall(r"(?<!\d)(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})(?!\d)", text)
    def parse(raw):
        a, b, c = map(int, re.split("[-/]", raw))
        return date(a,b,c) if a>999 else date(c,b,a)
    if dates:
        if len(dates)>2:
            raise ValueError
        first, last = parse(dates[0]), parse(dates[-1])
    elif re.search(r"امس|البارح", text):
        first = last = current - timedelta(days=2 if "قبل امس" in text else 1)
    elif "اسبوع" in text:
        last = current - timedelta(days=7 if re.search("الماضي|السابق|اللي فات",text) else 0)
        first = last - timedelta(days=6)
    elif "شهر" in text:
        first, last = current.replace(day=1), current
        if re.search("الماضي|السابق|اللي فات",text):
            last = first - timedelta(days=1)
            first = last.replace(day=1)
    elif re.search(r"\d+[/-]\d+|الماضي|السابق", text) and not staff(text):
        raise ValueError
    else:
        return []
    if last>current or last<first or (last-first).days>365:
        raise ValueError
    ranges = [(first,last)]
    if re.search("قارن|مقارنه",text):
        stop = first-timedelta(days=1)
        ranges.append((stop-(last-first),stop))
    return [(str(a),str(b)) for a,b in ranges]


def attention(row):
    c = row["collection"]
    return (row["state"] in ("review","conflict","open","pending") or (row.get("variance") and row.get("opening_review") != "verified")
            or c.get("review") or c.get("pending") or c.get("approved"))


def selected_rows(rows, day, text, bounds=None):
    names = staff(text)
    def include(r):
        if r["day"]>day or (names and r["cashier"] not in names):
            return False
        if bounds:
            return bounds[0]<=r["day"]<=bounds[1]
        if "اليوم" in text and "كل" not in text:
            return r["day"]==day
        return attention(r) or r["day"]==day or names or "كل الايام" in text or "اداء" in text
    return sorted((r for r in rows if include(r)), key=lambda r:not attention(r))


def exceptions(prop, day):
    import frappe
    balances = frappe.db.sql("""
        SELECT f.name, f.balance, room.room_number
        FROM `tabFolio` f JOIN `tabReservation` r ON f.reservation=r.name AND f.property=r.property
        LEFT JOIN `tabRoom` room ON room.name=r.room AND room.property=r.property
        WHERE f.property=%s AND r.status='Checked Out' AND f.balance>0
        ORDER BY f.balance DESC""", (prop,))
    result = [f"غرفة {room or '—'} · {folio} · رصيد بعد المغادرة {amount:,} ريال. راجع السند والتسوية قبل المطالبة."
              for folio,amount,room in balances]
    from kamra.sarawat_post_audit import review
    from kamra.sarawat_daily import CLOSED
    dates = frappe.get_all("Night Audit Run",filters={"property":prop,"status":["in",CLOSED],
        "business_date":["<",day]},pluck="business_date",order_by="business_date desc",limit_page_length=0)
    for report in review([day]+[str(d) for d in dates]):
        for item in report["issues"]:
            result.append(f"{report['day']} · {item} · طابق المستند مع دفتر الأستاذ دون إعادة القبض.")
    return result


def red_flags(prop, first, last):
    import frappe
    lines = []
    repeated = frappe.db.sql("""
        SELECT mode,reference,COUNT(*) FROM `tabCashier Transaction`
        WHERE property=%s AND kind='Payment' AND amount>0 AND mode='Bank Transfer'
          AND COALESCE(reference,'')<>'' AND business_date BETWEEN %s AND %s
        GROUP BY mode,reference HAVING COUNT(*)>1""", (prop, first, last))
    for _,ref,count in repeated:
        lines.append(f"مرجع حوالة متكرر {ref} · {count} حركات. طابق السندات قبل اعتبارها تحصيلاً مكررًا.")
    charges = frappe.db.sql("""
        SELECT f.name,c.posting_date,c.amount,c.reception_discount_amount
        FROM `tabFolio Charge` c JOIN `tabFolio` f ON f.name=c.parent AND c.parenttype='Folio'
        WHERE f.property=%s AND c.posting_date BETWEEN %s AND %s AND c.charge_type='Room'
        AND (c.reception_discount_amount<0 OR (c.reception_discount_amount>0
            AND c.reception_discount_amount>=c.amount))""", (prop,first,last))
    for folio,dt,net,discount in charges:
        lines.append(f"{folio} · {dt} · خصم {discount:,} مقابل صافي {net:,}. راجع اعتماد الخصم السالب أو البالغ نصف السعر فأكثر.")
    return lines


def performance(rows):
    if not rows:
        return "لا توجد وردية مسجلة"
    counted = [r for r in rows if r.get("closed") and (r.get("variance") and r.get("opening_review") != "verified")]
    review = sum(r["state"] in ("review", "conflict") or bool(r["collection"].get("review")) for r in rows)
    total = sum(r["collection"]["total"] for r in rows)
    notes = [f"ورديات {len(rows)}", f"تحصيل مسجل {total:,.2f}".removesuffix(".00"),
             f"عهد مستلمة {sum(r['state']=='received' for r in rows)}"]
    for state, label in (("pending","بانتظار تسليم"), ("open","مفتوحة"), ("corrected","مصححة")):
        n = sum(r["state"] == state for r in rows)
        if n:
            notes.append(f"{label} {n}")
    if counted:
        notes.append(f"فروق عدّ {len(counted)} بقيمة مطلقة {sum(abs(r['variance']) for r in counted):,.2f}".removesuffix(".00"))
    if review:
        notes.append(f"للمطابقة {review}")
    rejected = sum(t["phase"] == "rejected" for r in rows for t in r["transfers"])
    if rejected:
        notes.append(f"حوالات مرفوضة {rejected}")
    return "، ".join(notes)
