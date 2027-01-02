"""New opt-in release route for POSNext room-cart posting.

Not exposed to RPC yet. Existing Final acceptance APIs and their native hook
are unchanged. Do not wire this candidate before the new posting-hook,
mutation guard, and live isolated acceptance have been reviewed.
"""
from hashlib import sha256
import json

import frappe

from kamra.sarawat_posnext_room_contract import clean_request, quote_release_cart
from kamra.sarawat_posnext_room_release_policy import CONFIG_KEY, authorize, need, ScopeError
from kamra.sarawat_posnext_room_release_scope import BoundScope, resolve_scope
from kamra.sarawat_posnext_room_release_proof import money, same, leaf_account, prove

FLAG="sarawat_posnext_room_cart_release_v2"


def _canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))

def _fingerprint(q):
    return sha256(_canonical({k:v for k,v in q.items() if k!="fingerprint"}).encode()).hexdigest()

def _request(items):
    return frappe.parse_json(items) if isinstance(items,str) else items

def _price_resolver(bound):
    from pos_next.coexistence import _allowed_item
    def resolve(code,uom):
        s=bound.policy
        details=_allowed_item(bound.profile,code)
        item=frappe.get_doc("Item",code)
        if s.mode=="live":
            need(not code.startswith(("POSNEXT-TEST-","POSNEXT-ROOM-TEST-","UAT-")))
        if details.is_stock_item:
            need(not item.has_serial_no and not item.has_batch_no)
            if s.mode=="synthetic":
                need(code.startswith(("POSNEXT-TEST-","POSNEXT-ROOM-TEST-","UAT-")))
        factor=1 if uom==item.stock_uom else None
        if factor is None:
            factors=[r.conversion_factor for r in item.uoms if r.uom==uom]
            need(len(factors)==1)
            factor=factors[0]
        day=bound.context["business_date"]
        prices=frappe.get_all("Item Price",filters=dict(item_code=code,price_list=s.price_list,uom=uom,currency="YER"),
             fields=["price_list_rate","valid_from","valid_upto","customer","supplier","batch_no"],limit_page_length=51)
        valid=[r for r in prices if not (r.customer or r.supplier or r.batch_no)
               and (not r.valid_from or str(r.valid_from)<=day) and (not r.valid_upto or str(r.valid_upto)>=day)]
        need(len(prices)<=50 and len(valid)==1)
        return dict(rate=valid[0].price_list_rate,conversion_factor=factor,stock=bool(details.is_stock_item),
                    stock_uom=item.stock_uom)
    return resolve

def _description(q):
    # Reserve space for the immutable reference even for a long cart.
    ticket=q["context"]["ticket"]
    detail="، ".join(f"{r['item_code']} ×{r['qty']}" for r in q["items"])
    return "POSNext | "+detail[:max(0,180-len(ticket)-13)]+" | "+ticket

def _quote(bound,items):
    from kamra.settings import get_setting
    from kamra.api import _check_charge_amount_and_tax, _resolve_charge_gst
    s=bound.policy
    q=quote_release_cart(_request(items),_price_resolver(bound),s,bound.context)
    q.update(income_account=bound.income,cost_center=bound.center,selling_price_list=s.price_list,
             room=bound.reservation.room,guest=bound.reservation.guest,customer=bound.binding["customer"])
    q["fingerprint"]=_fingerprint(q)
    total=money(q["amount"])
    limit=money(get_setting(s.property,"pos_room_charge_limit"))
    need(limit>=0 and (not limit or total<=limit))
    _check_charge_amount_and_tax(s.property,float(total),0)
    # Refuse rather than silently bypass any nonzero native tax configuration.
    need(money(_resolve_charge_gst(s.property,q["charge_type"],_description(q),0,0))==0)
    return q

