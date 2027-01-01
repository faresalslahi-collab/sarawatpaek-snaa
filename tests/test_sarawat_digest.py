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
        channel = NS(phone_number="+967777222884", external_account_id="1363185026878220", get_password=lambda *a,**k:"test")
        send = Mock()
        send.return_value.json.return_value = {"messages":[{"id":"test"}]}
        room = dict(sector="rooms", unit="512", priced=True, paid=12000, net=8000, due=8000,
                    allocation=dict(sameDay=0,prior=12000,advances=0,review=0))
        dispatch = Mock(side_effect=lambda *a:a[-1]())
        with patch.dict(sys.modules, {
            "requests":NS(post=send),
            "kamra.whatsapp":NS(_conn=lambda prop:channel),
            "kamra.sarawat_rentals":NS(_period_read=Mock(),_data=Mock(return_value={"rows":[room]})),
            "frappe":NS(conf=config,local=NS(),db=db),
            "kamra.sarawat_manager":NS(PROPERTY="test", CLOSED=["Completed"], _now=lambda:now, _valid=lambda:True),
            "kamra_erpnext_integration.owner_whatsapp":NS(_dispatch=dispatch,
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
            channel.external_account_id = "other"
            tick()
            channel.external_account_id = "1363185026878220"
            config["kamra_owner_whatsapp"] = {"enabled":1}
            tick()
            config.pop("kamra_owner_whatsapp")
            send.assert_not_called()
            tick()
            send.assert_called_once()
            self.assertTrue(send.call_args.args[0].endswith("/1363185026878220/messages"))
            payload = send.call_args.kwargs["json"]
            self.assertEqual(payload["to"],phone)
            self.assertEqual(payload["template"]["name"],"sarawat_owner_daily_close_ar")
            args = [p["text"] for p in payload["template"]["components"][0]["parameters"]]
            self.assertEqual(len(args),7)
            self.assertIn("لا توجد وردية",args[1])
            for word in ("view=brief&day=2026-01-02","أيام سابقة 12000","512: 8000","الإيجار 8000"):
                self.assertIn(word,args[6])
            db.exists.side_effect = lambda *a:True
            tick()
            dispatch.assert_called_once()
