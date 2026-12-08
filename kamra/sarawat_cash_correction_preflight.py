"""Staging preflight for a source-linked, overstated cash advance.

This is not whitelisted and does not mutate Frappe documents or submit a journal.
The standalone planner is also used by the synthetic regression suite.
"""
from dataclasses import asdict
from decimal import Decimal

from kamra.sarawat_cash_correction_preview import preview_excess_advance


def _minor(value):
    scaled = Decimal(str(value or 0)) * 100
    if not scaled.is_finite() or scaled != scaled.to_integral_value():
        raise ValueError("Expected a currency amount with two decimal places or fewer")
    return int(scaled)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def preview_unbilled_cash_advance(folio_name, payment_row, cashier_transaction,
                                  actual_received):
    """Read the exact source chain on an isolated site; amounts in site currency.

    Scope: checked-in, one cash advance, no other payments/charges or linked
    receivable, and still-unapplied held liability in a same-date open till.
    """
    import frappe
    from kamra.business_date import get_business_date
    from kamra_erpnext_integration.pos_posting_review import source_key

    frappe.only_for("System Manager")
    _require(frappe.conf.get("sarawat_cash_correction_uat") == 1,
             "Preflight is disabled outside the explicitly enabled isolated site")
    folio = frappe.get_doc("Folio", folio_name)
    folio.check_permission("read")
    company = frappe.conf.get("kamra_finance_company")
    _require(company and folio.property == frappe.conf.get("kamra_finance_property")
             and folio.status == "Open" and folio.folio_type == "Guest"
             and not folio.charges and len(folio.payments) == 1,
             "Requires an open, unbilled guest folio with one payment")
    res = frappe.get_doc("Reservation", folio.reservation)
    res.check_permission("read")
    pay = folio.payments[0]
    p = _minor(pay.amount)
    _require(res.property == folio.property and res.status == "Checked In"
             and _minor(res.advance_paid) == p and pay.name == payment_row
             and pay.payment_kind == "Advance" and pay.mode == "Cash"
             and pay.reference == "deposit:" + res.name and not pay.get("fx_amount"),
             "Reservation and original cash advance do not match")

    txn = frappe.get_doc("Cashier Transaction", cashier_transaction)
    txn.check_permission("read")
    till = frappe.get_doc("Cashier Session", txn.session)
    _require(txn.property == till.property == folio.property
             and txn.folio == folio.name and txn.kind == "Payment" and txn.mode == "Cash"
             and txn.reference == pay.reference and _minor(txn.amount) == p
             and str(txn.business_date) == str(pay.posting_date) == str(till.business_date)
             == str(get_business_date(folio.property)) and till.status == "Open",
             "Original cash receipt and same-date open cashier session do not match")
    key = source_key(company, folio.property, "held-receipt:" + pay.name)
    marker = frappe.db.get_value("Kamra Posting Record", {"source_key": key},
        ["journal_entry", "status", "review_reason", "company", "source_property"],
        as_dict=True)
    _require(marker and marker.status == "Posted" and marker.company == company
             and marker.source_property == folio.property
             and marker.review_reason == "Held receipt: " + txn.name
             and not frappe.db.exists("Kamra Posting Record", {
                 "source_key": source_key(company, folio.property, "applied-advance:" + pay.name),
             }), "The submitted source journal must still hold unapplied funds")
    journal = frappe.get_doc("Journal Entry", marker.journal_entry)
    journal.check_permission("read")
    settle = (frappe.conf.get("kamra_native_room_receipt_accounts") or {}).get("cashiers") or {}
    liability = (frappe.conf.get("kamra_native_folio_liabilities") or {}).get("Advance")
    cash = settle.get(till.cashier)
    _require(cash and liability and cash != liability and journal.docstatus == 1
             and journal.company == company and str(journal.posting_date) == str(txn.business_date)
             and journal.user_remark == "Kamra held funds: " + txn.name,
             "ERPNext source voucher or approved account mapping does not match")
    rows = sorted((r.account, _minor(r.debit_in_account_currency),
                   _minor(r.credit_in_account_currency)) for r in journal.accounts)
    _require(rows == sorted([(cash, p, 0), (liability, 0, p)]),
             "ERPNext source voucher is not an exact two-line held advance")
    ledger = frappe.get_all("Folio Ledger Entry", filters={
        "property": folio.property, "folio": folio.name,
        "source_doctype": "Folio Payment", "source_name": pay.name,
    }, fields=["ledger", "debit", "credit", "reversal_of"])
    _require(not any(row.reversal_of for row in ledger)
             and sorted((row.ledger, _minor(row.debit), _minor(row.credit)) for row in ledger)
             == sorted([("Deposit", 0, p), ("Deposit", p, 0), ("Guest", 0, p)]),
             "Expected an original, fully allocated Kamra advance without corrections")
    result = preview_excess_advance(recorded=p, actual_received=_minor(actual_received),
                                     erp_recorded=p,
                                     checkout_due=_minor(res.amount_after_tax) - p)
    return {"kind": "simulation_only", "folio": folio.name, "payment": pay.name,
            "cashier_transaction": txn.name, "erp_journal": journal.name,
            **asdict(result)}
