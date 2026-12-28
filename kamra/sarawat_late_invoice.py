"""Review only recorded departures. Reuse the existing folio issuer, never check out or collect."""
import secrets
import time
from contextvars import ContextVar
from datetime import date
from decimal import Decimal

import frappe
from kamra.authz import require_perm
from kamra.sarawat_finance_scope import PROPERTY, OFFICIAL
from kamra.sarawat_reception_discount import ROOM_CODES

_approved = ContextVar("late_invoice", default=None)


def _require(ok):
    if not ok:
        frappe.throw("تعذر الاعتماد. راجع المغادرة والسداد وحالة الفاتورة واطلب معاينة جديدة.", frappe.PermissionError)


def _day(lock=False):
    value = frappe.db.get_value("Property", PROPERTY, "business_date", for_update=lock)
    _require(value)
    return str(value)


def guard(doc):
    """Protect prior-day closures even through the ordinary desk/API path."""
    if (frappe.local.site != OFFICIAL or doc.property != PROPERTY or not doc.reservation
            or (doc.folio_type or "Guest") != "Guest" or doc.status != "Closed"):
        return
    before = doc.get_doc_before_save()
    if not before or before.status != "Open":
        return
    stay = frappe.db.get_value("Reservation", doc.reservation,
        ["status", "room_type", "check_out_business_date"], as_dict=True, for_update=True)
    if not stay or stay.status != "Checked Out":
        return
    code = frappe.db.get_value("Room Type", stay.room_type, "room_type_code")
    if code in ROOM_CODES and str(stay.check_out_business_date) != _day(True):
        if _approved.get() != (frappe.session.user, doc.name, doc.reservation):
            frappe.throw("إغلاق فاتورة غرفة من يوم مغادرة سابق يتطلب اعتماد فارس من المدير الذكي.")


def _reason(row, day):
    if row.status != "Checked Out" or not row.departed or not row.out_day or str(row.out_day) > day:
        return "لم تثبت المغادرة الفعلية ويومها. راجع الإقامة ولا تكرر التحصيل."
    if row.group_booking or row.company or row.other_bill or row.invoice_number or row.closed_on:
        return "راجع الفواتير المرتبطة أو بيانات الإصدار قبل الإغلاق."
    return ""


def _rows(day, name=None, lock=False):
    sql = """
        SELECT f.name AS folio, f.reservation, f.grand_total AS total, f.invoice_number,
          (SELECT u.full_name FROM `tabCashier Transaction` fp JOIN `tabUser` u ON u.name=fp.posted_by
           WHERE fp.folio=f.name AND fp.property=f.property AND fp.kind='Payment' AND fp.amount>0
           ORDER BY fp.posted_at DESC, fp.name DESC LIMIT 1) AS recorded_by,
          f.closed_on, s.status, s.actual_check_out AS departed, s.check_out_business_date AS out_day,
          s.check_out_date AS due, s.company, s.group_booking, r.room_number AS room,
          EXISTS(SELECT 1 FROM `tabFolio` b WHERE b.reservation=s.name AND b.name<>f.name) AS other_bill
        FROM `tabFolio` f JOIN `tabReservation` s ON s.name=f.reservation AND s.property=f.property
        JOIN `tabRoom Type` t ON t.name=s.room_type AND t.property=f.property
        JOIN `tabRoom` r ON r.name=s.room AND r.property=f.property
        WHERE f.property=%s AND f.folio_type='Guest' AND f.status='Open'
          AND f.balance=0 AND f.grand_total>0 AND f.payments_total=f.grand_total
          AND t.room_type_code IN %s AND (s.status='Checked Out'
              OR (s.status='Checked In' AND s.check_out_date<=%s))
    """
    args = [PROPERTY, tuple(sorted(ROOM_CODES)), day]
    if name:
        sql += " AND f.name=%s"
        args.append(name)
    sql += " ORDER BY s.check_out_date, f.name"
    if lock:
        sql += " FOR UPDATE"
    rows = frappe.db.sql(sql, tuple(args), as_dict=True)
    for row in rows:
        row.reason = _reason(row, day)
        row.days = max(0, (date.fromisoformat(day) - date.fromisoformat(str(row.out_day or row.due))).days)
        row.total = str(row.total)
        row.departed = str(row.departed or "")
        row.due = str(row.due)
        row.out_day = str(row.out_day or "")
        for field in ("company", "group_booking", "invoice_number", "closed_on", "other_bill"):
            row.pop(field, None)
    return rows


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def review(property: str):
    from kamra.sarawat_monitor import _guard
    _guard(property)
    day = _day()
    return dict(day=day, rows=_rows(day))


