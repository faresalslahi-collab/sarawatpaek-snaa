"""Read-only retail finance statement on ERPNext posting dates, not PMS audit dates."""
from collections import defaultdict
from decimal import Decimal

import frappe
from frappe.utils import getdate, today

from kamra.authz import assert_property_access
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_retail import FINAL_SITE
from kamra.sarawat_posnext_retail import collect, MAPPING
from kamra.sarawat_posnext_room_revenue import collect as collect_room

no_cache=1

def fmt(n):
    return f"{Decimal(str(n)) :,.2f}".rstrip("0").rstrip(".")

def get_context(context):
    if frappe.local.site not in (FINAL_SITE, OFFICIAL) or frappe.session.user=="Guest":
        frappe.throw("هذا التقرير خاص بإدارة السروات.",frappe.PermissionError)
    frappe.only_for("System Manager")
    assert_property_access(PROPERTY)
    company=frappe.conf.get("kamra_finance_company")
    if company!="sarawatpark" or frappe.conf.get("kamra_finance_property")!=PROPERTY:
        frappe.throw("ربط الشركة بالفندق غير مؤكد.",frappe.PermissionError)
    current=getdate(today())
    first=getdate(frappe.form_dict.get("from_date") or current)
    last=getdate(frappe.form_dict.get("to_date") or first)
    if first>last or last>current or (last-first).days>366:
        frappe.throw("اختر فترة صحيحة لا تتجاوز 367 يومًا وحتى تاريخ اليوم.")
    report=collect({"company":company,"property":PROPERTY,"day":first,"last":last})
    groups={label:{"sales":0,"revenue":Decimal(0),"paid":Decimal(0),"refund":Decimal(0)}
            for label,_ in MAPPING.values()}
    accounts=defaultdict(lambda:{"paid":Decimal(0),"refund":Decimal(0)})
    for row in report["rows"]:
        g=groups[row["sector"]]
        g["sales"]+=row["count"]
        g["revenue"]+=row["revenue"]
        for p in row["payment"]:
            key="refund" if p["amount"]<0 else "paid"
            a=abs(p["amount"])
            g[key]+=a
            accounts[p["account"]][key]+=a
    room_report=collect_room({"company":company,"property":PROPERTY,"day":first,"last":last},report["claimed"])
    room_groups={label:{"revenue":Decimal(0),"returned":Decimal(0),"count":0,"cancelled":0} for label,_ in MAPPING.values()}
    for row in room_report["rows"]:
        group=room_groups[row["sector"]]
        group["revenue"]+=row["revenue"];group["returned"]+=row.get("returned",0)
        group["count"]+=row["count"];group["cancelled"]+=int(row["cancelled"])
    context.room_report=room_report
    context.room_groups=room_groups
    context.combined_revenue=report["verified_revenue"]+room_report["verified_revenue"]
    context.room_verified=report["state"]=="verified" and room_report["state"]=="verified"
    context.no_cache=1
    context.show_sidebar=False
    context.report=report
    context.groups=groups
    context.accounts=dict(accounts)
    context.totals={k:sum((g[k] for g in groups.values()),Decimal(0)) for k in ("sales","revenue","paid","refund")}
    context.first=str(first)
    context.last=str(last)
    context.current=str(current)
    context.fmt=fmt
    context.is_test=frappe.local.site==FINAL_SITE
