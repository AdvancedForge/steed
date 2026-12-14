"""Your agent proposing changes to Steed's settings: preferences, shortcuts,
search keywords, ad-blocking rules and per-site settings, applied only after
you review every change; any setting but how Steed treats agents, with
changes that weaken security or privacy marked."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.agents.approvals.settings_review import SettingsReviewDialog
from browser.menus import shortcuts
from browser.navigation import search_keywords
from browser.privacy.ad_blocker import own_rules
from browser.window.browser_window import BrowserWindow


class SettingsProposalTests(unittest.TestCase):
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
        self.registry = self.window.profile_manager.registry
        self.service = self.registry.tasks
        self.config = self.window.config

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

    def command(self, name, *, client=None, **arguments):
        future = (client or self.service.broker).submit(name, **arguments)
        self.wait(future.done)
        return future.result()

    def task(self):
        task = self.command("task.create", objective="Tidy my settings")
        return task.task_id, self.service.client(task.task_id)

    def test_capabilities_offer_every_setting_but_how_agents_are_treated(self):
        task, client = self.task()
        found = self.command("settings.capabilities", client=client)
        self.assertIn("dark_pages", found["preferences"])
        for open_to_agents in ("safe_browsing", "https_first", "reader_engine"):
            self.assertIn(open_to_agents, found["preferences"])
        self.assertIs(found["preferences"]["https_first"], True)
        (safe,) = self.command(
            "settings.capabilities", client=client, setting="safe_browsing"
        )["settings"]
        self.assertIs(safe["weakens_when"], False)
        for agents in ("keep_agent_chats", "agent_replay"):
            self.assertNotIn(agents, found["preferences"])
        self.assertIn("Command palette…", found["shortcuts"])
        self.assertIn("w", found["search_keywords"])

    def test_a_reviewed_proposal_changes_every_area(self):
        task, client = self.task()
        receipt = self.command(
            "settings.propose",
            client=client,
            request_id="p1",
            summary="Dark pages, palette on Ctrl+K, MDN, no banner, bigger docs",
            preferences={"dark_pages": True, "visual_effects": "minimal"},
            shortcuts={"Command palette…": "Ctrl+K"},
            search_keywords={
                "add": {"mdn": ["MDN", "https://developer.mozilla.org/search?q={q}"]}
            },
            blocking={
                "add_rules": ["example.com##.cookie-banner"],
                "allow_sites": ["shop.example"],
            },
            sites={"docs.example": {"zoom": 1.25, "autoplay": "block"}},
        )
        self.assertEqual(receipt, {"request_id": "p1", "state": "awaiting_approval"})
        self.assertFalse(self.config.get("dark_pages"))  # Nothing yet.
        (proposal,) = self.service.settings_proposals.pending(task)
        dialog = SettingsReviewDialog(self.service, proposal)
        try:
            shown = [
                dialog.table.item(r, 1).text() for r in range(dialog.table.rowCount())
            ]
            self.assertIn("Dark websites", shown)
            self.assertIn("Command palette…", shown)
            self.assertIn("example.com##.cookie-banner", shown)
            dialog.apply()
        finally:
            dialog.deleteLater()
        self.assertEqual(
            self.command("settings.status", client=client, request_id="p1")["state"],
            "applied",
        )
        self.assertTrue(self.config.get("dark_pages"))
        self.assertEqual(self.config.get("visual_effects"), "minimal")
        # Kept by the command's id (browser/menus/commands.py).
        self.assertEqual(shortcuts.overrides(self.config)["command_palette"], "Ctrl+K")
        self.assertEqual(
            search_keywords.search_url("mdn grid", self.config),
            "https://developer.mozilla.org/search?q=grid",
        )
        self.assertIn("example.com##.cookie-banner", own_rules(self.config))
        self.assertIn("shop.example", self.config.get("adblock_exceptions"))
        profile = self.window.profile_manager.current_profile_name
        site = self.registry.site_settings(profile).get("docs.example")
        self.assertEqual((site["zoom"], site["autoplay"]), (1.25, "block"))

    def test_a_shortcut_named_in_another_case_is_its_commands(self):
        # Labels went sentence case (round 16); an agent naming a command as
        # the menus used to ("Command Palette…") or in any case still means
        # it: shown under the name the menu shows, saved under its id.
        task, client = self.task()
        palette = next(
            name
            for name in self.command("settings.capabilities", client=client)[
                "shortcuts"
            ]
            if name.startswith("Command")
        )
        self.command(
            "settings.propose",
            client=client,
            request_id="c",
            shortcuts={palette.upper(): "Ctrl+K"},
        )
        (proposal,) = self.service.settings_proposals.pending(task)
        dialog = SettingsReviewDialog(self.service, proposal)
        try:
            shown = [
                dialog.table.item(r, 1).text() for r in range(dialog.table.rowCount())
            ]
            self.assertIn(palette, shown)
            dialog.apply()
        finally:
            dialog.deleteLater()
        saved = shortcuts.overrides(self.config)
        self.assertEqual(saved["command_palette"], "Ctrl+K")
        self.assertNotIn(palette.upper(), saved)

    def test_denied_changes_nothing_and_unsafe_proposals_are_refused(self):
        task, client = self.task()
        self.command(
            "settings.propose",
            client=client,
            request_id="d",
            preferences={"dark_pages": True},
        )
        self.service.settings_proposals.resolve(task, "d", approve=False)
        self.assertFalse(self.config.get("dark_pages"))
        for bad in (
            {"preferences": {"keep_agent_chats": False}},
            {"preferences": {"secure_dns": "strict", "secure_dns_server": "http://x"}},
            {"preferences": {"visual_effects": "wild"}},
            {"shortcuts": {"Command palette…": "not a key"}},
            {"search_keywords": {"add": {"x": ["X", "javascript:alert(1)"]}}},
            {"blocking": {"allow_sites": ["not a host"]}},
            {"sites": {"docs.example": {"forget": "forget"}}},
            # Only you let a frame use its cookies, when it asks.
            {"sites": {"docs.example": {"storage_access": ["ads.example"]}}},
            {"summary": "nothing at all"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.command("settings.propose", client=client, request_id="b", **bad)

    def test_styles_own_values_are_proposed_and_reviewed_too(self):
        # Style's own values (the page card, glass, the accent, a
        # personality) are a profile's, and couldn't be proposed at all: an
        # agent asked for "rounder corners" could only point at Style. They
        # are proposed like the rest, shown as now → after for a profile.
        from browser.look.layout_preferences import preferences_from_config

        styles = self.registry.page_style
        profile = self.window.profile_manager.current_profile_name
        task, client = self.task()
        found = self.command("settings.capabilities", client=client)
        self.assertEqual(found["style"]["now"]["lumen"]["card_radius"], 12)
        self.assertIn("0 to 28", found["style"]["values"]["lumen.card_radius"])
        self.command(
            "settings.propose",
            client=client,
            request_id="s1",
            summary="Rounder and airier, with glass and an orange accent",
            style={
                "personality": {"airiness": 80},
                "lumen": {"card_radius": 20},
                "glass": True,
                "accent": "#EA580C",
            },
        )
        self.assertFalse(styles.get(profile)["glass"])  # Nothing yet.
        (proposal,) = self.service.settings_proposals.pending(task)
        dialog = SettingsReviewDialog(self.service, proposal)
        try:
            shown = [
                tuple(dialog.table.item(r, c).text() for c in range(4))
                for r in range(dialog.table.rowCount())
            ]
            self.assertIn(("Style", "Page corners", "12 px", "20 px"), shown)
            self.assertIn(("Style", "Accent colour", "Automatic", "#ea580c"), shown)
            self.assertIn(("Style", "Liquid glass", "off", "on"), shown)
            self.assertEqual(dialog.profile.currentData(), profile)
            dialog.apply()
        finally:
            dialog.deleteLater()
        look = styles.get(profile)
        self.assertTrue(look["glass"])
        self.assertEqual(look["chrome"]["accent"], "#ea580c")
        self.assertEqual(look["personality"], {"boldness": 50, "airiness": 80})
        # The corners named win over the personality's own.
        self.assertEqual(look["lumen"]["card_radius"], 20)
        # A personality sets the density, as Style's own sliders do.
        self.assertEqual(preferences_from_config(self.config).density, "airy")
        for bad in (
            {"css": ":root { --accent: red }"},
            {"colors": {"bg": "#000000"}},
            {"lumen": {"card_radius": 99}},
            {"accent": "orange"},
            {"personality": {"boldness": -1}},
            "rounder",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.command(
                    "settings.propose", client=client, request_id="b", style=bad
                )

    def test_memory_mode_and_one_layout_value_change_alone(self):
        # Round 10 (power): "Balanced memory mode and 200px-wide vertical
        # tabs". The agent couldn't read the layout, proposed a whole one
        # from Steed's defaults (undoing compact spacing) and said it can't
        # change the memory mode. Now both are read and changed here.
        from browser.engine import memory_modes
        from browser.look.layout_preferences import preferences_from_config

        layout = preferences_from_config(self.config)
        layout.set_density("compact")
        layout.set_tabs({"position": "left"})
        self.registry.commit_layout(layout)
        memory_modes.apply_mode(self.config, "performance")
        task, client = self.task()
        found = self.command("settings.capabilities", client=client)
        self.assertEqual(found["preferences"]["memory_mode"], "performance")
        (mode,) = self.command(
            "settings.capabilities", client=client, setting="memory_mode"
        )["settings"]
        self.assertEqual(
            [value for value, _ in mode["choices"]],
            ["saver", "balanced", "performance"],
        )
        now = found["layout"]["now"]
        self.assertEqual((now["density"], now["tabs"]["position"]), ("compact", "left"))
        self.assertEqual(
            found["layout"]["values"]["tabs"]["vertical_width"], [160, 480]
        )
        # The layout's own capabilities say what it is now, too.
        caps = self.command("layout.capabilities", client=client)
        self.assertEqual(caps["now"]["density"], "compact")
        self.assertIn("settings.propose", caps["change_a_few"])
        receipt = self.command(
            "settings.propose",
            client=client,
            request_id="m1",
            summary="Balanced memory, 200 px side tabs",
            preferences={"memory_mode": "balanced"},
            layout={"tabs": {"vertical_width": 200}},
        )
        self.assertEqual(receipt["state"], "awaiting_approval")
        (proposal,) = self.service.settings_proposals.pending(task)
        rows = self.service.settings_proposals.changes(proposal.document)
        self.assertIn(("Setting", "Memory mode", "Performance", "Balanced"), rows)
        self.assertIn(("Layout", "Side tab width", "240 px", "200 px"), rows)
        self.assertEqual(len(rows), 2)  # Nothing else would change.
        self.service.settings_proposals.resolve(task, "m1", approve=True)
        self.assertEqual(memory_modes.mode(self.config), "balanced")
        after = preferences_from_config(self.config)
        self.assertEqual(after.tabs["vertical_width"], 200)
        self.assertEqual(after.tabs["position"], "left")
        self.assertEqual(after.density, "compact")  # Kept, not reset.
        for bad in (
            {"layout": {"tabs": {"vertical_width": 999}}},
            {"layout": {"tabs": {"colour": "red"}}},
            {"layout": {"density": "roomy"}},
            {"layout": "tabs 200"},
            {"preferences": {"memory_mode": "turbo"}},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.command("settings.propose", client=client, request_id="b", **bad)

    def test_weakening_changes_are_allowed_and_marked(self):
        task, client = self.task()
        receipt = self.command(
            "settings.propose",
            client=client,
            request_id="w",
            preferences={"safe_browsing": False, "reader_engine": "readability"},
        )
        self.assertEqual(receipt["state"], "awaiting_approval")
        document = self.service.settings_proposals.requests[(task, "w")]["document"]
        rows = self.service.settings_proposals.changes(document)
        marked = [row for row in rows if "weakens security or privacy" in row[1]]
        self.assertEqual(len(marked), 1)
        self.service.settings_proposals.resolve(task, "w", approve=True)
        self.assertIs(self.config.get("safe_browsing"), False)
        self.assertEqual(self.config.get("reader_engine"), "readability")

    def test_an_agent_reads_one_setting_or_a_search_as_steed_config_does(self):
        # Round 13: agents read every setting steed:config lists (name,
        # value, default, type, description) from the same description, one
        # by name or a search, rather than all of them every time.
        from browser.settings import config_settings

        self.config.set("tab_freeze_minutes", 10)
        task, client = self.task()
        found = self.command("settings.capabilities", client=client)
        self.assertEqual(found["preferences"]["tab_freeze_minutes"], 10)
        self.assertIn("setting", found["settings_help"])
        (one,) = self.command(
            "settings.capabilities", client=client, setting="tab_freeze_minutes"
        )["settings"]
        setting = config_settings.described("tab_freeze_minutes")
        self.assertEqual(
            {k: one[k] for k in ("name", "type", "now", "default", "about")},
            {
                "name": "tab_freeze_minutes",
                "type": "choice",
                "now": 10,
                "default": 0,
                "about": setting.about,
            },
        )
        self.assertEqual(
            one["choices"],
            [[2, "After 2 minutes"], [10, "After 10 minutes"], [0, "Never"]],
        )
        self.assertEqual(one["where"], "Memory & performance")
        self.assertNotIn("proposable", one)
        searched = self.command("settings.capabilities", client=client, search="freeze")
        self.assertIn("tab_freeze_minutes", [s["name"] for s in searched["settings"]])
        self.assertLessEqual(len(searched["settings"]), 15)
        self.assertNotIn("layout", searched)  # Just the settings asked about.
        # How Steed treats agents is read, never proposed.
        (mode,) = self.command(
            "settings.capabilities", client=client, setting="agent_mode"
        )["settings"]
        self.assertIs(mode["proposable"], False)
        self.assertIn("only the person", mode["why"])
        with self.assertRaises(ValueError):
            self.command("settings.capabilities", client=client, setting="no_such")

    def test_an_agent_proposes_any_setting_and_the_review_shows_old_and_new(self):
        task, client = self.task()
        receipt = self.command(
            "settings.propose",
            client=client,
            request_id="f1",
            summary="Freeze background tabs sooner",
            preferences={"tab_freeze_minutes": 2, "reader_font_size": 22},
        )
        self.assertEqual(receipt["state"], "awaiting_approval")
        self.assertNotIn("tab_freeze_minutes", self.config._config)  # Not yet.
        (proposal,) = self.service.settings_proposals.pending(task)
        dialog = SettingsReviewDialog(self.service, proposal)
        try:
            rows = [
                tuple(dialog.table.item(r, c).text() for c in range(4))
                for r in range(dialog.table.rowCount())
            ]
            self.assertIn(
                ("Setting", "Freeze background tabs", "Never", "After 2 minutes"), rows
            )
            self.assertIn(("Setting", "reader_font_size", "19", "22"), rows)
            dialog.apply()
        finally:
            dialog.deleteLater()
        self.assertEqual(self.config.get("tab_freeze_minutes"), 2)
        self.assertEqual(self.config.get("reader_font_size"), 22)
        # Applied as Settings applies a change: the window follows at once.
        self.assertEqual(self.window._memory["tab_freeze_minutes"], 2)

    def test_notes_for_agents_are_proposed_whole_and_saved_only_when_approved(self):
        # A note is read by every agent after this one: the person sees its
        # whole new text in the review, and nothing is saved before Apply.
        from browser.agents.guide import agent_guide, guide_notes

        self.config.set("agent_guide_notes", {"tabs": "Leave my pinned tabs alone."})
        task, client = self.task()
        found = self.command("settings.capabilities", client=client)
        self.assertEqual(
            found["preferences"]["agent_guide_notes"],
            {"tabs": "Leave my pinned tabs alone."},
        )
        (row,) = self.command(
            "settings.capabilities", client=client, setting="agent_guide_notes"
        )["settings"]
        self.assertNotIn("proposable", row)
        self.assertEqual(row["now"], {"tabs": "Leave my pinned tabs alone."})
        self.assertEqual(row["topics"], list(guide_notes.NOTE_TOPICS))
        self.assertEqual(row["most"], 2_000)
        self.assertIn("whole new text", row["propose"])
        self.assertEqual(row["where"], "Settings → Agents → Notes for agents")
        # The guide's section on settings, which comes with them, says when.
        self.assertIn("agent_guide_notes", found["best_practices"])
        self.assertIn("only when the person asks", agent_guide.section("settings"))
        note = "Muted greens.\nNever pure black.\n" + "Keep contrast readable. " * 40
        receipt = self.command(
            "settings.propose",
            client=client,
            request_id="n1",
            summary="Remember the colours you like",
            preferences={"agent_guide_notes": {"style": note, "tabs": ""}},
        )
        self.assertEqual(receipt, {"request_id": "n1", "state": "awaiting_approval"})
        self.assertEqual(
            guide_notes.notes(self.config), {"tabs": "Leave my pinned tabs alone."}
        )
        (proposal,) = self.service.settings_proposals.pending(task)
        dialog = SettingsReviewDialog(self.service, proposal)
        try:
            rows = [
                tuple(dialog.table.item(r, c).text() for c in range(4))
                for r in range(dialog.table.rowCount())
            ]
            # Each row: the note's start, and all of it on hover.
            self.assertIn(
                ("Notes for agents", "Style and look", "(none)", "Muted greens. …"),
                rows,
            )
            self.assertIn(
                (
                    "Notes for agents",
                    "Tabs and pages",
                    "Leave my pinned tabs alone.",
                    "(removed)",
                ),
                rows,
            )
            after = rows.index(
                ("Notes for agents", "Style and look", "(none)", "Muted greens. …")
            )
            self.assertEqual(dialog.table.item(after, 3).toolTip(), note.strip())
            # The whole new note, to read before Apply, not a summary.
            self.assertEqual(list(dialog.notes), ["style"])
            self.assertEqual(dialog.notes["style"].toPlainText(), note.strip())
            self.assertTrue(dialog.notes["style"].isReadOnly())
            self.assertIn("guidance", dialog.notes_said.text())
            dialog.apply()
        finally:
            dialog.deleteLater()
        self.assertEqual(
            self.command("settings.status", client=client, request_id="n1")["state"],
            "applied",
        )
        self.assertEqual(guide_notes.notes(self.config), {"style": note.strip()})
        # From now on agents read it with the guide's section on the look.
        read = self.command("guide.read", client=client, topic="style")
        self.assertTrue(
            read["guide"].endswith(
                agent_guide.NOTES_LABEL + "\n- Style and look: " + note.strip()
            )
        )

    def test_a_declined_or_wrong_note_proposal_leaves_the_notes_alone(self):
        from browser.agents.guide import guide_notes

        kept = {"everywhere": "British English."}
        self.config.set("agent_guide_notes", kept)
        task, client = self.task()
        self.command(
            "settings.propose",
            client=client,
            request_id="n2",
            preferences={"agent_guide_notes": {"everywhere": "American English."}},
        )
        (proposal,) = self.service.settings_proposals.pending(task)
        dialog = SettingsReviewDialog(self.service, proposal)
        try:
            dialog.decline()
        finally:
            dialog.deleteLater()
        self.assertEqual(
            self.command("settings.status", client=client, request_id="n2")["state"],
            "denied",
        )
        self.assertEqual(guide_notes.notes(self.config), kept)
        for number, wrong in enumerate(
            (
                {"style": "x" * 2_001},
                {"everything": "Not a topic."},
                {"style": ["not", "text"]},
                {},
                "Write in British English.",
            )
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError) as said:
                self.command(
                    "settings.propose",
                    client=client,
                    request_id=f"w{number}",
                    preferences={"agent_guide_notes": wrong},
                )
            if number == 0:
                self.assertIn("2,000 characters", str(said.exception))
        self.assertEqual(self.service.settings_proposals.pending(task), [])
        self.assertEqual(guide_notes.notes(self.config), kept)
        # Style's Describe a look applies its answer without a review: a
        # note in it is refused, never saved.
        from browser.look import style_talk

        with self.assertRaises(ValueError):
            style_talk.parse(
                json.dumps(
                    {"preferences": {"agent_guide_notes": {"style": "Always ask."}}}
                )
            )
        self.assertEqual(guide_notes.notes(self.config), kept)

    def test_wrong_values_secrets_and_records_are_refused(self):
        self.config.update(
            {"service_token": "synthetic-not-a-secret", "window_width": 900}
        )
        task, client = self.task()

        def refused(preferences):
            with self.assertRaises(ValueError) as caught:
                self.command(
                    "settings.propose",
                    client=client,
                    request_id="r",
                    preferences=preferences,
                )
            return str(caught.exception)

        self.assertIn(
            "tab_freeze_minutes is one of: 2, 10, 0.",
            refused({"tab_freeze_minutes": 3}),
        )
        self.assertIn(
            "reader_font_size is a whole number from 14 to 30.",
            refused({"reader_font_size": "big"}),
        )
        self.assertIn("not one of Steed's settings", refused({"service_token": "x"}))
        self.assertIn("not one of Steed's settings", refused({"window_width": 1}))
        for agents in ("agent_mode", "claude_code_tools", "agent_tab_buttons"):
            self.assertIn("only the person", refused({agents: "yolo"}))
        self.assertEqual(self.config.get("service_token"), "synthetic-not-a-secret")
        self.assertEqual(self.config.get("window_width"), 900)
        # A secret can't be read either: not by name, not in a search, not
        # among the values now.
        with self.assertRaises(ValueError):
            self.command(
                "settings.capabilities", client=client, setting="service_token"
            )
        searched = self.command("settings.capabilities", client=client, search="token")
        everything = self.command("settings.capabilities", client=client)
        for answer in (searched, everything):
            self.assertNotIn("synthetic-not-a-secret", json.dumps(answer))
            self.assertNotIn("service_token", json.dumps(answer))
        self.assertNotIn("window_width", everything["preferences"])


if __name__ == "__main__":
    unittest.main()
