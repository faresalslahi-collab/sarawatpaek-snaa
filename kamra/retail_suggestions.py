"""Read-only, owner-initiated photo lookup. No arbitrary URL or free text input."""
import base64
import json
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import frappe
from PIL import Image

from kamra.retail_photo import thumbnail

FLAVOURS = {
    "بطيخ": "Watermelon", "برتقال": "Orange_(fruit)", "تفاح": "Apple",
    "توت": "Blackberry", "خوخ": "Peach", "رمان": "Pomegranate", "عنب": "Grape",
    "فراولة": "Strawberry", "كرز": "Cherry", "كوكتيل": "Fruit_salad",
    "ليمون": "Lemon", "نعناع": "Spearmint",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, image=False, timeout=9):
    parts = urlsplit(url)
    allowed = ({"upload.wikimedia.org", "thumb.wikimedia.org", "images.openfoodfacts.org",
                "tse1.mm.bing.net", "deemah.com", "raniworld.com", "cdn.shopify.com"}
               if image else {"en.wikipedia.org", "world.openfoodfacts.org"})
    if parts.scheme != "https" or parts.netloc not in allowed:
        raise ValueError("Unexpected image provider")
    req = Request(url, headers={"User-Agent": "KamraProductPreview/1.0 (https://sarawatpark-official.nvi.frappe.cloud)"})
    with build_opener(NoRedirect()).open(req, timeout=timeout) as response:
        data = response.read(1050001)
    if len(data) > 1050000:
        raise ValueError("Response too large")
    if not image:
        return json.loads(data)
    return base64.b64encode(thumbnail(base64.b64encode(data).decode())).decode()


def valid(code):
    return (len(code) in (8, 12, 13, 14) and code.isascii() and code.isdigit()
            and sum(int(x) * (3 if i % 2 else 1) for i, x in enumerate(reversed(code))) % 10 == 0)


def grocery(code):
    result = fetch("https://world.openfoodfacts.org/api/v2/product/" + code +
                   ".json?fields=code,image_front_small_url,product_name")
    product = result.get("product") or {}
    url = product.get("image_front_small_url")
    if not url or str(product.get("code", "")).zfill(14) != code.zfill(14):
        return None
    return dict(data=fetch(url, True), title=str(product.get("product_name") or code)[:120],
                kind="مطابقة باركود " + code, source="Open Food Facts · CC BY-SA",
                link="https://world.openfoodfacts.org/product/" + code)


def shisha(name):
    topic = next((value for key, value in FLAVOURS.items() if key in name), "Hookah")
    result = fetch("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(topic))
    url = (result.get("thumbnail") or {}).get("source")
    original = (result.get("originalimage") or {}).get("source", "")
    if not url:
        return None
    if original.startswith(("https://thumb.wikimedia.org/wikipedia/commons/thumb/",
                            "https://upload.wikimedia.org/wikipedia/commons/thumb/")):
        filename = urlsplit(original).path.split("/")[-2]
    elif original.startswith("https://upload.wikimedia.org/wikipedia/commons/"):
        filename = urlsplit(original).path.split("/")[-1]
    else:
        return None
    return dict(data=fetch(url, True), title=result.get("title") or topic,
                kind="صورة عامة للشيشة" if topic == "Hookah" else "صورة توضيحية للنكهة",
                source="Wikimedia Commons · المصدر والترخيص",
                link="https://commons.wikimedia.org/wiki/File:" + filename)


@frappe.whitelist(methods=["POST"])
def suggest(activity: str, menu_item: str):
    from kamra.sarawat_room_alerts import is_monitor_owner
    if not is_monitor_owner(frappe.session.user) or activity not in ("grocery", "shisha"):
        frappe.throw("البحث عن الصور للمالك فقط", frappe.PermissionError)
    from kamra_erpnext_integration import official_counters as counters
    cfg = counters.config(activity)
    row = next((r for r in counters.catalog(activity, cfg) if r.name == menu_item), None)
    code = (cfg["items"].get(menu_item) or {}).get("item_code")
    if not row or not code:
        frappe.throw("الصنف غير متاح في هذا المنفذ")
    if frappe.db.get_value("Item", code, "image"):
        return dict(note="للصنف صورة محفوظة")
    if activity == "grocery":
        codes = [code]
        if not valid(code):
            codes = frappe.get_all("Item Barcode", filters={"parenttype": "Item", "parent": code,
                                   "parentfield": "barcodes"}, pluck="barcode")
        barcode = next((x for x in codes if x and valid(x)), None)
        if not barcode:
            return dict(note="لا يوجد باركود صالح")
    try:
        found = grocery(barcode) if activity == "grocery" else shisha(row.item_name)
    except HTTPError as exc:
        if exc.code in (429, 403):
            return dict(note="المصدر قيّد البحث، حاول لاحقًا", retry=True, limited=True)
        if exc.code != 404:
            return dict(note="تعذر الاتصال بمصدر الصور", retry=True)
        found = None
    except (OSError, ValueError, AttributeError, TypeError, Image.DecompressionBombError):
        return dict(note="تعذر جلب الصورة من المصدر", retry=True)
    return found or dict(note="لا توجد صورة متاحة لهذا الصنف")
