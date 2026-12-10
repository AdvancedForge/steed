"""uBlock Origin's lists: on by default, downloaded with EasyList and
EasyPrivacy, they bring the scriptlets that take out video ads such as
YouTube's; Steed trusts them (and only them) with every scriptlet."""

import json
import unittest
from unittest.mock import patch

from adblock_support import Blocking, Site

from browser.privacy.ad_blocker import list_rules

FILLER = "\n".join(f"||filler-{n}.example^" for n in range(12))
UBLOCK_LIST = (
    """! Title: uBlock filters (a stand-in)
127.0.0.1##+js(set, adsEnabled, false)
127.0.0.1##+js(trusted-rpfr, advert, article, /api/text)
!#if env_firefox
127.0.0.1##+js(set, firefoxOnly, true)
!#else
127.0.0.1##+js(set, notFirefox, true)
!#endif
"""
    + FILLER
)
PAGE = """<!DOCTYPE html><script>
window.adsEnabled = true;
window.results = {adsEnabled: window.adsEnabled};
fetch('/api/text').then(r => r.text()).then(t => { results.text = t; });
</script>"""
SITE = {
    "/easylist": ("text/plain", "! EasyList\n" + FILLER),
    "/easyprivacy": ("text/plain", "! EasyPrivacy\n" + FILLER),
    "/ublock": ("text/plain", UBLOCK_LIST),
    "/page": ("text/html", PAGE),
    "/api/text": ("text/plain", "an advert here"),
}


class ListTests(unittest.TestCase):
    def test_lists_leave_out_what_they_keep_for_other_blockers(self):
        rules = list_rules(
            """! Title
!#if env_firefox
firefox-only##.ad
!#if cap_html_filtering
nested##.ad
!#endif
!#else
chromium##.ad
!#endif
!#if !env_mobile && ext_ublock
desktop##.ad
!#endif
!#if ext_ubol || env_chromium
either##.ad
!#endif
!#if ext_ubol
lite##.ad
!#endif
  ||everywhere^
[Adblock Plus 2.0]"""
        )
        self.assertEqual(
            rules, ["chromium##.ad", "desktop##.ad", "either##.ad", "||everywhere^"]
        )


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site(SITE)
        cls.blocking = Blocking()

    @classmethod
    def tearDownClass(cls):
        cls.blocking.close()
        cls.site.close()

    def settle(self):
        service = self.blocking.service
        self.blocking.wait(lambda: not service.updating and not service.compiling)

    def test_ublock_origins_lists_come_with_the_others_and_are_trusted(self):
        blocking, service = self.blocking, self.blocking.service
        # Trusted scriptlets of your own are left out, as uBlock Origin does
        # unless you allow them.
        blocking.config.update(
            {
                "adblock_ublock": True,
                "adblock_rules": ["127.0.0.1##+js(trusted-set, ownTrusted, true)"],
            }
        )
        with (
            patch(
                "browser.privacy.ad_blocker.SOURCES",
                (self.site.url("/easylist"), self.site.url("/easyprivacy")),
            ),
            patch("browser.privacy.ad_blocker.UBLOCK", (self.site.url("/ublock"),)),
        ):
            service.update()
            self.settle()
            calls = service.engine.scriptlets.calls_for("127.0.0.1")
            self.assertEqual(
                calls,
                [
                    ("set-constant", ("adsEnabled", "false")),
                    (
                        "trusted-replace-fetch-response",
                        ("advert", "article", "/api/text"),
                    ),
                    ("set-constant", ("notFirefox", "true")),
                ],
            )
            page = blocking.load(self.site.url("/page"))
            blocking.wait_for(page, "'text' in results")
            found = json.loads(blocking.evaluate(page, "JSON.stringify(results)"))
            self.assertEqual(found, {"adsEnabled": False, "text": "an article here"})
            # Turned off, their rules go at once, downloading nothing.
            blocking.config.set("adblock_ublock", False)
            with patch.object(service, "update") as update:
                service.lists_changed()
            update.assert_not_called()
            self.settle()
            self.assertEqual(service.engine.scriptlets.calls_for("127.0.0.1"), [])

    def test_the_page_offers_video_ads_on_by_default(self):
        from browser.privacy.adblock_dialog import AdBlockDialog

        service = self.blocking.service
        self.blocking.config.update({"adblock_ublock": True})
        dialog = AdBlockDialog(service)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.video_ads.isChecked())
        with patch.object(service, "lists_changed") as changed:
            dialog.video_ads.setChecked(False)
        changed.assert_called_once_with()
        self.assertIs(self.blocking.config.get("adblock_ublock"), False)


if __name__ == "__main__":
    unittest.main()
