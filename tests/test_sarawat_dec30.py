import ast
from datetime import date,datetime
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch


class OwnerSend(unittest.TestCase):
    def test_historical_scope(self):
        fn=next(x for x in ast.parse(Path('kamra/sarawat_rentals.py').read_text()).body
                if isinstance(x,ast.FunctionDef) and x.name=='send_dec30')
        fn.decorator_list=[]
        db=Mock()
        db.get_value.return_value='2027-01-01'
        db.exists.return_value=False
        guard=Mock(side_effect=PermissionError)
        env=dict(date=date,_guard=guard,_valid=lambda:True,is_agent_identity=lambda:False,
                 frappe=NS(db=db,flags={},throw=Mock(side_effect=PermissionError),PermissionError=PermissionError))
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'send','exec'),env)
        send=env['send_dec30']
        digest=NS(_block=Mock(return_value=None),_key=str,_now=lambda:datetime(2027,1,1),
                  _recipient=Mock(return_value='test1664'),_deliver=Mock(return_value=True))
        with patch.dict('sys.modules',{'kamra.sarawat_digest':digest}):
            with self.assertRaises(PermissionError):
                send('property')
            guard.side_effect=None
            db.exists.return_value=True
            self.assertIn('سابق',send('property'))
            db.exists.return_value=False
            digest._recipient.return_value='other'
            self.assertIn('رقم',send('property'))
            digest._recipient.return_value='test1664'
            digest._block.return_value='blocked'
            self.assertEqual(send('property'),'blocked')
            digest._block.return_value=None
            digest._deliver.assert_not_called()
            self.assertIn('قبلت',send('property'))
            digest._deliver.assert_called_once_with(date(2026,12,30))
