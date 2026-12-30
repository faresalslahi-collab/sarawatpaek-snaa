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
          "variance_status", "variance_approved_by", "opening_float", "expected_cash", "counted_cash", "variance", "drops", "paid_outs", "petty_cash"]


def _authorize(property):
    if (property != PROPERTY or frappe.local.site != OFFICIAL or is_agent_identity()
            or getattr(frappe.flags, "kamra_agent_call", False)):
        frappe.throw("لصاحب الحساب فقط", frappe.PermissionError)
    _guard(property)
    _company()


def _company():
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


def _handover_marker(record, s, amount, review=None):
    if record.review_reason:
        return record.review_reason == "Owner cash handover: " + s.name
    # Older posted markers may have lost their review text. Require a unique
    # submitted transfer with the original session-specific signed remark.
    if (_money(s.counted_cash) != amount or any(_money(v) for v in
            (s.variance, s.opening_float, s.drops, s.paid_outs, s.petty_cash))) and review != "verified":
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


def _opening_review(s, source):
    """Only the documented one-riyal entry error. Require owner signoff and all five ERP proofs."""
    if (s.status != "Closed" or not s.closed_at or not source or not source.startswith("1113 - ")
            or str(s.business_date) != "2026-12-28" or s.cashier != "AYMEN"
            or (s.opening_float, s.expected_cash, s.counted_cash, s.variance) != (1, 48001, 48000, -1)
            or any((s.drops, s.paid_outs, s.petty_cash)) or frappe.local.site != OFFICIAL):
        return None
    from kamra.sarawat_room_alerts import is_monitor_owner
    if s.variance_status != "Approved" or not is_monitor_owner(s.variance_approved_by):
        return "unsigned"
    info = _detail(s, True)
    receipts = info["receipts"]
    expected = {"ACC-JV-2026-00075": 10000, "ACC-JV-2026-00076": 12000,
                "ACC-JV-2026-00077": 8000, "ACC-PAY-2026-00012": 10000, "ACC-JV-2026-00080": 8000}
    if (info["exceptions"] or len(receipts) != len(expected)
            or len({r["id"] for r in receipts}) != len(expected)
            or any(r["mode"] != "Cash" or r["account"] != source or r["state"] != "مطابق" for r in receipts)
            or {r["voucher"]: _money(r["amount"]) for r in receipts} != expected):
        return "unverified"
    return "verified"


def _row(s, source):
    expected = _money(s.expected_cash) - _money(s.opening_float)
    amount = max(expected, Decimal(0))
    row = dict(session=s.name, cashier=s.cashier, day=str(s.business_date), account=source,
        closed=str(s.closed_at or ""), expected=float(expected), counted=float(_money(s.counted_cash)),
        variance=float(_money(s.variance)), received=0, remaining=float(amount), state="review", voucher="")
    if s.status == "Open":
        return dict(row, state="open")
    if s.status == "Closed" and not any(_money(v) for v in (
            s.expected_cash, s.counted_cash, s.variance, s.opening_float, s.drops, s.paid_outs, s.petty_cash)):
        return dict(row, state="empty")
    if s.status != "Closed" or not s.closed_at or not source or amount <= 0:
        return row
    review = _opening_review(s, source)
    if review:
        row["opening_review"] = review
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
                and record.journal_entry and _handover_marker(record, s, amount, review)
                and _verified_journal(record.journal_entry, source, amount)):
            return dict(row, state="received", received=float(amount), remaining=0, voucher=record.journal_entry)
        return dict(row, state="conflict", remaining=None)
    if review == "verified":
        return dict(row, state="pending")
    if (any(_money(v) for v in (s.drops, s.paid_outs, s.petty_cash, s.variance, s.opening_float))
            or _money(s.counted_cash) != amount):
        return row
    return dict(row, state="pending")


def _shift_labels(sessions, rows):
    """Display only. Number by employee and business day before UI sorting."""
    counts = {}
    for session, row in sorted(zip(sessions, rows), key=lambda pair: (
            str(pair[0].opened_at or ""), pair[0].name)):
        key = (session.user or session.cashier, str(session.business_date))
        counts[key] = counts.get(key, 0) + 1
        row.update(shift_no=counts[key], opened=str(session.opened_at or ""),
                   opening=getattr(session, "opening_float", None),
                   closing_expected=getattr(session, "expected_cash", None))


