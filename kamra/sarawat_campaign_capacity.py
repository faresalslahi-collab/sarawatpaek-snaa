"""Owner-verified physical Majlis capacities, only for website campaign flow.
Source: Fares capacity workbook 2026-12-28; never alter native room-type masters.
705 is a separate type and not in the 13-category campaign.
"""
import re
import frappe
from kamra.sarawat_campaign_price import ACTIVE, COMPANY, PROP, SITES, guard_new_reservation

OWNER_UNITS={
    "701":("PMJ-A",7),"702":("PMJ-B",7),"703":("PMJ-C",8),"704":("PMJ-A",7),
    "705":("PMJ-705",15),"706":("PMJ-A",7),"707":("PMJ-A",7),"708":("PMJ-B",5),
    "709":("PMJ-A",10),"710":("PMJ-A",10),"711":("PMJ-A",10),
    "801":("VMJ-A",7),"802":("VMJ-A",10),"803":("VMJ-B",15),"804":("VMJ-A",10),
    "805":("VMJ-A",10),"806":("VMJ-A",10),"807":("VMJ-B",15),"808":("VMJ-C",35),"809":("VMJ-G",25),
}
MAJLIS=frozenset({"PMJ-A","PMJ-B","PMJ-C","VMJ-A","VMJ-B","VMJ-C","VMJ-G"})

def _site(prop):
    site=getattr(frappe.local,"site",None)
    return site if site in SITES and prop==PROP else None

def _existing_scope(prop):
    return bool(_site(prop) and prop==frappe.conf.get("kamra_finance_property")
                and frappe.conf.get("kamra_finance_company")==COMPANY)

def _enabled(prop):
    site=_site(prop)
    cfg=frappe.conf.get("kamra_sarawat_campaign_price")
    return bool(site and isinstance(cfg,dict) and type(cfg.get("enabled")) is int and cfg["enabled"]==1
                and cfg.get("site")==site and cfg.get("mode")==SITES[site][0] and
                cfg.get("property")==prop==frappe.conf.get("kamra_finance_property")
                and cfg.get("company")==COMPANY==frappe.conf.get("kamra_finance_company"))

def is_capacity_majlis(property,room_type):
    return bool(_site(property) and frappe.db.get_value("Room Type",{"name":room_type,"property":property},"room_type_code") in MAJLIS)

def is_campaign_record(res):
    site=_site(res.get("property"))
    ref=res.get("idempotency_key")
    return bool(site and res.get("source")=="Website" and isinstance(ref,str)
                and re.fullmatch(SITES[site][1]+r"[A-F0-9]{24}",ref))

def _majlis_max(property,room_type):
    if not _existing_scope(property):
        return 0
    code=frappe.db.get_value("Room Type",{"name":room_type,"property":property},"room_type_code")
    return max((capacity for category,capacity in OWNER_UNITS.values() if category==code),default=0)

def capacity_limit(property,room_type):
    """A maximum is only capacity potential, NOT proof of a free unit."""
    if is_capacity_majlis(property,room_type):
        return _majlis_max(property,room_type) if _enabled(property) else 0
    caps=frappe.db.get_value("Room Type",{"name":room_type,"property":property},
                             ["adults_capacity","max_total_occupants"],as_dict=True) or {}
    cap=int(caps.get("adults_capacity") or 0)
    total=int(caps.get("max_total_occupants") or 0)
    return min(cap,total) if cap and total else cap

def capacity_of_unit(property,room_type,room):
    """Verify the actual physical Room record, not a guessed suffix."""
    if not _existing_scope(property) or not is_capacity_majlis(property,room_type) or not room:
        return 0
    rt=frappe.db.get_value("Room Type",{"name":room_type,"property":property},"room_type_code")
    unit=frappe.db.get_value("Room",{"name":room,"property":property},
                             ["room_number","room_type"],as_dict=True) or {}
    if unit.get("room_type")!=room_type:
        return 0
    entry=OWNER_UNITS.get(str(unit.get("room_number") or ""))
    if not entry or entry[0]!=rt:
        return 0
    return entry[1]

