"""Official site only. Interactive owner approval or a scoped scheduler attempt."""
from contextvars import ContextVar

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


_morning_day = ContextVar("sarawat_morning_day", default=None)


def morning_active(prop, day):
	return bool(day and prop == PROPERTY and _morning_day.get() == day and protected()
		and frappe.session.user == "Administrator" and not getattr(frappe.local, "request", None)
		and not frappe.flags.get("kamra_agent_call"))


def protected():
	return getattr(frappe.local, "site", None) == OFFICIAL


def owner_only():
	if protected():
		from kamra.sarawat_room_alerts import is_monitor_owner
		if not is_monitor_owner(frappe.session.user):
			frappe.throw("اعتماد اليوم المالي من حساب فارس فقط.", frappe.PermissionError)


def holds(rows, books, counts):
	reasons = []
	for key, message in (
		("open", "ورديات مفتوحة"), ("variance", "فروقات صندوق لم تعتمد معالجتها"),
		("tickets", "فرق في إجمالي التذاكر"), ("pending", "حوالات بانتظار المراجعة"),
		("approved", "حوالات معتمدة دون ترحيل مؤكد"),
	):
		if counts[key]:
			reasons.append(f"{message} ({counts[key]})")
	if any(not r.folios or r.discrepancies for r in rows):
		reasons.append("فرق في رصيد إقامة أو حساب مفقود")
	if (not books["verified"] or set(books["groups"]) != {"rooms", "majlis", "tickets", "hall"}
			or any(g["state"] not in ("empty", "equal") for g in books["groups"].values())):
		reasons.append("فرق في الإيرادات أو مطابقة ERPNext غير مكتملة")
	if books["unknown"] or books["pending"] or books["other"] is None or books["other"]:
		reasons.append("ترحيل غير مكتمل أو إيراد خارج الحسابات المطابقة")
	return reasons


def authorize(prop, day, confirmation):
	if not protected():
		return
	owner_only()
	request = getattr(frappe.local, "request", None)
	if (frappe.flags.get("kamra_agent_call") or prop != PROPERTY or not day or confirmation != day or not request
			or request.method != "POST" or request.path.rstrip("/") != "/api/method/kamra.api.run_night_audit"
			or not request.cookies.get("sid") or request.headers.get("Authorization")):
		frappe.throw("يلزم تأكيد تاريخ الإقفال من شاشة فارس.", frappe.PermissionError)
	from kamra.sarawat_daily import daily
	locked = frappe.db.sql("SELECT business_date FROM `tabProperty` WHERE name=%s FOR UPDATE", (PROPERTY,))
	if not locked or str(locked[0][0]) != day:
		frappe.throw("تغير يوم العمل. حدّث التقرير.")
	report = daily(PROPERTY)
	if report["day"] != day or report["auto"] or not _holds_cleared(prop, day, report["holds"]):
		frappe.throw("تعذر إقفال اليوم. راجع التقرير. " + "، ".join(report["holds"]))
	frappe.flags.sarawat_approval = (frappe.session.user, PROPERTY, day)


def require_approval(prop, day, mode="manual"):
	if protected():
		if mode in ("scheduled", "advance") and morning_active(prop, day):
			return
		if mode == "advance":
			mode = "manual"
		owner_only()
		if (mode != "manual" or prop != PROPERTY or not day or
				frappe.flags.get("sarawat_approval") != (frappe.session.user, PROPERTY, day)):
			frappe.throw("لا يوجد اعتماد لهذا اليوم.", frappe.PermissionError)


def _holds_cleared(prop, day, reasons):
	"""Only a single open till may qualify. Keep the report and every other hold intact."""
	if reasons and reasons != ["ورديات مفتوحة (1)"]:
		return False
	from kamra.night_audit import check_open_tills
	tills = check_open_tills(prop, day)
	if not tills["count"]:
		return not reasons
	if tills["count"] != 1:
		return False
	from kamra_erpnext_integration.night_alignment import approved_carry
	return approved_carry(prop, day) is True