def _snapshot(scope=None):
    mapping = _mapping()
    sessions = frappe.get_all("Cashier Session", filters={**(scope or {}), "property": PROPERTY,
        "status": ["in", ["Closed", "Open"]]}, fields=FIELDS, order_by="opened_at desc", limit_page_length=0)
    rows = [_row(s, mapping.get(s.cashier)) for s in sessions]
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
    requests = {q.shift: q for q in frappe.get_all(REQUEST, filters={"shift": ["in", [r["session"] for r in rows]]},
        fields=["shift", "creation", "received_at", "requested_by", "cashier", "amount", "source_account", "voucher"],
        limit_page_length=0)} if rows else {}
    for s in sessions:
        q = requests.get(s.name)
        if q and (q.requested_by != s.user or q.cashier != s.cashier):
            frappe.throw("راجع صاحب طلب التسليم")
    for r in rows:
        q = requests.get(r["session"])
        if q:
            r.update(requested=str(q.creation), received_at=str(q.received_at or ""))
            if (q.source_account != r["account"] or _money(q.amount) != _money(r["expected"])
                    or (q.voucher and q.voucher != r["voucher"])):
                r.update(state="conflict", remaining=None)
    _shift_labels(sessions, rows)
    return rows


def _visible_rows(scope=None):
    """Only decorate already authorized shifts. Never used to calculate or receive cash."""
    rows = _snapshot(scope)
    if not rows:
        return rows
    by_shift = {row["session"]: row for row in rows}
    for row in rows:
        row["transfers"] = []
    # Attribute by original request time even when the owner settles after closing.
    items = frappe.db.sql("""
        SELECT s.name AS shift_id,t.name AS id,t.status,t.provider,t.reference,t.amount,t.currency,
               COALESCE(NULLIF(t.source_reservation,''),NULLIF(t.source_event,''),t.source_order) AS source,
               room.room_number AS room,
               (SELECT COUNT(*) FROM `tabKamra Posting Record` p
                WHERE p.company=%(company)s AND p.source_property=t.property
                  AND p.transfer_key=NULLIF(t.reference_key,'')) AS markers,
               (SELECT COUNT(*) FROM `tabKamra Posting Record` p
                LEFT JOIN `tabJournal Entry` j ON j.name=p.journal_entry AND j.company=p.company AND j.docstatus=1
                LEFT JOIN `tabPayment Entry` e ON e.name=p.payment_entry AND e.company=p.company AND e.docstatus=1
                WHERE p.company=%(company)s AND p.source_property=t.property AND p.status='Posted'
                  AND p.transfer_key=NULLIF(t.reference_key,'')
                  AND ((j.name IS NOT NULL AND e.name IS NULL) OR (e.name IS NOT NULL AND j.name IS NULL))) AS posted
        FROM `tabCashier Session` s
        JOIN `tabKamra Transfer Review` t ON t.property=s.property AND t.collector=s.user
          AND t.creation>=s.opened_at AND (s.status='Open' OR t.creation<=s.closed_at)
        LEFT JOIN `tabReservation` v ON v.name=t.source_reservation AND v.property=t.property
        LEFT JOIN `tabRoom` room ON room.name=v.room AND room.property=t.property
        WHERE s.property=%(prop)s AND s.name IN %(sessions)s AND COALESCE(s.outlet,'')=''
        ORDER BY t.creation DESC,t.name DESC
    """, dict(company=COMPANY, prop=PROPERTY, sessions=tuple(by_shift)), as_dict=True)
    for item in items:
        phase = {"Approved": "approved", "Rejected": "rejected", "Pending": "pending"}.get(item.status, "review")
        if item.markers:
            phase = "posted" if item.markers == item.posted == 1 and item.status == "Approved" else "review"
        by_shift[item.shift_id]["transfers"].append(dict(
            id=item.id, source=item.source or "—", room=item.room, provider=item.provider,
            reference=item.reference, amount=item.amount, currency=item.currency, phase=phase))
    return rows


