import importlib
import unittest
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch


class Suggestions(unittest.TestCase):
    def setUp(self):
        self.user = Row(user="owner")
        self.db = Mock()
        self.db.get_value.return_value = None
        self.counters = Row(config=lambda a: {"items": {"m": {"item_code": "9001372251329"}}},
                            catalog=lambda a, cfg: [Row(name="m", item_name="راس - بطيخ")])
        ctx = patch.dict("sys.modules", {
            "frappe": Row(whitelist=lambda **kw: lambda f: f, session=self.user,
                          throw=Mock(side_effect=PermissionError), PermissionError=PermissionError, db=self.db),
            "kamra.sarawat_room_alerts": Row(is_monitor_owner=lambda u: u == "owner"),
            "kamra_erpnext_integration": Row(official_counters=self.counters),
        })
        ctx.start()
        self.addCleanup(ctx.stop)
        self.m = importlib.import_module("kamra.retail_suggestions")

    def test_access(self):
        with patch.object(self.m, "fetch") as fetch:
            for user, activity, item in [("owner", "other", "m"), ("owner", "shisha", "x"),
                                         ("cashier", "grocery", "m"), ("Administrator", "shisha", "m")]:
                self.user.user = user
                with self.assertRaises(PermissionError):
                    self.m.suggest(activity, item)
            fetch.assert_not_called()

    def test_existing_photo(self):
        self.db.get_value.return_value = "/files/existing.jpg"
        with patch.object(self.m, "fetch") as fetch:
            self.assertIn("note", self.m.suggest("grocery", "m"))
            fetch.assert_not_called()

    def test_exact(self):
        product = {"code": "9001372251329", "image_front_small_url": "photo"}
        with patch.object(self.m, "fetch", side_effect=[{"product": product}, "preview"]) as fetch:
            self.assertEqual(self.m.suggest("grocery", "m")["data"], "preview")
            self.assertIn(product["code"], fetch.call_args_list[0].args[0])
        product["code"] = "123"
        with patch.object(self.m, "fetch", return_value={"product": product}) as fetch:
            self.assertIn("note", self.m.suggest("grocery", "m"))
            self.assertEqual(fetch.call_count, 1)
        self.assertFalse(self.m.valid("9001372251328"))
        self.db.set_value.assert_not_called()

    def test_name(self):
        info = {"thumbnail": {"source": "thumb"}, "originalimage": {
                "source": "https://upload.wikimedia.org/wikipedia/commons/c/cc/melon.jpg"}}
        with patch.object(self.m, "fetch", side_effect=[info, "preview"]) as fetch:
            self.assertEqual(self.m.suggest("shisha", "m")["data"], "preview")
            self.assertTrue(fetch.call_args_list[0].args[0].endswith("/Watermelon"))
        self.db.set_value.assert_not_called()

    def test_large_wikimedia_original(self):
        original = "https://thumb.wikimedia.org/wikipedia/commons/thumb/5/53/Grapes.jpg/3840px-Grapes.jpg"
        info = {"thumbnail": {"source": "thumb"}, "originalimage": {"source": original}}
        with patch.object(self.m, "fetch", side_effect=[info, "preview"]):
            self.assertTrue(self.m.shisha("شيشة عنب")["link"].endswith("File:Grapes.jpg"))

    def test_only_supported_sources(self):
        for url in ("http://upload.wikimedia.org/a", "https://example.org/a"):
            with self.assertRaises(ValueError):
                self.m.fetch(url, True)
