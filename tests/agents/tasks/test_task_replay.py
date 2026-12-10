"""Replaying what an agent did: plain steps, and pictures when turned on."""

import os
import stat
import time
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from agents.pages import test_live_tabs as fixtures
from browser.agents.approvals.task_steps import TaskSteps
from browser.agents.tasks.task_replay import TaskReplay, describe


@contextmanager
def local_zone(name):
    """This computer's time zone, for a while."""
    try:
        with patch.dict(os.environ, {"TZ": name}):
            time.tzset()
            yield
    finally:
        time.tzset()


def event(sequence, kind, **payload):
    return SimpleNamespace(
        sequence=sequence,
        kind=kind,
        payload=payload,
        created_at=f"2026-11-19T10:00:{sequence:02d}+00:00",
    )


class DescribeTests(unittest.TestCase):
    def test_steps_read_as_sentences_and_bookkeeping_is_left_out(self):
        events = [
            event(1, "session.opened", session_id="s"),
            event(2, "page.action_requested", action_id="a", operation="enter"),
            event(3, "page.action_finished", action_id="a"),
            event(4, "page.action_requested", action_id="b", operation="submit"),
            event(5, "page.action_finished", action_id="b"),
            event(6, "page.action_failed", reason="target_obscured"),
            event(7, "session.navigation_requested", url="https://example.com"),
            event(8, "grant.requested"),
            event(9, "agents.paused", paused=True),
        ]
        store = SimpleNamespace(recent_events=lambda task_id, limit: events)
        replay = TaskReplay(SimpleNamespace(store=store, profiles=None))
        self.assertEqual(
            [sentence for _, sentence, _ in replay.steps("task")],
            [
                "Opened a new page",
                "Typed into a field",
                "Sent a form",
                "Tried something that did not work (target obscured)",
                "Went to https://example.com",
                "Agents were paused",
            ],
        )
        with local_zone("America/Toronto"):
            # On this computer's clock, as the chat shows times (round 10:
            # 04:27 in the steps, 23:24 in the chat).
            self.assertEqual(replay.steps("task")[0][0], "05:00:01")
        self.assertEqual(
            describe(event(1, "page.action_finished", action_id="x"), {}),
            "Did something on the page",
        )

    def test_steps_say_which_page_and_window(self):
        # Round 10 (ai): three "Opened a page" and "Read the page" lines
        # without saying which; they were private windows reading rei.com.
        events = [
            event(1, "session.open_requested", profile="private"),
            event(2, "session.opened", session_id="p", url=""),
            event(
                3,
                "session.navigation_requested",
                session_id="p",
                url="https://:@www.rei.com",
            ),
            event(4, "page.inspected", session_id="p"),
            event(5, "session.live_adopted", session_id="t", url="https://ddg.example"),
            event(6, "page.inspected", session_id="t"),
            event(7, "page.captured", session_id="t"),
            event(8, "session.live_returned", session_id="t", reason="taken_back"),
        ]
        store = SimpleNamespace(recent_events=lambda task_id, limit: events)
        replay = TaskReplay(SimpleNamespace(store=store, profiles=None))
        self.assertEqual(
            [sentence for _, sentence, _ in replay.steps("task")],
            [
                "Opened a private window",
                "Went to https://www.rei.com",
                "Read the page on www.rei.com",
                "Started using your tab on ddg.example",
                "Read the page on ddg.example",
                "Looked at the screen on ddg.example",
                "Your tab came back to you",
            ],
        )

    def test_addresses_read_without_an_empty_sign_in(self):
        # Round 10 (ai): "Went to https://:@www.rei.com".
        from browser.agents.pages.form_submission import journal_origin

        for address in (
            "https://www.rei.com/learn/expert-advice/boots.html?q=1#top",
            "https://someone:secret@www.rei.com/learn",
        ):
            self.assertEqual(journal_origin(address), "https://www.rei.com")
        self.assertEqual(
            journal_origin("http://example.com:8080/a"), "http://example.com:8080"
        )
        # What older journals kept reads plainly too.
        self.assertEqual(
            describe(
                event(1, "session.navigation_requested", url="https://:@www.rei.com"),
                {},
            ),
            "Went to https://www.rei.com",
        )


class ReplayTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.LiveTabsTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.LiveTabsTests.tearDownClass.__func__)
    setUp = fixtures.LiveTabsTests.setUp
    tearDown = fixtures.LiveTabsTests.tearDown
    wait_for = fixtures.LiveTabsTests.wait_for
    command = fixtures.LiveTabsTests.command
    window = fixtures.LiveTabsTests.window
    share = fixtures.LiveTabsTests.share
    task = fixtures.LiveTabsTests.task
    value = fixtures.LiveTabsTests.value
    inspect = fixtures.LiveTabsTests.inspect
    act = fixtures.LiveTabsTests.act

    def click(self, task, session):
        snapshot = self.inspect(task, session)
        target = next(
            t for f in snapshot.frames for t in f.targets if t.label == "Run action"
        )
        self.act(task, session, snapshot, target)

    def test_pictures_only_when_turned_on_and_deleted_on_request(self):
        window, view = self.window()
        task, _, session = self.share(window)
        replay = self.service.replay
        self.click(task, session)
        self.wait_for(lambda: view.title() == "Clicked")
        later = time.monotonic() + 0.8  # Past the moment a picture is taken.
        self.wait_for(lambda: time.monotonic() > later)
        self.assertEqual(replay.pictures(task), {})  # Off by default.
        self.value(  # The fixture's password field starts filled.
            view.page(), "document.querySelector('[type=password]').value = ''; true"
        )
        self.service.profiles.config.set("agent_replay", True)
        self.click(task, session)
        self.wait_for(lambda: replay.pictures(task))
        sequence, path = next(iter(replay.pictures(task).items()))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(path.parent.parent.stat().st_mode), 0o700)
        # Never while a filled password shows.
        self.value(
            view.page(), "document.querySelector('[type=password]').value = 'x'; true"
        )
        count = len(replay.pictures(task))
        self.click(task, session)
        later = time.monotonic() + 0.8
        self.wait_for(lambda: time.monotonic() > later)
        self.assertEqual(len(replay.pictures(task)), count)
        events = {e.sequence: e.kind for e in self.service.store.events(task)}
        self.assertEqual(events[sequence], "page.action_finished")
        steps = replay.steps(task)
        self.assertIn(("Clicked", path), [(s, p) for _, s, p in steps])
        # The journal holds no picture, and page text never.
        self.assertNotIn(str(path), repr(self.service.store.events(task)))
        steps_tab = TaskSteps(self.service)
        steps_tab.show_task(task)
        pictured = [
            steps_tab.list.item(row)
            for row in range(steps_tab.list.count())
            if not steps_tab.list.item(row).icon().isNull()
        ]
        self.assertEqual(len(pictured), 1)
        steps_tab.list.setCurrentItem(pictured[0])
        self.assertFalse(steps_tab.picture.pixmap().isNull())
        steps_tab._delete()
        self.assertEqual(steps_tab.list.count(), len(steps))
        steps_tab.deleteLater()
        replay.forget(task)
        self.assertEqual(replay.pictures(task), {})
        self.assertFalse(path.parent.exists())


if __name__ == "__main__":
    unittest.main()
