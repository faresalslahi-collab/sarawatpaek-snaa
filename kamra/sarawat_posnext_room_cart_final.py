"""Final-only POSNext room cart, with one native folio/invoice transaction.

This is a DIFFERENT acceptance path from the completed fixed laundry ticket.
Do not expose this to Official. A second integration app must explicitly consume
``posting_payload`` during the native folio hook or the whole write rolls back.
"""
from collections import Counter
from decimal import Decimal
import json
from hashlib import sha256

import frappe
from kamra.sarawat_posnext_room_contract import quote_cart, exact, CENT, QTY, TICKET
from kamra.sarawat_posnext_room_charge_final import SITE, PROPERTY, COMPANY, RESERVATION, GUEST, GUEST_NAME, FOLIO, deny

# Grocery profile and user are deliberately new independent synthetic fixtures;
# do not reuse the prior Administrator's open shift to prove cashier authority.
PROFILES = {
    "POSNEXT-TEST-GROCERY-ROOM-20270102": ("posnext-grocery-room-test-20270102@example.com", "4116-01", "SP-05"),
    "POSNEXT-TEST-SHISHA-20270102": ("posnext-shisha-test-20270102@example.com", "4115-01", "SP-04"),
    "POSNEXT-TEST-LAUNDRY-TENDERS-20270102": ("posnext-tenders-test-20270102@example.com", "4117-01", "SP-07"),
}
# The only stock items available to the new grocery trial are explicitly synthetic.
GROCERY_ITEMS = {"POSNEXT-ROOM-TEST-STOCK-20270102", "POSNEXT-TEST-SERVICE-20270102"}
FLAG = "sarawat_posnext_room_cart"
# Separate ordinary-cash witness; the prior Jaib folio remains intentionally
# protected by the native integration's fixture-wide guard. No general stay
# search or real guest is admitted. Only these two service profiles may use
# the new exact synthetic tuple; existing grocery proof stays on old fixture.
CASH_RESERVATION = "RES-2027-00001"
CASH_GUEST = "G-02040"
CASH_GUEST_NAME = "UAT-POSNEXT-CASH-20270102 اختبار تحصيل الاستقبال فقط"
CASH_FOLIO = "FOLIO-2027-02043"
CASH_PROFILES = frozenset({"POSNEXT-TEST-SHISHA-20270102", "POSNEXT-TEST-LAUNDRY-TENDERS-20270102"})


def _fixture(profile, reservation):
    if reservation == RESERVATION and profile in PROFILES:
        return GUEST, GUEST_NAME, FOLIO
    if reservation == CASH_RESERVATION and profile in CASH_PROFILES:
        return CASH_GUEST, CASH_GUEST_NAME, CASH_FOLIO
    deny("الإقامة ليست من بيانات تجربة Final المعتمدة لهذا المنفذ.")


def _money(n):
    return exact(n or 0, CENT)


def _same(a, b):
    return str(a or "") == str(b or "")


