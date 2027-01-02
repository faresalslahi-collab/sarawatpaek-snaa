"""One-shot reference catalog import, scoped to the isolated Final site.

No scheduler, messaging, stock opening, financial transaction or permission
changes. Insert-only via normal document validation; matching rows are safe on
replay. All conflicts fail closed before writes. Never run outside Final.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation

import frappe

from kamra.patches.v48.sarawat_posnext_shisha_catalog_data import ROWS

SITE = "sarawatpark-final.frappe.cloud"
COMPANY = "sarawatpark"
GROUP = "أصناف الشيش - اختبار POSNext"
SELL = "تسعيرة الشيش - اختبار POSNext"
BUY = "مرجع شراء الشيش - اختبار POSNext"
UOMS = {"حبة", "باكت", "كرتون", "شدة", "عروسة", "كيلو", "نص كيلو", "ربع كيلو"}
START = "2027-01-02"


def _fail(reason):
    raise ValueError("Final POSNext catalog: " + str(reason))


def _price_list(kind):
    return BUY if kind == "buy" else SELL


def _verified_rows(rows):
    if len(rows) != 65 or Counter(r[3] for r in rows) != {"buy": 39, "sell": 26}:
        _fail("unexpected catalog counts")
    if len({r[0] for r in rows}) != 65 or len({r[1] for r in rows}) != 65:
        _fail("duplicate code or name")
    for code, name, uom, kind, rate in rows:
        if not code or not name or uom not in UOMS:
            _fail("invalid identity or UOM")
        try:
            amount = Decimal(rate)
        except InvalidOperation:
            _fail("invalid source rate")
        if not amount.is_finite() or amount <= 0:
            _fail("invalid source rate")
    return rows


def _equal_item(doc, row):
    code, name, uom, kind, _ = row
    is_stock = int(kind == "buy")
    return (
        doc.name == code and doc.item_code == code and doc.item_name == name
        and doc.item_group == GROUP and doc.stock_uom == uom
        and int(doc.disabled or 0) == 0
        and int(doc.is_stock_item or 0) == is_stock
        and int(doc.is_purchase_item or 0) == is_stock
        and int(doc.is_sales_item or 0) == 1-is_stock
        and int(doc.has_batch_no or 0) == int(doc.has_serial_no or 0) == 0
        and len(doc.uoms) == 1 and doc.uoms[0].uom == uom
        and Decimal(str(doc.uoms[0].conversion_factor)) == 1
        and not doc.get("barcodes")
    )


def _equal_price(doc, row):
    code, _, uom, kind, rate = row
    # Item Price may canonicalize decimal precision in the DB. Preserve
    # reference rates to six decimal places; integer sale rates are exact.
    tolerance = Decimal("0.000001") if kind == "buy" else Decimal("0")
    return (
        doc.item_code == code and doc.uom == uom
        and doc.price_list == _price_list(kind) and doc.currency == "YER"
        and abs(Decimal(str(doc.price_list_rate))-Decimal(rate)) <= tolerance
        and str(doc.valid_from) == START and not doc.valid_upto
        and not doc.customer and not doc.supplier and not doc.batch_no
    )


def _equal_list(doc, kind):
    return (doc.currency == "YER" and int(doc.enabled or 0) == 1
            and int(doc.buying or 0) == int(kind == "buy")
            and int(doc.selling or 0) == int(kind == "sell"))


def _preflight(rows):
    from kamra.sarawat_finance_scope import PROPERTY
    if (frappe.conf.get("kamra_finance_company") != COMPANY
            or frappe.conf.get("kamra_finance_property") != PROPERTY
            or frappe.get_all("Property", pluck="name", limit_page_length=2) != [PROPERTY]
            or frappe.db.get_value("Company", COMPANY, "default_currency") != "YER"):
        _fail("company or property scope is not proven")
    if not frappe.db.exists("Item Group", GROUP) or frappe.db.get_value("Item Group", GROUP, "is_group"):
        _fail("isolated leaf group missing")
    for uom in UOMS:
        if not frappe.db.exists("UOM", uom) or not frappe.db.get_value("UOM", uom, "enabled"):
            _fail("unit missing or disabled: " + uom)

    missing_lists, missing_items, missing_prices = [], [], []
    for kind in ("buy", "sell"):
        key = _price_list(kind)
        if frappe.db.exists("Price List", key):
            if not _equal_list(frappe.get_doc("Price List", key), kind):
                _fail("price list collision: " + key)
        else:
            missing_lists.append(kind)
    for row in rows:
        code, name, _, kind, _ = row
        matches = frappe.get_all("Item", filters={"item_code": code}, pluck="name", limit_page_length=2)
        name_matches = frappe.get_all("Item", filters={"item_name": name}, pluck="name", limit_page_length=2)
        if matches:
            if matches != [code] or name_matches != [code] or not _equal_item(frappe.get_doc("Item", code), row):
                _fail("item conflict: " + code)
        elif name_matches or frappe.db.exists("Item", code):
            _fail("item code/name conflict: " + code)
        else:
            missing_items.append(row)
        if frappe.db.exists("Stock Ledger Entry", {"item_code": code}):
            _fail("stock movement already exists: " + code)
        matches = frappe.get_all("Item Price", filters={"item_code": code, "price_list": _price_list(kind)},
                                 pluck="name", limit_page_length=2)
        if matches:
            if len(matches) != 1 or not _equal_price(frappe.get_doc("Item Price", matches[0]), row):
                _fail("price conflict: " + code)
        else:
            missing_prices.append(row)
    return missing_lists, missing_items, missing_prices


def execute():
    if frappe.local.site != SITE:
        return
    rows = _verified_rows(ROWS)
    lists, items, prices = _preflight(rows)
    # A normal Frappe patch is atomic; no intermediate commit. Explicit
    # savepoint also prevents a partial import if this is called in a test.
    savepoint = "sarawat_posnext_catalog_final"
    frappe.db.savepoint(savepoint)
    try:
        for kind in lists:
            frappe.get_doc({"doctype": "Price List", "price_list_name": _price_list(kind),
                            "currency": "YER", "enabled": 1, "buying": int(kind == "buy"),
                            "selling": int(kind == "sell")}).insert()
        for code, name, uom, kind, _ in items:
            stock = int(kind == "buy")
            frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": name,
                            "item_group": GROUP, "stock_uom": uom, "disabled": 0,
                            "is_stock_item": stock, "is_purchase_item": stock, "is_sales_item": 1-stock,
                            "has_batch_no": 0, "has_serial_no": 0, "has_variants": 0,
                            "is_fixed_asset": 0, "allow_negative_stock": 0,
                            "uoms": [{"uom": uom, "conversion_factor": 1}]}).insert()
        for code, _, uom, kind, rate in prices:
            frappe.get_doc({"doctype": "Item Price", "item_code": code, "uom": uom,
                            "price_list": _price_list(kind), "price_list_rate": str(rate),
                            "currency": "YER", "valid_from": START}).insert()
        # Re-read through the same full preflight, proving each record and
        # demonstrating that no stock ledger appears as a side effect.
        if any(_preflight(rows)):
            _fail("post-import records missing")
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
