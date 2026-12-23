"""Owner-confirmed transfer of closed reception cash. No collection or session writes."""
from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import nowdate

from kamra.authz import is_agent_identity, require_cashier_pin, require_perm
from kamra.sarawat_daily import COMPANY, _money
from kamra.sarawat_finance_scope import OFFICIAL, PROPERTY
from kamra.sarawat_monitor import _guard
from kamra.sarawat_shift_reports import _detail

MAIN = "1111 - الصندوق الرئيسي - S"
FIELDS = ["name", "user", "cashier", "status", "business_date", "opened_at", "closed_at",
          "opening_float", "expected_cash", "counted_cash", "variance", "drops", "paid_outs", "petty_cash"]


def _authorize(property):
    if (property != PROPERTY or frappe.local.site != OFFICIAL or is_agent_identity()
            or getattr(frappe.flags, "kamra_agent_call", False)):
        frappe.throw("لصاحب الحساب فقط", frappe.PermissionError)
    _guard(property)
    from kamra_erpnext_integration.owner_control_scope import company_is_verified_property
    if (frappe.conf.get("kamra_finance_company") != COMPANY
            or frappe.conf.get("kamra_finance_property") != PROPERTY
            or not company_is_verified_property(COMPANY, PROPERTY)
            or frappe.db.get_value("Company", COMPANY, "default_currency") != "YER"):
        frappe.throw("تعذر التحقق من الشركة", frappe.PermissionError)


def _key(session):
    from kamra_erpnext_integration.pos_posting_review import source_key
    return source_key(COMPANY, PROPERTY, "owner-cash-handover:" + session)


def _mapping():
    accounts = (frappe.conf.get("kamra_native_room_receipt_accounts") or {}).get("cashiers") or {}
    valid = set(frappe.get_all("Account", filters=dict(company=COMPANY, root_type="Asset",
        account_type="Cash", is_group=0, disabled=0, account_currency="YER"), pluck="name"))
    return {k: v for k, v in accounts.items() if MAIN in valid and v in valid and v != MAIN
            and v.startswith(("1112 - ", "1113 - ", "1118 - ")) and list(accounts.values()).count(v) == 1}


def _verified_journal(voucher, source, amount):
    rows = frappe.db.sql("""SELECT g.account,g.debit,g.credit FROM `tabGL Entry` g
        JOIN `tabJournal Entry` j ON j.name=g.voucher_no AND j.company=g.company AND j.docstatus=1
        WHERE g.voucher_type='Journal Entry' AND g.voucher_no=%s AND g.company=%s AND g.is_cancelled=0""",
        (voucher, COMPANY))
    return len(rows) == 2 and {(a, _money(d), _money(c)) for a, d, c in rows} == {
        (MAIN, amount, 0), (source, 0, amount)}


def _handover_marker(record, s, amount):
    if record.review_reason:
        return record.review_reason == "Owner cash handover: " + s.name
    # Older posted markers may have lost their review text. Require a unique
    # submitted transfer with the original session-specific signed remark.
    if (_money(s.counted_cash) != amount or any(_money(v) for v in
            (s.variance, s.opening_float, s.drops, s.paid_outs, s.petty_cash))):
        return False
    rows = frappe.db.sql("""SELECT j.user_remark FROM `tabJournal Entry` j
        JOIN `tabKamra Posting Record` p ON p.journal_entry=j.name
        WHERE j.name=%s AND j.company=%s AND j.docstatus=1 AND j.voucher_type='Journal Entry'
          AND j.posting_date=p.posting_date AND j.posting_date >= %s
          AND p.source_key=%s AND p.status='Posted'
          AND NOT EXISTS (SELECT 1 FROM `tabKamra Posting Record` x
                          WHERE x.journal_entry=j.name AND x.name<>p.name)""",
        (record.journal_entry, COMPANY, s.business_date, _key(s.name)))
    if len(rows) != 1:
        return False
    prefix = f"استلام عهدة {s.cashier} / {s.name} / "
    remark = rows[0][0] or ""
    return remark.startswith(prefix) and bool(remark[len(prefix):].strip())


def _row(s, source):
    expected = _money(s.expected_cash) - _money(s.opening_float)
    amount = max(expected, Decimal(0))
    row = dict(session=s.name, cashier=s.cashier, day=str(s.business_date), account=source,
        closed=str(s.closed_at or ""), expected=float(expected), counted=float(_money(s.counted_cash)),
        variance=float(_money(s.variance)), received=0, remaining=float(amount), state="review", voucher="")
    if s.status == "Open":
        return dict(row, state="open")
    if s.status != "Closed" or not s.closed_at or not source or amount <= 0:
        return row
    record = frappe.db.get_value("Kamra Posting Record", {"source_key": _key(s.name)},
        ["status", "company", "source_property", "journal_entry", "review_reason"], as_dict=True)
    if record:
        if (record.status == "Posted" and record.company == COMPANY and record.source_property == PROPERTY
                and record.review_reason == "Closed till receipt correction: " + s.name and record.journal_entry):
            from kamra_erpnext_integration.receipt_correction import posted
            pairs = posted(session=s.name)
            if (len(pairs) == 1 and pairs[0]["journal"] == record.journal_entry
                    and pairs[0]["account"] == source and pairs[0]["amount"] == amount
                    and _money(s.counted_cash) == amount and not s.variance):
                return dict(row, state="corrected", remaining=0, voucher=record.journal_entry)
            return dict(row, state="conflict", remaining=None)
        if (record.status == "Posted" and record.company == COMPANY and record.source_property == PROPERTY
                and record.journal_entry and _handover_marker(record, s, amount)
                and _verified_journal(record.journal_entry, source, amount)):
            return dict(row, state="received", received=float(amount), remaining=0, voucher=record.journal_entry)
        return dict(row, state="conflict", remaining=None)
    if (any(_money(v) for v in (s.drops, s.paid_outs, s.petty_cash, s.variance, s.opening_float))
            or _money(s.counted_cash) != amount):
        return row
    return dict(row, state="pending")


