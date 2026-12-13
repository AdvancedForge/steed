"""An agent's own pages in private windows, as tabs you watch (browser/agents/chat/agent_pages)."""

import unittest

from PyQt6.QtCore import QCoreApplication, QEvent

from agents.pages.live_tabs_support import LiveTabsFixture
from agents.tasks.task_profile_support import TaskProfileFixture
from browser.agents.chat import agent_pages
from browser.agents.tasks.task_policy import TaskPermissionError


class AgentPagesTests(unittest.TestCase):
    setUpClass = classmethod(LiveTabsFixture.setUpClass.__func__)
    tearDownClass = classmethod(LiveTabsFixture.tearDownClass.__func__)
    setUp = LiveTabsFixture.setUp
    tearDown = LiveTabsFixture.tearDown
    wait_for = LiveTabsFixture.wait_for
    command = LiveTabsFixture.command
    window = LiveTabsFixture.window
    task = LiveTabsFixture.task
    private_window = LiveTabsFixture.private_window
    title = LiveTabsFixture.title

    def own_pages(self, task, count, path="/page"):
        """count private pages of the agent's own (one grant)."""
        record = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "private",
                "allow_private_network": True,
                # Room for a page it may have open already (a request for
                # the same sites widens that grant).
                "max_sessions": count + 1,
                "actions": ["navigate", "inspect", "read", "attach", "live"],
            },
        )
        if record.status == "requested":
            self.service.approve_grant(task, record.grant_id)
        sessions = []
        for number in range(count):
            self.page_fixtures[f"{path}{number}"] = (
                f"<html><title>Page {number}</title><body>{number}</body></html>"
            ).encode()
            session = self.command(
                "session.open", task_id=task, profile="private"
            ).session_id
            self.command(
                "session.navigate",
                task_id=task,
                session_id=session,
                url=f"{self.origin}{path}{number}",
            )
            self.wait_for(
                lambda s=session: self.service.backend.inspect(s).load_success
            )
            sessions.append(session)
        return sessions

    def flush(self):
        for _ in range(5):
            QCoreApplication.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_the_agents_private_page_shows_as_a_tab_you_watch(self):
        # Round 13 (ai): Codex read a site in a private window nobody saw.
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        before = len(window.tabs)
        tab = agent_pages.show(window, task, session)
        self.assertEqual(len(window.tabs), before + 1)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        panel = tab.agent_page
        # Its own page, live: the agent's private window, none of your
        # sign-ins, in a group of its own in the agent's colour.
        page = self.service.backend._session(session).page
        self.assertIs(panel.view.page(), page)
        self.assertTrue(page.profile().isOffTheRecord())
        self.assertIsNot(page.profile(), tab.page().profile())
        group = window.tab_manager.groups[tab.group_id]
        self.assertEqual((group.name, group.color), ("The agent's pages", "purple"))
        self.assertEqual(tab.title(), "Private fixture")
        self.assertEqual(
            window.tab_bar.tab_text(window.tabs.index(tab)), "Private fixture"
        )
        self.assertEqual(
            panel.label.text(),
            "The agent's page · its own window, none of your sign-ins",
        )
        self.assertIn("/private", window.address_bar.address_input.text())
        # Read-only to you until you take over.
        self.assertTrue(panel.view.input_shield.enabled)
        # Never saved with your tabs.
        saved = []
        original = window.tab_manager.save_tabs
        window.tab_manager.save_tabs = saved.append
        try:
            window._save_current_tabs()
        finally:
            window.tab_manager.save_tabs = original
        self.assertEqual(len(saved[-1]), before)
        self.assertFalse(any("/private" in state.url for state in saved[-1]))
        # Asked again: the same tab.
        self.assertIs(agent_pages.show(window, task, session), tab)
        # Closed, it isn't in Recently closed, and the agent keeps its page.
        window._close_tab(window.tabs.index(tab))
        self.flush()
        self.assertIsNone(window.closed_tabs.last("work"))
        self.assertIsNone(agent_pages.shown(session))
        self.assertNotIn(session, self.service._watchers)
        self.assertEqual(self.title(task, session), "Private fixture")

    def test_take_over_with_a_click_and_give_it_back(self):
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        panel = agent_pages.show(window, task, session).agent_page
        self.assertTrue(panel.take_button.isVisibleTo(panel))
        self.assertFalse(panel.give_button.isVisibleTo(panel))
        panel.take_over()
        self.assertEqual(self.service._controls.get(session), panel.control_key)
        self.assertFalse(panel.view.input_shield.enabled)
        self.assertTrue(panel.give_button.isVisibleTo(panel))
        self.assertIn("it waits until you give it back", panel.label.text())
        # The agent waits meanwhile.
        with self.assertRaises(TaskPermissionError) as refused:
            self.command("page.inspect", task_id=task, session_id=session)
        self.assertEqual(refused.exception.code, "user_control_active")
        panel.give_back()
        self.assertNotIn(session, self.service._controls)
        self.assertTrue(panel.view.input_shield.enabled)
        self.command("page.inspect", task_id=task, session_id=session)
        # Closing its tab while you have it gives it back too.
        panel.take_over()
        tab = panel.tab
        window._close_tab(window.tabs.index(tab))
        self.flush()
        self.assertNotIn(session, self.service._controls)
        self.command("page.inspect", task_id=task, session_id=session)

    def test_settings_offer_the_choices_and_your_own_number(self):
        from browser.agents.chat import new_chat_settings

        config = self.service.profiles.config
        state = new_chat_settings.state(config, None)
        self.assertEqual(state["agent_pages"]["value"], "offer")
        self.assertEqual(
            [value for value, _ in state["agent_pages"]["choices"]],
            ["offer", "tabs", "off"],
        )
        self.assertEqual(state["agent_pages_most"]["value"], "3")
        new_chat_settings.choose(config, None, "agent_pages", "tabs")
        new_chat_settings.choose(config, None, "agent_pages_most", "5")
        self.assertEqual(agent_pages.show_choice(config), "tabs")
        self.assertEqual(agent_pages.most(config), 5)
        with self.assertRaises(ValueError):
            new_chat_settings.choose(config, None, "agent_pages", "always")
        # Your own number (steed:config) is kept and shown as yours.
        config.set("agent_pages_most", 7)
        self.assertIn(
            ["7", "Up to 7 (yours)"], agent_pages.most_state(config)["choices"]
        )
        config.set("agent_pages_most", 40)
        self.assertEqual(agent_pages.most(config), agent_pages.MOST_DEFAULT)

    def test_a_page_in_your_profile_is_a_watchable_tab_of_that_profile_only(self):
        from browser.window.browser_window import BrowserWindow

        window, _ = self.window()
        task = self.task()
        record = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "existing:work",
                "allow_private_network": True,
                "actions": ["navigate", "inspect", "read", "attach"],
            },
        )
        self.service.approve_grant(task, record.grant_id)
        self.page_fixtures["/signed"] = (
            b"<html><title>Signed-in fixture</title><body>Yours</body></html>"
        )
        session = self.command(
            "session.open", task_id=task, profile="existing:work"
        ).session_id
        self.command(
            "session.navigate",
            task_id=task,
            session_id=session,
            url=self.origin + "/signed",
        )
        self.wait_for(lambda: self.service.backend.inspect(session).load_success)
        # The chat's line offers it too.
        window._toggle_agent_sidebar(True)
        window.agent_sidebar._task_id = task
        (note,) = window.agent_sidebar._reads_out_of_sight(task, "Codex", [])
        self.assertEqual(note["watch"], session)
        # Never in another profile's window.
        other = BrowserWindow()
        self.windows.append(other)
        with self.assertRaises(ValueError):
            agent_pages.show(other, task, session)
        tab = agent_pages.show(window, task, session)
        panel = tab.agent_page
        self.assertEqual(tab.title(), "Signed-in fixture")
        self.assertEqual(
            panel.label.text(),
            "The agent's page · your work profile, with your sign-ins · its "
            "scripts are off",
        )
        # Its scripts are off: watch-only, no take over.
        self.assertFalse(panel.take_button.isVisibleTo(panel))
        self.assertTrue(panel.view.input_shield.enabled)

    def test_the_agents_watch_leaves_its_tab_where_it_is(self):
        # Round 22: its tab came to the front each time it looked; it now
        # draws its page out of sight and the tab you are on stays.
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        tab = agent_pages.show(window, task, session, background=True)
        self.assertEqual(window.current_tab_index, 0)
        watched = self.command("session.watch", task_id=task, session_id=session)
        self.assertTrue(watched["watching"])
        self.assertEqual(watched["where"], "out_of_sight")
        self.assertEqual(window.current_tab_index, 0)
        self.assertIs(self.service._watchers[session], tab.agent_page)
        # Approvals' Watch is yours: that brings its tab in front.
        self.service.watch_for_person(task, session)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        self.assertIs(tab.agent_page.view.parentWidget(), tab.agent_page)

    def test_the_agents_request_for_your_help_waits_in_its_tab(self):
        from unittest.mock import patch

        from qt_test_support import CALLBACK_ERRORS

        errors = len(CALLBACK_ERRORS)
        window, _ = self.window()
        task = self.task()
        _, session = self.private_window(task)
        tab = agent_pages.show(window, task, session, background=True)
        with patch("browser.desktop.desktop_notify.DesktopNotifier"):
            receipt = self.command(
                "browser.ask_person",
                task_id=task,
                session_id=session,
                request_id="h1",
                reason="code",
                message="Type the code from your phone",
            )
        self.assertEqual(receipt["state"], "waiting_for_person")
        panel = tab.agent_page
        # Its tab stays behind yours (round 22); the page is yours there.
        self.assertEqual(window.current_tab_index, 0)
        self.assertTrue(panel.owns_control())
        self.assertIn("Type the code from your phone", panel.label.text())
        self.assertFalse(panel.view.input_shield.enabled)
        self.assertEqual(len(CALLBACK_ERRORS), errors)
        panel.give_back()
        self.assertEqual(
            self.command("browser.ask_person_status", task_id=task, request_id="h1")[
                "state"
            ],
            "done",
        )

    def test_its_tab_goes_with_its_page_and_a_chat_shows_a_few(self):
        window, _ = self.window()
        task = self.task()
        self.service.profiles.config.set("agent_pages_most", 2)
        first, second, third = self.own_pages(task, 3)
        tabs = [
            agent_pages.show(window, task, session, background=True)
            for session in (first, second, third)
        ]
        self.flush()
        # Behind the tab you are on; the oldest made room.
        self.assertEqual(window.current_tab_index, 0)
        self.assertNotIn(tabs[0], window.tabs)
        self.assertIn(first, self.service._sessions)  # Still the agent's.
        self.assertEqual(
            [t.title() for t in window.tabs if t in tabs], ["Page 1", "Page 2"]
        )
        # The agent closes a page: its tab goes.
        self.command("session.close", task_id=task, session_id=second)
        self.flush()
        self.assertNotIn(tabs[1], window.tabs)
        # The chat ends: the rest go.
        self.service.cancel_task(task)
        self.flush()
        self.assertNotIn(tabs[2], window.tabs)
        self.assertEqual(len(window.tabs), 1)

    def test_the_chats_line_offers_the_page_and_tabs_show_it_as_it_works(self):
        window, _ = self.window()
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        task = self.task()
        sidebar._task_id = task
        _, session = self.private_window(task)
        (note,) = sidebar._reads_out_of_sight(task, "Codex", [])
        self.assertEqual(note["text"], "Codex opened 127.0.0.1 in its own window.")
        self.assertEqual((note["watch"], note["watching"]), (session, False))
        sidebar.watch_page(session)
        tab = agent_pages.shown(session).tab
        self.assertIs(window.tabs[window.current_tab_index], tab)
        (note,) = sidebar._reads_out_of_sight(task, "Codex", [])
        self.assertTrue(note["watching"])
        # Don't offer them: no link.
        config = self.service.profiles.config
        config.set("agent_pages", "off")
        (note,) = sidebar._reads_out_of_sight(task, "Codex", [])
        self.assertNotIn("watch", note)
        # Show them as tabs as it works: each private window joins the
        # group behind the tab you are on.
        config.set("agent_pages", "tabs")
        window._switch_tab(0)
        opened = self.own_pages(task, 2, "/more")
        self.flush()
        shown = [agent_pages.shown(session) for session in opened]
        self.assertTrue(all(shown))
        self.assertEqual(window.current_tab_index, 0)
        self.assertEqual(
            {window.tab_manager.groups[p.tab.group_id].name for p in shown},
            {"The agent's pages"},
        )


