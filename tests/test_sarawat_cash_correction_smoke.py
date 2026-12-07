"""Execute the unmocked rehearsal against synthetic in-memory document doubles."""
import copy
import sys
import unittest
from types import ModuleType
from unittest.mock import patch, Mock

from kamra.sarawat_cash_correction_uat import exercise_unbilled_cash_advance
import test_sarawat_cash_correction_preflight as fixtures

Row = fixtures.Row


class RehearsalSmoke(unittest.TestCase):
    def setUp(self):
        src = fixtures.CashCorrectionPreflightTest()
        src.setUp()
        self.addCleanup(src.doCleanups)
        self.src = src
        self.ledger = [Row(name=f'LL{i}',ledger=row.ledger,credit=row.credit,debit=row.debit,
                           reversal_of=None,transaction_code='9002',session='TILL-A')
                       for i,row in enumerate(src.frappe.get_all())]
        self.original_ledger = copy.deepcopy(self.ledger)
        f = src.frappe
        f.local = Row(site='sarawatpark-test.nvi.frappe.cloud')
        src.till.name = 'TILL-A'
        src.txn.notes = None
        original = src.docs
        original[('Kamra Posting Record','MARK-A')] = src.marker
        f.get_doc = lambda *args, **kwargs: original[args]
        f.get_all = lambda *args, **kwargs: list(self.ledger)
        self.amended = Row(name='JV-B',accounts=copy.deepcopy(src.journal.accounts),docstatus=0)
        def submit():
            self.assertEqual(self.amended.amended_from,src.journal.name)
            self.assertEqual(src.journal.docstatus,2)
            self.assertEqual(self.amended.accounts[0].debit_in_account_currency,
                             self.amended.accounts[1].credit_in_account_currency)
            self.amended.docstatus = 1
        self.amended.insert = Mock()
        self.amended.submit = Mock(side_effect=submit)
        f.copy_doc = Mock(return_value=self.amended)
        def cancel():
            src.journal.docstatus = 2
            src.marker.status = 'Needs Review'
            src.marker.review_reason = 'Cancelled'
        src.journal.cancel = Mock(side_effect=cancel)
        f.db.get_value = lambda doctype, *args, **kwargs: (
            'CO' if doctype=='Company' else
            src.get_marker(doctype,*args,**kwargs) if kwargs.get('as_dict') else 'MARK-A')
        f.db.set_value = lambda dt,n,field,val: setattr(original[dt,n],field,val)
        def snapshot():
            self.saved = [(d,{k:copy.deepcopy(v) for k,v in d.__dict__.items()
                if not callable(v) and k!='payments'}) for d in [*original.values(),src.pay]]
        def rollback(*, save_point):
            for doc, saved in self.saved:
                doc.__dict__.update(saved)
            self.ledger[:] = self.original_ledger
            self.amended.docstatus = 0
        f.db.savepoint = Mock(side_effect=lambda name:snapshot())
        f.db.rollback = Mock(side_effect=rollback)
        f.db.commit = Mock()
        for d in original.values():
            d.save = Mock()
            d.reload = Mock()
        original['Folio','FOL-A'].add_comment = Mock()
        cashier, folio, ledger = map(ModuleType, ['kamra.cashier','kamra.folio','kamra.ledger'])
        cashier._recompute_session_totals = lambda name,persist: {'expected_cash':src.txn.amount+2000}
        def recalc(doc):
            doc.balance = -doc.payments[0].amount
        folio._recalculate = recalc
        self.reversal_counts = []
        def write(**row):
            self.ledger.append(Row(name=f'NEW-{len(self.ledger)}',**row))
            self.reversal_counts.append(bool(row.get('reversal_of')))
        ledger.write_ledger_entry = Mock(side_effect=write)
        self.writer = ledger.write_ledger_entry
        modules = patch.dict(sys.modules, {m.__name__: m for m in [cashier, folio, ledger]})
        modules.start()
        self.addCleanup(modules.stop)
    def run_it(self):
        return exercise_unbilled_cash_advance('FOL-A','ADV-A','CASH-A',18000)
    def assert_original(self):
        self.assertEqual(self.src.pay.amount,25000)
        self.assertEqual(self.src.txn.amount,25000)
        self.assertEqual(self.src.docs['Reservation','RES-A'].advance_paid,25000)
        self.assertEqual(self.src.journal.docstatus,1)
        self.assertEqual(self.src.marker.journal_entry,'JV-A')
        self.assertEqual(len(self.ledger),3)
        self.src.frappe.db.commit.assert_not_called()
    def test_full_success_rehearsal_and_rollback(self):
        r=self.run_it()
        self.assertEqual(r['before_till']['expected_cash']-r['after_till']['expected_cash'],7000)
        self.assertEqual((r['posted_advance'],r['cash_handled'],r['checkout_balance']),(18000,0,0))
        self.assertEqual(self.reversal_counts.count(True),3)
        self.assertEqual(self.reversal_counts.count(False),3)
        self.assert_original()
    def test_late_ledger_failure_rolls_back_amendment(self):
        self.writer.side_effect=RuntimeError('synthetic late ledger failure')
        with self.assertRaisesRegex(RuntimeError, 'late ledger'):
            self.run_it()
        self.amended.submit.assert_called_once()
        self.assert_original()
