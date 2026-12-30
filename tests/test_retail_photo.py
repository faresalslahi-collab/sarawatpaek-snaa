import base64
import runpy
import unittest
from io import BytesIO
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch

from PIL import Image


class RetailPhoto(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.get_value.return_value = Row(image="")
        self.save = Mock(return_value=Row(file_url="/files/photo.jpg"))
        self.actor = Row(user="owner")
        modules = {
            "frappe": Row(whitelist=lambda **kw: lambda f: f, session=self.actor,
                          throw=Mock(side_effect=ValueError), PermissionError=PermissionError,
                          db=self.db, clear_document_cache=Mock()),
            "kamra.sarawat_room_alerts": Row(is_monitor_owner=lambda u: u == "owner"),
            "kamra_erpnext_integration": Row(official_counters=Row(
                config=lambda a: {"items": {"m": {"item_code": "123"}}},
                catalog=lambda a, cfg: [Row(name="m")])),
            "frappe.utils.file_manager": Row(save_file=self.save),
        }
        ctx = patch.dict("sys.modules", modules)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.upload = runpy.run_path("kamra/retail_photo.py")["upload"]
        buf = BytesIO()
        Image.new("RGB", (1000, 500)).save(buf, format="PNG")
        self.data = base64.b64encode(buf.getvalue()).decode()

    def test_thumbnail_only(self):
        self.upload("grocery", "m", "123", self.data)
        image = Image.open(BytesIO(self.save.call_args.args[1]))
        self.assertEqual(image.size, (600, 300))
        self.assertEqual(image.format, "JPEG")
        self.db.set_value.assert_called_once_with("Item", "123", "image", "/files/photo.jpg")

    def test_guards(self):
        for args in [("other", "m", "123", self.data), ("shisha", "m", "456", self.data),
                     ("shisha", "m", "123", "AAAA"), ("grocery", "m", "123", self.data, "stale")]:
            with self.assertRaises(ValueError):
                self.upload(*args)
        self.actor.user = "cashier"
        with self.assertRaises(ValueError):
            self.upload("grocery", "m", "123", self.data)
        self.save.assert_not_called()
        self.db.set_value.assert_not_called()
