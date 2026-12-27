"""Synthetic ledger evidence only. No connection to a property or database."""
import ast
import unittest
from pathlib import Path
from decimal import Decimal
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch


def load(module, fn, **env):
    tree = ast.parse(Path("kamra",module+".py").read_text())
    tree.body = [f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name == fn]
    exec(compile(tree, module, 'exec'),env)
    return env[fn]


class Evidence(unittest.TestCase):
    def setUp(self):
        self.tx = Row(name="p", stay="s", folio="F", posting_date="day", amount=20, refund_of=None)
        self.rev = Row(name="r", stay="s", folio="F", posting_date="day", amount=-20, refund_of="p")
        self.pair = dict(payment="p", reversal="r", stay="s", journal="j", amount=20, advance_void=True)
        self.verify = load("sarawat_post_audit","_verified_voids",_money=Decimal)

    def check_pair(self, pairs, proofs=None):
        query = Mock(return_value=pairs)
        with patch.dict('sys.modules',{'kamra_erpnext_integration.advance_void':Row(posted=query)}):
            return self.verify([self.tx,self.rev],proofs or {},{"p":"مقدم بلا تسوية بعد انتهاء الإقامة"})

    def test_verified(self):
        self.assertEqual(self.check_pair([self.pair]), {'p','r'})

    def test_unverified(self):
        self.assertFalse(self.check_pair([]))
        self.assertFalse(self.check_pair([self.pair]*2))
        self.assertFalse(self.check_pair([self.pair],{('r','apply'):[1]}))
        for key,value in dict(stay="other",folio="other",amount=-21,refund_of="x",posting_date="later").items():
            with patch.object(self.rev,key,value):
                self.assertFalse(self.check_pair([self.pair]))

    def test_debit_evidence(self):
        db=Mock()
        ledger=load("sarawat_shift_reports","_ledger",frappe=Row(db=db),COMPANY="c",PROPERTY="p")
        modules={'hall_finance':Row(key=None),'pos_posting_review':Row(source_key=lambda c,p,v:v),
                 'payment_reclass':Row(proof=lambda c,p,t:'corrected'),
                 'tender_correction':Row(receipt_proof_key=lambda c,p,t:'advance')}
        with patch.dict('sys.modules',{'kamra_erpnext_integration.'+k:v for k,v in modules.items()}):
            for mode, keys in [('Bank Transfer',('corrected',)), ('Cash',('folio-receipt:t','held-receipt:d'))]:
                db.sql.side_effect=[[('d',)],[],[]]
                ledger(Row(folio='f',mode=mode,name='t',reference='ref'),{},['account'])
                for call in db.sql.call_args_list[-2:]:
                    self.assertEqual(call.args[1]['keys'],keys)
