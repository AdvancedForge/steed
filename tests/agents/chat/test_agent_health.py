"""Connection/read facts, offline drafts and sanitized failure recovery guidance."""

import time
import unittest

from agents.gateway import test_agent_gateway as gateway
from agents.providers import test_html_agents as html
from browser.agents.chat.agent_sidebar import AgentSidebar


class AgentHealthTests(unittest.TestCase):
    setUpClass = classmethod(html.HtmlAgentTests.setUpClass.__func__)
    tearDownClass = classmethod(html.HtmlAgentTests.tearDownClass.__func__)
    setUp = html.HtmlAgentTests.setUp
    tearDown = html.HtmlAgentTests.tearDown
    wait_for = html.HtmlAgentTests.wait_for
    command = html.HtmlAgentTests.command
    sidebar = html.HtmlAgentTests.sidebar
    connect_task = html.HtmlAgentTests.connect_task
    loaded = html.HtmlAgentTests.loaded
    value = html.HtmlAgentTests.value
    input = html.HtmlAgentTests.input
    click = html.HtmlAgentTests.click

    def test_read_is_not_working_and_offline_drafts_survive_reconnection_without_send(
        self,
    ):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.service.send_message(task, "One explicit message")
        self.assertEqual(sidebar.state["messages"][0]["delivery"], "Waiting to be read")
        self.command("conversation.read", task_id=task)
        self.assertEqual(sidebar.state["messages"][0]["delivery"], "Read by agent")
        self.assertFalse(sidebar.state["activity"]["busy"])
        self.service.external_connection(task, False)
        self.wait_for(
            lambda: self.value(
                sidebar,
                "!composer.disabled && document.getElementById('send').disabled",
            )
        )
        self.assertEqual(sidebar.state["connection"]["state"], "disconnected")
        self.input(sidebar, "Offline draft")
        sidebar.surface.reload()
        self.wait_for(lambda: sidebar.surface.ready)
        self.wait_for(lambda: self.value(sidebar, "composer.value === 'Offline draft'"))
        self.service.external_connection(task, True)
        self.wait_for(
            lambda: self.value(sidebar, "!document.getElementById('send').disabled")
        )
        self.assertEqual(len(self.service.messages.read(task)["messages"]), 1)
        self.assertEqual(sidebar.draft, "Offline draft")
        self.service.cancel_task(task)
        self.assertTrue(sidebar.state["can_draft"])
        self.assertFalse(sidebar.state["active"])

    def test_pending_approval_is_visible_without_claiming_generic_agent_work(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar)
        self.command("grant.request", task_id=task, scope={"actions": ["artifact"]})
        self.assertEqual(sidebar.state["activity"]["title"], "Approval requested")
        self.assertFalse(sidebar.state["activity"]["busy"])
        self.assertEqual(sidebar.state["connection"]["label"], "Connected")

    def test_tool_failure_is_task_scoped_sanitized_and_dismissible(self):
        _, sidebar = self.loaded()
        first = self.connect_task(sidebar, "First")
        second = self.connect_task(sidebar, "Second")
        self.service.store.record_event(
            first,
            "client.rejected",
            {"command": "page.click", "code": "native_input_timeout"},
        )
        self.service.changed.emit()
        self.assertIsNone(sidebar.state["failure"])
        sidebar.select_task(first)
        self.wait_for(
            lambda: self.value(
                sidebar,
                "document.getElementById('failure-guidance').textContent.includes('may already have reached')",
            )
        )
        self.assertEqual(sidebar.state["failure"]["action"], "receipts")
        self.value(
            sidebar,
            "document.querySelector('[data-action=dismiss_failure]').click(); true",
        )
        self.wait_for(lambda: sidebar.state["failure"] is None)
        self.service.store.record_event(
            first,
            "client.rejected",
            {"command": "PRIVATE_PAYLOAD", "code": "PRIVATE_EXCEPTION"},
        )
        self.service.changed.emit()
        self.assertNotIn("PRIVATE_", str(sidebar.state))
        self.assertEqual(sidebar.state["failure"]["code"], "operation_failed")
        sidebar.select_task(second)
        self.assertIsNone(sidebar.state["failure"])

    def test_your_tab_coming_back_is_one_quiet_line_that_goes_by_itself(self):
        # Round 10 (ai): "Your tab is yours again" with its Dismiss button
        # took a quarter of the chat until dismissed by hand.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar, "Fill")
        sidebar.select_task(task)
        self.value(sidebar, "quietNoticeMs = 400; true")
        self.service.store.record_event(
            task, "session.live_returned", {"reason": "taken_back"}
        )
        self.service.changed.emit()
        self.assertEqual(sidebar.state["failure"]["code"], "tab_returned")
        notice = "document.getElementById('tool-failure')"
        self.wait_for(lambda: self.value(sidebar, f"!{notice}.hidden"))
        self.assertEqual(
            self.value(
                sidebar,
                # Its words and nothing else: no buttons, no blank lines (its
                # words wrap where the sidebar is narrow, round 18).
                f"""(() => {{ const box = {notice}, title = $('failure-title');
                  const words = $('failure-guidance');
                  return [box.classList.contains('quiet'), !$('failure-close').hidden,
                    getComputedStyle(box.querySelector('.failure-actions')).display,
                    box.getBoundingClientRect().height <= title.getBoundingClientRect().height
                      + words.getBoundingClientRect().height + 16,
                    box.title]; }})()""",
            ),
            [
                True,
                True,
                "none",
                True,
                "Your tab is yours again. You took it back. Give tab control… hands "
                "it over again.",
            ],
        )
        # It goes once it has been in view a while.
        self.wait_for(lambda: sidebar.state["failure"] is None)
        self.wait_for(lambda: self.value(sidebar, f"{notice}.hidden"))
        # A refusal you may act on stays a card, until you dismiss it.
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "page.click", "code": "native_input_timeout"},
        )
        self.service.changed.emit()
        self.wait_for(lambda: self.value(sidebar, f"!{notice}.hidden"))
        self.assertFalse(self.value(sidebar, f"{notice}.classList.contains('quiet')"))
        self.assertTrue(self.value(sidebar, "$('failure-close').hidden"))
        until = time.monotonic() + 0.8
        self.wait_for(lambda: time.monotonic() > until)
        self.assertIsNotNone(sidebar.state["failure"])

    def test_notices_fit_the_narrow_sidebar_whole(self):
        # Round 18 (ai): in the sidebar, "The agent no longer has your tab"
        # was cut to "You to…", its hover said "Tab control (tab_returned)",
        # and "Page session is no longer available" took about 200px of the
        # chat, a third of it blank lines from the page's own source.
        from PyQt6.QtCore import Qt

        window, sidebar = self.loaded()
        task = self.connect_task(sidebar, "Fill")
        sidebar.select_task(task)
        window.resizeDocks([sidebar], [300], Qt.Orientation.Horizontal)
        self.wait_for(lambda: self.value(sidebar, "innerWidth <= 320"))
        self.value(sidebar, "quietNoticeMs = 600000; true")
        self.service.store.record_event(
            task, "session.live_returned", {"reason": "revoked"}
        )
        self.service.changed.emit()
        notice = "document.getElementById('tool-failure')"
        self.wait_for(
            lambda: self.value(
                sidebar,
                f"!{notice}.hidden && $('failure-guidance').textContent"
                " === 'You took back its access.'",
            )
        )
        self.assertEqual(
            self.value(
                sidebar,
                """(() => { const words = $('failure-guidance'), title = $('failure-title');
                  return [words.scrollWidth <= words.clientWidth,
                    title.scrollWidth <= title.clientWidth, title.title]; })()""",
            ),
            [True, True, ""],
        )
        # A card to act on: its words and buttons, and no blank lines.
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "page.inspect", "code": "session_not_owned"},
        )
        self.service.changed.emit()
        self.wait_for(
            lambda: self.value(
                sidebar,
                "$('failure-title').textContent === 'Page session is no longer"
                f" available' && !{notice}.classList.contains('quiet')",
            )
        )
        tall, parts = self.value(
            sidebar,
            f"""(() => {{ const box = {notice}, style = getComputedStyle(box);
              const shown = [...box.children].filter(part => part.offsetParent);
              return [box.getBoundingClientRect().height,
                shown.reduce((sum, part) => sum + part.getBoundingClientRect().height, 0)
                + parseFloat(style.paddingTop) + parseFloat(style.paddingBottom)]; }})()""",
        )
        self.assertLessEqual(tall, parts + 14)
        self.assertEqual(self.value(sidebar, "$('failure-title').title"), "")

    def test_refusals_the_agent_recovers_from_show_no_card(self):
        # A page that changed under the agent (it looks again) isn't yours
        # to fix; a later one that is yours shows, without its internal code.
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar, "Fill")
        sidebar.select_task(task)
        self.service.store.record_event(
            task, "client.rejected", {"command": "page.act", "code": "stale_snapshot"}
        )
        self.service.changed.emit()
        self.assertIsNone(sidebar.state["failure"])
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "page.act", "code": "action_out_of_scope"},
        )
        self.service.changed.emit()
        self.assertEqual(sidebar.state["failure"]["code"], "action_out_of_scope")
        self.wait_for(
            lambda: self.value(
                sidebar,
                "document.getElementById('failure-title').textContent"
                " === 'Action outside approved access'",
            )
        )
        self.assertNotIn(
            "page.act",
            self.value(sidebar, "document.getElementById('tool-failure').innerText"),
        )
        # The agent then recovers from something by itself: the card goes.
        self.service.store.record_event(
            task, "client.rejected", {"command": "page.act", "code": "stale_capture"}
        )
        self.service.changed.emit()
        self.assertIsNone(sidebar.state["failure"])
        # Its own wrong call (round 9: reading by an address it was never
        # sent) is no refusal of yours: it was told why and read the tab
        # another way, so no card ("Steed didn't let the agent read your tab").
        for code in ("page_not_shared", "page_not_open"):
            self.service.store.record_event(
                task, "client.rejected", {"command": "browser.read_tab", "code": code}
            )
            self.service.changed.emit()
            self.assertIsNone(sidebar.state["failure"])

    def test_a_refusal_with_nothing_to_check_says_so_plainly(self):
        _, sidebar = self.loaded()
        task = self.connect_task(sidebar, "What does this page say?")
        sidebar.select_task(task)
        # The agent tried to read one of Steed's own pages.
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "browser.read_tab", "code": "steed_page"},
        )
        self.service.changed.emit()
        failure = sidebar.state["failure"]
        self.assertEqual(failure["title"], "Agents can't read Steed's own pages")
        self.assertIn("Nothing was changed", failure["guidance"])
        self.assertIsNone(failure["action"])
        # Nothing to check: Dismiss only.
        self.wait_for(
            lambda: self.value(
                sidebar,
                "!document.getElementById('tool-failure').hidden"
                " && document.getElementById('failure-details').hidden",
            )
        )
        # A refusal Steed has no words for reads calmly, and only says what
        # is known.
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "browser.read_tab", "code": "something_new"},
        )
        self.service.changed.emit()
        failure = sidebar.state["failure"]
        # Round 8 (power): "Steed couldn't do one thing the agent asked…
        # Receipts shows what came of it": what was refused, in plain words.
        self.assertEqual(failure["title"], "Steed didn't let the agent read your tab")
        self.assertNotIn("verification", failure["guidance"])
        self.assertNotIn("failed", failure["title"])
        self.assertNotIn("Receipts", failure["guidance"])
        self.assertIsNone(failure["action"])  # Nothing to check: Dismiss only.
        # Asking for tabs with only Steed's pages open says what to do.
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "browser.request_control", "code": "no_shareable_tabs"},
        )
        self.service.changed.emit()
        failure = sidebar.state["failure"]
        self.assertEqual(failure["title"], "No website tab to hand over")
        self.assertIn("Open the website", failure["guidance"])
        # In one of your apps, it may have gone through: where to see that.
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "app.call_tool", "code": "something_new"},
        )
        self.service.changed.emit()
        failure = sidebar.state["failure"]
        self.assertEqual(
            failure["title"], "Steed didn't let the agent use one of your apps"
        )
        self.assertNotIn("Receipts", failure["guidance"])
        self.wait_for(
            lambda: self.value(
                sidebar,
                "!document.getElementById('failure-details').hidden && "
                "document.getElementById('failure-details').textContent"
                " === 'See what it did'",
            )
        )


