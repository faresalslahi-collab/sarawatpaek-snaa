"""Approved transfers belong to the collector, even across business dates."""
import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def outstanding(company, collector=None):
	# A locking current read at close avoids stale decisions in a repeatable-read
	# transaction. Owner notifications use the same predicate without locks.
	scope = "AND r.collector=%(actor)s" if collector is not None else ""
	lock = "FOR UPDATE" if collector is not None else ""
	return frappe.db.sql(f"""
		SELECT r.name AS review, r.collector, r.provider, r.amount, r.currency,
			RIGHT(r.reference,4) AS suffix,
			COALESCE(NULLIF(r.source_reservation,''), NULLIF(r.source_event,''), r.source_order) AS source
		FROM `tabKamra Transfer Review` r
		LEFT JOIN `tabKamra Posting Record` p
		  ON p.transfer_key=NULLIF(TRIM(r.reference_key),'') AND p.status='Posted'
		  AND p.company=%(company)s AND p.source_property=r.property
		LEFT JOIN `tabPayment Entry` pe ON pe.name=p.payment_entry AND pe.company=p.company AND pe.docstatus=1
		LEFT JOIN `tabJournal Entry` je ON je.name=p.journal_entry AND je.company=p.company AND je.docstatus=1
		WHERE r.property=%(prop)s AND r.status='Approved' AND pe.name IS NULL AND je.name IS NULL {scope}
		ORDER BY r.modified DESC, r.name DESC {lock}
	""", dict(actor=collector, prop=PROPERTY, company=company), as_dict=True)


def guard_close(doc):
	if frappe.local.site != OFFICIAL or doc.property != PROPERTY:
		return
	from kamra.sarawat_daily import COMPANY
	# Same company lock as the approval path. Never scope to the supervisor
	# performing the close, or to just the shift's opening date.
	if (not doc.user or frappe.conf.get("kamra_finance_company") != COMPANY
			or not frappe.db.get_value("Company", COMPANY, "name", for_update=True)):
		frappe.throw("تعذر التحقق من حوالات الوردية. راجع المدير المالي قبل الإقفال.")
	if outstanding(COMPANY, doc.user):
		frappe.throw("تعذر إقفال الوردية لوجود حوالة معتمدة لم يتأكد ترحيلها. راجع الحوالات مع المدير المالي ولا تكرر التحصيل.")
