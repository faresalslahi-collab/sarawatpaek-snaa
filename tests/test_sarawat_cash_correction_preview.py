"""Synthetic cash reconciliation regressions; never connect to Frappe."""
import unittest

from kamra.sarawat_cash_correction_preview import (
    preview_excess_advance, preview_refund_reclassification,
)


class CashCorrectionPreviewTest(unittest.TestCase):
    def test_existing_security_return_reclassified_without_more_cash(self):
        p = preview_refund_reclassification(
            general_refund=1800000, returned_security=600000,
            security_held=600000, erp_refund_recorded=0, checkout_due=1200000)
        self.assertEqual((p.till_delta, p.folio_credit_delta, p.advance_delta),
                         (1200000, 1200000, 0))
        self.assertEqual((p.checkout_balance, p.security_held_delta,
                          p.erp_expected_cash_delta, p.physical_cash_to_move),
                         (0, -600000, -600000, 0))

    def test_partial_advance_does_not_change_rate_or_pay_out(self):
        p = preview_excess_advance(recorded=2500000, actual_received=1800000,
                                  erp_recorded=2500000, checkout_due=0)
        self.assertEqual((p.till_delta, p.advance_delta, p.erp_expected_cash_delta),
                         (-700000, -700000, -700000))
        self.assertEqual((p.checkout_balance, p.physical_cash_to_move), (700000, 0))

    def test_already_corrected_tariff_leaves_no_balance_and_only_real_advance(self):
        p = preview_excess_advance(recorded=2500000, actual_received=1800000,
                                  erp_recorded=2500000, checkout_due=-700000)
        self.assertEqual(p.checkout_balance, 0)
        self.assertEqual(p.advance_available_to_apply, 1800000)
        self.assertEqual(p.erp_expected_cash_delta, -700000)
        self.assertEqual(p.physical_cash_to_move, 0)

    def test_refuses_non_matching_erp_receipt(self):
        with self.assertRaisesRegex(ValueError, "exact ERPNext"):
            preview_excess_advance(recorded=2500000, actual_received=1800000,
                                   erp_recorded=0, checkout_due=0)

    def test_refuses_already_posted_general_refund(self):
        with self.assertRaisesRegex(ValueError, "existing ERPNext"):
            preview_refund_reclassification(general_refund=1800000,
                returned_security=600000, security_held=600000,
                erp_refund_recorded=1800000, checkout_due=1200000)

    def test_refuses_unproven_security_component(self):
        with self.assertRaisesRegex(ValueError, "covered by held"):
            preview_refund_reclassification(general_refund=1800000,
                returned_security=600000, security_held=0,
                erp_refund_recorded=0, checkout_due=1200000)

    def test_refuses_no_discrepancy(self):
        with self.assertRaises(ValueError):
            preview_excess_advance(recorded=1800000, actual_received=1800000,
                                   erp_recorded=1800000, checkout_due=0)

    def test_refuses_floating_point_amounts(self):
        with self.assertRaises(ValueError):
            preview_excess_advance(recorded=2500000.0, actual_received=1800000,
                                   erp_recorded=2500000, checkout_due=0)


if __name__ == "__main__":
    unittest.main()
