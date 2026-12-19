import re
import runpy
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch


class ShiftGuardTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("tail", 2, lambda s,n: s[-n:])
        self.db.executescript("""
        CREATE TABLE `tabKamra Transfer Review` (name,property,status,collector,provider,
            reference,reference_key,source_reservation,source_event,source_order,amount,currency,modified);
        CREATE TABLE `tabKamra Posting Record` (name,transfer_key,status,company,source_property,payment_entry,journal_entry);
        CREATE TABLE `tabPayment Entry` (name,company,docstatus);
        CREATE TABLE `tabJournal Entry` (name,company,docstatus);
        INSERT INTO `tabJournal Entry` VALUES ('J','C',1);
        INSERT INTO `tabKamra Transfer Review` VALUES
            ('a','P','Approved','clerk','JIB','123456','K','R',NULL,NULL,6000,'YER','2020-01-01'),
            ('b','P','Pending','other','JIB','123457','Y','T',NULL,NULL,1,'YER','2021-01-01'),
            ('c','Q','Approved','other','JIB','123458','Z','U',NULL,NULL,1,'YER','2021-01-02');
        """)
        def read(sql, args, as_dict):
            self.assertTrue(sql.strip().startswith("SELECT"))
            self.assertEqual('FOR UPDATE' in sql, args["actor"] is not None)
            sql = re.sub(r"%\((\w+)\)s", r":\1", sql.replace("RIGHT(", "tail(").replace("FOR UPDATE",""))
            return [dict(r) for r in self.db.execute(sql,args)]
        self.lock = Mock(return_value="C")
        self.f = NS(local=NS(site="official"),session=NS(user="boss"),
                    conf={"kamra_finance_company":"C"},db=NS(get_value=self.lock,sql=read),
                    throw=Mock(side_effect=ValueError))
        modules = {"frappe":self.f, "kamra.sarawat_daily":NS(COMPANY="C"),
                   "kamra.sarawat_finance_scope":NS(OFFICIAL="official",PROPERTY="P")}
        ctx = patch.dict("sys.modules", modules)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.fn = runpy.run_path(str(Path(__file__).parents[1]/"kamra/sarawat_shift_guard.py"))
        self.doc = NS(property="P", user="clerk")

    def test_prior_approval_blocks_own_till_even_for_supervisor(self):
        with self.assertRaises(ValueError):
            self.fn["guard_close"](self.doc)
        self.lock.assert_called_once_with("Company","C","name",for_update=True)
        rows = self.fn["outstanding"]("C")
        self.assertEqual([(r["source"],r["amount"],r["suffix"]) for r in rows],[("R",6000,"3456")])
        self.doc.user = "other"
        self.fn["guard_close"](self.doc)

    def test_only_matching_post_releases_and_removes_alert(self):
        for status, company, prop, key in [("Failed","C","P","K"),("Posted","X","P","K"),
                                           ("Posted","C","Q","K"),("Posted","C","P","Y")]:
            self.db.execute("INSERT INTO `tabKamra Posting Record` VALUES ('p',?,?,?,?,'','J')",(key,status,company,prop))
            with self.assertRaises(ValueError):
                self.fn["guard_close"](self.doc)
        self.db.execute("INSERT INTO `tabKamra Posting Record` VALUES ('v','K','Posted','C','P','E','')")
        self.db.execute("INSERT INTO `tabPayment Entry` VALUES ('E','C',2)")
        with self.assertRaises(ValueError):
            self.fn["guard_close"](self.doc)
        self.db.execute("UPDATE `tabPayment Entry` SET docstatus=1")
        self.fn["guard_close"](self.doc)
        self.assertEqual(self.fn["outstanding"]("C"),[])

    def test_blank_key_never_proves_posting(self):
        self.db.execute("UPDATE `tabKamra Transfer Review` SET reference_key=''")
        self.db.execute("INSERT INTO `tabKamra Posting Record` VALUES ('p','','Posted','C','P','','J')")
        with self.assertRaises(ValueError):
            self.fn["guard_close"](self.doc)

    def test_other_sites_unchanged(self):
        self.f.local.site = "test"
        self.fn["guard_close"](self.doc)
        self.lock.assert_not_called()
