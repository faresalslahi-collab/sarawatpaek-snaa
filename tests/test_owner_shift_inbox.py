"""Read-only shift inbox tests. Synthetic shifts only."""
import runpy
import unittest
from decimal import Decimal
from types import SimpleNamespace as N
from unittest.mock import patch, Mock


class Inbox(unittest.TestCase):
    def setUp(self):
        self.shift = N(name="S", user="clerk", cashier="C", opened_at="start", closed_at="end",
                       business_date="day", opening_float=0, expected_cash=20, counted_cash=20, variance=0)
        self.tx = N(name="T", folio="F", reservation="R", amount=20, kind="Payment", mode="Cash",
                    business_date="day", posted_by="clerk", reference=None)
        self.review = N(provider="JIB", amount=10, reference="TEST", status="Pending", posted=0,
                        source_reservation="R", uses_count=0)
        self.entry = N(voucher="E", lines_count=1, account="cash", amount=20, posted="day",
                       record_date="day", actor="clerk", valid=True)
        self.guard = Mock()
        self.f = N(whitelist=lambda **kw: lambda fn: fn, local=N(site="official"),
                   conf={"kamra_native_room_receipt_accounts":{"cashiers":{"C":"cash"},
                         "providers":{"JIB":"bank"}}, "kamra_finance_company":"company"},
                   db=N(sql=self.sql))
        with patch.dict("sys.modules", {
            "frappe": self.f,
            "kamra.authz": N(require_perm=lambda *a:lambda fn:fn),
            "kamra.sarawat_daily": N(COMPANY="company",_money=lambda x:Decimal(str(x))),
            "kamra.sarawat_finance_scope": N(OFFICIAL="official", PROPERTY="property"),
            "kamra.sarawat_monitor": N(_guard=self.guard),
        }):
            self.mod = N(**runpy.run_path("kamra/sarawat_shift_reports.py"))
        self.mod._detail.__globals__["_ledger"] = lambda *a:[self.entry]
        self.txns=[self.tx]

    def sql(self, query, params, as_dict):
        self.assertTrue(query.strip().startswith("SELECT"))
        self.assertEqual(params["session"],"S")
        self.assertEqual(params["actor"],"clerk")
        if "FROM `tabCashier Transaction` c" in query and "AS uses_count" not in query:
            return self.txns
        return [self.review] if "AS uses_count" in query else []

    def test_guard_before_queries(self):
        self.guard.side_effect = PermissionError
        for name in (None,"S"):
            with self.assertRaises(PermissionError):
                self.mod.inbox("property",name)

    def test_pending_not_a_receipt(self):
        self.review.amount=20
        for _ in range(2):
            result=self.mod._detail(self.shift,True)
            self.assertEqual(result["total"],20)
            self.assertEqual(result["totals"]["JIB"],0)
            self.assertEqual(result["reviews"][0]["status"],"بانتظار الاعتماد")
            self.assertEqual(result["receipts"][0]["state"],"مطابق")

    def test_gl_mismatch(self):
        for k,v in (("account","other"),("posted","yesterday"),("amount",30),("lines_count",2)):
            with patch.object(self.entry, k,v):
                self.assertNotEqual(self.mod._match(self.tx,[self.entry],"cash",True),"مطابق")
        for entries in ([],[self.entry,self.entry]):
            self.assertNotEqual(self.mod._match(self.tx,entries,"cash",True),"مطابق")

    def test_wallet_must_be_independent_and_unique(self):
        self.tx.mode="Bank Transfer"
        self.tx.reference="TEST"
        self.entry.account="bank"
        self.entry.transfer_key="X"
        self.review.__dict__.update(status="Approved",reviewer="owner",posted=1,amount=20,
            source_folio="F",currency="YER",uses_count=1,reference_key="X")
        result=self.mod._detail(self.shift,True)
        self.assertEqual(result["total"],20)
        self.assertEqual(result["totals"]["JIB"],20)
        self.assertEqual(result["receipts"][0]["state"],"مطابق")
        self.review.uses_count=2
        self.assertNotEqual(self.mod._detail(self.shift,True)["receipts"][0]["state"],"مطابق")

    def test_duplicate_voucher(self):
        self.txns.append(N(**{**vars(self.tx),"name":"T2"}))
        result=self.mod._detail(self.shift,True)
        self.assertTrue(all(r["state"]!="مطابق" for r in result["receipts"]))
