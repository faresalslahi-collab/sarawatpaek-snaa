"""Internal Sarawat website-only, request-only exact campaign pricing.

Never expose this context manager as an RPC. General staff pricing permissions
stay unchanged. Integration validates its restricted service and enters act_as
before opening this narrow context. Default off; exact site and principal.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation
import re
import frappe

PROP = "فندق ومنتجع السروات بارك"
COMPANY = "sarawatpark"
SITES = {
    "sarawatpark-final.frappe.cloud": ("synthetic", "SARAWAT-UAT-"),
    "sarawatpark-official.nvi.frappe.cloud": ("live", "SARAWAT-LIVE-"),
}
CODES = frozenset("DBL TWN TRP DLUX MSUT LSUT PMJ-A PMJ-B PMJ-C VMJ-A VMJ-B VMJ-C VMJ-G".split())
ACTIVE = ContextVar("sarawat_campaign_price_context", default=None)

def _deny():
    frappe.throw("Campaign price is not authorized.", frappe.PermissionError)

def _integer(v):
    try:
        n = Decimal(str(v))
        if not n.is_finite() or n != n.to_integral_value() or n <= 0 or n > 99999999:
            raise ValueError
        return int(n)
    except (ValueError, TypeError, InvalidOperation):
        _deny()

def _scope(prop):
    site = getattr(frappe.local, "site", None)
    cfg = frappe.conf.get("kamra_sarawat_campaign_price")
    if site not in SITES or not isinstance(cfg, dict):
        _deny()
    mode, prefix = SITES[site]
    user = frappe.session.user
    if not (type(cfg.get("enabled")) is int and cfg["enabled"] == 1
            and cfg.get("site") == site and cfg.get("mode") == mode
            and cfg.get("property") == prop == PROP == frappe.conf.get("kamra_finance_property")
            and cfg.get("company") == COMPANY == frappe.conf.get("kamra_finance_company")
            and cfg.get("delegate") == user and user not in {"Administrator", "Guest", ""}
            and frappe.db.get_value("User", user, "enabled")):
        _deny()
    roles = set(frappe.get_roles(user))
    if "Front Desk" not in roles or roles - {"Front Desk", "Desk User", "All", "Guest", "Website User"}:
        _deny()
    if mode == "synthetic" and (frappe.conf.get("disable_scheduler") != 1
            or frappe.conf.get("mute_emails") != 1 or frappe.conf.get("sarawat_guest_wa_mode") != "test"):
        _deny()
    return prefix

def _date(v):
    return date.fromisoformat(str(v))

def _night_values(first, last, total):
    count = (_date(last) - _date(first)).days
    if not 1 <= count <= 4:
        _deny()
    amount, remainder = divmod(total, count)
    if amount <= 0:
        _deny()
    return {str(_date(first) + timedelta(days=i)): amount + int(i < remainder) for i in range(count)}

@contextmanager
def website_price(*, property, room_type, first, last, reference, guests, base_total, offered, create_request):
    """Grant a private exact amount for this one quote/request, not a user role."""
    prefix = _scope(property)
    if ACTIVE.get() is not None or not isinstance(reference, str) or not re.fullmatch(prefix + r"[A-F0-9]{24}", reference):
        _deny()
    code = frappe.db.get_value("Room Type", {"name": room_type, "property": property}, "room_type_code")
    if code not in CODES:
        _deny()
    if prefix == "SARAWAT-LIVE-":
        # Official campaign continues until management disables the existing scope.
        if _date(first) < datetime.now(ZoneInfo("Asia/Aden")).date():
            _deny()
    elif not (date(2026, 12, 1) <= _date(first) <= date(2026, 12, 31) and _date(last) <= date(2027,1,1)):
        _deny()
    base, total, guests = _integer(base_total), _integer(offered), _integer(guests)
    if guests > 100 or total * 100 < base * 35 or total > base:
        _deny()
    prices = _night_values(first, last, total)
    ctx = (property, room_type, str(first), str(last), reference, guests, prices, bool(create_request))
    token = ACTIVE.set(ctx)
    try:
        yield [{"date": k, "price": v} for k, v in prices.items()]
    finally:
        ACTIVE.reset(token)

def permits_nights(property, room_type, first, last, supplied):
    ctx = ACTIVE.get()
    if ctx is None:
        return False
    _scope(property)
    from kamra.pricing import normalize_night_prices
    typed = normalize_night_prices(supplied, first, last)
    if ctx[:4] != (property, room_type, str(first), str(last)) or typed != {k:Decimal(v) for k,v in ctx[6].items()}:
        _deny()
    return True

def guard_pending_campaign(doc):
    """Never accept a previously recorded campaign request at the wrong price.
    Only inspect the persisted pending Website record; never trust a new note.
    Native availability and status rules still run after this check.
    """
    site = getattr(frappe.local, "site", None)
    if site not in SITES or doc.is_new():
        return
    old = doc.get_doc_before_save()
    if not old or old.get("property") != PROP or old.get("source") != "Website" or old.get("status") != "Requested":
        return
    prefix = SITES[site][1]
    ref = old.get("idempotency_key")
    if not isinstance(ref, str) or not re.fullmatch(prefix + r"[A-F0-9]{24}", ref):
        return
    if doc.get("status") not in ("Requested", "Confirmed"):
        return  # native decline path remains unchanged
    pattern = re.compile(r"CAMPAIGN \| " + re.escape(ref) + r" \| [a-f0-9]{64} \| offer ([1-9][0-9]{0,7}) YER \| preference (?:arrival|deposit|transfer) \| reception review; no payment")
    def offers(d):
        return [m.group(1) for row in d.get("instructions") or [] if (m:=pattern.fullmatch(str(row.instruction or "")))]
    old_offers = offers(old)
    if len(old_offers) != 1 or offers(doc) != old_offers:
        _deny()
    if doc.get("status") == "Confirmed" and _integer(old.get("amount_after_tax")) != _integer(old_offers[0]):
        frappe.throw("Campaign offer and reservation total do not match. Review the request before confirming.")
    def scalar(d,k):
        return str(d.get(k) or "")
    fields = ("property","source","idempotency_key","room_type","guest","check_in_date","check_out_date",
              "planned_check_in_time","planned_check_out_time","adults","children","auto_price",
              "amount_after_tax","amount_before_tax","tax_amount","discount_amount","rate_lock_key","quote_snapshot",
              "reception_tariff","reception_discount_amount","rate_plan","voucher","agreed_rate","company","group_booking")
    if any(scalar(doc,k)!=scalar(old,k) for k in fields):
        _deny()
    def price_rows(d):
        keys=("stay_date","rate","gst_rate","meal_amount","hand_price","demand_premium_pct","reception_discount_amount")
        return [tuple(str(row.get(k) or "") for k in keys) for row in d.get("night_rates") or []]
    if price_rows(doc)!=price_rows(old):
        _deny()

def guard_new_reservation(doc):
    """The context may affect ONE new unassigned Requested Website reservation."""
    ctx = ACTIVE.get()
    if ctx is None:
        guard_pending_campaign(doc)
        return False
    p, rt, first, last, ref, guests, prices, create_request = ctx
    _scope(p)
    if not (create_request and doc.is_new() and doc.property == p and doc.room_type == rt
        and str(doc.check_in_date) == first and str(doc.check_out_date) == last
        and doc.get("idempotency_key") == ref and doc.get("source") == "Website"
        and doc.get("status") == "Requested" and not doc.get("room")
        and int(doc.get("adults") or 0) == guests and not int(doc.get("children") or 0)
        and not int(doc.get("auto_price") or 0)):
        _deny()
    prohibited = ("reception_tariff", "reception_discount_amount", "agreed_rate",
                  "rate_plan", "voucher", "company", "group_booking", "channel", "ota_ref",
                  "meal_plan", "addons", "over_capacity_charge", "pets", "levy_exempt")
    if any(doc.get(k) for k in prohibited):
        _deny()
    rows = doc.get("night_rates") or []
    actual = {str(r.stay_date):_integer(r.get("hand_price")) for r in rows}
    if len(rows) != len(prices) or actual != prices:
        _deny()
    return True
