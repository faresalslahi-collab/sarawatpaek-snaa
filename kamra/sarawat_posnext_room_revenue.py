"""Read-only room-charge revenue attribution, distinct from outlet collection.

Normal reception receipts are already counted by Kamra's cashier report.
This adapter never adds any payment, wallet or till movement. It attributes
only submitted non-POS ERPNext invoice income linked to an immutable cart.
"""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
import re

import frappe

from kamra.sarawat_posnext_retail import MAPPING,money

TICKET=re.compile(r"POSNEXT-(?:FINAL-)?ROOM-[A-Z0-9-]{8,72}\Z")

def _digest(q):
    return sha256(json.dumps({k:v for k,v in q.items() if k!="fingerprint"},ensure_ascii=False,
                             sort_keys=True,separators=(",",":")).encode()).hexdigest()

def inspect_one(cart,charge,mark,invoice,gl,credit=None,credit_gl=None):
    """No receipt dependency; cash collected is a separate native result."""
    try:q=json.loads(cart.posnext_cart_json);ctx=q["context"]
    except (TypeError,ValueError,KeyError):return None,"بصمة سلة غير متاحة"
    if (not TICKET.fullmatch(str(cart.ticket_id or "")) or cart.posnext_cart_hash!=q.get("fingerprint") or
            q.get("fingerprint")!=_digest(q) or ctx.get("ticket")!=cart.ticket_id or
            ctx.get("property")!=cart.property or ctx.get("folio")!=cart.folio or ctx.get("reservation")!=cart.reservation or
            ctx.get("profile")!=cart.outlet_name or ctx.get("user")!=cart.posted_by or ctx.get("shift")!=cart.posnext_shift or
            ctx.get("company")!=invoice.company or ctx.get("site")!=frappe.local.site):
        return None,"مرجع السلة أو نطاقها غير مطابق"
    sector=MAPPING.get(q.get("account_code"))
    total=money(q.get("amount"))
    if (not sector or q.get("center_code")!=sector[1] or total<=0 or money(cart.amount)!=total
            or charge.idempotency_key!=cart.name or charge.parent!=cart.folio or charge.reservation!=cart.reservation
            or charge.source_pos_order or charge.reversal_of or charge.corrects_row
            or money(charge.total)!=total or money(charge.gst_amount)!=0 or
            str(charge.posting_date)!=str(ctx.get("business_date")) or
            mark.review_reason!=cart.folio or mark.sales_invoice!=invoice.name or mark.payment_entry
            or invoice.is_pos or invoice.is_return or invoice.currency!="YER"
            or str(invoice.posting_date)!=str(charge.posting_date) or
            invoice.remarks!="Kamra folio charge: "+charge.name):
        return None,"مصدر الفاتورة أو التاريخ أو المبلغ غير مطابق"
    if mark.status=="Cancelled" and invoice.docstatus==2 and not gl:
        return dict(invoice=invoice.name,sector=sector[0],count=0,revenue=Decimal(0),cancelled=True),None
    paid_return=mark.status=="Cancelled" and invoice.docstatus==1 and credit is not None
    if ((mark.status not in ("Invoiced","Posted") and not paid_return) or invoice.docstatus!=1 or
            money(invoice.base_grand_total)!=total or money(invoice.base_net_total)!=total):
        return None,"إلغاء أو مرتجع أو فاتورة تحتاج مطابقة"
    # Income on the exact authorized account and dimension. No cash income
    # leg and no double counting a POSNext direct receipt.
    if any(str(r.posting_date)!=str(charge.posting_date) for r in gl):
        return None,"تاريخ قيد الإيراد لا يطابق الفاتورة"
    income=[r for r in gl if r.root_type=="Income"]
    if not income or any(r.account!=q.get("income_account") or r.account_number!=q.get("account_code")
                         or r.cost_center!=q.get("cost_center") or r.center_number!=sector[1]
                         or r.account_currency!="YER" or r.account_group or r.account_disabled
                         or r.center_disabled or r.center_group or money(r.debit)!=0 for r in income):
        return None,"حساب إيراد الأستاذ أو مركز التكلفة لا يطابقان السلة"
    earned=sum((money(r.credit) for r in income),Decimal(0))
    if earned!=total:
        return None,"قيد الإيراد لا يساوي الفاتورة"
    ar=[r for r in gl if r.account_number=="1310"]
    if (not ar or any(r.account!=invoice.debit_to or money(r.credit)!=0 for r in ar)
            or sum((money(r.debit) for r in ar),Decimal(0))!=total
            or any(r.root_type=="Asset" and r.account_number not in ("1310","1410") for r in gl)):
        return None,"ذمة النزيل لا تطابق الإيراد أو توجد حركة نقدية غير متوقعة"
    if paid_return:
        # A same-day whole paid cash return is represented by the submitted
        # original plus its submitted linked credit; cash payout is elsewhere.
        if (credit.docstatus!=1 or not credit.is_return or credit.is_pos or credit.return_against!=invoice.name
                or credit.company!=invoice.company or credit.currency!="YER" or credit.debit_to!=invoice.debit_to
                or str(credit.posting_date)!=str(charge.posting_date)
                or money(credit.base_grand_total)!=-total or money(credit.base_net_total)!=-total):
            return None,"فاتورة المرتجع لا تطابق الفاتورة الأصلية"
        if any(str(r.posting_date)!=str(credit.posting_date) for r in (credit_gl or [])):
            return None,"تاريخ قيد المرتجع لا يطابق الفاتورة"
        inc2=[r for r in (credit_gl or []) if r.root_type=="Income"]
        ar2=[r for r in (credit_gl or []) if r.account_number=="1310"]
        if (not inc2 or not ar2 or any(r.account!=q["income_account"] or r.account_number!=q["account_code"]
             or r.cost_center!=q["cost_center"] or r.center_number!=sector[1] or money(r.credit)!=0 for r in inc2)
             or sum((money(r.debit) for r in inc2),Decimal(0))!=total
             or any(r.account!=invoice.debit_to or money(r.debit)!=0 for r in ar2)
             or sum((money(r.credit) for r in ar2),Decimal(0))!=total
             or any(r.root_type=="Asset" and r.account_number not in ("1310","1410") for r in (credit_gl or []))):
            return None,"قيود المرتجع ليست عكس الإيراد والذمة"
        return dict(invoice=invoice.name,credit=credit.name,sector=sector[0],count=0,revenue=Decimal(0),
                    cancelled=False,returned=total),None
    return dict(invoice=invoice.name,sector=sector[0],count=1,revenue=earned,cancelled=False),None


