import ast
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as Row
import unittest
import re
import sqlite3
from datetime import date

MODULE = Path("kamra/sarawat_posnext_retail.py")
def load():
    tree = ast.parse(MODULE.read_text())
    tree.body = [n for n in tree.body if not (isinstance(n, ast.Import) and n.names[0].name=="frappe")]
    env = {}
    exec(compile(tree, str(MODULE), "exec"), env)
    return env

class TestRetail(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.inv = dict(name="TEST-1", base_net_total=100, base_grand_total=100, currency="YER",
          is_return=0, base_change_amount=0, account_for_change_amount="Till",
          retail_income_account="Income", retail_cost_center="Center", account_number="4116-01",
          account_root="Income", account_currency="YER", account_group=0, account_disabled=0,
          cost_center_number="SP-05",center_group=0,center_disabled=0, marker=0,shift_ok=1)
        self.income = dict(account="Income",account_number="4116-01",root_type="Income",cost_center="Center",debit=0,credit=100)
        self.cash = dict(account="Till",account_number="1114",root_type="Asset",cost_center="Center",debit=100,credit=0)
        self.pay = dict(account="Till",configured_account="Till",mode_of_payment="نقد - البقالة",base_amount=100,
          account_number="1114",account_root="Asset",account_currency="YER",account_type="Cash",account_group=0,account_disabled=0)
    def inspect(self, inv=None, gl=None, payments=None):
        return self.m["inspect_one"](Row(**(self.inv if inv is None else inv)),
            [Row(**x) for x in ([self.income,self.cash] if gl is None else gl)],
            [Row(**x) for x in ([self.pay] if payments is None else payments)])
    def test_cash(self):
        result, issue=self.inspect()
        self.assertIsNone(issue)
        self.assertEqual(result["sector"],"البقالة")
        self.assertEqual(result["revenue"],Decimal(100))
        self.assertEqual(result["payment"][0]["amount"],Decimal(100))
    def test_credit_not_receipt(self):
        result, issue=self.inspect(gl=[self.income],payments=[])
        self.assertIsNone(issue)
        self.assertEqual(result["payment"],[])
        self.assertEqual(result["revenue"],100)
    def test_split_tender(self):
        bank={**self.cash,"account":"Bank","account_number":"1120","debit":40}
        bpay={**self.pay,"account":"Bank","configured_account":"Bank","account_number":"1120","mode_of_payment":"الكريمي","account_type":"Bank","base_amount":40}
        result, issue=self.inspect(gl=[self.income,{**self.cash,"debit":60},bank], payments=[{**self.pay,"base_amount":60},bpay])
        self.assertIsNone(issue)
        self.assertEqual(sum(p["amount"] for p in result["payment"]),100)
    def test_refund(self):
        result, issue=self.inspect(inv={**self.inv,"base_net_total":-100,"base_grand_total":-100,"is_return":1},
            gl=[{**self.income,"credit":0,"debit":100},{**self.cash,"debit":0,"credit":100}],
            payments=[{**self.pay,"base_amount":-100}])
        self.assertIsNone(issue)
        self.assertEqual(result["count"],-1)
        self.assertEqual(result["revenue"],-100)
        self.assertEqual(result["payment"][0]["amount"],-100)
    def test_change_once(self):
        result, issue=self.inspect(inv={**self.inv,"base_change_amount":20},payments=[{**self.pay,"base_amount":120}])
        self.assertIsNone(issue)
        self.assertEqual(result["payment"][0]["amount"],100)
    def test_marker_excluded(self):
        self.assertIsNone(self.inspect(inv={**self.inv,"marker":1})[0])
    def test_shift_required(self):
        self.assertIsNone(self.inspect(inv={**self.inv,"shift_ok":0})[0])
    def test_unknown_outlet(self):
        self.assertIsNone(self.inspect(inv={**self.inv,"account_number":"4112-01"})[0])
    def test_wrong_center(self):
        self.assertIsNone(self.inspect(inv={**self.inv,"cost_center_number":"SP-01"})[0])
    def test_no_gl(self):
        self.assertIsNone(self.inspect(gl=[])[0])
    def test_wrong_income(self):
        self.assertIsNone(self.inspect(gl=[{**self.income,"account":"Rooms"},self.cash])[0])
    def test_wrong_income_center(self):
        self.assertIsNone(self.inspect(gl=[{**self.income,"cost_center":"Other"},self.cash])[0])
    def test_wrong_payment_account(self):
        self.assertIsNone(self.inspect(payments=[{**self.pay,"configured_account":"Other"}])[0])
    def test_payment_delta(self):
        self.assertIsNone(self.inspect(gl=[self.income,{**self.cash,"debit":90}])[0])
    def test_negative_sale(self):
        self.assertIsNone(self.inspect(inv={**self.inv,"base_net_total":-100,"base_grand_total":-100},
            gl=[{**self.income,"debit":100,"credit":0},{**self.cash,"debit":0,"credit":100}],payments=[{**self.pay,"base_amount":-100}])[0])
    def test_tax_or_rounding_not_silently_counted(self):
        self.assertIsNone(self.inspect(inv={**self.inv,"base_grand_total":110})[0])
    def test_no_mutation_calls(self):
        calls={n.func.attr for n in ast.walk(ast.parse(MODULE.read_text())) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        self.assertFalse(calls & {"commit","insert","post","send","submit","set_value","save","delete","enqueue"})
    def test_native_statement_excludes_claimed_posnext(self):
        s=Path("kamra/sarawat_statement.py").read_text()
        self.assertIn('and invoice.name in claimed',s)
        self.assertIn('retail["claimed"]',s)
        self.assertIn('counter[1] += row["revenue"]',s)

class QueryFixture(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:"); self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
          CREATE TABLE "tabSales Invoice"(name,pos_profile,base_net_total,base_grand_total,currency,is_return,base_change_amount,account_for_change_amount,company,posting_date,docstatus,is_pos,posa_pos_opening_shift);
          CREATE TABLE "tabPOS Next Settings"(pos_profile,retail_income_account,retail_cost_center);
          CREATE TABLE "tabAccount"(name,company,account_number,root_type,account_currency,is_group,disabled,account_type);
          CREATE TABLE "tabCost Center"(name,company,cost_center_number,is_group,disabled);
          CREATE TABLE "tabPOS Opening Shift"(name,company,pos_profile,docstatus);
          CREATE TABLE "tabKamra Posting Record"(sales_invoice);
          CREATE TABLE "tabGL Entry"(voucher_no,account,cost_center,debit,credit,company,voucher_type,is_cancelled,posting_date);
          CREATE TABLE "tabSales Invoice Payment"(parent,mode_of_payment,account,base_amount,parenttype);
          CREATE TABLE "tabMode of Payment Account"(parent,company,default_account);
          INSERT INTO "tabPOS Next Settings" VALUES('retail','Sales','Center');
          INSERT INTO "tabAccount" VALUES('Sales','Hotel','4116-01','Income','YER',0,0,'Direct Income');
          INSERT INTO "tabAccount" VALUES('Till','Hotel','1114','Asset','YER',0,0,'Cash');
          INSERT INTO "tabCost Center" VALUES('Center','Hotel','SP-05',0,0);
          INSERT INTO "tabPOS Opening Shift" VALUES('SHIFT','Hotel','retail',1);
          INSERT INTO "tabMode of Payment Account" VALUES('Cash','Hotel','Till');
        """)
        def sql(q,params,as_dict=True):
            # SQLite proof of SQL grouping and join boundaries, not MariaDB acceptance.
            self.assertTrue(q.strip().startswith("SELECT"))
            params=dict(params)
            if "invoices" in params:
                names=params.pop("invoices")
                for i,n in enumerate(names): params[f"inv{i}"]=n
                q=q.replace("%(invoices)s","("+",".join(f":inv{i}" for i in range(len(names)))+")")
            q=re.sub(r"%\((\w+)\)s",r":\1",q)
            return [Row(**dict(r)) for r in self.db.execute(q,params)]
        self.src = Row(db=Row(exists=lambda dt,*a: dt=="DocType",has_column=lambda *a:True,
                               get_value=lambda *a:"YER",sql=sql),
                      conf={"kamra_finance_company":"Hotel","kamra_finance_property":"P"},
                      get_all=lambda *a,**kw:["P"])
        self.m=load(); self.m["frappe"]=self.src
    def invoice(self,name,day="2027-01-01",company="Hotel",shift="SHIFT",profile="retail",docstatus=1,marker=False,duplicate_cancelled=True):
        self.db.execute('INSERT INTO "tabSales Invoice" VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (name,profile,100,100,"YER",0,0,"Till",company,day,docstatus,1,shift))
        self.db.execute('INSERT INTO "tabGL Entry" VALUES(?,?,?,?,?,?,?,?,?)',
                        (name,"Sales","Center",0,100,company,"Sales Invoice",0,day))
        self.db.execute('INSERT INTO "tabGL Entry" VALUES(?,?,?,?,?,?,?,?,?)',
                        (name,"Till","Center",100,0,company,"Sales Invoice",0,day))
        if duplicate_cancelled:
            self.db.execute('INSERT INTO "tabGL Entry" VALUES(?,?,?,?,?,?,?,?,?)',
                            (name,"Sales","Center",0,100,company,"Sales Invoice",1,day))
        self.db.execute('INSERT INTO "tabSales Invoice Payment" VALUES(?,?,?,?,?)',(name,"Cash","Till",100,"Sales Invoice"))
        if marker: self.db.execute('INSERT INTO "tabKamra Posting Record" VALUES(?)',(name,))
    def query(self):
        return self.m["collect"]({"company":"Hotel","property":"P","day":"2027-01-01"})
    def test_full_sql_attribution(self):
        self.invoice("RIGHT")
        self.invoice("CANCELLED",docstatus=2)
        self.invoice("OTHER_DATE",day="2027-01-02")
        self.invoice("NO_SHIFT",shift="")
        self.invoice("WRONG_PROFILE",profile="native")
        self.invoice("OTHER_COMPANY",company="Other")
        self.invoice("ALREADY_KAMRA",marker=True)
        r=self.query()
        self.assertEqual(r["claimed"],{"RIGHT","ALREADY_KAMRA"})
        self.assertEqual(r["verified_revenue"],100)
        self.assertEqual(len(r["rows"]),1)
        self.assertEqual(r["state"],"review")
        self.assertEqual(r["issues"][0]["invoice"],"ALREADY_KAMRA")
    def test_duplicate_settings_fail_closed(self):
        self.invoice("RIGHT")
        self.db.execute('INSERT INTO "tabPOS Next Settings" VALUES(?,?,?)',("retail","Sales","Center"))
        r=self.query()
        self.assertEqual(r["verified_revenue"],0)
        self.assertEqual(r["state"],"review")
        self.assertEqual(len(r["issues"]),1)
    def test_property_uncertain(self):
        self.src.get_all=lambda *a,**kw:["P","other"]
        self.assertEqual(self.query()["state"],"unavailable")

class ReportContext(unittest.TestCase):
    def test_dated_report_and_separate_totals(self):
        tree=ast.parse(Path("kamra/www/sarawat_retail_posnext.py").read_text())
        tree.body=[n for n in tree.body if not isinstance(n,(ast.Import,ast.ImportFrom)) or (isinstance(n,ast.ImportFrom) and n.module in ("collections","decimal"))]
        calls=[]
        def collect(args):
            calls.append(args)
            return {"state":"verified","issues":[],"claimed":{"DIRECT"},"verified_revenue":Decimal(80),"rows":[{"sector":"البقالة","count":1,"revenue":Decimal(100),"payment":[{"account":"Till","amount":Decimal(100)}]},{"sector":"البقالة","count":-1,"revenue":Decimal(-20),"payment":[{"account":"Till","amount":Decimal(-20)}]}]}
        def collect_room(args,claimed):
            self.assertEqual(args,calls[0]);self.assertEqual(claimed,{"DIRECT"})
            return {"state":"verified","issues":[],"verified_revenue":Decimal(150),
                    "rows":[{"sector":"البقالة","count":1,"revenue":Decimal(150),"cancelled":False}]}
        def throw(*args): raise PermissionError(args)
        f=Row(local=Row(site="Final"),session=Row(user="Administrator"),PermissionError=PermissionError,throw=throw,
              only_for=lambda role:self.assertEqual(role,"System Manager"),conf={"kamra_finance_company":"sarawatpark","kamra_finance_property":"P"},form_dict={"from_date":"2027-01-02","to_date":"2027-01-02"})
        env={"frappe":f,"FINAL_SITE":"Final","OFFICIAL":"Official","PROPERTY":"P","assert_property_access":lambda prop:self.assertEqual(prop,"P"),
             "getdate":lambda x:x if isinstance(x,date) else date.fromisoformat(x), "today":lambda:"2027-01-02","collect":collect,"collect_room":collect_room,"MAPPING":{"4116-01":("البقالة","SP-05")}}
        exec(compile(tree,"report","exec"),env)
        c=Row()
        env["get_context"](c)
        self.assertEqual(calls,[{"company":"sarawatpark","property":"P","day":date(2027,1,2),"last":date(2027,1,2)}])
        self.assertEqual(c.totals["revenue"],80)
        self.assertEqual(c.totals["paid"],100)
        self.assertEqual(c.totals["refund"],20)
        self.assertEqual(c.combined_revenue,230)
        self.assertEqual(c.room_groups["البقالة"]["revenue"],150)
        self.assertTrue(c.room_verified)
        self.assertEqual(c.fmt(2000),"2,000")
        f.form_dict={"from_date":"2027-01-01","to_date":"2027-01-03"}
        with self.assertRaises(PermissionError): env["get_context"](Row())
        f.local.site="Other"
        with self.assertRaises(PermissionError): env["get_context"](Row())
        self.assertEqual(len(calls),1)

if __name__ == "__main__": unittest.main()
