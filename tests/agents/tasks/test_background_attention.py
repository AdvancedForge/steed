"""An agent working in the background never takes your attention (round 22:
"its task tab would inexplicably show up and block things I was doing").

While you work in a tab of your own, nothing an agent does on its own selects
a tab, raises or activates a window, takes the keyboard or puts a window over
what you are doing. Its page comes forward only when you choose (Show the
page, Approvals' Watch, a notification you click)."""

import base64
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

from agents.pages.live_tabs_support import LiveTabsFixture
from browser.agents.chat import agent_pages
from browser.agents.chat.conversation_health import latest_failure
from browser.agents.pages.page_inspector import PageInspectionError
from browser.agents.tasks.agent_errors import operation_guidance
from browser.agents.tasks.task_policy import TaskPermissionError
from browser.window.browser_window import BrowserWindow

# What a task that works by screenshots asks for (its own window, live).
VISUAL = ["navigate", "inspect", "read", "attach", "live", "visual"]
# What a Codex agent asked for to "take a screenshot of example.com" (round 23
# walk): no attach. Its page.capture was refused (visible_view_required), its
# session.watch too (attach), and it asked the person a second time.
SCREENSHOT = ["inspect", "navigate", "read", "visual"]
RED = b"<html><title>Red page</title><body style='margin:0;background:#ff1122'>x</body></html>"


def on_screen():
    """Top-level windows you could see (not the agent's own, out of sight)."""
    return {
        widget
        for widget in QApplication.topLevelWidgets()
        if widget.isVisible()
        and not widget.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    }


class PersonAtWork:
    """You, busy in a tab of your own while the agent works."""

    def flush(self):
        for _ in range(5):
            QCoreApplication.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def busy(self, window):
        """You open a tab of your own and start typing in the address bar."""
        window._new_tab(url="about:blank")
        window.activateWindow()
        field = window.address_bar.address_input
        # Suggestions off (their list is a window of its own).
        field.textEdited.disconnect(window.address_bar._suggest)
        field.setFocus()
        self.wait_for(lambda: QApplication.activeWindow() is window)
        self.wait_for(lambda: QApplication.focusWidget() is field)
        QTest.keyClicks(field, "half-typed address")
        self.assertTrue(field.editing())
        return window.tabs[window.current_tab_index]

    @contextmanager
    def left_alone(self, window):
        """What the agent does in the block leaves your tab in front, your
        window active, your keyboard and typing where they were, and no new
        window over yours, not even for a moment."""
        mine = window.tabs[window.current_tab_index]
        active = QApplication.activeWindow()
        focus = QApplication.focusWidget()
        typed = window.address_bar.address_input.text()
        before = on_screen()
        switched, raised = [], []
        switch = BrowserWindow._switch_tab

        def switching(this, index):
            if this is not window or this.tabs[index] is not mine:
                switched.append(index)  # Another tab chosen, if only for a moment.
            return switch(this, index)

        with (
            patch.object(BrowserWindow, "_switch_tab", switching),
            patch.object(BrowserWindow, "raise_", lambda this: raised.append("raise")),
            patch.object(
                BrowserWindow,
                "activateWindow",
                lambda this: raised.append("activate"),
            ),
            patch.object(
                BrowserWindow, "showNormal", lambda this: raised.append("normal")
            ),
        ):
            yield
            self.flush()
        self.assertEqual(switched, [], "the agent selected a tab")
        self.assertEqual(raised, [], "the agent raised or activated a window")
        self.assertIs(window.tabs[window.current_tab_index], mine)
        self.assertIs(QApplication.activeWindow(), active)
        self.assertIs(QApplication.focusWidget(), focus)
        self.assertEqual(window.address_bar.address_input.text(), typed)
        self.assertEqual(on_screen() - before, set(), "a window came up over yours")


class OwnPage:
    """A page of the agent's own (session.open, private), showing red."""

    def own_page(self, task, actions=VISUAL):
        self.page_fixtures["/red"] = RED
        record = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "private",
                "allow_private_network": True,
                "actions": actions,
            },
        )
        if record.status == "requested":
            self.service.approve_grant(task, record.grant_id)
        session = self.command(
            "session.open", task_id=task, profile="private"
        ).session_id
        self.command(
            "session.navigate",
            task_id=task,
            session_id=session,
            url=self.origin + "/red",
        )
        self.wait_for(lambda: self.service.backend.inspect(session).load_success)
        return session

    def sees_red(self, task, session):
        evidence = self.command("page.capture", task_id=task, session_id=session)
        image = QImage.fromData(base64.b64decode(evidence["image"]["data"]))
        pixel = image.pixelColor(2, image.height() - 3)
        self.assertGreater(pixel.red(), 220)
        self.assertLess(pixel.green(), 60)
        return evidence

    def asked(self, task):
        """What the person was asked to approve, and refused, for the task."""
        kinds = [event.kind for event in self.service.store.events(task, limit=1000)]
        return kinds.count("grant.requested"), kinds.count("permission.denied")


