"""Daily operating statement for the Sarawat manager. All amounts are in YER."""
from collections import Counter, defaultdict
from decimal import Decimal

import frappe
from frappe.utils import getdate

from kamra.authz import assert_property_access
from kamra.business_date import get_business_date
from kamra.sarawat_reception_discount import PROPERTY, is_scoped_property

OUTLETS = ("المجالس العامة والتذاكر", "الشيش", "المغسلة", "البقالة")
METHODS = ("نقدًا", "بنك الكريمي", "ون كاش", "محفظة جيب")
MODE_NAMES = {
    "Cash": METHODS[0], "KURAIMI": METHODS[1], "ONE_CASH": METHODS[2],
    "ONECASH": METHODS[2], "JEEB": METHODS[3],
}
SUITES = {"MSUT", "LSUT"}
ROOMS = {"DBL", "TWN", "DLUX", "TRP"}


def amount(value):
    return Decimal(str(value or 0))


def fmt(value):
    if value is None:
        return "غير متاح"
    number = f"{amount(value):,.2f}".rstrip("0").rstrip(".")
    return number.translate(str.maketrans("0123456789,.", "٠١٢٣٤٥٦٧٨٩٬٫"))


def occupancy(day):
    rows = frappe.db.sql("""
        SELECT r.name, rt.room_type_code AS code, rt.room_type_name AS label,
            EXISTS (SELECT 1 FROM tabReservation v WHERE v.property = r.property AND v.room = r.name
                AND v.status IN ('Checked In','Checked Out')
                AND COALESCE(DATE(v.actual_check_in), v.check_in_date) <= %(day)s
                AND (COALESCE(v.check_out_business_date, DATE(v.actual_check_out), v.check_out_date) > %(day)s
                    OR (v.status = 'Checked In' AND %(day)s = %(open_day)s)
                    OR (v.is_day_use = 1 AND v.check_in_date = %(day)s))) occupied,
            EXISTS (SELECT 1 FROM `tabRoom Block` b WHERE b.property=r.property AND b.room=r.name
                AND b.block_status='Active' AND b.reason='Maintenance'
                AND b.from_date<=%(day)s AND b.to_date>%(day)s)
                OR (r.housekeeping_status='Out of Order' AND %(day)s=%(open_day)s) unavailable
        FROM tabRoom r JOIN `tabRoom Type` rt ON rt.name=r.room_type
        WHERE r.property=%(property)s
    """, {"property": PROPERTY, "day": day, "open_day": get_business_date(PROPERTY)}, as_dict=True)
    groups = {k: [0, 0, 0, 0] for k in ("الأجنحة", "الغرف", "المجالس")}
    for row in rows:
        group = ("الأجنحة" if row.code in SUITES else "الغرف" if row.code in ROOMS else
                 "المجالس" if "مجلس" in (row.label or "") or (row.code or "").startswith("MJL") else "وحدات أخرى")
        counts = groups.setdefault(group, [0, 0, 0, 0])
        counts[0] += 1
        counts[1 if row.occupied else 3 if row.unavailable else 2] += 1
    return groups


def payment_label(mode):
    if mode in MODE_NAMES:
        return MODE_NAMES[mode]
    if mode in METHODS:
        return mode
    if mode and (mode.startswith("نقد -") or mode.startswith("نقدي -")):
        return METHODS[0]
    if mode in ("محفظة ون كاش", "ون كاش"):
        return METHODS[2]
    return {"Bank Transfer": "تحويل بنكي غير مفصّل", "Card": "بطاقة", "UPI": "UPI"}.get(mode, mode or "غير محدد")


