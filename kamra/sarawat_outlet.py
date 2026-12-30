"""Personal outlet assignments on the official site, limited to cashier sessions."""

import frappe

from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY

ROLE = "Sarawat Outlet Cashier"
COUNTERS = {"HILMI": ("grocery", "البقالة"), "NOUREDDIN": ("shisha", "الشيش")}


def limited(user=None):
	user = user or frappe.session.user
	return frappe.local.site == OFFICIAL and user not in ("Guest", "Administrator") and ROLE in frappe.get_roles(user)


def check(ok):
	if not ok:
		frappe.throw("لا توجد صلاحية مطابقة لهذا المنفذ والصندوق. راجع الإدارة.", frappe.PermissionError)


def resolve(cashier, grants):
	check(cashier in COUNTERS)
	activity, title = COUNTERS[cashier]
	outlet = PROPERTY + "-" + title
	terminal = PROPERTY + "-صندوق " + title
	expected = {"POS Outlet": outlet, "Cashier Terminal": terminal}
	check(len(grants) == 2 and all(g.applicable_for == "Cashier Session" and not g.apply_to_all_doctypes
		for g in grants) and {g.allow: g.for_value for g in grants} == expected)
	return activity, outlet, terminal


def assignment(user=None):
	user = user or frappe.session.user
	check(limited(user) and user not in ("Administrator", "Guest")
		and frappe.conf.get("kamra_finance_company") == "sarawatpark"
		and frappe.conf.get("kamra_finance_property") == PROPERTY
		and frappe.db.exists("User", dict(name=user, enabled=1, user_type="Website User")))
	cashiers = frappe.get_all("Cashier", filters=dict(user=user, disabled=0),
		fields=["name", "cashier_id", "property", "is_floating", "max_cash_refund"])
	check(len(cashiers) == 1 and cashiers[0].property == PROPERTY and not cashiers[0].is_floating
		and not cashiers[0].max_cash_refund)
	rows = frappe.get_all("User Permission", filters={"user": user, "allow": ["in", ["Cashier Terminal", "POS Outlet"]]},
		fields=["allow", "for_value", "applicable_for", "apply_to_all_doctypes"])
	activity, outlet, terminal = resolve(cashiers[0].cashier_id, rows)
	check(frappe.db.exists("POS Outlet", dict(name=outlet, property=PROPERTY, disabled=0))
		and frappe.db.exists("Cashier Terminal", dict(name=terminal, property=PROPERTY, disabled=0, outlet=outlet)))
	return frappe._dict(activity=activity, outlet=outlet, terminal=terminal, cashier=cashiers[0].name)


def require_session(outlet, session=None):
	from kamra.business_date import get_business_date
	a = assignment()
	check(outlet == a.outlet)
	rows = frappe.get_all("Cashier Session", filters=dict(property=PROPERTY, user=frappe.session.user,
		status="Open"), fields=["name", "cashier", "cashier_terminal", "outlet", "business_date"])
	if not rows:
		frappe.throw("افتح وردية المنفذ أولاً.")
	check(len(rows) == 1 and rows[0].cashier == a.cashier and rows[0].cashier_terminal == a.terminal
		and rows[0].outlet == outlet and (not session or rows[0].name == session))
	if str(rows[0].business_date) != str(get_business_date(PROPERTY)):
		frappe.throw("طابق ورديتك السابقة قبل التحصيل.")
	return rows[0].name


def open_sessions():
	"""Current locking read shared with the outlet readiness check (no shift creation)."""
	return frappe.db.sql("""SELECT name, cashier, cashier_terminal, outlet
		FROM `tabCashier Session` WHERE property=%s AND `user`=%s AND status='Open'
		FOR UPDATE""", (PROPERTY, frappe.session.user), as_dict=True)


def readiness(a):
	from kamra.sarawat_current_till import require_reception_day
	require_reception_day(PROPERTY)
	rows = open_sessions()
	check(not rows or (len(rows)==1 and rows[0].cashier == a.cashier and
		rows[0].cashier_terminal == a.terminal and rows[0].outlet == a.outlet))
	if not rows and frappe.db.exists("Cashier Session", dict(cashier_terminal=a.terminal, status="Open")):
		frappe.throw("الصندوق مشغول بوردية أخرى.")
	return rows[0].name if rows else None


def shift(action, session, counted):
	from kamra import cashier
	from kamra.authz import require_cashier_pin
	check(frappe.db.get_value("Property", PROPERTY, "name", for_update=True))
	a = assignment()
	require_cashier_pin(PROPERTY)
	rows = open_sessions()
	if action == "open":
		check(not rows and not session and not counted)
		cashier._open_session(PROPERTY, 0, None, a.terminal)
		require_session(a.outlet)
	else:
		check(action == "close" and len(rows) == 1 and rows[0].name == session
			and rows[0].cashier == a.cashier and rows[0].cashier_terminal == a.terminal
			and rows[0].outlet == a.outlet)
		check(counted.isascii() and counted.isdigit() and len(counted) <= 12)
		cashier._close_session(session, int(counted), "", None, None, sync_handover=True)
	return {"ok": True}


def personal_or_permission(permission):
	"""Extend only the own-PIN and own-receipt endpoints, never general till access."""
	from functools import wraps
	from inspect import signature
	from kamra.authz import require_perm

	def decorate(fn):
		normal = require_perm("Cashier Session", permission)(fn)

		@wraps(normal)
		def guarded(*args, **kwargs):
			if not limited():
				return normal(*args, **kwargs)
			a = assignment()
			bound = signature(fn).bind(*args, **kwargs).arguments
			check(bound.get("property", PROPERTY) == PROPERTY)
			if permission == "view_tills":
				order = bound["order"]
				check(isinstance(order, str) and frappe.db.exists("POS Order",
					dict(name=order, outlet=a.outlet, property=PROPERTY, owner=frappe.session.user, paid=1)))
			else:
				check(permission == "use_pin")
			return fn(*args, **kwargs)
		return guarded
	return decorate
