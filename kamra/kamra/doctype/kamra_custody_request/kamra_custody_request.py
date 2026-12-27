import frappe
from frappe.model.document import Document


class KamraCustodyRequest(Document):
    """Only the validated cashier action can originate a request."""

    def validate(self):
        if not self.flags.ignore_permissions or not self.is_new() or self.requested_by != frappe.session.user:
            frappe.throw("استخدم شاشة تسليم العهدة", frappe.PermissionError)

    def on_trash(self):
        frappe.throw("طلب العهدة جزء من سجل الوردية", frappe.PermissionError)
