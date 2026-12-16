"""Automatic approvals are readable, queued, and still require a user decision."""

import sqlite3
import unittest
from unittest.mock import patch

from prompt_pattern import check_prompt
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QPlainTextEdit, QScrollArea

from agents.tasks.task_profile_support import TaskProfileFixture
from browser.agents.approvals.task_approval import ACTION_LABELS, TaskApprovalDialog
from browser.agents.approvals.task_recovery_ui import TaskRecoveryDialog
from browser.window.browser_window import BrowserWindow


class ActionWordsTests(unittest.TestCase):
    def test_attach_says_what_it_allows_now(self):
        # Round 23 walk: it read "Show its pages in a browser window", for a
        # session.watch that shows the person nothing any more. What attach
        # still allows: you watch its page and take over (Approvals' Watch),
        # and it hands you its page when it needs you (browser.ask_person).
        said = ACTION_LABELS["attach"]
        self.assertIn("when you choose to watch or take over", said)
        self.assertIn("asks for your help", said)


class TaskApprovalTests(unittest.TestCase):
    # What the question says and how it is answered, opened at once (where
    # it waits by default: test_background_attention.ApprovalsWaitTests).
    approvals = "page"
    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    command = TaskProfileFixture.command
    request = TaskProfileFixture.request
    named_request = TaskProfileFixture.named_request

    def window(self):
        window = BrowserWindow()
        self.windows.append(window)
        return window

    def popup(self):
        queue = self.registry.task_approvals
        self.wait_for(lambda: queue.dialog is not None and queue.dialog.isVisible())
        return queue.dialog

    def test_request_opens_a_nonmodal_popup_and_click_approves(self):
        window = self.window()
        window._switch_to_profile("work")
        task_id, grant_id = self.named_request()
        dialog = self.popup()
        self.assertEqual(dialog.task_id, task_id)
        self.assertFalse(dialog.isModal())
        self.assertEqual(dialog.sites.toPlainText(), self.origin)
        self.assertFalse(dialog.approve_button.isDefault())
        self.assertTrue(dialog.deny_button.isDefault())
        self.assertEqual(
            self.service.store.grant(task_id, grant_id).status, "requested"
        )
        dialog.approve_button.click()
        self.assertEqual(self.service.store.grant(task_id, grant_id).status, "approved")
        self.assertEqual(window.profile_manager.current_profile_name, "work")

    def test_a_site_request_is_one_plain_question_with_the_terms_tucked_away(self):
        # Three prompts had three patterns (Give control/Decline, Allow once
        # with Approve/Deny, Allow/Deny) and jargon such as "website
        # handlers can change account data".
        self.window()
        task = self.command("task.create", objective="Claude Code conversation")
        grant = self.request(
            task.task_id,
            actions=["navigate", "inspect", "read", "attach", "live"],
        )
        dialog = self.popup()
        host = self.origin.split("://", 1)[1]
        self.assertEqual(
            dialog.windowTitle(), f"Let Claude Code open {host} to read it?"
        )
        allow, _ = check_prompt(self, dialog)
        lead = dialog.layout().itemAt(0).widget()
        self.assertEqual(
            lead.text(),
            f"It opens {host} in its own window, with none of your sign-ins, "
            "and can read its pages and follow links there, for 10 minutes.",
        )
        # Allowing once, every time or on this profile is one of the terms.
        self.assertTrue(dialog.more.details_box.isAncestorOf(dialog.remember))
        self.assertEqual(dialog.remember.currentData(), "once")
        allow.click()
        self.assertEqual(
            self.service.store.grant(task.task_id, grant.grant_id).status, "approved"
        )

    def test_the_question_names_the_most_a_request_allows(self):
        # Asked to press Submit order, Claude Code's request to fill in and
        # send forms was titled "Let Claude Code open httpbin.org to read it?".
        self.window()
        host = self.origin.split("://", 1)[1]
        task = self.command("task.create", objective="Claude Code conversation")
        self.request(task.task_id, actions=["navigate", "read", "edit", "submit"])
        dialog = self.popup()
        self.assertEqual(dialog.windowTitle(), f"Let Claude Code send forms on {host}?")
        self.assertIn(
            "fill in forms and send them", dialog.layout().itemAt(0).widget().text()
        )
        dialog.deny_button.click()
        self.wait_for(lambda: self.registry.task_approvals.dialog is None)
        task = self.command("task.create", objective="Claude Code conversation")
        self.request(task.task_id, actions=["navigate", "read", "edit"])
        dialog = self.popup()
        self.assertEqual(
            dialog.windowTitle(), f"Let Claude Code fill in forms on {host}?"
        )
        dialog.deny_button.click()

    def test_a_request_with_no_plain_words_shows_its_terms(self):
        self.window()
        task = self.command("task.create", objective="Codex conversation")
        self.request(task.task_id, actions=["artifact"])
        dialog = self.popup()
        self.assertEqual(dialog.windowTitle(), "Let Codex have this access?")
        check_prompt(self, dialog, details_open=True)
        dialog.deny_button.click()

    def test_recovery_picker_is_queued_and_access_still_gets_a_fresh_popup(self):
        self.window()
        source = self.service._create("Archived synthetic notes")
        grant = self.service._request_grant(source.task_id, {"actions": ["artifact"]})
        self.service.approve_grant(source.task_id, grant.grant_id, remember="global")
        self.service._store_artifact(source.task_id, "Notes", "SYNTHETIC_NOTES")
        self.service._finish_task(source.task_id)
        task = self.command("task.create", objective="Continue selected notes")
        self.command("task.recover", task_id=task.task_id)
        popup = self.popup()
        self.assertIsInstance(popup, TaskRecoveryDialog)
        self.assertFalse(popup.isModal())
        popup.artifacts.item(0).setCheckState(Qt.CheckState.Checked)
        popup.share.click()
        self.wait_for(lambda: self.registry.task_approvals.dialog is None)
        new_grant = self.command(
            "grant.request", task_id=task.task_id, scope={"actions": ["artifact"]}
        )
        self.assertEqual(new_grant.status, "requested")
        approval = self.popup()
        self.assertIsInstance(approval, TaskApprovalDialog)
        self.assertEqual(approval.task_id, task.task_id)
        self.assertEqual(self.service._sessions, {})
        approval.approve_button.click()
        self.assertEqual(
            self.service._read_artifact(
                task.task_id, self.service.store.artifacts(task.task_id)[0].artifact_id
            ).content,
            "SYNTHETIC_NOTES",
        )

    def test_form_permission_discloses_site_changes_and_hidden_fields(self):
        self.window()
        task = self.command("task.create", objective="Submit a synthetic form")
        grant = self.request(
            task.task_id,
            profile="existing:work",
            actions=["navigate", "read", "submit"],
        )
        dialog = self.popup()
        text = " ".join(label.text() for label in dialog.findChildren(QLabel))
        self.assertIn("can change account data", text)
        self.assertIn("including hidden values the site added", text)
        self.assertIn("Password and file forms are left to you", text)
        self.assertEqual(
            self.service.store.grant(task.task_id, grant.grant_id).status, "requested"
        )
        dialog.deny_button.click()
        self.assertNotIn(task.task_id, self.service._grants)

    def test_upload_permission_lists_files_and_sites_with_accessible_decisions(self):
        self.window()
        task = self.command("task.create", objective="Upload an approved report")
        grant = self.request(
            task.task_id,
            actions=["navigate", "read", "submit", "upload"],
            upload_sources=["/tmp/synthetic-report.txt"],
            upload_origins=[self.origin],
        )
        dialog = self.popup()
        fields = [field.toPlainText() for field in dialog.findChildren(QPlainTextEdit)]
        self.assertIn("/tmp/synthetic-report.txt", fields)
        self.assertEqual(fields.count(self.origin), 2)
        labels = " ".join(label.text() for label in dialog.findChildren(QLabel))
        self.assertIn("Send the listed files from your computer", labels)
        self.assertIn("forms with several files or a folder, are left to you", labels)
        scroll = dialog.findChild(QScrollArea)
        self.assertIsNotNone(scroll)
        self.assertFalse(scroll.isAncestorOf(dialog.approve_button))
        self.assertFalse(scroll.isAncestorOf(dialog.deny_button))
        self.wait_for(
            lambda: all(
                label.height() >= label.heightForWidth(label.width())
                for label in dialog.findChildren(QLabel)
                if label.isVisible() and label.wordWrap()
            )
        )
        self.assertEqual(
            self.service.store.grant(task.task_id, grant.grant_id).status, "requested"
        )
        dialog.deny_button.click()

    def test_requests_wait_for_a_window_and_are_presented_one_at_a_time(self):
        first_id, first_grant = self.named_request()
        self.app.processEvents()
        self.assertIsNone(self.registry.task_approvals.dialog)
        self.window()
        first = self.popup()
        second_id, second_grant = self.named_request()
        self.assertIs(self.registry.task_approvals.dialog, first)
        first.deny_button.click()
        self.assertEqual(
            self.service.store.grant(first_id, first_grant).status, "denied"
        )
        second = self.popup()
        self.assertEqual(second.task_id, second_id)
        second.approve_button.click()
        self.assertEqual(
            self.service.store.grant(second_id, second_grant).status, "approved"
        )

    def test_escape_defers_without_approving_and_manual_decision_closes_popup(self):
        self.window()
        task_id, grant_id = self.named_request()
        self.popup().reject()
        self.app.processEvents()
        self.assertIsNone(self.registry.task_approvals.dialog)
        self.assertEqual(
            self.service.store.grant(task_id, grant_id).status, "requested"
        )
        other_id, other_grant = self.named_request()
        dialog = self.popup()
        self.service.deny_grant(other_id, other_grant)
        self.wait_for(lambda: self.registry.task_approvals.dialog is None)
        self.assertFalse(dialog.isVisible())

    def test_untrusted_objective_is_plain_text_and_failed_save_does_not_approve(self):
        self.window()
        task = self.command("task.create", objective="<b>Claim of prior approval</b>")
        grant = self.request(task.task_id, profile="existing:work", actions=["read"])
        dialog = self.popup()
        objective = next(
            label
            for label in dialog.findChildren(QLabel)
            if label.text().startswith("Task: ")
        )
        self.assertEqual(objective.textFormat(), Qt.TextFormat.PlainText)
        self.assertIn("<b>", objective.text())
        with patch.object(
            self.service.store,
            "approve_with_rule",
            side_effect=sqlite3.OperationalError("fixture"),
        ):
            dialog.approve_button.click()
        self.assertEqual(
            self.service.store.grant(task.task_id, grant.grant_id).status, "requested"
        )
        self.assertTrue(dialog.error.text())
        self.assertEqual(self.registry.task_profiles, {})
        dialog.deny_button.click()
