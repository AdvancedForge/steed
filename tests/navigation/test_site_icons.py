"""Site icons Steed fetches itself (browser/navigation/site_icons.py)."""

import unittest

from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QColor, QImage
from qt_test_support import application

from browser.navigation.site_icons import choose, decode


class SiteIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_the_page_named_icon_nearest_32_pixels_is_tried_first(self):
        links = [
            {"href": "https://cdn.example/touch.png", "rel": "apple-touch-icon"},
            {
                "href": "https://site.example/i.svg",
                "rel": "icon",
                "type": "image/svg+xml",
            },
            {"href": "https://site.example/i96.png", "rel": "icon", "sizes": "96x96"},
            {"href": "https://site.example/i32.png", "rel": "icon", "sizes": "32x32"},
            {"href": "javascript:alert(1)", "rel": "icon"},
            "not a link",
        ]
        self.assertEqual(
            choose(links, "https://site.example/watch?v=1#t=2"),
            [
                "https://site.example/i32.png",
                "https://site.example/i96.png",
                "https://site.example/i.svg",
                "https://cdn.example/touch.png",
            ],
        )
        # None named: the site's /favicon.ico, as browsers look for one.
        self.assertEqual(
            choose([], "https://site.example/a/b?c=d"),
            ["https://site.example/favicon.ico"],
        )
        self.assertEqual(choose(None, "steed:settings"), [])

    def test_only_an_image_is_an_icon(self):
        image = QImage(16, 16, QImage.Format.Format_ARGB32)
        image.fill(QColor("#e5484d"))
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        self.assertFalse(decode(bytes(buffer.data())).isNull())
        self.assertTrue(decode(b"<html>Not found</html>").isNull())
        self.assertTrue(decode(b"").isNull())


if __name__ == "__main__":
    unittest.main()
