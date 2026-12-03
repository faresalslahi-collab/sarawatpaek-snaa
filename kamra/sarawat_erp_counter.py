"""Resolve an explicitly assigned counter for the native ERPNext POS page."""

import frappe

from kamra.sarawat_retail import FINAL_SITE, erp_outlet_enabled, retail_counters_only


@frappe.whitelist()
def opening_context(counter: str):
    if (frappe.local.site != FINAL_SITE or not retail_counters_only(FINAL_SITE)
            or counter not in ("grocery", "laundry")):
        frappe.throw(frappe._("This counter is unavailable."), frappe.PermissionError)

    user = frappe.session.user
    if (user in ("Guest", "Administrator") or "System Manager" in frappe.get_roles(user)
            or not {"erpnext", "kamra_erpnext_integration"}.issubset(frappe.get_installed_apps())):
        return {"allowed": False}
    if counter == "grocery":
        from kamra_erpnext_integration.uat_grocery_room import FINAL_PROFILE
        profile_name = FINAL_PROFILE
        company = frappe.conf.get("kamra_finance_company")
    else:
        from kamra_erpnext_integration.laundry_counter_guard import _scope
        scope = _scope(user)
        if not scope:
            return {"allowed": False}
        profile_name, company = scope["profile"], scope["company"]

    if not erp_outlet_enabled(counter):
        return {"allowed": False, "inactive_outlet": True}
    if not company or not frappe.db.exists("POS Profile User", {
        "parent": profile_name, "parenttype": "POS Profile", "parentfield": "applicable_for_users", "user": user,
    }):
        return {"allowed": False}
    from erpnext.selling.page.point_of_sale.point_of_sale import check_opening_entry, check_pos_profile_access

    check_pos_profile_access(profile_name)
    profile = frappe.get_doc("POS Profile", profile_name)
    if profile.disabled or profile.company != company or not profile.payments:
        frappe.throw(frappe._("Check the counter’s POS Profile setup."))
    if any(row.pos_profile != profile.name or row.company != company for row in check_opening_entry(user)):
        return {"allowed": False, "different_opening": True}
    return {"allowed": True, "profile": profile.name, "company": company,
            "modes": [row.mode_of_payment for row in profile.payments],
            "allow_negative_stock": bool(frappe.db.get_single_value("Stock Settings", "allow_negative_stock"))}
