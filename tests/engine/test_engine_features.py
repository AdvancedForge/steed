"""steed:features and the warning when pip replaces the codec build."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import build_codecs
from browser.engine import engine_features
from browser.window.browser_window import BrowserWindow


def by_name(features):
    return {feature["name"]: feature for feature in features}


class FeatureResultTests(unittest.TestCase):
    def test_answers_pair_with_features_and_bad_answers_count_as_missing(self):
        answers = "[" + ",".join(["true"] * len(engine_features.FEATURES)) + "]"
        features = engine_features.results(answers)
        self.assertTrue(all(f["supported"] and not f["reason"] for f in features))
        for raw in (None, "not json", "[true]", '{"a": 1}'):
            features = engine_features.results(raw)
            self.assertEqual(len(features), len(engine_features.FEATURES))
            self.assertFalse(any(f["supported"] for f in features))
        reasons = by_name(engine_features.results(None))
        self.assertIn("browser.build_codecs", reasons["H.264 video"]["reason"])
        self.assertIn("upgrade brings", reasons["Temporal (dates and times)"]["reason"])
        self.assertIn("will not add", reasons["WebUSB"]["reason"])


class FeaturePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def test_page_tests_features_in_a_web_page_and_checks_again(self):
        tab = self.window._new_tab(url="steed:features", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready and page.features is not None)
        features = by_name(page.features)
        self.assertEqual(len(features), len(engine_features.FEATURES))
        # Present in every Qt WebEngine Steed supports.
        for name in ("VP9 video", "Opus audio", "Popover", "Security keys (WebAuthn)"):
            self.assertTrue(features[name]["supported"], name)
        built = build_codecs.using_build(build_codecs.wheel_dir(), thorough=False)
        self.assertEqual(features["H.264 video"]["supported"], built)
        self.assertFalse(features["WebUSB"]["supported"])
        summary = engine_features.engine_summary()
        self.assertEqual(summary["codecs"], "built" if built else "pypi")
        self.assertRegex(summary["chromium"], r"^\d+\.")
        page.command({"context": page.context, "sequence": 1, "action": "check"})
        self.assertIsNotNone(page.probe)
        self.wait(lambda: page.probe is None)
        self.assertEqual(len(page.features), len(engine_features.FEATURES))

    def test_a_check_deletes_no_engine_profile_and_answers_as_a_fresh_one(self):
        # Each check made a private profile and deleted it once answered:
        # deleting one runs the engine's ready work everywhere, a freeze
        # while a page elsewhere is busy. It asks a page in the profile
        # Steed's own pages share instead, its settings the engine's
        # defaults: the answers are those of a fresh private profile.
        from PyQt6 import sip

        from browser import webengine

        webengine.interface_profile()
        made, private_profile = [], webengine.private_profile

        def counted(*args, **kwargs):
            made.append(private_profile(*args, **kwargs))
            return made[-1]

        answers = []
        with patch.object(webengine, "private_profile", counted):
            probe = engine_features.FeatureProbe()
            probe.finished.connect(answers.append)
            probe.start()
            self.wait(lambda: answers)
        self.assertEqual(made, [])
        self.assertIs(probe.page, None)

        fresh = webengine.private_profile()
        page = webengine.Page(fresh)
        loaded, raw = [], []
        page.loadFinished.connect(loaded.append)
        page.setHtml("<!doctype html><title>probe</title>", engine_features.PROBE_URL)
        self.wait(lambda: loaded)
        webengine.run_script(
            page, engine_features.probe_script(), raw.append, world=webengine.PAGE_WORLD
        )
        self.wait(lambda: raw)
        sip.delete(page)
        webengine.delete_profile(fresh)
        self.assertTrue(any(f["supported"] for f in answers[0]))
        self.assertEqual(answers[0], engine_features.results(raw[0]))

    def test_a_check_closed_midway_leaves_no_page_without_its_profile(self):
        # Its own profile was made before its page, so closing steed:features
        # mid-check deleted the profile first: "Release of profile requested
        # but WebEnginePage still not deleted. Expect troubles !"
        from PyQt6 import sip
        from PyQt6.QtCore import QObject, qInstallMessageHandler

        said = []
        before = qInstallMessageHandler(lambda _kind, _where, text: said.append(text))
        try:
            owner = QObject()
            engine_features.FeatureProbe(owner).start()
            sip.delete(owner)
            end = time.monotonic() + 0.5
            while time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.01)
        finally:
            qInstallMessageHandler(before)
        self.assertEqual([text for text in said if "still not deleted" in text], [])

    def test_warning_only_after_pip_replaced_the_build_until_ignored(self):
        with patch.object(build_codecs, "replaced_by_pip", return_value=False):
            self.window._warn_codecs_replaced()
        self.assertIsNone(getattr(self.window, "codec_warning", None))
        with patch.object(build_codecs, "replaced_by_pip", return_value=True):
            self.window._warn_codecs_replaced()
            box = self.window.codec_warning
            self.assertIn("-m browser.build_codecs install", box.text())
            before = len(self.window.tabs)
            next(b for b in box.buttons() if b.text() == "Open steed:features").click()
            self.wait(lambda: len(self.window.tabs) == before + 1)
            self.window.codec_warning = None
            self.window._warn_codecs_replaced()
            box = self.window.codec_warning
            next(b for b in box.buttons() if "Don't remind" in b.text()).click()
            self.assertEqual(
                self.window.config.get("codec_warning_ignored"),
                build_codecs.qt_version(),
            )
            self.window.codec_warning = None
            self.window._warn_codecs_replaced()
        self.assertIsNone(self.window.codec_warning)


if __name__ == "__main__":
    unittest.main()
