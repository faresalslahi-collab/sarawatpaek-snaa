"""Read-only checkout pricing: use the real folio rules on in-memory documents."""

import frappe
from frappe.utils import flt

from kamra import folio

FOLIO_FIELDS = ["name", "property", "balance", "folio_type", "group_booking",
                "reservation", "status", "invoice_number", "grand_total", "payments_total"]


class ClosedCheckoutFolio(Exception):
	pass


class CheckoutPreview:
	def __init__(self):
		self.docs = {}
		self.virtual = set()
		self.addons = set()
		self.targets = {}

	def add(self, doc):
		# A future bill has no database ID. Never pass this key to a write API.
		doc.folio_type = doc.folio_type or "Guest"
		key = f"preview:{doc.folio_type}:{doc.get('group_booking') or doc.reservation}"
		doc.name = key
		self.docs[key] = doc
		self.virtual.add(key)

	def load(self, name):
		if name not in self.docs:
			self.docs[name] = frappe.get_doc("Folio", name)
		return self.docs[name]

	def target(self, kind, value):
		key = (kind, value if kind == "Group" else value.name)
		if key not in self.targets:
			opener = {"Guest": folio.open_folio, "Company": folio.open_company_folio,
			          "Group": folio.open_group_folio}[kind]
			self.targets[key] = opener(value, preview=self)
		return self.targets[key]

	def append(self, name, line):
		doc = self.load(name)
		if doc.status == "Closed":
			raise ClosedCheckoutFolio(frappe._("Invoice {0} is issued; its charges are frozen.").format(
				doc.invoice_number))
		doc.append("charges", line)

	def rows(self, **filters):
		rows = frappe.get_all("Folio", filters=filters, fields=FOLIO_FIELDS,
		                      order_by="creation asc")
		for row in rows:
			if row.name in self.docs:
				row.update(self._row(self.docs[row.name]))
		rows.extend(self._row(doc) for key, doc in self.docs.items()
		            if key in self.virtual and all(doc.get(k) == v for k, v in filters.items()))
		return rows

	@staticmethod
	def _row(doc):
		return frappe._dict({f: doc.get(f) for f in FOLIO_FIELDS})


def project(reservation, *, rate_lines=()):
	preview = CheckoutPreview()
	if rate_lines:
		folio.post_rate_lines(reservation, rate_lines, preview=preview)
	folio.post_remaining_nights(reservation, preview=preview)
	for doc in preview.docs.values():
		if doc.name in preview.virtual or any(not c.name for c in doc.charges):
			folio._recalculate(doc)
	return preview


def guest_totals(preview, reservation):
	rows = preview.rows(reservation=reservation, folio_type="Guest")
	return frappe._dict(total=sum(flt(r.grand_total) for r in rows),
	                    paid=sum(flt(r.payments_total) for r in rows),
	                    due=sum(flt(r.balance) for r in rows))
