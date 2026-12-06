# Copyright (c) 2026, Kamra and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CashierSession(Document):
	def validate(self):
		from kamra.cashier import named_terminal_required, require_named_terminal

		prior = self.get_doc_before_save()
		named = named_terminal_required(self.property)
		if prior and (named or named_terminal_required(prior.property)):
			# Keep the original cash and outlet attribution even when closing an old
			# inconsistent session. Correct it by closing/reconciling that session
			# and opening a new one, never by relabelling historical receipts.
			identity = ("property", "user", "cashier", "cashier_terminal", "outlet")
			if any((self.get(key) or "") != (prior.get(key) or "") for key in identity):
				frappe.throw(_("You cannot change the cashier, till, or outlet on an existing shift."))

		if self.status != "Open" or (prior and prior.status == "Open"):
			return

		# An existing open Default session can still be reconciled and closed.
		require_named_terminal(self.property, self.cashier_terminal)
		if not named or not self.cashier_terminal:
			return
		till = frappe.db.get_value(
			"Cashier Terminal", self.cashier_terminal,
			["property", "outlet", "disabled"], as_dict=True)
		if not till or till.property != self.property or till.disabled:
			frappe.throw(_("Choose an active till for this property."))
		if (self.outlet or "") != (till.outlet or ""):
			frappe.throw(_("The shift outlet must match the selected till."))
