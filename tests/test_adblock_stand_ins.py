"""Ad blocking's stand-ins: a $redirect rule serves the page an empty script,
a see-through image or a do-nothing ad library instead of blocking it, so a
page that waits for one carries on (uBlock Origin's resources, by name)."""

import json
import unittest

from adblock_support import Blocking, Site

from browser.privacy import adblock_stand_ins
from browser.privacy.ad_blocker import FilterEngine

PAGE = """<!DOCTYPE html><title>page</title>
<script>window.events = {};</script>
<script src="/ads/ad.js" onload="events.ad = 'load'"
  onerror="events.ad = 'error'"></script>
<script src="/ads/plain.js" onload="events.plain = 'load'"
  onerror="events.plain = 'error'"></script>
<script src="/ads/only-rule.js"></script>
<script src="/ads/ima3.js"></script>
<img id=pixel src="/ads/pixel.gif" onload="events.pixel = 'load'"
  onerror="events.pixel = 'error'">
<script>
fetch('/ads/track').then(r => r.text()).then(
  t => events.track = 'ok:' + t, () => events.track = 'failed');
</script>
<script src="steed-resource:noop.js" onload="events.direct = 'load'"
  onerror="events.direct = 'error'"></script>"""
SITE = {
    "/page": ("text/html", PAGE),
    "/ads/ad.js": ("text/javascript", "window.adRan = true;"),
    "/ads/plain.js": ("text/javascript", "window.plainRan = true;"),
    "/ads/only-rule.js": ("text/javascript", "window.onlyRule = 'real';"),
    "/ads/ima3.js": ("text/javascript", "window.realIma = true;"),
    "/ads/track": ("text/plain", "tracked"),
}
RULES = [
    "/ads/ad.js$script,redirect=noop.js",
    "/ads/plain.js$script",
    # Only where something else blocks it: here nothing does.
    "/ads/only-rule.js$script,redirect-rule=noop.js",
    # With a priority, by another of its names.
    "/ads/ima3.js$script,redirect=google-ima3:5",
    "/ads/pixel.gif$image,redirect=1x1.gif",
    "/ads/track$xmlhttprequest,redirect-rule=nooptext",
    "/ads/track$xmlhttprequest",
]
OUTCOME = """JSON.stringify({events, adRan: !!window.adRan,
  onlyRule: window.onlyRule || null, realIma: !!window.realIma,
  ima: typeof (window.google && google.ima && google.ima.AdsLoader),
  pixel: document.getElementById('pixel').naturalWidth})"""


class RuleTests(unittest.TestCase):
    def test_redirect_rules_name_the_stand_in_to_serve(self):
        engine = FilterEngine(RULES + ["||ads.example/unknown.js$redirect=nothing.js"])
        page = "https://site.example/"
        for address, kind, expected in (
            ("https://site.example/ads/ad.js", "script", "noop.js"),
            ("https://site.example/ads/plain.js", "script", True),
            ("https://site.example/ads/only-rule.js", "script", False),
            ("https://site.example/ads/ima3.js", "script", "google-ima.js"),
            ("https://site.example/ads/pixel.gif", "image", "1x1.gif"),
            ("https://site.example/ads/track", "xmlhttprequest", "noop.txt"),
            # A name Steed has no stand-in for is blocked, as before.
            ("https://ads.example/unknown.js", "script", True),
            ("https://site.example/logo.png", "image", False),
        ):
            with self.subTest(address=address):
                self.assertEqual(engine.blocked(address, page, kind), expected)

    def test_every_stand_in_is_served_by_its_own_name(self):
        for name in adblock_stand_ins.STAND_INS:
            mime, data = adblock_stand_ins.content(name)
            self.assertTrue(mime)
            self.assertIsInstance(data, bytes)
        self.assertIsNone(adblock_stand_ins.content("nothing.js"))
        self.assertEqual(adblock_stand_ins.name_in("data:text/plain;base64,!!"), "")
        self.assertEqual(adblock_stand_ins.name_in(None), "")


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site(SITE)
        cls.blocking = Blocking()

    @classmethod
    def tearDownClass(cls):
        cls.blocking.close()
        cls.site.close()

    def outcome(self):
        blocking = self.blocking
        page = blocking.load(self.site.url("/page"))
        blocking.wait_for(
            page,
            "['ad', 'plain', 'pixel', 'track', 'direct'].every(name => name in events)",
        )
        return json.loads(blocking.evaluate(page, OUTCOME))

    def test_pages_get_stand_ins_for_what_the_rules_redirect(self):
        self.blocking.config.set("adblock_exceptions", [])
        self.blocking.service.engine = FilterEngine(RULES)
        found = self.outcome()
        events = found["events"]
        # The ad script's stand-in loaded (it does nothing); the plainly
        # blocked one failed, as blocked scripts do.
        self.assertEqual(events["ad"], "load")
        self.assertFalse(found["adRan"])
        self.assertEqual(events["plain"], "error")
        self.assertEqual(found["onlyRule"], "real")
        # Google's video ads library, as a do-nothing one players accept.
        self.assertFalse(found["realIma"])
        self.assertEqual(found["ima"], "function")
        self.assertEqual((events["pixel"], found["pixel"]), ("load", 1))
        self.assertEqual(events["track"], "ok:")
        # A page can't load a stand-in by itself.
        self.assertEqual(events["direct"], "error")

    def test_sites_left_alone_get_the_real_thing(self):
        self.blocking.service.engine = FilterEngine(RULES)
        self.blocking.config.set("adblock_exceptions", ["127.0.0.1"])
        try:
            found = self.outcome()
        finally:
            self.blocking.config.set("adblock_exceptions", [])
        self.assertTrue(found["adRan"])
        self.assertTrue(found["realIma"])
        self.assertEqual(found["events"]["track"], "ok:tracked")


if __name__ == "__main__":
    unittest.main()
