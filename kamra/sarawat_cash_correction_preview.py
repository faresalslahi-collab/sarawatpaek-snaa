"""Pure preview of historical cash discrepancies; no posting or cash actions.

Positive differences increase system-expected cash only; they do not represent
a receipt. Negative differences decrease it without instructing a payout.
The caller must supply reconciled source evidence, never infer it from a guest
name, amount, or the folio balance alone.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CorrectionPreview:
    # Integer currency minor units.
    till_delta: int
    folio_credit_delta: int
    advance_delta: int
    security_held_delta: int
    checkout_balance: int
    erp_expected_cash_delta: int
    physical_cash_to_move: int = 0
    # Only this proven amount may later be applied against room receivables.
    advance_available_to_apply: int | None = None


def _check_ints(values):
    if any(type(value) is not int or value < 0 for value in values):
        raise ValueError("Amounts must be nonnegative integer minor units")


def preview_excess_advance(*, recorded, actual_received, erp_recorded, checkout_due):
    """A booking advance was overstated; reverse only the excess in the books."""
    _check_ints((recorded, actual_received, erp_recorded))
    if type(checkout_due) is not int:
        raise ValueError("Balance must be integer minor units")
    if not 0 < actual_received < recorded:
        raise ValueError("Requires a proven partial receipt smaller than the entry")
    # Do not assume the journal or native posting job is complete.
    if erp_recorded != recorded:
        raise ValueError("Review exact ERPNext posting before correcting the advance")
    delta = actual_received - recorded
    return CorrectionPreview(delta, delta, delta, 0, checkout_due - delta, delta,
                             advance_available_to_apply=actual_received)


def preview_refund_reclassification(*, general_refund, returned_security,
                                    security_held, erp_refund_recorded, checkout_due):
    """A general refund misstates a real, already-completed security return."""
    _check_ints((general_refund, returned_security, security_held, erp_refund_recorded))
    if type(checkout_due) is not int:
        raise ValueError("Balance must be integer minor units")
    if not 0 < returned_security <= security_held or general_refund <= returned_security:
        raise ValueError("Requires a confirmed return covered by held security")
    # A posted general refund needs a source-linked ERP reversal reviewed
    # separately; do not blindly issue a second refund or reverse nothing.
    if erp_refund_recorded:
        raise ValueError("Review the existing ERPNext refund before reclassification")
    delta = general_refund - returned_security
    return CorrectionPreview(delta, delta, 0, -returned_security,
                             checkout_due - delta, -returned_security)
