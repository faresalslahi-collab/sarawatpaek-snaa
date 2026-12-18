import ast
from decimal import Decimal
from pathlib import Path
import sys
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch


class PaidRental(TestCase):
    def setUp(self):
        src = ast.parse(Path("kamra/sarawat_hall.py").read_text())
        src.body = [n for n in src.body if isinstance(n, ast.FunctionDef) and n.name in
                    ("_cents", "_money", "close_paid_rental", "wallet_breakdown")]
        for node in src.body:
            node.decorator_list = []
        self.doc = Obj(status="Confirmed", closed_out_on=None, folio=None, posted_to_folio=False,
                       property="hotel", event_date="2026-12-18", end_date=None, grand_total=100000,
                       balance_due=0, deposit_held=0, advance_received=100000,
                       receipts=[Obj(name="cash", amount=50000), Obj(name="wallet", amount=50000)])
        def deny(*args):
            raise ValueError
        self.db = Mock()
        self.db.exists.return_value = True
        f = Obj(db=self.db, local=Obj(site="official"), session=Obj(user="reviewer"), throw=deny,
                conf={"kamra_finance_property":"hotel","kamra_finance_company":"company"})
        self.close = Mock(return_value=dict(status="Completed",grand_total=100000,balance_due=0))
        self.finance = Obj(key=lambda co,p,e,a:a, scope=lambda d: True, _original=Mock(),
                           _marker=lambda *a: Obj(sales_invoice="SI") if self.close.called else None)
        modules = patch.dict(sys.modules, {
            "kamra.sarawat_retail": Obj(official_hall=lambda:"venue"),
            "kamra.banquet": Obj(close_out=self.close),
            "kamra.business_date": Obj(get_business_date=lambda p:"2026-12-19"),
            "kamra_erpnext_integration.hall_finance": self.finance,
            "kamra_erpnext_integration.hall_review": Obj(_reviewer=lambda *a:True),
            "frappe.utils": Obj(getdate=str)})
        modules.start()
        self.addCleanup(modules.stop)
        ns = dict(Decimal=Decimal, frappe=f, OFFICIAL_SITE="official", official_hall=lambda:"venue",
                  _locked_booking=lambda name:self.doc, _=str)
        exec(compile(src, "hall", "exec"), ns)
        self.report = ns["wallet_breakdown"]
        self.settle = ns["close_paid_rental"]

    def test_detail_without_double_count(self):
        def receipt(k, code, amount):
            return Obj(txn=k, session="s", reference_key=k, wallet_code=code, amount=amount,
                       event_id="event", receipt=k, posting_key="receipt:"+k)
        row = receipt("x","JIB",50000)
        self.db.sql.return_value = [row, row, receipt("y","KURAIMI",50000), receipt("z","ONE_CASH",1000)]
        rooms = {"s":{"JIB":1000,"ONE_CASH":500}}
        self.assertEqual(self.report("hotel",1,2,rooms)["s"], {"JIB":51000,"ONE_CASH":1500,"KURAIMI":50000})
        self.assertEqual(rooms["s"]["JIB"],1000)
        self.assertEqual(self.report("other",1,2,rooms),rooms)

        row.posting_key = "another"
        with self.assertRaises(ValueError):
            self.report("hotel",1,2,rooms)

    def test_paid_once(self):
        self.assertEqual(self.settle("event",100000), {"invoice":"SI"})
        self.assertEqual(self.finance._original.call_count,2)
        with self.assertRaises(ValueError):
            self.settle("event",100000)
        self.close.assert_called_once_with(function="event",refund_deposit=0)

    def test_reject_unpaid_and_unsettled(self):
        self.doc.balance_due = 1
        with self.assertRaises(ValueError):
            self.settle("event",100000)
        self.close.assert_not_called()
        self.doc.balance_due = 0
        self.db.exists.return_value = False
        with self.assertRaises(ValueError):
            self.settle("event",100000)
