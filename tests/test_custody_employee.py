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
            _scope=lambda p:self.scope, _check_receipts=self.receipts, _snapshot=self.snapshot)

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