def _evidence(doc, lock):
    from kamra.folio import _recalculate
    from kamra.sarawat_receipts import REGISTRY, _eligible
    _require(doc.status == "Open" and not doc.invoice_number and not doc.closed_on
             and doc.property == PROPERTY and doc.charges and doc.payments and not doc.group_booking)
    totals = (doc.grand_total, doc.payments_total, doc.rounding_adjustment, doc.balance)
    _recalculate(doc)
    _require(totals == (doc.grand_total, doc.payments_total, doc.rounding_adjustment, doc.balance)
             and doc.balance == 0 and doc.grand_total > 0)
    serials = []
    for p in doc.payments:
        _require(_eligible(p) and p.payment_kind in ("Payment", "Advance") and not p.refund_of)
        serial = frappe.db.get_value(REGISTRY, {"name": "FP-"+p.name, "booking": "F-"+doc.name},
                                     "serial_no", for_update=lock)
        _require(serial and serial not in serials)
        serials.append(serial)
    _require(not frappe.db.get_value("Allowance Request", {"folio": doc.name, "status": "Pending"},
                                     "name", for_update=lock))
    suffix = " FOR UPDATE" if lock else ""
    _require(not frappe.db.sql("""SELECT r.name FROM `tabKamra Transfer Review` r
        WHERE r.property=%s AND r.source_folio=%s AND (r.status='Pending' OR
        (r.status='Approved' AND NOT EXISTS (SELECT 1 FROM `tabKamra Posting Record` p
        WHERE p.transfer_key=r.reference_key AND p.status='Posted')))""" + suffix, (PROPERTY, doc.name)))
    entries = frappe.db.sql("""SELECT name, ledger, debit, credit, source_doctype, source_name FROM `tabFolio Ledger Entry`
        WHERE property=%s AND folio=%s ORDER BY name""" + suffix, (PROPERTY, doc.name))
    _require(any(e[1] == "Guest" and e[2] for e in entries))
    for book in ("Guest", "Deposit"):
        _require(sum(Decimal(str(d or 0))-Decimal(str(c or 0)) for _, b, d, c, _, _ in entries if b == book) == 0)
    for payment in doc.payments:
        credits = [Decimal(str(c)) for _, b, _, c, dt, ref in entries
                   if b == "Guest" and dt == "Folio Payment" and ref == payment.name and c]
        _require(credits == [Decimal(str(payment.amount))])
    return serials, entries


def _snapshot(day, folio, lock=False):
    _require(isinstance(folio, str) and folio)
    rows = _rows(day, folio, lock)
    _require(len(rows) == 1 and not rows[0].reason)
    doc = frappe.get_doc("Folio", folio, for_update=lock)
    receipts, entries = _evidence(doc, lock)
    _require(doc.reservation == rows[0].reservation)
    return dict(rows[0], receipts=receipts), str(doc.modified), entries


def _phrase(folio):
    return "أعتمد إغلاق " + folio


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def preview(property: str, folio: str):
    from kamra.sarawat_owner_command import _gate
    day = _day()
    actor = _gate(property, day, "kamra.sarawat_late_invoice.preview")
    snapshot = _snapshot(day, folio)
    token = secrets.token_hex(24)
    frappe.cache.set_value("late-invoice:"+token, (actor, snapshot, time.time()+180), expires_in_sec=180)
    return dict(row=snapshot[0], token=token, phrase=_phrase(folio))


@frappe.whitelist(methods=["POST"])
@require_perm("Folio", "bill")
def confirm(property: str, folio: str, token: str, typed: str, pin: str = ""):
    from kamra.sarawat_owner_command import _gate
    from kamra.api import close_folio
    day = _day(True)
    actor = _gate(property, day, "kamra.sarawat_late_invoice.confirm")
    _require(isinstance(token, str) and len(token) == 48 and typed == _phrase(folio))
    key = "late-invoice:"+token
    saved = frappe.cache.get_value(key)
    _require(saved and saved[0] == actor)
    snapshot = _snapshot(day, folio, True)
    _require(saved[1] == snapshot and time.time() < saved[2] and frappe.cache.get_value(key) == saved)
    frappe.cache.delete_value(key)
    marker = _approved.set((frappe.session.user, folio, snapshot[0]["reservation"]))
    try:
        result = close_folio(folio, pin=pin or None)
        _require(result.get("invoice_number"))
        return result
    finally:
        _approved.reset(marker)
