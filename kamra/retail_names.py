"""Read-only candidate images for the owner's grocery catalog."""
import re
from urllib.parse import quote

import frappe
from .retail_suggestions import fetch

# Search hints, never used as product identifiers or exact-match claims.
ENGLISH = {
    "بسكويت ديمة بالكريمة منوع": "Deemah assorted cream biscuits",
    "بسكويت ديمة نيو": "Deemah Neo Biscuits",
    "توصيلة شاحن": "USB phone charging cable",
    "سجارة ارتل ازرق": "Artel blue cigarettes Yemen pack",
    "سجارة بون": "Bon cigarettes Yemen pack",
    "سجارة رثمان ازرق": "Rothmans blue cigarettes pack",
    "سجارة شملان ابيض جديد": "Shamlan white cigarettes Yemen new pack",
    "سجارة شملان ابيض قديم": "Shamlan white cigarettes Yemen old pack",
    "سجارة شملان ازرق": "Shamlan blue cigarettes Yemen pack",
    "سجارة فيتو احمر": "Vito red cigarettes pack",
    "سجارة فيتو ازرق": "Vito blue cigarettes pack",
    "سجارة كمران نانو اسود": "Kamaran nano black cigarettes Yemen",
    "سجارة ماجستر احمر كبير": "Magister red cigarettes pack Yemen",
    "شوكولاتة بلاتو ايطالي": "Plato chocolate bar Italy",
    "عصير دلتا مانجو": "Delta mango juice carton",
    "عصير راني جوافة": "Rani guava juice can",
    "عصير راني مانجو": "Rani mango juice can",
    "فيفا تفاح صغير": "Viva apple drink small can",
    "قوة اسد تفاح": "Lion Power apple drink Yemen",
    "قوة اسد شعير": "Lion Power malt drink Yemen",
    "قوة اسد عنب": "Lion Power grape drink Yemen",
    "كاراباو طويل علب": "Carabao energy drink tall can",
    "ماء حدة": "Hadda mineral water Yemen bottle",
    "ون سي باور": "One C Power energy drink Yemen",
    "ون سي قوة": "One C energy drink Yemen",
}

DEEMAH = "https://deemah.com/wp-content/uploads/2024/06/"
RANI = "https://raniworld.com/ae/wp-content/uploads/"
BRANDS = {
    "بسكويت ديمة نيو": (DEEMAH+"neo-210x300.png", "https://deemah.com/product/neo-choco/", "Deemah Neo"),
    "بسكويت ديمة بالكريمة منوع": (DEEMAH+"choco-210x300.png", "https://deemah.com/product/cream-biscuit-chocolate/", "Deemah Cream Chocolate"),
    "عصير راني جوافة": (RANI+"Guava-ar-240.png", "https://raniworld.com/ae/", "Rani Guava"),
    "عصير راني مانجو": (RANI+"Mango-ar-240.png", "https://raniworld.com/ae/", "Rani Mango"),
    "كاراباو طويل علب": ("https://cdn.shopify.com/s/files/1/0372/3876/7752/files/20250617_ED_OG_BLUE_indv.jpg?v=1764667921&width=360",
                         "https://www.carabaoenergy.co.uk/products/carabao-energy-drink-original", "Carabao Original 330 ml"),
}


def sources(name, query):
    if not query and name in BRANDS:
        url, link, title = BRANDS[name]
        yield url, link, title, "موقع العلامة"
    terms = [query] if query else [name.replace("سجارة ", "سجائر "), ENGLISH.get(name)]
    for term in terms:
        if term:
            q = quote(term, safe="")
            yield ("https://tse1.mm.bing.net/th?q="+q+"&w=300&h=300&c=7&rs=1&p=0",
                   "https://www.bing.com/images/search?q="+q, term, "Bing · بحث بالاسم")


@frappe.whitelist(methods=["POST"])
def search(menu_item: str, query: str = ""):
    from kamra.sarawat_room_alerts import is_monitor_owner
    if not is_monitor_owner(frappe.session.user):
        frappe.throw("للمالك فقط", frappe.PermissionError)
    from kamra_erpnext_integration import official_counters as counters
    cfg = counters.config("grocery")
    row = next((r for r in counters.catalog("grocery", cfg) if r.name == menu_item), None)
    code = (cfg["items"].get(menu_item) or {}).get("item_code")
    if not row or not code:
        frappe.throw("الصنف غير متاح في البقالة")
    if frappe.db.get_value("Item", code, "image"):
        return dict(note="للصنف صورة محفوظة", choices=[])
    query = " ".join(query.split())
    if query and not re.fullmatch(r"[\w\u0621-\u064a .()+&'-]{2,80}", query):
        frappe.throw("اكتب اسم المنتج فقط بالعربية أو الإنجليزية")
    name = " ".join(row.item_name.split())
    choices = []
    for url, link, title, source in sources(name, query):
        try:
            data = fetch(url, image=True, timeout=4)
        except (ValueError, OSError, SyntaxError):
            continue
        if data and not any(c["data"] == data for c in choices):
            choices.append(dict(data=data, link=link, title=title, source=source))
    return dict(choices=choices, note="" if choices else "لم تصل صورة، عدّل الاسم أو حاول لاحقًا")
