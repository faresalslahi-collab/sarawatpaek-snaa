from unittest import TestCase
from decimal import Decimal
from types import SimpleNamespace as Obj
from kamra.sarawat_correction_view import folio_summary, shift_detail


class CorrectionView(TestCase):
    def test_verified_only(self):
        pair = dict(payment="a", amount=Decimal(10), journal="JV")
        data = dict(balance=0, payments_total=20, payments=[
            dict(name="a", mode="Cash", serial_no=42, amount=10),
            dict(name="b", mode="Bank Transfer", amount=10)])
        self.assertEqual(folio_summary(data,[pair],"42")["paid"], 10)
        self.assertEqual(data["payments_total"],20)
        for pairs in ([],[pair,pair],[dict(pair,payment="b")]):
            self.assertIsNone(folio_summary(data,pairs,"42"))
        self.assertIsNone(folio_summary(data,[pair],"41"))

    def test_one_shift_once(self):
        rows=[dict(session="A",expected=30),dict(session="B",expected=0)]
        payments=[Obj(name=k,mode="Cash",session="A") for k in "ab"]
        pairs=[dict(payment=k,tx=k,room_pair=True,amount=Decimal(10),journal=k) for k in "ab"]
        shift_detail(rows,payments,pairs+pairs,dict(a="505",b="614"))
        self.assertEqual(rows[0]["corrections"]["before"],50)
        self.assertEqual(rows[0]["expected"],30)
        self.assertNotIn("corrections",rows[1])