def _snapshot():
    mapping = _mapping()
    sessions = frappe.get_all("Cashier Session", filters={"property": PROPERTY,
        "status": ["in", ["Closed", "Open"]]}, fields=FIELDS, order_by="opened_at desc", limit_page_length=0)
    rows = [_row(s, mapping.get(s.cashier)) for s in sessions
            if s.status == "Open" or s.expected_cash or s.counted_cash or s.variance]
    balances = {a: _money(v) for a, v in frappe.db.sql("""SELECT account,SUM(debit-credit)
        FROM `tabGL Entry` WHERE company=%s AND is_cancelled=0 AND account IN %s GROUP BY account""",
        (COMPANY, tuple(mapping.values()) or ("",)))}
    for r in rows:
        if r["state"] != "pending":
            continue
        related = [x for x in rows if x["account"] == r["account"]]
        if (any(x["state"] in ("review", "conflict") for x in related)
                or sum(_money(x["remaining"]) for x in related) != balances.get(r["account"])):
            r.update(state="review", remaining=None)
    return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def overview(property: str):
    _authorize(property)
    return dict(main=MAIN, rows=_snapshot(), pin=bool(frappe.db.get_value("Property", PROPERTY, "require_cashier_pin")))


def _check_receipts(s, source, amount):
    info = _detail(s, True)
    cash = [r for r in info["receipts"] if r["mode"] == "Cash"]
    if (not cash or info["exceptions"] or len({r["voucher"] for r in cash}) != len(cash)
            or any(r["state"] != "مطابق" or r["account"] != source for r in cash)
            or sum(_money(r["amount"]) for r in cash) != amount):
        frappe.throw("سندات الوردية تحتاج مطابقة قبل التسليم")


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def receive(property: str, session: str, amount: str, account: str, confirmed: str, pin: str = ""):
    _authorize(property)
    if (not isinstance(session, str) or not session or confirmed != "received:" + session
            or not isinstance(amount, str) or len(amount) > 20):
        frappe.throw("يلزم تأكيد استلام النقد فعليًا")
    require_cashier_pin(PROPERTY, pin)
    try:
        actual = Decimal(amount)
        if not actual.is_finite() or actual <= 0 or actual != _money(actual):
            raise ValueError
    except (InvalidOperation, ValueError):
        frappe.throw("مبلغ غير صالح")
    # Lock the source session first. The unique posting key also guards two
    # requests using different database snapshots. No explicit commit here.
    s = frappe.db.get_value("Cashier Session", dict(name=session, property=PROPERTY, status="Closed"),
        FIELDS, as_dict=True, for_update=True)
    if not s:
        frappe.throw("يلزم إقفال الوردية أولاً")
    source = _mapping().get(s.cashier)
    if not source or account != source or actual != _money(s.expected_cash) or actual != _money(s.counted_cash):
        frappe.throw("المبلغ أو الصندوق لا يطابق الوردية")
    for name in sorted((MAIN, source)):
        frappe.db.get_value("Account", name, "name", for_update=True)
    key = _key(session)
    if frappe.db.get_value("Kamra Posting Record", {"source_key": key}, "name", for_update=True):
        frappe.throw("سبق تسجيل الاستلام أو توجد تسوية تحتاج مراجعة")
    row = next((r for r in _snapshot() if r["session"] == session), None)
    if not row or row["state"] != "pending" or _money(row["remaining"]) != actual:
        frappe.throw("راجع رصيد العهدة وحالة التسليم قبل المتابعة")
    _check_receipts(s, source, actual)
    day = str(frappe.db.get_value("Property", PROPERTY, "business_date", for_update=True))
    if not str(s.business_date) <= day <= nowdate():
        frappe.throw("تحقق من تاريخ العمل قبل التحويل")
    from kamra_erpnext_integration.native_cash import _posting_identity
    actor = frappe.session.user
    with _posting_identity():
        journal = frappe.get_doc(dict(doctype="Journal Entry", voucher_type="Journal Entry", company=COMPANY,
            posting_date=day, user_remark=f"استلام عهدة {s.cashier} / {session} / {actor}",
            accounts=[dict(account=MAIN, debit_in_account_currency=float(actual)),
                      dict(account=source, credit_in_account_currency=float(actual))])).insert()
        journal.submit()
        if not _verified_journal(journal.name, source, actual):
            frappe.throw("تعذرت مطابقة طرفي التحويل")
        frappe.get_doc(dict(doctype="Kamra Posting Record", source_key=key, company=COMPANY,
            source_property=PROPERTY, posting_date=day, journal_entry=journal.name, status="Posted",
            review_reason="Owner cash handover: " + session)).insert(ignore_permissions=True)
    return dict(voucher=journal.name)
