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


def _pending_correction(args):
	"""Only the collector may request the privately scoped correction once.

	The existing billing endpoint still checks permissions and cashier PIN.
	Front Desk + independent finance + open guest folio always queues for review.
	"""
	from decimal import Decimal, InvalidOperation

	from kamra.authz import is_agent_identity
	from kamra.business_date import get_business_date
	from kamra.sarawat_finance_scope import independent_finance
	from kamra_erpnext_integration.receipt_correction import CO, NOTE, TARGET, SCOPE, digest

	actor = frappe.session.user
	name = args.get("folio")
	if (not limited() or not independent_finance(PROPERTY) or "Front Desk" not in frappe.get_roles()
	        or is_agent_identity() or getattr(frappe.flags, "kamra_agent_call", False)
	        or not isinstance(name, str) or digest(name) != TARGET
	        or frappe.conf.get("kamra_finance_company") != CO):
		return False
	try:
		value = Decimal(str(args.get("amount")))
		if not value.is_finite() or value <= 0 or value > 10**10 or Decimal(str(args.get("gst_rate", 0))) != 0:
			return False
	except InvalidOperation:
		return False
	folio = frappe.get_doc("Folio", name, for_update=True)
	if (folio.property != PROPERTY or folio.status != "Open" or folio.folio_type != "Guest"
	        or folio.invoice_number or len(folio.payments) != 2 or folio.balance
	        or frappe.db.get_value("Allowance Request", {"folio": name,
	            "status": ["in", ["Pending", "Approved"]]}, "name", for_update=True)):
		return False
	pays = {p.payment_kind: p for p in folio.payments}
	advance, payment = pays.get("Advance"), pays.get("Payment")
	day = get_business_date(PROPERTY)
	if (not advance or not payment or any(p.mode != "Cash" for p in folio.payments)
	        or str(payment.posting_date) != str(day) or Decimal(str(payment.amount)) != value):
		return False
	tx = frappe.get_all("Cashier Transaction", filters=dict(property=PROPERTY, folio=name,
		business_date=day, posted_by=actor, kind="Payment", mode="Cash", amount=float(value)),
		fields=["name", "session"])
	if len(tx) != 1:
		return False
	till = frappe.get_doc("Cashier Session", tx[0].session, for_update=True)
	if (not own(actor, till) or till.status != "Open" or str(till.business_date) != str(day)
	        or Decimal(str(till.expected_cash)) != value):
		return False
	from kamra_erpnext_integration.pos_posting_review import source_key
	pe = frappe.db.get_value("Kamra Posting Record", dict(company=CO, source_property=PROPERTY,
		source_key=source_key(CO, PROPERTY, "folio-receipt:" + tx[0].name),
		status="Posted", posting_date=day), "payment_entry")
	if not pe or args.get("reason") != NOTE + " " + pe:
		return False
	invoice = frappe.db.get_value("Payment Entry Reference", dict(parent=pe, parenttype="Payment Entry",
		reference_doctype="Sales Invoice", allocated_amount=float(value)), "reference_name")
	room = frappe.db.get_value("Reservation", folio.reservation, "room")
	unit = frappe.db.get_value("Room", room, "room_number")
	return digest(name, folio.reservation, unit, day, till.name, pe, invoice,
	              format(value, ".2f"), format(Decimal(str(advance.amount)), ".2f")) == SCOPE