def _scope(profile, shift, reservation, ticket, lock=False):
    cfg = PROFILES.get(profile)
    if (frappe.local.site != SITE or not cfg or frappe.session.user != cfg[0]
            or not isinstance(ticket, str) or not TICKET.fullmatch(ticket)):
        deny("تحميل السلة متاح لمستخدمي الاختبار المحددين وإقامة Final الاصطناعية فقط.")
    guest_id, guest_name, folio_id = _fixture(profile, reservation)
    from pos_next.coexistence import require_profile, require_shift, ledger_mapping
    from kamra.settings import get_setting
    from kamra.erpnext_bridge import gl_posting_on
    from kamra.business_date import get_business_date
    from kamra_erpnext_integration.folio_binding import for_folio, cutover_excludes_reservation
    if (frappe.conf.get("kamra_finance_company") != COMPANY or frappe.conf.get("kamra_finance_property") != PROPERTY
            or frappe.get_all("Property", pluck="name", limit_page_length=2) != [PROPERTY]
            or frappe.conf.get("kamra_native_pos_room_enabled") != 1
            or frappe.conf.get("kamra_finance_draft_api_enabled") == 1 or gl_posting_on(PROPERTY)
            or get_setting(PROPERTY, "room_charge_whatsapp")):
        deny("مسار الترحيل المالي والإشعارات غير صالح للاختبار.")
    p = require_profile(profile, COMPANY)
    if lock:
        frappe.db.get_value("Company", COMPANY, "name", for_update=True)
        frappe.db.get_value("POS Opening Shift", shift, "name", for_update=True)
    require_shift(shift, p.name, COMPANY)
    if frappe.get_all("POS Opening Shift", filters={"pos_profile":profile,"company":COMPANY,"user":cfg[0],"docstatus":1,"status":"Open"}, pluck="name", limit_page_length=2) != [shift]:
        deny("يلزم أصل وردية اختبار واحدة مفتوحة للمستخدم والمنفذ.")
    income, center = ledger_mapping(p)
    if (p.currency != "YER" or not p.selling_price_list
            or frappe.db.get_value("Account",income,"account_number") != cfg[1]
            or frappe.db.get_value("Cost Center",center,"cost_center_number") != cfg[2]
            or frappe.db.get_value("Property",PROPERTY,"currency") != "YER"
            or frappe.db.get_value("Company",COMPANY,"default_currency") != "YER"):
        deny("خريطة الإيراد أو العملة غير مطابقة للمنفذ.")
    pl = frappe.db.get_value("Price List",p.selling_price_list,["enabled","selling","currency"],as_dict=True)
    if not pl or not pl.enabled or not pl.selling or pl.currency!="YER":
        deny("قائمة بيع فعالة بالريال اليمني مطلوبة.")
    res = frappe.db.get_value("Reservation",reservation,["name","property","guest","guest_name","status","room","room_charges_allowed","company","group_booking"],as_dict=True,for_update=lock)
    if (not res or res.name!=reservation or res.property!=PROPERTY or res.guest!=guest_id or res.guest_name!=guest_name
            or res.status!="Checked In" or not res.room or res.company or res.group_booking
            or not res.room_charges_allowed or cutover_excludes_reservation(PROPERTY,reservation)
            or frappe.db.get_value("Room",res.room,"property")!=PROPERTY):
        deny("النزيل الاصطناعي غير متاح للتحميل.")
    guest=frappe.db.get_value("Guest",guest_id,["full_name","phone","email"],as_dict=True)
    if not guest or guest.full_name!=guest_name or guest.phone or guest.email:
        deny("النزيل الاصطناعي يجب ألا يحتوي على بيانات تواصل.")
    if lock:
        frappe.db.get_value("Folio",folio_id,"name",for_update=True)
    folio=frappe.get_doc("Folio",folio_id)
    if (frappe.get_all("Folio", filters={"reservation":reservation,"property":PROPERTY,"folio_type":"Guest","status":"Open"}, pluck="name",limit_page_length=2)!=[folio_id]):
        deny("يلزم حساب نزيل اصطناعي مفتوح وفريد.")
    if (folio.reservation!=reservation or folio.property!=PROPERTY or folio.guest!=guest_id
            or folio.folio_type!="Guest" or folio.status!="Open" or folio.get("company")
            or folio.get("group_booking") or folio.get("bill_to_name")):
        deny("حساب النزيل الاصطناعي غير مطابق.")
    binding=for_folio(folio,persist=False)
    if not binding or binding.get("company")!=COMPANY or binding.get("property")!=PROPERTY or not binding.get("customer"):
        deny("عميل الذمة المعتمد غير متوفر.")
    ctx=dict(site=SITE,property=PROPERTY,company=COMPANY,user=cfg[0],profile=profile,shift=shift,
             reservation=reservation,folio=folio_id,business_date=str(get_business_date(PROPERTY)),ticket=ticket)
    return p,res,folio,binding,income,center,cfg,ctx


def _price_resolver(p,cfg,day):
    from pos_next.coexistence import _allowed_item
    def resolve(code,uom):
        if cfg[1]=="4116-01" and code not in GROCERY_ITEMS:
            deny("صنف البقالة ليس من بيانات الاختبار الاصطناعي.")
        details=_allowed_item(p,code)
        item=frappe.get_doc("Item",code)
        if details.is_stock_item and (item.has_serial_no or item.has_batch_no):
            deny("أصناف الدفعات والأرقام المتسلسلة تحتاج اختبارًا مستقلًا.")
        factor=1 if uom==item.stock_uom else None
        if factor is None:
            matches=[r.conversion_factor for r in item.uoms if r.uom==uom]
            if len(matches)!=1:
                deny("وحدة الصنف غير محددة بدقة.")
            factor=matches[0]
        prices=frappe.get_all("Item Price",filters={"item_code":code,"price_list":p.selling_price_list,"uom":uom,"currency":"YER"},fields=["price_list_rate","valid_from","valid_upto","customer","supplier","batch_no"],limit_page_length=51)
        valid=[r for r in prices if not (r.customer or r.supplier or r.batch_no)
               and (not r.valid_from or str(r.valid_from)<=day) and (not r.valid_upto or str(r.valid_upto)>=day)]
        if len(prices)>50 or len(valid)!=1:
            deny("يلزم سعر بيع واحد صالح بتاريخ التشغيل لكل وحدة.")
        return dict(rate=valid[0].price_list_rate,conversion_factor=factor,stock=bool(details.is_stock_item),stock_uom=item.stock_uom)
    return resolve


