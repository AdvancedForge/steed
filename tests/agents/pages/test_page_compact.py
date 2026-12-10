"""Agents read pages compactly by default: one line per target."""

import json
import unittest

from agents.pages import test_page_inspection as fixtures
from browser.agents.gateway.agent_tools import json_value
from browser.agents.pages.page_inspector import PageSnapshot

HTML = """<html><title>Compact fixture</title><body>
<h1>Orders</h1><nav aria-label="Main"><a href="/home">Home</a> <a href="/help">Help</a></nav>
<form action="/search" method="get"><input name="q" aria-label="Search orders" required>
<button>Find</button></form>
<input type="checkbox" aria-label="Only open orders" checked>
<a href="https://other.example/partner">Partner site</a>
<p>Three orders are waiting for you to confirm the delivery address.</p>
</body></html>"""


class CompactSnapshotTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.PageInspectionTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.PageInspectionTests.tearDownClass.__func__)
    setUp = fixtures.PageInspectionTests.setUp
    tearDown = fixtures.PageInspectionTests.tearDown
    session = fixtures.PageInspectionTests.session
    command = fixtures.PageInspectionTests.command
    request = fixtures.PageInspectionTests.request
    load = fixtures.PageInspectionTests.load
    wait_for = fixtures.PageInspectionTests.wait_for

    def client(self, task, **arguments):
        future = self.service.client(task).submit("page.inspect", **arguments)
        self.wait_for(future.done)
        return future.result()

    def test_agents_get_target_lines_and_can_ask_for_every_field(self):
        task, _, session, page = self.session(
            actions=["navigate", "inspect", "read", "attach", "edit"]
        )
        self.load(session, page, HTML)
        compact = self.client(task, session_id=session)
        self.assertEqual(compact["detail"], "compact")
        lines = compact["frames"][0]["targets"].splitlines()
        search = next(line for line in lines if '"Search orders"' in line)
        self.assertIn("{enter", search)
        self.assertIn("required", search)
        home = next(line for line in lines if '"Home"' in line)
        self.assertIn("-> /home", home)  # Same-site links are shortened.
        partner = next(line for line in lines if '"Partner site"' in line)
        self.assertIn("-> https://other.example/partner", partner)
        self.assertTrue(
            any(line.startswith("# Orders") for line in compact["frames"][0]["outline"])
        )
        self.assertIn("confirm the delivery address", compact["frames"][0]["text"])
        # A target id read from a compact line works for actions.
        target_id = search.split("]")[0][1:]
        future = self.service.client(task).submit(
            "page.act",
            session_id=session,
            snapshot_id=compact["snapshot_id"],
            target_id=target_id,
            operation="enter",
            text="order 42",
        )
        self.wait_for(future.done)
        self.assertIsNone(future.exception())
        full = self.client(task, session_id=session, detail="full")
        self.assertIsInstance(full, PageSnapshot)
        self.assertLess(
            len(json.dumps(json_value(compact))), len(json.dumps(json_value(full)))
        )

    def test_a_long_page_comes_in_parts_and_find_gives_what_matches(self):
        # Round 9: Wikipedia's Horse came to 59,370 characters; Claude Code
        # saved it to a file and asked the person to let it run jq and python
        # to find one link (which lay past the 200 controls read).
        task, _, session, page = self.session(
            actions=["navigate", "inspect", "read", "attach"]
        )
        long_page = (
            "<html><title>Horses</title><body><h1>Horses</h1>"
            + "".join(
                f"<h2>Part {n}</h2><p>{'Horses graze on open grassland. ' * 12}"
                f'<a href="/breed/{n}">Breed number {n}</a></p>'
                for n in range(300)
            )
            + '<p>Main article: <a href="/wiki/Horse_gait">Horse gait</a></p>'
            + "<button>Subscribe</button></body></html>"
        )
        self.load(session, page, long_page)

        def size(value):
            return len(json.dumps({"result": json_value(value)}))

        first = self.client(task, session_id=session)
        self.assertLess(size(first), 20_000)
        # Short target IDs: as many controls as 9,000 characters held with
        # 32-character IDs, in 7,000.
        targets = first["frames"][0]["targets"]
        self.assertLessEqual(len(targets), 7_000)
        self.assertGreater(len(targets.splitlines()), 120)
        more = first["more"]
        self.assertEqual(more["text_next_offset"], 6_000)
        self.assertIn("characters 0–6,000 of", more["text"])
        self.assertGreater(more["target_next_offset"], 50)
        # Reading on: the next part of the text, then of the controls.
        text = first["frames"][0]["text"]
        second = self.client(task, session_id=session, text_offset=6_000)
        self.assertLess(size(second), 20_000)
        self.assertTrue(second["frames"][0]["text"])
        self.assertNotEqual(second["frames"][0]["text"][:200], text[:200])
        lines = first["frames"][0]["targets"].splitlines()
        on = self.client(
            task, session_id=session, target_offset=more["target_next_offset"]
        )
        self.assertNotEqual(on["frames"][0]["targets"].splitlines()[0], lines[0])
        # Looking for a link: just it (and links like it), with the text
        # around it, from the whole page.
        found = self.client(task, session_id=session, find="Horse gait")
        self.assertLess(size(found), 4_000)
        (line,) = found["frames"][0]["targets"].splitlines()
        self.assertIn('link "Horse gait" -> /wiki/Horse_gait', line)
        self.assertIn("Main article: Horse gait", found["frames"][0]["text"])
        # Its target works like any other.
        future = self.service.client(task).submit(
            "page.navigate",
            session_id=session,
            snapshot_id=found["snapshot_id"],
            target_id=line.split("]")[0][1:],
        )
        self.wait_for(future.done)
        self.assertIsNone(future.exception())
        # One kind of control.
        self.load(session, page, long_page)
        buttons = self.client(task, session_id=session, role="button")
        self.assertEqual(
            [
                line.split('"')[1]
                for line in buttons["frames"][0]["targets"].splitlines()
            ],
            ["Subscribe"],
        )

    def test_targets_have_short_ids_and_one_from_an_earlier_look_is_refused(self):
        # Round 14: page.inspect's 32-character target IDs were most of what
        # its controls cost (controls were 54-73% of a compact look).
        import re

        from browser.agents.pages.page_inspector import PageInspectionError
        from browser.agents.tasks.agent_errors import AgentRequestError

        task, _, session, page = self.session(
            actions=["navigate", "inspect", "read", "attach", "edit"]
        )
        self.load(session, page, HTML)
        first = self.client(task, session_id=session)
        lines = first["frames"][0]["targets"].splitlines()
        ids = [line.split("]")[0][1:] for line in lines]
        # A letter for the kind of control and a number, each one once.
        self.assertTrue(all(re.fullmatch(r"[a-z][0-9]{1,3}", i) for i in ids), ids)
        self.assertEqual(len(set(ids)), len(ids))
        for letter, label in (
            ("l", '"Home"'),
            ("b", '"Find"'),
            ("t", '"Search orders"'),
            ("c", '"Only open orders"'),
        ):
            self.assertTrue(
                any(line.startswith(f"[{letter}") and label in line for line in lines),
                (letter, label),
            )
        home = next(i for i, line in zip(ids, lines, strict=True) if '"Home"' in line)
        search = next(
            i for i, line in zip(ids, lines, strict=True) if '"Search orders"' in line
        )
        # A later look gives every control a new ID: one from the earlier look
        # is refused plainly, with the new snapshot or without one, never taken
        # for another control.
        second = self.client(task, session_id=session)
        later = [
            line.split("]")[0][1:]
            for line in second["frames"][0]["targets"].splitlines()
        ]
        self.assertFalse(set(ids) & set(later))

        def call(command, **arguments):
            future = self.service.client(task).submit(
                command, session_id=session, **arguments
            )
            self.wait_for(future.done)
            return future.exception()

        refused = call(
            "page.act",
            snapshot_id=second["snapshot_id"],
            target_id=search,
            operation="enter",
            text="order 42",
        )
        self.assertIsInstance(refused, AgentRequestError)
        self.assertEqual(refused.code, "stale_snapshot")
        self.assertIn(f"{search} is from an earlier page.inspect", str(refused))
        self.assertIn(second["snapshot_id"], str(refused))
        refused = call("page.navigate", target_id=home)
        self.assertEqual(refused.code, "stale_snapshot")
        refused = call(
            "page.fill",
            snapshot_id=second["snapshot_id"],
            fields=[{"target_id": search, "operation": "enter", "text": "x"}],
        )
        self.assertEqual(refused.code, "stale_snapshot")
        # An ID never given is unknown, as before; the page is as it was.
        unknown = call(
            "page.act",
            snapshot_id=second["snapshot_id"],
            target_id="t99999",
            operation="enter",
            text="x",
        )
        self.assertIsInstance(unknown, PageInspectionError)
        self.assertEqual(unknown.code, "target_unknown")
        # The new IDs work.
        fresh = next(
            line.split("]")[0][1:]
            for line in second["frames"][0]["targets"].splitlines()
            if '"Search orders"' in line
        )
        self.assertIsNone(
            call(
                "page.act",
                snapshot_id=second["snapshot_id"],
                target_id=fresh,
                operation="enter",
                text="order 42",
            )
        )

    def test_an_action_can_look_at_the_page_it_leads_to_in_the_same_call(self):
        # Round 13 (ai, Codex): "click Poetry and tell me the cheapest book"
        # took 9 model calls (171k tokens, 53 s): a look, the click, another
        # look. With then, the click returns the page it led to.
        from concurrent.futures import Future
        from unittest.mock import patch

        from browser.agents.pages.page_inspector import PageInspectionError
        from browser.agents.tasks.task_client import TaskClient
        from browser.agents.tasks.task_policy import TaskPermissionError

        type(self).page_fixtures["/next"] = (
            b"<html><meta charset=utf-8><title>Poetry</title><body><h1>Poetry</h1>"
            b"<p>A Light in the Attic \xc2\xa351.77</p>"
            b"<p>Poems That Make Grown Women Cry \xc2\xa314.19</p>"
            b'<a href="/inspection">Back</a></body></html>'
        )
        task, _, session, page = self.session(
            actions=["navigate", "inspect", "read", "attach", "edit"]
        )
        self.load(session, page, HTML + '<a href="/next">Poetry</a>')
        client = self.service.client(task)

        def call(command, **arguments):
            future = client.submit(command, session_id=session, **arguments)
            self.wait_for(future.done)
            return future.result()

        found = call("page.inspect", find="Poetry")
        (line,) = found["frames"][0]["targets"].splitlines()
        followed = call(
            "page.navigate", target_id=line.split("]")[0][1:], then={"detail": "text"}
        )
        self.assertEqual(followed["status"], "loaded")
        self.assertTrue(followed["page"]["url"].endswith("/next"))
        self.assertIn(
            "Poems That Make Grown Women Cry £14.19", followed["page"]["text"]
        )
        # An address, then a look once it has loaded (it waits for that).
        opened = call(
            "session.navigate",
            url=self.origin + "/inspection",
            then={"find": "Search orders"},
        )
        lines = opened["page"]["frames"][0]["targets"].splitlines()
        self.assertTrue(any('"Search orders"' in line for line in lines))
        search = next(line for line in lines if '"Search orders"' in line)
        # A field filled, and the page as it is now, in one call.
        filled = call(
            "page.fill",
            snapshot_id=opened["page"]["snapshot_id"],
            fields=[
                {
                    "target_id": search.split("]")[0][1:],
                    "operation": "enter",
                    "text": "order 42",
                }
            ],
            then={"role": "field", "wait": "settled"},
        )
        self.assertEqual(filled["filled"], 1)
        (field,) = [
            line
            for line in filled["page"]["frames"][0]["targets"].splitlines()
            if '"Search orders"' in line
        ]
        self.assertIn('= "order 42"', field)
        self.assertIn("entered_value_kept", field)
        # A then that isn't one: refused before anything is done.
        with self.assertRaises(TaskPermissionError) as refused:
            call(
                "page.act",
                snapshot_id=filled["page"]["snapshot_id"],
                target_id=field.split("]")[0][1:],
                operation="enter",
                text="order 43",
                then={"wait": "forever"},
            )
        self.assertEqual(refused.exception.code, "invalid_then")
        still = call("page.inspect", role="field")
        self.assertIn('= "order 42"', still["frames"][0]["targets"])
        # The look fails after the action: the action's result still comes
        # back (it was done, and must not be done again), saying so.
        submit = TaskClient.submit

        def no_look(self, command, **arguments):
            if command == "page.inspect" and arguments.get("detail") == "compact":
                failed = Future()
                failed.set_exception(PageInspectionError("inspection_timeout"))
                return failed
            return submit(self, command, **arguments)

        target = next(
            line.split("]")[0][1:]
            for line in still["frames"][0]["targets"].splitlines()
            if '"Search orders"' in line
        )
        with patch.object(TaskClient, "submit", no_look):
            acted = call(
                "page.act",
                snapshot_id=still["snapshot_id"],
                target_id=target,
                operation="enter",
                text="order 44",
                then={},
            )
        self.assertEqual((acted["operation"], acted["status"]), ("enter", "applied"))
        self.assertNotIn("page", acted)
        self.assertIn("inspection_timeout", acted["page_not_read"])
        self.assertIn("do not do it again", acted["page_not_read"])

    def test_a_first_look_starts_with_what_the_page_has(self):
        # Round 15: a short outline first (how much text in how many
        # sections, how many links, buttons and fields, each form with its
        # fields), so the agent asks for just the part it needs.
        import re

        task, _, session, page = self.session(
            actions=["navigate", "inspect", "read", "attach"]
        )
        self.load(session, page, HTML)
        first = self.client(task, session_id=session)
        keys = list(first)
        self.assertLess(keys.index("summary"), keys.index("frames"))
        head, form = first["summary"].splitlines()
        self.assertRegex(
            head,
            r"^\d+ characters of text in 1 section \(outline\); 3 links, "
            r"1 button, 2 fields$",
        )
        self.assertRegex(
            form, r'^form GET /search, sent by b\d+ "Find": Search orders$'
        )
        # The button it names is the one in the look.
        button = re.search(r"sent by (b\d+)", form)[1]
        self.assertIn(f'[{button}] button "Find"', first["frames"][0]["targets"])
        # Looking for something, or reading on, it is not said again.
        for view in ({"find": "orders"}, {"role": "link"}, {"text_offset": 10}):
            with self.subTest(view=view):
                self.assertNotIn(
                    "summary", self.client(task, session_id=session, **view)
                )

    def test_text_only_reads_the_words_by_section_in_larger_parts(self):
        # Round 14: controls were 54-73% of a compact look, and an agent
        # reading a page (not acting on it) needs none of them.
        import re

        task, _, session, page = self.session(
            actions=["navigate", "inspect", "read", "attach"]
        )
        long_page = (
            "<html><title>Horses</title><body><h1>Horses</h1>"
            + "".join(
                f"<h2>Part {n}</h2><p>{'Horses graze on open grassland. ' * 12}"
                f'<a href="/breed/{n}">Breed number {n}</a></p>'
                + ("<p>The tolt is a fast four-beat gait.</p>" if n == 250 else "")
                for n in range(300)
            )
            + "<button>Subscribe</button></body></html>"
        )
        self.load(session, page, long_page)
        compact = self.client(task, session_id=session)
        first = self.client(task, session_id=session, detail="text")
        self.assertEqual(first["detail"], "text")
        self.assertNotIn("frames", first)
        self.assertNotIn("how_to_read", first)
        self.assertNotIn("Subscribe", json.dumps(json_value(first)))
        # Twice the words of a compact look, in an answer no bigger.
        self.assertGreater(len(first["text"]), 1.9 * len(compact["frames"][0]["text"]))
        self.assertLess(
            len(json.dumps(json_value(first))), len(json.dumps(json_value(compact)))
        )
        # By section: each heading on its own line, marked as Markdown.
        self.assertTrue(first["text"].startswith("# Horses\n## Part 0\nHorses graze"))
        self.assertIn("\n## Part 1\n", first["text"])
        # Where the rest is: each section after this part, where it starts
        # and how long it is; text_offset reads on from one.
        listed = re.findall(
            r"^## (Part \d+) \((\d+), \d+\)$", first["sections_after"], re.M
        )
        self.assertGreater(len(listed), 10)
        self.assertEqual(first["more"]["text_next_offset"], len(first["text"]))
        name, start = listed[0]
        on = self.client(
            task, session_id=session, detail="text", text_offset=int(start)
        )
        self.assertTrue(on["text"].startswith(f"## {name}\n"))
        # find: just the places that mention it, with where each starts.
        found = self.client(task, session_id=session, detail="text", find="tolt")
        self.assertRegex(found["text"], r"^\[at \d+, Part 250\] .*The tolt is a fast")
        self.assertLess(len(json.dumps(json_value(found))), 1_500)
        self.assertIn("1 places mention it", found["more"]["text"])

    def test_the_schema_offers_both(self):
        from browser.agents.gateway.agent_tools import TOOLS_BY_NAME

        schema = TOOLS_BY_NAME["steed_page_inspect"].input_schema
        self.assertEqual(
            schema["properties"]["detail"]["enum"], ["compact", "full", "text"]
        )
        for name in ("find", "role", "text_offset", "target_offset"):
            self.assertIn(name, schema["properties"])


if __name__ == "__main__":
    unittest.main()