def _settled_departure_invoice(name):
	"""Allow only the departing cashier's settled guest invoice in the same shift."""
	from kamra.authz import is_agent_identity
	from kamra.cashier import require_open_session
	from kamra.folio import _recalculate
	from kamra.sarawat_departures import LOG, _shift

	actor = frappe.session.user
	if (not limited() or "Front Desk" not in frappe.get_roles() or is_agent_identity()
	        or getattr(frappe.flags, "kamra_agent_call", False)
	        or not isinstance(name, str) or not name):
		return False
	session = _shift(lock=True)
	if not session:
		return False
	till = frappe.db.get_value("Cashier Session", session,
		["user", "cashier", "property", "outlet", "opened_at", "cashier_terminal"], as_dict=True)
	if (not own(actor, till) or not till.opened_at or not till.cashier_terminal
	        or frappe.db.get_value("Cashier", till.cashier, "cashier_id") not in ("AYMEN", "ABDO")):
		return False
	if require_open_session(PROPERTY, session=session) != session:
		return False

	stay = frappe.db.get_value("Folio", name, "reservation")
	if not stay:
		return False
	res = frappe.db.get_value("Reservation", stay, ["property", "status", "company", "group_booking"],
		as_dict=True, for_update=True)
	if (not res or res.property != PROPERTY or res.status != "Checked Out"
	        or res.company or res.group_booking):
		return False
	event = frappe.db.get_value(LOG, {"kind": "departed", "stay": stay},
		["actor", "creation"], order_by="creation desc", as_dict=True, for_update=True)
	if not event or event.actor != actor or event.creation < till.opened_at:
		return False

	# Serialize duplicate clicks and check every bill, including split stays.
	rows = frappe.qb.get_query("Folio", filters={"reservation": stay},
		fields=["name", "balance", "property"], order_by="name asc",
		ignore_permissions=True, for_update=True).run(as_dict=True)
	if (name not in {r.name for r in rows}
	        or any(r.property != PROPERTY or r.balance != 0 for r in rows)):
		return False
	bill = frappe.get_doc("Folio", name, for_update=True)
	if (bill.property != PROPERTY or bill.reservation != stay or bill.folio_type != "Guest"
	        or bill.status != "Open" or bill.invoice_number or bill.group_booking
	        or not bill.charges or not bill.payments):
		return False
	_recalculate(bill)
	return bill.balance == 0 and bill.grand_total > 0 and bill.payments_total == bill.grand_total


def _confirm_clean(args):
	"""Limit the existing housekeeping writer to vacant dirty rooms at this site."""
	from kamra.authz import is_agent_identity
	from kamra.business_date import get_business_date
	from frappe.utils import nowdate

	room = args.get("room")
	if (not limited() or "Front Desk" not in frappe.get_roles() or is_agent_identity()
	        or getattr(frappe.flags, "kamra_agent_call", False)
	        or not isinstance(room, str) or not room.strip()
	        or args.get("status") != "Clean" or args.get("expected") not in (None, "Dirty")):
		return False
	if not frappe.db.exists("Cashier", dict(user=frappe.session.user, property=PROPERTY,
	                                        disabled=0, cashier_id=("in", ["AYMEN", "ABDO"]))):
		return False
	row = frappe.db.get_value("Room", room, ["property", "housekeeping_status", "occupancy_status"],
	                          as_dict=True, for_update=True)
	if (not row or row.property != PROPERTY or row.housekeeping_status != "Dirty"
	        or row.occupancy_status != "Vacant"):
		return False
	if frappe.db.get_value("Reservation", dict(room=room, status="Checked In"), "name", for_update=True):
		return False
	for day in {nowdate(), str(get_business_date(PROPERTY))}:
		if frappe.db.get_value("Room Block", dict(room=room, block_status="Active",
		                       from_date=("<=", day), to_date=(">", day)), "name", for_update=True):
			return False
	return True


def permitted(path, verb, args):
	if "_method" in args or (args.get("cmd") and path != "/api/method/" + str(args["cmd"])):
		return False
	if path.startswith("/api/method/"):
		method = path.removeprefix("/api/method/")
		if method in ("kamra.sarawat_custody.mine", "kamra.sarawat_custody.request_handover",
		              "kamra.sarawat_custody.statement"):
			return verb == "POST" and args.get("property") == PROPERTY
		if method == "kamra.sarawat_receipts.order_slip":
			return verb == "POST" and isinstance(args.get("order"), str)
		if method == "kamra.api.set_housekeeping_status":
			return verb == "POST" and _confirm_clean(args)
		if method == "kamra.api.close_folio":
			return verb == "POST" and _settled_departure_invoice(args.get("folio"))
		if method == "kamra.sarawat_departures.residents":
			# Read-only desk list. Keep property access and view_snapshot checks in residents.
			return verb == "POST" and args.get("property") == PROPERTY
		if method == "kamra.api.post_allowance":
			from kamra.sarawat_stay_allowance import reception_request
			return verb == "POST" and (reception_request(args) or _pending_correction(args))
		if method == "kamra.api.allowance_requests":
			return (verb in ("GET", "POST") and args.get("property") == PROPERTY
			        and isinstance(args.get("folio"), str) and bool(args.get("folio"))
			        and args.get("status") == "Pending" and not args.get("city_ledger_account"))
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
