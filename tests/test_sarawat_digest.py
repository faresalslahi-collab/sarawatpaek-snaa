import hashlib
import runpy
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class Digest(unittest.TestCase):
    def test_delivery_guards(self):
        now = datetime(2026,1,3,10,59)
        phone = '123456789'
        db = Mock()
        db.exists.side_effect = lambda table, key: table == "WhatsApp Templates"
        db.get_value.side_effect = lambda table,*a,**k: {"Property":"2026-01-03","WhatsApp Account":"a",
            "Night Audit Run":NS(name="audit")}[table]
        config = dict(sarawat_finance_digest_recipient=phone)
        send = Mock()
        dispatch = Mock(side_effect=lambda *a:a[-1]())
        with patch.dict(sys.modules, {
            "frappe":NS(conf=config,local=NS(),db=db),
            "kamra.sarawat_manager":NS(PROPERTY="test", CLOSED=["Completed"], _now=lambda:now, _valid=lambda:True),
            "kamra_erpnext_integration.owner_whatsapp":NS(_provider=send,_dispatch=dispatch,
                SERVICE="test",_summary=lambda *a,**k:["day"]*7,_amount=str),
            "kamra_erpnext_integration.owner_daily_report":NS(build=lambda *a:dict(revenue=50)),
            "kamra.sarawat_custody":NS(_collection_rows=lambda:[])
        }):
            tick = runpy.run_path("kamra/sarawat_digest.py")["tick"]
            tick.__globals__["PINNED"] = hashlib.sha256(phone.encode()).hexdigest()
            tick()
            now = now.replace(hour=11,minute=0)
            config["sarawat_finance_digest_recipient"] = "123"
            tick()
            send.assert_not_called()
            config["sarawat_finance_digest_recipient"] = phone
            tick()
            send.assert_called_once()
            self.assertIn("view=brief&day=2026-01-02",send.call_args.args[3][6])
            self.assertEqual(send.call_args.args[1],phone)
            self.assertIn("لا توجد وردية",send.call_args.args[3][1])
            db.exists.side_effect = lambda *a:True
            tick()
            dispatch.assert_called_once()
