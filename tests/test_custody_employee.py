"""Read and request boundaries, using only synthetic till records."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace as Row
from unittest.mock import Mock
from decimal import Decimal


def functions(module, names, **env):
    tree = ast.parse(Path("kamra", module+".py").read_text())
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    for fn in tree.body:
        fn.decorator_list = []
    exec(compile(tree, module, "exec"), env)
    return Row(**{k: env[k] for k in names})


class EmployeeCustody(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.actor = "desk-a"
        self.f = Mock(db=self.db, PermissionError=PermissionError)
        self.f.throw.side_effect = PermissionError
        self.scope = dict(user=self.actor, cashier="A", outlet=["is","not set"])
        self.rows = [dict(session="own", state="pending", remaining=90, account="cash")]
        self.receipts = Mock()
        self.api = functions("sarawat_custody", ["_closed", "request_handover","mine"],
            frappe=self.f, PROPERTY="hotel", FIELDS=[], REQUEST="Request", _money=Decimal,
            _scope=lambda p:self.scope, _check_receipts=self.receipts, _collection_rows=self.snapshot, _snapshot=self.snapshot)

    def snapshot(self, filters):
        self.assertEqual(filters,self.scope)
        return self.rows

    def test_only_own_closed_session(self):
        self.db.get_value.return_value=None
        with self.assertRaises(PermissionError):
            self.api.request_handover("hotel","other")
        self.assertEqual(self.db.get_value.call_args.args[1],dict(self.scope,name="other",property="hotel",status="Closed"))
        self.assertTrue(self.db.get_value.call_args.kwargs["for_update"])
        self.f.get_doc.assert_not_called()
        self.assertEqual(self.api.mine("hotel")["rows"],self.rows)

    def test_request_only_once_no_posting(self):
        self.db.get_value.return_value=Row(name="own",cashier="A",user=self.actor,closed_at=True)
        for state in ["open","received","conflict","review","empty"]:
            self.rows[0]["state"]=state
            with self.assertRaises(PermissionError):
                self.api.request_handover("hotel","own")
        self.rows[0]["state"]="pending"
        self.api.request_handover("hotel","own")
        self.rows[0]["requested"]="date"
        self.api.request_handover("hotel","own")
        self.f.get_doc.assert_called_once_with(dict(doctype="Request",shift="own",cashier="A",
            requested_by=self.actor,amount=90,source_account="cash"))
        self.f.get_doc.return_value.insert.assert_called_once()
        self.receipts.assert_called_once()
        self.db.set_value.assert_not_called()

    def test_statement_excludes_day_even_for_owner(self):
        from unittest.mock import patch
        shift = Row(name="own", user=self.actor, opened_at=1, closed_at=2,
                    drops=0, paid_outs=0, petty_cash=0, business_date="day")
        rows = [dict(session=k, cashier=k, day="day", collection={}) for k in ("other", "own")]
        modules = {"kamra.sarawat_reception": Row(limited=lambda:False),
                   "kamra.sarawat_departures": Row(_active_estimates=lambda stays:{}),
                   "kamra.sarawat_attribution": Row(summaries=lambda p,s:{})}
        self.db.sql.return_value = []
        authorize = Mock()
        api = functions("sarawat_custody", ["statement"], frappe=self.f, PROPERTY="hotel",
                        _authorize=authorize, _closed=lambda *args:shift,
                        _collection_rows=lambda scope:rows, _detail=lambda *args:dict(stays=[]))
        with patch.dict("sys.modules", modules):
            result = api.statement("hotel", "own")
        authorize.assert_called_once_with("hotel")
        self.assertEqual(result["custody"], rows[1])
        self.assertNotIn("daily", result)
        self.assertNotIn("other", str(result))

    def test_reception_routes(self):
        api=functions("sarawat_reception",["permitted"],METHODS=set(),PROPERTY="hotel")
        for method in ("mine","statement","request_handover","overview","receive"):
            path="/api/method/kamra.sarawat_custody."+method
            self.assertEqual(api.permitted(path,"POST",dict(property="hotel")),method not in ("overview","receive"))
            self.assertFalse(api.permitted(path,"GET",dict(property="hotel")))
            self.assertFalse(api.permitted(path,"POST",dict(property="other")))


class TransferVisibility(unittest.TestCase):
    def test_query_is_read_only_and_scoped_by_shift_collector_time_property(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE `tabCashier Session`(name,user,property,status,opened_at,closed_at,outlet);
            CREATE TABLE `tabKamra Transfer Review`(name,property,collector,creation,status,provider,reference,
                amount,currency,source_reservation,source_event,source_order,reference_key);
            CREATE TABLE `tabKamra Posting Record`(company,source_property,transfer_key,status,journal_entry,payment_entry);
            CREATE TABLE `tabJournal Entry`(name,company,docstatus);
            CREATE TABLE `tabPayment Entry`(name,company,docstatus);
            CREATE TABLE tabReservation(name,property,room);
            CREATE TABLE tabRoom(name,property,room_number);
            INSERT INTO `tabCashier Session` VALUES ('A','a','P','Open',5,NULL,''),('B','b','P','Closed',1,4,'');
            INSERT INTO tabReservation VALUES ('R','P','room');
            INSERT INTO tabRoom VALUES ('room','P','101');
            INSERT INTO `tabKamra Posting Record` VALUES ('C','P','posted','Posted','J',NULL),
                ('C','P','cancel','Posted','K',NULL);
            INSERT INTO `tabJournal Entry` VALUES ('J','C',1),('K','C',2);
        """)
        for key, prop, actor, at, state in [
            ('pending','P','a',6,'Pending'), ('wrong','X','a',7,'Pending'), ('old','P','a',4,'Approved'),
            ('approved','P','a',8,'Approved'), ('reject','P','a',9,'Rejected'),('posted','P','b',3,'Approved'),
            ('cancel','P','b',2,'Approved'), ('late','P','b',5,'Pending')]:
            db.execute("INSERT INTO `tabKamra Transfer Review` VALUES (?,?,?,?,?,'JIB','ref',800,'YER','R','','',?)",
                       (key, prop, actor, at, state, key))
        db.execute("PRAGMA query_only=ON")
        db.row_factory = sqlite3.Row

        def read(sql, params, as_dict):
            self.assertTrue(as_dict)
            sql = sql % dict(company='?1', prop='?2', sessions='('+','.join('?' for _ in params['sessions'])+')')
            return [Row(**dict(r)) for r in db.execute(sql,(params['company'],params['prop'],*params['sessions']))]

        api = functions("sarawat_custody", ["_visible_rows"], COMPANY="C", PROPERTY="P",
                        frappe=Row(db=Row(sql=read)), _snapshot=lambda ids:[dict(session=i,remaining=75) for i in ids])
        for ids in [['A'], ['B'], ['A','B']]:
            for card in api._visible_rows(ids):
                self.assertIn(card['session'], ids)
                self.assertEqual(card['remaining'],75)
                expected = {'pending':'pending','approved':'approved','reject':'rejected'} if card['session']=='A' else {'posted':'posted','cancel':'review'}
                self.assertEqual({t['id']:t['phase'] for t in card['transfers']},expected)
                self.assertTrue(all(t['room']=='101' for t in card['transfers']))


