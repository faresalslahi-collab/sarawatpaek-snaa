# Copyright (c) 2026, Kamra and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class CashierSession(Document):
	def validate(self):
		if self.status != "Open" or self.cashier_terminal:
			return
		prior = self.get_doc_before_save()
		# Direct Desk/REST writes must not reopen or convert a session to Default.
		# An existing Default session can still be reconciled and closed.
		if (not prior or prior.status != "Open" or prior.cashier_terminal
		        or prior.property != self.property):
			from kamra.cashier import require_named_terminal
			require_named_terminal(self.property, self.cashier_terminal)
