"""Several narrow grants in one chat (browser/agents/access/chat_grants), with real pages."""

import unittest

from agents.pages import test_live_tabs as fixtures
from browser.agents.tasks.agent_errors import AgentRequestError
from browser.agents.tasks.task_policy import TaskPermissionError

PAGE = b"<html><title>Grant fixture</title><body>Read me</body></html>"


class ChatGrantsTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.LiveTabsTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.LiveTabsTests.tearDownClass.__func__)
    setUp = fixtures.LiveTabsTests.setUp
    tearDown = fixtures.LiveTabsTests.tearDown
    wait_for = fixtures.LiveTabsTests.wait_for
    command = fixtures.LiveTabsTests.command
    window = fixtures.LiveTabsTests.window
    task = fixtures.LiveTabsTests.task
    share = fixtures.LiveTabsTests.share
    title = fixtures.LiveTabsTests.title

    def grant(self, task, origin, actions=("navigate", "inspect", "read", "live")):
        record = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [origin],
                "profile": "private",
                "allow_private_network": True,
                "max_sessions": 2,
                "actions": list(actions),
            },
        )
        if record.status == "requested":
            record = self.service.approve_grant(task, record.grant_id)
        return record

    def page(self, task, origin, grant_id=None):
        self.page_fixtures["/page"] = PAGE
        opened = self.command(
            "session.open",
            task_id=task,
            profile="private",
            **({"grant_id": grant_id} if grant_id else {}),
        ).session_id
        self.command(
            "session.navigate", task_id=task, session_id=opened, url=origin + "/page"
        )
        self.wait_for(lambda: self.service.backend.inspect(opened).load_success)
        return opened

    def other(self):
        return self.origin.replace("127.0.0.1", "localhost")

    def test_each_site_set_gets_a_grant_of_its_own_beside_the_others(self):
        # Round 15: a changed scope replaced the chat's grant and closed its
        # pages; now other sites are a grant of their own.
        task = self.task()
        first = self.grant(task, self.origin)
        first_page = self.page(task, self.origin)
        second = self.grant(task, self.other())
        self.assertNotEqual(first.grant_id, second.grant_id)
        second_page = self.page(task, self.other())
        self.assertIn(first_page, self.service._sessions)
        self.assertEqual(self.title(task, first_page), "Grant fixture")
        self.assertEqual(self.title(task, second_page), "Grant fixture")
        self.assertEqual(
            {g.grant_id: g.status for g in self.service.store.grants(task)},
            {first.grant_id: "approved", second.grant_id: "approved"},
        )
        # Each page goes only to its own grant's sites.
        with self.assertRaises(TaskPermissionError) as refused:
            self.command(
                "session.navigate",
                task_id=task,
                session_id=first_page,
                url=self.other() + "/page",
            )
        self.assertEqual(refused.exception.code, "origin_out_of_scope")
        # A new page opens under the grant named, else the latest.
        named = self.page(task, self.origin, first.grant_id)
        self.assertEqual(self.service.session_grant(task, named)[0], first.grant_id)
        with self.assertRaises(AgentRequestError) as unknown:
            self.command(
                "session.open", task_id=task, profile="private", grant_id="nope"
            )
        self.assertEqual(unknown.exception.code, "grant_not_found")
        # Approvals → Steps says which grant each page opened under.
        steps = [s for _, s, _ in self.service.replay.steps(task)]
        self.assertIn("Opened a private window, under its access to 127.0.0.1", steps)
        self.assertIn("Opened a private window, under its access to localhost", steps)

    def test_a_page_opens_at_its_address_under_the_narrowest_grant_for_it(self):
        # Asked by r15-pagetools: grant, open and navigate in fewer calls.
        task = self.task()
        first = self.grant(task, self.origin)
        second = self.grant(task, self.other())
        self.page_fixtures["/page"] = PAGE
        going = self.command(
            "session.open",
            task_id=task,
            profile="private",
            url=self.origin + "/page",
        )
        self.wait_for(
            lambda: self.service.backend.inspect(going.session_id).load_success
        )
        self.assertEqual(
            self.service.session_grant(task, going.session_id)[0], first.grant_id
        )
        self.assertEqual(self.title(task, going.session_id), "Grant fixture")
        # A site none of its grants allows: refused before a page opens.
        before = set(self.service._sessions)
        with self.assertRaises(TaskPermissionError) as refused:
            self.command(
                "session.open",
                task_id=task,
                profile="private",
                grant_id=second.grant_id,
                url=self.origin + "/page",
            )
        self.assertEqual(refused.exception.code, "origin_out_of_scope")
        self.assertEqual(set(self.service._sessions), before)

    def test_a_page_opened_with_then_comes_back_with_its_look(self):
        # Asked by r15-pagetools: grant, then open, go and look in one call.
        import json

        task = self.task()
        self.grant(task, self.origin)
        self.page_fixtures["/page"] = PAGE
        future = self.service.client(task).submit(
            "session.open",
            profile="private",
            url=self.origin + "/page",
            then={"detail": "text"},
        )
        self.wait_for(future.done)
        opened = future.result()
        self.assertIn(opened["session_id"], self.service._sessions)
        self.assertNotIn("page_not_read", opened)
        self.assertTrue(opened["page"]["url"].endswith("/page"))
        self.assertIn("Read me", json.dumps(opened["page"]))

    def test_the_same_sites_widen_their_grant_and_its_pages_go_on(self):
        task = self.task()
        first = self.grant(task, self.origin)
        page = self.page(task, self.origin)
        # More for the same sites: that grant, wider; its page goes on.
        wider = self.grant(
            task, self.origin, ("navigate", "inspect", "read", "live", "edit")
        )
        self.assertEqual(wider.widens, first.grant_id)
        records = {g.grant_id: g for g in self.service.store.grants(task)}
        self.assertEqual(records[first.grant_id].status, "ended")
        self.assertEqual(records[wider.grant_id].status, "approved")
        self.assertIn(page, self.service._sessions)
        live = self.service.session_grant(task, page)
        self.assertEqual(live[0], wider.grant_id)
        self.assertIn("edit", live[1].scope.actions)
        self.assertEqual(self.title(task, page), "Grant fixture")
        # Asking for what it already has asks nobody and adds nothing.
        again = self.grant(task, self.origin, ("navigate", "read"))
        self.assertEqual(again.grant_id, wider.grant_id)
        self.assertEqual(len(self.service.store.grants(task)), 2)

    def test_an_action_uses_the_narrowest_grant_that_covers_it(self):
        task = self.task()
        notes = self.command(
            "grant.request", task_id=task, scope={"actions": ["artifact"]}
        )
        notes = self.service.approve_grant(task, notes.grant_id)
        browsing = self.grant(
            task, self.origin, ("navigate", "inspect", "read", "live", "artifact")
        )
        self.command("artifact.list", task_id=task)
        held = dict(self.service._grants.all(task))
        self.assertEqual(held[notes.grant_id].operations, 1)
        self.assertEqual(held[browsing.grant_id].operations, 0)
        (chosen,) = self.service.store.recent_events(task, kinds=("grant.chosen",))
        self.assertEqual(chosen.payload["grant_id"], notes.grant_id)
        steps = [s for _, s, _ in self.service.replay.steps(task)]
        self.assertIn("Used its access to save notes and drafts", steps)

    def test_a_chat_holds_six_grants_at_most_and_says_so(self):
        task = self.task()
        for number in range(6):
            self.grant(task, f"https://site{number}.example")
        with self.assertRaises(AgentRequestError) as refused:
            self.grant(task, "https://site6.example")
        self.assertEqual(refused.exception.code, "grant_limit")
        self.assertIn("6 grants", refused.exception.public_message)
        self.assertIn("revoke one", refused.exception.public_message)
        # The tabs you hand over aren't counted: they are yours to give.
        window, _ = self.window()
        self.share(window, task)
        # Revoking one makes room.
        first = next(
            g for g in self.service.store.grants(task) if g.status == "approved"
        )
        self.service.revoke_grant(task, first.grant_id)
        self.grant(task, "https://site6.example")

    def test_one_view_says_a_chats_grants_in_plain_words_with_revoke_on_each(self):
        from browser.agents.access.chat_access import ChatAccessDialog
        from browser.agents.approvals.task_dialog import TaskDialog

        window, view = self.window()
        task, tabs, tab = self.share(window)
        private = self.grant(task, self.origin)
        page = self.page(task, self.origin)
        # Approvals: a row for each, in plain words, with its time left.
        dialog = TaskDialog(self.service)
        try:
            said = sorted(
                dialog.table.item(row, 2).text()
                for row in range(dialog.table.rowCount())
                if dialog._rows[row][0].task_id == task
            )
        finally:
            dialog.close()
            dialog.deleteLater()
        self.assertEqual(len(said), 2)
        self.assertRegex(
            said[0], r"^May read 127\.0\.0\.1 in a private window · \d+ min left$"
        )
        self.assertRegex(said[1], r"^May use your tabs on 127\.0\.0\.1 · \d+ min left$")
        # The chat's own view, from the banner over its tab.
        window._switch_tab(window.tabs.index(view))
        access = window._show_tab_agent_access()
        self.assertIsInstance(access, ChatAccessDialog)
        try:
            lines = [
                label.text() for label in access.list.findChildren(type(access.status))
            ]
            self.assertIn("The agent may read 127.0.0.1 in a private window", lines)
            self.assertIn("The agent may use your tabs on 127.0.0.1", lines)
            details = " ".join(lines)
            self.assertIn("1 page open", details)
            self.assertIn("1 tab", details)
            # Revoke one: its page goes; the tab and the chat stay.
            access.revoke_buttons[private.grant_id].click()
            self.assertNotIn(page, self.service._sessions)
            self.assertEqual(self.service.backend.live_session(view), tab)
            self.assertEqual(set(access.revoke_buttons), {tabs.grant_id})
            # Even the last: the chat goes on, able to ask again.
            access.revoke_buttons[tabs.grant_id].click()
            self.assertIsNone(self.service.backend.live_session(view))
            self.assertEqual(self.service.store.get(task).status, "running")
        finally:
            access.close()
        # And from the chat's ⋯ in the sidebar, where its status says the same.
        window._toggle_agent_sidebar(True)
        sidebar = window.agent_sidebar
        sidebar._task_id = task
        self.grant(task, self.other())
        sidebar.refresh()
        self.assertIn(
            "The agent may read localhost in a private window",
            sidebar.state["status"],
        )
        sidebar._on_command({"action": "access", "context": sidebar._context})
        self.assertEqual(sidebar._access_dialog.task_id, task)
        sidebar._access_dialog.close()

    def test_revoking_or_expiry_ends_only_that_grants_pages(self):
        task = self.task()
        first = self.grant(task, self.origin)
        first_page = self.page(task, self.origin)
        second = self.grant(task, self.other())
        second_page = self.page(task, self.other())
        self.service.revoke_grant(task, first.grant_id)
        self.assertNotIn(first_page, self.service._sessions)
        self.assertEqual(self.title(task, second_page), "Grant fixture")
        self.assertEqual(self.service.store.get(task).status, "running")
        third = self.grant(task, self.origin)
        third_page = self.page(task, self.origin)
        dict(self.service._grants.all(task))[second.grant_id].deadline = 0
        self.service._expire_grants()
        self.assertNotIn(second_page, self.service._sessions)
        self.assertEqual(self.title(task, third_page), "Grant fixture")
        self.assertEqual(
            self.service.store.grant(task, third.grant_id).status, "approved"
        )


if __name__ == "__main__":
    unittest.main()