class CollectionSummary(unittest.TestCase):
    def test_reconciliation(self):
        calc = functions("sarawat_custody", ["_collections"], Decimal=Decimal, _money=Decimal)._collections
        def transfer(ref, phase, amount, provider="JIB"):
            return dict(reference=ref,phase=phase,amount=amount,provider=provider,currency="YER")
        def receipt(name,sid,amount,ref=None):
            return Row(name=name,session=sid,amount=amount,mode="Bank Transfer" if ref else "Cash",reference=ref)
        rows = [dict(session="A",state="open",remaining=100,transfers=[
            transfer("r","posted",80),transfer("x","pending",55),transfer("y","approved",40),
            transfer("z","rejected",100)]),dict(session="B",state="received",remaining=0,
            transfers=[transfer("s","posted",90,"KURAIMI")])]
        tx = [receipt("1","A",100),receipt("2","A",80,"r"),receipt("3","B",90,"s"),
              receipt("4","B",200),receipt("5","B",500)]
        a,b = calc(rows,tx,{"5"})
        self.assertEqual(a["collection"],dict(cash=100,JIB=80,KURAIMI=0,ONE_CASH=0,total=180,
                                              due=100,pending=55,approved=40,review=False))
        self.assertEqual(b["collection"]["total"],290)
        self.assertEqual(b["collection"]["due"],0)
        for bad in [tx+[tx[1]], tx[:1]+tx[2:], tx+[receipt("6","B",80,"r")]]:
            a,b = calc(rows,bad,{"5"})
            self.assertTrue(a["collection"]["review"])
            self.assertEqual(a["collection"]["total"],100)
        rows[0]["state"]="conflict"
        rows[0]["transfers"].append(transfer("r","posted",80))
        self.assertIsNone(calc(rows,tx,{"5"})[0]["collection"]["due"])
        self.assertEqual(rows[0]["collection"]["total"],100)


