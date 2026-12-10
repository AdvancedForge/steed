"""Scriptlets: the small scripts filter lists ask Steed to run in a site's
pages ("example.com##+js(set-constant, ads.enabled, false)"), Steed's own
versions under uBlock Origin's names, at the start of the site's pages and
frames, in the page's own world, never on sites left alone."""

import json
import unittest

from adblock_support import Blocking, Site

from browser.privacy import adblock_stand_ins, scriptlets
from browser.privacy.ad_blocker import FilterEngine
from browser.privacy.scriptlets import ScriptletIndex, split_arguments

# The page imitates ad scripts and the checks sites make for ad blockers; each
# result says whether a scriptlet stepped in.
PAGE = r"""<!DOCTYPE html><title>page</title>
<script>
window.results = {};
window.adsEnabled = true;
results.setConstant = window.adsEnabled;
var ytInitialPlayerResponse = {adPlacements: [1], videoDetails: {id: 'v'}};
results.nested = [typeof ytInitialPlayerResponse.adPlacements,
  typeof ytInitialPlayerResponse.videoDetails];
window.adblockDetector = {check() {}};
try { window.adblockDetector.check(); results.aopr = 'ran'; }
catch (error) { results.aopr = 'stopped'; }
try { window.popunder = 1; results.aopw = 'written'; }
catch (error) { results.aopw = 'stopped'; }
results.pruned = JSON.parse('{"ads": [1], "content": "x"}');
setTimeout(function adCheck() { results.timer = 'ran'; }, 10);
setTimeout(function () { results.otherTimer = 'ran'; }, 10);
setTimeout(function boosted() { results.boosted = 'ran'; }, 60000);
window.addEventListener('load', function adWall() { results.listener = 'ran'; });
results.popup = window.open('http://ads.example/popup') !== null;
eval("results.evaled = 'adcode'");
results.pwned = window.pwned === true;
window.blockAdBlock && blockAdBlock.onNotDetected(() => { results.bab = 'clean'; });
fetch('/api/player?id=1').then(r => r.json()).then(
  j => { results.fetched = j; }, () => { results.fetched = 'failed'; });
fetch('/ads/beacon').then(r => r.text()).then(
  t => { results.beacon = 'answered:' + t; }, () => { results.beacon = 'failed'; });
const xhr = new XMLHttpRequest();
xhr.open('GET', '/api/player?id=2');
xhr.onload = () => { results.xhr = JSON.parse(xhr.responseText); };
xhr.send();
const prevented = new XMLHttpRequest();
prevented.open('GET', '/ads/xhr');
prevented.onload = () => { results.prevented = [prevented.status, prevented.responseText]; };
prevented.send();
fetch('/api/text').then(r => r.text()).then(t => { results.replaced = t; });
// As YouTube's player asks for a video, and its list of what to watch next.
const playerRequest = {attestationRequest: {},
  context: {client: {clientName: 'WEB', userAgent: 'Mozilla/5.0 (X11; channel)'}},
  playbackContext: {contentPlaybackContext: {referer: 'https://127.0.0.1/watch'}}};
results.request = JSON.parse(JSON.stringify(playerRequest));
results.otherRequest = JSON.parse(JSON.stringify({context: {client: {clientName: 'WEB'}}}));
fetch('/api/watch').then(r => r.json()).then(
  j => { results.watch = j; }, () => { results.watch = 'failed'; });
</script>
<script>results.acs = 'started'; Math.random(); /* adblockNeedle */ results.acs = 'finished';</script>
<script>Math.random(); results.acsOther = 'finished';</script>
<script>results.rmnt = 'ran'; /* adblock-wall */</script>
<script>results.excluded = 'original'; /* keep-me */</script>
<script>results.included = 'original';</script>
<div id=ra data-ad="1">ad</div>
<div id=rc class="ad-box keep">box</div>
<iframe id=frame src="http://localhost:PORT/frame"></iframe>
<script>
window.addEventListener('message', (event) => { results.frame = event.data; });
document.addEventListener('DOMContentLoaded', () => setTimeout(() => {
  results.ra = document.getElementById('ra').hasAttribute('data-ad');
  results.rc = document.getElementById('rc').className;
  results.cookie = document.cookie;
}, 50));
</script>"""
FRAME = """<!DOCTYPE html><script>
window.frameFlag = true;
parent.postMessage({frameFlag: window.frameFlag,
  adsEnabled: window.adsEnabled === undefined ? 'unset' : window.adsEnabled}, '*');
</script>"""
SITE = {
    "/page": ("text/html", PAGE),
    "/frame": ("text/html", FRAME),
    "/api/player": (
        "application/json",
        '{"adPlacements": [{"ad": 1}], "videoDetails": {"id": "v"}}',
    ),
    "/api/text": ("text/plain", "an advert here"),
    "/api/watch": (
        "application/json",
        '[{"contents": {"itemSectionRenderer": {"contents": [{"adSlotRenderer": '
        '{"ad": 1}}, {"videoRenderer": {"id": "v"}}]}}}]',
    ),
    "/ads/beacon": ("text/plain", "tracked"),
    "/ads/xhr": ("text/plain", "tracked"),
}
RULES = [
    "127.0.0.1##+js(set-constant, adsEnabled, false)",
    "127.0.0.1##+js(set, ytInitialPlayerResponse.adPlacements, undefined)",
    "127.0.0.1##+js(aopr, adblockDetector)",
    "127.0.0.1##+js(aopw, popunder)",
    "127.0.0.1##+js(acs, Math.random, adblockNeedle)",
    "127.0.0.1##+js(json-prune, ads)",
    "127.0.0.1##+js(nostif, adCheck)",
    "127.0.0.1##+js(nano-stb, boosted, 60000, 0.001)",
    "127.0.0.1##+js(aeld, load, adWall)",
    "127.0.0.1##+js(nowoif, ads.example)",
    "127.0.0.1##+js(noeval-if, adcode)",
    r"127.0.0.1##+js(set, a\"); window.pwned = true; (\"b, 1)",
    "127.0.0.1##+js(json-prune-fetch-response, adPlacements, , propsToMatch, "
    r"url:/\/player\?id=1/)",
    "127.0.0.1##+js(json-prune-xhr-response, adPlacements, , propsToMatch, "
    "/player?id=2)",
    "127.0.0.1##+js(no-fetch-if, /ads/beacon)",
    "127.0.0.1##+js(no-xhr-if, /ads/xhr)",
    "127.0.0.1##+js(rmnt, script, adblock-wall)",
    "127.0.0.1##+js(ra, data-ad, #ra)",
    "127.0.0.1##+js(rc, ad-box)",
    "127.0.0.1##+js(set-cookie, consent, accepted)",
    "127.0.0.1##+js(nobab)",
    "127.0.0.1##+js(json-edit-fetch-response, "
    "..itemSectionRenderer.contents.*[?.adSlotRenderer], propsToMatch, /api/watch)",
    # Only from a list Steed trusts.
    "127.0.0.1##+js(trusted-rpfr, advert, article, /api/text)",
    "127.0.0.1##+js(trusted-rpnt, script, 'original', 'replaced', excludes, keep-me)",
    # uBlock Origin's newest for YouTube (December 2026): what its player asks.
    "127.0.0.1##+js(trusted-edit-inbound-object, JSON.stringify, 0, "
    '[?.attestationRequest][?.context.client.userAgent*="channel"].context.client'
    '[?.clientName=="WEB"]+={"clientScreen":"CHANNEL"})',
    "127.0.0.1##+js(trusted-edit-inbound-object, JSON.stringify, 0, "
    "[?.attestationRequest][?.context.client.userAgent=/channel|oaeb/]"
    ".playbackContext.contentPlaybackContext.referer="
    r'repl({"regex":"(?:#reloadxhr)?$"\,"replacement":"#reloadxhr"}))',
    # The frame's own site.
    "localhost##+js(set, frameFlag, false)",
]
OUTCOME = "JSON.stringify(results)"
DONE = (
    "['fetched', 'beacon', 'xhr', 'prevented', 'replaced', 'frame', 'ra', "
    "'otherTimer', 'watch'].every(name => name in results)"
    " && (!window.blockAdBlock || 'bab' in results)"
)


