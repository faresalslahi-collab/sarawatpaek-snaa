import frappe
from frappe.model.document import Document


class SarawatHallSerial(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw("رقم السند ثابت.")

	def on_trash(self):
		frappe.throw("لا يمكن حذف رقم سند سبق إصداره.")