class DailyShiftLabels(unittest.TestCase):
    def test_employee_business_day_order_independent_of_display(self):
        label = functions("sarawat_custody", ["_shift_labels"])._shift_labels
        sessions = [Row(user=user, name=name, business_date=day, opened_at="2026-12-29 "+time)
                    for user, name, day, time in [
                        ("A", "third", "2026-12-28", "12:00"),
                        ("A", "first", "2026-12-28", "02:00"),
                        ("B", "other", "2026-12-28", "05:00"),
                        ("A", "second", "2026-12-28", "06:30"),
                        ("A", "today", "2026-12-29", "13:00")]]
        for ordered in (sessions, sessions[::-1]):
            rows = [dict(session=s.name, remaining=100) for s in ordered]
            label(ordered, rows)
            self.assertEqual({r["session"]: r["shift_no"] for r in rows},
                             dict(first=1, second=2, third=3, other=1, today=1))
            self.assertEqual([r["opened"] for r in rows], [s.opened_at for s in ordered])
            self.assertTrue(all(r["remaining"] == 100 for r in rows))


class OpeningError(unittest.TestCase):
    def setUp(self):
        import sys
        from unittest.mock import patch
        owner = Row(is_monitor_owner=lambda actor: actor == "owner")
        context = patch.dict(sys.modules, {"kamra.sarawat_room_alerts":owner})
        context.start()
        self.addCleanup(context.stop)
        self.s = Row(status="Closed", name="fixture", closed_at="end", cashier="AYMEN",
            business_date="2026-12-28", opening_float=1, expected_cash=48001, counted_cash=48000,
            variance=-1, drops=0, paid_outs=0, petty_cash=0, variance_status="Approved", variance_approved_by="owner")
        self.source = "1113 - fixture"
        self.lines = [dict(id=i, voucher="ACC-"+v, amount=a, account=self.source, mode="Cash", state="مطابق")
            for i,(v,a) in enumerate([("JV-2026-00075",10000),("JV-2026-00076",12000),
                ("JV-2026-00077",8000),("PAY-2026-00012",10000),("JV-2026-00080",8000)])]
        self.db = Mock()
        self.db.get_value.return_value = None
        self.api = functions("sarawat_custody", ["_opening_review","_row"], Decimal=Decimal, OFFICIAL="site",
            frappe=Row(db=self.db,local=Row(site="site")), _key=str, _money=Decimal,
            _detail=lambda *args:dict(receipts=self.lines, exceptions=[]))

    def test_no_auto_receipt(self):
        row = self.api._row(self.s,self.source)
        self.assertEqual((row["state"],row["remaining"],row["received"],row["variance"]),("pending",48000,0,-1))
        self.assertEqual(self.s.expected_cash,48001)

    def test_different_evidence_stays_on_hold(self):
        for field, bad in dict(variance_status="Needs Review",variance_approved_by="other",
                business_date="2026-12-29",cashier="ABDO",drops=1,variance=-2,counted_cash=47999).items():
            with self.subTest(field=field):
                s = Row(**{**vars(self.s),field:bad})
                self.assertEqual(self.api._row(s,self.source)["state"],"review")
        for field, bad in dict(id=1,voucher="invalid",mode="Bank Transfer",amount=9999,
                account="other",state="unmatched").items():
            with self.subTest(field=field):
                old = self.lines[0][field]
                self.lines[0][field] = bad
                self.assertEqual(self.api._row(self.s,self.source)["state"],"review")
                self.lines[0][field] = old
