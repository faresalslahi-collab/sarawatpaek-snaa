"""Owner-managed public product thumbnails on the official counters."""
import base64
from io import BytesIO
from uuid import uuid4

import frappe
from PIL import Image, ImageOps


def thumbnail(data):
    if not isinstance(data, str) or len(data) > 1500000:
        raise ValueError
    with Image.open(BytesIO(base64.b64decode(data, validate=True)), formats=["JPEG", "PNG", "WEBP"]) as original:
        if original.width * original.height > 4000000:
            raise ValueError
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((600, 600))
        output = BytesIO()
        image.save(output, "JPEG", quality=88)
        return output.getvalue()


@frappe.whitelist(methods=["POST"])
def upload(activity: str, menu_item: str, item_code: str, data: str, previous: str = ""):
    from kamra.sarawat_room_alerts import is_monitor_owner
    if not is_monitor_owner(frappe.session.user) or activity not in ("grocery", "shisha"):
        frappe.throw("رفع الصور للمالك فقط", frappe.PermissionError)
    from kamra_erpnext_integration import official_counters as counters
    from frappe.utils.file_manager import save_file
    cfg = counters.config(activity)
    if (not item_code or not any(row.name == menu_item for row in counters.catalog(activity, cfg))
            or cfg["items"][menu_item].get("item_code") != item_code):
        frappe.throw("الصنف غير متاح في هذا المنفذ")
    try:
        content = thumbnail(data)
    except (ValueError, OSError, Image.DecompressionBombError):
        frappe.throw("تعذّر قراءة الصورة. اختر صورة أصغر بصيغة JPG أو PNG أو WebP")
    item = frappe.db.get_value("Item", item_code, ["name", "image"], as_dict=True, for_update=True)
    if not item or (item.image or "") != previous:
        frappe.throw("تغيّرت بيانات الصنف. حدّث الصفحة أولاً")
    photo = save_file(f"product-{uuid4().hex}.jpg", content, "Item", item_code,
                      is_private=0, df="image")
    if not photo.file_url.startswith("/files/"):
        frappe.throw("تعذّر حفظ الصورة")
    frappe.db.set_value("Item", item_code, "image", photo.file_url)
    frappe.clear_document_cache("Item", item_code)
    return photo.file_url
