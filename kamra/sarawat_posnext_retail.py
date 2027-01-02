"""Read-only attribution of POSNext retail sales to the Sarawat statement.

The retail invoice itself is the financial source, never a second Kamra order.
Only invoice-linked, unreversed ERPNext entries may enter verified subtotals.
The caller must already be the authorized owner/finance report.
"""
from collections import Counter, defaultdict
from decimal import Decimal

import frappe

CENT = Decimal("0.01")
MAPPING = {
    "4115-01": ("الشيش", "SP-04"),
    "4116-01": ("البقالة", "SP-05"),
    "4117-01": ("المغسلة", "SP-07"),
}
# Buffet is deliberately not guessed: a separately approved account + center
# must be configured and classified before accepting its sales.
TENDERS = {"1114": "نقدًا", "1115": "نقدًا", "1116": "نقدًا",
           "1120": "بنك الكريمي", "1121": "ون كاش", "1122": "محفظة جيب"}

def money(x):
    return Decimal(str(x or 0)).quantize(CENT)

def blank(state):
    return dict(state=state, claimed=set(), rows=[], issues=[], verified_revenue=Decimal(0))

def inspect_one(invoice, gl, payments):
    """Match net income and tender ledger movements per invoice and account."""
    expected = money(invoice.base_net_total)
    issue = None
    if invoice.marker or not invoice.shift_ok:
        return None, "فاتورة مرتبطة بكمارا أو وردية غير مطابقة"
    if invoice.currency != "YER" or invoice.account_currency != "YER" or invoice.account_root != "Income" or invoice.account_group or invoice.account_disabled:
        return None, "عملات أو حساب إيراد غير مطابق"
    sector = MAPPING.get(invoice.account_number)
    if not sector or invoice.cost_center_number != sector[1] or invoice.center_group or invoice.center_disabled:
        return None, "حساب إيراد أو مركز تكلفة غير معتمد"
    if money(invoice.base_grand_total) != expected:
        return None, "فرق ضريبة/تقريب يحتاج مراجعة"
    # Group by unique voucher/account entries already aggregated in the GL read.
    inc = sum((money(row.credit)-money(row.debit) for row in gl if row.root_type == "Income"), Decimal(0))
    if inc != expected or any(row.root_type=="Income" and (row.account != invoice.retail_income_account or row.cost_center != invoice.retail_cost_center) for row in gl):
        return None, "إيراد الأستاذ أو الأبعاد لا يطابقان الفاتورة"
    if not any(row.root_type == "Income" for row in gl):
        return None, "لا يوجد قيد إيراد مثبت"
    # Net change is accounted for once, not once per payment method.
    paid = Counter()
    pay_accounts = {}
    for payment in payments:
        value = money(payment.base_amount)
        if value == 0:
            continue
        if not payment.account or not payment.mode_of_payment or payment.configured_account != payment.account:
            return None, "طريقة دفع أو حساب غير مطابق"
        if payment.account_root != "Asset" or payment.account_currency != "YER" or payment.account_group or payment.account_disabled:
            return None, "الحساب المدفوع ليس أصلًا نقديًا صالحًا"
        label = TENDERS.get(payment.account_number)
        if label is None or (label == "نقدًا" and payment.account_type != "Cash"):
            return None, "وسيلة قبض غير مصنفة"
        paid[payment.account] += value
        pay_accounts[payment.account] = label
    change = money(invoice.base_change_amount)
    if change:
        if invoice.account_for_change_amount not in paid:
            return None, "باقي النقد خارج حساب الدفع"
        paid[invoice.account_for_change_amount] -= change
    ledger_paid = Counter()
    for row in gl:
        if row.account_number in TENDERS and row.root_type == "Asset":
            ledger_paid[row.account] += money(row.debit) - money(row.credit)
    if {k:v for k,v in paid.items() if v} != {k:v for k,v in ledger_paid.items() if v}:
        return None, "مقبوضات الفاتورة لا تطابق قيود الصناديق"
    if invoice.is_return and (expected > 0 or any(v > 0 for v in paid.values())):
        return None, "اتجاه مردود البيع غير صحيح"
    if not invoice.is_return and (expected < 0 or any(v < 0 for v in paid.values())):
        return None, "اتجاه البيع غير صحيح"
    return dict(invoice=invoice.name, sector=sector[0], income_account=invoice.retail_income_account, count=-1 if invoice.is_return else 1,
                revenue=inc, payment=[dict(account=k, mode=pay_accounts[k], amount=v)
                                      for k,v in paid.items() if v]), issue

