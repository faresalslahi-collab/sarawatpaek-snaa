"""Private owner statement. No guest data, external resources or public files."""
from base64 import b64encode
from html import escape
from pathlib import Path


def fmt(v):
    return "—" if v is None else f"{v:,.2f}".removesuffix(".00")


def total(rows, field):
    return None if any(r[field] is None for r in rows) else sum(r[field] for r in rows)


def statement(day, rows, brief, stamp):
    rooms = [r for r in rows if r["sector"] == "rooms"]
    sold = [r for r in rooms if r["priced"]]
    count = len({r["unit"] or r["stay"] for r in sold})
    paid = brief["receipts"]["rooms"]["total"]
    args = [str(day), str(count), fmt(total(sold,"net")), fmt(paid)]
    logo = b64encode((Path(__file__).parent/"public/images/sarawat-statement-logo.png").read_bytes()).decode()
    def e(x):
        return escape(str(x))
    def tr(values, tag="td"):
        return "<tr>"+"".join(f"<{tag}>{e(v)}</{tag}>" for v in values)+"</tr>"
    def table(head, body):
        return "<table><thead>"+tr(head,"th")+"</thead><tbody>"+body+"</tbody></table>"
    keys = ["sameDay","prior","advances"]
    heads = ["الغرفة","إيجار اليوم","عن اليوم","عن أيام سابقة","مقدمات"]
    if any(r["allocation"]["review"] for r in rooms):
        keys.append("review")
        heads.append("للمراجعة")
    heads.append("المتبقي الآن")
    matrix = [[r["net"] if r["priced"] else 0, *[r["allocation"][k] for k in keys], r["due"]] for r in rooms]
    totals = [None if any(v is None for v in col) else sum(col) for col in zip(*matrix)]
    lines = "".join(tr([r["unit"] or "—",*map(fmt,values)]) for r,values in zip(rooms,matrix))
    if matrix:
        lines += tr(["الإجمالي",*map(fmt,totals)])
    note = "المقدمات حسب السند. المتبقي رصيد الإقامة وقت إعداد الملف. الشرطة تعني أن المبلغ غير متاح."
    if sum(r["paid"] for r in rooms) != paid:
        note = "راجع السندات، مجموع الصفوف يختلف عن التحصيل. " + note
    revenue,expense = brief["income"],brief["expense"]
    net = revenue-expense if None not in (revenue,expense) else None
    cards = table(["الغرف المؤجرة","إيجار اليوم","تحصيل الغرف","المتبقي الآن"],
                  tr([*args[1:],fmt(total(rooms,"due"))]))
    books = table(["تحصيل الأنشطة","إيراد الدفتر","المصروفات","صافي الدفتر"],
                  tr(list(map(fmt,[brief["receipts"]["total"]["total"],revenue,expense,net]))))
    groups = [("الغرف",rooms),("المجالس",[r for r in rows if r["sector"]=="majlis"]),("الإجمالي",rows)]
    discounts = table(["النشاط","الحملة","الاستقبال","استثنائي معتمد","غير مصنف"],
        "".join(tr([label, *[fmt(total(items,k)) for k in ("offer","reception","exception","unclassified")]])
                for label,items in groups if items))
    approvals = "، ".join(f'{e(r["unit"])} · {fmt(r["exception"])} ({e(r["vouchers"][0]["by"] or "—")})'
                         for r in rows if r["exception"] and len(r["vouchers"])==1)
    for r in rows:
        if len(r["vouchers"])>1:
            approvals += " " + e(r["unit"]) + " · " + "، ".join(e(v["by"] or "—") for v in r["vouchers"])
    staff = "".join(tr([name,summary]) for name,summary in brief["staff"])
    alerts = "".join(f"<p>{e(a)}</p>" for a in brief["alerts"][:3])
    html = f"""<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><style>
    @page{{size:A4;margin:14mm}}body{{font:14px 'DejaVu Sans',Arial,sans-serif;color:#193f36;margin:0;line-height:1.4}}
    img{{float:left;width:85px}}h1{{margin:0;font-size:22px}}h2{{font-size:16px;margin:10px 0 4px;page-break-after:avoid}}
    p{{font-size:12px;margin:4px 0}}table{{border-collapse:collapse;width:100%;font-size:13px;text-align:center}}
    th,td{{padding:3px;border-bottom:1px solid #d3e5de}}th{{background:#144c41;color:white}}
    tr{{page-break-inside:avoid}}tr:nth-child(even){{background:#f2f7f4}}.hero td{{font-size:19px;font-weight:bold}}
    .rooms tbody tr:last-child{{background:#dfefe7;font-weight:bold}}.staff td+td{{text-align:right}}
    header{{border-bottom:2px solid #bf9953;padding-bottom:10px;margin-bottom:14px}}footer{{border-top:1px solid #bf9953;font-size:11px;margin-top:10px}}
    </style><body><header><img src="data:image/png;base64,{logo}"><b>فندق ومنتجع السروات بارك</b>
    <h1>تقرير المدير اليومي · {day}</h1>بعد الإقفال · المبالغ بالريال اليمني</header>
    <div class="hero">{cards}</div><h2>كيف توزّع تحصيل الغرف؟</h2><div class="rooms">{table(heads,lines)}</div>
    <p>{note}</p><h2>خصومات الغرف والمجالس</h2>{discounts}<p>{("الخصم الاستثنائي ومن اعتمده · "+approvals) if approvals else ""}</p>
    <h2>الفندق بكل أنشطته</h2>{books}<p>التحصيل يشمل الغرف ولا يُضاف إلى الإيراد.</p>
    <div class="staff">{("<h2>أداء الاستقبال</h2>"+table(["الموظف","ملخص الوردية"],staff)) if staff else ""}</div>
    {("<h2>للمتابعة</h2>"+alerts) if alerts else ""}
    <footer>خاص بالإدارة · {e(stamp)}</footer></body></html>"""
    return args,html