def build(day=None):
    if not is_scoped_property(PROPERTY) or frappe.session.user == "Guest":
        frappe.throw("هذا الكشف خاص بإدارة السروات.", frappe.PermissionError)
    frappe.only_for("System Manager")
    assert_property_access(PROPERTY)
    company = frappe.conf.get("kamra_finance_company")
    if frappe.conf.get("kamra_finance_property") != PROPERTY or company != "sarawatpark":
        frappe.throw("يلزم ضبط ربط شركة السروات بالفندق لعرض الكشف.")
    day = getdate(day or get_business_date(PROPERTY))
    if day > getdate(get_business_date(PROPERTY)):
        frappe.throw("اختر يوم عمل مفتوحًا أو سابقًا.")
    args = {"property": PROPERTY, "day": day, "company": company}
    tenders = Counter({mode: 0 for mode in METHODS})
    boxes = defaultdict(lambda: [0, Decimal(0)])
    outflows = Counter()
    txns = frappe.db.sql("""
        SELECT t.kind,t.mode,t.reference,t.amount,t.folio,t.pos_order,t.posted_by,s.cashier,s.terminal
        FROM `tabCashier Transaction` t LEFT JOIN `tabCashier Session` s
            ON s.name=t.session AND s.property=t.property
        WHERE t.property=%(property)s AND t.business_date=%(day)s
            AND t.kind IN ('Payment','Refund','Paid Out','Petty Cash')
    """, args, as_dict=True)
    conf = frappe.conf.get("kamra_native_room_receipt_accounts") or {}
    for t in txns:
        if t.kind != "Payment":
            outflows[t.kind] -= amount(t.amount)
            continue
        mode = t.mode
        if mode == "Bank Transfer":
            mode = transfer_provider(t) or mode
        tenders[payment_label(mode)] += amount(t.amount)
        box = (conf.get("cashiers") or {}).get(t.cashier) or t.terminal or t.cashier or "صندوق غير محدد"
        boxes[box][0] += 1
        boxes[box][1] += amount(t.amount)
    kinds = dict(frappe.db.sql("""
        SELECT p.payment_kind,SUM(p.amount) FROM `tabFolio Payment` p JOIN tabFolio f ON f.name=p.parent
        WHERE f.property=%(property)s AND p.posting_date=%(day)s AND p.amount>0 GROUP BY p.payment_kind
    """, args))
    sales, room_posts = outlet_sales(args)
    profiles = {"بقالة السروات": "البقالة"}
    laundry = frappe.conf.get("kamra_laundry_counter_scope") or {}
    if laundry.get("company") == company and laundry.get("profile"):
        profiles[laundry["profile"]] = "المغسلة"
    from kamra.sarawat_posnext_retail import collect
    retail = collect(args)
    retail_receipts(args, profiles, tenders, boxes, outflows, sales, retail["claimed"])
    for row in retail["rows"]:
        label = row["sector"]
        counter = sales[label]
        counter[0] += row["count"]
        counter[1] += row["revenue"]
        for payment in row["payment"]:
            paid = payment["amount"]
            if paid < 0:
                outflows["Refund"] -= paid
            elif paid:
                tenders[payment["mode"]] += paid
                boxes[payment["account"]][0] += 1
                boxes[payment["account"]][1] += paid
    # Separate room-cart income: reception receipts are already counted
    # through Cashier Transaction above. Never add any tender here.
    from kamra.sarawat_posnext_room_revenue import collect as collect_room, merge_room_revenue
    room_cart = collect_room(args,retail["claimed"])
    merge_room_revenue(sales,room_posts,room_cart)
    vouchers = frappe.get_all("Petty Cash Voucher", filters={"property": PROPERTY, "voucher_date": day,
        "status": "Posted"}, fields=["name","session","category","payee","reason","amount"], order_by="creation")
    discounts = frappe.db.sql("""
        SELECT COALESCE(SUM(c.reception_discount_amount),0),
            -COALESCE(SUM(CASE WHEN c.charge_type IN ('Allowance','Discount') THEN c.amount ELSE 0 END),0)
        FROM `tabFolio Charge` c JOIN tabFolio f ON f.name=c.parent
        WHERE f.property=%(property)s AND c.posting_date=%(day)s
    """, args)[0]
    gross = sum(tenders.values())
    expenses = outflows["Paid Out"] + outflows["Petty Cash"]
    names = None
    attendance_count = 0
    if frappe.db.exists("DocType", "Attendance"):
        filters = {"company":company,"attendance_date":day,"docstatus":1}
        attendance_count = frappe.db.count("Attendance", filters)
        if attendance_count:
            names = frappe.get_all("Attendance", filters={**filters, "status":"Absent"},
                pluck="employee_name", order_by="employee_name")
    return dict(day=str(day), occupancy=occupancy(day), sales=sales, posts=room_posts, posnext=retail, posnext_room=room_cart,
        tenders=tenders, boxes=dict(boxes), gross=gross, advance=kinds.get("Advance",0),
        settlement=kinds.get("Payment",0), deposit=kinds.get("Security Deposit",0),
        reconciliation=reconcile_cash(args, txns, conf), discounts=sum(discounts), expenses=expenses, refunds=outflows["Refund"],
        net=gross-expenses-outflows["Refund"], vouchers=vouchers, absent=names, fmt=fmt)


def transfer_provider(txn):
    # Only named, independently reviewed receipts may be assigned to a provider.
    if txn.pos_order and (txn.reference or "").startswith("POS-TENDER "):
        if frappe.db.exists("DocType", "Kamra POS Tender"):
            return frappe.db.get_value("Kamra POS Tender", {
                "name":txn.reference.removeprefix("POS-TENDER "), "property":PROPERTY,
                "source_order":txn.pos_order, "amount":txn.amount, "status":"Posted"}, "method")
    if not txn.reference or not frappe.db.exists("DocType", "Kamra Transfer Review"):
        return None
    filters = {"property":PROPERTY, "reference":txn.reference, "collector":txn.posted_by,
               "amount":txn.amount, "status":"Approved"}
    if txn.folio:
        reservation = frappe.db.get_value("Folio", {"name":txn.folio,"property":PROPERTY}, "reservation")
        if not reservation:
            return None
        filters["source_reservation"] = reservation
    elif txn.pos_order:
        filters["source_order"] = txn.pos_order
    else:
        return None
    rows = frappe.get_all("Kamra Transfer Review", filters=filters, fields=["provider","reviewer","source_folio"],
                          limit_page_length=2)
    if len(rows)==1 and rows[0].reviewer and rows[0].reviewer != txn.posted_by:
        if not rows[0].source_folio or rows[0].source_folio == txn.folio:
            return rows[0].provider
    return None


