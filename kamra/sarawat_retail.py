"""Site and opt-in checks for Sarawat's direct-counter profile."""

UAT_SITE = "sarawatpark-test.nvi.frappe.cloud"
FINAL_SITE = "sarawatpark-final.frappe.cloud"
ADMISSION_COUNTER = "المجالس العامة والتذاكر"
COUNTERS = frozenset({"البقالة", "الشيش", "المغسلة", ADMISSION_COUNTER})


def retail_counters_only(site: str) -> bool:
    if site == UAT_SITE:
        return True
    if site != FINAL_SITE:
        return False
    import frappe
    return frappe.conf.get("kamra_sarawat_retail_enabled") == 1


OFFICIAL_SITE = "sarawatpark-official.nvi.frappe.cloud"


def official_hall():
    """Expose only the venue identifier for the configured rental site."""
    import frappe
    if getattr(frappe.local, "site", None) != OFFICIAL_SITE:
        return None
    cfg = frappe.conf.get("sarawat_hall_finance")
    if (isinstance(cfg, dict) and cfg.get("site") == OFFICIAL_SITE
            and type(cfg.get("enabled")) is int and cfg["enabled"] == 1
            and cfg.get("property") == frappe.conf.get("kamra_finance_property")
            and cfg.get("company") == frappe.conf.get("kamra_finance_company")
            and cfg.get("property") and cfg.get("company") and cfg.get("not_before")):
        return cfg.get("venue")
    return None


def hall_rental_enabled() -> bool:
    import frappe
    site = getattr(frappe.local, "site", None)
    return bool(official_hall()) or (site == FINAL_SITE and retail_counters_only(site))


def is_retail_counter(outlet_name: str, kitchen_mode: str) -> bool:
    return outlet_name in COUNTERS and kitchen_mode == "No kitchen"


def admission_counter_has_fixed_prices(outlet, outlet_name, kitchen_mode, property_name):
    """Only the dedicated Sarawat public-admission counter, not private majlis."""
    import frappe
    site = getattr(frappe.local, "site", None)
    if (outlet_name != ADMISSION_COUNTER or kitchen_mode != "No kitchen"
            or not retail_counters_only(site)):
        return False
    configured = frappe.conf.get("kamra_admission_outlet")
    if configured and (outlet == configured or site != UAT_SITE):
        return outlet == configured
    strict_property = frappe.conf.get("kamra_strict_pos_property")
    return bool(strict_property and property_name == strict_property)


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
