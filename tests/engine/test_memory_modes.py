"""Memory modes: presets, per-setting changes, tab lifecycle and steed:memory."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtWebEngineCore import QWebEnginePage
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.engine import memory_modes, memory_trim
from browser.profiles import cookie_snapshot
from browser.surfaces.interface_mode import native, set_native
from browser.window.browser_window import BrowserWindow

State = QWebEnginePage.LifecycleState


class MemoryModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home_patch = patch(
            "pathlib.Path.home", return_value=Path(self.directory.name)
        )
        self.home_patch.start()
        self.window = BrowserWindow()
        self.window.resize(1000, 700)
        self.window.show()
        self.config = self.window.config
        self.settle()

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        memory_modes.apply_mode(self.config, "balanced")
        memory_modes.apply_process_policies(self.config)
        set_native(False)
        self.home_patch.stop()

    def settle(self, seconds=0.3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def changed(self):
        self.window.profile_manager.registry.settings_changed.emit()
        self.settle(0.1)

    def test_modes_are_presets_and_single_edits_become_custom(self):
        self.assertEqual(memory_modes.mode(self.config), "balanced")
        for name in memory_modes.MODES:
            memory_modes.apply_mode(self.config, name)
            self.assertEqual(memory_modes.mode(self.config), name)
            chosen = memory_modes.preset(name)
            current = memory_modes.values(self.config)
            self.assertEqual({key: current[key] for key in chosen}, chosen)
            # The interface is a look, not a mode: no mode changes it.
            self.assertNotIn("native_interface", chosen)
            self.assertFalse(current["native_interface"])
        memory_modes.set_value(self.config, "tab_freeze_minutes", 10)
        self.assertEqual(memory_modes.mode(self.config), "custom")
        for key, value in (
            ("tab_freeze_minutes", 3),
            ("tab_freeze_minutes", True),
            ("native_interface", 1),
            ("unknown", 0),
        ):
            with self.assertRaises(ValueError):
                memory_modes.set_value(self.config, key, value)
        with self.assertRaises(ValueError):
            memory_modes.apply_mode(self.config, "turbo")
        # A corrupted stored value falls back to the default.
        self.config.set("cookie_idle_seconds", "lots")
        self.assertEqual(memory_modes.values(self.config)["cookie_idle_seconds"], 30)

    def test_modes_set_process_policies(self):
        memory_modes.apply_mode(self.config, "saver")
        self.changed()
        self.assertEqual(
            (cookie_snapshot.IDLE_MS, cookie_snapshot.WAKE_INTERVAL_MS), (5000, 20000)
        )
        self.assertTrue(memory_trim.ENABLED)
        self.assertFalse(native())
        # Chosen by itself, it stays whatever mode comes next, and the mode
        # still counts as that mode.
        memory_modes.set_value(self.config, "native_interface", True)
        self.changed()
        self.assertTrue(native())
        self.assertEqual(memory_modes.mode(self.config), "saver")
        memory_modes.apply_mode(self.config, "performance")
        self.changed()
        self.assertEqual(
            (cookie_snapshot.IDLE_MS, cookie_snapshot.WAKE_INTERVAL_MS), (0, 0)
        )
        self.assertFalse(memory_trim.ENABLED)
        self.assertTrue(native())
        memory_modes.set_value(self.config, "native_interface", False)
        self.changed()
        self.assertFalse(native())
        # Performance preloads the palette and keeps it.
        self.wait(lambda: self.window._palette is not None)
        self.assertEqual(self.window._palette.keep_ms, -1000)
        snapshots = self.window.profile_manager.registry.snapshots.values()
        self.wait(lambda: all(not s.sleeping for s in snapshots))
        self.assertTrue(all(not s.idle.isActive() for s in snapshots))

    def test_simpler_tabs_left_on_by_the_old_memory_saver_go_back_once(self):
        from browser.config import Config

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("pathlib.Path.home", return_value=Path(directory)),
        ):
            # What Memory saver stored when it switched the interface too.
            config = Config()
            config.update({**memory_modes.preset("saver"), "native_interface": True})
            memory_modes.apply_process_policies(config)
            self.assertFalse(config.get("native_interface"))
            self.assertFalse(native())
            self.assertEqual(memory_modes.mode(config), "saver")
            # Chosen by you afterwards, it stays at the next start.
            memory_modes.set_value(config, "native_interface", True)
            memory_modes.apply_process_policies(Config())
            self.assertTrue(Config().get("native_interface"))
            self.assertTrue(native())
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("pathlib.Path.home", return_value=Path(directory)),
        ):
            # Chosen by you with another mode, it was never Memory saver's.
            config = Config()
            config.update({**memory_modes.preset("balanced"), "native_interface": True})
            memory_modes.apply_process_policies(config)
            self.assertTrue(config.get("native_interface"))

    def test_background_tabs_freeze_then_unload_and_come_back(self):
        memory_modes.set_value(self.config, "tab_freeze_minutes", 2)
        memory_modes.set_value(self.config, "tab_discard_minutes", 15)
        self.changed()
        background = self.window._new_tab(url="about:blank#background", return_tab=True)
        self.wait(lambda: background.url().toString() == "about:blank#background")
        self.window._switch_tab(0)
        page = background.page()
        # Qt recommends one step at a time once the page is hidden.
        self.wait(lambda: page.recommendedState() != State.Active)
        background.last_active = time.monotonic() - 3 * 60
        self.window._apply_tab_lifecycle()
        self.assertEqual(page.lifecycleState(), State.Frozen)
        background.last_active = time.monotonic() - 20 * 60
        self.wait(lambda: page.recommendedState() == State.Discarded)
        self.window._apply_tab_lifecycle()
        self.assertEqual(page.lifecycleState(), State.Discarded)
        # The current tab is never touched.
        self.assertEqual(self.window.tabs[0].page().lifecycleState(), State.Active)
        self.window._switch_tab(self.window.tabs.index(background))
        self.assertEqual(page.lifecycleState(), State.Active)
        self.wait(lambda: background.url().toString() == "about:blank#background")

    def test_an_unloaded_tab_shows_its_last_picture_while_it_reloads(self):
        from PyQt6.QtGui import QColor

        green = self.window._new_tab(url="about:blank", return_tab=True)
        green.setUrl(
            QUrl("data:text/html,<title>Green</title><body style='background:green'>")
        )
        self.wait(lambda: green.title() == "Green" and not green.is_loading)
        self.settle(0.5)  # Drawn.
        self.window._switch_tab(0)
        self.assertTrue(green.last_frame)  # The page as it was left.
        self.wait(lambda: green.page().recommendedState() != State.Active)
        green.page().setLifecycleState(State.Frozen)
        self.wait(lambda: green.page().recommendedState() == State.Discarded)
        green.page().setLifecycleState(State.Discarded)
        self.window._switch_tab(self.window.tabs.index(green))
        # Not a blank page: the picture, with a quiet note, until it loads.
        cover = green.wake_cover
        self.assertIsNotNone(cover)
        self.assertTrue(cover.isVisible())
        self.assertEqual(cover.note.text(), "Reloading…")
        shown = cover.grab().toImage()
        middle = QColor(shown.pixel(shown.width() // 2, shown.height() // 2))
        self.assertGreater(middle.green(), 120)
        self.assertLess(middle.red(), 60)
        self.wait(lambda: green.wake_cover is None)
        self.assertEqual(green.title(), "Green")

    def test_low_memory_keeps_the_tabs_you_just_used_loaded(self):
        # Balanced (as Welcome's "Balanced" sets it): when memory runs low,
        # a tab left a minute ago is not reloaded when you go back to it.
        memory_modes.apply_mode(self.config, "balanced")
        self.changed()
        recent = self.window._new_tab(url="about:blank#recent", return_tab=True)
        old = self.window._new_tab(url="about:blank#old", return_tab=True)
        self.wait(lambda: old.url().toString() == "about:blank#old")
        self.window._switch_tab(0)
        for tab in (recent, old):
            self.wait(lambda tab=tab: tab.page().recommendedState() != State.Active)
        recent.last_active = time.monotonic() - 60
        old.last_active = time.monotonic() - 20 * 60
        low = memory_modes.monitor()
        previous = low.low
        self.addCleanup(setattr, low, "low", previous)
        low.low = True
        self.window._memory_pressure_changed(True)
        self.wait(lambda: old.page().lifecycleState() == State.Discarded)
        self.assertNotEqual(recent.page().lifecycleState(), State.Discarded)
        # Free memory now still unloads it when you ask.
        memory_modes.free_now([self.window])
        self.wait(lambda: recent.page().lifecycleState() == State.Discarded)

    def test_never_settings_leave_background_tabs_running(self):
        memory_modes.apply_mode(self.config, "performance")
        self.changed()
        background = self.window._new_tab(url="about:blank#kept", return_tab=True)
        self.window._switch_tab(0)
        background.last_active = time.monotonic() - 10 * 3600
        self.window._apply_tab_lifecycle()
        self.assertEqual(background.page().lifecycleState(), State.Active)
        self.assertFalse(self.window._lifecycle_timer.isActive())

    def test_wake_interval_delays_automatic_wakes_but_not_the_viewer(self):
        memory_modes.set_value(self.config, "cookie_wake_interval_seconds", 20)
        self.changed()
        name = self.window.profile_manager.current_profile_name
        snapshot = self.window.profile_manager.registry.snapshots[name]
        self.wait(lambda: snapshot.ready)
        snapshot.idle.setInterval(100)
        snapshot.refresh()
        self.wait(lambda: snapshot.sleeping)
        cookie = QNetworkCookie(b"throttled", b"1")
        cookie.setDomain(".throttle.example")
        cookie.setPath("/")
        self.window.cookie_manager.cookie_store.setCookie(
            cookie, QUrl("http://throttle.example")
        )
        self.settle(1)
        self.assertTrue(snapshot.sleeping)
        self.assertTrue(snapshot.deferred.isActive())
        # The cookie viewer asks explicitly and is never delayed.
        snapshot.idle.setInterval(60000)
        self.window.cookie_manager.load_all_cookies()
        self.wait(lambda: not snapshot.sleeping and snapshot.ready)
        self.assertFalse(snapshot.deferred.isActive())

    def test_free_memory_now_rests_sign_in_sharing_idle_or_busy(self):
        # Free memory now passed over a sign-in sharing helper in the middle
        # of a cookie check: nothing rested, and it said only "Unloading 1
        # background tab…" (round 19, on a fast machine). Idle, the helper
        # rests at once; busy, as soon as its check ends; either way Free
        # memory now counts it.
        name = self.window.profile_manager.current_profile_name
        snapshot = self.window.profile_manager.registry.snapshots[name]
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def free():
            page.command(
                {
                    "context": page.context,
                    "sequence": page.sequence + 1,
                    "action": "free",
                }
            )
            return page.notice

        # Idle: its check done.
        self.wait(lambda: snapshot.ready and not snapshot.pending)
        said = free()
        self.assertTrue(snapshot.sleeping)
        self.assertIn("sign-in sharing in 1 profile", said)
        # Busy: woken, and a check under way as Free memory now runs.
        snapshot.refresh()
        self.wait(lambda: snapshot.ready and not snapshot.pending)
        snapshot.refresh()
        self.assertTrue(snapshot.pending)
        said = free()
        self.assertIn("sign-in sharing in 1 profile", said)
        self.assertFalse(snapshot.sleeping)  # Not in the middle of its check.
        self.wait(lambda: snapshot.sleeping)  # Its check ended: it rests.
        self.assertFalse(snapshot.pending)
        # And it stays rested until something needs it.
        self.settle(1)
        self.assertTrue(snapshot.sleeping)

    def test_memory_page_switches_modes_reports_usage_and_frees(self):
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def send(action, **extra):
            page.command(
                {
                    "context": page.context,
                    "sequence": page.sequence + 1,
                    "action": action,
                    **extra,
                }
            )

        def schedule():
            said = []
            page.surface.page.runJavaScript(
                "document.getElementById('schedule').textContent", said.append
            )
            self.wait(lambda: said)
            return said[0]

        # Beside the figures, when background tabs freeze and unload, so
        # "0 frozen and 0 unloaded" a minute after opening tabs reads as
        # not yet, not as not working.
        for mode, said in (
            (
                "balanced",
                "Balanced: tabs you leave in the background unload after 4 hours.",
            ),
            ("performance", "Performance: background tabs stay loaded."),
            (
                "saver",
                "Memory saver: tabs you leave in the background freeze after 2 "
                "minutes and unload after 15 minutes. To keep one tab running, "
                "right-click it and choose Keep this tab loaded.",
            ),
        ):
            send("mode", mode=mode)
            self.wait(lambda said=said: schedule() == said)
        self.assertEqual(memory_modes.mode(self.config), "saver")
        self.assertEqual(self.window._memory["tab_discard_minutes"], 15)
        send("set", key="tab_discard_minutes", value=60)
        self.assertEqual(memory_modes.mode(self.config), "custom")
        send("set", key="tab_discard_minutes", value=7)
        self.assertIn("listed", page.error)
        send("free")
        self.assertIn("sign-in sharing", page.notice)
        self.assertNotIn("(s)", page.notice)
        # The figures read as words, not "0 of 2 awake" or "3 / 0 / 0".
        shown = []

        def figures():
            page.surface.page.runJavaScript(
                "document.getElementById('usage').innerText", shown.append
            )
            return bool(shown and shown[-1] and "MB" in shown[-1])

        self.wait(figures)
        text = shown[-1]
        # Every tab, and how many are running (frozen and unloaded ones are
        # named when there are some: test_the_tab_counts_add_up_and_read_plainly).
        self.assertRegex(text, r"\d+ tabs?\n")
        self.assertIn("running", text)
        # A new install shares no sign-ins, and the card says so (what it
        # shares, in words: test_sign_in_sharing_is_said_in_plain_words).
        self.assertIn("sign-ins in your other profiles", text)
        self.assertNotIn("Copying Global's sign-ins", text)
        # The sign-in sharing settings say what they are for in plain words,
        # not how the web engine works inside ("Why cookie helpers: the web
        # engine can't list…" read as internals to a power user).
        options = []
        page.surface.page.runJavaScript(
            "document.getElementById('options').textContent", options.append
        )
        self.wait(lambda: options)
        self.assertIn("Sharing your Global profile's sign-ins", options[0])
        for inside in ("ookie helper", "web engine"):
            self.assertNotIn(inside, options[0] + text)
        for jargon in ("awake", "inspector", " / "):
            self.assertNotIn(jargon, text)
        # Opened from the tabs figure: what frozen and unloaded mean.
        states = []
        page.surface.page.runJavaScript(
            "document.querySelector('[data-key=tabs] p').textContent", states.append
        )
        self.wait(lambda: states)
        self.assertIn("Frozen", states[0])
        self.assertIn("still in memory", states[0])
        self.assertIn("Unloaded", states[0])
        self.assertIn("loads again when you select it", states[0])
        usage = memory_modes.usage([self.window])
        self.assertTrue(usage["available"])
        self.assertGreater(usage["total_mb"], 0)
        self.assertIn("renderer", usage["processes"])
        # Stale or forged requests are ignored.
        before = memory_modes.values(self.config)
        page.command(
            {"context": "forged", "sequence": 99, "action": "mode", "mode": "balanced"}
        )
        self.assertEqual(memory_modes.values(self.config), before)

    def test_the_tab_counts_add_up_and_read_plainly(self):
        # "11 tabs running" above "10 frozen · 1 unloaded" read as if frozen
        # tabs were running too (power, round 11): every tab once, the parts
        # side by side, and they add up to the figure.
        real = memory_modes.usage

        def counted(windows):
            found = real(windows)
            found["tabs"] = {"active": 11, "frozen": 10, "unloaded": 1}
            return found

        with patch.object(memory_modes, "usage", counted):
            tab = self.window._new_tab(url="steed:memory", return_tab=True)
            page = tab.workspace_controller
            self.wait(lambda: page.surface.ready)

            def figure():
                page.publish()
                out = []
                page.surface.page.runJavaScript(
                    "(document.querySelector('[data-key=tabs] summary') || {})"
                    ".innerText || ''",
                    out.append,
                )
                self.wait(lambda: out)
                return " ".join(out[0].split())

            self.wait(lambda: "tabs" in figure())
            self.assertEqual(figure(), "22 tabs 11 running · 10 frozen · 1 unloaded")
            # All of them running: said so, with no "0 frozen · 0 unloaded".
            found = {"active": 3, "frozen": 0, "unloaded": 0}

            def running(windows):
                result = real(windows)
                result["tabs"] = found
                return result

            with patch.object(memory_modes, "usage", running):
                self.wait(lambda: figure() == "3 tabs all running")
            found.update(active=1, frozen=0, unloaded=1)
            with patch.object(memory_modes, "usage", running):
                self.wait(lambda: figure() == "2 tabs 1 running · 1 unloaded")

    def test_sign_in_sharing_is_said_in_plain_words(self):
        # "Sign-in sharing" read as jargon, and "Global" puzzled people
        # (power and everyday, round 11): one plain line says what it is, and
        # Global says which profile it is when you point at it.
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def js(script):
            out = []
            page.surface.page.runJavaScript(script, out.append)
            self.wait(lambda: out)
            return out[0]

        tip = "Global is the profile Steed comes with."
        self.wait(lambda: "sign-ins" in (js("document.body.innerText") or ""))
        options = js("document.getElementById('options').innerText")
        self.assertIn(
            "Sign-in sharing uses your Global profile's sign-ins in your other "
            "profiles.",
            options,
        )
        # Said once, above its three settings.
        self.assertLess(
            options.index("profile's sign-ins in your other profiles."),
            options.index("Sign-in sharing rests after"),
        )
        self.assertEqual(js("document.querySelector('#options .term').title"), tip)
        # The figure says what it shares, not only its name.
        card = js("document.querySelector('[data-key=sharing] summary').innerText")
        self.assertIn(
            "Global's sign-ins in your other profiles", " ".join(card.split())
        )
        self.assertEqual(
            js("document.querySelector('[data-key=sharing] summary .term').title"), tip
        )

    def test_memory_page_says_when_sign_in_sharing_is_off(self):
        # Sharing off and only the Global profile: its helper reads cookies
        # for the cookie list, and the card said "Copying Global's sign-ins
        # to your other profiles" (round 8, power).
        self.config.set("global_cookie_sharing_mode", "off")
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def card():
            page.publish()
            out = []
            # Its details too, which open on click.
            page.surface.page.runJavaScript(
                "document.getElementById('usage').textContent", out.append
            )
            self.wait(lambda: out)
            return out[0] or ""

        self.wait(lambda: "sign-ins in your other profiles" in card())
        text = card()
        self.assertIn("Off", text)
        self.assertIn("Each profile keeps its own sign-ins: nothing is copied", text)
        self.assertNotIn("Copying", text)
        # Sharing on, with no other profile to share with: says so.
        self.config.set("global_cookie_sharing_mode", "on_switch")
        self.wait(lambda: "no other profile" in card())
        # With another profile it copies Global's sign-ins, never passwords.
        self.window.profile_manager.create_profile("work")
        self.wait(lambda: "Copying Global's sign-ins" in card())
        self.assertIn("cookies, not passwords", card())

    def test_memory_page_says_one_short_line_each_and_more_on_click(self):
        # Paragraphs under every figure and setting were too much to read
        # (round 8, power and everyday): one short line, the rest on click.
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def run(script):
            out = []
            page.surface.page.runJavaScript(script, out.append)
            self.wait(lambda: out)
            return out[0]

        self.wait(lambda: run("document.querySelectorAll('#usage .stat').length") > 3)
        lines = run(
            "[...document.querySelectorAll('#usage .stat')].map("
            "s => (s.querySelector('summary') || s).innerText.replace(/\\n/g, ' '))"
        )
        for line in lines:
            self.assertLessEqual(len(line), 45, line)
        # What a figure counts opens on click, and stays open through the
        # page's refreshes.
        self.assertNotIn("keeps its own sign-ins", run("document.body.innerText"))
        run("document.querySelector('[data-key=sharing] summary').click()")
        page.publish()
        self.wait(lambda: "keeps its own sign-ins" in run("document.body.innerText"))
        # A setting is its name and its choice; what it does opens on click.
        options = run("document.getElementById('options').innerText")
        self.assertIn("Freeze background tabs", options)
        self.assertNotIn("saving CPU and battery", options)
        run("document.querySelector('#label-tab_freeze_minutes').click()")
        self.wait(
            lambda: (
                "saving CPU and battery"
                in run("document.getElementById('options').innerText")
            )
        )
        # Free memory now's paragraph too.
        self.assertNotIn(
            "frees a closed command palette", run("document.body.innerText")
        )

    def test_memory_saver_says_its_timings_and_keeping_a_tab_is_at_hand(self):
        # "Tabs freeze after 2 minutes and unload after 15, and onboarding
        # didn't make that clear"; "never freeze this tab" wasn't next to the
        # tab (round 8, power).
        from PyQt6.QtCore import QPoint

        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        buttons = []
        page.surface.page.runJavaScript(
            "[...document.querySelectorAll('#modes button')].map(b => b.innerText)",
            buttons.append,
        )
        self.wait(lambda: buttons)
        said = " | ".join(buttons[0]).replace("\n", " ")
        self.assertIn("Memory saver Freeze after 2 min, unload after 15 min", said)
        self.assertIn("Balanced Unload after 4 hours", said)
        self.assertIn("Performance Tabs stay loaded", said)

        def tab_menu():
            with patch.object(self.window, "_show_html_menu") as shown:
                self.window._show_tab_menu(0, QPoint(10, 10))
            menu = shown.call_args.args[0]
            more = next(a.menu() for a in menu.actions() if a.text() == "More")
            return [a.text() for a in menu.actions()], [
                a.text() for a in more.actions()
            ]

        # Balanced unloads after hours: one level down, under More.
        memory_modes.apply_mode(self.config, "balanced")
        self.changed()
        top, more = tab_menu()
        self.assertNotIn("Keep this tab loaded", top)
        self.assertIn("Keep this tab loaded", more)
        # Memory saver freezes within minutes: on the tab's own menu.
        memory_modes.apply_mode(self.config, "saver")
        self.changed()
        top, more = tab_menu()
        self.assertIn("Keep this tab loaded", top)
        self.assertNotIn("Keep this tab loaded", more)
        self.assertEqual(memory_modes.short_schedule(self.window._memory)[:6], "Freeze")

    def test_shift_escape_opens_the_memory_page(self):
        # Chrome's task manager key, from the page or the address bar.
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        blank = self.window._new_tab(url="about:blank", return_tab=True)

        def shown():
            current = self.window.tabs[self.window.current_tab_index]
            return getattr(current, "workspace_name", None) == "memory"

        for target in (blank.focusProxy, lambda: self.window.address_bar.address_input):
            self.window._switch_tab(self.window.tabs.index(blank))
            self.assertFalse(shown())
            widget = target()
            widget.setFocus()
            self.settle()
            QTest.keyClick(widget, Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier)
            self.wait(shown)

    def test_free_memory_nows_message_goes_and_steeds_note_leaves_it_be(self):
        # Its result ("Unloaded 22 background tabs: …") stayed up for over 40
        # s, and Steed's own note ("Local agent access enabled…") landed on
        # it, covering its words (round 18's walk): it goes after a while (or
        # at the next action), and over Steed's pages, whose own messages sit
        # at their foot, Steed's note shows at the top.
        from PyQt6.QtCore import QPoint, QRect

        from browser.engine import memory_page

        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def js(source):
            out = []
            page.surface.page.runJavaScript(source, out.append)
            self.wait(lambda: out)
            return out[0]

        freed = {"unloaded": 22, "inspectors": 0}
        with (
            patch.object(memory_modes, "free_now", return_value=freed),
            patch.object(memory_modes, "usage", return_value={"total_mb": 500}),
            patch("browser.engine.memory_page.QTimer.singleShot"),
            patch.object(memory_page, "NOTICE_MS", 1500, create=True),
        ):
            page.command(
                {
                    "context": page.context,
                    "sequence": page.sequence + 1,
                    "action": "free",
                }
            )
            page._freed(800, freed)
        self.assertIn("Unloaded 22 background tabs", page.notice)
        self.wait(lambda: js("!document.getElementById('notice').hidden"))
        self.wait(lambda: js("!document.getAnimations().length"))  # Come in.
        # Steed's note, meanwhile: not over the page's message.
        self.window.status_bar.showMessage(
            "Local agent access enabled; tasks still require approval.", 5000
        )
        note = self.window.status_overlay.label
        self.assertTrue(note.isVisible())
        box = js(
            "(r => [r.left, r.top, r.width, r.height])"
            "(document.getElementById('notice').getBoundingClientRect())"
        )
        at = page.surface.view.mapTo(self.window, QPoint(0, 0))
        message = QRect(
            at.x() + round(box[0]), at.y() + round(box[1]), round(box[2]), round(box[3])
        )
        self.assertFalse(
            note.geometry().intersects(message), (note.geometry(), message)
        )
        # And the page's message goes after a while.
        self.wait(lambda: page.notice == "")
        self.wait(lambda: js("document.getElementById('notice').hidden"))

    def test_free_memory_now_says_only_what_it_did_in_words_that_count(self):
        # "Unloading 14 background tabs and resting sign-in sharing in 0
        # profiles…" (round 18's walk): a part that is none is left out, one
        # is one, and the words are Steed's to translate.
        from browser import i18n

        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def free(unloaded, inspectors):
            freed = {"unloaded": unloaded, "inspectors": inspectors}
            with (
                patch.object(memory_modes, "free_now", return_value=freed),
                patch.object(memory_modes, "usage", return_value={"total_mb": 500}),
                patch("browser.engine.memory_page.QTimer.singleShot"),
            ):
                page.command(
                    {
                        "context": page.context,
                        "sequence": page.sequence + 1,
                        "action": "free",
                    }
                )
                said = page.notice
                page._freed(800, freed)
            return said, page.notice

        said, done = free(14, 0)
        self.assertEqual(said, "Unloading 14 background tabs…")
        self.assertTrue(done.startswith("Unloaded 14 background tabs: "), done)
        self.assertNotIn("profile", said + done)
        said, done = free(1, 1)
        self.assertEqual(
            said, "Unloading 1 background tab and resting sign-in sharing in 1 profile…"
        )
        self.assertTrue(
            done.startswith(
                "Unloaded 1 background tab and rested sign-in sharing in 1 profile: "
            ),
            done,
        )
        said, _ = free(0, 0)
        self.assertNotIn("Rested", said)
        self.assertNotIn("0", said)
        said, _ = free(0, 2)
        self.assertIn("Rested sign-in sharing in 2 profiles", said)
        # Steed's to translate: a made-up language brackets every word it has.
        i18n.use(i18n.PSEUDO_LONG)
        self.addCleanup(i18n.use, i18n.ENGLISH)
        for counts in ((3, 2), (2, 0), (0, 1), (0, 0)):
            for text in free(*counts):
                with self.subTest(counts=counts, text=text):
                    self.assertTrue(text.startswith("["), text)
                    self.assertNotIn("Unload", text)

    def test_free_memory_nows_result_follows_as_soon_as_the_tabs_are_unloaded(self):
        # "Unloading 26 background tabs…" was still up 2.5 s after the rows
        # said Unloaded (round 18's walk): its result waited a fixed 6.5 s
        # (as long as a site may take to save itself, and more) whatever
        # the tabs took. It follows as soon as they are unloaded.
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from browser import webengine

        class Pages(BaseHTTPRequestHandler):
            def do_GET(self):
                body = f"<title>Page {self.path}</title><p>{self.path}".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        background = []
        for name in ("alpha", "bravo", "charlie"):
            tab = self.window._new_tab(url=f"{base}/{name}", return_tab=True)
            self.wait(lambda tab=tab, name=name: tab.title() == f"Page /{name}")
            background.append(tab)
        self.wait(lambda: not any(t.is_loading for t in background))
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.command(
            {"context": page.context, "sequence": page.sequence + 1, "action": "free"}
        )
        self.assertIn("Unloading", page.notice)
        self.wait(
            lambda: all(
                webengine.tab_state(t.page()) == webengine.UNLOADED for t in background
            )
        )
        unloaded = time.monotonic()
        self.wait(lambda: page.notice.startswith("Unloaded"), timeout=6)
        self.assertLess(time.monotonic() - unloaded, 1.5)

    def test_free_memory_now_unloads_every_background_tab_and_says_how_much(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from browser import webengine

        class Pages(BaseHTTPRequestHandler):
            def do_GET(self):
                body = f"<title>Page {self.path}</title><p>{self.path}".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        opener = self.window._new_tab(url=base + "/opener", return_tab=True)
        self.wait(lambda: opener.title() == "Page /opener" and not opener.is_loading)
        # A page that opens another: the engine advises keeping both loaded.
        webengine.run_script(
            opener.page(), "window.open('/opened')", world=webengine.PAGE_WORLD
        )
        self.wait(lambda: any(t.title() == "Page /opened" for t in self.window.tabs))
        opened = next(t for t in self.window.tabs if t.title() == "Page /opened")
        typed = self.window._new_tab(url=base + "/typed", return_tab=True)
        self.wait(lambda: typed.title() == "Page /typed" and not typed.is_loading)
        self.wait(lambda: not opened.is_loading)
        self.window._switch_tab(0)
        background = (opener, opened, typed)
        self.wait(lambda: all(t.page().renderProcessPid() for t in background))
        self.assertEqual(webengine.lightest_state(opener.page()), webengine.ACTIVE)
        # The page lists the tabs using the most, by process.
        usage = memory_modes.usage([self.window])
        listed = [name for group in usage["heavy"] for name in group["names"]]
        for tab in background:
            self.assertIn(tab.title(), listed)
        self.assertTrue(all(group["mb"] >= 0 for group in usage["heavy"]))
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.command(
            {"context": page.context, "sequence": page.sequence + 1, "action": "free"}
        )
        # Every tab but the one shown (this page): the Welcome tab and the three.
        others = len(self.window.tabs) - 1
        self.assertIn(f"Unloading {others} background tabs", page.notice)
        self.wait(
            lambda: all(
                webengine.tab_state(t.page()) == webengine.UNLOADED for t in background
            )
        )
        # Then how much it freed (measured once the tabs have gone).
        with patch.object(
            memory_modes, "usage", return_value={**usage, "total_mb": 500}
        ):
            page._freed(800, {"unloaded": 3, "inspectors": 0})
        self.assertIn("Unloaded 3 background tabs", page.notice)
        self.assertIn("300 MB freed, Steed now uses 500 MB.", page.notice)
        # Each listed process can be unloaded on its own.
        self.window._switch_tab(self.window.tabs.index(typed))
        self.wait(
            lambda: typed.page().renderProcessPid() and not typed.page().isLoading()
        )
        self.window._switch_tab(self.window.tabs.index(tab))
        page.command(
            {
                "context": page.context,
                "sequence": page.sequence + 1,
                "action": "unload",
                "pid": typed.page().renderProcessPid(),
            }
        )
        self.assertIn("Unloading 1 tab", page.notice)
        self.wait(lambda: webengine.tab_state(typed.page()) == webengine.UNLOADED)

    def test_unloading_a_sites_last_tab_ends_its_service_workers_process(self):
        # A site's service worker kept the process its tab ran in, and all
        # the tab used, for half a minute after the tab unloaded: steed:memory
        # moved YouTube's 577 MB from Web pages to Background work.
        import os
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from browser import webengine

        page = (
            "<title>{0}</title><p id=s>waiting</p><script>"
            "navigator.serviceWorker.register('/sw.js')"
            ".then(() => navigator.serviceWorker.ready).then(() => {{"
            " document.getElementById('s').textContent ="
            " navigator.serviceWorker.controller ? 'served' : 'ready'; }});"
            "</script>"
        )
        worker = (
            "self.addEventListener('activate', e => e.waitUntil(clients.claim()));"
            "self.addEventListener('fetch', e => e.respondWith(fetch(e.request)));"
        )

        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/sw.js":
                    body, kind = worker.encode(), "text/javascript"
                else:
                    body, kind = page.format(self.path).encode(), "text/html"
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        def said(tab):
            out = []
            webengine.run_script(
                tab.page(),
                "document.getElementById('s') && document.getElementById('s')"
                ".textContent",
                out.append,
                world=webengine.PAGE_WORLD,
            )
            self.wait(lambda: out)
            return out[0]

        def alive(pid):
            return os.path.exists(f"/proc/{pid}")

        first = self.window._new_tab(url=base + "/first", return_tab=True)
        self.wait(lambda: said(first) in ("ready", "served"))
        second = self.window._new_tab(url=base + "/second", return_tab=True)
        self.wait(lambda: said(second) == "served")
        self.window._switch_tab(0)
        pids = {webengine.renderer_pid(first.page())}
        self.window._discard_tab(first)
        self.wait(lambda: webengine.tab_state(first.page()) == webengine.UNLOADED)
        # Another tab of the site is open: its worker may be serving it, so
        # whatever the first tab ran in stays.
        self.settle(memory_modes.LEFTOVER_CHECK_MS / 1000 + 1)
        self.assertTrue(all(alive(pid) for pid in pids))
        pids.add(webengine.renderer_pid(second.page()))
        self.window._discard_tab(second)
        self.wait(lambda: webengine.tab_state(second.page()) == webengine.UNLOADED)
        # The site's last tab unloaded: its process ends at once, not when
        # the engine stops the idle worker 30 seconds later.
        self.wait(lambda: not any(alive(pid) for pid in pids), timeout=15)
        # The site works as before when its tab comes back, its worker too.
        self.window._switch_tab(self.window.tabs.index(first))
        self.wait(lambda: said(first) == "served")

    def test_the_memory_page_says_each_tabs_profile_and_keeps_rows_steady(self):
        # Tabs of Global and Work windows read as one list, and opening one
        # figure's card stretched every card in its row (power, round 9).
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from browser import webengine

        class Pages(BaseHTTPRequestHandler):
            def do_GET(self):
                body = f"<title>Page {self.path}</title><p>{self.path}".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        mine = self.window._new_tab(url=base + "/mine", return_tab=True)
        self.assertTrue(self.window.profile_manager.create_profile("Work"))
        other = BrowserWindow()
        other.show()
        self.addCleanup(other.close)
        other._switch_to_profile("Work")
        work = other._new_tab(url=base + "/work", return_tab=True)
        self.wait(lambda: mine.title() == "Page /mine" and work.title() == "Page /work")
        self.wait(lambda: webengine.renderer_pid(work.page()) > 0)
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        usage = memory_modes.usage(page.windows())
        self.assertEqual(usage["profiles"], 2)
        profiles = {group["names"][0]: group["profile"] for group in usage["heavy"]}
        self.assertEqual(profiles["Page /work"], "Work")
        page.publish()
        self.wait(lambda: "Work" in self.page_text(page, "heavy"))
        # Only one profile open: no labels.
        other.close()
        self.settle(0.3)
        self.assertEqual(memory_modes.usage(page.windows())["profiles"], 1)

        def heights():
            out = []
            page.surface.page.runJavaScript(
                "[...document.querySelectorAll('#usage .stat')]"
                ".map(card => Math.round(card.getBoundingClientRect().height))",
                out.append,
            )
            self.wait(lambda: out)
            return out[0]

        page.timer.stop()
        page.publish()
        self.settle(0.3)
        before = heights()
        page.surface.page.runJavaScript(
            "document.querySelector('#usage details.stat').open = true"
        )
        self.wait(lambda: heights()[0] > before[0])
        self.assertEqual(heights()[1:], before[1:])

    def test_unloading_tabs_gives_their_memory_back_to_the_system(self):
        # The engine keeps several MB in Steed's own process for each loaded
        # tab. Unloaded, that is freed, but the C heap keeps it until it is
        # trimmed: measured, 100 MB stayed after unloading ten tabs.
        background = self.window._new_tab(url="about:blank#gone", return_tab=True)
        self.wait(lambda: background.url().toString() == "about:blank#gone")
        self.window._switch_tab(0)
        self.wait(lambda: background.page().recommendedState() != State.Active)
        with patch.object(memory_trim, "schedule") as schedule:
            self.window._discard_tab(background)
            self.wait(lambda: background.page().lifecycleState() == State.Discarded)
        schedule.assert_called()
        # Free memory now gives it back once its tabs have gone, before it
        # says how much it freed (at the press, nothing was freed yet).
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        steps = []

        def measured(windows):
            steps.append("measured")
            return {"total_mb": 100}

        with (
            patch.object(memory_trim, "release_now", lambda: steps.append("trimmed")),
            patch.object(memory_modes, "usage", measured),
        ):
            page._freed(300, {"unloaded": 1, "inspectors": 0})
        self.assertEqual(steps[:2], ["trimmed", "measured"])
        self.assertIn("200 MB freed", page.notice)

    def page_text(self, page, element):
        out = []
        page.surface.page.runJavaScript(
            f"document.getElementById('{element}').innerText", out.append
        )
        self.wait(lambda: out)
        return out[0] or ""

    def test_memory_page_shown_again_follows_dark_mode_at_once(self):
        # Dark appearance turned on while it was in the background: shown
        # again, it is dark at once (it stayed white until its next look).
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.timer.stop()  # Only what showing it does, not its next refresh.
        self.window._new_tab(url="about:blank", return_tab=True)
        self.assertFalse(page.isVisible())
        self.config.dark_mode = True
        self.changed()
        self.window._switch_tab(self.window.tabs.index(tab))

        def theme():
            out = []
            page.surface.page.runJavaScript(
                "document.documentElement.dataset.theme", out.append
            )
            self.wait(lambda: out)
            return out[0]

        self.wait(lambda: theme() == "dark", timeout=2)

    def test_memory_page_drops_an_unloaded_tab_at_once(self):
        # Its figure stayed in the list for a while after the tab had gone.
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Pages(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"<title>Heavy</title><p>heavy"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        heavy = self.window._new_tab(
            url=f"http://127.0.0.1:{server.server_port}/", return_tab=True
        )
        self.wait(lambda: heavy.title() == "Heavy" and not heavy.is_loading)
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.timer.stop()  # Only what the unload does, not the next refresh.
        self.wait(lambda: heavy.page().renderProcessPid() > 0)
        page.publish()
        self.wait(lambda: "Heavy" in self.page_text(page, "heavy"))
        page.command(
            {
                "context": page.context,
                "sequence": page.sequence + 1,
                "action": "unload",
                "pid": heavy.page().renderProcessPid(),
            }
        )
        # While the site saves its state, its figure reads as going.
        self.assertIn("Unloading", self.page_text(page, "heavy"))
        self.wait(lambda: heavy.page().lifecycleState() == State.Discarded)
        # Gone, it leaves the list within moments.
        self.wait(lambda: "Heavy" not in self.page_text(page, "heavy"), timeout=3)

    def test_memory_page_rows_keep_their_place_under_the_pointer(self):
        # Power review, round 12: the first Unload click missed, the page's
        # layout having moved under the pointer as it refreshed (a card came
        # and went, a label wrapped, a row lost its button, a note appeared
        # at the top). While you point at the list its rows keep their place
        # and height; when you leave it, the heaviest come first again.
        def usage(heavy, background=0, programs=("Claude Code",)):
            part = {"count": 1, "mb": 50}
            return {
                "available": True,
                "total_mb": 2000,
                "parts": {
                    "steed": part,
                    "pages": part,
                    "background": {"count": background, "mb": 6 * background},
                    "engine": part,
                    "programs": part,
                },
                "programs": list(programs),
                "processes": {},
                "tabs": {"active": 3, "frozen": 0, "unloaded": 0},
                "heavy": heavy,
                "profiles": 1,
                "inspectors": {"awake": 0, "total": 0},
            }

        def row(pid, name, mb, unload=True, unloading=False):
            return {
                "pid": pid,
                "mb": mb,
                "names": [name],
                "profile": "Global",
                "unload": unload,
                "unloading": unloading,
            }

        now = {
            "usage": usage(
                [row(101, "Alpha", 500), row(102, "Beta", 300)]
                + [row(103, "Gamma", 100, unload=False)],
                background=1,
            )
        }
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.timer.stop()

        def js(source):
            out = []
            page.surface.page.runJavaScript(source, out.append)
            self.wait(lambda: out)
            return out[0]

        rows = (
            "[...document.querySelectorAll('#heavy li')].map(li => [li.firstChild"
            ".textContent, Math.round(li.getBoundingClientRect().top),"
            " li.clientHeight, (li.querySelector('button') || {}).textContent || ''])"
        )
        with patch.object(memory_modes, "usage", lambda windows: now["usage"]):
            page.publish()
            self.wait(lambda: len(js(rows) or []) == 3)
            # Settled: the page has finished laying itself out.
            self.settle(1)
            before = js(rows)
            # Every row as tall as one with Unload, Gamma's too.
            self.assertEqual(len({height for _, _, height, _ in before}), 1)
            js(
                "document.getElementById('heavy').dispatchEvent(new PointerEvent("
                "'pointerenter')); document.querySelector('#heavy button').click(); 1"
            )
            self.wait(
                lambda: "Unloading" in page.notice or "keep running" in (page.notice)
            )
            # Alpha unloading, Beta now heaviest, Delta new, a card gone, a
            # longer label: nothing moves.
            now["usage"] = usage(
                [row(104, "Delta", 900), row(102, "Beta", 700)]
                + [row(101, "Alpha", 500, unload=False, unloading=True)]
                + [row(103, "Gamma", 100, unload=False)],
                programs=("Claude Code ×2", "Codex", "notifyd.py", "Agent tools"),
            )
            page.publish()
            self.wait(
                lambda: (
                    js("document.querySelector('#heavy strong').textContent")
                    == "Unloading…"
                )
            )
            shown = js(rows)
            self.assertEqual(
                [(name, top, height) for name, top, height, _ in shown],
                [(name, top, height) for name, top, height, _ in before],
            )
            # Unloaded, it stays as a row saying so.
            now["usage"] = usage([row(104, "Delta", 900), row(102, "Beta", 700)])
            page.publish()
            self.wait(lambda: js(rows)[0][3] == "Unloaded")
            self.assertEqual([row[:3] for row in js(rows)], [row[:3] for row in before])
            # Left, the list follows memory use again.
            js(
                "document.getElementById('heavy').dispatchEvent(new PointerEvent("
                "'pointerleave')); 1"
            )
            self.wait(lambda: [r[0] for r in js(rows)] == ["Delta", "Beta"])

    def test_free_memory_now_stays_under_the_pointer_as_the_list_empties(self):
        # Clicked, Free memory now unloaded every tab in "Tabs using the
        # most"; the list emptied and the page jumped up about 400 px, the
        # button gone from under the pointer (round 18's walk). While you
        # point at the button (or it has the keyboard) the list keeps its
        # rows, each saying it was unloaded, until you move on.
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        def row(pid, name, mb):
            return {
                "pid": pid,
                "mb": mb,
                "names": [name],
                "profile": "Global",
                "unload": True,
                "unloading": False,
            }

        real = memory_modes.usage([self.window])
        now = {"heavy": [row(200 + n, f"Page {n}", 90 - n) for n in range(8)]}
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.timer.stop()

        def js(source):
            out = []
            page.surface.page.runJavaScript(source, out.append)
            self.wait(lambda: out)
            return out[0]

        button = "document.getElementById('free').getBoundingClientRect()"
        freed = {"unloaded": 8, "inspectors": 0}
        with (
            patch.object(
                memory_modes, "usage", lambda windows: {**real, "heavy": now["heavy"]}
            ),
            patch.object(memory_modes, "free_now", return_value=freed),
        ):
            page.publish()
            self.wait(lambda: js("document.querySelectorAll('#heavy li').length") == 8)
            self.wait(lambda: js("!document.getAnimations().length"))
            # Scrolled down to it, as in the walk; then clicked with the mouse.
            js("document.getElementById('free').scrollIntoView({block: 'center'}); 1")
            self.settle(0.3)
            top = js(f"{button}.top")
            x, y = js(f"(r => [r.left + r.width / 2, r.top + r.height / 2])({button})")
            view = page.surface.view.focusProxy() or page.surface.view
            where = QPoint(round(x), round(y))
            QTest.mouseMove(view, where)
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=where)
            self.wait(lambda: "Unloading 8 background tabs" in page.notice)
            # Every tab unloaded: none left to list.
            now["heavy"] = []
            page.publish()
            self.wait(
                lambda: "Unloaded" in js("document.getElementById('heavy').textContent")
            )
            self.settle(0.5)
            self.assertEqual(js(f"{button}.top"), top)
            # Moved on, the list follows memory use again.
            QTest.mouseMove(view, QPoint(5, 5))
            js("document.getElementById('free').blur(); 1")
            self.wait(lambda: js("document.querySelectorAll('#heavy li').length") == 0)

    def test_memory_figures_add_up_and_name_what_steed_started(self):
        # The page showed Steed's own process and the pages' processes only:
        # the engine's other helpers and the programs Steed started (an
        # assistant's runtime) were in the total but nowhere else.
        tree = [
            (1, "browser"),
            (2, "renderer"),
            (3, "renderer"),
            (4, "zygote"),
            (5, "utility"),
            (6, "helper"),
            (7, "renderer"),
        ]
        kb = {
            1: 300 * 1024 + 700,
            2: 90 * 1024,
            3: 50 * 1024 + 900,
            4: 12 * 1024,
            5: 8 * 1024,
            6: 200 * 1024,
            7: 400 * 1024,
        }
        with (
            patch.object(memory_modes, "_process_tree", return_value=tree),
            patch.object(memory_modes, "_pss_kb", kb.get),
            patch.object(memory_modes, "_program", return_value="Claude Code"),
            # Process 7 shows no page: a site's worker, after its tab went.
            patch.object(memory_modes, "_page_pids", return_value={2, 3}),
        ):
            usage = memory_modes.usage([])
        parts = usage["parts"]
        self.assertEqual(parts["steed"], {"count": 1, "mb": 300})
        self.assertEqual(parts["pages"], {"count": 2, "mb": 140})
        self.assertEqual(parts["background"], {"count": 1, "mb": 400})
        self.assertEqual(parts["engine"], {"count": 2, "mb": 20})
        self.assertEqual(parts["programs"], {"count": 1, "mb": 200})
        self.assertEqual(usage["programs"], ["Claude Code"])
        self.assertEqual(usage["total_mb"], 1060)
        # The page shows every part, so what it lists adds up to the total.
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        page.timer.stop()
        with patch.object(memory_modes, "usage", return_value=usage):
            page.publish()
        self.wait(lambda: "Claude Code" in self.page_text(page, "usage"))
        shown = self.page_text(page, "usage")
        for figure in ("1060 MB", "300 MB", "140 MB", "400 MB", "20 MB", "200 MB"):
            self.assertIn(figure, shown)
        self.assertIn("Background work", shown)
        self.assertIn("Browser helpers", shown)
        # How many processes each counts opens on click.
        said = []
        page.surface.page.runJavaScript(
            "document.getElementById('usage').textContent", said.append
        )
        self.wait(lambda: said)
        self.assertIn("background work without a tab, in 1 process", said[0])
        self.assertIn("helpers, in 2 processes", said[0])
        self.assertIn("1 program Steed started", said[0])

    def test_a_sites_worker_left_after_closing_is_counted_apart(self):
        # Seconds after unloading 12 tabs, Steed "still used 2.6 GB": sites'
        # service workers keep their processes, and what their tabs used,
        # for up to a minute after the tabs have gone. Unloading a site's
        # last tab now ends it (the test above); after closing one, the page
        # counts it apart, and Free memory now says it ends soon.
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from browser import webengine

        class Pages(BaseHTTPRequestHandler):
            def do_GET(self):
                worker = self.path.startswith("/sw.js")
                body = (
                    b"self.addEventListener('fetch', e => {});"
                    if worker
                    else b"<title>Worker</title><script>navigator.serviceWorker"
                    b".register('/sw.js').then(() => navigator.serviceWorker.ready)"
                    b".then(() => document.title = 'Ready')</script>"
                )
                self.send_response(200)
                self.send_header(
                    "Content-Type", "text/javascript" if worker else "text/html"
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tab = self.window._new_tab(
            url=f"http://127.0.0.1:{server.server_port}/", return_tab=True
        )
        self.wait(lambda: tab.title() == "Ready")
        pid = webengine.renderer_pid(tab.page())
        self.window._close_tab(self.window.tabs.index(tab))
        self.wait(lambda: pid not in memory_modes._page_pids())
        # Its process lives on without a page, and is counted as such.
        self.assertTrue(Path(f"/proc/{pid}").exists())
        self.assertGreaterEqual(
            memory_modes.usage([self.window])["parts"]["background"]["count"], 1
        )
        page = self.window._new_tab(url="steed:memory", return_tab=True)
        memory = page.workspace_controller
        self.wait(lambda: memory.surface.ready)
        memory._freed(800, {"unloaded": 1, "inspectors": 0})
        self.assertIn("Background work still uses", memory.notice)
        self.assertIn("sites you closed, which end within a minute", memory.notice)

    def test_steed_pages_in_background_tabs_unload_and_come_back(self):
        # Settings, History, Memory… in background tabs kept their page and
        # its process for good. They unload as web tabs do, and come back
        # where they were: Settings at its section and scroll.
        from browser import webengine

        tab = self.window._new_tab(url="steed:settings", return_tab=True)
        dialog = self.window.settings_dialog
        surface = dialog.surface
        self.wait(lambda: surface.ready)
        dialog.open_section("privacy")

        def js(source):
            out = []
            surface.page.runJavaScript(source, out.append)
            self.wait(lambda: out)
            return out[0]

        self.wait(
            lambda: (
                js(
                    "(() => { const c = document.getElementById('settings-content');"
                    " c.scrollTop = 300; return c.scrollTop; })()"
                )
                == 300
            )
        )
        history = self.window._new_tab(url="steed:history", return_tab=True)
        self.wait(lambda: history.workspace_controller.surface.ready)
        self.window._new_tab(url="about:blank#front", return_tab=True)
        pid = webengine.renderer_pid(surface.page)
        self.assertGreater(pid, 0)
        memory_modes.free_now([self.window])
        self.wait(lambda: surface.asleep)
        self.wait(lambda: history.workspace_controller.surface.asleep)
        # Its page process has ended, and the empty page under it went too.
        self.wait(lambda: not Path(f"/proc/{pid}").exists())
        self.assertEqual(webengine.renderer_pid(surface.page), 0)
        self.assertEqual(webengine.tab_state(tab.page()), webengine.UNLOADED)
        self.assertEqual(tab.url().toString(), "steed:settings")
        # Shown again: the same Settings, at its section and scroll.
        self.window._switch_tab(self.window.tabs.index(tab))
        self.wait(lambda: surface.ready and not surface.asleep)
        self.assertIs(self.window.settings_dialog, dialog)
        self.assertEqual(dialog._section, "privacy")
        self.wait(
            lambda: js("document.getElementById('settings-content').scrollTop") == 300
        )

        # Typed into, it sleeps all the same (it stayed loaded until closed or
        # reloaded: roadmap, round 18): what you typed comes back in its
        # fields, as typed (Settings' search, which only the page knew, finds
        # again what it found).
        def typed(field, text):
            js(
                f"(() => {{ const f = document.getElementById('{field}');"
                f" f.value = '{text}'; f.dispatchEvent(new Event('input',"
                " {bubbles: true})); return true; })()"
            )

        def unload_behind():
            self.window._switch_tab(self.window.tabs.index(history))
            self.wait(lambda: not history.workspace_controller.surface.asleep)
            memory_modes.free_now([self.window])

        typed("settings-search", "proxy")
        typed("home_page", "https://half.example/")
        unload_behind()
        self.wait(lambda: surface.asleep)
        self.window._switch_tab(self.window.tabs.index(tab))
        self.wait(lambda: surface.ready and not surface.asleep)
        self.wait(
            lambda: (
                js(
                    "[document.getElementById('settings-search').value,"
                    " document.getElementById('home_page').value,"
                    " document.body.classList.contains('searching')]"
                )
                == ["proxy", "https://half.example/", True]
            )
        )
        # Still yours: asleep again, it comes back again.
        unload_behind()
        self.wait(lambda: surface.asleep)
        self.window._switch_tab(self.window.tabs.index(tab))
        self.wait(lambda: surface.ready and not surface.asleep)
        self.wait(
            lambda: js("document.getElementById('settings-search').value") == "proxy"
        )
        # A field the page made since it loaded (an editor opened with a
        # click would not be there again), or a password, keeps it loaded.
        js(
            "(() => { const f = document.createElement('input'); f.id = 'later';"
            " document.body.append(f); return true; })()"
        )
        typed("later", "kept")
        unload_behind()
        self.settle(1.5)
        self.assertFalse(surface.asleep)
        self.assertGreater(webengine.renderer_pid(surface.page), 0)
        self.window._switch_tab(self.window.tabs.index(tab))
        js(
            "(() => { document.getElementById('later').remove();"
            " document.getElementById('home_page').type = 'password'; return true; })()"
        )
        typed("home_page", "made-up")
        unload_behind()
        self.settle(1.5)
        self.assertFalse(surface.asleep)

    def test_the_passwords_page_typed_into_stays_loaded(self):
        # What you type on the Passwords page (a password shown as text, a
        # one-time code secret) is never kept outside it: typed into, it
        # stays loaded, as Steed's pages all did.
        tab = self.window._new_tab(url="steed:passwords", return_tab=True)
        surface = tab.workspace_controller.surface
        self.wait(lambda: surface.ready)
        self.assertEqual(surface.label, "passwords")
        done = []
        surface.page.runJavaScript(
            "(() => { const f = document.getElementById('search');"
            " f.value = 'example'; f.dispatchEvent(new Event('input',"
            " {bubbles: true})); return true; })()",
            done.append,
        )
        self.wait(lambda: done)
        self.window._new_tab(url="about:blank#front", return_tab=True)
        memory_modes.free_now([self.window])
        self.settle(1.5)
        self.assertFalse(surface.asleep)

    def test_in_memory_saver_steed_pages_sleep_when_web_tabs_freeze(self):
        # Memory saver froze background web tabs after 2 minutes, but Steed's
        # own pages, which don't freeze, kept their page, process and drawing
        # until 15 minutes: Settings, Style and Memory held about 80 MB each
        # in a two-profile session (power, round 11). They sleep when a web
        # tab would freeze, and come back where they were.
        from time import monotonic

        from browser import webengine

        memory_modes.apply_mode(self.config, "balanced")
        self.changed()
        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        surface = tab.workspace_controller.surface
        self.wait(lambda: surface.ready)
        self.window._new_tab(url="about:blank#front", return_tab=True)
        tab.last_active = monotonic() - 3 * 60
        # Balanced freezes nothing: it stays as it is.
        self.window._apply_tab_lifecycle()
        self.settle(1)
        self.assertFalse(surface.asleep)
        tab.last_active = monotonic() - 60
        memory_modes.apply_mode(self.config, "saver")
        self.changed()
        self.window._apply_tab_lifecycle()
        self.settle(1)
        self.assertFalse(surface.asleep)  # Not before its time.
        tab.last_active = monotonic() - 3 * 60
        self.window._apply_tab_lifecycle()
        self.wait(lambda: surface.asleep)
        self.assertEqual(tab.lifecycle(), webengine.UNLOADED)
        # Shown again, it is back.
        self.window._switch_tab(self.window.tabs.index(tab))
        self.wait(lambda: surface.ready and not surface.asleep)

    def test_memory_saver_freezes_and_unloads_in_every_profiles_window(self):
        # Two profiles' windows: each one's background tabs freeze after 2
        # minutes and unload after 15, as Memory saver says (checked after
        # the power review of round 11 found 4 GB with tabs frozen).
        from time import monotonic

        from browser import webengine

        memory_modes.apply_mode(self.config, "saver")
        self.changed()
        manager = self.window.profile_manager
        manager.create_profile("Work")
        work = self.window._open_window("Work", states=[])
        self.addCleanup(lambda: work._closing or work.close())
        windows = (self.window, work)
        background = {}
        for window in windows:
            tabs = [
                window._new_tab(url=f"about:blank#{n}", return_tab=True)
                for n in range(2)
            ]
            window._new_tab(url="about:blank#front", return_tab=True)
            background[window] = tabs
        self.settle(1)
        for minutes, state in ((3, webengine.FROZEN), (16, webengine.UNLOADED)):
            for window in windows:
                for tab in background[window]:
                    tab.last_active = monotonic() - minutes * 60
                window._apply_tab_lifecycle()
            self.wait(
                lambda state=state: all(
                    tab.lifecycle() == state
                    for window in windows
                    for tab in background[window]
                )
            )

    def test_the_empty_page_under_a_steed_page_goes_at_once(self):
        # Each of Steed's pages in a tab is drawn over an empty page that kept
        # a view's drawing in Steed's own process (about 12 MB with software
        # drawing) and a page process: Settings, Memory and Style were three
        # of "Steed itself" (power, round 10). It goes as soon as the page is
        # shown, stays gone in front and back, and returns when the tab
        # leaves for a website.
        from browser import webengine

        tab = self.window._new_tab(url="steed:memory", return_tab=True)
        surface = tab.workspace_controller.surface
        self.wait(lambda: surface.ready)
        self.wait(lambda: webengine.tab_state(tab.page()) == webengine.UNLOADED)
        self.assertTrue(tab.page_released)
        self.assertEqual(webengine.renderer_pid(tab.page()), 0)
        self.assertEqual(tab.url().toString(), "steed:memory")
        # The tab strip shows it as Memory is: running, not unloaded.
        records = self.window.tab_bar.records
        self.settle(0.5)
        self.assertEqual(records[self.window.tabs.index(tab)]["lifecycle"], "active")
        self.assertTrue(surface.isVisible())  # Steed's page itself is shown.
        other = self.window._new_tab(url="about:blank#other", return_tab=True)
        self.window._switch_tab(self.window.tabs.index(tab))
        self.settle(1)
        self.assertEqual(webengine.tab_state(tab.page()), webengine.UNLOADED)
        self.assertEqual(webengine.renderer_pid(tab.page()), 0)
        # Another of Steed's pages in its place: it stays gone.
        self.window._show_workspace_in(tab, "downloads")
        self.settle(0.5)
        self.assertTrue(tab.page_released)
        self.assertEqual(webengine.renderer_pid(tab.page()), 0)
        # A closed one is not loaded again on its way out.
        closing = self.window._new_tab(url="steed:history", return_tab=True)
        self.wait(lambda: closing.page_released)
        page = closing.page()
        with patch.object(webengine, "wake", wraps=webengine.wake) as woken:
            self.window._close_tab(self.window.tabs.index(closing))
        self.assertFalse(any(c.args[0] is page for c in woken.call_args_list))
        # Left for a website, the tab's own page is back and loads it.
        self.window._navigate_tab_to_url(tab, "about:blank#web")
        self.wait(lambda: tab.page().url().toString() == "about:blank#web")
        self.assertFalse(tab.page_released)
        self.assertIsNone(tab.workspace_name)
        self.assertEqual(webengine.tab_state(tab.page()), webengine.ACTIVE)
        self.assertTrue(tab.page().isVisible())
        self.assertIn(other, self.window.tabs)

    def test_a_sleeping_steed_page_closes_cleanly(self):
        # Closed while asleep (its tab, or the window with it), a Steed page
        # goes before its private profile, as an awake one does.
        from PyQt6 import sip

        tabs = [
            self.window._new_tab(url="steed:" + name, return_tab=True)
            for name in ("memory", "downloads")
        ]
        surfaces = [tab.workspace_controller.surface for tab in tabs]
        for surface in surfaces:
            self.wait(lambda surface=surface: surface.ready)
        self.window._new_tab(url="about:blank#front", return_tab=True)
        for tab in tabs:
            self.window._discard_tab(tab)
        for surface in surfaces:
            self.wait(lambda surface=surface: surface.asleep)
        page = surfaces[0].page
        self.window._close_tab(self.window.tabs.index(tabs[0]))
        self.wait(lambda: sip.isdeleted(page))
        self.assertTrue(surfaces[0].disposed)

    def test_tab_strip_marks_dormant_tabs_and_keep_loaded_exempts_one(self):
        memory_modes.set_value(self.config, "tab_freeze_minutes", 2)
        self.changed()
        kept = self.window._new_tab(url="about:blank#kept", return_tab=True)
        other = self.window._new_tab(url="about:blank#other", return_tab=True)
        self.window._switch_tab(0)
        self.window._set_keep_loaded(kept, True)
        for tab in (kept, other):
            self.wait(lambda tab=tab: tab.page().recommendedState() != State.Active)
            tab.last_active = time.monotonic() - 3600
        self.window._apply_tab_lifecycle()
        self.assertEqual(kept.page().lifecycleState(), State.Active)
        self.assertEqual(other.page().lifecycleState(), State.Frozen)
        records = self.window.tab_bar.records
        self.wait(
            lambda: records[self.window.tabs.index(other)]["lifecycle"] == "frozen"
        )
        self.assertEqual(records[self.window.tabs.index(kept)]["lifecycle"], "active")
        self.assertTrue(records[self.window.tabs.index(kept)]["keep_loaded"])
        self.window._switch_tab(self.window.tabs.index(other))
        self.wait(
            lambda: records[self.window.tabs.index(other)]["lifecycle"] == "active"
        )
        # Keeping a frozen tab loaded wakes it.
        self.window._switch_tab(0)
        other.page().setLifecycleState(State.Frozen)
        self.window._set_keep_loaded(other, True)
        self.assertEqual(other.page().lifecycleState(), State.Active)


class PressureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_low_memory_starts_below_ten_percent_and_ends_above_twenty(self):
        share = [0.5]
        monitor = memory_modes.PressureMonitor(lambda: (share[0] * 100, 100))
        events = []
        monitor.changed.connect(events.append)
        for value, low in ((0.5, False), (0.09, True), (0.15, True), (0.21, False)):
            share[0] = value
            monitor.check()
            self.assertEqual(monitor.low, low)
        self.assertEqual(events, [True, False])
        unreadable = memory_modes.PressureMonitor(lambda: None)
        unreadable.check()
        self.assertFalse(unreadable.low)

    def test_auto_saver_uses_saver_values_without_changing_settings(self):
        from browser.config import Config

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("pathlib.Path.home", return_value=Path(directory)),
        ):
            config = Config()
            memory_modes.apply_mode(config, "balanced")
            config.set("native_interface", False)
            low = memory_modes.monitor()
            previous = low.low
            try:
                low.low = True
                current = memory_modes.effective(config)
                self.assertEqual(current["tab_discard_minutes"], 15)
                self.assertEqual(current["cookie_wake_interval_seconds"], 20)
                self.assertFalse(current["native_interface"])
                self.assertEqual(memory_modes.mode(config), "balanced")
                memory_modes.set_value(config, "auto_saver", False)
                self.assertEqual(
                    memory_modes.effective(config)["tab_discard_minutes"], 240
                )
            finally:
                low.low = previous


class ProgramTests(unittest.TestCase):
    """steed:memory names the programs Steed started by what runs."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_programs_are_named_by_what_runs_not_by_words_in_their_settings(self):
        # Claude Code's command line carries its tools' settings (agent_mcp.py
        # and a chat folder named steed-codex-…), so the page read "Codex,
        # python: 3 programs Steed started" with no Codex running.
        import json

        binding = "/tmp/steed-codex-k2/task-binding.json"
        tools = [
            "/repo/.venv/bin/python",
            "/repo/agent_mcp.py",
            "--discovery",
            "/tmp/steed-agent-1/discovery.json",
            "--task-binding-file",
            binding,
        ]
        settings = {"mcpServers": {"steed": {"command": tools[0], "args": tools[1:]}}}
        claude = ["/home/u/.local/bin/claude", "-p", "--mcp-config"]
        cases = [
            (claude + [json.dumps(settings), "--model", "sonnet"], "Claude Code"),
            (["claude"], "Claude Code"),  # Its title, once it has set one.
            (tools, "Agent tools"),
            (["node", "/usr/lib/node_modules/@openai/codex/bin/codex.js"], "Codex"),
            (["/home/u/.codex/bin/codex-code-mode-host", "--listen"], "Codex"),
            (["/usr/bin/gemini", "--experimental-acp"], "Gemini CLI"),
            (
                [
                    "/repo/.venv/bin/python",
                    "/repo/browser/dictation/dictation_worker.py",
                ],
                "Dictation",
            ),
            (
                ["python3", "-I", "-m", "browser.dictation.dictation_worker"],
                "Dictation",
            ),
            # What an assistant runs itself: the script, or the program.
            (["python3", "-u", "/home/u/notes_server.py", binding], "notes_server.py"),
            (["/usr/bin/python3", "-c", "import codex"], "python3"),
            (["/bin/sh", "-c", "claude --version"], "sh"),
            (["/usr/bin/rg", "codex"], "rg"),
        ]
        for arguments, name in cases:
            with self.subTest(arguments=arguments[:2]):
                self.assertEqual(memory_modes.program_name(arguments), name)

    def test_a_running_program_is_named_from_its_own_command_line(self):
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as directory:
            claude = Path(directory) / "claude"
            claude.symlink_to(sys.executable)
            wait = ["-c", "import time; time.sleep(30)"]
            folder = ["--task-binding-file", "/tmp/steed-codex-k2/task-binding.json"]
            running = [
                subprocess.Popen([str(claude), *wait, *folder]),
                subprocess.Popen([sys.executable, *wait, *folder]),
            ]
            try:
                self.assertEqual(
                    [memory_modes._program(p.pid) for p in running],
                    ["Claude Code", Path(sys.executable).name],
                )
            finally:
                for process in running:
                    process.kill()
                    process.wait()

    def test_the_count_is_what_runs_and_each_name_says_how_many(self):
        # Two chats' tools and Claude Code: 3 programs, named so they add up.
        tree = [(1, "browser"), (6, "helper"), (7, "helper"), (8, "helper")]
        tree.append((9, "helper"))  # Ended: nothing left of it.
        names = {6: "Claude Code", 7: "Agent tools", 8: "Agent tools", 9: ""}
        kb = {1: 1024, 6: 300 * 1024, 7: 40 * 1024, 8: 40 * 1024, 9: 0}
        with (
            patch.object(memory_modes, "_process_tree", return_value=tree),
            patch.object(memory_modes, "_pss_kb", kb.get),
            patch.object(memory_modes, "_program", names.get),
            patch.object(memory_modes, "_page_pids", return_value=set()),
        ):
            usage = memory_modes.usage([])
        self.assertEqual(usage["parts"]["programs"], {"count": 3, "mb": 380})
        self.assertEqual(usage["programs"], ["Claude Code", "Agent tools ×2"])


if __name__ == "__main__":
    unittest.main()
