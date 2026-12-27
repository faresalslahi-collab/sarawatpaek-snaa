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
            _scope=lambda p:self.scope, _check_receipts=self.receipts, _visible_rows=self.snapshot, _snapshot=self.snapshot)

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