class GatewayHealthTests(unittest.TestCase):
    setUpClass = classmethod(gateway.AgentGatewayTests.setUpClass.__func__)
    tearDownClass = classmethod(gateway.AgentGatewayTests.tearDownClass.__func__)
    setUp = gateway.AgentGatewayTests.setUp
    wait_for = gateway.AgentGatewayTests.wait_for
    connect = gateway.AgentGatewayTests.connect
    receive = gateway.AgentGatewayTests.receive
    call = gateway.AgentGatewayTests.call
    start = gateway.AgentGatewayTests.start

    def tearDown(self):
        if hasattr(self, "sidebar"):
            self.sidebar.detach()
            self.sidebar.close()
        gateway.AgentGatewayTests.tearDown(self)

    def test_real_validation_and_execution_failures_notify_selected_conversation(self):
        socket = self.connect()
        task = self.start(socket)
        self.sidebar = AgentSidebar(self.service)
        self.sidebar.select_task(task)
        response = self.call(
            socket, "grant.request", scope={"actions": ["unsupported"]}
        )
        self.assertEqual(response["error"]["code"], "invalid_scope")
        # The agent fixes its own request: nothing for you to do.
        self.assertIsNone(self.sidebar.state["failure"])
        response = self.call(socket, "session.open")
        self.assertEqual(response["error"]["code"], "approval_required")
        self.assertEqual(self.sidebar.state["failure"]["code"], "approval_required")
        self.assertEqual(self.service.store.grants(task), [])
