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
