"""Trusted database adapter for the disabled-by-default release policy.

No whitelisted actions and no writes. This module is a release candidate
until native posting, rollback and correction tests also pass.
"""
from dataclasses import dataclass

import frappe

from kamra.sarawat_posnext_room_release_policy import (
    CONFIG_KEY, ScopeError, authorize, need, string, validate_profile, validate_stay,
)

@dataclass
class BoundScope:
    policy: object
    profile: object
    reservation: object
    folio: object
    binding: dict
    income: str
    center: str
    context: dict


def _one(doctype, filters, expected=None):
    names = frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=2)
    need(len(names) == 1 and (expected is None or names[0] == expected))
    return names[0]


def _resolve_profile(profile, shift, ticket, *, lock=False):
    """Authorize profile, property, exact assigned operator and current shift."""
    from kamra.authz import assert_property_access, restricted_properties
    from kamra.business_date import get_business_date
    from kamra.erpnext_bridge import gl_posting_on
    from kamra.settings import get_setting
    from pos_next.coexistence import require_profile, require_shift, ledger_mapping

    user = frappe.session.user
    s = authorize(frappe.conf.get(CONFIG_KEY), frappe.local.site, profile, user, ticket)
    need(string(shift))
    need(frappe.db.get_value("User", user, "enabled") == 1)
    # Require explicit native property permissions, even when the site's
    # general permission mode would otherwise permit the user everywhere.
    need(restricted_properties(user) == {s.property})
    _one("User Permission",{"user":user,"allow":"Property","for_value":s.property,
                              "apply_to_all_doctypes":1})
    assert_property_access(s.property)
    need(frappe.conf.get("kamra_finance_company") == s.company
         and frappe.conf.get("kamra_finance_property") == s.property
         and frappe.conf.get("kamra_native_pos_room_enabled") == 1
         and frappe.conf.get("kamra_finance_draft_api_enabled") != 1
         and not gl_posting_on(s.property)
         and not get_setting(s.property, "room_charge_whatsapp"))
    _one("Property", {"name": s.property}, s.property)
    if lock:
        need(frappe.db.get_value("Property", s.property, "name", for_update=True) == s.property)
        need(frappe.db.get_value("Company", s.company, "name", for_update=True) == s.company)
        need(frappe.db.get_value("POS Profile", profile, "name", for_update=True) == profile)
        need(frappe.db.get_value("POS Opening Shift", shift, "name", for_update=True) == shift)

    p = require_profile(profile, s.company)
    _one("POS Next Settings", {"pos_profile": profile, "enabled": 1})
    _one("POS Opening Shift", {"pos_profile":profile, "company":s.company,
                               "user":user, "docstatus":1, "status":"Open"}, shift)
    opening = require_shift(shift, p.name, s.company)
    income, center = ledger_mapping(p)
    validate_profile(s, dict(
        name=p.name, company=p.company, currency=p.currency, warehouse=p.warehouse,
        price_list=p.selling_price_list, item_groups=[r.item_group for r in p.get("item_groups", [])],
        income_code=frappe.db.get_value("Account",income,"account_number"),
        center_code=frappe.db.get_value("Cost Center",center,"cost_center_number"),
        enabled=not bool(p.disabled), user_assigned=True, shift_count=1,
        shift_user=opening.user, shift_profile=opening.pos_profile, shift_company=opening.company,
        shift_open=opening.docstatus==1 and opening.status=="Open"))
    wh=frappe.db.get_value("Warehouse",s.warehouse,["company","is_group","disabled"],as_dict=True)
    pl=frappe.db.get_value("Price List",s.price_list,["selling","enabled","currency"],as_dict=True)
    need(wh and wh.company==s.company and not wh.disabled and not wh.is_group
         and pl and pl.selling==1 and pl.enabled==1 and pl.currency=="YER"
         and frappe.db.get_value("Property",s.property,"currency")=="YER"
         and frappe.db.get_value("Company",s.company,"default_currency")=="YER")
    # An explicitly configured native date, never the calendar fallback.
    business_date=str(frappe.db.get_value("Property",s.property,"business_date") or "")
    need(business_date and str(get_business_date(s.property)) == business_date)

    return s,p,income,center,business_date