class TaskNotificationTests(unittest.TestCase):
    """An agent's own pages never notify you: their profile has a presenter
    that drops each note, so none falls back to Qt WebEngine's default (a
    tray icon's message), even from a page that holds the permission."""

    setUpClass = classmethod(LiveTabsFixture.setUpClass.__func__)
    tearDownClass = classmethod(LiveTabsFixture.tearDownClass.__func__)
    setUp = LiveTabsFixture.setUp
    tearDown = LiveTabsFixture.tearDown
    wait_for = LiveTabsFixture.wait_for
    command = LiveTabsFixture.command
    task = LiveTabsFixture.task
    value = LiveTabsFixture.value

    def test_a_note_from_an_agents_own_page_goes_nowhere(self):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtWebEngineCore import QWebEnginePermission

        self.page_fixtures["/notify"] = (
            b"<title>Ready</title><p>Notes</p><script>"
            b"window.say = () => { const note = new Notification('Sale!');"
            b" note.onclose = () => { document.title = 'Closed'; }; };"
            b"</script>"
        )
        task = self.task()
        grant = TaskProfileFixture.request(
            self, task, actions=["navigate", "read", "live", "inspect"]
        )
        self.service.approve_grant(task, grant.grant_id)
        session = self.command("session.open", task_id=task, mode="live").session_id
        page = self.service.backend._sessions[session].page
        profile = page.profile()
        # As if the page had the permission (its requests are refused).
        profile.queryPermission(
            QUrl(self.origin), QWebEnginePermission.PermissionType.Notifications
        ).grant()
        self.command(
            "session.navigate",
            task_id=task,
            session_id=session,
            url=self.origin + "/notify",
        )
        self.wait_for(lambda: page.title() == "Ready")
        self.assertEqual(self.value(page, "Notification.permission"), "granted")
        self.value(page, "window.say()")
        self.wait_for(lambda: getattr(profile, "refused_notifications", 0) == 1)
        self.wait_for(lambda: page.title() == "Closed")


if __name__ == "__main__":
    unittest.main()
