"""Activate the preassigned counter role without granting access to general till records."""

import frappe
from frappe.permissions import get_rights, setup_custom_perms

from kamra import cashier
from kamra.authz import strict_pos_property
from kamra.sarawat_retail import FINAL_SITE, retail_counters_only
from kamra.sarawat_shisha_shift import PROPERTY, ROLE


def execute():
	if (frappe.local.site != FINAL_SITE or not retail_counters_only(FINAL_SITE)
			or not strict_pos_property(PROPERTY) or not cashier.named_terminal_required(PROPERTY)
			or not frappe.db.exists("Role", {"name": ROLE, "disabled": 0})):
		return
	doctype = "Cashier Session"
	if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": ROLE}):
		return
	# Custom DocPerm defaults to granting Read and Export. Supply all rights explicitly.
	setup_custom_perms(doctype)
	grants = {right: int(right == "use_pin") for right in get_rights(doctype)}
	if not grants.get("use_pin"):
		frappe.throw("The cashier PIN permission type is missing.")
	frappe.get_doc({"doctype": "Custom DocPerm", "parent": doctype, "parenttype": "DocType",
		"parentfield": "permissions", "role": ROLE, "permlevel": 0, "if_owner": 0, **grants}).insert()
	frappe.clear_cache(doctype=doctype)