def collect(args):
    """No writes; fail closed if the optional application/schema is absent."""
    result=blank("not_installed")
    if not frappe.db.exists("DocType","POS Next Settings"):
        return result
    if not all(frappe.db.exists("DocType", dt) for dt in ("Kamra Posting Record","POS Opening Shift","GL Entry","Sales Invoice Payment")):
        return blank("unavailable")
    if not all(frappe.db.has_column("POS Next Settings", f) for f in ("retail_income_account","retail_cost_center")):
        return blank("unavailable")
    if not frappe.db.has_column("Sales Invoice","posa_pos_opening_shift"):
        return blank("unavailable")
    company, prop = args["company"], args["property"]
    # No assumption about a property from warehouse names or profile labels.
    if (frappe.conf.get("kamra_finance_property") != prop or
        frappe.conf.get("kamra_finance_company") != company or
        frappe.get_all("Property", pluck="name", limit_page_length=2) != [prop] or
        frappe.db.get_value("Company", company, "default_currency") != "YER" or
        frappe.db.exists("Kamra Posting Record", {"company":company,"source_property":["!=" ,prop]}) or
        frappe.db.exists("Kamra Posting Record", {"company":company,"source_property":["is","not set"]})):
        return blank("unavailable")
    params={**args,"last":args.get("last",args["day"])}
    invoices = frappe.db.sql("""
        SELECT i.name, i.pos_profile, i.base_net_total, i.base_grand_total, i.currency,
          i.is_return, i.base_change_amount, i.account_for_change_amount,
          s.retail_income_account, s.retail_cost_center, a.account_number,
          a.root_type account_root, a.account_currency, a.is_group account_group, a.disabled account_disabled,
          cc.cost_center_number, cc.is_group center_group, cc.disabled center_disabled,
          EXISTS (SELECT 1 FROM `tabPOS Opening Shift` os
            WHERE os.name=i.posa_pos_opening_shift AND os.company=i.company
              AND os.pos_profile=i.pos_profile AND os.docstatus=1) shift_ok,
          EXISTS (SELECT 1 FROM `tabKamra Posting Record` k WHERE k.sales_invoice=i.name) marker
        FROM `tabSales Invoice` i
        INNER JOIN `tabPOS Next Settings` s ON s.pos_profile=i.pos_profile
        LEFT JOIN `tabAccount` a ON a.name=s.retail_income_account AND a.company=i.company
        LEFT JOIN `tabCost Center` cc ON cc.name=s.retail_cost_center AND cc.company=i.company
        WHERE i.company=%(company)s AND i.posting_date BETWEEN %(day)s AND %(last)s
          AND i.docstatus=1 AND i.is_pos=1 AND COALESCE(i.posa_pos_opening_shift,'')<>''
    """, params, as_dict=True)
    result=blank("verified")
    # A single Settings per profile is enforced by its unique field, but
    # still deduplicate at the voucher boundary rather than assuming it.
    counts=Counter(x.name for x in invoices)
    result["claimed"]=set(counts)
    if not invoices:
        return result
    params["invoices"]=tuple(result["claimed"])
    entries=frappe.db.sql("""
        SELECT g.voucher_no, g.account, g.cost_center, a.account_number, a.root_type,
          SUM(g.debit) debit, SUM(g.credit) credit
        FROM `tabGL Entry` g JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company
        WHERE g.company=%(company)s AND g.voucher_type='Sales Invoice'
          AND g.voucher_no IN %(invoices)s AND g.is_cancelled=0
          AND g.posting_date BETWEEN %(day)s AND %(last)s
        GROUP BY g.voucher_no,g.account,g.cost_center,a.account_number,a.root_type
    """,params,as_dict=True)
    payments=frappe.db.sql("""
        SELECT p.parent,p.mode_of_payment,p.account,p.base_amount,a.account_number,
          a.root_type account_root,a.account_currency,a.account_type,a.is_group account_group,
          a.disabled account_disabled,
          (SELECT CASE WHEN COUNT(*)=1 THEN MAX(m.default_account) END
           FROM `tabMode of Payment Account` m WHERE m.parent=p.mode_of_payment AND m.company=%(company)s) configured_account
        FROM `tabSales Invoice Payment` p
        LEFT JOIN `tabAccount` a ON a.name=p.account AND a.company=%(company)s
        WHERE p.parenttype='Sales Invoice' AND p.parent IN %(invoices)s
    """,params,as_dict=True)
    by_gl, by_payment=defaultdict(list),defaultdict(list)
    for g in entries: by_gl[g.voucher_no].append(g)
    for p in payments: by_payment[p.parent].append(p)
    for invoice in invoices:
        if counts[invoice.name] != 1:
            if not any(i["invoice"]==invoice.name for i in result["issues"]):
                result["issues"].append(dict(invoice=invoice.name,reason="ربط نقطة مكرر"))
            continue
        row, issue=inspect_one(invoice,by_gl[invoice.name],by_payment[invoice.name])
        if issue:
            result["issues"].append(dict(invoice=invoice.name,reason=issue))
        else:
            result["rows"].append(row)
            result["verified_revenue"] += row["revenue"]
    if result["issues"]:
        result["state"]="review"
    return result
