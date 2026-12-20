"""Site-specific restriction on top of Front Desk. This role never grants access."""
import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY

ROLE = "Sarawat Reception Limited"


def limited():
	if getattr(getattr(frappe, "local", None), "site", None) != OFFICIAL:
		return False
	return frappe.session.user not in ("Guest", "Administrator") and ROLE in frappe.get_roles()


def deny():
	frappe.throw("هذه العملية خارج صلاحيات الاستقبال المحدود.", frappe.PermissionError)


def own(actor, row):
	return bool(row and row.user == actor and row.property == PROPERTY
	            and not row.outlet and row.cashier and frappe.db.exists(
	                "Cashier", dict(name=row.cashier, user=actor, property=PROPERTY, disabled=0)))


def require_own(session):
	if not limited():
		return
	if not isinstance(session, str) or not session:
		deny()
	row = frappe.db.get_value("Cashier Session", session,
		["user", "cashier", "property", "outlet"], as_dict=True)
	if not own(frappe.session.user, row):
		deny()


def scope(prop):
	if not limited():
		return {}
	if prop != PROPERTY:
		deny()
	user = frappe.session.user
	cashier = frappe.db.get_value("Cashier", dict(user=user, property=prop, disabled=0), "name")
	if not cashier:
		deny()
	return dict(user=user, cashier=cashier, outlet=["is", "not set"])


# Exact RPCs only. Frappe's additive role permissions still run after this gate.
OPERATIONS = {
	"api": """whoami csrf_token enabled_modules my_properties property_locale localization_countries
		front_desk_snapshot room_board tape_chart tape_chart_hourly availability_calendar
		booking_options get_quote create_booking walk_in reservation_detail find_reservations
		available_rooms inventory_availability rooms_to_sell stay_rates stay_prices_preview
		room_move_preview movable_rooms move_reservation amend_stay_preview amend_stay
		set_late_arrival set_day_use_times set_stay_times stay_instructions add_stay_instruction
		set_stay_instruction_status registration_card confirm_pending_reservation
		guest_search guest_alert guests_with_stats guest_journey verify_guest_id verify_precheckin
		upload_id_document id_document_image upload_occupant_id upload_guest_document
		add_occupant_names update_occupants checkin_context check_in checkout_context check_out
		cancellation_preview cancellation_letter waitlist waitlist_ready promote_waitlist
		get_folio reservation_folios open_guest_bills folio_invoice security_deposit
		record_advance add_folio_payment add_folio_payments collect_security_deposit
		cashier_pin_status set_cashier_pin verify_cashier_pin venue_calendar""",
	"cashier": "current_session open_session close_session my_till terminals session_report list_sessions shift_report",
	"checkin": """checkin_flow check_in_readiness complete_checkin_step save_guest_details
		confirm_billing assign_checkin_room sign_registration_card issue_keys log_checkin_requests""",
	"rooms": "rooms_board room_detail room_availability",
	"rates": "rate_options rate_calendar",
	"languages": "enabled_ui_languages",
	"apps": "my_apps",
	"public_api": "default_property site_info",
	"today_layout": "get_today_layout save_today_layout reset_today_layout",
	"dashboards": "property_dashboard",
	"notifications": "bell mark_read open_one",
	"guest_documents": "guest_file save_guest_file",
	"booking_requests": "booking_requests",
	"sarawat_departures": "board preview decide",
	"sarawat_room_alerts": "inbox settle",
	"sarawat_hall": "create_booking recover_booking confirm_booking update_booking record_payment",
	"banquet": """banquet_catalogue function_sheet venue_availability banquet_calendar
		banquet_reminders month_availability venue_detail banquet_document""",
}
METHODS = {f"kamra.{module}.{op}" for module, ops in OPERATIONS.items() for op in ops.split()}
METHODS.update({
	"login", "logout", "frappe.core.doctype.user.user.update_password",
	"kamra_erpnext_integration.wallet_guard.check_reference",
	"kamra_erpnext_integration.hall_review.state",
	"kamra_erpnext_integration.hall_review.payment_options",
	"kamra_erpnext_integration.hall_review.submit",
})
READ = {"Room", "Room Type", "Floor", "Reservation", "Guest", "Folio", "Property",
	"Venue Booking", "Venue", "Rate Plan", "Transaction Code", "Country", "Meal Plan"}


def permitted(path, verb, args):
	if "_method" in args or (args.get("cmd") and path != "/api/method/" + str(args["cmd"])):
		return False
	if path.startswith("/api/method/"):
		method = path.removeprefix("/api/method/")
		if method == "kamra_erpnext_integration.live_room_transfer.request":
			return verb == "POST" and args.get("payment_kind") == "Payment"
		if method in {"kamra_erpnext_integration.official_counters.state",
		              "kamra_erpnext_integration.official_counters.sell"}:
			return args.get("activity") == "admission"
		return method in METHODS
	if path.startswith("/api/resource/"):
		parts = path.removeprefix("/api/resource/").split("/")
		return verb == "GET" and len(parts) <= 2 and parts[0] in READ
	return path in ("/", "/login", "/logout", "/kamra", "/update-password") or path.startswith(
		("/kamra/", "/assets/", "/files/"))


def enforce():
	request = getattr(frappe.local, "request", None)
	if request and limited() and not permitted(request.path, request.method, frappe.form_dict):
		deny()


def filter_can(permissions):
	keep = set("""app_front_desk app_events app_finance use_console view_modules view_locale
		view_dashboard view_snapshot view_rooms view_availability view_tape view_board
		quote view_rates view_stays check_in_out guided_check_in handle_stays plan_stays
		follow_instructions handle_guests verify_id bill view_folio view_tills use_pin operate_till
		view_functions manage_functions bill_functions""".split())
	return {dt: sorted(keep.intersection(values)) for dt, values in permissions.items()
	        if keep.intersection(values)}


@frappe.whitelist(methods=["POST"])
def preview():
	"""Evaluate real ownership without switching users or calling a closing method."""
	if frappe.local.site != OFFICIAL or frappe.session.user != "Administrator":
		deny()
	rows = frappe.get_all("Cashier", filters=dict(property=PROPERTY, disabled=0),
		fields=["user", "name", "cashier_id"])
	result = []
	for cashier in rows:
		actor = cashier.user
		if not actor or "Front Desk" not in frappe.get_roles(actor):
			continue
		roles = frappe.get_roles(actor)
		history = frappe.get_all("Cashier Session", filters=dict(property=PROPERTY, user=actor),
			fields=["name", "property", "user", "cashier", "status", "outlet", "cashier_terminal"],
			order_by="opened_at desc", limit_page_length=1)
		if not history or "Front Desk" not in roles or not frappe.db.get_value("User", actor, "enabled"):
			result.append(f"{actor} غير جاهز")
			continue
		row = history[0]
		ok = row.cashier == cashier.name and own(actor, row) and all(
			not own(other.user, row) for other in rows if other.user != actor)
		from kamra.authz import allowed_pos_records
		assigned = allowed_pos_records("Cashier Terminal", PROPERTY, actor)
		if assigned is not None and row.cashier_terminal not in assigned:
			ok = False
		state = "مفعّل" if ROLE in roles else "معاينة"
		result.append(f"{actor} · {cashier.cashier_id} · {row.cashier_terminal} · {row.name} · {row.status} · {state} · "
			+ ("نجح فحص الملكية والعزل" if ok else "فشل الفحص"))
	return "\n".join(result) or "لم يتم العثور على الصناديق"