def _request(items):
    if isinstance(items,str):
        items=frappe.parse_json(items)
    return items


def _quote(scope,items):
    p,res,folio,binding,income,center,cfg,ctx=scope
    try:
        q=quote_cart(_request(items),_price_resolver(p,cfg,ctx["business_date"]),cfg[1],cfg[2],p.warehouse,ctx)
    except ValueError as exc:
        deny(str(exc))
    # Store exact names/codes chosen by server, never accept these from browser.
    q["income_account"],q["cost_center"],q["selling_price_list"]=income,center,p.selling_price_list
    q.pop("fingerprint")
    q["fingerprint"]=sha256(json.dumps(q,ensure_ascii=False,sort_keys=True,separators=(",", ":")).encode()).hexdigest()
    return q


def _existing(scope,key,items):
    p,res,folio,binding,income,center,cfg,ctx=scope
    if not frappe.db.exists("External POS Charge",key):
        return None
    rec=frappe.get_doc("External POS Charge",key)
    if not rec.get("posnext_cart_json") or not rec.get("posnext_cart_hash"):
        deny("هذا المرجع ليس مرجع سلة POSNext.")
    stored=json.loads(rec.posnext_cart_json)
    canonical={k:v for k,v in stored.items() if k!="fingerprint"}
    fingerprint=sha256(json.dumps(canonical,ensure_ascii=False,sort_keys=True,separators=(",", ":")).encode()).hexdigest()
    from kamra.sarawat_posnext_room_contract import clean_request
    if (rec.posted_by!=ctx["user"] or rec.outlet_name!=p.name or rec.ticket_id!=ctx["ticket"]
            or rec.folio!=ctx["folio"] or rec.reservation!=ctx["reservation"] or rec.posnext_shift!=ctx["shift"]
            or rec.posnext_cart_hash!=stored.get("fingerprint") or fingerprint!=stored.get("fingerprint")
            or _money(rec.amount)!=_money(stored["amount"])
            or {k:v for k,v in stored["context"].items() if k!="business_date"}!={k:v for k,v in ctx.items() if k!="business_date"}
            or clean_request(_request(items))!=clean_request([{k:r[k] for k in ("item_code","uom","qty")} for r in stored["items"]])):
        deny("مرجع التحميل مستخدم سابقًا لسلة أو وردية أخرى.")
    return stored


def _description(q):
    detail="، ".join(f"{r['item_code']} ×{r['qty']}" for r in q["items"])
    return ("POSNext Final | "+detail+" | "+q["context"]["ticket"])[:180]