class RuleTests(unittest.TestCase):
    def test_arguments_are_read_as_ublock_origin_reads_them(self):
        self.assertEqual(split_arguments(r"set, a\, b, c"), ["set", "a, b", "c"])
        self.assertEqual(
            split_arguments("trusted-rpfr, '\"adPlacements\"', '\"no_ads\"', player?"),
            ["trusted-rpfr", '"adPlacements"', '"no_ads"', "player?"],
        )
        # Regular expressions keep their backslashes.
        self.assertEqual(
            split_arguments(r"jpfr, a b, , propsToMatch, /\/player(\?|$)/"),
            ["jpfr", "a b", "", "propsToMatch", r"/\/player(\?|$)/"],
        )
        self.assertEqual(
            split_arguments("rmnt, script, 'window,\"fetch\"'"),
            ["rmnt", "script", 'window,"fetch"'],
        )

    def test_a_sites_scriptlets_by_site_with_exceptions(self):
        index = ScriptletIndex(
            [
                (
                    [
                        "example.com##+js(set, ads.enabled, false)",
                        "example.com,~www.example.com##+js(aopr, adblock)",
                        "example.*##+js(nostif, /ads?\\.js/, 100)",
                        "example.org#@#+js(nostif, /ads?\\.js/, 100)",
                        "example.net#@#+js()",
                        "##+js(set, everywhere, 1)",
                        "example.com##+js(no-such-scriptlet, a)",
                        "example.com##+js(set-constant.js, other, true)",
                        "example.com##+js(trusted-rpfr, a, b, c)",
                        "||ads.example^",
                    ],
                    False,
                )
            ]
        )
        set_ads = ("set-constant", ("ads.enabled", "false"))
        aopr = ("abort-on-property-read", ("adblock",))
        nostif = ("no-setTimeout-if", ("/ads?\\.js/", "100"))
        other = ("set-constant", ("other", "true"))
        self.assertEqual(index.calls_for("example.com"), [set_ads, aopr, nostif, other])
        self.assertEqual(index.calls_for("www.example.com"), [set_ads, nostif, other])
        self.assertEqual(index.calls_for("example.co.uk"), [nostif])
        self.assertEqual(index.calls_for("example.org"), [])
        self.assertEqual(index.calls_for("example.net"), [])
        self.assertEqual(index.calls_for("other.test"), [])
        # Trusted scriptlets come only from trusted lists.
        trusted = ScriptletIndex([(["example.com##+js(trusted-rpfr, a, b, c)"], True)])
        self.assertEqual(
            trusted.calls_for("example.com"),
            [("trusted-replace-fetch-response", ("a", "b", "c"))],
        )

    def test_scripts_carry_only_what_they_use(self):
        source = scriptlets.script([("set-constant", ("a.b", "false"))])
        self.assertIn("function setConstant(", source)
        self.assertIn("function steedTrap(", source)
        self.assertNotIn("steedXhrFilter", source)
        self.assertIn('setConstant("a.b", "false")', source)
        hostile = scriptlets.script([("set-constant", ('a"); evil(); ("', "1"))])
        self.assertIn(json.dumps('a"); evil(); ("'), hostile)

    def test_every_scriptlet_has_a_known_name(self):
        _, found, names = scriptlets.library()
        self.assertIn("set-constant", found)
        self.assertEqual(scriptlets.canonical("set.js"), "set-constant")
        self.assertEqual(scriptlets.canonical("nostif"), "no-setTimeout-if")
        self.assertIsNone(scriptlets.canonical("no-such-scriptlet"))
        self.assertTrue(found["replace-node-text"][2])  # Trusted only.
        self.assertFalse(found["json-prune"][2])
        for name in names.values():
            self.assertIn(name, found)
        mime, code = adblock_stand_ins.content("nofab.js")
        self.assertIn(b"FuckAdBlock", code)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site(SITE)
        cls.blocking = Blocking()

    @classmethod
    def tearDownClass(cls):
        cls.blocking.close()
        cls.site.close()

    def setUp(self):
        self.blocking.config.update({"adblock_enabled": True, "adblock_exceptions": []})

    def outcome(self):
        blocking = self.blocking
        page = blocking.load(self.site.url("/page"))
        blocking.wait_for(page, DONE)
        return json.loads(blocking.evaluate(page, OUTCOME))

    def test_pages_run_their_sites_scriptlets_before_their_own(self):
        trusted = [rule for rule in RULES if "trusted-" in rule]
        self.blocking.service.engine = FilterEngine(RULES, trusted=trusted)
        found = self.outcome()
        self.assertIs(found["setConstant"], False)
        self.assertEqual(found["nested"], ["undefined", "object"])
        self.assertEqual(found["aopr"], "stopped")
        self.assertEqual(found["aopw"], "stopped")
        self.assertEqual(found["acs"], "started")
        self.assertEqual(found["acsOther"], "finished")
        self.assertEqual(found["pruned"], {"content": "x"})
        self.assertNotIn("timer", found)
        self.assertEqual(found["otherTimer"], "ran")
        self.assertEqual(found.get("boosted"), "ran")
        self.assertNotIn("listener", found)
        self.assertTrue(found["popup"])
        self.assertNotIn("evaled", found)
        self.assertFalse(found["pwned"])
        self.assertEqual(found["bab"], "clean")
        self.assertEqual(found["fetched"], {"videoDetails": {"id": "v"}})
        self.assertEqual(found["xhr"], {"videoDetails": {"id": "v"}})
        self.assertEqual(found["beacon"], "answered:")
        self.assertEqual(found["prevented"], [200, ""])
        self.assertEqual(found["replaced"], "an article here")
        # YouTube's: the player's request says what uBlock Origin's lists
        # ask, and the ad slots are gone from what to watch next.
        client = found["request"]["context"]["client"]
        self.assertEqual(client["clientScreen"], "CHANNEL")
        self.assertEqual(
            found["request"]["playbackContext"]["contentPlaybackContext"]["referer"],
            "https://127.0.0.1/watch#reloadxhr",
        )
        self.assertEqual(
            found["otherRequest"], {"context": {"client": {"clientName": "WEB"}}}
        )
        self.assertEqual(
            found["watch"],
            [
                {
                    "contents": {
                        "itemSectionRenderer": {
                            "contents": [{"videoRenderer": {"id": "v"}}]
                        }
                    }
                }
            ],
        )
        self.assertNotIn("rmnt", found)
        # Not in a script that has what the rule excludes (YouTube's rule
        # names MutationObserver).
        self.assertEqual(
            (found["excluded"], found["included"]), ("original", "replaced")
        )
        self.assertFalse(found["ra"])
        self.assertEqual(found["rc"], "keep")
        self.assertIn("consent=accepted", found["cookie"])
        # A frame from another site runs its own site's, not the page's.
        self.assertEqual(found["frame"], {"frameFlag": False, "adsEnabled": "unset"})

    def test_trusted_scriptlets_only_from_trusted_lists(self):
        self.blocking.service.engine = FilterEngine(RULES)
        found = self.outcome()
        self.assertEqual(found["replaced"], "an advert here")
        self.assertNotIn("clientScreen", found["request"]["context"]["client"])
        self.assertEqual(
            found["request"]["playbackContext"]["contentPlaybackContext"]["referer"],
            "https://127.0.0.1/watch",
        )
        # Taking out needs no trust.
        self.assertEqual(
            len(found["watch"][0]["contents"]["itemSectionRenderer"]["contents"]), 1
        )
        self.assertIs(found["setConstant"], False)

    def test_edit_queries_read_as_ublock_origin_reads_them(self):
        """uBlock Origin's JSONPath: its older form (no "v2:", as YouTube's
        rules use it) filters the nodes reached so far; "v2:" reads as RFC
        9535. Without trust, queries only take out."""
        helpers = scriptlets.library()[0]
        code = helpers["steedNative"] + "\n" + helpers["steedJsonPath"]
        page = self.blocking.load(self.site.url("/frame"))
        cases = [
            # (query, object, trusted, what it becomes, changed)
            (
                "..ads",
                {"a": {"ads": 1, "b": 2}, "ads": [1]},
                False,
                {"a": {"b": 2}},
                True,
            ),
            (
                "..contents.*[?.ad]",
                {"contents": [{"ad": 1}, {"v": 1}, {"ad": 2}]},
                False,
                {"contents": [{"v": 1}]},
                True,
            ),
            (
                '[?.a][?.b.c*="x"].b+={"d":1}',
                {"a": 1, "b": {"c": "axe"}},
                True,
                {"a": 1, "b": {"c": "axe", "d": 1}},
                True,
            ),
            (
                '[?.a][?.b.c*="y"].b+={"d":1}',
                {"a": 1, "b": {"c": "axe"}},
                True,
                {"a": 1, "b": {"c": "axe"}},
                False,
            ),
            ('[?.a]+={"d":1}', {"a": 1}, False, {"a": 1}, False),
            ("[?!.a].b", {"b": 1}, False, {}, True),
            (
                '..node[?.*.kind=="Ad"]',
                {
                    "x": [
                        {"node": {"i": {"kind": "Ad"}}},
                        {"node": {"i": {"kind": "Post"}}},
                    ]
                },
                False,
                {"x": [{}, {"node": {"i": {"kind": "Post"}}}]},
                True,
            ),
            (
                "v2:$..book[?@.price>10]",
                {"book": [{"price": 5}, {"price": 20}]},
                False,
                {"book": [{"price": 5}]},
                True,
            ),
            (
                "v2:$..book[?@.price>10].price=0",
                {"book": [{"price": 5}, {"price": 20}]},
                True,
                {"book": [{"price": 5}, {"price": 0}]},
                True,
            ),
            (
                "v2:$.bike{0};$.book[-1]",
                {"bike": 1, "book": [1, 2]},
                False,
                {"bike": 1, "book": [1, 2]},
                False,
            ),
            (
                "v2:$.bike;$.book[-1]",
                {"bike": 1, "book": [1, 2]},
                False,
                {"bike": 1, "book": [1]},
                True,
            ),
            ("v2:$['a b',\"c\"]", {"a b": 1, "c": 2, "d": 3}, False, {"d": 3}, True),
            (
                "v2:$../^ad/",
                {"adA": 1, "b": {"adB": 2, "c": 3}},
                False,
                {"b": {"c": 3}},
                True,
            ),
            (
                '.ua=repl({"regex":"/; (channel|oaeb)\\b/","replacement":""})',
                {"ua": "X (Linux; channel; oaeb)"},
                True,
                {"ua": "X (Linux; oaeb)"},
                True,
            ),
            (
                '.ua=repl({"pattern":"a","replacement":"o"})',
                {"ua": "banana"},
                True,
                {"ua": "bonono"},
                True,
            ),
            ("[?.a", {"a": 1}, False, {"a": 1}, False),
            ('v2:$.a=call(["x"])', {"a": 1}, True, {"a": 1}, False),
        ]
        script = (
            "(() => {\n"
            + code
            + "\nreturn JSON.stringify("
            + json.dumps([[q, o, t] for q, o, t, _, _ in cases])
            + ".map(([q, o, t]) => { const changed = steedJsonPath(q, t)(o);"
            " return [o, changed]; })); })()"
        )
        found = json.loads(self.blocking.evaluate(page, script))
        for (query, _, _, wanted, changed), (got, did) in zip(
            cases, found, strict=True
        ):
            self.assertEqual((got, did), (wanted, changed), query)

    def test_sites_left_alone_and_blocking_off_run_none(self):
        self.blocking.service.engine = FilterEngine(RULES)
        self.assertIs(self.outcome()["setConstant"], False)
        self.blocking.config.set("adblock_exceptions", ["127.0.0.1"])
        found = self.outcome()
        self.assertIs(found["setConstant"], True)
        self.assertEqual(found["aopr"], "ran")
        self.assertEqual(found["pruned"], {"ads": [1], "content": "x"})
        # Nor in frames of its pages from other sites.
        self.assertEqual(found["frame"]["frameFlag"], True)
        self.blocking.config.update(
            {"adblock_exceptions": [], "adblock_enabled": False}
        )
        found = self.outcome()
        self.assertIs(found["setConstant"], True)
        self.assertEqual(found["frame"]["frameFlag"], True)


if __name__ == "__main__":
    unittest.main()
