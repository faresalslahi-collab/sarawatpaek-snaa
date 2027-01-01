import unittest
from types import SimpleNamespace as Row

from kamra.sarawat_room_allocations import split


def pay(value, kind="Payment"):
    return Row(payment_kind=kind, amount=value, folio="F", mode="Cash")


def refs(value, *items):
    return {("F", "Cash"): [Row(tx="T", amount=value, invoice_day=day,
                                     applied=amount, unique_payment=True) for day, amount in items]}


class Allocations(unittest.TestCase):
    day = "2026-12-30"

    def test_previous_invoices(self):
        for value, first in [(20000, 5000), (12000, 2000)]:
            result = split(self.day, [pay(value)], refs(value, ("2026-12-28", first),
                                                         ("2026-12-29", value-first)))
            self.assertEqual(result, dict(prior=value, sameDay=0, advances=0, review=0))

    def test_partial_stay_and_advance(self):
        result = split(self.day, [pay(8000, "Advance"), pay(2000)],
                       refs(2000, ("2026-12-29", 500), (self.day, 1500)))
        self.assertEqual(result, dict(prior=500, sameDay=1500, advances=8000, review=0))

    def test_no_inferred_credit(self):
        for data in [{}, refs(500, (None,500)), refs(500, (self.day, 100)),
                     refs(500, ("2027-01-01",500)), refs(500,(self.day,500),(self.day,500))]:
            self.assertEqual(split(self.day, [pay(500)], data)["review"], 500)
        data = refs(500, (self.day, 500))
        data["F", "Cash"][0].unique_payment = False
        self.assertEqual(split(self.day, [pay(500)], data)["review"], 500)

    def test_same_amount_different_folio(self):
        data = refs(500, (self.day, 500))
        other = pay(500)
        other.folio = "G"
        self.assertEqual(split(self.day, [other], data)["review"], 500)
        self.assertEqual(split(self.day, [pay(500),pay(500)], data)["review"],1000)
