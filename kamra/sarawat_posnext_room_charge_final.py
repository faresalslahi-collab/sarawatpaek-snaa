"""Controlled end-to-end POSNext room-charge acceptance, on isolated Final only.

One previously created synthetic stay and one non-stock laundry ticket. The
cashier is authorized by the POSNext profile and own open shift; no new broad
PMS role is granted. Kamra's existing folio writer and native ERPNext bridge
are the only financial writers. No POSNext Sales Invoice/payment is created.
"""
from decimal import Decimal, InvalidOperation
import frappe

SITE = "sarawatpark-final.frappe.cloud"
PROPERTY = "فندق ومنتجع السروات بارك"
COMPANY = "sarawatpark"
USER = "posnext-tenders-test-20270102@example.com"
PROFILE = "POSNEXT-TEST-LAUNDRY-TENDERS-20270102"
SHIFT = "POSA-OS-27-0000004"
RESERVATION = "RES-2026-00116"
GUEST = "G-02012"
GUEST_NAME = "UAT-SRW-POS-20261228 اختبار نقاط البيع فقط"
FOLIO = "FOLIO-2026-02016"
ITEM = "SRW-LDR-015"
TICKET = "POSNEXT-FINAL-LAUNDRY-ROOM-20270102-01"
DESCRIPTION = "اختبار Final POSNext مغسلة - منشفة ×1"
CHARGE_TYPE = "Laundry"


def deny(reason):
    frappe.throw(reason, frappe.PermissionError)


def amount(n):
    try:
        v = Decimal(str(n))
        if not v.is_finite() or v != v.quantize(Decimal(".01")):
            raise ValueError
        return v
    except (InvalidOperation,ValueError,TypeError):
        deny("المبلغ غير صالح للاختبار.")


def _context(profile, shift, reservation, lock=False):
    if (frappe.local.site != SITE or frappe.session.user != USER
            or profile != PROFILE or shift != SHIFT or reservation != RESERVATION):
        deny("هذه التجربة محصورة بمستخدم المغسلة والإقامة الاصطناعية على Final.")
    from pos_next.coexistence import require_profile, require_shift, ledger_mapping, _allowed_item
    from kamra.settings import get_setting
    from kamra.erpnext_bridge import gl_posting_on
    from kamra_erpnext_integration.folio_binding import for_folio, cutover_excludes_reservation
    if (frappe.conf.get("kamra_finance_company") != COMPANY or frappe.conf.get("kamra_finance_property") != PROPERTY
            or frappe.get_all("Property", pluck="name", limit_page_length=2) != [PROPERTY]
            or frappe.conf.get("kamra_native_pos_room_enabled") != 1
            or frappe.conf.get("kamra_finance_draft_api_enabled") == 1 or gl_posting_on(PROPERTY)):
        deny("مسار الترحيل المالي الموحد غير مثبت أو يوجد مسار منافس.")
    if get_setting(PROPERTY, "room_charge_whatsapp"):
        deny("إشعارات تحميل الغرفة مفعلة؛ الاختبار متوقف لمنع إرسال رسالة.")
    p = require_profile(profile, COMPANY)
    require_shift(shift, p.name, p.company)
    if p.currency != "YER" or not p.selling_price_list:
        deny("عملة أو قائمة تسعير المنفذ غير صالحة.")
    income, center = ledger_mapping(p)
    if (frappe.db.get_value("Account", income, "account_number") != "4117-01"
            or frappe.db.get_value("Cost Center", center, "cost_center_number") != "SP-07"):
        deny("حساب ومركز إيراد المغسلة غير مطابقين.")
    mapping = (frappe.conf.get("kamra_native_folio_services") or {}).get("3000") or {}
    if (mapping.get("income_account") != income or mapping.get("cost_center") != center
            or not mapping.get("item_code") or not mapping.get("selling_price_list")):
        deny("ربط معاملة الغسيل 3000 في ERPNext غير مطابق للمغسلة.")
    details = _allowed_item(p, ITEM)
    if details.is_stock_item or details.item_group != "أصناف المغسلة":
        deny("الاختبار لخدمة مغسلة غير مخزنية فقط.")
    if lock:
        # Match the native folio posting hook's company lock before the folio.
        frappe.db.get_value("Company", COMPANY, "name", for_update=True)
    res = frappe.db.get_value("Reservation", reservation,
        ["name","property","guest","guest_name","status","room","room_charges_allowed","company","group_booking"],
        as_dict=True, for_update=lock)
    if (not res or res.property != PROPERTY or res.guest != GUEST or res.guest_name != GUEST_NAME
            or res.status != "Checked In" or not res.room or res.company or res.group_booking
            or not res.room_charges_allowed or cutover_excludes_reservation(PROPERTY, reservation)):
        deny("الإقامة الاصطناعية ليست نزيلًا نشطًا ومصرحًا بالتحميل.")
    guest = frappe.db.get_value("Guest",GUEST,["full_name","phone","email"],as_dict=True)
    if not guest or guest.full_name != GUEST_NAME or guest.phone or guest.email:
        deny("الاختبار يتطلب نزيلًا اصطناعيًا دون أي وسيلة تواصل.")
    if frappe.db.get_value("Room",res.room,"property") != PROPERTY:
        deny("الغرفة لا تتبع العقار.")
    if lock:
        frappe.db.get_value("Folio", FOLIO, "name", for_update=True)
    folio = frappe.get_doc("Folio", FOLIO)
    if (folio.reservation != reservation or folio.property != PROPERTY or folio.guest != GUEST
            or folio.folio_type != "Guest" or folio.status != "Open" or folio.get("company")
            or folio.get("group_booking") or folio.get("bill_to_name")):
        deny("حساب النزيل الاصطناعي غير مطابق أو مغلق.")
    binding = for_folio(folio, persist=False)
    if (not binding or binding.get("company") != COMPANY or binding.get("property") != PROPERTY
            or not binding.get("customer")):
        deny("الربط المالي المعتمد لحساب النزيل غير متوفر.")
    if frappe.db.get_value("Property", PROPERTY, "currency") != "YER":
        deny("عملة المنشأة غير مطابقة.")
    from frappe.utils import nowdate
    stock_uom = frappe.db.get_value("Item",ITEM,"stock_uom")
    if stock_uom != "حبة":
        deny("وحدة الخدمة غير مطابقة.")
    prices = frappe.get_all("Item Price", filters={"item_code":ITEM,"price_list":p.selling_price_list,
        "uom":stock_uom,"currency":"YER"}, fields=["price_list_rate","valid_from","valid_upto","customer","supplier","batch_no"],
        limit_page_length=50)
    day = str(nowdate())
    valid=[r for r in prices if not (r.customer or r.supplier or r.batch_no)
           and (not r.valid_from or str(r.valid_from)<=day) and (not r.valid_upto or str(r.valid_upto)>=day)]
    if len(valid)!=1:
        deny("سعر خدمة المغسلة غير محدد بدقة في قائمة الأسعار.")
    rate=amount(valid[0].price_list_rate)
    if rate != Decimal("300"):
        deny("سعر الخدمة التجريبية تغير؛ لا تسجل مبلغًا غير معتمد.")
    return p, res, folio, binding, income, center, rate