def render(day):
    from frappe.utils.pdf import get_pdf
    from kamra.sarawat_manager import PROPERTY, _now
    from kamra.sarawat_rentals import _data, _period_read
    from kamra.sarawat_brief import details
    trace = dict(earned=[], corrections=[], cuts=[])
    iso = day.isoformat()
    data = _period_read(PROPERTY, iso, iso, trace)
    rows = _data(PROPERTY, day, data, trace, breakdown=True)["rows"]
    brief = details(iso, data, rows)
    args, html = statement(day, rows, brief, _now().strftime("%Y-%m-%d %H:%M") + " بتوقيت اليمن")
    pdf = get_pdf(html, options={"page-size":"A4","encoding":"UTF-8","print-media-type":None})
    if not pdf.startswith(b"%PDF-") or not 1000 < len(pdf) < 10000000:
        raise ValueError("Invalid daily document")
    return args, pdf


def _key(day):
    from kamra.sarawat_digest import _key as text_key
    return text_key(day).replace("sarawat-owner-", "sarawat-owner-pdf-", 1)


def _post(day, args, pdf):
    import requests
    from kamra.sarawat_digest import _recipient, _sender
    from kamra.sarawat_manager import _valid
    channel, recipient = _sender(), _recipient()
    if not _valid() or not channel or not recipient or not recipient.endswith("1664"):
        return {"sent":False}
    url = "https://graph.facebook.com/v23.0/1363185026878220/"
    headers = {"Authorization":"Bearer " + channel.get_password("credentials")}
    filename = f"Sarawat-{day}.pdf"
    media = requests.post(url+"media", headers=headers, data={"messaging_product":"whatsapp","type":"application/pdf"},
                          files={"file":(filename,pdf,"application/pdf")}, timeout=20, allow_redirects=False)
    media.raise_for_status()
    doc_id = media.json()["id"]
    if not str(doc_id).isdigit():
        raise ValueError("Missing document id")
    parts = [{"type":"header","parameters":[{"type":"document","document":{"id":str(doc_id),"filename":filename}}]},
             {"type":"body","parameters":[{"type":"text","text":arg} for arg in args]}]
    payload = {"messaging_product":"whatsapp","to":recipient,"type":"template",
               "template":{"name":"sarawat_manager_daily_pdf_ar","language":{"code":"ar"},"components":parts}}
    response = requests.post(url+"messages", headers=headers, json=payload, timeout=15, allow_redirects=False)
    response.raise_for_status()
    mid = response.json()["messages"][0]["id"]
    return {"sent":bool(mid),"detail":mid}