def _collections(rows, payments, excluded):
    """One collection per receipt. Requests and cash handovers are not receipts."""
    from collections import defaultdict
    by_shift = {r["session"]: r for r in rows}
    cash = defaultdict(Decimal)
    bank = defaultdict(list)
    for tx in payments:
        if tx.name in excluded:
            continue
        if tx.mode == "Cash":
            cash[tx.session] += _money(tx.amount)
        else:
            bank[tx.reference].append(tx)
    from collections import Counter
    counts = Counter(t["reference"] for row in rows for t in row["transfers"] if t["phase"] != "rejected")
    for sid, row in by_shift.items():
        totals = dict.fromkeys(("JIB", "KURAIMI", "ONE_CASH", "pending", "approved"), Decimal(0))
        review = False
        for item in row["transfers"]:
            phase, ref = item["phase"], item["reference"]
            if phase == "rejected":
                continue
            value = _money(item["amount"])
            if (not ref or counts[ref] != 1 or item["currency"] != "YER" or value <= 0
                    or item["provider"] not in ("JIB", "KURAIMI", "ONE_CASH")):
                review = True
                continue
            if phase in ("approved", "pending"):
                totals[phase] += value
            elif (phase == "posted" and len(bank[ref]) == 1 and bank[ref][0].session == sid
                  and _money(bank[ref][0].amount) == value):
                totals[item["provider"]] += value
            else:
                review = True
        total = cash[sid] + totals["JIB"] + totals["KURAIMI"] + totals["ONE_CASH"]
        row["collection"] = dict(**{k:float(v) for k,v in totals.items()}, cash=float(cash[sid]),
            total=float(total), due=row["remaining"] if row["state"] not in ("review","conflict") else None,
            review=review)
    return rows


def _collection_rows(scope=None):
    rows = _visible_rows(scope)
    if not rows:
        return rows
    from kamra_erpnext_integration.receipt_correction import posted
    payments = frappe.db.sql("""
        SELECT name,session,mode,amount,reference FROM `tabCashier Transaction`
        WHERE property=%s AND session IN %s AND kind='Payment' AND amount>0
          AND mode IN ('Cash','Bank Transfer')
    """, (PROPERTY, tuple(r["session"] for r in rows)), as_dict=True)
    days = [r["day"] for r in rows]
    from kamra_erpnext_integration.advance_void import posted as voids
    corrections = posted(first=min(days), last=max(days)) + voids(min(days), max(days), None)
    excluded = {p["tx"] for p in corrections}
    if any(p.get("room_pair") for p in corrections):
        from kamra.sarawat_correction_view import shift_detail
        from kamra_erpnext_integration.closed_room_cash import CASES
        rooms = {}
        for p in corrections:
            if p.get("room_pair"):
                bill = frappe.db.get_value("Folio Payment", p["payment"], "parent")
                rooms[p["payment"]] = CASES.get(bill, ("—",))[0]
        shift_detail(rows, payments, corrections, rooms)
    return _collections(rows, payments, excluded)


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def overview(property: str):
    _authorize(property)
    rows = _collection_rows()
    desk = _desk_cashiers()
    for r in rows:
        r["needs_request"] = r["cashier"] in desk
    rows.sort(key=lambda r: not (r.get("requested") and r["state"] == "pending"))
    return dict(main=MAIN, rows=rows, pin=bool(frappe.db.get_value("Property", PROPERTY, "require_cashier_pin")))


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
    if not source or account != source or actual != _money(s.counted_cash) or (
            actual != _money(s.expected_cash) and _opening_review(s, source) != "verified"):
        frappe.throw("المبلغ أو الصندوق لا يطابق الوردية")
    for name in sorted((MAIN, source)):
        frappe.db.get_value("Account", name, "name", for_update=True)
    key = _key(session)
    if frappe.db.get_value("Kamra Posting Record", {"source_key": key}, "name", for_update=True):
        frappe.throw("سبق تسجيل الاستلام أو توجد تسوية تحتاج مراجعة")
    row = next((r for r in _snapshot() if r["session"] == session), None)
    if not row or row["state"] != "pending" or _money(row["remaining"]) != actual:
        frappe.throw("راجع رصيد العهدة وحالة التسليم قبل المتابعة")
    request = frappe.db.get_value(REQUEST, {"shift": session},
        ["name", "cashier", "requested_by", "source_account", "amount", "voucher"], as_dict=True, for_update=True)
    if (not request and s.cashier in _desk_cashiers()) or (request and (
            request.voucher or request.requested_by != s.user or request.cashier != s.cashier
            or request.source_account != source or _money(request.amount) != actual)):
        frappe.throw("يلزم طلب تسليم مطابق من صاحب الوردية")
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
    if request:
        frappe.db.set_value(REQUEST, request.name, {"received_at": frappe.utils.now_datetime(), "voucher": journal.name})
    return dict(voucher=journal.name)


