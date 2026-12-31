"""Synthetic sessions only. No live posting or production data."""
import unittest
from decimal import Decimal
from collections import Counter
from types import SimpleNamespace as Row
from unittest.mock import Mock
from test_custody_employee import functions
from kamra.sarawat_insights import show


class Worklist(unittest.TestCase):
    def setUp(self):
        self.f = Mock(flags={}, PermissionError=PermissionError)
        self.f.throw.side_effect=PermissionError
        self.guard=Mock()
        self.agent=Mock(return_value=False)
        self.valid=Mock(return_value=True)
        self.w=functions("sarawat_worklist",["shifts","rooms","task","_access"],Counter=Counter,
            show=show,TENDERS={},frappe=self.f,_guard=self.guard,is_agent_identity=self.agent,_valid=self.valid)
        self.day="2026-12-31"
        self.row=dict(state="pending",cashier="ABDO",day="2026-12-30",session="S",transfers=[],
                      collection=dict(review=False,due=100,total=100),needs_request=True)

    def test_owner_scope(self):
        self.w._access("P")
        self.guard.assert_called_once_with("P")
        self.agent.return_value=True
        with self.assertRaises(PermissionError): self.w._access("P")
        self.agent.return_value=False
        self.valid.return_value=False
        with self.assertRaises(PermissionError): self.w._access("P")
        self.valid.return_value=True
        self.guard.side_effect=PermissionError
        with self.assertRaises(PermissionError): self.w._access("P")

    def test_recheck_source(self):
        pending=list(self.w.shifts([self.row],self.day))
        self.assertIn("بانتظار",pending[0]["step"])
        self.row.update(state="received",voucher="JV")
        self.assertFalse(list(self.w.shifts([self.row],self.day)))
        self.row.update(state="conflict")
        self.assertEqual(list(self.w.shifts([self.row],self.day))[0]["rank"],0)

    def test_duplicate_reference(self):
        t=dict(id="T",phase="posted",reference="R",currency="YER",amount=90,provider="JIB")
        self.row.update(state="received",transfers=[t,dict(t,id="T2")])
        self.assertEqual([r["title"] for r in self.w.shifts([self.row],self.day)],["مرجع مكرر"]*2)
        self.row["transfers"][1]["phase"]="rejected"
        self.assertFalse(list(self.w.shifts([self.row],self.day)))

    def test_missing_estimate_not_zero(self):
        r=dict(stay="R",unit="512",stay_status="Checked In",due=0,folios=1,discrepancies=0)
        item=list(self.w.rooms([r],{"R":"2027-01-01"},{},self.day))[0]
        self.assertIn("غير متاح",item["why"])
        self.assertFalse(list(self.w.rooms([r],{"R":"2027-01-01"},{"R":{"due":0}},self.day)))

    def test_existing_journal_blocks_second_post(self):
        self.f.db.get_value.side_effect=[Row(cashier="A",counted_cash=100,expected_cash=100),"A","MAIN","EXISTING"]
        api=functions("sarawat_custody",["receive"],frappe=self.f,_authorize=Mock(),
            require_cashier_pin=Mock(),PROPERTY="P",FIELDS=[],MAIN="MAIN",_money=Decimal,Decimal=Decimal,
            _mapping=lambda:{"A":"A"},_key=lambda sid:"key:"+sid)
        with self.assertRaises(PermissionError):
            api.receive("P","S","100","A","received:S")
        self.assertIn("سبق تسجيل",self.f.throw.call_args.args[0])
        self.f.db.get_value.assert_called_with("Kamra Posting Record",{"source_key":"key:S"},"name",for_update=True)
        self.f.get_doc.assert_not_called()
