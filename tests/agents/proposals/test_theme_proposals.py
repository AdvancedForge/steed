"""External agents can propose appearance, never choose their own approval."""

import json
import unittest

from PyQt6 import sip

from agents.proposals.start_page_proposal_support import PageProposalFixture
from browser.agents.approvals.start_page_review import StartPageReviewDialog
from browser.agents.proposals.start_page_format import parse_page, state_digest


class ThemeProposalTests(unittest.TestCase):
    setUpClass = classmethod(PageProposalFixture.setUpClass.__func__)
    tearDownClass = classmethod(PageProposalFixture.tearDownClass.__func__)
    setUp = PageProposalFixture.setUp
    tearDown = PageProposalFixture.tearDown
    wait_for = PageProposalFixture.wait_for
    command = PageProposalFixture.command
    propose = PageProposalFixture.propose

    def theme(self, **patch):
        return json.dumps(
            {
                "version": 1,
                "name": "Agent theme",
                "page": "style",
                "mode": "theme",
                "style": patch or {"colors": {"bg": "#102030", "ink": "#ffffff"}},
            }
        )

    def review(self):
        task, receipt = self.propose(source=self.theme())
        dialog = StartPageReviewDialog(self.service, receipt)
        dialog.profile.setCurrentText("work")
        self.addCleanup(
            lambda: (
                dialog.reject()
                if not sip.isdeleted(dialog) and dialog.result() == 0
                else None
            )
        )
        return task, receipt, dialog

    def test_capabilities_publish_guide_without_reading_existing_style(self):
        task = self.command("task.create", objective="Customize my colors")
        styles = self.registry.page_style
        value = styles.get("work")
        styles.save("work", {**value, "css": "/* PRIVATE_CSS */"})
        caps = self.command("start_page.capabilities", task_id=task.task_id)
        self.assertIn("--surface", caps["style_guide"]["colors"])
        self.assertEqual(caps["style_example"]["page"], "style")
        self.assertNotIn("PRIVATE_CSS", json.dumps(caps))
        self.assertEqual(self.service.store.grants(task.task_id), [])

    def test_owner_review_applies_only_selected_profile_and_does_not_replay(self):
        task, receipt, review = self.review()
        before = self.registry.page_style.get("global")
        self.assertNotIn("bg", self.registry.page_style.get("work")["colors"])
        review.apply()
        self.assertEqual(
            self.service.start_pages.get(task.task_id, receipt.request_id).state,
            "applied",
        )
        self.assertEqual(
            self.registry.page_style.get("work")["colors"]["bg"], "#102030"
        )
        self.assertEqual(self.registry.page_style.get("global"), before)
        self.assertEqual(self.service.store.grants(task.task_id), [])
        with self.assertRaises(ValueError):
            self.service.start_pages.resolve(
                task.task_id,
                receipt.request_id,
                approve=True,
                profile="work",
                profile_key=review.profile_key,
                base=state_digest(self.registry.page_style.get("work")),
            )

    def test_all_profiles_requires_visible_owner_checkbox(self):
        _, _, review = self.review()
        self.assertFalse(review.all_profiles.isChecked())
        review.all_profiles.setChecked(True)
        review.apply()
        self.assertEqual(
            self.registry.page_style.get("global")["colors"]["bg"], "#102030"
        )

    def test_stale_style_blocks_review(self):
        task, receipt, review = self.review()
        styles = self.registry.page_style
        styles.save("work", {**styles.get("work"), "theme": "dark"})
        review.apply()
        self.assertEqual(
            self.service.start_pages.get(task.task_id, receipt.request_id).state,
            "awaiting_approval",
        )
        self.assertFalse(review.apply_button.isEnabled())
        self.assertNotIn("bg", styles.get("work")["colors"])

    def test_the_agent_is_told_what_a_one_theme_look_leaves_out(self):
        dark_only = ':root[data-theme="dark"] { --bg: #000000; --ink: #ffffff; }'
        _, receipt = self.propose(source=self.theme(css=dark_only))
        (said,) = receipt.notes
        self.assertIn("dark theme only", said)
        self.assertIn(':root[data-theme="light"]', said)
        # As the agent gets it, through the gateway's encoding.
        from browser.agents.gateway.agent_tools import json_value

        self.assertEqual(json_value(receipt)["notes"], [said])
        # Its status says the same, as an identical retry does.
        status = self.command(
            "start_page.status", task_id=receipt.task_id, request_id="one"
        )
        self.assertEqual(status, receipt)
        # A look for both themes has nothing to say.
        both = dark_only + (
            ' :root[data-theme="light"] { --bg: #ffffff; --ink: #000000; }'
        )
        _, receipt = self.propose(request="two", source=self.theme(css=both))
        self.assertEqual(receipt.notes, ())

    def test_the_review_shows_the_notes_and_applies_only_what_was_proposed(self):
        css = ':root[data-theme="dark"] { --bg: #000000; --ink: #ffffff; }'
        task, receipt = self.propose(source=self.theme(css=css))
        review = StartPageReviewDialog(self.service, receipt)
        review.profile.setCurrentText("work")
        self.assertFalse(review.notes.isHidden())
        self.assertIn("dark theme only", review.notes.text())
        review.apply()
        style = self.registry.page_style.get("work")
        self.assertEqual(style["css"], css)
        self.assertEqual(style["colors"], {})
        # Nothing to say: no notes in the review.
        both = {"bg": "#18202b", "surface": "#243044", "soft": "#2e3b52"}
        both.update(border="#3a4a63", ink="#f1f5fb", muted="#b4c0d3")
        _, receipt = self.propose(request="two", source=self.theme(colors=both))
        quiet = StartPageReviewDialog(self.service, receipt)
        self.addCleanup(quiet.reject)
        self.assertTrue(quiet.notes.isHidden())

    def test_style_patch_cannot_carry_native_or_unknown_configuration(self):
        for patch in (
            {"agent_access": True},
            {"colors": {"cookie_value": "#ffffff"}},
            {"colors": {"bg": "url(https://example.test)"}},
            {"css": "</style>"},
            {"all_profiles": True},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                parse_page(self.theme(**patch))
