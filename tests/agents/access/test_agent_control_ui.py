"""Takeover review, pinned tabs, Take Back and explicit shared YOLO controls."""

import json
import unittest
from unittest.mock import patch

from prompt_pattern import check_prompt
from PyQt6.QtCore import QUrl

from agents.pages.live_tabs_support import LiveTabsFixture
from browser.agents.approvals.live_control_review import LiveControlDialog
from browser.agents.pages.live_control import resolve
from browser.agents.proposals.start_page_format import EXAMPLE
from browser.agents.tasks.task_policy import TaskPermissionError
from browser.look.layout_format import LAYOUT_EXAMPLE


class AgentControlUITests(unittest.TestCase):
    # The takeover question itself, opened at once (Settings → Agents → When
    # an agent asks for approval; where it waits by default:
    # test_background_attention.ApprovalsWaitTests).
    approvals = "page"
    setUpClass = classmethod(LiveTabsFixture.setUpClass.__func__)
    tearDownClass = classmethod(LiveTabsFixture.tearDownClass.__func__)
    setUp = LiveTabsFixture.setUp
    tearDown = LiveTabsFixture.tearDown
    wait_for = LiveTabsFixture.wait_for
    command = LiveTabsFixture.command
    window = LiveTabsFixture.window
    task = LiveTabsFixture.task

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
        status = self.command(
            "browser.control_status", task_id=task, request_id="handoff"
        )
        self.assertEqual(status["state"], "approved")
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(len(tabs), 1)
        self.assertTrue(tabs[0]["session_id"])
        # Round 13: the agents asked browser.tabs after every approval (a
        # whole request, 14k and 16k tokens): the answer lists the tabs.
        self.assertEqual(status["tabs"], tabs)
        window._take_back_tab(view)
        self.assertIsNone(self.service.backend.live_session(view))
        repeat = self.command(
            "browser.request_control", task_id=task, request_id="handoff"
        )
        self.assertEqual(repeat["state"], "returned")
        self.assertIsNone(self.service.backend.live_session(view))

    def test_control_status_right_after_allow_waits_for_steeds_first_look(self):
        # Asked right after Allow, control_status listed the tab without its
        # summary while Steed's first look at it was still under way: it had
        # one only when closing the approval dialog (deleting its page's own
        # engine profile) ran that look's work first. Here the look is slow.
        from concurrent.futures import Future

        from PyQt6.QtCore import QTimer

        window, view = self.window()
        task = self.task()
        backend = self.service.backend
        inspect = backend.inspect_page

        def slow(*args, **kwargs):
            later = Future()

            def start():
                try:
                    source = inspect(*args, **kwargs)
                except Exception as error:
                    later.set_exception(error)
                    return
                source.add_done_callback(
                    lambda done: (
                        later.set_exception(done.exception())
                        if done.exception()
                        else later.set_result(done.result())
                    )
                )

            QTimer.singleShot(300, start)
            return later

        self.command("browser.request_control", task_id=task, request_id="slow")
        queue = self.registry.task_approvals
        self.wait_for(lambda: isinstance(queue.dialog, LiveControlDialog))
        with patch.object(backend, "inspect_page", slow):
            queue.dialog.allow_button.click()
            status = self.command(
                "browser.control_status", task_id=task, request_id="slow"
            )
        self.assertEqual(status["state"], "approved")
        (tab,) = status["tabs"]
        self.assertIn("characters of text", tab.get("summary", ""))
        self.assertEqual(
            status["tabs"], self.command("browser.tabs", task_id=task)["tabs"]
        )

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
        from browser.agents.tasks.agent_errors import AgentRequestError

        window, view = self.window()
        window._navigate_to_url("steed:memory")
        task = self.task()
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.request_control", task_id=task, request_id="nothing")
        self.assertEqual(refused.exception.code, "no_shareable_tabs")
        self.assertIn("Steed's own pages", str(refused.exception))
        self.assertNotIn("one to ten", str(refused.exception))

    def set_mode(self, mode):
        from browser.agents.access import access_levels

        # Each test has its own settings (a fresh profile manager).
        access_levels.set_agent_mode(self.registry.config, mode)
        self.service.set_auto_approval(mode == "yolo")

    def test_the_mode_decides_whether_using_your_tabs_asks(self):
        from browser.agents.access import access_levels
        from browser.agents.tasks.agent_errors import AgentRequestError

        window, view = self.window()
        expected = {"ask": None, "public": None, "read": False, "yolo": True}
        for mode, presses in expected.items():
            self.set_mode(mode)
            task = self.task()
            receipt = self.command(
                "browser.request_control", task_id=task, request_id="tab-" + mode
            )
            if presses is None:
                # Always ask and Read public sites: your own tabs ask.
                self.assertEqual(receipt["state"], "requested", mode)
                self.wait_for(
                    lambda: isinstance(
                        self.registry.task_approvals.dialog, LiveControlDialog
                    )
                )
                self.registry.task_approvals.dialog.deny_button.click()
                continue
            # Read everything: it may read and fill in, you press buttons.
            # YOLO: it may press them too; the banner and Take Back stay.
            self.assertEqual(receipt["state"], "approved", mode)
            actions = self.service._grants[task][1].scope.actions
            self.assertEqual("submit" in actions, presses, mode)
            self.assertTrue(window.live_bar.isVisible())
            window._take_back_tab(view)
            self.assertIsNone(self.service.backend.live_session(view))
            self.assertFalse(window.live_bar.isVisible())
        # A site set to Ask every time asks even in YOLO, and the popup queue
        # leaves it for you; a site set to Never is never offered.
        access_levels.set_site_rule(self.registry.config, view.url().host(), "ask")
        task = self.task()
        receipt = self.command(
            "browser.request_control", task_id=task, request_id="asked"
        )
        self.assertEqual(receipt["state"], "requested")
        queue = self.registry.task_approvals
        self.wait_for(lambda: isinstance(queue.dialog, LiveControlDialog))
        for _ in range(5):
            self.app.processEvents()
        self.assertEqual(
            self.service.control_requests[task, "asked"].state, "requested"
        )
        queue.dialog.deny_button.click()
        access_levels.set_site_rule(self.registry.config, view.url().host(), "never")
        with self.assertRaises(AgentRequestError) as refused:
            self.command(
                "browser.request_control", task_id=self.task(), request_id="never"
            )
        self.assertEqual(refused.exception.code, "site_never")

    def test_the_popup_answers_for_the_site_or_the_whole_chat(self):
        from browser.agents.access import access_levels
        from browser.agents.tasks.agent_errors import AgentRequestError

        _, view = self.window()
        host = view.url().host()
        queue = self.registry.task_approvals
        # Always on this site: allowed now, and the site is trusted after.
        task = self.task()
        self.command("browser.request_control", task_id=task, request_id="a")
        self.wait_for(lambda: isinstance(queue.dialog, LiveControlDialog))
        self.assertEqual(
            [b.text() for b in queue.dialog.choices.values()],
            [
                "Always on this site",
                "Never on this site",
                "Deny everything from this chat",
            ],
        )
        queue.dialog.choices["always"].click()
        self.assertEqual(self.service.control_requests[task, "a"].state, "approved")
        self.assertEqual(access_levels.site_rule(self.registry.config, host), "allow")
        self.registry.config.set(access_levels.SITES_KEY, [])
        # Deny everything from this chat: no popup for it again.
        task = self.task()
        self.command("browser.request_control", task_id=task, request_id="b")
        self.wait_for(
            lambda: (
                isinstance(queue.dialog, LiveControlDialog)
                and queue.dialog.task_id == task
            )
        )
        queue.dialog.choices["chat"].click()
        self.assertEqual(self.service.control_requests[task, "b"].state, "denied")
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.read_tab", task_id=task, request_id="c")
        self.assertEqual(refused.exception.code, "denied_for_chat")
        # Never on this site: denied, and never offered again.
        task = self.task()
        self.command("browser.request_control", task_id=task, request_id="d")
        self.wait_for(
            lambda: (
                isinstance(queue.dialog, LiveControlDialog)
                and queue.dialog.task_id == task
            )
        )
        queue.dialog.choices["never"].click()
        self.assertEqual(self.service.control_requests[task, "d"].state, "denied")
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.request_control", task_id=self.task(), request_id="e")
        self.assertEqual(refused.exception.code, "site_never")

    def test_the_mode_decides_whether_reading_your_tab_asks(self):
        from browser.agents.access import access_levels
        from browser.agents.tasks.agent_errors import AgentRequestError

        _, view = self.window()
        for mode, state in (
            ("ask", "awaiting_approval"),
            ("public", "awaiting_approval"),
            ("read", "answered"),
            ("yolo", "answered"),
        ):
            self.set_mode(mode)
            task = self.task()
            receipt = self.command(
                "browser.read_tab", task_id=task, request_id="read-" + mode
            )
            self.wait_for(
                lambda t=task, m=mode: (
                    self.command(
                        "browser.read_tab_status", task_id=t, request_id="read-" + m
                    )["state"]
                    != "reading"
                )
            )
            self.assertEqual(
                self.command(
                    "browser.read_tab_status", task_id=task, request_id="read-" + mode
                )["state"],
                state,
                mode,
            )
            del receipt
        access_levels.set_site_rule(self.registry.config, view.url().host(), "never")
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.read_tab", task_id=self.task(), request_id="never")
        self.assertEqual(refused.exception.code, "site_never")

    def test_a_chat_is_offered_only_its_own_profiles_tabs(self):
        # A chat started in another profile's window asked for "this tab" and
        # was offered the tab of whichever window was in front.
        from browser.agents.tasks.agent_errors import AgentRequestError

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
        from browser.agents.approvals.customization_review import (
            CustomizationReviewDialog,
        )
        from browser.agents.proposals.customization_proposals import EXAMPLES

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
        # The palette's Approve All Agent Requests turns YOLO on, after the
        # same plain-words confirmation as Settings.
        with patch.object(window, "_confirm_yolo", return_value=None):
            window.auto_approval_action.setChecked(True)
        self.assertFalse(self.service.auto_approve_requests)
        self.assertFalse(window.auto_approval_action.isChecked())
        with patch.object(window, "_confirm_yolo", return_value="on"):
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