def _validated_record(bound,key,q):
    ctx=q["context"];s=bound.policy
    rec=frappe.get_doc("External POS Charge",key)
    need(rec.name==key and rec.property==s.property and rec.outlet_name==s.profile and rec.posted_by==s.user
         and rec.ticket_id==ctx["ticket"] and rec.reservation==ctx["reservation"] and rec.folio==ctx["folio"]
         and rec.room==q["room"] and rec.posnext_shift==ctx["shift"] and rec.charge_type==q["charge_type"]
         and not rec.is_alcohol and money(rec.amount)==money(q["amount"])
         and rec.posnext_cart_hash==q["fingerprint"]==_fingerprint(q)
         and json.loads(rec.posnext_cart_json)==q)
    return rec

def _scope_matches(bound,q,*,replay=False):
    ctx=q["context"];current=bound.context;s=bound.policy
    ignored={"business_date"} if replay else set()
    need({k:v for k,v in ctx.items() if k not in ignored} ==
         {k:v for k,v in current.items() if k not in ignored}
         and q["account_code"]==s.income_code and q["center_code"]==s.center_code
         and q["income_account"]==bound.income and q["cost_center"]==bound.center
         and q["selling_price_list"]==s.price_list
         and q["room"]==bound.reservation.room and q["guest"]==bound.reservation.guest
         and q["customer"]==bound.binding["customer"]
         and all(r["warehouse"]==s.warehouse for r in q["stock"])
         and (not q["stock"] or s.income_code=="4116-01"))

def _existing(bound,key,items):
    if not frappe.db.exists("External POS Charge",key):
        return None
    record=frappe.get_doc("External POS Charge",key)
    need(record.posnext_cart_json and record.posnext_cart_hash)
    q=json.loads(record.posnext_cart_json)
    _scope_matches(bound,q,replay=True)
    _validated_record(bound,key,q)
    need(clean_request(_request(items))==clean_request([{k:r[k] for k in ("item_code","uom","qty")} for r in q["items"]]))
    return q

def posting_payload(folio,charge,company,binding):
    """Native hook only: a server-local BoundScope and snapshot, never RPC data."""
    state=frappe.flags.get(FLAG)
    if state is None:
        return None
    need(isinstance(state,dict) and set(state)=={"bound","quote","key"})
    bound=state["bound"];q=state["quote"];key=state["key"]
    need(isinstance(bound,BoundScope))
    ctx=q["context"];s=bound.policy
    from kamra.pos_interface import _charge_name
    need(authorize(frappe.conf.get(CONFIG_KEY),frappe.local.site,s.profile,s.user,ctx["ticket"])==s
         and key==_charge_name(s.property,ctx["ticket"]) and company.name==s.company
         and folio.name==ctx["folio"] and folio.reservation==ctx["reservation"] and folio.guest==q["guest"]
         and folio.property==s.property and binding.get("company")==s.company
         and binding.get("property")==s.property and binding.get("customer")==q["customer"]
         and charge.get("idempotency_key")==key and charge.reservation==ctx["reservation"]
         and not charge.get("source_pos_order") and not charge.get("reversal_of") and not charge.get("corrects_row")
         and same(charge.posting_date,ctx["business_date"]) and charge.charge_type==q["charge_type"]
         and str(charge.transaction_code)==q["transaction_code"]
         and money(charge.total)==money(q["amount"]) and money(charge.gst_amount)==0)
    _scope_matches(bound,q)
    _validated_record(bound,key,q)
    expense=None
    if q["stock"]:
        expense=leaf_account(s.company,"5111","Expense")
        wh=frappe.get_doc("Warehouse",s.warehouse)
        need(wh.company==s.company and not wh.disabled and not wh.is_group)
    lines=[]
    for row in q["items"]:
        line=dict(item_code=row["item_code"],qty=row["qty"],uom=row["uom"],conversion_factor=row["conversion_factor"],
                  rate=row["rate"],income_account=q["income_account"],cost_center=q["cost_center"])
        if row["stock"]:
            need(row["warehouse"]==s.warehouse and expense)
            line.update(warehouse=s.warehouse,expense_account=expense)
        lines.append(line)
    return dict(update_stock=int(bool(q["stock"])),selling_price_list=s.price_list,items=lines,taxes=[])

