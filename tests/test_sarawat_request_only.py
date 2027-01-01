import runpy
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch, Mock


class OwnerRequest(unittest.TestCase):
    def test_direct_discount_campaign_and_legacy(self):
        site = NS(site="official")
        fail = Mock(side_effect=ValueError)
        campaign = NS(permits_nights=Mock(return_value=False),guard_new_reservation=Mock(return_value=False))
        with patch.dict("sys.modules",{
            "frappe":NS(local=site,throw=fail,_=str),
            "frappe.utils":NS(cint=int,flt=lambda x:float(x or 0),getdate=str),
            "kamra.authz":NS(ADMIN=[]),
            "kamra.sarawat_finance_scope":NS(OFFICIAL="official"),
            "kamra.sarawat_retail":NS(FINAL_SITE="test1",UAT_SITE="test2"),
            "kamra.sarawat_campaign_price":campaign,
        }):
            r=NS(**runpy.run_path("kamra/sarawat_reception_discount.py"))
            prop=r.PROPERTY
            for n in (5000,"1",10000):
                with self.assertRaises(ValueError):
                    r.booking_terms(prop,"type","first","last",n)
            r._check_reception_amount(prop,5000,5000)
            r._check_reception_amount(prop,None)
            with self.assertRaises(ValueError):
                r._check_reception_amount(prop,3000,5000)
            campaign.permits_nights.return_value=True
            self.assertEqual({},r.booking_terms(prop,"type","first","last",0,night_prices=[10000]))
            campaign.guard_new_reservation.return_value=True
            r.prepare_reservation(NS())
            site.site="other"
            r._check_reception_amount(prop,5000)
