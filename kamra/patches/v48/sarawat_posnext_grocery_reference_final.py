"""Add only matched secondary grocery units and a non-default historical purchase list.

One-shot, Final-only, idempotent. Preserve native item identity, stock unit,
existing quantities, stock/GL, Standard Buying/Selling, flags and POS profiles.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation

import frappe
from kamra.patches.v48.sarawat_posnext_grocery_reference_data import ROWS

SITE = "sarawatpark-final.frappe.cloud"
COMPANY = "sarawatpark"
GROUP = "أصناف البقالة"
REFERENCE = "مرجع شراء البقالة - اختبار POSNext"
START = "2027-01-02"
TOL = Decimal("0.000001")
UNITS = {"حبة","باكت","كرتون","شدة","عروسة"}


def fail(reason):
    raise ValueError("Final grocery reference: " + str(reason))


def dec(v):
    try:
        n = Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        fail("invalid decimal")
    if not n.is_finite() or n <= 0:
        fail("invalid positive decimal")
    return n


def units(rows):
    result = {}
    for row in rows:
        uom, factor = row
        if uom not in UNITS or uom in result:
            fail("invalid or duplicate unit: " + str(uom))
        result[uom] = dec(factor)
    return result


def verified(rows):
    if len(rows) != 60 or len({r[0] for r in rows}) != 60:
        fail("unexpected grocery catalog identities")
    if sum(len(r[5]) for r in rows) != 57 or sum(r[8] is not None for r in rows) != 57:
        fail("unexpected unit or selling-price count")
    if Counter(u for r in rows for u, factor in r[5]) != {"كرتون":35,"باكت":11,"عروسة":10,"شدة":1}:
        fail("unexpected packaging unit distribution")
    for code,name,stock,sell,base,extra,buy,old_date,rate in rows:
        if not code or not name or stock not in UNITS or sell not in (0,1):
            fail("invalid grocery item identity")
        b,e = units(base),units(extra)
        if b.get(stock) != 1 or set(b) & set(e) or any(v <= 1 for v in e.values()):
            fail("invalid stock unit or secondary conversion: "+code)
        dec(buy)
        if rate is not None:
            dec(rate)
        if rate is None and sell:
            fail("unpriced sellable target: "+code)
        if code == "اقفال رقم 64" and (sell or extra or rate is not None):
            fail("unpriced locks cannot be activated")
    return rows


def in_scope():
    from kamra.sarawat_finance_scope import PROPERTY
    if (frappe.conf.get("kamra_finance_company") != COMPANY
            or frappe.conf.get("kamra_finance_property") != PROPERTY
            or frappe.get_all("Property", pluck="name", limit_page_length=2) != [PROPERTY]
            or frappe.db.get_value("Company", COMPANY, "default_currency") != "YER"):
        fail("company or property scope is not proven")
    if not frappe.db.exists("Item Group", GROUP) or frappe.db.get_value("Item Group", GROUP,"is_group"):
        fail("grocery leaf group missing")
    for u in UNITS:
        if not frappe.db.get_value("UOM",u,"enabled"):
            fail("missing or disabled UOM: "+u)


def price_names(code, price_list):
    return frappe.get_all("Item Price", filters={"item_code":code, "price_list":price_list},
                          pluck="name", limit_page_length=100)


def matches_price(doc, code, stock, rate, price_list, check_ref=False):
    return (doc.item_code == code and doc.price_list == price_list
            and doc.uom == stock and doc.currency == "YER"
            and abs(dec(doc.price_list_rate)-dec(rate)) <= TOL
            and not doc.customer and not doc.supplier and not doc.batch_no
            and (not check_ref or (str(doc.valid_from)==START and not doc.valid_upto)))


def fingerprint_price(doc):
    return tuple(str(doc.get(k) or "") for k in ("name","item_code","uom","price_list","price_list_rate","currency",
        "valid_from","valid_upto","customer","supplier","batch_no","packing_unit"))


def fingerprint_item(doc):
    return tuple(str(doc.get(k) or "") for k in ("name","item_code","item_name","item_group","stock_uom","disabled",
        "is_stock_item","is_sales_item","is_purchase_item","purchase_uom","sales_uom","standard_rate","valuation_rate",
        "has_serial_no","has_batch_no","has_variants"))


def preflight(rows):
    in_scope()
    new_list = not frappe.db.exists("Price List", REFERENCE)
    if not new_list:
        p = frappe.get_doc("Price List",REFERENCE)
        if p.currency!="YER" or int(p.buying or 0)!=1 or int(p.selling or 0)!=0 or int(p.enabled or 0)!=1:
            fail("reference price-list collision")
    missing_units, missing_prices, fingerprints = [], [], {}
    for code,name,stock,sell,base,extra,buy,old_date,rate in rows:
        if frappe.get_all("Item",filters={"item_code":code},pluck="name",limit_page_length=2)!=[code]:
            fail("item not uniquely matched: "+code)
        doc=frappe.get_doc("Item",code)
        if (doc.item_name!=name or doc.item_group!=GROUP or doc.stock_uom!=stock or int(doc.disabled or 0)
            or int(doc.is_stock_item or 0)!=1 or int(doc.is_purchase_item or 0)!=1 or int(doc.is_sales_item or 0)!=sell
            or int(doc.has_variants or 0) or int(doc.has_batch_no or 0) or int(doc.has_serial_no or 0)
            or (doc.purchase_uom or "") or (doc.sales_uom or "")):
            fail("item flags or default units changed: "+code)
        current=units((r.uom,r.conversion_factor) for r in doc.uoms)
        b,e=units(base),units(extra)
        if any(current.get(k)!=v for k,v in b.items()) or any((b|e).get(k)!=v for k,v in current.items()):
            fail("existing conversion conflict: "+code)
        add=tuple((u,v) for u,v in extra if u not in current)
        if add:
            missing_units.append((code,add))
        snapshots={}
        for key in ("Standard Selling","Standard Buying"):
            ds=[frappe.get_doc("Item Price",n) for n in price_names(code,key)]
            snapshots[key]=tuple(sorted(fingerprint_price(d) for d in ds))
            if key=="Standard Selling":
                if rate is not None and not any(matches_price(d,code,stock,rate,key) for d in ds):
                    fail("existing selling price differs or missing: "+code)
                if rate is None and ds:
                    fail("unpriced source has unexpected selling price: "+code)
        fingerprints[code]=(fingerprint_item(doc),snapshots)
        prices=price_names(code,REFERENCE)
        if prices:
            if len(prices)!=1 or not matches_price(frappe.get_doc("Item Price",prices[0]),code,stock,buy,REFERENCE,True):
                fail("reference price collision: "+code)
        else:
            missing_prices.append((code,stock,buy))
    return new_list,missing_units,missing_prices,fingerprints


def execute():
    if frappe.local.site!=SITE:
        return
    rows=verified(ROWS)
    new_list, missing_units, missing_prices, before=preflight(rows)
    codes=[r[0] for r in rows]
    stock_count=frappe.db.count("Stock Ledger Entry",{"item_code":["in",codes]})
    gl_count=frappe.db.count("GL Entry",{"company":COMPANY})
    savepoint="sarawat_posnext_grocery_reference_final"
    frappe.db.savepoint(savepoint)
    try:
        if new_list:
            frappe.get_doc({"doctype":"Price List","price_list_name":REFERENCE,"currency":"YER",
                            "enabled":1,"buying":1,"selling":0}).insert()
        for code,extra in missing_units:
            doc=frappe.get_doc("Item",code)
            for u,factor in extra:
                doc.append("uoms",{"uom":u,"conversion_factor":str(factor)})
            doc.save()
        for code,stock,buy in missing_prices:
            frappe.get_doc({"doctype":"Item Price","item_code":code,"uom":stock,"price_list":REFERENCE,
                            "price_list_rate":str(buy),"currency":"YER","valid_from":START}).insert()
        missing_list, missing_uoms, missing_refs, after=preflight(rows)
        if missing_list or missing_uoms or missing_refs or after!=before:
            fail("post-import mismatch or existing item/price altered")
        if stock_count!=frappe.db.count("Stock Ledger Entry",{"item_code":["in",codes]}) or gl_count!=frappe.db.count("GL Entry",{"company":COMPANY}):
            fail("unexpected stock or ledger changes")
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