def _preview(profile,shift,reservation,room,ticket,items):
    from kamra.pos_interface import _charge_name
    bound=resolve_scope(profile,shift,reservation,room,ticket)
    key=_charge_name(bound.policy.property,ticket)
    old=_existing(bound,key,items)
    if old:
        return {**prove(bound.folio,key,old,bound.binding,replay=True),"already_posted":True}
    q=_quote(bound,items)
    return dict(reservation=reservation,room=room,folio=bound.folio.name,amount=q["amount"],
                fingerprint=q["fingerprint"],ticket_id=ticket,business_date=bound.context["business_date"],
                items=[{k:r[k] for k in ("item_code","uom","qty","rate","amount")} for r in q["items"]])

def _post(profile,shift,reservation,room,ticket,items,confirmed_fingerprint):
    from kamra.pos_interface import _charge_name
    from kamra.api import _post_folio_charge
    from kamra.authz import act_as
    from kamra.install import AGENT_EMAIL
    bound=resolve_scope(profile,shift,reservation,room,ticket,lock=True)
    s=bound.policy;key=_charge_name(s.property,ticket)
    old=_existing(bound,key,items)
    if old:
        need(old["fingerprint"]==confirmed_fingerprint)
        return prove(bound.folio,key,old,bound.binding,replay=True)
    q=_quote(bound,items)
    need(q["fingerprint"]==confirmed_fingerprint)
    need(frappe.flags.get(FLAG) is None and frappe.flags.get("sarawat_posnext_room_cart") is None)
    # A distinct native-hook capability flag is required before any mutation:
    # a mismatched integration deployment must fail at the gate, not fall
    # through to the default native service invoice.
    from kamra_erpnext_integration.native_cash import POSNEXT_ROOM_CART_RELEASE_VERSION
    need(POSNEXT_ROOM_CART_RELEASE_VERSION==2)
    savepoint="sarawat_posnext_room_release_v2"
    frappe.db.savepoint(savepoint)
    old_mute=frappe.flags.get("kamra_mute_webhooks")
    old_flag=frappe.flags.get(FLAG)
    def payment_snapshot(doc):
        return [(r.name,str(r.amount),r.get("mode"),r.get("reference"),r.get("payment_kind")) for r in doc.payments]
    before_payments=payment_snapshot(bound.folio)
    before_balance=money(bound.folio.balance)
    before_charges=len(bound.folio.charges)
    try:
        rec=frappe.get_doc(dict(doctype="External POS Charge",name=key,property=s.property,ticket_id=ticket,
            outlet_name=profile,posted_by=s.user,reservation=reservation,room=room,folio=bound.folio.name,
            charge_type=q["charge_type"],description=_description(q),amount=q["amount"],is_alcohol=0,posnext_shift=shift,
            posnext_cart_hash=q["fingerprint"],posnext_cart_json=_canonical(q)))
        rec.insert(ignore_permissions=True)
        frappe.flags.kamra_mute_webhooks=True
        frappe.flags[FLAG]=dict(bound=bound,quote=q,key=key)
        with act_as(AGENT_EMAIL):
            _post_folio_charge(bound.folio.name,q["charge_type"],_description(q),float(q["amount"]),gst_rate=0,
                               posting_date=bound.context["business_date"],reservation=reservation,levy=0,
                               rate_is_final=True,key=key)
        updated=frappe.get_doc("Folio",bound.folio.name)
        result=prove(updated,key,q,bound.binding)
        need(len(updated.charges)==before_charges+1 and payment_snapshot(updated)==before_payments
             and money(updated.balance)-before_balance==money(q["amount"]))
        rec.db_set("balance_after",updated.balance,update_modified=False)
        return result
    except Exception:
        frappe.db.rollback(save_point=savepoint)
        raise
    finally:
        frappe.flags.kamra_mute_webhooks=old_mute
        frappe.flags[FLAG]=old_flag
