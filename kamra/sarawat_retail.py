"""Site and opt-in checks for Sarawat's direct-counter profile."""

UAT_SITE = "sarawatpark-test.nvi.frappe.cloud"
FINAL_SITE = "sarawatpark-final.frappe.cloud"
COUNTERS = frozenset({"البقالة", "الشيش", "المغسلة", "المجالس العامة والتذاكر"})


def retail_counters_only(site: str) -> bool:
    if site == UAT_SITE:
        return True
    if site != FINAL_SITE:
        return False
    import frappe
    return frappe.conf.get("kamra_sarawat_retail_enabled") == 1


def hall_rental_enabled() -> bool:
    import frappe
    site = getattr(frappe.local, "site", None)
    return site == FINAL_SITE and retail_counters_only(site)


def is_retail_counter(outlet_name: str, kitchen_mode: str) -> bool:
    return outlet_name in COUNTERS and kitchen_mode == "No kitchen"


def erp_outlet_enabled(counter: str) -> bool:
    import frappe
    names = {"grocery": "البقالة", "laundry": "المغسلة"}
    property_name = frappe.conf.get("kamra_strict_pos_property")
    return bool(property_name and counter in names and frappe.db.exists("POS Outlet", {
        "property": property_name, "outlet_name": names[counter], "disabled": 0, "kot_mode": "No kitchen",
    }))


def assigned_erp_counter(user: str, roles: list[str]) -> str | None:
    """Identify an explicitly assigned retail cashier for their Kamra landing page."""
    import frappe
    if (frappe.local.site != FINAL_SITE or not retail_counters_only(FINAL_SITE)
            or user in ("Guest", "Administrator") or "System Manager" in roles
            or "kamra_erpnext_integration" not in frappe.get_installed_apps()):
        return None
    filters = {"parenttype": "POS Profile", "parentfield": "applicable_for_users",
               "user": user, "default": 1}
    profiles = frappe.get_all("POS Profile User", filters=filters, pluck="parent", limit=2)
    if len(profiles) != 1:
        return None
    profile = frappe.db.get_value("POS Profile", profiles[0], ["company", "disabled"], as_dict=True)
    if not profile or profile.disabled:
        return None
    try:
        from kamra_erpnext_integration.uat_grocery_room import FINAL_PROFILE
        from kamra_erpnext_integration.laundry_counter_guard import _scope
    except ImportError:
        return None
    if profiles[0] == FINAL_PROFILE and profile.company == frappe.conf.get("kamra_finance_company"):
        return "grocery" if erp_outlet_enabled("grocery") else None
    scope = _scope(user)
    if scope and scope["profile"] == profiles[0] and scope["company"] == profile.company:
        return "laundry" if erp_outlet_enabled("laundry") else None
    return None