def _invoice_gl(company,invoice):
    return frappe.db.sql("""
            SELECT g.account,g.cost_center,g.debit,g.credit,g.posting_date,a.account_number,a.root_type,a.account_currency,
              a.is_group account_group,a.disabled account_disabled,c.cost_center_number center_number,
              c.disabled center_disabled,c.is_group center_group
            FROM `tabGL Entry` g JOIN `tabAccount` a ON a.name=g.account AND a.company=g.company
            LEFT JOIN `tabCost Center` c ON c.name=g.cost_center AND c.company=g.company
            WHERE g.company=%(company)s AND g.voucher_type='Sales Invoice'
              AND g.voucher_no=%(invoice)s AND g.is_cancelled=0
        """,{"company":company,"invoice":invoice},as_dict=True)


def collect(args,claimed=()):
    company,prop=args["company"],args["property"]
    result=dict(state="verified",claimed=set(),rows=[],issues=[],verified_revenue=Decimal(0))
    if not all(frappe.db.exists("DocType",dt) for dt in ("External POS Charge","Kamra Posting Record","Sales Invoice")):
        result["state"]="unavailable";return result
    if (frappe.conf.get("kamra_finance_company")!=company or frappe.conf.get("kamra_finance_property")!=prop
            or frappe.db.get_value("Company",company,"default_currency")!="YER"
            or not frappe.db.has_column("External POS Charge","posnext_cart_json")):
        result["state"]="unavailable";return result
    try:
        from kamra_erpnext_integration.pos_posting_review import source_key
    except ImportError:
        result["state"]="unavailable";return result
    params={**args,"last":args.get("last",args["day"])}
    # The date is the native posting date, not browser time or checkout date.
    rows=frappe.db.sql("""
        SELECT e.name cart,e.ticket_id,c.name charge
        FROM `tabExternal POS Charge` e
        JOIN `tabFolio Charge` c ON c.idempotency_key=e.name AND c.parent=e.folio
        JOIN `tabFolio` f ON f.name=c.parent AND f.property=e.property
        WHERE e.property=%(property)s AND c.posting_date BETWEEN %(day)s AND %(last)s
          AND COALESCE(e.posnext_cart_json,'')<>''
          AND (e.ticket_id LIKE 'POSNEXT-ROOM-%%' OR e.ticket_id LIKE 'POSNEXT-FINAL-ROOM-%%')
        ORDER BY c.posting_date,e.name
    """,params,as_dict=True)
    counts=Counter(r.cart for r in rows)
    seen=set(claimed)
    for row in rows:
        if counts[row.cart]!=1:
            if not any(z["cart"]==row.cart for z in result["issues"]):
                result["issues"].append(dict(cart=row.cart,reason="مرجع تحميل مكرر"))
            continue
        cart=frappe.get_doc("External POS Charge",row.cart);charge=frappe.get_doc("Folio Charge",row.charge)
        marks=frappe.get_all("Kamra Posting Record",filters={"company":company,"source_property":prop,
             "source_key":source_key(company,prop,"folio-charge:"+charge.name)},
             fields=["review_reason","sales_invoice","payment_entry","status"],limit_page_length=2)
        if len(marks)!=1 or not marks[0].sales_invoice or marks[0].sales_invoice in seen:
            result["issues"].append(dict(cart=row.cart,reason="فاتورة ذمة غير منفردة أو سبق تصنيفها"));continue
        mark=marks[0];inv=frappe.get_doc("Sales Invoice",mark.sales_invoice)
        seen.add(inv.name);result["claimed"].add(inv.name)
        gl=_invoice_gl(company,inv.name)
        credit=None;credit_gl=None
        if mark.status=="Cancelled" and inv.docstatus==1:
            correction=frappe.get_all("POSNext Room Cart Correction",filters={
                "site":frappe.local.site,"company":company,"property":prop,"ticket":cart.ticket_id,
                "folio":cart.folio,"original_charge":charge.name,"original_invoice":inv.name,
                "operation":"paid","status":"Posted"},fields=["credit_invoice","refund_entry","reversal_row",
                  "original_hash","amount","approved_by","cash_confirmed_by"],limit_page_length=2) if frappe.db.exists("DocType","POSNext Room Cart Correction") else []
            if (len(correction)==1 and correction[0].credit_invoice and correction[0].refund_entry
                    and correction[0].credit_invoice not in seen and correction[0].original_hash==cart.posnext_cart_hash
                    and money(correction[0].amount)==money(cart.amount)
                    and correction[0].approved_by and correction[0].cash_confirmed_by==correction[0].approved_by):
                cr=correction[0]
                return_marks=frappe.get_all("Kamra Posting Record",filters={"company":company,"source_property":prop,
                    "source_key":source_key(company,prop,"room-return:"+charge.name),"status":"Posted",
                    "sales_invoice":cr.credit_invoice},pluck="name",limit_page_length=2)
                reversal=frappe.get_all("Folio Charge",filters={"parent":cart.folio,"reversal_of":charge.name},
                    fields=["name","total","posting_date"],limit_page_length=2)
                if (len(return_marks)==len(reversal)==1 and reversal[0].name==cr.reversal_row and
                    money(reversal[0].total)==-money(charge.total) and str(reversal[0].posting_date)==str(charge.posting_date)):
                    credit=frappe.get_doc("Sales Invoice",cr.credit_invoice)
                    credit_gl=_invoice_gl(company,credit.name)
                    seen.add(credit.name);result["claimed"].add(credit.name)
        try:
            verified,issue=inspect_one(cart,charge,mark,inv,gl,credit,credit_gl)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
            verified,issue=None,"بيانات الترحيل غير مكتملة؛ يلزم التدقيق"
        if verified and verified["cancelled"]:
            reversals=frappe.get_all("Folio Charge",filters={"parent":cart.folio,"reversal_of":charge.name},
                fields=["total","gst_amount","posting_date"],limit_page_length=2)
            if (len(reversals)!=1 or money(reversals[0].total)!=-money(charge.total)
                    or money(reversals[0].gst_amount)!=0 or str(reversals[0].posting_date)!=str(charge.posting_date)):
                issue="إلغاء الفاتورة لا يطابق عكس تحميل حساب النزيل"
        if issue:result["issues"].append(dict(cart=row.cart,reason=issue))
        else:result["rows"].append(verified);result["verified_revenue"]+=verified["revenue"]
    if result["issues"]:result["state"]="review"
    return result


def merge_room_revenue(sales, posts, report):
    """Add only verified new invoice revenue, never tenders or outflows."""
    for row in report["rows"]:
        if row["cancelled"]:
            continue
        sales[row["sector"]][0]+=row["count"]
        sales[row["sector"]][1]+=row["revenue"]
        posts[row["sector"]]+=row["revenue"]
