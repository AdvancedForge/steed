"""Takeover review, pinned tabs, Take Back and explicit shared YOLO controls."""

import json
import unittest
from unittest.mock import patch

import test_live_tabs as live_fixture
from prompt_pattern import check_prompt
from PyQt6.QtCore import QUrl

from browser.layout_format import LAYOUT_EXAMPLE
from browser.start_page_format import EXAMPLE
from services.live_control import resolve
from services.task_policy import TaskPermissionError
from ui.live_control_review import LiveControlDialog
from ui.prompts import MessageBox as QMessageBox


class AgentControlUITests(unittest.TestCase):
    setUpClass = classmethod(live_fixture.LiveTabsTests.setUpClass.__func__)
    tearDownClass = classmethod(live_fixture.LiveTabsTests.tearDownClass.__func__)
    setUp = live_fixture.LiveTabsTests.setUp
    tearDown = live_fixture.LiveTabsTests.tearDown
    wait_for = live_fixture.LiveTabsTests.wait_for
    command = live_fixture.LiveTabsTests.command
    window = live_fixture.LiveTabsTests.window
    task = live_fixture.LiveTabsTests.task

    def test_takeover_requests_one_popup_and_take_back_cannot_be_replayed(self):
        window, view = self.window()
        task = self.task()
        receipt = self.command(
            "browser.request_control", task_id=task, request_id="handoff"
        )
        self.assertEqual(receipt["state"], "requested")
        self.assertNotIn("Live fixture", json.dumps(receipt))
        self.assertNotIn(self.origin, json.dumps(receipt))
        queue = self.registry.task_approvals
        self.wait_for(lambda: isinstance(queue.dialog, LiveControlDialog))
        # Plain words, the same as Give tab control, in the pattern every
        # agent permission uses: one question, one sentence, Allow then Deny.
        self.assertEqual(queue.dialog.windowTitle(), "Let the agent use this tab?")
        self.assertEqual(
            queue.dialog.summary.text(),
            f"The agent can see and read this page, scroll, follow links on "
            f"{view.url().host()} and fill in forms, signed in as you. You "
            "press buttons and send forms yourself: it shows you which one.",
        )
        allow, _ = check_prompt(self, queue.dialog)
        self.assertIs(allow, queue.dialog.allow_button)
        allow.click()
        self.assertEqual(
            self.command("browser.control_status", task_id=task, request_id="handoff")[
                "state"
            ],
            "approved",
        )
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(len(tabs), 1)
        self.assertTrue(tabs[0]["session_id"])
        window._take_back_tab(view)
        self.assertIsNone(self.service.backend.live_session(view))
        repeat = self.command(
            "browser.request_control", task_id=task, request_id="handoff"
        )
        self.assertEqual(repeat["state"], "returned")
        self.assertIsNone(self.service.backend.live_session(view))

    def test_all_tabs_with_a_steed_page_in_front_are_offered_to_untick(self):
        # Round 8 (power): "summarise my open tabs" with eleven website tabs
        # and steed:memory in front was refused twice (more than ten; a
        # Steed page in front).
        from PyQt6.QtCore import Qt

        window, view = self.window()
        for _ in range(10):
            window._new_tab(url=self.origin + "/live")
        window._new_tab(url="steed:memory")
        self.wait_for(
            lambda: sum(t.url().scheme() == "http" for t in window.tabs) == 11
        )
        task = self.task()
        receipt = self.command(
            "browser.request_control",
            task_id=task,
            request_id="all-tabs",
            selection="profile_tabs",
        )
        self.assertEqual(receipt["state"], "requested")
        queue = self.registry.task_approvals
        self.wait_for(lambda: isinstance(queue.dialog, LiveControlDialog))
        dialog = queue.dialog
        self.assertEqual(dialog.windowTitle(), "Let the agent use these 11 tabs?")
        self.assertEqual(dialog.tab_list.count(), 11)
        kept = dialog.offered[0]
        dialog.tab_list.item(0).setCheckState(Qt.CheckState.Unchecked)
        dialog.allow_button.click()
        status = self.command(
            "browser.control_status", task_id=task, request_id="all-tabs"
        )
        self.assertEqual(status["state"], "approved")
        self.assertEqual((status["tabs_shared"], status["tabs_not_shared"]), (10, 1))
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(len(tabs), 10)
        self.assertNotIn(kept.agent_tab_id, {t["tab_id"] for t in tabs})
        # "This tab" with the Steed page still in front: the website tab
        # used last, as Give tab control offers.
        other = self.task()
        window._switch_tab(window.tabs.index(view))
        window._switch_tab(len(window.tabs) - 1)
        self.assertEqual(window.tabs[window.current_tab_index].url().scheme(), "steed")
        self.command("browser.request_control", task_id=other, request_id="this-tab")
        self.wait_for(
            lambda: (
                isinstance(queue.dialog, LiveControlDialog)
                and queue.dialog.task_id == other
            )
        )
        self.assertEqual(queue.dialog.views(), [view])
        queue.dialog.deny_button.click()

    def test_no_website_tab_is_refused_in_plain_words(self):
        from services.agent_errors import AgentRequestError

        window, view = self.window()
        window._navigate_to_url("steed:memory")
        task = self.task()
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.request_control", task_id=task, request_id="nothing")
        self.assertEqual(refused.exception.code, "no_shareable_tabs")
        self.assertIn("Steed's own pages", str(refused.exception))
        self.assertNotIn("one to ten", str(refused.exception))

    def test_a_chat_is_offered_only_its_own_profiles_tabs(self):
        # A chat started in another profile's window asked for "this tab" and
        # was offered the tab of whichever window was in front.
        from services.agent_errors import AgentRequestError

        window, view = self.window()  # A Work window in front.
        task = self.task()
        self.service.store.record_event(task, "chat.profile", {"profile": "global"})
        for selection in ("current_tab", "profile_tabs"):
            with self.assertRaises(AgentRequestError) as refused:
                self.command(
                    "browser.request_control",
                    task_id=task,
                    request_id="other-" + selection.replace("_", "-"),
                    selection=selection,
                )
            self.assertEqual(refused.exception.code, "other_profile")
            self.assertIn("global", str(refused.exception))
        self.app.processEvents()
        self.assertIsNone(self.registry.task_approvals.dialog)
        self.assertEqual(self.service.store.grants(task), [])
        self.assertIsNone(self.service.backend.live_session(view))
        # A chat of this window's own profile asks as before.
        own = self.task()
        self.service.store.record_event(own, "chat.profile", {"profile": "work"})
        receipt = self.command(
            "browser.request_control", task_id=own, request_id="own-tab"
        )
        self.assertEqual(receipt["state"], "requested")
        self.wait_for(
            lambda: isinstance(self.registry.task_approvals.dialog, LiveControlDialog)
        )
        self.registry.task_approvals.dialog.deny_button.click()

    def test_a_tab_you_already_handed_over_needs_no_second_approval(self):
        window, view = self.window()
        task = self.task()
        # You give the tab from the sidebar and approve it once.
        grant = window.delegate_tabs(task)
        self.service.approve_grant(task, grant.grant_id)
        self.assertIsNotNone(self.service.backend.live_session(view))
        context = self.command("browser.context", task_id=task)
        self.assertEqual(context["controlled_tabs"], 1)
        # The agent then asks for the same tab: it already has it.
        receipt = self.command(
            "browser.request_control", task_id=task, request_id="fill-customer-1"
        )
        self.assertEqual(receipt["state"], "approved")
        self.assertEqual(receipt["grant_id"], grant.grant_id)
        self.app.processEvents()
        self.assertIsNone(self.registry.task_approvals.dialog)
        self.assertEqual(
            self.command(
                "browser.control_status", task_id=task, request_id="fill-customer-1"
            )["state"],
            "approved",
        )
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(len(tabs), 1)
        self.assertTrue(tabs[0]["session_id"])

    def test_giving_control_of_a_tab_already_handed_over_works(self):
        window, view = self.window()
        task = self.task()
        # The agent asks while a review is still open; you hand the tab over
        # from the sidebar meanwhile.
        self.command("browser.request_control", task_id=task, request_id="both")
        grant = window.delegate_tabs(task)
        self.service.approve_grant(task, grant.grant_id)
        receipt = resolve(
            self.service, self.service.control_requests[task, "both"], approve=True
        )
        self.assertEqual(receipt["state"], "approved")
        self.assertIsNotNone(self.service.backend.live_session(view))
        self.assertEqual(len(self.command("browser.tabs", task_id=task)["tabs"]), 1)
        # Giving the same tab again from the sidebar asks nothing new.
        again = window.delegate_tabs(task)
        self.assertEqual((again.grant_id, again.status), (grant.grant_id, "approved"))
        self.assertIsNotNone(self.service.backend.live_session(view))

    def test_the_button_choice_in_the_review_counts_for_a_tab_already_handed_over(
        self,
    ):
        window, view = self.window()
        task = self.task()
        # The review is open; meanwhile you hand the tab over letting it press
        # buttons, then answer the review keeping buttons for yourself.
        self.command("browser.request_control", task_id=task, request_id="ask")
        grant = window.delegate_tabs(task, send_forms=True)
        self.service.approve_grant(task, grant.grant_id)
        receipt = resolve(
            self.service,
            self.service.control_requests[task, "ask"],
            approve=True,
            send_forms=False,
        )
        self.assertEqual(receipt["state"], "approved")
        self.assertNotEqual(receipt["grant_id"], grant.grant_id)
        actions = self.service._grants[task][1].scope.actions
        self.assertNotIn("submit", actions)
        self.assertNotIn("computer", actions)
        self.assertIsNotNone(self.service.backend.live_session(view))
        # Asked again for the same tab, it needs no review and gains nothing.
        receipt = self.command(
            "browser.request_control", task_id=task, request_id="again"
        )
        self.assertEqual(receipt["state"], "approved")
        self.assertNotIn("submit", self.service._grants[task][1].scope.actions)

    def test_profile_change_makes_pinned_takeover_stale(self):
        window, view = self.window()
        task = self.task()
        self.command("browser.request_control", task_id=task, request_id="stale")
        window._switch_to_profile("global")
        receipt = resolve(
            self.service, self.service.control_requests[task, "stale"], approve=True
        )
        self.assertEqual(receipt["state"], "stale")
        self.assertFalse(self.service._grants)
        self.assertFalse(self.service.live_tabs.offers)

    def test_navigation_to_another_site_makes_pinned_takeover_stale(self):
        _, view = self.window()
        task = self.task()
        self.command("browser.request_control", task_id=task, request_id="origin-pin")
        view.setUrl(QUrl(self.origin.replace("127.0.0.1", "localhost") + "/live"))
        self.wait_for(lambda: view.url().host() == "localhost")
        receipt = resolve(
            self.service,
            self.service.control_requests[task, "origin-pin"],
            approve=True,
        )
        self.assertEqual(receipt["state"], "stale")
        self.assertFalse(self.service._grants)

    def test_enabling_auto_mode_approves_an_already_visible_takeover_popup(self):
        _, view = self.window()
        task = self.task()
        self.command("browser.request_control", task_id=task, request_id="pending-auto")
        self.wait_for(
            lambda: isinstance(self.registry.task_approvals.dialog, LiveControlDialog)
        )
        self.service.set_auto_approval(True)
        self.wait_for(
            lambda: (
                self.service.control_requests[task, "pending-auto"].state == "approved"
            )
        )
        self.assertIsNotNone(self.service.backend.live_session(view))

    def test_auto_mode_applies_layout_and_start_page_reviews(self):
        self.window()
        self.service.set_auto_approval(True)
        task = self.task()
        self.command(
            "layout.propose",
            task_id=task,
            request_id="auto-layout",
            source=json.dumps(LAYOUT_EXAMPLE),
        )
        self.wait_for(
            lambda: (
                self.service.layouts.get(task, "auto-layout").state
                != "awaiting_approval"
            )
        )
        self.assertEqual(self.service.layouts.get(task, "auto-layout").state, "applied")
        self.command(
            "start_page.propose",
            task_id=task,
            request_id="auto-page",
            source=json.dumps(EXAMPLE),
        )
        self.wait_for(
            lambda: (
                self.service.start_pages.get(task, "auto-page").state
                != "awaiting_approval"
            )
        )
        self.assertEqual(
            self.service.start_pages.get(task, "auto-page").state, "applied"
        )

    def test_customization_proposals_open_a_review_or_apply_in_auto_mode(self):
        from services.customization_proposals import EXAMPLES
        from ui.customization_review import CustomizationReviewDialog

        self.window()
        task = self.task()
        self.command(
            "customization.propose",
            task_id=task,
            request_id="script",
            source=json.dumps(EXAMPLES["user_script"]),
        )
        queue = self.registry.task_approvals
        self.wait_for(lambda: isinstance(queue.dialog, CustomizationReviewDialog))
        queue.dialog.decline()
        self.assertEqual(
            self.service.customizations.get(task, "script").state, "denied"
        )
        self.service.set_auto_approval(True)
        self.command(
            "customization.propose",
            task_id=task,
            request_id="app",
            source=json.dumps(EXAMPLES["panel_app"]),
        )
        self.wait_for(
            lambda: (
                self.service.customizations.get(task, "app").state
                != "awaiting_approval"
            )
        )
        self.assertEqual(self.service.customizations.get(task, "app").state, "applied")

    def test_auto_mode_takes_over_exact_selection_without_a_popup(self):
        _, view = self.window()
        self.service.set_auto_approval(True)
        task = self.task()
        receipt = self.command(
            "browser.request_control", task_id=task, request_id="automatic"
        )
        self.assertEqual(receipt["state"], "approved")
        self.assertIsNotNone(self.service.backend.live_session(view))
        self.app.processEvents()
        self.assertIsNone(self.registry.task_approvals.dialog)

    def test_auto_mode_applies_panel_proposals_without_an_extra_review(self):
        self.window()
        self.service.set_auto_approval(True)
        task = self.task()
        source = {
            "version": 1,
            "name": "Synthetic task panel",
            "widgets": [{"id": "task", "kind": "task", "title": "Task"}],
        }
        self.command(
            "panel.propose",
            task_id=task,
            request_id="automatic-panel",
            source=json.dumps(source),
        )
        self.wait_for(
            lambda: (
                self.service.data_panels.get(task, "automatic-panel").state
                != "awaiting_approval"
            )
        )
        self.assertEqual(
            self.service.data_panels.get(task, "automatic-panel").state, "applied"
        )
        self.assertIsNone(self.registry.task_approvals.dialog)

    def test_mode_requires_desktop_confirmation_and_agents_cannot_enable_it(self):
        window, _ = self.window()
        with patch(
            "browser.browser_window.QMessageBox.warning",
            return_value=QMessageBox.StandardButton.No,
        ):
            window.auto_approval_action.setChecked(True)
        self.assertFalse(self.service.auto_approve_requests)
        self.assertFalse(window.auto_approval_action.isChecked())
        with patch(
            "browser.browser_window.QMessageBox.warning",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            window.auto_approval_action.setChecked(True)
        self.assertTrue(self.service.auto_approve_requests)
        self.assertTrue(window.auto_approval_notice.isVisible())
        window.auto_approval_action.setChecked(False)
        task = self.task()
        future = self.service.client(task).submit("set_auto_approval", enabled=True)
        self.wait_for(future.done)
        with self.assertRaises(TaskPermissionError):
            future.result()
        self.assertFalse(self.service.auto_approve_requests)
