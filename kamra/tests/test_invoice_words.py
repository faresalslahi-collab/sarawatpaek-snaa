import unittest
from decimal import Decimal

from kamra.localization.words import amount_in_words


class TestInvoiceWords(unittest.TestCase):
	def test_sarawat_checkout_invoice_spells_yemeni_riyals(self):
		self.assertEqual(
			amount_in_words(15000, "YER", indian=False),
			"خمسة عشر ألف ريال يمني فقط",
		)

	def test_yemeni_currency_is_matched_by_code(self):
		self.assertEqual(amount_in_words(0, "yer"), "صفر ريال يمني فقط")
		self.assertEqual(amount_in_words(1, "YER"), "ريال يمني واحد فقط")
		self.assertEqual(amount_in_words(2, "YER"), "ريالان يمنيان فقط")
		self.assertEqual(amount_in_words(3, "YER"), "ثلاثة ريالات يمنية فقط")

	def test_yemeni_fractions_and_rounding(self):
		self.assertEqual(
			amount_in_words(Decimal("15000.254"), "YER"),
			"خمسة عشر ألف ريال يمني وخمسة وعشرون فلسًا فقط",
		)
		self.assertEqual(amount_in_words(Decimal("-1.995"), "YER"), "سالب ريالان يمنيان فقط")
		self.assertEqual(amount_in_words(Decimal("0.01"), "YER"), "صفر ريال يمني وفلس واحد فقط")

	def test_other_currencies_keep_their_own_wording(self):
		self.assertEqual(amount_in_words(15000, "USD", indian=False), "Dollars Fifteen Thousand Only")
		self.assertEqual(amount_in_words(120000, "INR"), "Rupees One Lakh Twenty Thousand Only")
		self.assertEqual(amount_in_words(Decimal("12.50"), "PHP"), "Pesos Twelve and Fifty Sentimo Only")