def deliver(day):
    import frappe
    from kamra.sarawat_digest import _block
    from kamra.sarawat_manager import _valid, PROPERTY, CLOSED, _now
    from kamra_erpnext_integration.owner_whatsapp import _dispatch, SERVICE
    if not _valid() or day >= _now().date() or _block():
        return "تعذر التحقق من الإعدادات"
    key = _key(day)
    if frappe.db.exists("Integration Request",key):
        return "سبق تسجيل طلب PDF لهذا اليوم. لم يتكرر الإرسال."
    current = frappe.db.get_value("Property", PROPERTY, "business_date")
    audit = frappe.db.get_value("Night Audit Run",dict(property=PROPERTY,business_date=day,status=["in",CLOSED]),"name")
    if not current or str(current) <= str(day) or not audit:
        return "لم يكتمل إقفال هذا اليوم"
    args,pdf = render(day)
    ok = _dispatch(key,SERVICE,"Night Audit Run",audit,lambda:_post(day,args,pdf))
    if ok:
        return "قبلت ميتا طلب إرسال ملف PDF. التسليم غير مؤكد."
    return "لم يتأكد قبول الملف. راجع سجل الطلب ولا تكرر المحاولة."


def schedule(now):
    import frappe
    from datetime import timedelta
    from kamra.sarawat_manager import PROPERTY
    if (now.date().isoformat() <= "2027-01-04" and now.minute % 15 == 0
            and not frappe.db.exists("Integration Request",_key("2026-12-30"))):
        frappe.enqueue("kamra.sarawat_pdf.trial",queue="short",enqueue_after_commit=True)
    if now.hour < 11:
        return
    day = now.date()-timedelta(days=1)
    if (str(frappe.db.get_value("Property",PROPERTY,"business_date")) == str(now.date())
            and frappe.db.get_value("Integration Request",_key("2026-12-30"),"status") == "Completed"
            and not frappe.db.exists("Integration Request",_key(day))):
        frappe.enqueue("kamra.sarawat_pdf.tick",queue="short",enqueue_after_commit=True)


def tick():
    import frappe
    from datetime import timedelta
    from kamra.sarawat_manager import _now, _valid
    if getattr(frappe.local,"request",None) or not _valid():
        return
    now = _now()
    if now.hour >= 11 and frappe.db.get_value("Integration Request",_key("2026-12-30"),"status") == "Completed":
        deliver(now.date()-timedelta(days=1))


def _approved():
    """Read template metadata for this property's verified business account only."""
    import requests
    from kamra.sarawat_digest import _sender
    channel = _sender()
    if not channel:
        return False
    response = requests.get("https://graph.facebook.com/v23.0/1715874552838302/message_templates",
        headers={"Authorization":"Bearer " + channel.get_password("credentials")},
        params={"name":"sarawat_manager_daily_pdf_ar","fields":"name,status,language,components"},
        timeout=10, allow_redirects=False)
    if response.status_code != 200:
        return False
    return any(t.get("name")=="sarawat_manager_daily_pdf_ar" and t.get("language")=="ar"
        and t.get("status")=="APPROVED" and any(c.get("type")=="HEADER" and c.get("format")=="DOCUMENT"
        for c in t.get("components",[])) for t in response.json().get("data",[]))


def trial():
    import frappe
    from datetime import date
    from kamra.sarawat_manager import _now, _valid
    day = date(2026,12,30)
    if (not getattr(frappe.local,"request",None) and _valid()
            and date(2026,12,31) <= _now().date() <= date(2027,1,4)
            and not frappe.db.exists("Integration Request",_key(day)) and _approved()):
        return deliver(day)
