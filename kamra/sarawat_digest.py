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
    account = frappe.db.get_value("WhatsApp Account", {"status":"Active", "is_default_outgoing":1}, "name")
    if not account:
        if not frappe.db.exists("WhatsApp Templates", dict(actual_name=TEMPLATE, status="APPROVED", language_code="ar")):
            return "لا يوجد حساب واتساب صادر افتراضي نشط ولا يظهر القالب العربي المعتمد " + TEMPLATE
        return "لا يوجد حساب واتساب صادر افتراضي نشط"
    if not frappe.db.exists("WhatsApp Templates", dict(actual_name=TEMPLATE, status="APPROVED",
                                                        language_code="ar", whatsapp_account=account)):
        return "يلزم اعتماد ومزامنة القالب العربي " + TEMPLATE + " على حساب الإرسال"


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
            + (reason or "الحساب والقالب جاهزان محليًا") + f"\nيوم العمل {day} · {result}")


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
    audit = frappe.db.get_value("Night Audit Run", dict(property=PROPERTY, business_date=day,
        status=["in", CLOSED]), ["name", "report_pack"], as_dict=True)
    if not audit:
        return
    from kamra_erpnext_integration.owner_whatsapp import _provider, _dispatch, _summary, SERVICE, _amount
    from kamra_erpnext_integration.owner_daily_report import build
    from kamra.sarawat_custody import _collection_rows
    rows = _collection_rows()
    report = build(PROPERTY, day)
    args = _summary(PROPERTY, day, audit, report=report)
    for i, name in enumerate(("ABDO", "AYMEN"), 1):
        args[i] = performance([r for r in rows if r["day"] == str(day) and r["cashier"] == name])
    prior = sum(bool(attention(r)) for r in rows if r["day"] < str(day))
    args[5] += "، إيراد الأستاذ " + _amount(report["revenue"])
    args[6] += f"، ورديات أقدم للمتابعة {prior}، الفروقات للمراجعة"
    args[6] += f" · https://sarawatpark-official.nvi.frappe.cloud/kamra/assistant?view=brief&day={day}"
    args = [" ".join(x.split()) for x in args]
    recipient = _recipient()
    if recipient:
        return _dispatch(_key(day), SERVICE, "Night Audit Run", audit.name,
                         lambda: _provider(PROPERTY, recipient, TEMPLATE, args, lang="ar"))
