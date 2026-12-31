"""Quality gate for exceptional allowances. Never change the stored explanation."""
import re
import unicodedata

HINT = "اشرح سبب الخصم بكلمتين مفيدتين على الأقل، مثل «تعطل المكيف». كلمة «خصم» وحدها لا تكفي."
GENERIC = set("""
خصم الخصم خصومات خصمنا حسم تخفيض تنزيل استثنائي اضافي خاص عادي فقط نعم لا بدون سبب السبب لسبب بسبب
من في علي عن الي تم حسب طلب بطلب توجيه توجيهات موافقه اعتماد المدير الاداره المالك مدير الفندق
للعميل للزبون للنزيل العميل النزيل الزبون ريال يمني مبلغ نسبه هذا ذلك اخر اخري غير محدد يوجد
discount special extra only reason no none test per night yer approved by manager owner customer guest
""".split())


def clear_reason(value):
    if not isinstance(value, str):
        return False
    normalized = unicodedata.normalize("NFKC", value).lower()
    normalized = "".join(c for c in normalized if unicodedata.category(c) not in {"Mn", "Cf"} and c != "ـ")
    normalized = normalized.translate(str.maketrans("أإآةى", "اااهي"))
    words = re.findall(r"[a-z\u0621-\u063a\u0641-\u064a]+", normalized)
    meaningful = {w for w in words if len(set(w)) > 1 and w not in GENERIC}
    return len(meaningful) >= 2 and sum(map(len, meaningful)) >= 6


def require_reason(prop, reason):
    from kamra.sarawat_stay_allowance import scoped
    if scoped(prop) and not clear_reason(reason):
        import frappe
        frappe.throw(HINT)
