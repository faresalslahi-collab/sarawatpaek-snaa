"""Keep a reception room-price concession on the booking that priced it."""

import frappe
from kamra.sarawat_reception_discount import eligible_stay, room_code, is_scoped_receptionist


def booking_discount_only(doc, reservation: str | None = None) -> bool:
	"""Account-only bills and ineligible day-use services keep their normal billing controls."""
	if not is_scoped_receptionist(doc.property):
		return False
	if reservation:
		reservations = {reservation}
	else:
		reservations = {doc.get("reservation")}
		reservations.update(c.get("reservation") for c in doc.charges if c.charge_type == "Room")
	reservations.discard(None)
	reservations.discard("")
	if not reservations:
		return False
	stays = frappe.get_all(
		"Reservation", filters={"property": doc.property, "name": ("in", list(reservations))},
		fields=["room_type", "check_in_date", "check_out_date"])
	return any(eligible_stay(room_code(doc.property, stay.room_type), stay.check_in_date, stay.check_out_date)
	           for stay in stays)
