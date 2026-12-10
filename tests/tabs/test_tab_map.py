"""The tab map: opening and closing it, going to a tab, making and joining
groups by dropping (the drop code; the harness can't drag), the keyboard's
way of moving, and your agent's suggested groups."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, pyqtSignal
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.menus.command_palette import menu_commands
from browser.window.browser_window import BrowserWindow

PAGES = [
    ("Lisbon travel guide - Lonely Planet", "https://www.lonelyplanet.com/lisbon"),
    ("Hotels in Lisbon - Booking.com", "https://www.booking.com/city/lisbon.html"),
    ("Flights to Lisbon - Google Flights", "https://www.google.com/travel/flights"),
    ("Sony WH-1000XM5 review - RTINGS.com", "https://www.rtings.com/headphones/sony"),
    ("Bose QC Ultra vs Sony WH-1000XM5 - RTINGS.com", "https://www.rtings.com/compare"),
    ("Weather forecast", "https://weather.example.com/"),
]


class FakeOnce(QObject):
    """Stands in for a quick question to your agent."""

    answered = pyqtSignal(str)
    failed = pyqtSignal(str)
    used = pyqtSignal(dict)
    asked = []

    def __init__(self, command, prompt, parent=None):
        super().__init__(parent)
        FakeOnce.asked.append(prompt)
        self.stopped = False

    def stop(self):
        self.stopped = True


class TabMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.resize(1100, 720)
        self.window.show()
        # Tabs that wait to load (never fetched here), with their titles.
        self.pages = [
            self.window._new_tab(url=url, title=title, return_tab=True, defer=True)
            for title, url in PAGES
        ]

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def js(self, page, code):
        results = []
        page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def opened(self):
        self.window.tab_map_action.trigger()
        tab_map = self.window._tab_map
        self.wait(
            lambda: (
                tab_map.isVisible()
                and tab_map.surface.ready
                and tab_map.surface.stack.currentWidget() is tab_map.surface.view
            )
        )
        self.wait(lambda: self.tiles(tab_map) == len(self.window.tabs))
        return tab_map

    def tiles(self, tab_map):
        return self.js(
            tab_map.surface.page, "document.querySelectorAll('.tile').length"
        )

    def names(self, tab_map):
        return self.js(
            tab_map.surface.page,
            "[...document.querySelectorAll('.cluster')].map(c => [c.dataset.kind,"
            " c.querySelector('h2')?.textContent || 'New group', c.querySelectorAll('.tile').length])",
        )

    def drop(self, tab_map, target, tabs=(), cluster=None):
        tab_map.command(
            {
                "context": tab_map.context,
                "action": "drop",
                "tabs": list(tabs),
                "cluster": cluster,
                "target": target,
            }
        )

    def group_of(self, tab):
        group = self.window.tab_manager.groups.get(tab.group_id)
        return group.name if group else None

    def test_the_map_opens_from_its_command_shows_every_tab_and_escape_closes_it(self):
        window = self.window
        # Found in the command palette, by its name and by what it does.
        self.assertIn(
            "Tab map", [text for _, text, _ in menu_commands(window._layout_menus)]
        )
        from browser.menus.command_palette import keywords

        self.assertIn("constellation", keywords("Tab map"))
        self.assertEqual(window.tab_map_action.shortcut().toString(), "Ctrl+Shift+\\")
        tab_map = self.opened()
        self.assertEqual(tab_map.geometry(), window.rect())  # Over the whole window.
        self.assertIsNotNone(tab_map.backdrop)  # The window, frosted, behind.
        self.assertTrue(tab_map.surface.transparent)
        # Should its page fail, it says what failed in plain words.
        self.assertEqual(tab_map.surface.name, "The tab map")
        # Clustered: the trip and the headphones, as topics; the rest.
        found = self.names(tab_map)
        self.assertIn(["topic", "Lisbon", 3], found)
        self.assertIn(["topic", "Sony WH-1000XM5", 2], found)
        self.assertEqual(found[-1], ["new", "New group", 0])
        # The card shows what the tab is about; its site goes under it.
        title = self.js(
            tab_map.surface.page,
            'document.querySelector(\'.cluster[data-id="topic:Lisbon"] .tile:nth-child(1) .title, '
            '.cluster[data-id="topic:Lisbon"] .tile .title\').textContent',
        )
        self.assertEqual(title, "Lisbon travel guide")
        dark = window.profile_manager.registry.page_style.dark(
            window.profile_manager.current_profile_name
        )
        self.assertEqual(
            self.js(tab_map.surface.page, "document.documentElement.dataset.theme"),
            "dark" if dark else "light",
        )
        # The keyboard is on the tab in front.
        current = window.tabs[window.current_tab_index].tab_id
        self.wait(
            lambda: (
                self.js(tab_map.surface.page, "document.activeElement.dataset.id || ''")
                == current
            )
        )
        self.js(
            tab_map.surface.page,
            "document.activeElement.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: 'Escape', bubbles: true})); true",
        )
        self.wait(lambda: not tab_map.isVisible())
        # Again from the command: it opens; and once more, it closes.
        window.show_tab_map()
        self.wait(lambda: tab_map.isVisible())
        window.show_tab_map()
        self.assertFalse(tab_map.isVisible())

    def test_only_closing_the_map_frees_its_page_later(self):
        from PyQt6.QtGui import QHideEvent

        window = self.window
        tab_map = self.opened()
        # Hidden with its window (minimized), it stays: it freed itself a
        # minute later and was gone when the window came back.
        QCoreApplication.sendEvent(tab_map, QHideEvent())
        self.assertFalse(tab_map.idle.isActive())
        tab_map.keep_ms = 50
        tab_map.dismiss()
        self.assertTrue(tab_map.idle.isActive())
        self.wait(lambda: window._tab_map is None)
        self.assertTrue(tab_map.surface.disposed)
        # The next opening builds a new one.
        window.show_tab_map()
        self.assertIsNotNone(window._tab_map)
        self.assertIsNot(window._tab_map, tab_map)

    def test_the_plain_interface_searches_tabs_instead(self):
        # Settings → View → Simpler tabs and menus: no web pages for Steed's
        # own parts, so the command opens the palette's tab search.
        window = self.window
        with (
            patch("browser.surfaces.interface_mode.native", return_value=True),
            patch.object(window, "_open_palette") as palette,
        ):
            window.show_tab_map()
        palette.assert_called_once_with("%")
        self.assertIsNone(window._tab_map)

    def test_a_card_goes_to_its_tab(self):
        window = self.window
        target = window._new_tab(url="about:blank", return_tab=True)
        window._switch_tab(0)
        tab_map = self.opened()
        self.js(
            tab_map.surface.page,
            f"document.querySelector('.tile[data-id=\"{target.tab_id}\"]').click(); true",
        )
        self.wait(lambda: not tab_map.isVisible())
        self.assertIs(window.tabs[window.current_tab_index], target)

    def test_a_card_dropped_on_new_group_makes_a_group_named_for_its_topic(self):
        window = self.window
        tab_map = self.opened()
        hotel = self.pages[1]
        self.drop(tab_map, "new", tabs=[hotel.tab_id])
        self.assertEqual(self.group_of(hotel), "Lisbon")
        self.assertIn("Made the group “Lisbon” of 1 tab", tab_map.status)
        # The map follows: a group now, and the rest of the topic beside it.
        self.wait(lambda: ["group", "Lisbon", 1] in self.names(tab_map))
        # Another card dropped on that group joins it, beside its tabs.
        group = next(c for c in tab_map.clusters if c["kind"] == "group")
        flights = self.pages[2]
        self.drop(tab_map, group["id"], tabs=[flights.tab_id])
        self.assertEqual(self.group_of(flights), "Lisbon")
        members = [i for i, t in enumerate(window.tabs) if t.group_id == hotel.group_id]
        self.assertEqual(members, list(range(members[0], members[0] + 2)))
        # Dropped on Other tabs, it leaves the group.
        self.drop(tab_map, "loose", tabs=[flights.tab_id])
        self.assertIsNone(flights.group_id)

    def test_a_suggestion_made_or_dropped_on_becomes_a_group_of_all_its_tabs(self):
        window = self.window
        tab_map = self.opened()
        trip = next(c for c in tab_map.clusters if c["name"] == "Lisbon")
        # Make group (or the cluster dropped on New group): all its tabs.
        tab_map.command(
            {"context": tab_map.context, "action": "make", "cluster": trip["id"]}
        )
        self.assertEqual([self.group_of(t) for t in self.pages[:3]], ["Lisbon"] * 3)
        # A card dropped on a suggestion makes that suggestion a group with it.
        weather = self.pages[5]
        sony = next(c for c in tab_map.clusters if c["kind"] == "topic")
        self.assertEqual(sony["name"], "Sony WH-1000XM5")
        self.drop(tab_map, sony["id"], tabs=[weather.tab_id])
        self.assertEqual(
            [self.group_of(t) for t in (*self.pages[3:5], weather)],
            ["Sony WH-1000XM5"] * 3,
        )
        # A whole group dropped on another joins it; the name stays one.
        groups = [c for c in tab_map.clusters if c["kind"] == "group"]
        self.assertEqual(len(groups), 2)
        self.drop(tab_map, groups[0]["id"], cluster=groups[1]["id"])
        self.assertEqual({self.group_of(t) for t in self.pages}, {groups[0]["name"]})
        # A name already taken makes a new one, never a join by accident.
        from browser.tabs.tab_map import fresh_name

        self.assertEqual(fresh_name("Lisbon", {"Lisbon", "Lisbon 2"}), "Lisbon 3")
        self.assertEqual(len(window.tab_manager.groups), 2)

    def test_pinned_tabs_stay_out_of_groups_and_stale_drops_do_nothing(self):
        window = self.window
        pinned = self.pages[0]
        window._set_pinned(pinned, True)
        self.assertTrue(pinned.pinned)
        tab_map = self.opened()
        tab_map.publish()
        self.assertEqual(tab_map.clusters[0]["kind"], "pinned")
        self.drop(tab_map, "new", tabs=[pinned.tab_id])
        self.assertIsNone(pinned.group_id)
        self.drop(tab_map, "topic:nothing", tabs=[self.pages[1].tab_id])
        self.drop(tab_map, "new", tabs=["not-a-tab"])
        self.assertIsNone(self.pages[1].group_id)
        self.assertEqual(window.tab_manager.groups, {})
        # A command from an earlier opening is not obeyed.
        tab_map.command(
            {
                "context": "old",
                "action": "drop",
                "tabs": [self.pages[1].tab_id],
                "target": "new",
            }
        )
        self.assertIsNone(self.pages[1].group_id)
        # Dropped on the pinned tabs, a tab in a group stays in it (it took
        # the tab out of its group, as Other tabs does).
        window._set_tab_group_existing(window.tabs.index(self.pages[2]), "Trip")
        tab_map.publish()
        self.drop(tab_map, "pinned", tabs=[self.pages[2].tab_id])
        self.assertEqual(self.group_of(self.pages[2]), "Trip")
        self.assertFalse(self.pages[2].pinned)

    def test_a_card_and_a_cluster_dragged_in_the_page_are_dropped(self):
        # The page's own drag code, with the events a drag sends (the
        # harness can't drag with a real pointer).
        tab_map = self.opened()
        page = tab_map.surface.page
        drag = """((source, target) => {
          const data = new DataTransfer();
          const send = (node, type) => node.dispatchEvent(new DragEvent(type,
            {dataTransfer: data, bubbles: true, cancelable: true}));
          send(source, 'dragstart');
          const over = !send(target, 'dragover');  // Cancelled: a drop target.
          const lit = target.classList.contains('drop-into');
          send(target, 'drop');
          send(source, 'dragend');
          return [over, lit];
        })"""
        sony = self.pages[3]
        # A card onto New group.
        self.assertEqual(
            self.js(
                page,
                drag + f"(document.querySelector('.tile[data-id=\"{sony.tab_id}\"]'),"
                " document.querySelector('.new-zone'))",
            ),
            [True, True],
        )
        self.wait(lambda: self.group_of(sony) == "Sony WH-1000XM5")
        self.wait(lambda: ["group", "Sony WH-1000XM5", 1] in self.names(tab_map))
        # A suggestion by its name onto that group: its tabs join it.
        self.js(
            page,
            drag + '(document.querySelector(\'.cluster[data-id="topic:Lisbon"]'
            " .cluster-head'), document.querySelector('.cluster.kind-group'))",
        )
        self.wait(lambda: self.group_of(self.pages[0]) == "Sony WH-1000XM5")
        self.assertEqual(
            [self.group_of(t) for t in self.pages[:3]], ["Sony WH-1000XM5"] * 3
        )
        # A card can't be dropped where it already is.
        self.assertEqual(
            self.js(
                page,
                drag + f"(document.querySelector('.tile[data-id=\"{sony.tab_id}\"]'),"
                f" document.querySelector('.tile[data-id=\"{sony.tab_id}\"]')"
                ".closest('.cluster'))",
            ),
            [False, False],
        )

    def test_ctrl_shift_backslash_sent_as_ctrl_shift_bar_opens_the_map(self):
        # Round-15 walk: with Shift held a key can arrive as its shifted
        # character (Ctrl+Shift+\ as Ctrl+Shift+|, as Ctrl+Shift+1 came as
        # Ctrl+Shift+! in round 14); a key sent by a program has no key code
        # for Qt to match it by. It opens the map, in the window and with a
        # menu open.
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtTest import QTest

        window = self.window
        held = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        opened = []
        window.tab_map_action.triggered.connect(lambda: opened.append(True))
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_Bar, held)
        self.wait(lambda: bool(opened))
        self.wait(lambda: window._tab_map is not None and window._tab_map.isVisible())
        self.assertEqual(opened, [True])  # Once.
        from browser.menus.menu_keys import shifted_shortcut, window_shortcut

        # From a keyboard in a menu: "|" with the backslash key's code.
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Bar, held, 51, 0x7C, 0, "|")
        self.assertIsNotNone(window_shortcut(window, event))
        # Shift alone types the character.
        typed = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Bar, Qt.KeyboardModifier.ShiftModifier
        )
        self.assertIsNone(shifted_shortcut(window, typed))
        # A key that matches a shortcut as it came is left to Qt.
        exact = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backslash, held)
        self.assertIsNone(shifted_shortcut(window, exact))

    def test_the_keyboard_picks_a_card_up_and_drops_it_on_new_group(self):
        tab_map = self.opened()
        sony = self.pages[3]
        result = self.js(
            tab_map.surface.page,
            f"""(() => {{
              const key = (node, key, more = {{}}) => node.dispatchEvent(
                new KeyboardEvent('keydown', {{key, bubbles: true, ...more}}));
              const tile = document.querySelector('.tile[data-id="{sony.tab_id}"]');
              tile.focus();
              key(tile, ' ');
              const first = document.querySelector('.drop-into')?.dataset.id;
              for (let i = 0; i < 20 && document.querySelector('.drop-into').dataset.id !== 'new'; i++)
                key(document.activeElement, 'ArrowDown');
              const live = document.getElementById('live').textContent;
              key(document.activeElement, ' ');
              return [first, document.body.classList.contains('moving'), live];
            }})()""",
        )
        self.assertTrue(result[0])
        self.assertFalse(result[1])  # Put down.
        self.wait(lambda: self.group_of(sony) is not None)
        # Named for its topic, and only that card moved.
        self.assertEqual(self.group_of(sony), "Sony WH-1000XM5")
        self.assertIsNone(self.pages[4].group_id)

    def test_closing_a_card_closes_its_tab_and_the_map_follows(self):
        window = self.window
        tab_map = self.opened()
        count = len(window.tabs)
        weather = self.pages[5]
        tab_map.command(
            {"context": tab_map.context, "action": "close_tab", "id": weather.tab_id}
        )
        self.assertNotIn(weather, window.tabs)
        self.assertEqual(len(window.tabs), count - 1)
        self.wait(lambda: self.tiles(tab_map) == count - 1)
        # A tab opened meanwhile shows too.
        window._new_tab(url="about:blank", defer=True)
        self.wait(lambda: self.tiles(tab_map) == count)

    def test_arranging_by_site_is_kept(self):
        window = self.window
        tab_map = self.opened()
        tab_map.command(
            {"context": tab_map.context, "action": "arrange", "by": "sites"}
        )
        self.assertEqual(window.config.get("tab_map_arrange"), "sites")
        self.wait(lambda: ["site", "RTINGS.com", 2] in self.names(tab_map))
        self.assertNotIn("Lisbon", [n for _, n, _ in self.names(tab_map)])
        tab_map.command(
            {"context": tab_map.context, "action": "arrange", "by": "nonsense"}
        )
        self.assertEqual(window.config.get("tab_map_arrange"), "sites")

    def test_suggest_groups_asks_your_agent_with_titles_and_addresses_only(self):
        window = self.window
        window._set_tab_group_existing(window.tabs.index(self.pages[5]), "Daily")
        FakeOnce.asked.clear()
        with (
            patch("browser.agents.providers.agent_once.AgentOnce", FakeOnce),
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["claude", "-p"],
            ),
        ):
            tab_map = self.opened()
            self.assertTrue(
                self.js(
                    tab_map.surface.page, "!document.getElementById('suggest').hidden"
                )
            )
            tab_map.command({"context": tab_map.context, "action": "suggest"})
            self.assertEqual(len(FakeOnce.asked), 1)
            prompt = FakeOnce.asked[0]
            # The web tabs in no group: their titles and addresses, nothing else.
            self.assertIn(
                "1. Lisbon travel guide - Lonely Planet — https://www.lonelyplanet.com/lisbon",
                prompt,
            )
            self.assertNotIn("Weather", prompt)  # In a group already.
            self.assertNotIn("Welcome", prompt)  # Not a web page.
            self.assertIn("Asking", tab_map.status)
            # What it used, as every quick job says it (never an estimate).
            tab_map.asking.used.emit(
                {"agent": "Claude Code", "input_tokens": 1800, "output_tokens": 90}
            )
            tab_map.asking.answered.emit(
                "Here: "
                + json.dumps(
                    {
                        "groups": [
                            {"name": "Trip to Lisbon", "tabs": [1, 2, 3]},
                            {"name": "Headphones", "tabs": [4, 5, 99]},
                        ]
                    }
                )
            )
            self.wait(lambda: ["suggested", "Trip to Lisbon", 3] in self.names(tab_map))
            self.assertIn(["suggested", "Headphones", 2], self.names(tab_map))
            self.assertIn(["group", "Daily", 1], self.names(tab_map))
            self.assertIn("Claude Code used 1,890 tokens", tab_map.status)
            self.wait(
                lambda: (
                    "Claude Code used"
                    in self.js(
                        tab_map.surface.page,
                        "document.getElementById('status').textContent",
                    )
                )
            )
            # Made a group like any suggestion.
            suggestion = next(c for c in tab_map.clusters if c["name"] == "Headphones")
            tab_map.command(
                {
                    "context": tab_map.context,
                    "action": "make",
                    "cluster": suggestion["id"],
                }
            )
            self.assertEqual(self.group_of(self.pages[3]), "Headphones")
            # Back to Steed's own clusters.
            tab_map.command({"context": tab_map.context, "action": "unsuggest"})
            self.assertIsNone(tab_map.suggested)

    def test_zooming_out_on_the_tab_strip_opens_the_map(self):
        window = self.window
        strip = window.tab_bar
        self.wait(lambda: strip.surface.ready)
        # A pinch, or Ctrl+wheel down, over the strip (which never zooms).
        self.js(
            strip.surface.page,
            "document.getElementById('tabs').dispatchEvent(new WheelEvent('wheel',"
            " {deltaY: 120, ctrlKey: true, bubbles: true, cancelable: true})); true",
        )
        self.wait(lambda: window._tab_map is not None and window._tab_map.isVisible())
        tab_map = window._tab_map
        tab_map.dismiss()
        # Ctrl+wheel up, or scrolling, does not.
        self.js(
            strip.surface.page,
            "document.dispatchEvent(new WheelEvent('wheel', {deltaY: -120,"
            " ctrlKey: true, bubbles: true, cancelable: true})); true",
        )
        # Ctrl+− with the keyboard in the strip: the map, not a smaller page.
        with patch("browser.tabs.tab_map.focus_in", return_value=True):
            window.zoom_out_action.trigger()
        self.assertTrue(tab_map.isVisible())
        tab_map.dismiss()
        with patch("browser.tabs.tab_map.focus_in", return_value=False):
            window.zoom_out_action.trigger()
        self.assertFalse(tab_map.isVisible())
        # Ctrl+− reaching the strip's page itself (Zoom Out given another key).
        self.js(
            strip.surface.page,
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: '-',"
            " ctrlKey: true, bubbles: true})); true",
        )
        self.wait(lambda: tab_map.isVisible())

    def test_without_agents_there_is_no_suggest_button(self):
        self.window.config.set("agent_features", False)
        tab_map = self.opened()
        self.assertTrue(
            self.js(tab_map.surface.page, "document.getElementById('suggest').hidden")
        )
        tab_map.command({"context": tab_map.context, "action": "suggest"})
        self.assertIsNone(tab_map.asking)


if __name__ == "__main__":
    unittest.main()
