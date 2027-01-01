"""Daily closed-day brief. Private scheduler entry, separate from guest messaging."""
import hashlib
from datetime import timedelta

import frappe

from kamra.sarawat_manager import PROPERTY, CLOSED, _valid, _now
from kamra.sarawat_followup import performance, attention

TEMPLATE = "sarawat_owner_daily_close_ar"
PINNED = "71670db302a9c916e58be0d15a8f7d7d24c96f1f75ddb78c822fdd3c7b9fa292"


def _key(day):
    return "sarawat-owner-" + hashlib.sha256(f"{PROPERTY}:{day}".encode()).hexdigest()


def _recipient():
    phone = str(frappe.conf.get("sarawat_finance_digest_recipient") or "")
    if hashlib.sha256(phone.encode()).hexdigest() == PINNED:
        return phone


def _block():
    if not _recipient():
        return "تحقق من رقم المالك المعتمد"
    if (frappe.conf.get("kamra_owner_whatsapp") or {}).get("enabled"):
        return "راجع إعداد الإرسال السابق لتجنب التكرار"
    if not _sender():
        return "راجع قناة كامرا للرقم 777222884 أو بيانات الاتصال"


def _sender():
    from kamra.whatsapp import _conn
    channel = _conn(PROPERTY)
    if (channel and str(channel.phone_number).lstrip("+") == "967777222884"
            and str(channel.external_account_id) == "1363185026878220"
            and channel.get_password("credentials", raise_exception=False)):
        return channel


def _send(recipient, args):
    # Use only the verified existing channel. Keep private summaries out of the guest inbox.
    import requests
    channel = _sender()
    if not channel or not recipient or recipient != _recipient() or len(args) != 7 or not _valid():
        return {"sent": False}
    response = requests.post("https://graph.facebook.com/v23.0/1363185026878220/messages",
        headers={"Authorization": "Bearer " + channel.get_password("credentials")},
        json={"messaging_product": "whatsapp", "to": recipient, "type": "template",
              "template": {"name": TEMPLATE, "language": {"code": "ar"},
                "components": [{"type": "body", "parameters": [
                    {"type": "text", "text": arg} for arg in args]}]}},
        timeout=12, allow_redirects=False)
    response.raise_for_status()
    message_id = response.json()["messages"][0]["id"]
    return {"sent": bool(message_id), "detail": message_id}


def _rooms(day, amount):
    from kamra.sarawat_rentals import _data, _period_read
    trace = dict(earned=[], corrections=[], cuts=[])
    data = _period_read(PROPERTY, str(day), str(day), trace)
    rows = [r for r in _data(PROPERTY, day, data, trace, breakdown=True)["rows"] if r["sector"] == "rooms"]
    rented = [r for r in rows if r["priced"]]
    units = len({r["unit"] or r["stay"] for r in rented})
    rent = sum(r["net"] for r in rented) if all(r["net"] is not None for r in rented) else None
    def total(key):
        return amount(sum(r["allocation"][key] for r in rows))
    owing = [f'{r["unit"] or r["stay"]}: {amount(r["due"])}' for r in rows if r["due"] != 0]
    balances = "، ".join(owing) or "صفر"
    if len(balances) > 135:
        balances = "حسب الغرفة في الرابط"
    return (f"الغرف المؤجرة {units}، الإيجار {amount(rent)}، تحصيل الغرف {amount(sum(r['paid'] for r in rows))}"
            f"، عن اليوم {total('sameDay')}، عن أيام سابقة {total('prior')}، مقدمات {total('advances')}"
            + (f"، للمراجعة {total('review')}" if any(r["allocation"]["review"] for r in rows) else "")
            + f"، المتبقي الآن {balances}")


def status():
    day = _now().date() - timedelta(days=1)
    try:
        reason = _block()
        state = frappe.db.get_value("Integration Request", _key(day), "status")
    except Exception:
        return "تعذر فحص إعداد واتساب وسجل الإرسال."
    result = {"Completed":"قبل المزود الطلب، الوصول غير مؤكد", "Failed":"فشل الطلب، راجع السجل قبل التكرار",
              "Queued":"قيد التحقق، لن يعاد الإرسال"}.get(state, "لا يوجد طلب مؤكد لهذا اليوم")
    target = ("••••" + _recipient()[-4:]) if _recipient() else "غير مثبت"
    return (f"ملخص المالك وأداء الاستقبال · {target} · من 11:00 صباحًا بتوقيت اليمن بعد إقفال أمس فقط.\n"
            + (reason or "قناة 777222884 متاحة محليًا، الإرسال يتطلب قبول ميتا") + f"\nيوم العمل {day} · {result}")


def schedule(now):
    if (now.hour, now.minute) >= (11, 0) and _recipient():
        day = now.date() - timedelta(days=1)
        if not frappe.db.exists("Integration Request", _key(day)):
            frappe.enqueue("kamra.sarawat_digest.tick", queue="short", enqueue_after_commit=True)


def tick():
    if getattr(frappe.local, "request", None) or not _valid():
        return
    now = _now()
    day = now.date() - timedelta(days=1)
    if (now.hour, now.minute) < (11, 0) or frappe.db.exists("Integration Request", _key(day)):
        return
    if str(frappe.db.get_value("Property", PROPERTY, "business_date")) != str(now.date()) or _block():
        return
    return _deliver(day)


def _deliver(day):
    audit = frappe.db.get_value("Night Audit Run", dict(property=PROPERTY, business_date=day,
        status=["in", CLOSED]), ["name", "report_pack"], as_dict=True)
    if not audit:
        return
    from kamra_erpnext_integration.owner_whatsapp import _dispatch, _summary, SERVICE, _amount
    from kamra_erpnext_integration.owner_daily_report import build
    from kamra.sarawat_custody import _collection_rows
    rows = _collection_rows()
    report = build(PROPERTY, day)
    args = _summary(PROPERTY, day, audit, report=report)
    for i, name in enumerate(("ABDO", "AYMEN"), 1):
        args[i] = performance([r for r in rows if r["day"] == str(day) and r["cashier"] == name])
    prior = sum(bool(attention(r)) for r in rows if r["day"] < str(day))
    args[5] += "، إيراد الأستاذ " + _amount(report["revenue"])
    args[6] = _rooms(day, _amount) + f"، ورديات أقدم للمتابعة {prior}، الفروقات للمراجعة"
    args[6] += f" · https://sarawatpark-official.nvi.frappe.cloud/kamra/assistant?view=brief&day={day}"
    args = [" ".join(x.split()) for x in args]
    recipient = _recipient()
    if recipient:
        return _dispatch(_key(day), SERVICE, "Night Audit Run", audit.name,
                         lambda: _send(recipient, args))
