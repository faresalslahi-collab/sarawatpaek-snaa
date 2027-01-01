import sys
import unittest
from datetime import datetime, date
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from kamra import sarawat_pdf as pdf


class PrivatePDF(unittest.TestCase):
    def setUp(self):
        self.db=Mock()
        self.db.exists.return_value=False
        self.db.get_value.side_effect=lambda table,*a: {"Property":"2027-01-01","Integration Request":"Completed","Night Audit Run":"Closed"}[table]
        self.f=NS(db=self.db,enqueue=Mock(),local=NS())
        self.send=Mock()
        self.dispatch=Mock(return_value=True)
        self.d=NS(_sender=lambda:NS(get_password=lambda *a:"fake"),_recipient=lambda:"00001664",
                  _key=lambda d:'sarawat-owner-'+str(d),_block=lambda:None)
        self.m=NS(PROPERTY="P",_now=lambda:datetime(2027,1,1,11),_valid=lambda:True,CLOSED=["Closed"])
        modules=patch.dict(sys.modules,{"frappe":self.f,"requests":NS(post=self.send),
          "kamra.sarawat_manager":self.m,"kamra.sarawat_digest":self.d,
          "kamra_erpnext_integration.owner_whatsapp":NS(SERVICE="test",_dispatch=self.dispatch)})
        modules.start()
        self.addCleanup(modules.stop)
        self.day=date(2026,12,30)

    def test_private_summary(self):
        row=dict(sector='rooms',unit='101',priced=True,net=10,paid=12,due=8,offer=None,reception=0,exception=0,
           unclassified=0,vouchers=[],guest='SECRET',allocation=dict(prior=10,sameDay=2,advances=0,review=0))
        args,h=pdf.statement(self.day,[row,dict(row,unit='102',priced=False,net=None)],dict(
          receipts=dict(rooms=dict(total=24),total=dict(total=40)),income=30,expense=10,
          staff=[['<script>','test']],alerts=[]),"stamp")
        self.assertEqual(args,['2026-12-30','1','10','24'])
        self.assertNotIn('SECRET',h)
        self.assertNotIn('<script>',h)
        self.assertIn('المتبقي الآن',h)

    def test_only_after_text_independent_pdf_trial(self):
        pdf.schedule(datetime(2027,1,1,10,59))
        self.f.enqueue.assert_not_called()
        pdf.schedule(self.m._now().replace(minute=5))
        self.f.enqueue.assert_called_once()
        self.db.exists.return_value=True
        pdf.schedule(self.m._now().replace(minute=5))
        self.f.enqueue.assert_called_once()
        self.assertIn('سبق',pdf.deliver(self.day))
        self.dispatch.assert_not_called()

    def test_closed_and_separate_id(self):
        with patch.object(pdf,"render",return_value=([] ,b'pdf')):
            self.assertIn('قبلت',pdf.deliver(self.day))
            self.assertEqual(self.dispatch.call_args.args[0],"sarawat-owner-pdf-2026-12-30")
            self.db.get_value.side_effect=lambda table,*a: "2027-01-01" if table=="Property" else None
            pdf.schedule(self.m._now().replace(minute=5))
            self.f.enqueue.assert_not_called()
            self.assertIn("إقفال",pdf.deliver(self.day))
            self.dispatch.assert_called_once()

    def test_private_media(self):
        media,receipt=Mock(),Mock()
        media.json.return_value={"id":"123"}
        receipt.json.return_value={"messages":[{"id":"wamid.fake"}]}
        self.send.side_effect=[media,receipt]
        self.assertTrue(pdf._post(self.day,['x']*4,b"pdf")["sent"])
        payload=self.send.call_args.kwargs['json']
        self.assertEqual(payload['to'],'00001664')
        self.assertEqual(payload['template']['components'][0]['parameters'][0]['document']['id'],'123')
        self.assertNotIn("link",str(payload))
        self.assertEqual(self.send.call_count,2)
        self.d._recipient=lambda:'other'
        self.assertFalse(pdf._post(self.day,[],b'pdf')['sent'])
        self.assertEqual(self.send.call_count,2)

    def test_approval_gate(self):
        self.f.local.request=None
        response=Mock(status_code=200)
        self.send.get.return_value=response
        t=dict(name='sarawat_manager_daily_pdf_ar',language='ar',status='PENDING',components=[dict(type='HEADER',format='DOCUMENT')])
        response.json.return_value={'data':[t]}
        with patch.dict(sys.modules,{'requests':self.send}),patch.object(pdf,'deliver') as deliver:
            pdf.trial()
            deliver.assert_not_called()
            t['status']='APPROVED'
            pdf.trial()
            deliver.assert_called_once_with(self.day)
            self.db.exists.return_value=True
            pdf.trial()
            deliver.assert_called_once()
