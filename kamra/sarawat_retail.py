"""Sarawat's direct-counter profile on the acceptance site only."""

UAT_SITE = "sarawatpark-test.nvi.frappe.cloud"
COUNTERS = frozenset({"البقالة", "الشيش", "المغسلة", "المجالس العامة والتذاكر"})


def retail_counters_only(site: str) -> bool:
    return site == UAT_SITE


def is_retail_counter(outlet_name: str, kitchen_mode: str) -> bool:
    return outlet_name in COUNTERS and kitchen_mode == "No kitchen"
