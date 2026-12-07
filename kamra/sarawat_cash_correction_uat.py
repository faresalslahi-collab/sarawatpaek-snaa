"""Exercise an 803-shaped cash advance amendment on the isolated UAT site.

No endpoint, no production support, and always rolls back the rehearsal. The
original cashier and folio document fields are amended *in the rehearsal* only.
The ERP voucher gets a standard cancellation and amendment; the original
PMS ledger entries get linked reversals and replacement entries.
"""
from uuid import uuid4

from kamra.sarawat_cash_correction_preflight import _minor, _require, preview_unbilled_cash_advance


def exercise_unbilled_cash_advance(folio_name, payment_row, cashier_transaction,
                                   actual_received):
    """Rehearse the accounting workflow and return observed state before rollback."""
    import frappe

    frappe.only_for("System Manager")
    _require(frappe.local.site == "sarawatpark-test.nvi.frappe.cloud"
             and frappe.conf.get("sarawat_cash_correction_uat") == 1,
             "Only the explicitly authorized isolated site may rehearse")
    sp = "cash_correction_uat_" + uuid4().hex
    frappe.db.savepoint(sp)
    try:
        return _exercise(frappe, folio_name, payment_row, cashier_transaction, actual_received)
    finally:
        frappe.db.rollback(save_point=sp)


def _exercise(frappe, folio_name, payment_row, cashier_transaction, actual_received):
    from kamra.cashier import _recompute_session_totals
    from kamra.folio import _recalculate
    from kamra.ledger import write_ledger_entry
    from kamra_erpnext_integration.pos_posting_review import source_key

    company = frappe.conf.get("kamra_finance_company")
    _require(company, "No finance company configured")
    frappe.db.get_value("Company", company, "name", for_update=True)
    folio = frappe.get_doc("Folio", folio_name, for_update=True)
    txn = frappe.get_doc("Cashier Transaction", cashier_transaction, for_update=True)
    till = frappe.get_doc("Cashier Session", txn.session, for_update=True)
    res = frappe.get_doc("Reservation", folio.reservation, for_update=True)
    key = source_key(company, folio.property, "held-receipt:" + payment_row)
    marker_id = frappe.db.get_value("Kamra Posting Record", {"source_key": key},
                                    "name", for_update=True)
    _require(marker_id, "Missing held-funds posting marker")
    marker = frappe.get_doc("Kamra Posting Record", marker_id, for_update=True)
    journal = frappe.get_doc("Journal Entry", marker.journal_entry, for_update=True)

    plan = preview_unbilled_cash_advance(folio.name, payment_row, txn.name, actual_received)
    _require(plan["erp_journal"] == journal.name and plan["checkout_balance"] == 0,
             "This rehearsal requires the matching voucher and a fully paid stay")
    new_amount = plan["advance_available_to_apply"] / 100
    pay = folio.payments[0]
    old_amount = float(pay.amount)
    before_till = _recompute_session_totals(till.name, persist=False)
    base_entries = frappe.get_all("Folio Ledger Entry", filters={
        "folio": folio.name, "source_doctype": "Folio Payment", "source_name": pay.name,
    }, fields=["name", "ledger", "debit", "credit", "transaction_code", "session"])
    _require(len(base_entries) == 3, "Cash advance ledger changed before rehearsal")

    # Standard ERPNext cancel/amend path; require both rows exactly as preflight
    # found them. No Payment Entry, not an additional cash receipt/refund.
    amended = frappe.copy_doc(journal)
    amended.amended_from = journal.name
    amended.user_remark = journal.user_remark
    for row in amended.accounts:
        if row.debit_in_account_currency:
            row.debit_in_account_currency = new_amount
        if row.credit_in_account_currency:
            row.credit_in_account_currency = new_amount
    journal.cancel()
    amended.insert()
    amended.submit()
    marker.reload()
    marker.journal_entry = amended.name
    marker.status = "Posted"
    marker.review_reason = "Held receipt: " + txn.name
    marker.save()

    # Amend the exact clerical fields under normal document save and retain the
    # prior ERP voucher and all original folio ledger lines. Never call the
    # ordinary receipt/refund APIs or emit guest payment notifications.
    pay.amount = new_amount
    _recalculate(folio)
    folio.save()
    txn.amount = new_amount
    txn.notes = ((txn.notes or "") + "\\nUAT: source amount amended from "
                 + str(old_amount)).strip()
    txn.save()
    frappe.db.set_value("Reservation", res.name, "advance_paid", new_amount)
    for row in base_entries:
        common = dict(property=folio.property, folio=folio.name, ledger=row.ledger,
                      transaction_code=row.transaction_code, session=row.session,
                      source_doctype="Folio Payment", source_name=pay.name)
        write_ledger_entry(**common, debit=float(row.credit), credit=float(row.debit),
                           reversal_of=row.name, description="Reverse overstated advance entry")
        write_ledger_entry(**common, debit=new_amount if row.debit else 0,
                           credit=new_amount if row.credit else 0,
                           description="Corrected original advance entry")
    after_till = _recompute_session_totals(till.name, persist=True)

    res.reload()
    folio.reload()
    txn.reload()
    _require((_minor(res.advance_paid), _minor(folio.payments[0].amount), _minor(txn.amount))
             == tuple([plan["advance_available_to_apply"]] * 3),
             "Read-back advance did not match on all records")
    _require(_minor(res.amount_after_tax) == _minor(txn.amount),
             "Stay price changed or settlement is not zero")
    _require(amended.docstatus == 1 and journal.docstatus == 2,
             "ERPNext amendment was not submitted or original was not cancelled")
    folio.add_comment("Info", "UAT cash amount amendment rehearsal, no cash movement: "
                      + str(old_amount) + " to " + str(new_amount)
                      + "; original ERP voucher: " + journal.name)
    return {"rehearsal_only": True, "will_roll_back": True,
            "old_voucher": journal.name, "amended_voucher": amended.name,
            "cash_handled": 0, "posted_advance": new_amount,
            "checkout_balance": 0, "before_till": before_till, "after_till": after_till}
