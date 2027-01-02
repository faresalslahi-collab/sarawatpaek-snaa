"""Restricted manager recovery and correction surface; never public."""
import frappe
from kamra.sarawat_posnext_room_release_correction import _manager
from kamra.sarawat_posnext_room_release_policy import ScopeError, FINAL

no_cache=1

def get_context(context):
    try:
        _manager()
    except ScopeError:
        frappe.throw("هذه الصفحة خاصة بالمدير المخول لمراجعة نقاط البيع.",frappe.PermissionError)
    context.no_cache=1
    context.csrf_token=frappe.sessions.get_csrf_token()
    context.is_test=frappe.local.site==FINAL
