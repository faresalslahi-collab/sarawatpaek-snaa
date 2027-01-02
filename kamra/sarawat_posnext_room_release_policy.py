"""Fail-closed release candidate policy; no RPC and no configuration writes.

The deployed Final witness remains independent. The policy deliberately does
not authorize a charge by itself: trusted scope, current Frappe permissions,
native posting proof and a transaction lock are required by the eventual API.
"""
from dataclasses import dataclass
from datetime import date
import re

FINAL = "sarawatpark-final.frappe.cloud"
OFFICIAL = "sarawatpark-official.nvi.frappe.cloud"
COMPANY = "sarawatpark"
PROPERTY = "فندق ومنتجع السروات بارك"
CONFIG_KEY = "sarawat_posnext_room_cart_release_v2"
TICKET = re.compile(r"POSNEXT-ROOM-[A-Z0-9-]{8,72}\Z")
OUTLETS = {"4116-01": "SP-05", "4115-01": "SP-04", "4117-01": "SP-07"}

class ScopeError(ValueError):
    """A missing, unsupported, or inconsistent release scope."""

def need(condition):
    if not condition:
        raise ScopeError("Room-cart release scope is not authorized.")

def string(value):
    return isinstance(value, str) and 0 < len(value) <= 140 and value.strip() == value

@dataclass(frozen=True)
class ProfileScope:
    site: str
    mode: str
    property: str
    company: str
    profile: str
    user: str
    income_code: str
    center_code: str
    warehouse: str
    price_list: str
    item_groups: tuple
    test_reservations: tuple

def _strings(values):
    return (isinstance(values, list) and 0 < len(values) <= 100
            and all(string(v) for v in values) and len(set(values)) == len(values))

def authorize(config, site, profile, user, ticket):
    """Evaluate trusted server config only; no inferred or wildcard access."""
    need(isinstance(config, dict) and set(config) ==
         {"enabled", "site", "mode", "property", "company", "profiles"})
    need(type(config["enabled"]) is int and config["enabled"] == 1)
    need(site in (FINAL, OFFICIAL) and config["site"] == site and
         config["property"] == PROPERTY and config["company"] == COMPANY)
    mode = config["mode"]
    need((site == FINAL and mode == "synthetic") or (site == OFFICIAL and mode == "live"))
    need(string(profile) and string(user) and user not in ("Administrator", "Guest")
         and isinstance(ticket, str) and TICKET.fullmatch(ticket))
    profiles = config["profiles"]
    need(isinstance(profiles, dict) and 0 < len(profiles) <= 3 and profile in profiles)
    # Check the whole configuration, not just the requested entry. Two profiles
    # may not own the same outlet. Separate users and explicit stock/price scope.
    codes = set()
    operators = set()
    for name, cfg in profiles.items():
        need(string(name) and isinstance(cfg, dict) and set(cfg) ==
             {"users", "income_code", "center_code", "warehouse", "price_list",
              "item_groups", "test_reservations"})
        need(_strings(cfg["users"]) and _strings(cfg["item_groups"]))
        need(not set(cfg["users"]) & ({"Administrator", "Guest"} | operators))
        operators.update(cfg["users"])
        need(isinstance(cfg["income_code"], str) and cfg["income_code"] in OUTLETS
             and cfg["income_code"] not in codes and
             cfg["center_code"] == OUTLETS[cfg["income_code"]])
        codes.add(cfg["income_code"])
        need(string(cfg["warehouse"]) and string(cfg["price_list"]))
        need(_strings(cfg["test_reservations"]) if mode == "synthetic" else cfg["test_reservations"] == [])
        if mode == "synthetic":
            need(all(u.endswith("@example.com") for u in cfg["users"]))
        else:
            need(not name.startswith("POSNEXT-TEST-") and
                 not any(u.endswith("@example.com") for u in cfg["users"]))
    cfg = profiles[profile]
    need(user in cfg["users"])
    return ProfileScope(site, mode, PROPERTY, COMPANY, profile, user,
                        cfg["income_code"], cfg["center_code"], cfg["warehouse"],
                        cfg["price_list"], tuple(cfg["item_groups"]), tuple(cfg["test_reservations"]))

def validate_profile(scope, observed):
    """Trusted database observation after require_profile / require_shift."""
    need(observed.get("name") == scope.profile and observed.get("company") == scope.company
         and observed.get("currency") == "YER" and observed.get("warehouse") == scope.warehouse
         and observed.get("price_list") == scope.price_list and
         tuple(sorted(observed.get("item_groups", ()))) == tuple(sorted(scope.item_groups))
         and observed.get("income_code") == scope.income_code and
         observed.get("center_code") == scope.center_code and
         observed.get("enabled") is True and observed.get("user_assigned") is True
         and observed.get("shift_count") == 1 and observed.get("shift_user") == scope.user
         and observed.get("shift_profile") == scope.profile and
         observed.get("shift_company") == scope.company and
         observed.get("shift_open") is True)

def validate_stay(scope, reservation, expected_room, observed):
    """Validate exact stay/room/guest/open folio binding; never lookup by name."""
    need(string(reservation) and string(expected_room))
    if scope.mode == "synthetic":
        need(reservation in scope.test_reservations and observed.get("synthetic") is True)
    else:
        need(observed.get("synthetic") is False)
    need(observed.get("reservation") == reservation and observed.get("property") == scope.property
         and observed.get("room") == expected_room and observed.get("room_property") == scope.property
         and observed.get("status") == "Checked In" and observed.get("charges_allowed") is True
         and not observed.get("company_booking") and not observed.get("group_booking")
         and observed.get("cutover_excluded") is False and observed.get("open_guest_folios") == 1
         and string(observed.get("guest")) and string(observed.get("folio"))
         and observed.get("folio_property") == scope.property
         and observed.get("folio_reservation") == reservation
         and observed.get("folio_guest") == observed["guest"]
         and observed.get("folio_status") == "Open" and observed.get("folio_type") == "Guest"
         and not observed.get("folio_bill_to") and not observed.get("folio_group")
         and observed.get("binding_company") == scope.company
         and observed.get("binding_property") == scope.property and string(observed.get("binding_customer")))
    day = observed.get("business_date")
    try:
        need(isinstance(day, str) and date.fromisoformat(day).isoformat() == day)
    except (TypeError, ValueError):
        raise ScopeError("Invalid native business date.") from None
    return observed["folio"]