class AgentsLookTests(PersonAtWork, OwnPage, LiveTabsFixture, unittest.TestCase):
    """page.capture, and the clicks that follow it, without session.watch."""

    def test_its_screenshot_of_its_own_page_needs_no_watch_or_second_approval(self):
        window, _ = self.window()
        task = self.task()
        session = self.own_page(task, SCREENSHOT)
        self.assertEqual(self.asked(task), (1, 0))
        self.busy(window)
        with self.left_alone(window):
            self.sees_red(task, session)
            self.sees_red(task, session)
        self.assertEqual(self.asked(task), (1, 0), "asked or refused again")
        self.assertIsNone(latest_failure(self.service.store, task))
        self.assertNotIn(session, self.service._watchers)

    def test_its_click_after_you_leave_its_tab_takes_a_fresh_look(self):
        window, _ = self.window()
        task = self.task()
        session = self.own_page(task, ["computer"])
        # You chose to show its page: its tab, in front, where it looks.
        agent_pages.show(window, task, session)
        self.flush()
        shot = self.sees_red(task, session)
        self.busy(window)  # A tab of yours in front: its tab goes behind.
        with self.left_alone(window):
            with self.assertRaises(PageInspectionError) as moved:
                self.command(
                    "page.click",
                    task_id=task,
                    session_id=session,
                    capture_id=shot["capture_id"],
                    x=5,
                    y=5,
                )
            # The page it saw is no longer drawn there: it looks again, and
            # its page draws out of your sight.
            self.assertEqual(moved.exception.code, "stale_capture")
            shot = self.sees_red(task, session)
            clicked = self.command(
                "page.click",
                task_id=task,
                session_id=session,
                capture_id=shot["capture_id"],
                x=5,
                y=5,
            )
        self.assertEqual(clicked["status"], "dispatched")
        self.assertIsNone(latest_failure(self.service.store, task))

    def test_a_tab_you_handed_over_behind_yours_stays_and_both_are_told_why(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.busy(window)
        with self.left_alone(window):
            with self.assertRaises(PageInspectionError) as hidden:
                self.command("page.capture", task_id=task, session_id=session)
        self.assertEqual(hidden.exception.code, "visible_view_required")
        # The agent: it's their tab, behind, and session.watch won't help.
        told = operation_guidance("visible_view_required")
        self.assertIn("handed you", told)
        self.assertIn("behind", told)
        self.assertNotIn("session.watch", told)
        # You, in the chat (the refusal as Steed's connection records it).
        self.service.store.record_event(
            task,
            "client.rejected",
            {"command": "page.capture", "code": "visible_view_required"},
        )
        card = latest_failure(self.service.store, task)
        self.assertIn("a tab of yours that is behind another one", card["guidance"])


class AgentsAreToldTests(unittest.TestCase):
    """What Steed tells agents: a screenshot of their own page is page.capture
    alone (round 23 walk: told to call session.watch first, the agent asked
    the person a second time, for attach)."""

    def test_no_instruction_sends_an_agent_to_session_watch_before_a_screenshot(
        self,
    ):
        import agent_mcp
        from browser.agents.gateway.agent_tools import TOOLS
        from browser.agents.providers.agent_provider import CHAT_BASICS

        tools = {tool.command: tool.description for tool in TOOLS}
        said = {
            "chat basics": CHAT_BASICS,
            "connection's guide": agent_mcp.create_server("/nonexistent").instructions,
            "chats' guide": agent_mcp.CHAT_INSTRUCTIONS,
            "session.open": tools["session.open"],
            "page.capture": tools["page.capture"],
            "capture_unavailable": operation_guidance("capture_unavailable"),
            "visible_view_required": operation_guidance("visible_view_required"),
        }
        for where, text in said.items():
            with self.subTest(where):
                self.assertNotIn("session.watch", text)
        # page.capture says its own page needs nothing first; session.watch
        # that it isn't needed, and what a tab of theirs behind theirs means.
        self.assertIn("your own page", tools["page.capture"])
        self.assertIn("Not needed", tools["session.watch"])
        self.assertIn("behind", tools["session.watch"])

    def test_agents_are_told_the_person_answers_when_they_choose(self):
        # By default an agent's question waits in the agent sidebar until the
        # person opens it (Settings → Agents → When an agent asks for
        # approval): nothing tells an agent it pops up in front of them, and
        # a request still waiting says they answer when they choose, so the
        # agent waits rather than asking again.
        import re

        import agent_mcp
        from browser.agents.gateway.agent_tools import TOOLS
        from browser.agents.providers.agent_provider import CHAT_BASICS

        guide = agent_mcp.create_server("/nonexistent").instructions
        said = {tool.command: tool.description for tool in TOOLS}
        said.update(
            {
                "chat basics": CHAT_BASICS,
                "chats' guide": agent_mcp.CHAT_INSTRUCTIONS,
                "connection's guide": guide,
                "still waiting": agent_mcp.STILL_WAITING,
            }
        )
        popup = re.compile(r"(?i)pop-?\s?ups?\b")
        for where, text in said.items():
            with self.subTest(where):
                # (A site's own popups, a setting agents may propose.)
                self.assertIsNone(popup.search(text.replace("/popups/", "/")))
        waiting = agent_mcp.STILL_WAITING
        self.assertIn("they answer when they choose", waiting)
        self.assertIn("Don't ask again", waiting)
        self.assertIn("Do not end your turn", waiting)
        self.assertIn("they answer when they choose", guide)


class AgentsWatchTests(PersonAtWork, OwnPage, LiveTabsFixture, unittest.TestCase):
    """session.watch, which agents called before each screenshot."""

    def test_its_watch_of_its_own_page_opens_no_window_and_it_still_sees(self):
        window, _ = self.window()
        task = self.task()
        session = self.own_page(task)
        self.busy(window)
        with self.left_alone(window):
            watched = self.command("session.watch", task_id=task, session_id=session)
            self.sees_red(task, session)
            again = self.command("session.watch", task_id=task, session_id=session)
            self.sees_red(task, session)
        self.assertEqual((watched["where"], again["where"]), ("out_of_sight",) * 2)
        self.assertTrue(watched["watching"])
        self.assertNotIn(session, self.service._watchers)
        # Show the page (the chat's line) is yours to choose: its tab, in front.
        tab = agent_pages.show(window, task, session)
        self.flush()
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertIs(tab.agent_page.view.parentWidget(), tab.agent_page)
        self.assertTrue(tab.agent_page.view.isVisible())
        self.sees_red(task, session)

    def test_its_watch_leaves_its_tab_behind_yours_and_it_still_sees(self):
        window, _ = self.window()
        task = self.task()
        session = self.own_page(task)
        tab = agent_pages.show(window, task, session)
        self.busy(window)
        with self.left_alone(window):
            watched = self.command("session.watch", task_id=task, session_id=session)
            self.sees_red(task, session)
        self.assertEqual(watched["where"], "out_of_sight")
        # You go to its tab: the page is there, drawn in it.
        window._switch_tab(window.tabs.index(tab))
        self.flush()
        panel = tab.agent_page
        self.assertIs(panel.view.parentWidget(), panel)
        self.assertTrue(panel.view.isVisible())
        self.assertEqual(
            self.command("session.watch", task_id=task, session_id=session)["where"],
            "in_view",
        )
        self.sees_red(task, session)

    def test_its_watch_of_a_tab_you_handed_over_leaves_it_behind(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.busy(window)
        with self.left_alone(window):
            watched = self.command("session.watch", task_id=task, session_id=session)
            with self.assertRaises(PageInspectionError) as hidden:
                self.command("page.capture", task_id=task, session_id=session)
        self.assertEqual(watched["where"], "behind")
        self.assertFalse(watched["watching"])
        self.assertEqual(hidden.exception.code, "visible_view_required")
        # Back on it yourself, the agent sees it again.
        window._switch_tab(window.tabs.index(view))
        self.flush()
        self.assertEqual(
            self.command("session.watch", task_id=task, session_id=session)["where"],
            "in_view",
        )
        self.command("page.capture", task_id=task, session_id=session)

    def test_its_watch_needs_attach_or_visual_and_asks_nothing_more(self):
        # It shows the person nothing: visual (what it draws for) is enough.
        window, _ = self.window()
        task = self.task()
        session = self.own_page(task, SCREENSHOT)
        self.busy(window)
        with self.left_alone(window):
            watched = self.command("session.watch", task_id=task, session_id=session)
            self.sees_red(task, session)
        self.assertEqual(watched["where"], "out_of_sight")
        self.assertEqual(self.asked(task), (1, 0), "asked or refused again")
        # attach alone, as agents asked for it to watch: still enough.
        task = self.task()
        session = self.own_page(task, ["navigate", "inspect", "read", "attach"])
        watched = self.command("session.watch", task_id=task, session_id=session)
        self.assertEqual(watched["where"], "out_of_sight")
        # Neither: refused, as before.
        task = self.task()
        session = self.own_page(task, ["navigate", "inspect", "read"])
        with self.assertRaises(TaskPermissionError) as refused:
            self.command("session.watch", task_id=task, session_id=session)
        self.assertEqual(refused.exception.code, "action_out_of_scope")

    def test_watch_from_approvals_brings_the_page_to_you(self):
        window, _ = self.window()
        task = self.task()
        session = self.own_page(task)
        self.busy(window)
        self.service.watch_for_person(task, session)
        self.flush()
        shown = self.service._watchers[session]
        self.assertTrue(shown.isVisible())
        self.assertIs(shown.view.page(), self.service.backend._session(session).page)
        self.sees_red(task, session)
        shown.close()
        self.flush()
        self.assertTrue(sip.isdeleted(shown) or not shown.isVisible())


class AgentsNeedYouTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """browser.ask_person: the page is yours at once and Steed says so, but it
    comes forward only when you choose (the note's click, its tab)."""

    def ask(self, task, session, request="h1"):
        notes = []

        def noted(this, summary, body="", on_click=None, *args, **kwargs):
            notes.append((summary, body, on_click, kwargs.get("kind")))
            return 0

        with patch("browser.desktop.notifications.Notifications.notify", noted):
            receipt = self.command(
                "browser.ask_person",
                task_id=task,
                session_id=session,
                request_id=request,
                reason="code",
                message="Type the code from your phone",
            )
        self.assertEqual(receipt["state"], "waiting_for_person")
        return notes

    def told(self, notes):
        (note,) = notes
        summary, body, on_click, kind = note
        self.assertIn("needs you", summary)
        self.assertIn("Type the code from your phone", body)
        self.assertEqual(kind, "needs_me")
        return on_click

    def test_a_tab_you_handed_over_stays_behind_until_you_choose(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.busy(window)
        with self.left_alone(window):
            notes = self.ask(task, session)
        # The page is yours already (the agent waits); its bar shows on it.
        self.assertEqual(self.service._controls[session].split(":")[0], "handoff")
        self.assertFalse(window.handoff_bar.isVisible())
        go = self.told(notes)
        go()  # You click the note: its tab, in front, with the bar.
        self.flush()
        self.assertIs(window.tabs[window.current_tab_index], view)
        self.assertTrue(window.handoff_bar.isVisible())
        self.assertIn("Type the code", window.handoff_bar.label.text())

    def test_its_own_page_in_a_tab_behind_yours_stays_there(self):
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        tab = agent_pages.show(window, task, session)
        self.busy(window)
        with self.left_alone(window):
            notes = self.ask(task, session)
        panel = tab.agent_page
        self.assertTrue(panel.owns_control())
        self.assertIn("Type the code from your phone", panel.label.text())
        self.told(notes)()
        self.flush()
        self.assertIs(window.tabs[window.current_tab_index], tab)

    def test_its_own_page_nobody_shows_opens_no_window_until_you_choose(self):
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        self.busy(window)
        with self.left_alone(window):
            notes = self.ask(task, session)
        self.assertNotIn(session, self.service._watchers)
        self.told(notes)()
        self.flush()
        shown = self.service._watchers[session]
        self.assertTrue(shown.isVisible())
        self.assertTrue(shown.owns_control())
        shown.close()
        self.flush()

    def test_shown_from_the_chat_its_tab_is_yours_to_use(self):
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        self.busy(window)
        self.ask(task, session)
        tab = agent_pages.show(window, task, session)
        panel = tab.agent_page
        self.assertTrue(panel.owns_control())
        self.assertIn("Type the code from your phone", panel.label.text())
        panel.give_back()
        self.assertEqual(
            self.command("browser.ask_person_status", task_id=task, request_id="h1")[
                "state"
            ],
            "done",
        )

    def test_notes_turned_off_still_leave_a_note_in_steed(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.busy(window)
        self.service.profiles.config.set("agent_notifications", False)
        with self.left_alone(window):
            notes = self.ask(task, session)
        self.assertEqual(notes, [])
        (toast,) = window._toasts
        self.assertIn("needs you", toast.findChild(QLabel).text())
        window.handoff_bar.entries[0][2].handoffs.finish(task, "h1", done=False)
        self.flush()
        self.assertFalse([t for t in window._toasts if not sip.isdeleted(t)])


class AgentsPagesAsTabsTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """Show them as tabs as it works: each page it opens joins its group
    behind your tab, without your tab leaving the front even for a moment
    (your typing, a video in full screen and the keyboard stay)."""

    def test_its_pages_join_behind_your_tab_without_a_flicker(self):
        window, _ = self.window()
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        task = self.task()
        sidebar._task_id = task
        self.service.profiles.config.set("agent_pages", "tabs")
        self.busy(window)
        before = len(window.tabs)
        with self.left_alone(window):
            _, session = self.private_window(task)
        panel = agent_pages.shown(session)
        self.assertIsNotNone(panel)
        self.assertEqual(len(window.tabs), before + 1)
        self.assertFalse(panel.tab.isVisible())
        self.assertEqual(window.tab_bar.get_current_index(), window.current_tab_index)
        # Going to it yourself shows its page there.
        window._switch_tab(window.tabs.index(panel.tab))
        self.flush()
        self.assertTrue(panel.view.isVisible())

    def test_its_tab_closing_leaves_yours_and_your_typing(self):
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        tab = agent_pages.show(window, task, session)
        self.busy(window)
        self.assertGreater(window.current_tab_index, window.tabs.index(tab))
        with self.left_alone(window):
            self.command("session.close", task_id=task, session_id=session)
            self.flush()
        self.assertNotIn(tab, window.tabs)

    def test_a_tab_opened_before_yours_keeps_yours_in_front(self):
        window, _ = self.window()
        mine = self.busy(window)
        task = self.task()
        _, session = self.private_window(task)
        window._switch_tab(window.tabs.index(mine))
        with self.left_alone(window):
            tab = window._new_tab(
                url="about:blank", return_tab=True, index=0, background=True
            )
        self.assertIs(window.tabs[0], tab)
        self.assertIs(window.tabs[window.current_tab_index], mine)
        self.assertEqual(window.tab_bar.get_current_index(), window.current_tab_index)
        self.assertFalse(tab.isVisible())
        self.assertTrue(mine.isVisible())


class StartedOutOfYourWayTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """Automations and a watch's Then… at once start an agent's work while you
    do something else: the chat starts, but nothing opens, comes forward,
    changes the chat you have open or takes the keyboard."""

    def stand_ins(self):
        """A chat that starts (no real agent here) and what it was sent."""
        from browser.agents.chat.agent_sidebar import AgentSidebar

        started, held = [], []

        def start_chat(this, agent=None, leaving=None, *, quiet=False):
            started.append(quiet)
            return "fresh"

        def hold_message(this, task_id, text):
            held.append((task_id, text))
            return True

        return (
            started,
            held,
            (
                patch.object(AgentSidebar, "start_chat", start_chat),
                patch.object(AgentSidebar, "hold_message", hold_message),
            ),
        )

    def test_a_chat_starts_without_the_sidebar_opening(self):
        window, _ = self.window()
        self.busy(window)
        started, held, patches = self.stand_ins()
        with patches[0], patches[1], self.left_alone(window):
            task = window.agent_message("Brief", send=True, new_chat=True, quiet=True)
        self.assertEqual(task, "fresh")
        self.assertEqual(started, [True])
        self.assertEqual(held, [("fresh", "Brief")])
        self.assertIsNotNone(window.agent_sidebar)
        self.assertFalse(window.agent_sidebar.isVisible())

    def test_chats_in_their_tab_stay_behind_yours(self):
        window, _ = self.window()
        window._open_agent_tab()
        self.flush()
        self.busy(window)
        started, held, patches = self.stand_ins()
        with patches[0], patches[1], self.left_alone(window):
            window.agent_message("Brief", send=True, new_chat=True, quiet=True)
        self.assertEqual(held, [("fresh", "Brief")])

    def test_no_agent_set_up_opens_nothing(self):
        from browser.agents.chat.agent_sidebar import AgentSidebar

        window, _ = self.window()
        window._toggle_agent_sidebar(True)
        self.flush()
        self.busy(window)
        # Asked by you, it would offer to add an assistant (a dialog).
        with (
            patch.object(AgentSidebar, "_agent_choices", lambda this: []),
            self.left_alone(window),
        ):
            task = window.agent_message("Brief", send=True, new_chat=True, quiet=True)
        self.assertIsNone(task)

    def test_a_watchs_then_at_once_starts_quietly_and_a_click_brings_it(self):
        window, _ = self.window()
        window._watch_alerts()
        self.busy(window)
        watch = {
            "id": "w",
            "title": "Kettle",
            "url": self.origin + "/live",
            "then": "add it to my cart",
            "then_mode": "now",
        }
        notes = []
        with (
            patch(
                "browser.desktop.notifications.Notifications.notify",
                lambda this, *args, **kwargs: notes.append((args, kwargs)) or 0,
            ),
            patch.object(BrowserWindow, "agent_message") as message,
        ):
            with self.left_alone(window):
                self.service.profiles.watches.fired.emit(watch, "It is $44.")
            self.assertTrue(message.call_args.kwargs["quiet"])
            # Asked first instead: your click starts it, in front.
            message.reset_mock()
            self.service.profiles.watches.fired.emit(
                {**watch, "then_mode": "ask"}, "It is $44."
            )
            notes[-1][1]["on_click"]()
            self.assertFalse(message.call_args.kwargs.get("quiet", False))

    def test_an_automations_chat_and_page_wait_behind_yours(self):
        window, _ = self.window()
        window._watch_alerts()
        automations = self.service.profiles.automations
        self.busy(window)
        before = len(window.tabs)
        with (
            patch(
                "browser.desktop.notifications.Notifications.notify",
                lambda this, *args, **kwargs: 0,
            ),
            patch.object(BrowserWindow, "agent_message", return_value="t") as message,
            self.left_alone(window),
        ):
            automations.chat.emit({"id": "a", "name": "Morning"}, "What's new?")
            automations.open_page.emit(self.origin + "/live")
        self.assertTrue(message.call_args.kwargs["quiet"])
        self.assertEqual(len(window.tabs), before + 1)


class AgentsQuestionsTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """An agent's question (a permission, a proposal, reading your page) shows
    beside what you are doing: nothing modal or dimmed, and the keyboard stays
    where you are typing unless you are in its chat or click the question.
    (Opened at once: Settings → Agents → When an agent asks for approval →
    Open beside your page at once; ApprovalsWaitTests has the default.)"""

    approvals = "page"

    def typing(self, window):
        """You type in the address bar of the page you have open."""
        window.activateWindow()
        field = window.address_bar.address_input
        field.setFocus()
        field.setText("half-typed address")
        self.wait_for(lambda: QApplication.focusWidget() is field)
        return field

    def asked(self):
        queue = self.service.profiles.task_approvals
        self.wait_for(lambda: queue.dialog is not None and queue.dialog.isVisible())
        return queue.dialog, queue.dialog.presentation_host()

    @contextmanager
    def steed_asks(self):
        """What Steed asks of the window system while the block runs: the
        windows it activates and the widgets it gives the keyboard. (The
        offscreen test platform activates every new window by itself, which
        a desktop told "show without activating" does not.)"""
        from PyQt6.QtWidgets import QWidget

        from browser.surfaces.html_dialog import HtmlDialog

        activated, focused = [], []
        activate, focus = HtmlDialog.activateWindow, QWidget.setFocus

        def activating(this):
            activated.append(this)
            return activate(this)

        def focusing(this, *args):
            focused.append(this)
            return focus(this, *args)

        with (
            patch.object(HtmlDialog, "activateWindow", activating),
            patch.object(QWidget, "setFocus", focusing),
        ):
            yield activated, focused
            for _ in range(20):
                QCoreApplication.processEvents()

    def kept(self, window, field, host, activated, focused):
        """It showed beside your page and asked for neither the window nor
        the keyboard."""
        from browser.surfaces.html_dialog import Scrim

        self.assertTrue(host.isVisible())
        self.assertFalse(host.isModal())
        self.assertTrue(host.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertNotIn(host, activated)
        self.assertFalse([w for w in focused if w is host or host.isAncestorOf(w)])
        self.assertFalse(any(s.isVisible() for s in window.findChildren(Scrim)))

    def test_a_permission_request_leaves_your_keyboard(self):
        window, _ = self.window()
        task = self.task()
        field = self.typing(window)
        with self.steed_asks() as (activated, focused):
            self.command(
                "grant.request",
                task_id=task,
                scope={
                    "origins": [self.origin],
                    "profile": "private",
                    "allow_private_network": True,
                    "actions": ["read", "navigate"],
                },
            )
            dialog, host = self.asked()
        self.kept(window, field, host, activated, focused)
        dialog.reject()

    def test_reading_your_page_asks_beside_it_not_over_it(self):
        # Its review held the window (modal, dimmed) like a dialog of yours.
        window, _ = self.window()
        task = self.task()
        field = self.typing(window)
        with self.steed_asks() as (activated, focused):
            receipt = self.command("browser.read_tab", task_id=task, request_id="r1")
            self.assertEqual(receipt["state"], "awaiting_approval")
            dialog, host = self.asked()
        self.kept(window, field, host, activated, focused)
        dialog.reject()

    def test_in_its_chat_the_question_takes_the_keyboard(self):
        window, _ = self.window()
        window._toggle_agent_sidebar(True)
        self.flush()
        task = self.task()
        window.activateWindow()
        chat = window.agent_sidebar.surface.view
        chat.setFocus()
        self.wait_for(
            lambda: (
                chat.isAncestorOf(QApplication.focusWidget())
                or QApplication.focusWidget() is chat
            )
        )
        self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "private",
                "allow_private_network": True,
                "actions": ["read", "navigate"],
            },
        )
        dialog, host = self.asked()
        self.wait_for(lambda: host.isAncestorOf(QApplication.focusWidget()))
        dialog.reject()


class ApprovalsWaitTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """By default (Settings → Agents → When an agent asks for approval), an
    agent's question waits in the agent sidebar and Steed notifies you: it
    opens beside your page when you choose (its notification, Review above
    its chat, opening its chat), or at once while you are in its chat."""

    SCOPE = {
        "profile": "private",
        "allow_private_network": True,
        "actions": ["read", "navigate"],
    }

    def ask(self, task):
        """The agent asks to read the fixture's site: its grant."""
        return self.command(
            "grant.request",
            task_id=task,
            scope={"origins": [self.origin], **self.SCOPE},
        )

    @contextmanager
    def notes(self, shown=0):
        """The notifications Steed sends while the block runs: (summary,
        body, on_click, kind, about) each. shown: what the notification
        service returns (0: none shown, as with notifications off)."""
        found = []

        def noted(this, summary, body="", on_click=None, *args, **kwargs):
            found.append(
                (summary, body, on_click, kwargs.get("kind"), kwargs.get("about"))
            )
            return shown

        with patch("browser.desktop.notifications.Notifications.notify", noted):
            yield found

    def queue(self):
        return self.service.profiles.task_approvals

    def waiting(self, window, task):
        """Steed noticed the question and left it waiting: no dialog."""
        self.wait_for(lambda: self.queue().notes)
        self.flush()
        self.assertIsNone(self.queue().dialog)
        self.assertFalse(
            [h for h in window._html_dialogs if not h.closed and h.isVisible()]
        )

    def asked(self, task):
        queue = self.queue()
        self.wait_for(lambda: queue.dialog is not None and queue.dialog.isVisible())
        self.assertEqual(queue.dialog.task_id, task)
        return queue.dialog, queue.dialog.presentation_host()

    def notes_in_steed(self, window, task):
        return [
            toast
            for toast in getattr(window, "_toasts", [])
            if toast.about == task and toast.stays
        ]

    def test_the_default_is_to_wait_in_the_sidebar(self):
        from browser.agents.approvals.task_approval import waits_in_sidebar

        self.assertIsNone(self.config.get("agent_approvals"))
        self.assertTrue(waits_in_sidebar(self.config))

    def test_a_question_from_a_chat_you_are_not_in_waits_with_one_notification(
        self,
    ):
        window, _ = self.window()
        task = self.task()
        self.busy(window)
        with self.notes(shown=1) as found, self.left_alone(window):
            grant = self.ask(task)
            self.waiting(window, task)
            # Steed's changes after it ask nothing more.
            self.service.changed.emit()
            self.flush()
        self.assertEqual(grant.status, "requested")
        self.assertEqual(
            self.service.store.grant(task, grant.grant_id).status, "requested"
        )
        ((summary, body, on_click, kind, about),) = found
        self.assertEqual(summary, "The agent needs your approval")
        host = self.origin.split("://", 1)[1]
        self.assertIn(f"Let the agent open {host} to read it?", body)
        self.assertIn("Click to review it.", body)
        self.assertEqual((kind, about), ("needs_me", task))
        self.assertIsNotNone(on_click)
        # A second question from the same chat is a notification of its own
        # (to read the page you went back to).
        window._switch_tab(0)
        with self.notes(shown=1) as again:
            self.command("browser.read_tab", task_id=task, request_id="r1")
            self.wait_for(lambda: len(self.queue().notes) == 2)
            self.flush()
        self.assertEqual(len(again), 1)
        self.assertIn("read this page?", again[0][1])
        self.assertIsNone(self.queue().dialog)

    def test_clicking_its_notification_opens_its_chat_and_the_question(self):
        window, _ = self.window()
        task = self.task()
        self.busy(window)
        with self.notes(shown=1) as found:
            self.ask(task)
            self.waiting(window, task)
        on_click = found[0][2]
        on_click()
        dialog, host = self.asked(task)
        # The chat, in the sidebar, and the question beside your page:
        # you chose it, so it takes the keyboard.
        self.assertTrue(window.agent_sidebar.isVisible())
        self.assertEqual(window.agent_sidebar._task_id, task)
        self.assertFalse(host.isModal())
        self.wait_for(lambda: host.isAncestorOf(QApplication.focusWidget()))
        dialog.approve_button.click()
        self.wait_for(lambda: self.queue().dialog is None)
        self.assertEqual(self.queue().notes, {})

    def test_with_agent_notifications_off_a_note_in_steed_still_says_so(self):
        self.config.set("agent_notifications", False)
        window, _ = self.window()
        task = self.task()
        self.busy(window)
        with self.notes() as found, self.left_alone(window):
            self.ask(task)
            self.waiting(window, task)
        self.assertEqual(found, [])
        (note,) = self.notes_in_steed(window, task)
        self.assertEqual(note.title.text(), "The agent needs your approval")
        self.assertIn("Click to review it.", note.body.text())

    def test_its_note_stays_while_the_chats_other_requests_come_and_go(self):
        # A note that an agent's own request waits (its CLI's) goes once
        # none of those is left (providers.changed): not the note that a
        # Steed approval waits, which goes with that approval.
        window, _ = self.window()
        window._toggle_agent_sidebar(True, quietly=True)  # Its alerts, set up.
        self.flush()
        task = self.task()
        with self.notes():
            self.ask(task)
            self.waiting(window, task)
        self.registry.agent_providers.changed.emit()
        self.flush()
        self.assertEqual(len(self.notes_in_steed(window, task)), 1)

    def test_its_note_goes_once_the_question_is_answered_elsewhere(self):
        window, _ = self.window()
        task = self.task()
        with self.notes() as found:
            grant = self.ask(task)
            self.waiting(window, task)
        # Notifications shown nowhere else: a note inside Steed.
        self.assertEqual(len(found), 1)
        self.assertEqual(len(self.notes_in_steed(window, task)), 1)
        # Approved in Approvals (the management dialog does this).
        self.service.approve_grant(task, grant.grant_id)
        self.wait_for(lambda: not self.notes_in_steed(window, task))
        self.assertEqual(self.queue().notes, {})
        # Another chat's question, then Deny for this chat (its popup's).
        other = self.task()
        with self.notes():
            self.ask(other)
            self.wait_for(lambda: self.notes_in_steed(window, other))
        self.service.deny_chat(other)
        self.wait_for(lambda: not self.notes_in_steed(window, other))
        self.assertIsNone(self.queue().dialog)

    def test_opening_its_chat_opens_the_waiting_question(self):
        window, _ = self.window()
        task = self.task()
        with self.notes():
            self.ask(task)
            self.waiting(window, task)
        self.assertEqual(len(self.notes_in_steed(window, task)), 1)
        window._toggle_agent_sidebar(True)
        self.flush()
        window.agent_sidebar.select_task(task)
        dialog, host = self.asked(task)
        self.assertFalse(host.isModal())
        # You see it now: its note goes.
        self.wait_for(lambda: not self.notes_in_steed(window, task))
        dialog.reject()

    def test_going_back_to_its_chats_tab_opens_the_waiting_question(self):
        # Chats in a tab: the chat open there, its tab behind one of yours.
        window, _ = self.window()
        task = self.task()
        chats = window._open_agent_tab()
        self.wait_for(lambda: window.agent_tab is chats)
        window.agent_sidebar.select_task(task)
        self.busy(window)
        self.assertFalse(window.agent_sidebar.isVisible())
        with self.notes():
            self.ask(task)
            self.waiting(window, task)
        window._switch_tab(window.tabs.index(chats))
        dialog, _ = self.asked(task)
        self.wait_for(lambda: not self.notes_in_steed(window, task))
        dialog.reject()

    def test_asked_while_you_are_in_its_chat_it_opens_at_once(self):
        window, _ = self.window()
        task = self.task()
        window._toggle_agent_sidebar(True)
        self.flush()
        window.agent_sidebar.select_task(task)
        chat = window.agent_sidebar.surface.view
        chat.setFocus()
        self.wait_for(
            lambda: (
                chat.isAncestorOf(QApplication.focusWidget())
                or QApplication.focusWidget() is chat
            )
        )
        with self.notes() as found:
            self.ask(task)
            dialog, host = self.asked(task)
        self.assertEqual(found, [])
        self.assertEqual(self.queue().notes, {})
        self.wait_for(lambda: host.isAncestorOf(QApplication.focusWidget()))
        dialog.reject()

    def test_another_chats_question_still_waits_while_you_are_in_one(self):
        window, _ = self.window()
        mine, other = self.task(), self.task()
        window._toggle_agent_sidebar(True)
        self.flush()
        window.agent_sidebar.select_task(mine)
        with self.notes(shown=1) as found:
            self.ask(other)
            self.waiting(window, other)
        self.assertEqual(found[0][4], other)

    def test_review_above_its_chat_opens_the_waiting_question(self):
        window, _ = self.window()
        task = self.task()
        window._toggle_agent_sidebar(True)
        self.flush()
        sidebar = window.agent_sidebar
        sidebar.select_task(task)
        with self.notes() as found:
            grant = self.ask(task)
            dialog, _ = self.asked(task)
            # Closed (Escape): it waits in Approvals, nothing more is said.
            dialog.reject()
            self.wait_for(lambda: self.queue().dialog is None)
            self.flush()
        self.assertEqual(found, [])
        sidebar.refresh()
        self.assertEqual(sidebar.state["pending"], 1)
        # Its Review button: that question again, beside your page.
        sidebar._on_command(
            {
                "context": sidebar._context,
                "action": "review",
            }
        )
        dialog, _ = self.asked(task)
        self.assertEqual(dialog.grant_id, grant.grant_id)
        dialog.reject()

    def test_a_question_kept_in_memory_counts_as_waiting_in_its_chat(self):
        # Reading your tab asks without a database row: the chat still says
        # an approval waits, with its Review button.
        window, _ = self.window()
        task = self.task()
        with self.notes():
            receipt = self.command("browser.read_tab", task_id=task, request_id="r1")
            self.assertEqual(receipt["state"], "awaiting_approval")
            self.waiting(window, task)
        window._toggle_agent_sidebar(True)
        self.flush()
        sidebar = window.agent_sidebar
        sidebar.select_task(task)
        dialog, _ = self.asked(task)
        dialog.reject()
        self.wait_for(lambda: self.queue().dialog is None)
        sidebar.refresh()
        self.assertEqual(sidebar.state["pending"], 1)

    def test_beside_your_page_it_opens_at_once_as_before(self):
        self.config.set("agent_approvals", "page")
        window, _ = self.window()
        task = self.task()
        with self.notes() as found:
            self.ask(task)
            dialog, host = self.asked(task)
        self.assertEqual(found, [])
        self.assertEqual(self.queue().notes, {})
        self.assertTrue(host.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        dialog.reject()

    def test_auto_approve_still_answers_without_asking_or_notifying(self):
        window, _ = self.window()
        task = self.task()
        self.service.auto_approve_requests = True
        try:
            with self.notes() as found:
                grant = self.ask(task)
                self.wait_for(
                    lambda: (
                        self.service.store.grant(task, grant.grant_id).status
                        == "approved"
                    )
                )
                self.flush()
        finally:
            self.service.auto_approve_requests = False
        self.assertEqual(found, [])
        self.assertEqual(self.queue().notes, {})
        self.assertIsNone(self.queue().dialog)
        self.assertFalse(self.notes_in_steed(window, task))


class AgentsOwnRequestsWaitTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """A coding agent's own requests and questions (Codex's, Claude Code's:
    not Steed's approvals) follow the same choice: by default they wait in
    their chat, with a notification, and open beside your page when you click
    it or open the chat; in their chat they open at once."""

    notes = ApprovalsWaitTests.notes
    notes_in_steed = ApprovalsWaitTests.notes_in_steed

    def codex(self, mode):
        """A Codex chat of this profile on the stand-in Codex, which asks its
        own question (question-current) or approval (approval) when sent a
        message."""
        import sys

        import repo

        from browser.agents.providers.codex_provider import CodexProvider

        providers = self.registry.agent_providers
        providers.factories["codex"] = lambda parent: CodexProvider(
            parent,
            command=[sys.executable, str(repo.FIXTURES / "fake_codex_server.py"), mode],
        )
        task = providers.new_chat(profile="work")
        self.wait_for(lambda: providers.status(task) == "Codex ready")
        return task

    def sends(self, task):
        """You sent the chat a message: its agent asks you something."""
        providers = self.registry.agent_providers
        self.service.send_message(task, "Ask me before working")
        self.wait_for(lambda: providers.chats[task]["requests"])
        self.flush()

    def dialogs(self, *windows):
        """The agents' own requests open in these windows' sidebars."""
        return [
            dialog
            for window in windows
            if window.agent_sidebar is not None
            for dialog in window.agent_sidebar._request_dialogs.values()
            if dialog.isVisible()
        ]

    def opened(self, window, task):
        self.wait_for(lambda: self.dialogs(window))
        (dialog,) = self.dialogs(window)
        return dialog, dialog.presentation_host()

    def answer(self, dialog, task):
        dialog.answers["choice"][0].setCurrentIndex(1)
        dialog.allow.click()
        providers = self.registry.agent_providers
        self.wait_for(lambda: not providers.chats[task]["requests"])

    def test_its_question_from_a_chat_you_are_not_in_waits_with_one_notification(
        self,
    ):
        window, _ = self.window()
        window._toggle_agent_sidebar(True, quietly=True)  # The chat's sidebar.
        task = self.codex("question-current")
        self.busy(window)
        with self.notes(shown=1) as found, self.left_alone(window):
            self.sends(task)
        self.assertEqual(self.dialogs(window), [])
        request = self.registry.agent_providers.chats[task]["requests"]
        self.assertFalse(request["native-request"]["claimed"])
        ((summary, body, on_click, kind, about),) = found
        self.assertEqual(summary, "Codex needs your input")
        self.assertEqual(body, "Choose synthetic output. Click to review it.")
        self.assertEqual((kind, about), ("needs_me", task))
        # Its chat says so, with the button that opens it.
        sidebar = window.agent_sidebar
        sidebar.select_task(task)  # Not shown: nothing opens.
        sidebar.refresh()
        self.assertEqual(sidebar.state["requests"], 1)
        self.assertEqual(sidebar.state["activity"]["title"], "Codex needs your input")
        self.assertEqual(self.dialogs(window), [])
        sidebar._on_command({"context": sidebar._context, "action": "requests"})
        dialog, _ = self.opened(window, task)
        self.answer(dialog, task)

    def test_its_approval_says_what_it_asks(self):
        window, _ = self.window()
        window._toggle_agent_sidebar(True, quietly=True)
        task = self.codex("approval")
        with self.notes(shown=1) as found:
            self.sends(task)
        ((summary, body, *_),) = found
        self.assertEqual(summary, "Codex needs your approval")
        self.assertEqual(body, "Allow Codex to run this command? Click to review it.")
        found[0][2]()  # Clicked.
        dialog, _ = self.opened(window, task)
        dialog.session.click()
        self.wait_for(lambda: not self.registry.agent_providers.chats[task]["requests"])

    def test_clicking_its_notification_opens_its_chat_and_the_request(self):
        window, _ = self.window()
        window._toggle_agent_sidebar(True, quietly=True)
        task = self.codex("question-current")
        self.busy(window)
        with self.notes(shown=1) as found:
            self.sends(task)
        found[0][2]()
        dialog, host = self.opened(window, task)
        self.assertTrue(window.agent_sidebar.isVisible())
        self.assertEqual(window.agent_sidebar._task_id, task)
        self.assertFalse(host.isModal())
        # You chose it: the keyboard goes with it.
        self.wait_for(lambda: host.isAncestorOf(QApplication.focusWidget()))
        self.answer(dialog, task)

    def test_with_agent_notifications_off_a_note_in_steed_still_says_so(self):
        self.config.set("agent_notifications", False)
        window, _ = self.window()
        window._toggle_agent_sidebar(True, quietly=True)
        task = self.codex("question-current")
        with self.notes() as found:
            self.sends(task)
        self.assertEqual(found, [])
        (note,) = self.notes_in_steed(window, task)
        self.assertEqual(note.title.text(), "Codex needs your input")
        self.assertIn("Click to review it.", note.body.text())
        # Answered (from its chat's button): the note goes.
        window.agent_sidebar.select_task(task)
        window.agent_sidebar.show_requests()
        dialog, _ = self.opened(window, task)
        self.answer(dialog, task)
        self.wait_for(lambda: not self.notes_in_steed(window, task))

    def test_opening_its_chat_opens_it_once_in_whichever_window(self):
        window, _ = self.window()
        other, _ = self.window()
        for each in (window, other):
            each._toggle_agent_sidebar(True, quietly=True)
        task = self.codex("question-current")
        with self.notes():
            self.sends(task)
        self.assertEqual(self.dialogs(window, other), [])
        self.assertEqual(len(self.notes_in_steed(other, task)), 1)
        # You open the chat in the second window: it opens there, once.
        other.activateWindow()
        self.wait_for(lambda: QApplication.activeWindow() is other)
        other._toggle_agent_sidebar(True)
        self.flush()
        other.agent_sidebar.select_task(task)
        dialog, host = self.opened(other, task)
        self.assertFalse(host.isModal())
        self.wait_for(lambda: not self.notes_in_steed(other, task))
        # Then in the first window too: still the one, not a second.
        window.activateWindow()
        self.wait_for(lambda: QApplication.activeWindow() is not other)
        window._toggle_agent_sidebar(True)
        self.flush()
        window.agent_sidebar.select_task(task)
        self.flush()
        self.assertEqual(self.dialogs(window, other), [dialog])
        self.answer(dialog, task)

    def test_asked_while_you_are_in_its_chat_it_opens_at_once(self):
        window, _ = self.window()
        window._toggle_agent_sidebar(True)
        self.flush()
        task = self.codex("question-current")
        window.agent_sidebar.select_task(task)
        with self.notes() as found:
            self.sends(task)
            dialog, host = self.opened(window, task)
        self.assertEqual(found, [])
        self.assertFalse(self.notes_in_steed(window, task))
        self.assertFalse(host.isModal())
        self.answer(dialog, task)

    def test_beside_your_page_it_opens_at_once_as_before(self):
        self.config.set("agent_approvals", "page")
        window, _ = self.window()
        window._toggle_agent_sidebar(True, quietly=True)
        task = self.codex("question-current")
        with self.notes(shown=1) as found:
            self.sends(task)
            dialog, host = self.opened(window, task)
        self.assertTrue(host.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        ((summary, body, *_),) = found
        self.assertEqual(
            (summary, body),
            ("Codex needs your approval", "Open Steed to allow or deny it."),
        )
        self.answer(dialog, task)


class AgentsLinksTests(PersonAtWork, LiveTabsFixture, unittest.TestCase):
    """A tab you handed an agent opens links and popups (its clicks, the
    page's scripts) behind the tab you are on, never in front of it nor in
    a window of their own."""

    def test_what_it_opens_from_your_tab_waits_behind_yours(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.busy(window)
        before = len(window.tabs)
        with self.left_alone(window):
            opened = [view.new_window(kind) for kind in ("tab", "window", "dialog")]
        self.assertEqual(len(window.tabs), before + 3)
        self.assertTrue(all(tab in window.tabs for tab in opened))
        self.assertFalse(any(tab.isVisible() for tab in opened))
        # Back in your hands, its links open as yours do again.
        window._switch_tab(window.tabs.index(view))
        window._take_back_current_tab()
        self.flush()
        again = view.new_window("tab")
        self.assertIs(window.tabs[window.current_tab_index], again)


if __name__ == "__main__":
    unittest.main()
