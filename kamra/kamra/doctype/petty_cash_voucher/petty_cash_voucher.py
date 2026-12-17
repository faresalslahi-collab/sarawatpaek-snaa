import frappe
from frappe.model.document import Document
from kamra.sarawat_finance_scope import independent_finance


class PettyCashVoucher(Document):
    def validate(self):
        if independent_finance(self.property):
            if self.session or not frappe.flags.get("sarawat_imprest_independent_write"):
                frappe.throw("Independent imprest is separate from revenue shifts.")
        elif not self.session:
            frappe.throw("A till session is required for a legacy voucher.")