def posting_payload(folio,charge,company,binding):
    """Called exclusively by the native ERPNext integration folio hook.

    Flag is set only within our guarded server request, never from an RPC argument.
    The persisted audit record binds the exact charge key and canonical cart.
    If an unrelated charge arrives during this flag, fail rather than fallback.
    """
    q=frappe.flags.get(FLAG)
    if q is None:
        return None
    ctx=q["context"]
    from kamra.pos_interface import _charge_name
    key=_charge_name(PROPERTY,ctx["ticket"])
    _, _, allowed_folio = _fixture(ctx["profile"], ctx["reservation"])
    if (frappe.local.site!=SITE or ctx["site"]!=SITE or ctx["company"]!=COMPANY or ctx["property"]!=PROPERTY
            or PROFILES[ctx["profile"]]!=(ctx["user"],q["account_code"],q["center_code"])
            or (ctx["reservation"]==CASH_RESERVATION and q["stock"]) or company.name!=COMPANY
            or ctx["folio"]!=allowed_folio or folio.name!=allowed_folio or folio.property!=PROPERTY
            or folio.reservation!=ctx["reservation"] or binding.get("company")!=COMPANY or not binding.get("customer")
            or charge.get("idempotency_key")!=key or not _same(charge.posting_date,ctx["business_date"])
            or charge.charge_type!=q["charge_type"] or str(charge.transaction_code)!=q["transaction_code"]
            or _money(charge.total)!=_money(q["amount"]) or _money(charge.gst_amount)!=0):
        deny("سطر السلة لا يطابق مرجع الترحيل.")
    rec=frappe.get_doc("External POS Charge",key)
    if (rec.property!=PROPERTY or rec.reservation!=ctx["reservation"] or rec.folio!=allowed_folio
            or rec.posted_by!=ctx["user"] or rec.outlet_name!=ctx["profile"] or rec.posnext_shift!=ctx["shift"]
            or rec.posnext_cart_hash!=q["fingerprint"] or json.loads(rec.posnext_cart_json)!=q
            or _money(rec.amount)!=_money(q["amount"])):
        deny("سجل تدقيق السلة غير مطابق.")
    expense=None
    if q["stock"]:
        expense=frappe.db.get_value("Account",{"company":COMPANY,"account_number":"5111","disabled":0,"is_group":0,"root_type":"Expense"},"name")
        wh=frappe.get_doc("Warehouse",q["stock"][0]["warehouse"])
        if not expense or wh.company!=COMPANY or wh.disabled or wh.is_group or any(r["warehouse"]!=wh.name for r in q["stock"]):
            deny("حساب التكلفة أو مخزن الاختبار غير مطابق.")
    items=[]
    for row in q["items"]:
        item=dict(item_code=row["item_code"],qty=row["qty"],uom=row["uom"],conversion_factor=row["conversion_factor"],rate=row["rate"],
                  income_account=q["income_account"],cost_center=q["cost_center"])
        if row["stock"]:
            item.update(warehouse=row["warehouse"],expense_account=expense)
        items.append(item)
    return dict(update_stock=int(bool(q["stock"])),selling_price_list=q["selling_price_list"],items=items,taxes=[])


def _cash_replay_proof(folio, inv, total, outstanding, binding):
    """Read-only proof for payments on the separate Final cash witness only.

    The original Jaib fixture remains untouched. A settled marker by itself
    never proves that an earlier room cart can be replayed safely.
    """
    from kamra_erpnext_integration.pos_posting_review import source_key
    if folio.name != CASH_FOLIO or folio.reservation != CASH_RESERVATION:
        deny("إعادة إثبات قبض السلة متاحة لشاهد النقد الاصطناعي المنفصل فقط.")
    links = frappe.get_all("Payment Entry Reference", filters={
        "reference_doctype":"Sales Invoice", "reference_name":inv.name,
        "parenttype":"Payment Entry", "parentfield":"references", "docstatus":1,
    }, fields=["parent","allocated_amount"], limit_page_length=101)
    if not links or len(links)>100 or len({r.parent for r in links})!=len(links):
        deny("مراجع تسوية السلة غير منفردة أو غير متاحة.")
    allocated=Decimal(0)
    for link in links:
        applied=_money(link.allocated_amount)
        pe=frappe.get_doc("Payment Entry",link.parent)
        if (applied<=0 or pe.docstatus!=1 or pe.company!=COMPANY or pe.payment_type!="Receive"
                or pe.party_type!="Customer" or pe.party!=binding["customer"] or pe.paid_from!=inv.debit_to
                or _money(pe.paid_amount)!=_money(pe.received_amount) or _money(pe.unallocated_amount)!=0):
            deny("سند القبض لا يطابق ذمة السلة.")
        refs=[r for r in pe.references if r.reference_doctype=="Sales Invoice" and r.reference_name==inv.name]
        if len(refs)!=1 or _money(refs[0].allocated_amount)!=applied:
            deny("تخصيص السند للفاتورة غير مطابق.")
        markers=frappe.get_all("Kamra Posting Record",filters={"company":COMPANY,"source_property":PROPERTY,"payment_entry":pe.name,"status":"Posted"},fields=["source_key","review_reason"],limit_page_length=2)
        if len(markers)!=1 or not (markers[0].review_reason or "").startswith("Folio receipt: "):
            deny("لم يثبت مرجع قبض واحد مرتبط بحساب النزيل.")
        txn=frappe.get_doc("Cashier Transaction",markers[0].review_reason.removeprefix("Folio receipt: "))
        till=frappe.get_doc("Cashier Session",txn.session)
        accounts=(frappe.conf.get("kamra_native_room_receipt_accounts") or {}).get("cashiers") or {}
        if (markers[0].source_key!=source_key(COMPANY,PROPERTY,"folio-receipt:"+txn.name)
                or txn.folio!=folio.name or txn.property!=PROPERTY or txn.kind!="Payment" or txn.mode!="Cash"
                or txn.get("pos_order") or txn.get("outlet") or _money(txn.amount)!=_money(pe.paid_amount)
                or not _same(txn.business_date,pe.posting_date) or till.property!=PROPERTY or till.user!=txn.posted_by
                or till.get("outlet") or accounts.get(till.cashier)!=pe.paid_to):
            deny("حركة الصندوق لا تطابق سند قبض حساب النزيل.")
        gl=frappe.get_all("GL Entry",filters={"company":COMPANY,"voucher_type":"Payment Entry","voucher_no":pe.name,"is_cancelled":0},fields=["account","debit","credit","posting_date"],limit_page_length=101)
        dr=cr=Decimal(0)
        for row in gl:
            d,c=_money(row.debit),_money(row.credit)
            if not _same(row.posting_date,pe.posting_date) or min(d,c)<0 or (d and c):
                deny("قيد القبض غير مطابق.")
            if row.account==pe.paid_to and not c: dr+=d
            elif row.account==inv.debit_to and not d: cr+=c
            else: deny("قيد القبض يحتوي حسابًا غير الصندوق والذمة.")
        if len(gl)>100 or dr!=_money(pe.paid_amount) or cr!=dr:
            deny("لم يتوازن قيد الصندوق والذمة.")
        if frappe.db.exists("Stock Ledger Entry",{"voucher_type":"Payment Entry","voucher_no":pe.name,"is_cancelled":0}):
            deny("لا يجوز أن يغير قبض السلة المخزون.")
        allocated+=applied
    if allocated!=total-outstanding:
        deny("مجموع تخصيصات القبض لا يطابق رصيد الفاتورة.")


