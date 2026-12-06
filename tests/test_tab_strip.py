"""The HTML tab strip drives real window tabs and follows the saved appearance."""

import itertools
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.browser_window import BrowserWindow
from browser.layout_preferences import LayoutPreferences
from browser.tab_appearance import CHOICES


class TabStripTests(unittest.TestCase):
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
        self.strip = self.window.tab_bar
        self.wait(lambda: self.strip.surface.ready)

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out waiting for the tab strip")

    def js(self, code):
        results = []
        self.strip.surface.page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def rendered(self):
        return json.loads(
            self.js(
                "JSON.stringify([...document.querySelectorAll('.tab')].map(t => "
                "({id: t.dataset.id, title: t.querySelector('.title')?.textContent ?? '', "
                "active: t.classList.contains('active'), "
                "pinned: t.classList.contains('pinned')})))"
            )
        )

    def settle(self, count):
        self.wait(lambda: len(self.rendered()) == count)

    def test_the_strips_profile_goes_after_the_windows_pages(self):
        # Qt WebEngine's profile destructor runs every task the engine has
        # ready, and goes on while more are ready. Closing a window disposed
        # the strip, and deleted its profile, before the window's tabs: the
        # tabs' work ran inside it (seconds for a page logging in a loop),
        # and a busy page could hold a test's tearDown in
        # html_surface.dispose for good. It goes at the end of the close, once
        # their pages are gone.
        from PyQt6 import sip

        window = self.window
        tab = window._new_tab(url="about:blank", return_tab=True)
        page, profile = tab.page(), self.strip.surface.profile
        pages_gone = []
        profile.destroyed.connect(lambda: pages_gone.append(sip.isdeleted(page)))
        window.close()
        self.assertTrue(sip.isdeleted(self.strip.surface.page))
        self.assertEqual(pages_gone, [True])

    def test_a_change_to_one_tab_leaves_the_others_rows_alone(self):
        # Every change (a title, a page loading) built every tab's row again
        # and put them all back: each render left about 0.3 MB of garbage the
        # strip freed only at its next full collection, so the strip grew
        # about 2 MB a tab and kept it after tabs closed.
        for _ in range(3):
            self.window._new_tab(url="about:blank")
        self.settle(len(self.window.tabs))
        self.wait(lambda: not any(tab.is_loading for tab in self.window.tabs))
        end = time.monotonic() + 1
        while time.monotonic() < end:  # The last loading changes are drawn.
            self.app.processEvents()
            time.sleep(0.01)
        self.js(
            "document.querySelectorAll('.tab').forEach((t, i) => t.__row = i); true"
        )
        self.strip.set_tab_title(1, "Renamed")
        self.wait(lambda: self.rendered()[1]["title"] == "Renamed")
        kept = self.js(
            "[...document.querySelectorAll('.tab')].map(t => t.__row ?? null)"
        )
        # The other rows are the same nodes, where they were; the renamed one
        # is new.
        self.assertEqual(kept, [0, None, 2, 3])
        # Its row went back in its place, and it is in the strip once.
        self.assertEqual(
            [record["title"] for record in self.rendered()].count("Renamed"), 1
        )

    def test_an_incognito_windows_new_tabs_wear_its_mask(self):
        # Design reviews: incognito a full theme, with a masked icon in the
        # tab strip, not only a tint.
        window = self.window
        window._new_tab(url="steed:newtab")
        icon = (
            "[...document.querySelectorAll('.tab .favicon.glyph')]"
            ".map(f => f.classList.contains('incognito'))"
        )
        self.wait(lambda: self.js(icon) and not any(self.js(icon)))
        window.toggle_incognito()
        self.wait(lambda: self.strip.private)
        window._new_tab(url="steed:newtab")
        self.wait(lambda: self.js(icon) and all(self.js(icon)))
        window.toggle_incognito()
        self.wait(lambda: not self.strip.private)

    def test_the_two_tabs_of_a_split_are_marked(self):
        window = self.window
        first = window.tabs[0]
        second = window._new_tab(url="about:blank", return_tab=True)
        other = window._new_tab(url="about:blank", return_tab=True)
        window._switch_tab(window.tabs.index(first))
        window.show_beside(second)
        marked = (
            "[...document.querySelectorAll('.tab')].map(t => !t.classList.contains("
            "'split') ? '' : t.classList.contains('split-left') ? 'left' : 'right')"
            ".join()"
        )
        self.wait(lambda: self.js(marked) == "left,right,")
        # Still marked while another tab shows alone: either brings both back.
        window._switch_tab(window.tabs.index(other))
        self.wait(lambda: self.js("document.querySelector('.tab.active') !== null"))
        self.assertEqual(self.js(marked), "left,right,")
        self.assertIn(
            "In split view",
            self.js(
                "document.querySelector('.tab.split').getAttribute('aria-description')"
            ),
        )
        window.close_split_view()
        self.wait(lambda: self.js(marked) == ",,")

    def test_every_tab_is_as_wide_and_resting_tabs_show_where_they_end(self):
        # The Settings tab looked wider than the rest (everyday #105): it was
        # as wide, but nothing showed where a tab with a short title ended.
        self.window._new_tab(url="about:blank")
        self.window._new_tab(url="steed:settings")
        self.window._new_tab(url="about:blank")
        self.window._switch_tab(0)
        self.settle(len(self.window.tabs))
        self.wait(
            lambda: self.js("document.documentElement.classList.contains('lumen')")
        )
        found = json.loads(
            self.js(
                "JSON.stringify([...document.querySelectorAll('.tab')].map(t => ({"
                "active: t.classList.contains('active'),"
                "width: Math.round(t.getBoundingClientRect().width),"
                "line: getComputedStyle(t).backgroundImage})))"
            )
        )
        resting = [tab for tab in found if not tab["active"]]
        self.assertEqual(len({tab["width"] for tab in resting}), 1, found)
        # A line before each resting tab that follows another resting one.
        for before, tab in zip(found, found[1:], strict=False):
            if not before["active"] and not tab["active"]:
                self.assertIn("gradient", tab["line"])
            else:
                self.assertEqual(tab["line"], "none")

    def test_a_tab_dragged_into_a_group_joins_it_and_out_leaves_it(self):
        # Dragging a tab into a group did nothing (everyday review): dropped
        # between its tabs, or on its name, it joins the group, as in Chrome.
        window = self.window
        for _ in range(3):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        window._set_tab_group_existing(1, "Shopping")
        window._set_tab_group_existing(2, "Shopping")
        self.wait(lambda: self.js("!!document.querySelector('.group-chip')"))
        loose = window.tabs[3]
        ids = [record["id"] for record in self.strip.records]
        # Dropped between the group's two tabs.
        self.strip._command({"action": "move", "id": ids[3], "to": 2})
        self.assertIs(window.tabs[2], loose)
        self.assertEqual(loose.group, "Shopping")
        # Dragged out of the group's tabs, to the front: no longer in it.
        self.strip._command({"action": "move", "id": ids[3], "to": 0})
        self.assertIs(window.tabs[0], loose)
        self.assertIsNone(loose.group)
        # Dropped on the group's name in the strip.
        self.wait(lambda: self.js("!!document.querySelector('.group-chip')"))
        self.js(
            "(() => { const tab = document.querySelectorAll('.tab')[0];"
            " const chip = document.querySelector('.group-chip');"
            " const data = new DataTransfer();"
            " const fire = (target, type) => target.dispatchEvent(new DragEvent(type,"
            " {bubbles: true, cancelable: true, dataTransfer: data}));"
            " fire(tab, 'dragstart'); fire(chip, 'dragover'); fire(chip, 'drop');"
            " fire(tab, 'dragend'); return true; })()"
        )
        self.wait(lambda: loose.group == "Shopping")
        members = [i for i, tab in enumerate(window.tabs) if tab.group == "Shopping"]
        self.assertEqual(members, list(range(members[0], members[0] + 3)))

    def test_a_tab_dropped_on_a_groups_tab_joins_the_group(self):
        # Everyday review, round 12: a tab dragged onto the one tab of a
        # group stayed out of it. Dropped on a group's tab it joins, as in
        # Chrome; dropped before the group's first tab it stays outside.
        window = self.window
        for _ in range(3):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        window._set_tab_group_existing(1, "News")
        self.wait(lambda: self.js("!!document.querySelector('.tab.grouped')"))
        member, loose = window.tabs[1], window.tabs[3]
        ids = [record["id"] for record in self.strip.records]

        def drop(source, target, after):
            edge = "box.right - 3" if after else "box.left + 3"
            return self.js(
                "(() => { const q = id => document.querySelector("
                "'.tab[data-id=\"' + id + '\"]');"
                f" const tab = q('{source}'), on = q('{target}');"
                " const box = on.getBoundingClientRect();"
                f" const x = {edge}, y = box.top + box.height / 2;"
                " const data = new DataTransfer();"
                " const fire = (node, type) => node.dispatchEvent(new DragEvent(type,"
                " {bubbles: true, cancelable: true, dataTransfer: data,"
                " clientX: x, clientY: y}));"
                " fire(tab, 'dragstart'); fire(on, 'dragover'); fire(on, 'drop');"
                " fire(tab, 'dragend'); return true; })()"
            )

        drop(ids[3], ids[1], after=False)  # Before the group's first tab.
        self.wait(lambda: window.tabs.index(loose) == 1)
        self.app.processEvents()
        self.assertIsNone(loose.group)
        drop(ids[3], ids[1], after=True)  # On the group's tab.
        self.wait(lambda: loose.group == "News")
        self.assertEqual(window.tabs.index(loose), window.tabs.index(member) + 1)

    def test_a_groups_chip_stays_at_the_rows_edge_while_its_tabs_scroll(self):
        # The chip scrolled away with the row, leaving its tabs unnamed: it
        # stays at the row's edge while they pass under it, as in Chrome,
        # shrunk to its dot (its name in its tooltip: round 18), and goes
        # with the group's last tab; the row stays where it was put past the
        # group (round 18: it went back to the group's end). The
        # group ends early enough for the row to scroll past it (ending at
        # the 25th of 31 tabs it couldn't, and this passed only while the
        # chip's own transition lagged behind the row).
        for number in range(30):
            self.strip.insert_tab(self.strip.count(), f"Page {number}")
        for index in range(5, 20):
            self.strip.set_tab_group(index, "Reading")
        self.wait(
            lambda: self.js(
                "!!document.querySelector('.group-chip') && (() => {"
                " const l = document.getElementById('tabs');"
                " return l.scrollWidth > l.clientWidth * 2; })()"
            )
        )
        edges = (
            "JSON.stringify((() => { const l = document.getElementById('tabs');"
            " const c = document.querySelector('.group-chip').getBoundingClientRect();"
            " const r = l.getBoundingClientRect();"
            " return [c.left - r.left, c.right - r.left]; })())"
        )
        # Scrolled into the group: its chip at the left edge.
        self.js(
            "(() => { const l = document.getElementById('tabs');"
            " l.scrollLeft = document.querySelectorAll('.tab')[14].offsetLeft;"
            " return true; })()"
        )
        self.wait(lambda: abs(json.loads(self.js(edges))[0]) <= 1)
        left, right = json.loads(self.js(edges))
        self.assertLessEqual(right - left, 28)
        self.assertTrue(
            self.js("document.querySelector('.group-chip').title").startswith("Reading")
        )
        # Scrolled past the group's last tab: the chip went with it, and the
        # row stays there once at rest.
        past = self.js(
            "(() => { const l = document.getElementById('tabs');"
            " const last = document.querySelectorAll('.tab')[19];"
            " l.scrollLeft = last.offsetLeft + last.offsetWidth + 40;"
            " return l.scrollLeft; })()"
        )
        self.assertLess(
            past,
            self.js(
                "(l => l.scrollWidth - l.clientWidth)(document.getElementById('tabs'))"
            ),
        )
        self.wait(lambda: json.loads(self.js(edges))[1] <= 0)
        deadline = time.monotonic() + 0.6  # Nothing moves it afterwards.
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(self.js("document.getElementById('tabs').scrollLeft"), past)
        self.assertLessEqual(json.loads(self.js(edges))[1], 0)

    def test_a_stuck_groups_chip_shrinks_to_its_dot_and_is_never_cut(self):
        # Round 18's walks: a group's chip stuck at the row's edge hid the
        # start of the group's first tab, a long name's chip (wider than a
        # tab) sat on the group's own tab, and at the row's end it showed
        # half its name ("the lon…"). Stuck at the edge it now keeps only
        # what is left of its own place, down to its colour dot (a sliver
        # down the side), its whole name in its tooltip, like a list's
        # sticky heading over the item scrolling under it; it never reaches
        # past its group's last tab and is never drawn cut off; the tabs
        # after it stay where they are; and nothing moves the row afterwards.
        # With a short name and a long one, along the top and down the side.
        for number in range(30):
            self.strip.insert_tab(self.strip.count(), f"Page {number}")
        long = "Research for the long-distance equestrian expedition across Mongolia"
        axis = (
            "const v = !!document.querySelector('.strip.vertical');"
            " const lo = v ? 'top' : 'left', hi = v ? 'bottom' : 'right';"
            " const at = el => v ? el.offsetTop : el.offsetLeft;"
            " const size = el => v ? el.offsetHeight : el.offsetWidth;"
        )
        look = (
            "JSON.stringify((() => { "
            + axis
            + """
          const l = document.getElementById('tabs'), r = l.getBoundingClientRect();
          const chip = document.querySelector('.group-chip');
          const c = chip.getBoundingClientRect();
          const group = [...document.querySelectorAll('.tab.grouped')];
          const end = group.at(-1).getBoundingClientRect()[hi];
          return {scroll: l[v ? 'scrollTop' : 'scrollLeft'],
            size: c[hi] - c[lo], from: c[lo] - r[lo], to: c[hi] - r[lo],
            end: end - r[lo], after: at(group.at(-1).nextElementSibling),
            tip: chip.title};
        })())"""
        )
        for side, name in itertools.product((False, True), ("Reading", long)):
            if side and not self.strip.vertical:
                self.window.set_side_tabs(True)
                self.wait(
                    lambda: self.js(
                        "!!document.querySelector('.strip.vertical') && (() => {"
                        " const l = document.getElementById('tabs');"
                        " return l.scrollHeight > l.clientHeight * 1.5; })()"
                    )
                )
            for index in range(5, 20):
                self.strip.set_tab_group(index, name)
            self.wait(
                lambda name=name: (
                    self.js("document.querySelector('.group-chip').dataset.group")
                    == name
                )
            )
            dot = 8 if side else 28
            self.js(
                "document.getElementById('tabs')[%s] = 0"
                % ("'scrollTop'" if side else "'scrollLeft'")
            )
            self.wait(lambda: json.loads(self.js(look))["scroll"] == 0)
            own = json.loads(self.js(look))
            self.assertTrue(own["tip"].startswith(name))
            # Just into its own place; on a tab in the middle of the group;
            # the group's last tab nearly gone.
            places = {
                "own place": "at(chip) + size(chip) / 3",
                "middle": "at(tabs[12])",
                "end": "at(tabs[19]) + size(tabs[19]) - 5",
            }
            for where, place in places.items():
                with self.subTest(side=side, name=name, where=where):
                    put = self.js(
                        "(() => { "
                        + axis
                        + " const l = document.getElementById('tabs');"
                        " const chip = document.querySelector('.group-chip');"
                        " const tabs = document.querySelectorAll('.tab');"
                        " l[v ? 'scrollTop' : 'scrollLeft'] = "
                        + place
                        + "; return l[v ? 'scrollTop' : 'scrollLeft']; })()"
                    )
                    self.wait(
                        lambda put=put: (
                            (found := json.loads(self.js(look)))["scroll"] == put
                            and abs(found["from"]) <= 1
                        )
                    )
                    deadline = time.monotonic() + 0.5
                    while time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.01)
                    found = json.loads(self.js(look))
                    self.assertEqual(found["scroll"], put)  # Nothing moved it.
                    self.assertGreaterEqual(found["from"], -1)  # Never cut off.
                    self.assertLessEqual(found["to"], found["end"] + 1)
                    self.assertEqual(found["after"], own["after"])  # Tabs stay.
                    self.assertTrue(found["tip"].startswith(name))
                    if where == "own place":  # No further than its own place.
                        self.assertLessEqual(
                            found["to"], own["to"] - (put - own["scroll"]) + 1
                        )
                    elif where == "middle":
                        self.assertLessEqual(found["size"], dot)
                    else:
                        self.assertLessEqual(found["size"], 6)

    def test_wheel_notches_move_the_strip_exactly_past_a_group(self):
        # Round 18's walks: 23 tabs and a long-named group of one tab. A step
        # that brought a stuck chip "to rest" undid notches of 1 and 2 beside
        # the group, then made the notch that cleared it jump 2 or 3 notches'
        # worth. The strip moves exactly as the wheel says and nothing moves
        # it afterwards, and the chip is never drawn cut off. Real wheel
        # events, as a person's.
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QWheelEvent
        from PyQt6.QtWidgets import QApplication

        window = self.window
        window.resize(1280, 800)
        for _ in range(2):
            window._new_tab(url="about:blank")
        window._set_tab_group_existing(
            2, "Research for the long-distance equestrian expedition across Mongolia"
        )
        for _ in range(20):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        self.wait(
            lambda: self.js(
                "!!document.querySelector('.group-chip') &&"
                " (l => l.scrollWidth > l.clientWidth * 1.5)"
                "(document.getElementById('tabs'))"
            )
        )
        view = self.strip.surface.view
        target = view.focusProxy() or view
        look = """JSON.stringify((() => {
          const l = document.getElementById('tabs'), r = l.getBoundingClientRect();
          const c = document.querySelector('.group-chip').getBoundingClientRect();
          return {at: l.scrollLeft, cut: c.left < r.left - 1 && c.right > r.left + 1};
        })())"""

        def wheel(notches):  # Positive: along the row (the wheel turned down).
            where = QPointF(640, 20)
            QApplication.sendEvent(
                target,
                QWheelEvent(
                    where,
                    QPointF(view.mapToGlobal(where.toPoint())),
                    QPoint(0, 0),
                    QPoint(0, -120 * notches),
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase,
                    False,
                ),
            )

        def still(seconds=0.6):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)

        # From the start of the row; the chip in its own place at the left
        # edge; the group just gone past the left edge.
        starts = {
            "start": "c => 0",
            "chip at the edge": "c => c.offsetLeft",
            "group just gone": "c => { const t = c.nextElementSibling;"
            " return t.offsetLeft + t.offsetWidth; }",
        }
        moves = {}
        for (where, start), notches in itertools.product(
            starts.items(), (1, 2, -1, -2)
        ):
            if where == "start" and notches < 0:
                continue
            with self.subTest(where=where, notches=notches):
                at = self.js(
                    "(l => (l.scrollLeft = ("
                    + start
                    + ")(document.querySelector('.group-chip')), l.scrollLeft))"
                    "(document.getElementById('tabs'))"
                )
                still(0.3)
                wheel(notches)
                self.wait(lambda at=at: json.loads(self.js(look))["at"] != at)
                moved = json.loads(self.js(look))
                still()
                after = json.loads(self.js(look))
                self.assertEqual(after, moved)  # Nothing moved it afterwards.
                self.assertFalse(after["cut"])
                self.assertEqual(after["at"] > at, notches > 0)
                moves.setdefault(abs(notches), set()).add(abs(after["at"] - at))
        # A notch is a notch: the same distance wherever the group is.
        for notches, found in moves.items():
            self.assertEqual(len(found), 1, (notches, found))

    def test_the_current_tab_stays_in_sight_when_a_group_is_made_before_it(self):
        # Fourth walk, round 18: with the current tab whole at the end of a
        # scrolled row, a tab before it was added to a new group (right-click,
        # Add tab to new group…, a name, Enter); the group's name pushed the
        # current tab half behind the right scroll arrow ("Ne…"), still so
        # 1.5 s later. A tab in sight before the strip is drawn again stays
        # wholly in sight after.
        from PyQt6.QtWidgets import QDialog

        from ui.html_dialog import HtmlDialog

        window = self.window
        window.resize(1280, 800)
        for _ in range(26):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        sight = """(() => {
          const l = document.getElementById('tabs').getBoundingClientRect();
          const t = document.querySelector('.tab.active').getBoundingClientRect();
          const back = document.getElementById('scroll-back');
          const on = document.getElementById('scroll-forward');
          const left = back.hidden ? l.left : Math.max(l.left, back.getBoundingClientRect().right);
          const right = on.hidden ? l.right : Math.min(l.right, on.getBoundingClientRect().left);
          return t.left >= left - 1 && t.right <= right + 1;
        })()"""
        self.wait(
            lambda: self.js(
                "document.getElementById('strip').classList.contains('overflowing')"
            )
        )
        # Scrolled to the row's end, as in the walk: the current tab, last,
        # wholly in sight.
        self.js("(l => l.scrollLeft = l.scrollWidth)(document.getElementById('tabs'))")
        self.wait(lambda: self.js(sight))
        self.assertEqual(window.current_tab_index, len(window.tabs) - 1)

        def answer(host):
            host.source.name.setText("Trip")
            return QDialog.DialogCode.Accepted

        with patch.object(HtmlDialog, "exec", answer):
            window._handle_group_rename_request(len(window.tabs) - 5, new=True)
        self.wait(lambda: self.js("!!document.querySelector('.group-chip')"))
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(self.js(sight))

    def test_side_tabs_new_tab_button_fits_when_the_list_scrolls(self):
        # Fourth walk, round 18: with more tabs down the side than fit, the
        # New tab button moves out of the list to the foot, beside Search
        # tabs, where it showed "+ Ne", cut at the panel's edge. It fits
        # there whole.
        window = self.window
        for _ in range(26):
            window._new_tab(url="about:blank")
        window.set_side_tabs(True)
        self.settle(len(window.tabs))
        self.wait(
            lambda: self.js(
                "(s => s.classList.contains('vertical')"
                " && s.classList.contains('overflowing'))"
                "(document.getElementById('strip'))"
            )
        )
        self.wait(lambda: self.js("!document.getElementById('new-end').hidden"))
        fits = self.js(
            """JSON.stringify((() => {
          const panel = document.getElementById('strip').getBoundingClientRect();
          const button = document.getElementById('new-end');
          const b = button.getBoundingClientRect();
          const label = button.querySelector('.label');
          return {inside: b.left >= panel.left - 1 && b.right <= panel.right + 1,
            whole: button.scrollWidth <= button.clientWidth
              && (getComputedStyle(label).display === 'none'
                || label.scrollWidth <= label.clientWidth + 1),
            named: !!button.title || !!button.getAttribute('aria-label')};
        })())"""
        )
        self.assertEqual(
            json.loads(fits), {"inside": True, "whole": True, "named": True}
        )

    def test_switching_to_side_tabs_never_shows_an_empty_sidebar(self):
        # The strip's page went blank as it moved to the side, for a moment,
        # before it drew the tabs there: its stand-in draws them meanwhile.
        from ui.tab_strip import shows_anything

        for _ in range(3):
            self.window._new_tab(url="about:blank")
        self.settle(len(self.window.tabs))
        self.window.set_side_tabs(True)
        below = self.strip._row_height() + 16
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            self.app.processEvents()
            # Tabs down the side, never an empty sidebar.
            shown = self.strip.grab(self.strip.surface.geometry()).toImage()
            self.assertTrue(shows_anything(shown, below))
            cover = getattr(self.strip, "cover", None)
            if cover is None or not cover.isVisible():
                break
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)
        # The page itself, once the stand-in has gone.
        self.assertTrue(shows_anything(self.strip.surface.view, below))

    def test_side_tabs_show_where_a_group_ends_in_its_names_casing(self):
        # Power review, round 12: a group of one tab in side tabs looked as
        # if it held the four tabs under it, and "OSes" read "OSES".
        window = self.window
        for _ in range(3):
            window._new_tab(url="about:blank")
        window.set_side_tabs(True)
        self.settle(len(window.tabs))
        window._set_tab_group_existing(1, "OSes")
        self.wait(
            lambda: self.js(
                "!!document.querySelector('.strip.vertical .group-chip')"
                " && !!document.querySelector('.tab.group-end')"
            )
        )
        look = json.loads(
            self.js(
                "JSON.stringify((() => {"
                " const chip = document.querySelector('.group-chip');"
                " return {name: chip.innerText.trim(),"
                " transform: getComputedStyle(chip).textTransform,"
                " tabs: [...document.querySelectorAll('.tab')].map(t => ({"
                " grouped: t.classList.contains('grouped'),"
                " end: t.classList.contains('group-end'),"
                " gap: getComputedStyle(t).marginBottom,"
                " rail: getComputedStyle(t).boxShadow,"
                " fill: getComputedStyle(t).backgroundColor}))}; })())"
            )
        )
        self.assertEqual(look["name"], "OSes")
        self.assertEqual(look["transform"], "none")
        member, below = look["tabs"][1], look["tabs"][2]
        self.assertTrue(member["grouped"] and member["end"])
        self.assertEqual(member["gap"], "8px")  # The group closes here.
        self.assertFalse(below["grouped"] or below["end"])
        # Its colour as a 3 px rail, and only that: a tinted fill was a second
        # "selected" look beside the current tab's (design review).
        self.assertIn("3px 0px 0px 0px", member["rail"])
        self.assertNotIn("3px 0px 0px 0px", below["rail"])
        self.assertEqual(member["fill"], below["fill"])

    def test_a_long_group_name_ends_in_an_ellipsis_and_its_tip_has_it_all(self):
        # Design walk, round 18: down the side a long group name was cut
        # mid-letter ("Research for the long-distance equ") with nothing to
        # say there was more. It ends in an ellipsis there and along the top
        # (text-overflow works only in a block, never in the flex chip), and
        # the chip's tooltip has the whole name.
        window = self.window
        name = "Research for the long-distance equestrian trip"
        window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        window._set_tab_group_existing(1, name)
        cut = """(() => {
          const chip = document.querySelector('.group-chip');
          const holder = [chip, ...chip.querySelectorAll('*')].find(el =>
            [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.includes('Research')));
          const s = getComputedStyle(holder);
          return {block: ['block', 'inline-block', 'flow-root'].includes(s.display),
            ellipsis: s.textOverflow, overflow: s.overflowX, wrap: s.whiteSpace,
            cut: holder.scrollWidth > holder.clientWidth, tip: chip.title};
        })()"""
        expected = {
            "block": True,
            "ellipsis": "ellipsis",
            "overflow": "hidden",
            "wrap": "nowrap",
            "cut": True,
        }
        for side in (False, True):
            if side:
                window.set_side_tabs(True)
            self.wait(
                lambda side=side: self.js(
                    "!!document.querySelector('.strip.%s .group-chip')"
                    % ("vertical" if side else "horizontal")
                )
            )
            with self.subTest(side=side):
                # Laid out down the side first: while the strip moves there it
                # is briefly a short scrolled column, where the chip is stuck.
                self.wait(
                    lambda: (
                        {k: v for k, v in self.js(cut).items() if k != "tip"}
                        == expected
                    )
                )
                found = self.js(cut)
                self.assertTrue(found.pop("tip").startswith(name))
                self.assertEqual(found, expected)

    def test_clicks_select_and_close_real_tabs(self):
        self.window._new_tab(url="about:blank")
        self.window._new_tab(url="about:blank")
        self.settle(len(self.window.tabs))
        first = self.rendered()[0]["id"]
        self.js(f"document.querySelector('[data-id=\"{first}\"]').click()")
        self.wait(lambda: self.window.current_tab_index == 0)
        self.wait(lambda: self.rendered()[0]["active"])
        count = len(self.window.tabs)
        self.js(f"document.querySelector('[data-id=\"{first}\"] .close').click()")
        self.wait(lambda: len(self.window.tabs) == count - 1)
        self.settle(count - 1)
        self.js("document.querySelector('.new-tab').click()")
        self.wait(lambda: len(self.window.tabs) == count)

    def test_a_clicked_tab_gives_its_page_the_keyboard_enter_keeps_the_strip(self):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtWidgets import QApplication

        from ui.native_tab_strip import NativeTabStrip

        self.window.activateWindow()
        first = self.window.tabs[0]
        second = self.window._new_tab(url="about:blank", return_tab=True)
        for tab, name in ((first, "one"), (second, "two")):
            tab.setUrl(QUrl(f"data:text/html,<title>{name}</title>{name}"))
            self.wait(lambda tab=tab, name=name: tab.title() == name)
        self.settle(2)
        ids = [record["id"] for record in self.rendered()]
        view = self.strip.surface.view

        def keyboard_in(widget):
            return widget.isAncestorOf(QApplication.focusWidget())

        # A mouse click on a tab: the strip had the keyboard (the click gave
        # it), and the page shown takes it.
        view.setFocus()
        self.wait(lambda: keyboard_in(view))
        self.js(
            f"document.querySelector('[data-id=\"{ids[0]}\"]').dispatchEvent("
            "new MouseEvent('click', {bubbles: true, detail: 1}))"
        )
        self.wait(lambda: self.window.current_tab_index == 0)
        self.wait(lambda: keyboard_in(first))
        # Enter on a tab focused in the strip: the keyboard stays there.
        view.setFocus()
        self.wait(lambda: keyboard_in(view))
        self.js(
            f"const tab = document.querySelector('[data-id=\"{ids[1]}\"]');"
            " tab.focus(); tab.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: 'Enter', bubbles: true}))"
        )
        self.wait(lambda: self.window.current_tab_index == 1)
        self.app.processEvents()
        self.assertTrue(keyboard_in(view))
        self.assertFalse(keyboard_in(second))
        # The lighter native strip tells a click apart the same way.
        native = NativeTabStrip()
        clicked = []
        native.page_focus_requested.connect(clicked.append)
        native.insert_tab(0, "One")
        native.insert_tab(1, "Two")
        native._publish()
        native.bar.setCurrentIndex(1)  # From the keyboard: no request.
        native.bar.tabBarClicked.emit(0)
        self.assertEqual(clicked, [0])
        native.deleteLater()

    def _f6_to_the_tabs(self):
        """F6 from the address bar the way back round: to the tab strip."""
        from PyQt6.QtWidgets import QApplication

        window, view = self.window, self.strip.surface.view
        window.address_bar.focus_address()
        self.wait(
            lambda: QApplication.focusWidget() is window.address_bar.address_input
        )
        window.previous_pane_action.trigger()
        self.wait(lambda: view.isAncestorOf(QApplication.focusWidget()))

    def _press(self, key):
        self.js(
            "document.activeElement.dispatchEvent(new KeyboardEvent('keydown',"
            f" {{key: '{key}', bubbles: true, cancelable: true}}))"
        )

    def test_f6_lands_on_the_current_tab_and_the_arrows_go_on_from_it(self):
        # AI walk, round 18: once the arrows had moved along the tabs and the
        # keyboard had left the strip, F6 took it back to the tab the arrows
        # had reached, not the one you are on, so the next arrow seemed to
        # skip a tab. F6 lands on the current tab, along the top and down
        # the side, and the arrows move on from there.
        window = self.window
        window.activateWindow()
        for _ in range(3):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        window._switch_tab(1)
        self.wait(lambda: self.rendered()[1]["active"])
        ids = [record["id"] for record in self.rendered()]
        focused = "document.activeElement?.dataset?.id || ''"
        for side in (False, True):
            if side:
                window.set_side_tabs(True)
                self.wait(lambda: self.js("!!document.querySelector('.vertical')"))
            forward = "ArrowDown" if side else "ArrowRight"
            with self.subTest(side=side):
                self._f6_to_the_tabs()
                self.wait(lambda: self.js(focused) == ids[1])
                self._press(forward)
                self._press(forward)
                self.assertEqual(self.js(focused), ids[3])
                # The keyboard leaves the strip; F6 brings it back to the tab
                # you are on, and one arrow goes to the next.
                self._f6_to_the_tabs()
                self.assertEqual(self.js(focused), ids[1])
                self._press(forward)
                self.assertEqual(self.js(focused), ids[2])

    def test_the_tab_the_keyboard_is_on_shows_a_ring_in_every_look(self):
        # AI and design walks, round 18: F6 to the tabs showed no focus at
        # all. :focus-visible doesn't count a focus Steed gives the strip
        # from outside it (F6), and where it did show, a group's line or the
        # current tab's raised look (shadows too) drew over it. The tab the
        # keyboard is on wears an outline in the accent, after F6 and after
        # the arrows, grouped or not, in every style, along the top and down
        # the side; the others none.
        window = self.window
        window.activateWindow()
        for _ in range(2):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        window._set_tab_group_existing(1, "Reading")
        window._switch_tab(1)
        self.wait(lambda: self.js("!!document.querySelector('.tab.active.grouped')"))
        ringed = """(looks => {
          if (!document.getElementById('still')) {
            const s = document.createElement('style'); s.id = 'still';
            s.nonce = document.querySelector('style[nonce]').nonce;
            s.textContent = '* { transition: none !important; }';
            document.head.append(s);
          }
          for (const look of ['glass', 'frost', 'lumen'])
            document.documentElement.classList.toggle(look, looks.includes(look));
          const ring = el => {
            const s = getComputedStyle(el);
            return s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2;
          };
          const here = document.activeElement;
          return [here.classList.contains('tab') && ring(here),
            [...document.querySelectorAll('.tab')].filter(t => t !== here && ring(t)).length];
        })(%s)"""
        for position in ("top", "left"):
            for style in ("rounded", "pill", "underline", "boxed", "minimal"):
                preferences = LayoutPreferences()
                preferences.set_tabs({"position": position, "style": style})
                window.apply_layout(preferences)
                self.wait(
                    lambda style=style: (
                        f"style-{style}"
                        in self.js("document.getElementById('strip').className")
                    )
                )
                self._f6_to_the_tabs()
                self.wait(
                    lambda: self.js("!!document.activeElement?.matches('.active')")
                )
                for moved in (False, True):
                    if moved:  # On to the next tab, outside the group.
                        self._press("ArrowDown" if position == "left" else "ArrowRight")
                    for looks in (
                        [],
                        ["lumen"],
                        ["glass", "lumen"],
                        ["glass", "frost"],
                    ):
                        with self.subTest(
                            position=position, style=style, moved=moved, looks=looks
                        ):
                            self.assertEqual(
                                self.js(ringed % json.dumps(looks)), [True, 0]
                            )

    def test_drag_reorder_moves_the_window_tab(self):
        self.window._new_tab(url="about:blank", title="Second")
        self.window._new_tab(url="about:blank", title="Third")
        self.settle(3)
        moved = self.window.tabs[0]
        tab_id = self.rendered()[0]["id"]
        self.strip._command({"action": "move", "id": tab_id, "to": 2})
        self.assertIs(self.window.tabs[2], moved)
        self.wait(lambda: self.rendered()[2]["id"] == tab_id)

    def test_titles_icons_and_untrusted_text_render_as_text(self):
        # A strip-only tab: no page load can later replace this title.
        self.strip.insert_tab(self.strip.count(), "<img src=x onerror=alert(1)>")
        self.wait(lambda: self.rendered()[-1]["title"].startswith("<img"))
        self.assertEqual(self.js("document.querySelectorAll('.tab img').length"), 0)
        # One hover description (Steed's card), not a page tooltip as well.
        self.assertEqual(self.js("document.querySelectorAll('.tab[title]').length"), 0)
        described = "[...document.querySelectorAll('.tab')].map(n => n.getAttribute('aria-description')).join()"
        self.assertIn("<img", self.js(described))

    def test_one_tone_icons_get_a_backing_on_a_strip_of_their_tone(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap

        from ui.native_tab_strip import NativeTabStrip
        from ui.tab_strip import icon_tone

        def drawn(*colors):
            # A round logo on a clear background, in bands of these colours.
            pixmap = QPixmap(32, 32)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            for index, color in enumerate(colors):
                painter.setBrush(QColor(color))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(2 + index * 6, 2, 28 - index * 12, 28)
            painter.end()
            return QIcon(pixmap)

        github = drawn("#000000")
        self.assertEqual(icon_tone(github), "dark")
        self.assertEqual(icon_tone(drawn("#ffffff")), "light")
        self.assertEqual(icon_tone(drawn("#000000", "#e5484d")), "")
        self.assertEqual(icon_tone(QIcon()), "")
        # A strip-only tab: no page load can later replace its icon.
        self.strip.insert_tab(self.strip.count(), "GitHub")
        self.strip.set_tab_icon(self.strip.count() - 1, github)
        backed = (
            "[...document.querySelectorAll('.tab .favicon')].pop()"
            ".classList.contains('backed')"
        )
        dark = {"ink": "#e8edf6"}
        self.strip.set_chrome("#1e1e1e", True, palette=dark)
        self.wait(lambda: self.js(backed) is True)
        self.strip.set_chrome("#eef1f6", False, palette={"ink": "#202b40"})
        self.wait(lambda: self.js(backed) is False)
        # The lighter native strip does the same.
        native = NativeTabStrip()
        native.insert_tab(0, "GitHub")
        native.set_tab_icon(0, github)
        native.set_chrome("#1e1e1e", True, palette=dark)
        native._publish()
        shown = native.bar.tabIcon(0).pixmap(32, 32).toImage()
        self.assertEqual(shown.pixelColor(1, 16).name(), "#e8edf6")
        native.set_chrome("#eef1f6", False, palette={"ink": "#202b40"})
        native._publish()
        shown = native.bar.tabIcon(0).pixmap(32, 32).toImage()
        self.assertEqual(shown.pixelColor(1, 16).alpha(), 0)
        native.deleteLater()

    def test_a_tab_card_is_placed_under_the_tab_even_after_a_redraw(self):
        # Clicking a tab draws the strip again; the hover that started before
        # must measure the tab as it is now, not the replaced element (which
        # measures 0, 0 and put the card in the strip's corner).
        for number in range(3):
            self.strip.insert_tab(self.strip.count(), f"Tab {number}")
        self.wait(lambda: self.js("document.querySelectorAll('.tab').length") >= 3)
        hovered = []
        self.strip.tab_hovered.connect(lambda index, point: hovered.append(point))
        last = "[...document.querySelectorAll('.tab')].at(-1)"
        left = self.js(f"{last}.getBoundingClientRect().left")
        self.js(
            f"(() => {{ const tab = {last};"
            " tab.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));"
            # The strip is drawn again: the hovered element is replaced.
            " tab.replaceWith(tab.cloneNode(true)); return true; })()"
        )
        # The pointer isn't really over it (no :hover offscreen): no card at
        # the corner, and none at all is fine.
        end = time.monotonic() + 1.2
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        origin = self.strip.surface.view.mapToGlobal(
            self.strip.surface.view.rect().topLeft()
        )
        self.assertFalse([p for p in hovered if p.x() - origin.x() < left - 1], hovered)

    def test_a_tab_card_shows_only_with_the_pointer_on_a_tab_and_on_screen(self):
        # Third walk, round 18: after a tab's menu and the new group box, a
        # card ("New tab · steed:newta…") showed at the window's right edge,
        # cut off by the screen, with the pointer over the page: the strip's
        # page never saw the pointer leave while the menu held it, took it
        # to be on the tab still and asked for the card. A card shows only
        # while the pointer is really on the strip, and stays on the screen.
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QApplication

        window = self.window
        screen = QApplication.primaryScreen().availableGeometry()
        window.move(screen.topLeft())
        window.resize(screen.width(), 600)
        for _ in range(8):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        view = self.strip.surface.view
        self.wait(lambda: self.js("innerWidth") == view.width())
        # The pointer on the last tab wholly in sight, near the screen's edge.
        x, y, ident = self.js(
            "(t => { const b = t.getBoundingClientRect();"
            " return [Math.round(b.left + 20), Math.round(b.top + b.height / 2),"
            " t.dataset.id]; })([...document.querySelectorAll('.tab')]"
            ".filter(t => t.getBoundingClientRect().right < innerWidth - 30).at(-1))"
        )
        QCursor.setPos(view.mapToGlobal(QPoint(x, y)))
        self.wait(
            lambda: (
                getattr(window, "tab_preview", None) is not None
                and window.tab_preview.isVisible()
            )
        )
        card = window.tab_preview.geometry()
        self.assertTrue(screen.contains(card), (screen, card))
        # The pointer over the page; the strip's page asks for a card all
        # the same, as it did in the walk: none shows.
        QCursor.setPos(window.tab_container.mapToGlobal(QPoint(200, 200)))
        self.wait(lambda: not self.js("!!document.querySelector('.tab:hover')"))
        self.wait(lambda: not window.tab_preview.isVisible())  # It left.
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.strip._command({"action": "hover", "id": ident, "x": x - 20, "y": 40})
        self.assertFalse(window.tab_preview.isVisible())
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(window.tab_preview.isVisible())

    def test_many_tabs_keep_a_readable_width_scroll_and_can_be_searched(self):
        from ui.native_tab_strip import NativeTabStrip

        def shown(name, prop="hidden"):
            return self.js(f"document.getElementById('{name}').{prop}")

        widths = (
            "[...document.querySelectorAll('.tab:not(.pinned)')]"
            ".map(t => t.offsetWidth)"
        )
        titles = "[...document.querySelectorAll('.tab .title')].every(t => t.offsetWidth > 20)"
        # The tab search button (Chrome's) is there from the first tab, not
        # only once tabs overflow.
        self.assertFalse(shown("all-tabs"))
        # It says what it does: a bare chevron went unexplained (everyday
        # review, r11); a magnifier named Search tabs (design review).
        self.assertEqual(
            shown("all-tabs", "title"),
            "Search tabs (Ctrl+Shift+E) · tabs and commands: Ctrl+Shift+P",
        )
        self.assertEqual(shown("all-tabs", "getAttribute('aria-label')"), "Search tabs")
        # A dozen tabs: they shrink, keeping part of their titles.
        for number in range(11):
            self.strip.insert_tab(self.strip.count(), f"Hacker News {number}")
        self.wait(lambda: len(self.js(widths)) == 12)
        # (New tabs grow in from nothing: wait out that animation.)
        self.wait(lambda: min(self.js(widths)) >= 76)
        self.assertTrue(self.js(titles))
        # Far more than fit: never narrower than an icon and a few letters
        # (they were icons with a letter or two); the row scrolls instead.
        for number in range(11, 40):
            self.strip.insert_tab(self.strip.count(), f"Hacker News {number}")
        self.wait(lambda: len(self.js(widths)) == self.strip.count())
        self.wait(lambda: min(self.js(widths)) >= 76)
        self.assertTrue(self.js(titles))
        self.assertGreaterEqual(
            self.js("document.querySelector('.tab.active').offsetWidth"), 100
        )
        # Arrows either side scroll the row; the + stays in reach.
        self.wait(lambda: shown("scroll-forward") is False)
        self.wait(lambda: shown("scroll-back", "disabled") is True)
        self.wait(lambda: shown("new-end") is False)
        self.js("document.getElementById('scroll-forward').click()")
        self.wait(lambda: shown("tabs", "scrollLeft") > 0)
        self.wait(lambda: shown("scroll-back", "disabled") is False)
        # The tab search (Ctrl+Shift+E) finds any of them.
        with patch.object(self.window, "_open_palette") as palette:
            self.js("document.getElementById('all-tabs').click()")
            self.wait(lambda: palette.called)
        palette.assert_called_with("%")
        # Once they fit again, the arrows go; the search stays.
        while self.strip.count() > len(self.window.tabs):
            self.strip.remove_tab(self.strip.count() - 1)
        self.wait(lambda: shown("scroll-forward") is True)
        self.assertFalse(shown("all-tabs"))
        self.assertTrue(shown("new-end"))
        # The lighter native strip scrolls with its own arrows and searches too.
        native = NativeTabStrip()
        listed = []
        native.list_requested.connect(lambda: listed.append(True))
        native.list_button.click()
        self.assertEqual(listed, [True])
        self.assertEqual(
            native.list_button.accessibleName(), "List and search all tabs"
        )
        self.assertTrue(native.bar.usesScrollButtons())
        native.deleteLater()

    def test_a_new_window_shows_its_tabs_while_the_strip_loads(self):
        from PyQt6.QtGui import QColor

        # A new window's strip page takes a moment to load: meanwhile its
        # tabs are drawn plainly, never an empty band.
        window = BrowserWindow()
        self.addCleanup(window.close)
        window.resize(1000, 700)
        window.show()
        strip = window.tab_bar
        self.assertFalse(strip.surface.ready)
        self.assertIs(strip.surface.stack.currentWidget(), strip.surface.fallback)
        strip.set_chrome("#334455", True)
        strip._publish()
        self.assertTrue(strip.stand_in.isVisible())
        places = strip.stand_in.places()
        self.assertEqual(len(places), len(window.tabs))
        record, place = places[window.current_tab_index]
        self.assertTrue(place.width() >= 48 and place.height() > 0)
        drawn = strip.stand_in.grab().toImage()
        # The current tab joins the toolbar, in its colour.
        inside = drawn.pixelColor(place.left() + 4, place.center().y())
        self.assertEqual(inside.name(), QColor("#334455").name())
        # Once the page has drawn, it shows instead.
        self.wait(lambda: strip.surface.stack.currentWidget() is strip.surface.view)

    def test_a_middle_click_closes_the_tab_it_was_pressed_on(self):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        for number in range(5):
            self.window._new_tab(url="about:blank", title=f"Tab {number}")
        self.settle(len(self.window.tabs))
        # (New tabs grow in: wait until they have.)
        self.wait(lambda: self.js("document.getAnimations().length") == 0)
        others = list(self.window.tabs)
        target = others.pop(3)
        ident = self.rendered()[3]["id"]
        x, y = self.js(
            f"(b => [Math.round(b.left + b.width / 3), Math.round(b.top + b.height / 2)])"
            f"(document.querySelector('[data-id=\"{ident}\"]').getBoundingClientRect())"
        )
        proxy = self.strip.surface.view.focusProxy() or self.strip.surface.view
        point = QPoint(x, y)
        QTest.mouseMove(proxy, point)
        QTest.mousePress(proxy, Qt.MouseButton.MiddleButton, pos=point)
        self.wait(lambda: self.js("document.querySelector('.tab') !== null"))
        # Meanwhile a new tab arrives first in the row: the row doesn't move
        # under the pointer, and the tab pressed on is the one closed.
        arrived = self.window._new_tab(url="about:blank", index=0, return_tab=True)
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        left = self.js(
            f"document.querySelector('[data-id=\"{ident}\"]')"
            ".getBoundingClientRect().left"
        )
        self.assertLessEqual(left, x)
        QTest.mouseRelease(proxy, Qt.MouseButton.MiddleButton, pos=point)
        self.wait(lambda: target not in self.window.tabs)
        self.assertEqual(self.window.tabs, [arrived, *others])

    def test_narrow_background_tabs_have_no_close_button_and_scroll(self):
        # With 13 tabs in a 1280 px window a click near a background tab's
        # right edge hit its hover × and closed it, and titles shrank to one
        # letter before the row scrolled (everyday review, round 9). As in
        # Chrome: narrow background tabs show no × (the current tab keeps
        # its own), and tabs stop at a readable width, the row scrolling.
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest

        self.window.resize(1280, 800)
        for number in range(12):
            self.strip.insert_tab(self.strip.count(), f"Downloads page {number}")
        widths = (
            "[...document.querySelectorAll('.tab:not(.active)')]"
            ".map(t => Math.round(t.getBoundingClientRect().width))"
        )
        self.wait(lambda: len(self.js(widths)) == 12)
        self.wait(lambda: self.js("document.getAnimations().length") == 0)
        self.assertGreaterEqual(min(self.js(widths)), 96)
        self.wait(
            lambda: self.js(
                "document.getElementById('strip').classList.contains('overflowing')"
            )
        )
        # The pointer near a background tab's right edge: no × there.
        x, y, ident = self.js(
            "(t => { const b = t.getBoundingClientRect();"
            " return [Math.round(b.right - 9), Math.round(b.top + b.height / 2),"
            " t.dataset.id]; })(document.querySelectorAll('.tab:not(.active)')[1])"
        )
        proxy = self.strip.surface.view.focusProxy() or self.strip.surface.view
        QTest.mouseMove(proxy, QPoint(x, y))
        self.wait(
            lambda: self.js("document.querySelector('.tab:hover')?.dataset.id") == ident
        )
        self.assertFalse(
            self.js(
                f"(e => !!e.closest('.close'))(document.elementFromPoint({x}, {y}))"
            )
        )
        self.assertGreater(
            self.js(
                "document.querySelector('.tab:hover .title').getBoundingClientRect()"
                ".width"
            ),
            40,
        )
        # The current tab keeps its ×.
        self.assertEqual(
            self.js(
                "(c => [getComputedStyle(c).display, getComputedStyle(c).visibility])"
                "(document.querySelector('.tab.active .close'))"
            ),
            ["grid", "visible"],
        )

    def test_background_tabs_show_their_close_button_as_in_chrome(self):
        # A click on the empty end of the Ad blocking tab, meant to pick it,
        # hit its × (shown only under the pointer) and closed it; "the tabs
        # slid and I closed a different tab" (everyday review, round 10). As
        # in Chrome a tab wide enough shows its × all the time.
        self.assertEqual(CHOICES["close_button"][1], "always")
        for number in range(3):
            self.strip.insert_tab(self.strip.count(), f"Ad blocking {number}")
        self.wait(lambda: len(self.rendered()) == 4)
        self.wait(lambda: self.js("document.getAnimations().length") == 0)
        shown = self.js(
            "[...document.querySelectorAll('.tab:not(.active):not(:hover) .close')]"
            ".map(c => getComputedStyle(c).visibility === 'visible'"
            " && c.getBoundingClientRect().width > 0)"
        )
        self.assertEqual(shown, [True, True, True])

    def test_a_new_current_tab_scrolls_into_view_once_it_has_grown_in(self):
        # With the row scrolling, a new tab at the end was scrolled to while
        # it was still growing in from nothing: once grown, it was out of
        # sight past the row's end.
        self.window.resize(1280, 800)
        for _ in range(14):
            self.window._new_tab(url="about:blank")
            self.wait(lambda: self.js("document.getAnimations().length") == 0)
        self.settle(len(self.window.tabs))
        self.wait(
            lambda: self.js(
                "document.getElementById('strip').classList.contains('overflowing')"
            )
        )
        shown = (
            "(l => { const a = document.querySelector('.tab.active')"
            ".getBoundingClientRect(), b = l.getBoundingClientRect();"
            " return a.left >= b.left - 1 && a.right <= b.right + 1; })"
            "(document.getElementById('tabs'))"
        )
        self.wait(lambda: self.js(shown))

    def test_after_closing_by_mouse_the_others_keep_their_widths(self):
        # Enough to shrink them, not so many they reach their narrowest.
        for number in range(8):
            self.strip.insert_tab(self.strip.count(), f"Hacker News {number}")
        widths = (
            "[...document.querySelectorAll('.tab:not(.active)')]"
            ".map(t => Math.round(t.getBoundingClientRect().width))"
        )
        self.wait(lambda: len(self.js(widths)) == 8 and min(self.js(widths)) > 76)
        self.wait(lambda: len(set(self.js(widths))) == 1)
        self.assertLess(self.js(widths)[0], 200)
        before = self.js(widths)[0]
        # Closed with its × (the strip removes it when the window says so).
        self.strip.tab_close_requested.connect(self.strip.remove_tab)
        self.js(
            "[...document.querySelectorAll('.tab:not(.active)')].at(-1)"
            ".querySelector('.close').click()"
        )
        self.wait(lambda: len(self.js(widths)) == 7)
        self.assertEqual(set(self.js(widths)), {before})
        # Once the pointer leaves the strip, they share the room again.
        self.js("document.dispatchEvent(new MouseEvent('mouseleave'))")
        self.wait(lambda: min(self.js(widths)) > before)

    def test_closes_with_the_pointer_on_the_strip_keep_the_widths(self):
        # The others kept their widths only after a × or middle-click: Ctrl+W
        # with the pointer on the strip, or the current tab's own ×, let the
        # row slide under the pointer (everyday review, round 10).
        for number in range(8):
            self.window._new_tab(url="about:blank", title=f"Hacker News {number}")
        self.settle(len(self.window.tabs))
        widths = (
            "[...document.querySelectorAll('.tab')]"
            ".map(t => Math.round(t.getBoundingClientRect().width))"
        )
        self.wait(lambda: self.js("document.getAnimations().length") == 0)
        self.wait(lambda: len(set(self.js(widths)[:-1])) == 1)
        before = self.js(widths)[0]
        self.assertLess(before, 200)
        self.js("document.dispatchEvent(new MouseEvent('mousemove')); true")
        # Ctrl+W: the window closes the current tab.
        count = len(self.window.tabs)
        self.window._close_tab(self.window.current_tab_index)
        self.wait(lambda: len(self.js(widths)) == count - 1)
        self.wait(lambda: self.js("document.getAnimations().length") == 0)
        self.assertEqual(set(self.js(widths)), {before})
        # The current tab's own ×.
        self.js("document.querySelector('.tab.active .close').click(); true")
        self.wait(lambda: len(self.js(widths)) == count - 2)
        self.wait(lambda: self.js("document.getAnimations().length") == 0)
        self.assertEqual(set(self.js(widths)), {before})
        # Once the pointer is anywhere off the strip (even with no
        # mouseleave in the strip: one went missing after a hover card),
        # they share the room again.
        from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent
        from PyQt6.QtWidgets import QApplication

        page = self.window.tabs[self.window.current_tab_index]
        inside = QPoint(page.width() // 2, page.height() // 2)
        QApplication.sendEvent(
            page,
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(inside),
                QPointF(page.mapToGlobal(inside)),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        self.wait(lambda: min(self.js(widths)) > before)

    def test_every_appearance_renders(self):
        for key, (choices, _) in CHOICES.items():
            for choice in choices:
                with self.subTest(key=key, choice=choice):
                    preferences = LayoutPreferences()
                    preferences.set_tabs({key: choice})
                    self.window.apply_layout(preferences)
                    if key in ("position", "style", "size", "overflow"):
                        expected = f"{key if key != 'position' else 'pos'}-{choice}"
                        self.wait(
                            lambda expected=expected: (
                                expected
                                in self.js("document.getElementById('strip').className")
                            )
                        )
                    self.assertGreaterEqual(len(self.rendered()), 1)
        preferences = LayoutPreferences()
        preferences.set_tabs({"position": "left", "vertical_width": 300})
        self.window.apply_layout(preferences)
        self.assertEqual(self.strip.width(), 300)

    def test_the_current_tab_shows_its_groups_colour_in_every_look(self):
        window = self.window
        window._new_tab(url="about:blank")
        window._new_tab(url="about:blank")
        window._set_tab_group_existing(1, "News")
        window._set_tab_group_existing(2, "News")
        window._switch_tab(1)
        self.wait(lambda: self.js("!!document.querySelector('.tab.active.grouped')"))
        # Whether the current tab's first shadow is its group's colour (with
        # transitions off, so no half-way value is read).
        marked = """(looks => {
          if (!document.getElementById('still')) {
            const s = document.createElement('style'); s.id = 'still';
            s.nonce = document.querySelector('style[nonce]').nonce;
            s.textContent = '* { transition: none !important; }';
            document.head.append(s);
          }
          for (const look of ['glass', 'frost', 'lumen'])
            document.documentElement.classList.toggle(look, looks.includes(look));
          const tab = document.querySelector('.tab.active.grouped');
          const probe = document.createElement('i');
          probe.style.color = tab.style.getPropertyValue('--group');
          document.body.append(probe);
          const colour = getComputedStyle(probe).color;
          probe.remove();
          return getComputedStyle(tab).boxShadow.startsWith(colour);
        })(%s)"""
        for position in ("top", "left", "bottom"):
            for style in ("rounded", "pill"):
                preferences = LayoutPreferences()
                preferences.set_tabs({"position": position, "style": style})
                self.window.apply_layout(preferences)
                self.wait(
                    lambda style=style: (
                        f"style-{style}"
                        in self.js("document.getElementById('strip').className")
                    )
                )
                for looks in ([], ["lumen"], ["glass", "lumen"], ["glass", "frost"]):
                    with self.subTest(position=position, style=style, looks=looks):
                        self.assertTrue(self.js(marked % json.dumps(looks)))

    def test_a_group_chip_wears_the_themes_colours_and_shows_when_folded(self):
        # Everyday review, round 8: the chip was a flat block of blue, and a
        # folded group showed only a count.
        window = self.window
        window._new_tab(url="about:blank")
        window._new_tab(url="about:blank")
        window._set_tab_group_existing(1, "Headphones")
        window._set_tab_group_existing(2, "Headphones")
        chip = "document.querySelector('.group-chip')"
        self.wait(lambda: self.js(f"!!{chip}"))
        look = (
            "(c => { const s = getComputedStyle(c); return [s.color,"
            " s.backgroundColor, getComputedStyle(document.body).color,"
            " c.querySelector('.group-count')?.textContent ?? '',"
            " getComputedStyle(c, '::after').content, s.boxShadow]; })"
            f"({chip})"
        )
        text, fill, ink, count, arrow, _ = self.js(look)
        self.assertEqual(text, ink)  # The strip's own text colour, not white.
        # A tint, not a block (color-mix gives "color(srgb … / 0.2)").
        self.assertRegex(fill, r"/ 0\.\d+\)$|, 0\.\d+\)$")
        self.assertEqual((count, arrow), ("", "none"))
        group = window.tab_manager.ensure_group("Headphones")
        window.toggle_group(group.group_id)
        self.wait(lambda: self.js(f"{chip}.getAttribute('aria-expanded')") == "false")
        _, _, _, count, arrow, shadow = self.js(look)
        self.assertEqual(count, "2 tabs")
        self.assertEqual(arrow, '"▸"')
        self.assertNotEqual(shadow, "none")  # Its tabs, stacked behind it.
        self.assertIn("click to show them", self.js(f"{chip}.title"))

    def test_the_current_tab_has_one_selected_look_raised_without_a_glow(self):
        # Everyday review, round 8: in dark mode the selected tab barely
        # stood out; design review: an accent glow on the current tab and a
        # tint on grouped tabs were two "selected" looks competing. One look:
        # the current tab raised (its fill, or Lumen's lit capsule, and the
        # first elevation), no accent line or glow, in every look and in the
        # dark; a grouped one keeps its group's colour first.
        window = self.window
        window._new_tab(url="about:blank")
        window._new_tab(url="about:blank")
        window._switch_tab(1)
        self.wait(lambda: self.js("!!document.querySelector('.tab.active')"))
        looked = """((looks, grouped) => {
          if (!document.getElementById('still')) {
            const s = document.createElement('style'); s.id = 'still';
            s.nonce = document.querySelector('style[nonce]').nonce;
            s.textContent = '* { transition: none !important; }';
            document.head.append(s);
          }
          for (const look of ['glass', 'frost', 'lumen', 'native-dark'])
            document.documentElement.classList.toggle(look, looks.includes(look));
          const colour = value => {
            const probe = document.createElement('i'); probe.style.color = value;
            document.body.append(probe);
            const found = getComputedStyle(probe).color; probe.remove(); return found;
          };
          const tab = document.querySelector('.tab.active');
          const other = document.querySelector('.tab:not(.active)');
          const accent = colour(getComputedStyle(tab).getPropertyValue('--tab-accent'));
          const shadow = getComputedStyle(tab).boxShadow;
          const lit = document.getElementById('lit');
          const raised = getComputedStyle(tab).backgroundColor !== getComputedStyle(other).backgroundColor
            || (looks.includes('lumen') && !!lit && !lit.hidden && lit.offsetTop === tab.offsetTop)
            || /rgba?\\(0, 0, 0/.test(shadow);
          return [shadow.includes(accent), raised,
                  !grouped || shadow.startsWith(colour(tab.style.getPropertyValue('--group')))];
        })(%s, %s)"""
        for grouped in (False, True):
            if grouped:
                window._set_tab_group_existing(1, "News")
                window._set_tab_group_existing(2, "News")
                # A colour of its own (an automatic first one is the accent).
                news = window.tab_manager.ensure_group("News")
                window.set_group_color(news.group_id, "green")
                window._switch_tab(1)
                self.wait(
                    lambda: self.js("!!document.querySelector('.tab.active.grouped')")
                )
            for looks in ([], ["lumen"], ["glass", "lumen"], ["glass", "frost"]):
                for dark in (False, True):
                    with self.subTest(looks=looks, grouped=grouped, dark=dark):
                        shown = json.dumps([*looks, *(["native-dark"] if dark else [])])
                        self.assertEqual(
                            self.js(looked % (shown, json.dumps(grouped))),
                            [False, True, True],
                        )

    def test_pinned_tabs_stay_first_render_compact_and_persist(self):
        window = self.window
        window._new_tab(url="about:blank", title="Second")
        window._new_tab(url="about:blank", title="Third")
        third = window.tabs[2]
        window._set_pinned(third, True)
        self.assertIs(window.tabs[0], third)
        self.wait(lambda: self.rendered()[0]["pinned"])
        self.assertEqual(self.rendered()[0]["title"], "")
        # New tabs opened from a pinned tab land after the pinned block.
        window._switch_tab(0)
        window._new_tab(url="about:blank")
        self.assertIs(window.tabs[0], third)
        self.assertFalse(window.tabs[1].pinned)
        # Drags keep each tab within its own block.
        ordinary = self.rendered()[2]["id"]
        self.strip._command({"action": "move", "id": ordinary, "to": 0})
        self.assertIs(window.tabs[0], third)
        window._set_tab_group_existing(0, "Work")
        self.assertIsNone(third.group)
        saved = window.tab_manager.get_saved_tabs()
        self.assertTrue(saved[0].pinned)
        self.assertFalse(any(state.pinned for state in saved[1:]))
        window._set_pinned(third, False)
        self.assertFalse(window.tab_manager.get_saved_tabs()[0].pinned)

    def test_dragging_the_side_grip_resizes_and_saves_the_width(self):
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        from browser.layout_preferences import preferences_from_config

        preferences = LayoutPreferences()
        preferences.set_tabs({"position": "right", "vertical_width": 240})
        self.window.profile_manager.registry.commit_layout(preferences)
        grip = self.strip.grip
        self.assertTrue(grip.isVisibleTo(self.strip))

        def mouse(kind, x, buttons):
            point = QPointF(x, 10)
            return QMouseEvent(
                kind,
                point,
                point,
                Qt.MouseButton.LeftButton,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )

        held = Qt.MouseButton.LeftButton
        grip.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, 500, held))
        # On the right edge, dragging left widens the tabs.
        grip.mouseMoveEvent(mouse(QEvent.Type.MouseMove, 440, held))
        self.assertEqual(self.strip.width(), 300)
        grip.mouseMoveEvent(mouse(QEvent.Type.MouseMove, -2000, held))
        self.assertEqual(self.strip.width(), 480)
        grip.mouseReleaseEvent(
            mouse(QEvent.Type.MouseButtonRelease, -2000, Qt.MouseButton.NoButton)
        )
        saved = preferences_from_config(self.window.config)
        self.assertEqual(saved.tabs["vertical_width"], 480)
        self.assertEqual(saved.tabs["position"], "right")
        top = LayoutPreferences()
        self.window.profile_manager.registry.commit_layout(top)
        self.assertFalse(grip.isVisibleTo(self.strip))

    def test_side_tabs_dragged_narrow_snap_to_a_rail_of_site_icons(self):
        # Side tabs stopped at about 155 px: no icon-only mode (design
        # review, a Must). Dragged under 120 px they snap to a 56 px rail of
        # site icons (titles in the hover card), kept as the width; dragged
        # out again, the narrowest tabs with titles.
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        from browser.layout_preferences import preferences_from_config
        from browser.tab_appearance import RAIL_WIDTH, TAB_WIDTH_RANGE

        window = self.window
        window._new_tab(url="about:blank")
        window._new_tab(url="about:blank")
        window._set_tab_group_existing(1, "News")
        preferences = LayoutPreferences()
        preferences.set_tabs({"position": "left", "vertical_width": 240})
        window.profile_manager.registry.commit_layout(preferences)
        grip = self.strip.grip

        def mouse(kind, x, buttons):
            point = QPointF(x, 10)
            return QMouseEvent(
                kind,
                point,
                point,
                Qt.MouseButton.LeftButton,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )

        def drag(to):
            held = Qt.MouseButton.LeftButton
            grip.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, 500, held))
            grip.mouseMoveEvent(mouse(QEvent.Type.MouseMove, 500 + to, held))
            grip.mouseReleaseEvent(
                mouse(QEvent.Type.MouseButtonRelease, 500 + to, Qt.MouseButton.NoButton)
            )

        look = (
            "JSON.stringify([...document.querySelectorAll('.tab')].map(t => {"
            " const icon = t.querySelector('.favicon').getBoundingClientRect();"
            " return [getComputedStyle(t.querySelector('.title')).display,"
            " Math.round(icon.left + icon.width / 2 - innerWidth / 2)]; }))"
        )
        drag(-100)  # 140 px: still tabs with titles, at their narrowest.
        self.assertEqual(self.strip.width(), TAB_WIDTH_RANGE[0])
        drag(-60)  # Under 120: the rail.
        self.assertEqual(self.strip.width(), RAIL_WIDTH)
        saved = preferences_from_config(window.config)
        self.assertEqual(saved.tabs["vertical_width"], RAIL_WIDTH)
        self.wait(lambda: json.loads(self.js(look))[0][0] == "none")
        for display, offset in json.loads(self.js(look)):
            self.assertEqual(display, "none")  # Icons alone...
            self.assertLessEqual(abs(offset), 2)  # ...in the middle of the rail.
        # A group: a bar of its colour, no name.
        chip = self.js(
            "(c => [getComputedStyle(c).fontSize, getComputedStyle(c, '::before')"
            ".backgroundColor])(document.querySelector('.group-chip'))"
        )
        self.assertEqual(chip[0], "0px")
        self.assertNotEqual(chip[1], "rgba(0, 0, 0, 0)")
        # Dragged out again: the narrowest tabs with titles.
        drag(200)
        self.assertGreaterEqual(self.strip.width(), TAB_WIDTH_RANGE[0])
        self.wait(lambda: json.loads(self.js(look))[0][0] != "none")

    def test_the_tab_search_button_is_a_magnifier_that_names_the_palette(self):
        # The strip's ⌄ said "collapse" and opened tab search unexplained,
        # and the palette was found only by accident (design reviews): a
        # magnifier named "Search tabs", its tip naming the palette's key;
        # side tabs show the words and the key.
        from browser.layout_preferences import LayoutPreferences

        button = "document.getElementById('all-tabs')"
        self.wait(lambda: "Ctrl+Shift+P" in self.js(f"{button}.title"))
        self.assertEqual(self.js(f"{button}.getAttribute('aria-label')"), "Search tabs")
        self.assertEqual(
            self.js(f"{button}.title"),
            "Search tabs (Ctrl+Shift+E) · tabs and commands: Ctrl+Shift+P",
        )
        self.assertTrue(self.js(f"!!{button}.querySelector('svg circle')"))
        shown = f"getComputedStyle({button}.querySelector('.label')).display"
        self.assertEqual(self.js(shown), "none")  # Along the top: the icon.
        preferences = LayoutPreferences()
        preferences.set_tabs({"position": "left"})
        self.window.profile_manager.registry.commit_layout(preferences)
        self.wait(lambda: self.js(shown) != "none")
        self.assertEqual(
            self.js(f"{button}.innerText.replace(/\\s+/g, ' ').trim()"),
            "Search tabs Ctrl+Shift+E",
        )
        with patch.object(self.window, "_open_palette") as opened:
            self.js(f"{button}.click(); true")
            self.wait(lambda: opened.called)
        self.assertEqual(opened.call_args.args, ("%",))

    def test_tabs_at_rest_read_at_4_5_to_1_on_any_strip_colour(self):
        # Inactive tab text was low contrast against the strip's photo
        # colours (design review): at least 4.5:1 on the strip's colour and
        # the light behind it, whatever they are.
        window = self.window
        window._new_tab(url="about:blank")
        window._new_tab(url="about:blank")
        window._switch_tab(0)
        measure = """(() => {
          const rgb = value => { const i = document.createElement('i'); i.style.color = value;
            document.body.append(i); const c = getComputedStyle(i).color; i.remove();
            const n = c.replace('srgb', '').match(/[\\d.]+/g).map(Number);
            return c.startsWith('color(') ? n.slice(0, 3).map(x => x * 255) : n.slice(0, 3); };
          const lum = c => c.map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; })
            .reduce((s, x, i) => s + x * [.2126, .7152, .0722][i], 0);
          const ratio = (a, b) => { const [h, l] = [lum(a), lum(b)].sort((x, y) => y - x); return (h + .05) / (l + .05); };
          const root = getComputedStyle(document.documentElement);
          const behind = [root.getPropertyValue('--strip-bg'), root.getPropertyValue('--light-base')]
            .map(v => v.trim()).filter(v => v && v !== 'transparent');
          const tabs = [...document.querySelectorAll('.tab:not(.active):not(.pinned)')];
          return Math.min(...tabs.flatMap(t => behind.map(b => ratio(rgb(getComputedStyle(t).color), rgb(b)))));
        })()"""
        for toolbar, dark in (
            ("#8094ad", False),
            ("#c9b28f", False),
            ("#3a4a5e", True),
            ("#5b6f86", True),
        ):
            with self.subTest(toolbar=toolbar, dark=dark):
                palette = {
                    "ink": "#e8edf6" if dark else "#202b40",
                    "muted": "#5d6c83" if dark else "#a6b3c8",  # Poor on purpose.
                    "border": "#888888",
                    "hover": "#999999",
                    "accent": "#355ed6",
                    "strip": toolbar,
                }
                self.strip.set_chrome(toolbar, dark, palette=palette)
                # The window's light, in the same colours, with a glow of the
                # accent over it.
                self.strip.set_light(
                    {
                        "base": toolbar,
                        "glows": [[0.2, 0.0, 0.4, "#33355ed6"]] * 3,
                        "origin": [0, 0],
                        "size": [1000, 700],
                        "motion": False,
                    }
                )
                self.wait(
                    lambda toolbar=toolbar: (
                        self.js(
                            "getComputedStyle(document.documentElement)"
                            ".getPropertyValue('--strip-bg').trim()"
                        )
                        == toolbar
                    )
                )
                self.wait(lambda: self.js(measure) >= 4.5, timeout=3)

    def test_tabs_slide_into_place_and_a_closed_one_shrinks_away(self):
        # Closing and reordering snapped (design review): the tabs slide to
        # their new places in the motion tokens' time and a closed tab
        # shrinks away where it was; with less motion, nothing moves.
        from PyQt6.QtTest import QTest

        window = self.window
        for _ in range(3):
            window._new_tab(url="about:blank")
        self.settle(len(window.tabs))
        self.wait(
            lambda: self.js("document.documentElement.classList.contains('motion')")
        )
        self.js(
            "window.__moves = []; const original = Element.prototype.animate;"
            " Element.prototype.animate = function (frames, options) {"
            " window.__moves.push([this.className, JSON.stringify(frames),"
            " options.duration]); return original.call(this, frames, options); }; true"
        )
        moved = (
            "window.__moves.filter(m => m[0].split(' ').includes('tab')"
            " && m[1].includes('translate'))"
        )
        window._close_tab(1)
        self.wait(lambda: len(self.js(moved)) > 0)
        self.assertEqual(self.js(f"{moved}[0][2]"), 190)  # --motion-popover.
        self.wait(lambda: self.js("window.__moves.some(m => m[0] === 'tab-ghost')"))
        self.assertEqual(
            self.js("window.__moves.find(m => m[0] === 'tab-ghost')[2]"), 160
        )  # --motion-exit.
        # The ghost is no tab: it doesn't count as one, and goes.
        self.settle(len(window.tabs))
        self.wait(lambda: not self.js("!!document.querySelector('.tab-ghost')"))
        # A tab moved: the others slide.
        self.js("window.__moves = []; true")
        first = self.rendered()[0]["id"]
        self.strip._command({"action": "move", "id": first, "to": 2})
        self.wait(lambda: len(self.js(moved)) > 0)
        # Less motion (Motion: Minimal): none.
        window.config.set("visual_effects", "minimal")
        window.apply_dark_mode()
        self.strip.set_light({**self.strip.chrome["light"], "motion": False})
        self.wait(
            lambda: not self.js("document.documentElement.classList.contains('motion')")
        )
        self.js("window.__moves = []; true")
        window._close_tab(0)
        self.settle(len(window.tabs))
        QTest.qWait(300)
        self.assertEqual(self.js(f"{moved}.length"), 0)
        self.assertFalse(self.js("window.__moves.some(m => m[0] === 'tab-ghost')"))

    def test_the_new_tab_button_is_a_real_button_with_a_plus(self):
        # In side tabs "New tab" read as plain text (design review): a +
        # icon in a small box, its words, and a hover.
        from browser.layout_preferences import LayoutPreferences

        preferences = LayoutPreferences()
        preferences.set_tabs({"position": "left"})
        self.window.profile_manager.registry.commit_layout(preferences)
        button = "document.getElementById('new-inline')"
        self.wait(
            lambda: self.js(
                f"!!{button} && {button}.isConnected && !!document.querySelector"
                "('.strip.vertical') && getComputedStyle("
                f"{button}.querySelector('.label')).display === 'block'"
                # Laid out down the side: while the strip moves there it is
                # briefly a short column, too short for the tabs, where the
                # button is hidden (the New tab at the foot stands in).
                f" && getComputedStyle({button}).visibility === 'visible'"
            )
        )
        self.assertTrue(self.js(f"!!{button}.querySelector('svg.plus path')"))
        self.assertEqual(self.js(f"{button}.innerText.trim()"), "New tab")
        self.assertNotEqual(
            self.js(
                f"getComputedStyle({button}.querySelector('.plus')).borderTopWidth"
            ),
            "0px",
        )

    def test_tab_right_click_menu_is_an_html_popup(self):
        from PyQt6.QtCore import QPoint

        window = self.window
        before = len(window.tabs)
        window._show_tab_menu(0, window.mapToGlobal(QPoint(40, 40)))
        popup = window._html_menu
        self.assertIsNotNone(popup)
        self.assertTrue(popup.context_menu)
        self.wait(lambda: popup.surface.ready and popup.entries)
        labels = {action.text(): token for token, action in popup.entries.items()}
        self.assertIn("Duplicate", labels)
        self.assertIn("Pin tab", labels)
        self.assertTrue(
            self.js_in(popup.surface, "document.querySelector('footer').hidden")
        )
        popup.command(
            {
                "context": popup.context,
                "sequence": 1,
                "action": "activate",
                "id": labels["Duplicate"],
                "x": 10,
                "y": 10,
            }
        )
        self.assertEqual(len(window.tabs), before + 1)
        self.wait(lambda: window._html_menu is None)

    def test_page_right_click_menu_copies_and_pastes_through_html(self):
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        from PyQt6.QtWidgets import QApplication

        # A fresh tab, so a still-loading welcome page cannot replace the fixture.
        tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            '<input id=f value="menu copy" style="position:absolute;left:20px;'
            'top:20px;width:300px;height:30px"><input id=g style="position:absolute;'
            'left:20px;top:80px;width:300px;height:30px">'
        )

        def page(code):
            results = []
            tab.page().runJavaScript(code, results.append)
            self.wait(lambda: bool(results))
            return results[0]

        self.wait(lambda: bool(loaded))
        self.wait(lambda: page("!!document.getElementById('g')"))
        target = tab.focusProxy() or tab

        def choose(point, label):
            QTest.mouseClick(
                target,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                point,
            )
            self.wait(lambda: self.window._html_menu is not None)
            popup = self.window._html_menu
            self.wait(lambda: popup.surface.ready and popup.entries)
            names = {a.text().replace("&", ""): t for t, a in popup.entries.items()}
            self.assertIn("Inspect", names)
            popup.command(
                {
                    "context": popup.context,
                    "sequence": 1,
                    "action": "activate",
                    "id": names[label],
                    "x": 10,
                    "y": 10,
                }
            )
            self.wait(lambda: self.window._html_menu is None)

        page(
            "document.getElementById('f').focus(); document.getElementById('f').select(); true"
        )
        choose(QPoint(60, 35), "Copy")
        self.wait(lambda: QApplication.clipboard().text() == "menu copy")
        page("document.getElementById('g').focus(); true")
        choose(QPoint(60, 95), "Paste")
        self.wait(lambda: page("document.getElementById('g').value") == "menu copy")

    def test_the_page_menu_starts_with_the_browsers_usual_items(self):
        # The page menu was mostly the agent's items plus Inspect: no Print,
        # Select All or Save As, and three agent entries over a selection
        # (round 9 reviews). As in Chrome: the usual items first, Copy over a
        # selection and Copy Link Address over a link, and the agent's items
        # together under one Ask Agent ▸.
        from PyQt6.QtCore import QPoint, Qt, QUrl
        from PyQt6.QtTest import QTest

        tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            '<p id=t style="position:absolute;left:20px;top:0;font-size:30px">'
            "Plain words here</p><a href='https://example.com/x' style='position:"
            "absolute;left:20px;top:120px;font-size:30px'>A link</a>",
            QUrl("https://doc.test/"),
        )
        self.wait(lambda: bool(loaded))
        target = tab.focusProxy() or tab

        def menu_at(point):
            QTest.mouseClick(
                target,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                point,
            )
            self.wait(lambda: self.window._html_menu is not None)
            popup = self.window._html_menu
            self.wait(lambda: popup.surface.ready and popup.entries)
            shown = self.js_in(
                popup.surface,
                "[...document.querySelectorAll('nav > *')].map(n => n.tagName === 'HR'"
                " ? '---' : n.querySelector('.label').textContent)",
            )
            submenus = {
                a.text(): [b.text() for b in a.menu().actions() if not b.isSeparator()]
                for a in popup.entries.values()
                if a.menu() is not None
            }
            popup.close()
            self.wait(lambda: self.window._html_menu is None)
            return shown, submenus

        page, submenus = menu_at(QPoint(600, 400))
        self.assertEqual(
            [item for item in page if item != "---"],
            [
                "Back",
                "Forward",
                "Reload",
                "Save page as…",
                "Print…",
                "Select all",
                "Ask agent",
                "View page source",
                "Inspect",
            ],
        )
        self.assertEqual(
            submenus["Ask agent"],
            [
                "About this page",
                "Fill a form on this page",
                "Extract this",
                "Watch this page…",
            ],
        )
        self.js_in(
            type("Surface", (), {"page": tab.page()}),
            "getSelection().selectAllChildren(document.getElementById('t')); true",
        )
        selection, submenus = menu_at(QPoint(60, 46))
        self.assertEqual(selection[0], "Copy")
        self.assertTrue(selection[1].startswith("Search "))
        self.assertIn("Ask agent", selection)
        self.assertEqual(submenus["Ask agent"][0], "About selection")
        self.assertNotIn("Back", selection)
        self.js_in(
            type("Surface", (), {"page": tab.page()}),
            "getSelection().removeAllRanges(); true",
        )
        link, submenus = menu_at(QPoint(40, 150))
        self.assertEqual(
            [item for item in link if item != "---"][:6],
            [
                "Open link in new tab",
                "Open link in new window",
                "Open link in incognito window",
                "Open link in container",
                "Save link as…",
                "Copy link address",
            ],
        )
        # The profile's containers (browser/containers.py), as in Firefox.
        self.assertEqual(
            submenus["Open link in container"][:4],
            ["Personal", "Work", "Banking", "Shopping"],
        )
        self.assertNotIn("Back", link)
        self.assertEqual(submenus["Ask agent"][0], "About this link")

    def test_open_link_in_incognito_window(self):
        # The link menu lacked it (everyday review, round 10). As in Chrome:
        # the link opens in an incognito window, a new one or, when one is
        # open, a new tab there.
        from PyQt6.QtCore import QPoint, Qt, QUrl
        from PyQt6.QtTest import QTest

        tab = self.window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            "<a href='https://example.com/private' style='position:absolute;"
            "left:20px;top:20px;font-size:30px'>A link</a>",
            QUrl("https://doc.test/"),
        )
        self.wait(lambda: bool(loaded))
        target = tab.focusProxy() or tab
        QTest.mouseClick(
            target,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(40, 45),
        )
        self.wait(lambda: self.window._html_menu is not None)
        popup = self.window._html_menu
        self.wait(lambda: popup.surface.ready and popup.entries)
        item = next(
            a
            for a in popup.entries.values()
            if a.text() == "Open link in incognito window"
        )
        popup.close()
        item.trigger()
        incognito = next(
            w
            for w in self.window._child_windows
            if w.profile_manager.current_profile_name == "search"
        )
        self.addCleanup(incognito.close)
        self.wait(
            lambda: (
                incognito.tabs
                and incognito._tab_url(incognito.tabs[-1])
                == "https://example.com/private"
            )
        )
        count = len(incognito.tabs)
        # Again: a new tab in that window, not another window.
        self.assertIs(
            self.window.open_in_incognito("https://example.com/two"), incognito
        )
        self.assertEqual(len(incognito.tabs), count + 1)
        self.assertIs(incognito.tabs[incognito.current_tab_index], incognito.tabs[-1])

    def js_in(self, surface, code):
        results = []
        surface.page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def test_context_menu_duplicate_and_close_others(self):
        self.window._new_tab(url="about:blank", title="Second")
        self.window._new_tab(url="about:blank", title="Third")
        target = self.window.tabs[1]
        self.window._duplicate_tab(target)
        self.assertEqual(len(self.window.tabs), 4)
        self.window._close_tabs_except(target)
        self.assertEqual(self.window.tabs, [target])
        self.window._new_tab(url="about:blank")
        self.window._new_tab(url="about:blank")
        self.window._close_tabs_after(target)
        self.assertEqual(self.window.tabs, [target])


if __name__ == "__main__":
    unittest.main()
