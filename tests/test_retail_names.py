import importlib
import unittest
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch


class Names(unittest.TestCase):
    def setUp(self):
        self.actor = Row(user="owner")
        self.db = Mock()
        self.db.get_value.return_value = None
        self.counters = Row(config=lambda a: {"items": {"m": {"item_code": "ABC"}}},
                            catalog=lambda a, cfg: [Row(name="m", item_name="بسكويت ديمة نيو")])
        ctx = patch.dict("sys.modules", {
            "frappe": Row(whitelist=lambda **kw: lambda f: f, session=self.actor,
                          throw=Mock(side_effect=PermissionError), PermissionError=PermissionError, db=self.db),
            "kamra.sarawat_room_alerts": Row(is_monitor_owner=lambda u: u == "owner"),
            "kamra_erpnext_integration": Row(official_counters=self.counters),
        })
        ctx.start()
        self.addCleanup(ctx.stop)
        self.m = importlib.import_module("kamra.retail_names")

    def test_guards(self):
        with patch.object(self.m, "fetch") as get:
            self.db.get_value.return_value = "/files/already.jpg"
            self.assertFalse(self.m.search("m")["choices"])
            self.db.get_value.return_value = None
            for actor, item, q in [("owner","x",""),("cashier","m",""),("Administrator","m",""),
                                   ("owner","m","https://example.org")]:
                self.actor.user = actor
                with self.assertRaises(PermissionError):
                    self.m.search(item, q)
            get.assert_not_called()

    def test_english_arabic_brand_duplicates(self):
        with patch.object(self.m, "fetch", side_effect=["first","same","same"]) as get:
            choices = self.m.search("m")["choices"]
            self.assertEqual(len(choices),2)
            self.assertIn("deemah.com", get.call_args_list[0].args[0])
            self.assertIn("%D8", get.call_args_list[1].args[0])
            self.assertIn("Deemah%20Neo", get.call_args_list[2].args[0])
        self.db.set_value.assert_not_called()

    def test_custom_only(self):
        with patch.object(self.m, "fetch", return_value="test") as get:
            self.assertEqual(self.m.search("m","Neo chocolate")["choices"][0]["title"],"Neo chocolate")
            self.assertEqual(1,get.call_count)

    def test_timeout(self):
        with patch.object(self.m,"fetch",side_effect=[TimeoutError(), "image", TimeoutError()]):
            self.assertEqual(len(self.m.search("m")["choices"]),1)
