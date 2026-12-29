"""Official reviewer dashboard. No commands, raw records or external polling."""
import frappe

from kamra.authz import require_perm
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY


def _guard(property):
	if frappe.local.site != OFFICIAL or property != PROPERTY:
		frappe.throw("المراقبة غير متاحة لهذا الموقع.", frappe.PermissionError)
	from kamra_erpnext_integration.live_room_transfer import _access
	from kamra.sarawat_room_alerts import is_monitor_owner
	actor, prop, _, role = _access()
	if (actor != frappe.session.user or not is_monitor_owner(actor)
			or prop != PROPERTY or role != "reviewer"):
		frappe.throw("للمراجع المالي فقط.", frappe.PermissionError)


def _counts(sessions, reviews):
	return {
		"open": sum(s["status"] == "Open" for s in sessions),
		"variance": sum(s["status"] == "Closed" and round(s.get("variance") or 0, 2) != 0 and s.get("variance_status") != "Approved" for s in sessions),
		"tickets": sum(s.get("ticket_sales", {}).get("matched") is False for s in sessions),
		"pending": sum(count for status, count in reviews if status == "Pending"),
		"approved": sum(count for status, count in reviews if status == "Approved"),
	}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def overview(property: str):
	_guard(property)
	summary = _summary(property)
	return {"configured": _configured(property), **summary,
		"carried": _carried_shifts(property, summary["date"])}


def _carried_shifts(property, day):
	"""Owner display only. Keep prior sessions out of daily counts and audit holds."""
	from kamra.sarawat_daily import _money
	rows = frappe.db.sql("""
		SELECT s.name, s.business_date, COALESCE(NULLIF(c.cashier_id, ''), s.cashier),
		       s.expected_cash, s.opening_float
		FROM `tabCashier Session` s
		LEFT JOIN `tabCashier` c ON c.name = s.cashier
		WHERE s.property = %s AND s.status = 'Open' AND s.business_date < %s
		ORDER BY s.business_date, s.opened_at, s.name
	""", (property, day))
	return [
		{"session": name, "day": str(date), "cashier": cashier,
		 "expected": float(_money(expected) - _money(opening)) if expected is not None else None}
		for name, date, cashier, expected, opening in rows
	]


def _summary(property, *, include_open=False):
	from kamra.cashier import shift_report
	report = shift_report(property)
	reviews = frappe.db.sql("""
		SELECT r.status, COUNT(*) FROM `tabKamra Transfer Review` r
		WHERE r.property = %s AND r.status IN ('Pending', 'Approved')
		AND NOT EXISTS (SELECT 1 FROM `tabKamra Posting Record` p
			WHERE p.transfer_key = r.reference_key AND p.status = 'Posted')
		GROUP BY r.status
	""", (property,))
	summary = {"date": report["business_date"], "counts": _counts(report["sessions"], reviews)}
	if include_open:
		summary["openShifts"] = [
			{"session": s["name"], "cashier": s.get("cashier_id") or s["cashier"]}
			for s in report["sessions"] if s["status"] == "Open"
		]
	return summary


def _provider(property):
	from kamra.assistant import _settings
	s = _settings(property)
	if not s or not s.enabled or (s.base_url or "https://api.openai.com/v1").rstrip("/") != "https://api.openai.com/v1":
		return None
	return s if s.get_password("api_key", raise_exception=False) else None


@frappe.whitelist(methods=["POST"])
@require_perm("Copilot Conversation", "ask_agent")
def question(property: str, message: str):
	_guard(property)
	if not isinstance(message, str) or not 1 <= len(message.strip()) <= 1200 or "sk-" in message:
		frappe.throw("تحقق من السؤال ولا تُدخل مفاتيح سرية.")
	s = _provider(property)
	if not s:
		frappe.throw("لم يكتمل إعداد OpenAI.")
	import requests
	try:
		response = requests.post(
			"https://api.openai.com/v1/chat/completions",
			headers={"Authorization": "Bearer " + s.get_password("api_key")},
			json={"model": s.model or "gpt-4o-mini", "store": False,
				"max_completion_tokens": 600,
				"messages": [
					{"role": "system", "content": "أجب بالعربية للإرشاد فقط. لا تملك وصولاً لسجلات الفندق أو أدوات تنفيذ، ولا تدّع تنفيذ أي إجراء."},
					{"role": "user", "content": message.strip()}]},
			timeout=(5, 30), allow_redirects=False)
		if response.status_code == 200:
			answer = response.json()["choices"][0]["message"]["content"]
			if isinstance(answer, str) and answer.strip():
				return answer
	except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
		pass
	frappe.throw("تعذر الاتصال بالمزوّد. تحقق من صلاحية المفتاح والنموذج والرصيد.")


def _configured(property):
	try:
		return bool(_provider(property))
	except Exception:
		# An unavailable secret must not interrupt local monitoring.
		return False
