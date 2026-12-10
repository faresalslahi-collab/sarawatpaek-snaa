import frappe

from kamra.sarawat_statement import build

no_cache = 1

def get_context(context):
    context.no_cache = 1
    context.show_sidebar = False
    context.statement = build(frappe.form_dict.get("day"))
