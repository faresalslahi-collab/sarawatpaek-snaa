import frappe

from kamra.sarawat_cash_receiver import _scope, needs_pin_enrollment

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=%2Fsarawat_main_cash"
		raise frappe.Redirect
	user, _, _ = _scope()
	context.needs_pin_enrollment = needs_pin_enrollment(user)
	context.no_cache = 1
	context.csrf_token = frappe.sessions.get_csrf_token()
	return context