REQUEST = "Kamra Custody Request"


def _desk_cashiers():
    return set(frappe.get_all("Cashier", filters=dict(property=PROPERTY, cashier_id=["in", ["AYMEN", "ABDO"]]), pluck="name"))


def _scope(property):
    from kamra.sarawat_reception import limited, scope, deny
    if (property != PROPERTY or not limited() or "Front Desk" not in frappe.get_roles()
            or is_agent_identity() or getattr(frappe.flags, "kamra_agent_call", False)):
        deny()
    filters = scope(property)
    if filters.get("user") != frappe.session.user or filters.get("cashier") not in _desk_cashiers():
        deny()
    _company()
    return filters


def _closed(session, filters, lock=False):
    if not isinstance(session, str) or not session:
        frappe.throw("الوردية غير متاحة", frappe.PermissionError)
    s = frappe.db.get_value("Cashier Session", dict(filters, name=session, property=PROPERTY, status="Closed"),
                            FIELDS, as_dict=True, for_update=lock)
    if not s or not s.closed_at:
        frappe.throw("الوردية غير متاحة", frappe.PermissionError)
    return s


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def mine(property: str):
    return {"rows": _collection_rows(_scope(property)), "employee": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "operate_till")
def request_handover(property: str, session: str):
    filters = _scope(property)
    s = _closed(session, filters, lock=True)
    row = next((r for r in _snapshot(filters) if r["session"] == session), None)
    if not row or row["state"] != "pending" or not row["remaining"]:
        frappe.throw("تحقق من مطابقة النقد وحالة الوردية")
    if not row.get("requested"):
        _check_receipts(s, row["account"], _money(row["remaining"]))
        frappe.get_doc(dict(doctype=REQUEST, shift=s.name, cashier=s.cashier, requested_by=s.user,
                            amount=row["remaining"], source_account=row["account"])).insert(ignore_permissions=True)
    return {"requested": True}


@frappe.whitelist(methods=["POST"])
@require_perm("Cashier Session", "view_tills")
def statement(property: str, session: str):
    from kamra.sarawat_reception import limited
    from kamra.sarawat_departures import _active_estimates
    from kamra.sarawat_attribution import summaries
    if limited():
        filters = _scope(property)
    else:
        _authorize(property)
        filters = {}
    s = _closed(session, filters)
    result = _detail(s, True)
    result["activity"] = frappe.db.sql("""
        SELECT l.action_type AS action, l.reference_name AS stay, l.executed_at AS at_time,
               r.room_number AS unit
        FROM `tabAgent Action Log` l
        JOIN `tabReservation` v ON v.name=l.reference_name AND v.property=l.property
        LEFT JOIN `tabRoom` r ON r.name=v.room AND r.property=l.property
        WHERE l.property=%s AND l.actor=%s AND l.reference_doctype='Reservation'
          AND l.action_type IN ('check_in','check_out')
          AND l.executed_at BETWEEN %s AND %s ORDER BY l.executed_at
    """, (PROPERTY, s.user, s.opened_at, s.closed_at), as_dict=True)
    values = _active_estimates(r["stay"] for r in result["stays"])
    for r in result["stays"]:
        if r["stay"] in values:
            r["expected_due"] = values[r["stay"]]["due"]
    result["attribution"] = summaries(property, [s.name]).get(s.name)
    rows = _collection_rows(filters)
    result["custody"] = next((r for r in rows if r["session"] == session), None)
    result.update(drops=s.drops, paid_outs=s.paid_outs, petty_cash=s.petty_cash)
    return result
