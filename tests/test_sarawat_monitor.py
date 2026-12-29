import ast
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace


class MonitorTests(unittest.TestCase):
	def setUp(self):
		tree = ast.parse(Path("kamra/sarawat_monitor.py").read_text())
		tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
		for fn in tree.body:
			fn.decorator_list = []
		self.env = dict(OFFICIAL="official", PROPERTY="hotel", frappe=SimpleNamespace(
			local=SimpleNamespace(site="official"), PermissionError=PermissionError,
			throw=Mock(side_effect=PermissionError)))
		exec(compile(tree, "monitor", "exec"), self.env)

	def test_shift_identifiers_only_in_owner_detail(self):
		report = dict(business_date="2026-12-29", sessions=[
			dict(name="S1", status="Closed", cashier_id="A"),
			dict(name="S2", status="Open", cashier_id="B", user="private")])
		self.env["frappe"].db = SimpleNamespace(sql=Mock(return_value=[]))
		with patch.dict("sys.modules", {"kamra.cashier":SimpleNamespace(shift_report=Mock(return_value=report))}):
			self.assertNotIn("openShifts", self.env["_summary"]("hotel"))
			self.assertEqual(self.env["_summary"]("hotel", include_open=True)["openShifts"],
				[{"session":"S2", "cashier":"B"}])

	def test_counts(self):
		sessions = [dict(status="Closed", variance=2, ticket_sales={"matched":False}),
			dict(status="Open", variance=3, ticket_sales={"matched":True})]
		self.assertEqual(self.env["_counts"](sessions, [("Pending", 4), ("Approved", 1)]),
			dict(open=1, variance=1, tickets=1, pending=4, approved=1))

	def test_denied(self):
		for prop in ["unrelated", "hotel"]:
			if prop == "hotel":
				self.env["frappe"].local.site = "other"
			with self.assertRaises(PermissionError):
				self.env["_guard"](prop)

	def test_no_execution(self):
		requests = Mock()
		requests.post.return_value.status_code = 200
		requests.post.return_value.json.return_value = {"choices":[{"message":{
			"tool_calls":[{"name":"collect"}], "content":"text"}}]}
		self.env.update(_guard=Mock(), _provider=Mock(return_value=Mock(model="example")))
		self.env["_provider"].return_value.get_password.return_value = "dummy"
		with patch.dict("sys.modules", {"requests":requests}):
			self.assertEqual(self.env["question"]("hotel","test"),"text")
		args = requests.post.call_args.kwargs
		self.assertFalse(args["allow_redirects"])
		self.assertNotIn("tools", args["json"])
		self.assertNotIn("hotel", str(args["json"]))
		self.assertFalse(args["json"]["store"])

	def test_legacy_blocked_before_provider(self):
		tree = ast.parse(Path("kamra/assistant.py").read_text())
		for name in ("ask", "ask_stream", "help_ask"):
			fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name==name)
			fn.decorator_list = []
			self.env["_settings"] = Mock()
			with patch.dict("sys.modules", {"kamra.sarawat_finance_scope":SimpleNamespace(OFFICIAL="official"),
				"werkzeug.wrappers":Mock()}):
				exec(compile(ast.Module(body=[fn],type_ignores=[]), "assistant", "exec"), self.env)
				with self.assertRaises(PermissionError):
					self.env[name]("hotel", [])
				self.env["_settings"].assert_not_called()

	def test_owner_required_for_data_and_chat_even_with_reviewer_role(self):
		session = self.env["frappe"].session = SimpleNamespace(user="owner")
		access = Mock(return_value=("owner", "hotel", {}, "reviewer"))
		self.env["_provider"] = Mock()
		with patch.dict("sys.modules", {
			"kamra_erpnext_integration.live_room_transfer": SimpleNamespace(_access=access),
			"kamra.sarawat_room_alerts": SimpleNamespace(is_monitor_owner=lambda actor: actor=="owner")
		}):
			self.env["_guard"]("hotel")
			for actor, role, user in [("AYMEN","collector","AYMEN"), ("desk","reviewer","desk"),
					("owner","reviewer","AYMEN"), ("owner","collector","owner"),
					("Administrator","reviewer","Administrator")]:
				session.user = user
				access.return_value = actor, "hotel", {}, role
				with self.assertRaises(PermissionError):
					self.env["overview"]("hotel")
				with self.assertRaises(PermissionError):
					self.env["question"]("hotel", "test")
			self.env["_provider"].assert_not_called()

	def test_prior_open_only_and_zero_cash(self):
		import sqlite3
		from decimal import Decimal
		db = sqlite3.connect(":memory:")
		self.addCleanup(db.close)
		db.executescript("""
			CREATE TABLE `tabCashier Session` (name,property,business_date,status,cashier,expected_cash,opening_float,opened_at);
			CREATE TABLE tabCashier (name,cashier_id);
			INSERT INTO tabCashier VALUES ('c1','ABDO'),('c2','AYMEN');
			INSERT INTO `tabCashier Session` VALUES
			('first','hotel','2026-12-26','Open','c1',2500,500,1),
			('second','hotel','2026-12-27','Open','c2',0,0,2),
			('pending','hotel','2026-12-27','Closed','c2',10000,0,3),
			('today','hotel','2026-12-28','Open','c1',100,0,4),
			('elsewhere','other','2026-12-26','Open','c2',500,0,5),
			('future','hotel','2026-12-29','Open','c2',100,0,6);
			PRAGMA query_only=ON;
		""")
		self.env["frappe"].db = SimpleNamespace(sql=lambda q,args: db.execute(q.replace("%s","?"),args).fetchall())
		self.env.update(_guard=Mock(), _configured=lambda p: False,
			_summary=lambda p: dict(date="2026-12-28", counts={"open":1}))
		with patch.dict("sys.modules", {"kamra.sarawat_daily":SimpleNamespace(_money=Decimal)}):
			result = self.env["overview"]("hotel")
			self.assertEqual(result["counts"],{"open":1})
			self.assertEqual(result["carried"], [
				dict(day="2026-12-26",session="first",cashier="ABDO",expected=2000),
				dict(day="2026-12-27",session="second",cashier="AYMEN",expected=0)])
			self.assertEqual(self.env["_carried_shifts"]("hotel","2026-12-26"),[])