def outlet_sales(args):
    sales = {label: [0, Decimal(0)] for label in OUTLETS}
    posts = Counter()
    # Cashier receipts and folio charges are the amounts at settlement, including tax.
    sums = frappe.db.sql("""
        SELECT o.name,o.outlet,x.outlet_name,o.paid,o.posted_to_folio,
          (SELECT COALESCE(SUM(IF(i.voided,0,i.qty)),0) FROM `tabPOS Order Item` i WHERE i.parent=o.name) qty,
          (SELECT COALESCE(SUM(c.total),0) FROM `tabFolio Charge` c JOIN tabFolio f ON f.name=c.parent
              WHERE f.property=o.property AND c.source_pos_order=o.name) room_total,
          (SELECT COALESCE(SUM(t.amount),0) FROM `tabCashier Transaction` t
              WHERE t.property=o.property AND t.pos_order=o.name AND t.kind IN ('Payment','Refund')) paid_total
        FROM `tabPOS Order` o JOIN `tabPOS Outlet` x ON x.name=o.outlet
        WHERE o.property=%(property)s AND o.business_date=%(day)s AND o.status<>'Cancelled'
            AND (o.paid=1 OR o.posted_to_folio=1)
    """, args, as_dict=True)
    for row in sums:
        if row.outlet_name not in sales:
            continue
        sale = sales[row.outlet_name]
        sale[0] += row.qty if row.outlet_name in OUTLETS[:2] else 1
        sale[1] += amount(row.room_total if row.posted_to_folio else row.paid_total)
        posts[row.outlet_name] += amount(row.room_total)
    return sales, posts


def retail_receipts(args, profiles, tenders, boxes, outflows, sales, claimed=()):
    for dt in ("Sales Invoice", "POS Invoice"):
        if not frappe.db.exists("DocType", dt):
            continue
        filters = {"company":args["company"],"posting_date":args["day"],
                   "pos_profile":["in",list(profiles)],"docstatus":1}
        if dt == "Sales Invoice":
            filters.update({"is_pos":1,"is_consolidated":0})
            # Shifted POSNext invoices are never native counter receipts, even
            # if the optional retail ledger adapter is currently unavailable.
            if frappe.db.has_column("Sales Invoice", "posa_pos_opening_shift"):
                filters["posa_pos_opening_shift"] = ["is", "not set"]
        invoices = frappe.get_all(dt, filters=filters, fields=["name","pos_profile","base_grand_total",
            "is_return","base_change_amount","account_for_change_amount"],limit_page_length=0)
        for invoice in invoices:
            if dt == "Sales Invoice" and invoice.name in claimed:
                continue
            label = profiles[invoice.pos_profile]
            counter = sales[label]
            counter[0] += -1 if invoice.is_return else 1
            counter[1] += amount(invoice.base_grand_total)
            rows = frappe.get_all("Sales Invoice Payment", filters={"parent":invoice.name,"parenttype":dt},
                fields=["mode_of_payment","account","base_amount"])
            for row in rows:
                paid = amount(row.base_amount)
                if invoice.base_change_amount and row.account == invoice.account_for_change_amount:
                    paid -= amount(invoice.base_change_amount)
                    invoice.base_change_amount = 0
                if paid < 0:
                    outflows["Refund"] -= paid
                elif paid:
                    tenders[payment_label(row.mode_of_payment)] += paid
                    box = boxes[row.account or label]
                    box[0] += 1
                    box[1] += paid


def reconcile_cash(args, txns, conf):
    accounts = set((conf.get("cashiers") or {}).values())
    if not accounts or not frappe.db.exists("DocType", "GL Entry"):
        return "بيانات مطابقة صناديق الاستقبال مع دفتر الأستاذ غير متاحة."
    debit = frappe.db.sql("""
        SELECT SUM(debit) FROM `tabGL Entry` WHERE company=%(company)s
          AND posting_date=%(day)s AND is_cancelled=0 AND account IN %(accounts)s
    """, {**args, "accounts":tuple(accounts)})[0][0]
    counted = sum(amount(t.amount) for t in txns if t.kind == "Payment" and t.mode == "Cash"
                  and t.cashier in conf.get("cashiers", {}))
    if debit is None:
        return "لا توجد قيود دفتر أستاذ لصناديق الاستقبال لهذا التاريخ."
    return (f"نقد الاستقبال {fmt(counted)} ريال. إجمالي المدين لصناديقه في دفتر الأستاذ "
            f"{fmt(debit)} ريال. الفرق {fmt(counted - amount(debit))} ريال. يشمل الدفتر التحويلات أيضًا.")