def _proof(folio,key,q,binding,replay=False):
    from kamra_erpnext_integration.pos_posting_review import source_key
    ctx=q["context"]
    _, _, allowed_folio = _fixture(ctx["profile"],ctx["reservation"])
    if (ctx["site"]!=SITE or ctx["property"]!=PROPERTY or ctx["company"]!=COMPANY
            or PROFILES[ctx["profile"]]!=(ctx["user"],q["account_code"],q["center_code"])
            or (ctx["reservation"]==CASH_RESERVATION and q["stock"])
            or ctx["folio"]!=allowed_folio or folio.name!=allowed_folio or folio.reservation!=ctx["reservation"]):
        deny("إثبات السلة لا يطابق حساب التجربة المعتمد.")
    charge=[r for r in folio.charges if r.get("idempotency_key")==key]
    if len(charge)!=1:
        deny("مرجع السلة ليس سطر تحميل واحدًا.")
    row=charge[0]
    total=_money(q["amount"])
    if (row.charge_type!=q["charge_type"] or str(row.transaction_code)!=q["transaction_code"] or not _same(row.posting_date,ctx["business_date"])
            or _money(row.amount)!=total or _money(row.total)!=total or _money(row.gst_amount)!=0):
        deny("سطر حساب النزيل غير مطابق.")
    entries=frappe.get_all("Folio Ledger Entry",filters={"folio":folio.name,"source_doctype":"Folio Charge","source_name":row.name},fields=["debit","credit","ledger","transaction_code","business_date"],limit_page_length=2)
    if (len(entries)!=1 or entries[0].ledger!="Guest" or _money(entries[0].debit)!=total
            or _money(entries[0].credit)!=0 or str(entries[0].transaction_code)!=q["transaction_code"] or not _same(entries[0].business_date,ctx["business_date"])):
        deny("دفتر النزيل لا يطابق السلة.")
    markers=frappe.get_all("Kamra Posting Record",filters={"company":COMPANY,"source_property":PROPERTY,"source_key":source_key(COMPANY,PROPERTY,"folio-charge:"+row.name)},fields=["name","sales_invoice","status","payment_entry"],limit_page_length=2)
    if len(markers)!=1 or markers[0].status not in (("Invoiced","Posted") if replay else ("Invoiced",)) or not markers[0].sales_invoice or markers[0].payment_entry:
        deny("لم يثبت ترحيل فاتورة واحدة دون قبض.")
    inv=frappe.get_doc("Sales Invoice",markers[0].sales_invoice)
    if frappe.get_all("Sales Invoice",filters={"company":COMPANY,"remarks":"Kamra folio charge: "+row.name,"docstatus":1},pluck="name",limit_page_length=2)!=[inv.name]:
        deny("مرجع الفاتورة غير منفرد في ERPNext.")
    if (inv.docstatus!=1 or inv.company!=COMPANY or inv.customer!=binding["customer"] or inv.is_pos
            or bool(inv.update_stock)!=bool(q["stock"]) or inv.get("payments") or inv.get("posa_pos_opening_shift")
            or _money(inv.grand_total)!=total or _money(inv.total_taxes_and_charges)!=0
            or (not replay and _money(inv.outstanding_amount)!=total) or not _same(inv.posting_date,ctx["business_date"])):
        deny("فاتورة الذمة غير مطابقة للسلة.")
    outstanding=_money(inv.outstanding_amount)
    if outstanding<0 or outstanding>total or (markers[0].status=="Posted")!=(outstanding==0):
        deny("حالة ترحيل الذمة لا تطابق رصيدها.")
    if replay and outstanding!=total:
        _cash_replay_proof(folio,inv,total,outstanding,binding)
    wanted=Counter((r["item_code"],r["uom"],exact(r["qty"],QTY),exact(r["conversion_factor"],QTY),_money(r["rate"]),_money(r["amount"])) for r in q["items"])
    actual=Counter((r.item_code,r.uom,exact(r.qty,QTY),exact(r.conversion_factor,QTY),_money(r.rate),_money(r.amount)) for r in inv.items)
    if wanted!=actual or any(r.income_account!=q["income_account"] or r.cost_center!=q["cost_center"] for r in inv.items):
        deny("أصناف أو أبعاد الفاتورة مختلفة.")
    stock=frappe.get_all("Stock Ledger Entry",filters={"voucher_type":"Sales Invoice","voucher_no":inv.name,"is_cancelled":0},fields=["item_code","warehouse","actual_qty","stock_value_difference","posting_date","qty_after_transaction"],limit_page_length=100)
    quantities=Counter(); cost=Decimal(0)
    for entry in stock:
        qty=exact(entry.actual_qty,QTY)
        val=_money(entry.stock_value_difference)
        if qty>=0 or val>=0 or exact(entry.qty_after_transaction,QTY)<0 or not _same(entry.posting_date,ctx["business_date"]):
            deny("حركة المخزون ليست صرفًا مرة واحدة.")
        quantities[(entry.item_code,entry.warehouse)]-=qty
        cost-=val
    if quantities!=Counter({(r["item_code"],r["warehouse"]):exact(r["qty"],QTY) for r in q["stock"]}) or (bool(cost)!=bool(q["stock"])) or any(exact(frappe.db.get_value("Bin",{"item_code":item,"warehouse":warehouse},"actual_qty") or 0,QTY)<0 for item,warehouse in quantities):
        deny("كمية أو تكلفة المخزون غير مطابقة للسلة.")
    gl=frappe.get_all("GL Entry",filters={"company":COMPANY,"voucher_type":"Sales Invoice","voucher_no":inv.name,"is_cancelled":0},fields=["account","debit","credit","cost_center","party_type","party","against_voucher_type","against_voucher","posting_date"],limit_page_length=100)
    net=Counter(); counts=Counter()
    for entry in gl:
        number=frappe.db.get_value("Account",entry.account,"account_number")
        allowed={"1310",q["account_code"]}|({"5111","1410"} if q["stock"] else set())
        if number not in allowed or not _same(entry.posting_date,ctx["business_date"]): deny("حساب أو تاريخ غير مصرح في قيد السلة.")
        if number in (q["account_code"],"5111") and entry.cost_center!=q["cost_center"]: deny("مركز التكلفة غير مطابق.")
        if number=="1310" and (entry.account!=inv.debit_to or entry.party_type!="Customer" or entry.party!=binding["customer"] or entry.against_voucher_type!="Sales Invoice" or entry.against_voucher!=inv.name or entry.cost_center not in (None,"",q["cost_center"])): deny("قيد الذمة غير مطابق.")
        dr,cr=_money(entry.debit),_money(entry.credit)
        if min(dr,cr)<0 or (dr and cr) or (number in ("1310","5111") and cr) or (number in (q["account_code"],"1410") and dr): deny("اتجاه قيد السلة غير مطابق.")
        net[number]+=dr-cr; counts[number]+=1
    expected=Counter({"1310":total,q["account_code"]:-total})
    if q["stock"]: expected.update({"5111":cost,"1410":-cost})
    if dict(net)!=dict(expected) or not all(counts.values()): deny("قيد الإيراد والذمة والتكلفة غير متوازن.")
    return dict(invoice=inv.name,folio=folio.name,reservation=ctx["reservation"],amount=q["amount"],folio_balance=str(folio.balance),business_date=ctx["business_date"],ticket_id=ctx["ticket"],fingerprint=q["fingerprint"],stock_cost=str(cost),charge_row=row.name,duplicate=replay)


