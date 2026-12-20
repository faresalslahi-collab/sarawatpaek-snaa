"""Isolated contract tests, no bench or financial writes."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch


class TransferInbox(unittest.TestCase):
    def setUp(self):
        def throw(message, exc=ValueError):
            raise exc(message)

        decorate = lambda *a, **kw: lambda fn: fn
        self.db = Mock()
        self.post = Mock()
        spec = importlib.util.spec_from_file_location("alerts",
            Path(__file__).parents[1] / "kamra/sarawat_room_alerts.py")
        self.app = importlib.util.module_from_spec(spec)
        modules = patch.dict(sys.modules, {
            "frappe": NS(local=NS(site="official"), db=self.db, whitelist=decorate,
                         throw=throw, PermissionError=PermissionError),
            "kamra.authz": NS(require_perm=decorate),
            "kamra.sarawat_finance_scope": NS(OFFICIAL="official", PROPERTY="hotel"),
            "kamra.api": NS(add_folio_payment=self.post),
            "kamra_erpnext_integration.live_room_transfer": NS(_access=lambda:
                ("desk", "hotel", {"company": "co"}, self.mode)),
        })
        modules.start()
        self.addCleanup(modules.stop)
        spec.loader.exec_module(self.app)
        self.mode = "collector"
        self.row = NS(reviewer="finance", source_folio="F", source_reservation="R",
                      provider="JIB", amount=50, reference="REF1", reference_key="unique")
        self.record = NS(status="Posted", payment_entry="PE", source_property="hotel", company="co")

    def test_approved_then_replay(self):
        self.db.get_value.side_effect = [self.row, None, self.record, self.row, self.record]
        self.assertEqual(self.app.settle("hotel", "A")["status"], "Posted")
        self.assertTrue(self.app.settle("hotel", "A")["replay"])
        self.post.assert_called_once()
        args = self.post.call_args.kwargs
        self.assertEqual((args["transfer_provider"], args["reference"], args["amount"],
                          args["folio"]), ("JIB", "REF1", 50, "F"))
        self.assertTrue(args["idempotency_key"])
        filters = self.db.get_value.call_args_list[0].args[1]
        self.assertEqual(filters, dict(name="A", property="hotel", collector="desk",
                                       room_payment_kind="Payment", status="Approved"))

    def test_advance_replay_and_cancelled_journal(self):
        self.record.payment_entry = None
        self.record.journal_entry = "JV"
        self.record.review_reason = "Held receipt: Tx"
        self.db.get_value.side_effect = [self.row,None,self.record,"JV",self.row,self.record,"JV"]
        self.assertEqual(self.app.settle("hotel","A")["status"], "Posted")
        self.assertTrue(self.app.settle("hotel","A")["replay"])
        self.db.get_value.side_effect = [self.row,self.record,None]
        with self.assertRaises(ValueError):
            self.app.settle("hotel","A")
        self.post.assert_called_once()

    def test_no_confirmation_without_proof(self):
        self.db.get_value.side_effect = [self.row, None, None]
        with self.assertRaises(ValueError):
            self.app.settle("hotel", "A")

    def test_blocked_record(self):
        self.record.payment_entry = ""
        self.db.get_value.side_effect = [self.row, self.record]
        with self.assertRaises(ValueError):
            self.app.settle("hotel", "A")
        self.post.assert_not_called()

    def test_access(self):
        self.assertEqual(self.app.inbox("other")["rows"], [])
        self.mode = "reviewer"
        with self.assertRaises(PermissionError):
            self.app.settle("hotel", "A")
        self.mode = "collector"
        self.row.reviewer = "desk"
        self.db.get_value.side_effect = [None, self.row]
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.app.settle("hotel", "A")
        self.post.assert_not_called()

    def test_preview_is_cache_only_and_scoped(self):
        self.app.frappe.cache = cache = Mock()
        with self.assertRaises(PermissionError):
            self.app.jib_preview("hotel", "start")
        self.mode = "reviewer"
        with self.assertRaises(PermissionError):
            self.app.jib_preview("hotel", "start")
        with patch.object(self.app, "_preview_key", return_value="preview"):
            cache.get_value.return_value = None
            self.app.jib_preview("hotel", "start")
            first = cache.set_value.call_args.args[1]
            self.assertEqual(first["stage"], "pending")
            cache.get_value.return_value = first
            with self.assertRaises(ValueError):
                self.app.jib_preview("hotel", "approve", "stale")
            self.app.jib_preview("hotel", "approve", first["token"])
            approved = cache.set_value.call_args.args[1]
            self.assertEqual(approved["stage"], "approved")
            self.assertEqual(cache.set_value.call_args.kwargs["expires_in_sec"], 600)
            cache.get_value.return_value = approved
            self.app.jib_preview("hotel", "end", first["token"])
            cache.delete_value.assert_called_once_with("preview")
        self.assertEqual(self.db.mock_calls, [])
        self.post.assert_not_called()

    def test_pair_preview_ack_requires_recipient(self):
        store = {}
        self.app.frappe.cache = NS(get_value=store.get, delete_value=lambda k: store.pop(k, None),
            set_value=lambda k, v, **opts: store.update({k: v}))
        actor = "owner"
        self.app._access = lambda prop: (actor, "co", "reviewer" if actor == "owner" else "collector")
        self.app._preview_key = lambda who, mode: "self" if who == "owner" else None
        self.app._recipient = lambda who: who == "desk"
        self.app._eligible = lambda: False
        run = lambda action, token="": self.app.pair_preview("hotel", action, token)
        with self.assertRaises(ValueError):
            run("start")
        self.app._eligible = lambda: True
        run("start")
        token = store[self.app._PAIR]["token"]
        self.assertIsNone(self.app._pair_state("desk", "collector"))
        run("approve", token)
        self.assertFalse(self.app._pair_state("owner", "reviewer")["shown"])
        actor = "other"
        self.assertIsNone(self.app._pair_state(actor, "collector"))
        with self.assertRaises(PermissionError):
            run("shown", token)
        actor = "desk"
        self.assertEqual(self.app._pair_state(actor, "collector")["stage"], "approved")
        for action, value in [("shown", "wrong"), ("end", token), ("approve", token)]:
            with self.assertRaises(PermissionError):
                run(action, value)
        run("shown", token)
        actor = "owner"
        self.assertTrue(self.app._pair_state(actor, "reviewer")["shown"])
        run("end", token)
        self.assertEqual(store, {})
        self.assertEqual(self.db.mock_calls, [])
        self.post.assert_not_called()

    def test_collector_approved_only(self):
        mine = NS(status="Approved", collector="desk")
        self.db.sql.return_value = [mine, NS(status="Approved", collector="another"),
            NS(status="Pending", collector="desk"), NS(status="Posted", collector="desk"),
            NS(status="Rejected", collector="desk")]
        self.assertEqual(self.app.inbox("hotel")["rows"], [mine])
        sql, params = self.db.sql.call_args.args
        self.assertIn("r.collector=%(actor)s", sql)
        self.assertIn("r.status='Approved' AND p.name IS NULL", sql)
        self.assertEqual(params["actor"], "desk")
        self.post.assert_not_called()

    def test_reception_with_extra_roles_does_not_get_global_bell(self):
        self.mode = "reviewer"
        self.app.frappe.get_roles = lambda actor: ["Front Desk", "Finance"]
        self.db.sql.return_value = [NS(status="Pending", collector="other")]
        result = self.app.inbox("hotel")
        self.assertEqual((result["mode"], result["rows"]), ("collector", []))
        self.assertFalse(self.app.is_monitor_owner("AYMEN"))
        self.assertFalse(self.app.is_monitor_owner("فارس"))
        self.assertFalse(self.app.is_monitor_owner("Administrator"))
        self.post.assert_not_called()