def filter_units(property,room_type,rooms,guests):
    if not is_capacity_majlis(property,room_type):
        return rooms
    if not _enabled(property) or not 1<=int(guests or 0)<=capacity_limit(property,room_type):
        return []
    fits=[]
    for row in rooms or []:
        cap=capacity_of_unit(property,room_type,row.get("name"))
        if cap>=guests:
            fits.append((cap,str(row.get("name")),row))
    # Smallest fitting unit first, preserving larger units for larger parties.
    return [row for _,_,row in sorted(fits,key=lambda item:(item[0],item[1]))]

def eligible_units(property,room_type,first,last,guests,group_booking=None):
    from kamra.api import available_rooms
    if not 1<=int(guests or 0)<=capacity_limit(property,room_type):
        return []
    return filter_units(property,room_type,available_rooms(property,room_type,first,last,group_booking=group_booking),guests)

def _verified_existing(doc,old):
    """Stored hand-priced, uniquely referenced campaign record; not new arbitrary
    Website input. Native rate guards still protect its commercial terms."""
    if not old or not is_campaign_record(old) or not is_campaign_record(doc):
        return False
    if old.get("idempotency_key")!=doc.get("idempotency_key") or not old.get("night_rates"):
        return False
    # Old Website request had immutable locked nightly prices recorded by the
    # narrow scope. Generic staff cannot manufacture a hand-price using this code.
    if not all(float(r.get("hand_price") or 0)>0 for r in old.get("night_rates") or []):
        return False
    ref=old.get("idempotency_key")
    pattern=re.compile(r"CAMPAIGN \| "+re.escape(ref)+r" \| [a-f0-9]{64} \| offer [1-9][0-9]{0,7} YER \| preference (?:arrival|deposit|transfer) \| reception review; no payment")
    return any(pattern.fullmatch(str(r.instruction or "")) for r in old.get("instructions") or [])

def guard_document(doc):
    """True only when the exact verified physical capacity replaces the legacy
    room-type occupancy default for a campaign Majlis. All other reservations
    retain the original validation; inventory, status and financial gates run.
    """
    if doc.get("status") in ("Cancelled","No Show","Checked Out"):
        return False
    old=None if doc.is_new() else doc.get_doc_before_save()
    if old and is_campaign_record(old) and is_capacity_majlis(old.property,old.room_type):
        if old.get("idempotency_key")!=doc.get("idempotency_key") or old.get("source")!=doc.get("source") or old.get("property")!=doc.get("property"):
            frappe.throw("Campaign Majlis origin cannot be changed.")
    if not is_campaign_record(doc) or not is_capacity_majlis(doc.property,doc.room_type):
        return False
    if doc.is_new():
        if not _enabled(doc.property) or ACTIVE.get() is None or not guard_new_reservation(doc):
            return False
    elif not _verified_existing(doc,old):
        return False
    elif not _existing_scope(doc.property):
        frappe.throw("Campaign Majlis capacity scope unavailable.")
    if int(doc.get("children") or 0) or int(doc.get("infants") or 0) or int(doc.get("over_capacity_guests") or 0):
        frappe.throw("Campaign Majlis party must be reviewed by reception.")
    n=int(doc.get("adults") or 0)
    if n<1 or n>_majlis_max(doc.property,doc.room_type):
        frappe.throw("No Majlis of this category fits the guest count.")
    if doc.get("room"):
        if capacity_of_unit(doc.property,doc.room_type,doc.room)<n:
            frappe.throw("Selected Majlis is too small for the requested number of guests.")
    elif doc.get("status")=="Requested":
        # Called under native property inventory lock before the insert.
        if not eligible_units(doc.property,doc.room_type,str(doc.check_in_date),str(doc.check_out_date),n):
            frappe.throw("No suitable Majlis remains available for these dates.")
    else:
        frappe.throw("A campaign Majlis must have a capacity-verified physical unit before confirmation.")
    return True