@frappe.whitelist(methods=["POST"])
def preview(profile,shift,reservation,ticket,items):
    scope=_scope(profile,shift,reservation,ticket)
    from kamra.pos_interface import _charge_name
    key=_charge_name(PROPERTY,ticket)
    existing=_existing(scope,key,items)
    if existing:
        return {**_proof(scope[2],key,existing,scope[3],replay=True),"already_posted":True}
    q=_quote(scope,items)
    return {"folio":scope[2].name,"reservation":scope[1].name,"guest":scope[1].guest_name,"room":frappe.db.get_value("Room",scope[1].room,"room_number"),"balance_before":str(scope[2].balance),"amount":q["amount"],"fingerprint":q["fingerprint"],"ticket_id":ticket,"business_date":q["context"]["business_date"],"items":q["items"]}


@frappe.whitelist(methods=["POST"])
def post(profile,shift,reservation,ticket,items,confirmed_fingerprint):
    scope=_scope(profile,shift,reservation,ticket,lock=True)
    from kamra.pos_interface import _charge_name
    key=_charge_name(PROPERTY,ticket)
    existing=_existing(scope,key,items)
    if existing:
        if existing["fingerprint"]!=confirmed_fingerprint: deny("بصمة السلة السابقة مختلفة.")
        return _proof(scope[2],key,existing,scope[3],replay=True)
    q=_quote(scope,items)
    if q["fingerprint"]!=confirmed_fingerprint:
        deny("تغيرت السلة أو السعر أو تاريخ التشغيل؛ أعد المعاينة دون إعادة مرجع معتمد.")
    savepoint="sarawat_posnext_room_cart"
    frappe.db.savepoint(savepoint)
    old_mute=frappe.flags.get("kamra_mute_webhooks")
    old_flag=frappe.flags.get(FLAG)
    if old_flag is not None: deny("سلة أخرى قيد الترحيل.")
    try:
        rec=frappe.get_doc(dict(doctype="External POS Charge",name=key,property=PROPERTY,ticket_id=ticket,outlet_name=profile,posted_by=q["context"]["user"],reservation=scope[1].name,room=scope[1].room,folio=scope[2].name,charge_type=q["charge_type"],description=_description(q),amount=q["amount"],is_alcohol=0,posnext_shift=shift,posnext_cart_hash=q["fingerprint"],posnext_cart_json=json.dumps(q,ensure_ascii=False,sort_keys=True)))
        rec.insert(ignore_permissions=True)
        frappe.flags.kamra_mute_webhooks=True
        frappe.flags[FLAG]=q
        from kamra.api import _check_charge_amount_and_tax,_post_folio_charge
        from kamra.authz import act_as
        from kamra.install import AGENT_EMAIL
        _check_charge_amount_and_tax(PROPERTY,float(q["amount"]),0)
        with act_as(AGENT_EMAIL):
            _post_folio_charge(scope[2].name,q["charge_type"],_description(q),float(q["amount"]),gst_rate=0,posting_date=q["context"]["business_date"],reservation=scope[1].name,levy=0,rate_is_final=True,key=key)
        updated=frappe.get_doc("Folio",scope[2].name)
        proof=_proof(updated,key,q,scope[3])
        if len(updated.payments)!=len(scope[2].payments) or _money(updated.balance)-_money(scope[2].balance)!=_money(q["amount"]): deny("رصيد النزيل أو القبض تغير بشكل غير مطابق.")
        rec.db_set("balance_after",updated.balance,update_modified=False)
        return proof
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
    finally:
        frappe.flags.kamra_mute_webhooks=old_mute
        frappe.flags[FLAG]=old_flag