def resolve_scope(profile, shift, reservation, room, ticket, *, lock=False):
    """Resolve exact room/stay after verifying operator, profile and shift."""
    from kamra_erpnext_integration.folio_binding import for_folio, cutover_excludes_reservation
    need(string(reservation) and string(room))
    s,p,income,center,business_date=_resolve_profile(profile,shift,ticket,lock=lock)
    user=s.user

    # A cashier may only request a particular room AND reservation. No
    # unbounded list, guest-name query, or contact info returned to the UI.
    res=frappe.db.get_value("Reservation",reservation,
        ["name","property","guest","guest_name","status","room","room_charges_allowed","company","group_booking"],
        as_dict=True,for_update=lock)
    need(res and res.property==s.property and res.status=="Checked In" and res.room==room
         and res.room_charges_allowed==1 and not res.company and not res.group_booking)
    _one("Reservation",{"property":s.property,"room":room,"status":"Checked In"},reservation)
    room_property=frappe.db.get_value("Room",room,"property")
    need(room_property==s.property)
    guest=frappe.db.get_value("Guest",res.guest,["full_name","phone","email"],as_dict=True)
    need(guest and guest.full_name==res.guest_name)
    synthetic = bool(guest.full_name and guest.full_name.startswith("UAT-")
                     and not guest.phone and not guest.email)
    if s.mode=="live":
        # Never let data copied from Final become a first live sale.
        need(not str(guest.full_name or "").startswith(("UAT-","POSNEXT-TEST-")))
    folio_id=_one("Folio",{"reservation":reservation,"property":s.property,"folio_type":"Guest","status":"Open"})
    if lock:
        need(frappe.db.get_value("Folio",folio_id,"name",for_update=True)==folio_id)
    folio=frappe.get_doc("Folio",folio_id)
    binding=for_folio(folio,persist=False)
    need(binding and not folio.get("company") and not folio.get("billed_company")
         and not folio.get("bill_to_name") and not folio.get("group_booking"))
    validate_stay(s,reservation,room,dict(
        reservation=res.name,property=res.property,room=res.room,room_property=room_property,
        status=res.status,charges_allowed=res.room_charges_allowed==1,
        company_booking=res.company,group_booking=res.group_booking,
        cutover_excluded=bool(cutover_excludes_reservation(s.property,reservation)),open_guest_folios=1,
        guest=res.guest,folio=folio.name,folio_property=folio.property,folio_reservation=folio.reservation,
        folio_guest=folio.guest,folio_status=folio.status,folio_type=folio.folio_type,
        folio_bill_to=folio.get("bill_to_name"),folio_group=folio.get("group_booking"),
        binding_company=binding.get("company"),binding_property=binding.get("property"),
        binding_customer=binding.get("customer"),business_date=business_date,synthetic=synthetic))
    context=dict(site=s.site,property=s.property,company=s.company,user=user,profile=profile,
                 shift=shift,reservation=reservation,folio=folio.name,business_date=business_date,ticket=ticket)
    return BoundScope(s,p,res,folio,binding,income,center,context)


def lookup_exact_room(profile, shift, room_number, ticket):
    """One in-house room by exact door number, no guest/contact enumeration.

    Authorization runs before looking up any room or reservation. Recheck
    full scope for the selected unique stay to close a stale lookup gap.
    """
    s,_,_,_,_=_resolve_profile(profile,shift,ticket)
    need(string(room_number) and len(room_number)<=32)
    room=_one("Room",{"property":s.property,"room_number":room_number})
    filters={"property":s.property,"room":room,"status":"Checked In"}
    if s.mode=="synthetic":
        filters["name"]=["in",list(s.test_reservations)]
    res=_one("Reservation",filters)
    bound=resolve_scope(profile,shift,res,room,ticket)
    return dict(room=room,room_number=room_number,reservation=res,folio=bound.folio.name,
                business_date=bound.context["business_date"])