def _proof(folio, key, income, center, binding, rate):
    """Verify one native folio line, guest ledger and ERPNext invoice/GL before commit."""
    from kamra_erpnext_integration.pos_posting_review import source_key
    lines=[x for x in folio.charges if x.get("idempotency_key")==key]
    if len(lines)!=1:
        deny("مرجع التحميل غير مطابق لسطر واحد.")
    line=lines[0]
    if (line.charge_type != CHARGE_TYPE or str(line.transaction_code)!="3000"
            or amount(line.total)!=rate or amount(line.amount)!=rate or amount(line.gst_amount or 0)!=0):
        deny("سطر إيراد المغسلة أو الضريبة غير مطابق.")
    entries=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge","source_name":line.name},
        fields=["debit","credit","ledger","transaction_code","business_date"],limit_page_length=2)
    if (len(entries)!=1 or entries[0].ledger!="Guest" or str(entries[0].transaction_code)!="3000"
            or amount(entries[0].debit)!=rate or amount(entries[0].credit or 0)!=0):
        deny("دفتر النزيل لا يحتوي على قيد تحميل واحد مطابق.")
    marker_key=source_key(COMPANY,PROPERTY,"folio-charge:"+line.name)
    markers=frappe.get_all("Kamra Posting Record",filters={"company":COMPANY,"source_property":PROPERTY,"source_key":marker_key},
        fields=["name","sales_invoice","status"],limit_page_length=2)
    if len(markers)!=1 or markers[0].status!="Invoiced" or not markers[0].sales_invoice:
        deny("لم يثبت ترحيل المبلغ مرة واحدة إلى ERPNext.")
    inv=frappe.get_doc("Sales Invoice",markers[0].sales_invoice)
    if (inv.company!=COMPANY or inv.docstatus!=1 or inv.customer!=binding["customer"]
            or inv.is_pos or inv.update_stock or inv.get("payments") or inv.get("posa_pos_opening_shift")
            or amount(inv.grand_total)!=rate or amount(inv.outstanding_amount)!=rate or amount(inv.total_taxes_and_charges or 0)!=0
            or any(r.income_account!=income or r.cost_center!=center for r in inv.items)):
        deny("فاتورة ERPNext الناتجة ليست ذمة نزيل صافية مطابقة.")
    gl=frappe.get_all("GL Entry",filters={"company":COMPANY,"voucher_type":"Sales Invoice","voucher_no":inv.name,"is_cancelled":0},
        fields=["account","debit","credit","cost_center","party_type","party","against_voucher_type","against_voucher","posting_date"],limit_page_length=10)
    ar=inv.debit_to
    # Native reference ACC-SINV-2026-00093 (same folio, transaction 3000):
    # ERPNext records receivables on balance sheet with no cost center and
    # the income row with SP-07. Never accept an unrelated cost center or
    # absent customer/invoice link on the receivable.
    if (not ar or frappe.db.get_value("Account",ar,"account_number")!="1310"
            or len(gl)!=2
            or any(row.account not in (ar,income) or str(row.posting_date)!=str(line.posting_date) for row in gl)
            or any(row.cost_center!=center for row in gl if row.account==income)
            or any((row.cost_center not in (None,"",center) or row.party_type!="Customer"
                    or row.party!=binding["customer"] or row.against_voucher_type!="Sales Invoice"
                    or row.against_voucher!=inv.name) for row in gl if row.account==ar)
            or sum(amount(row.debit or 0) for row in gl if row.account==ar)!=rate
            or sum(amount(row.credit or 0) for row in gl if row.account==income)!=rate
            or sum(amount(row.credit or 0) for row in gl if row.account==ar)!=0
            or sum(amount(row.debit or 0) for row in gl if row.account==income)!=0
            or frappe.db.exists("Stock Ledger Entry",{"voucher_no":inv.name})):
        deny("قيد الإيراد والمدين أو المخزون غير مطابق.")
    return {"folio":folio.name,"reservation":RESERVATION,"amount":str(rate),"folio_balance":str(folio.balance),
            "business_date":str(line.posting_date),"invoice":inv.name,"ticket_id":TICKET,"charge_row":line.name}


