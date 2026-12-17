"""Isolate Sarawat's independent finance paths from the retail shift."""
import frappe

OFFICIAL = "sarawatpark-official.nvi.frappe.cloud"
UAT = "sarawatpark-test.nvi.frappe.cloud"
PROPERTY = "فندق ومنتجع السروات بارك"
UAT_PROPERTY = "Sarawat Park UAT"


def independent_finance(property_id):
    site = getattr(frappe.local, "site", None)
    if site == OFFICIAL:
        return property_id == PROPERTY
    return (site == UAT and property_id == UAT_PROPERTY
            and type(frappe.conf.get("sarawat_independent_finance_uat")) is int
            and frappe.conf.get("sarawat_independent_finance_uat") == 1)


def bound_scope(property_id, key):
    """Posting is opt-in, bound to the exact site, property and company."""
    cfg = frappe.conf.get(key)
    if not independent_finance(property_id) or not isinstance(cfg, dict):
        return None
    if (type(cfg.get("enabled")) is not int or cfg["enabled"] != 1
            or cfg.get("site") != frappe.local.site
            or cfg.get("property") != property_id
            or property_id != frappe.conf.get("kamra_finance_property")
            or not cfg.get("company")
            or cfg["company"] != frappe.conf.get("kamra_finance_company")):
        return None
    return cfg
