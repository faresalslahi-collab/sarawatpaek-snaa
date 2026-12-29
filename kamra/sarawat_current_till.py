"""Official hotel collection boundary. No changes to a till or to historical records."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def enabled(prop):
	return prop == PROPERTY and getattr(frappe.local, "site", None) == OFFICIAL


def _aden_now():
	return datetime.now(ZoneInfo("Asia/Aden"))


def require_reception_day(prop):
	"""Lock before reading the clock. Never advance the day or rewrite a receipt."""
	if not enabled(prop):
		return
	day = frappe.db.get_value("Property", prop, "business_date", for_update=True)
	now = _aden_now()
	today = now.date()
	if str(day) == str(today) or (now.hour < 11 and str(day) == str(today - timedelta(days=1))):
		return
	frappe.throw(f"يوم العمل المسجّل {day or 'غير محدد'} وتاريخ اليمن {today}. "
		"توقف عن إدخال عمليات جديدة وراجع إقفال اليوم السابق مع الإدارة. لا تكرر التحصيل.")


def current(prop, session, *, payment=None):
	if not enabled(prop):
		return session
	day = frappe.db.get_value("Property", prop, "business_date", for_update=True)
	row = session and frappe.db.get_value("Cashier Session", session,
		["property", "business_date", "status"], as_dict=True, for_update=True)
	if (not day or not row or row.property != prop or str(row.business_date) != str(day)
			or (payment is not None and str(payment.business_date) != str(day))):
		frappe.throw("لا يمكن التحصيل على وردية خارج يوم العمل. طابق العهدة وأقفل الوردية السابقة ثم افتح وردية اليوم.")
	if row.status != "Open":
		# Preserve the existing server-authorised same-day noncash correction only.
		if row.status == "Closed" and payment is not None and payment.mode == "Bank Transfer" and payment.folio:
			from kamra.sarawat_prior_shift import _advance_source
			if _advance_source(frappe.session.user, prop, payment.folio, payment.reference,
					payment.amount, session=session):
				return session
		frappe.throw("الوردية مغلقة. افتح وردية يوم العمل الحالي قبل التحصيل.")
	return session


def morning_notice(now, day):
	if now.hour >= 11 and str(day) < now.date().isoformat():
		return f"حان موعد مراجعة إقفال {day} الساعة 11 صباحًا بتوقيت اليمن. افتح معاينة الإقفال وراجع الموانع قبل الاعتماد."