@frappe.whitelist(methods=["POST"])
def preview(profile, shift, reservation):
    _,res,folio,binding,income,center,rate=_context(profile,shift,reservation)
    from kamra.pos_interface import _charge_name
    key=_charge_name(PROPERTY,TICKET)
    if frappe.db.exists("External POS Charge",key):
        proof=_proof(folio,key,income,center,binding,rate)
        return {**proof,"already_posted":True,"guest":GUEST_NAME,"item":"منشفة"}
    return {"reservation":reservation,"folio":folio.name,"guest":GUEST_NAME,
            "item":"منشفة","qty":1,"amount":str(rate),"balance_before":str(folio.balance),
            "room":frappe.db.get_value("Room",res.room,"room_number"),"ticket_id":TICKET}


@frappe.whitelist(methods=["POST"])
def post(profile, shift, reservation, confirmed_amount):
    _,res,folio,binding,income,center,rate=_context(profile,shift,reservation,lock=True)
    if amount(confirmed_amount)!=rate:
        deny("السعر المعروض لم يعد مطابقًا.")
    from kamra.pos_interface import _charge_name
    key=_charge_name(PROPERTY,TICKET)
    # Scope, test ticket identity, immutable guest+item+amount, and source lock
    # are checked before every read and write; same ticket replays only proof.
    if frappe.db.exists("External POS Charge",key):
        rec=frappe.get_doc("External POS Charge",key)
        if (rec.posted_by!=USER or rec.reservation!=RESERVATION or rec.folio!=FOLIO
                or rec.ticket_id!=TICKET or rec.charge_type!=CHARGE_TYPE or amount(rec.amount)!=rate
                or rec.outlet_name!=PROFILE or rec.description!=DESCRIPTION):
            deny("مرجع التحميل مستخدم مسبقًا بمواصفات مختلفة.")
        return {**_proof(folio,key,income,center,binding,rate),"duplicate":True}
    savepoint="sarawat_posnext_room_final"
    frappe.db.savepoint(savepoint)
    old_mute=frappe.flags.get("kamra_mute_webhooks")
    try:
        rec=frappe.get_doc({"doctype":"External POS Charge","name":key,"property":PROPERTY,
            "ticket_id":TICKET,"outlet_name":PROFILE,"posted_by":USER,"reservation":RESERVATION,
            "room":res.room,"charge_type":CHARGE_TYPE,"description":DESCRIPTION,"amount":str(rate),"is_alcohol":0})
        rec.insert(ignore_permissions=True)
        # Explicitly mute per-request external webhooks (never change site settings).
        # Guest identity has no contact; native room-charge WhatsApp setting is off.
        frappe.flags.kamra_mute_webhooks=True
        from kamra.api import _check_charge_amount_and_tax,_post_folio_charge
        from kamra.authz import act_as
        from kamra.install import AGENT_EMAIL
        _check_charge_amount_and_tax(PROPERTY,float(rate),0)
        with act_as(AGENT_EMAIL):
            _post_folio_charge(FOLIO,CHARGE_TYPE,DESCRIPTION,float(rate),gst_rate=0,
                reservation=RESERVATION,levy=0,rate_is_final=True,key=key)
        updated=frappe.get_doc("Folio",FOLIO)
        proof=_proof(updated,key,income,center,binding,rate)
        rec.db_set({"folio":FOLIO,"balance_after":updated.balance},update_modified=False)
        return {**proof,"duplicate":False}
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
    finally:
        frappe.flags.kamra_mute_webhooks=old_mute
