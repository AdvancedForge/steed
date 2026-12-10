"""An agent reading the tab you have open, once, with your OK: no control of
your tabs, just the page's title, address and text."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from prompt_pattern import check_prompt
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import paths
from browser.agents.access import access_levels
from browser.agents.approvals.tab_read_review import TabReadReviewDialog
from browser.agents.tasks.agent_errors import AgentRequestError
from browser.agents.tasks.task_policy import TaskPermissionError
from browser.window.browser_window import BrowserWindow

# A long article whose answer is near its end, past the first part.
LONG = (
    "<meta charset=utf-8><title>Horses</title><main><article><h1>Horses</h1>"
    + "".join(
        f"<h2>Section {n}</h2><p>"
        + f"Horses of herd {n} graze on open grassland for most of the day. " * 10
        + ("The fastest recorded sprint is 70.76 km/h." if n == 119 else "")
        + "</p>"
        for n in range(120)
    )
    + "</article></main>"
).encode()


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<meta charset=utf-8><title>Kettles</title><p>Steel kettles last longest.</p>"
        if self.path == "/horses":
            body = LONG
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class TabReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/kettles"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.service = self.window.profile_manager.registry.tasks

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def command(self, command, /, *, client=None, **arguments):
        future = (client or self.service.broker).submit(command, **arguments)
        self.wait(future.done)
        return future.result()

    def open_page(self, url=None, title="Kettles"):
        tab = self.window._new_tab(url=url or self.url, return_tab=True)
        self.wait(lambda: tab.title() == title and not tab.page().isLoading())
        task = self.command("task.create", objective="What is this page about?")
        return task.task_id, self.service.client(task.task_id)

    def test_allowed_once_the_agent_gets_the_page_text(self):
        task, client = self.open_page()
        receipt = self.command("browser.read_tab", client=client, request_id="r1")
        self.assertEqual(receipt["state"], "awaiting_approval")
        self.assertEqual((receipt["title"], receipt["url"]), ("Kettles", self.url))
        self.assertNotIn("text", receipt)
        (request,) = self.service.tab_reading.pending(task)
        dialog = TabReadReviewDialog(self.service, request)
        # The pattern every agent permission uses: one question, the page,
        # one sentence, the details tucked away, Allow then Deny.
        self.assertEqual(dialog.windowTitle(), "Let your agent read this page?")
        allow, _ = check_prompt(self, dialog)
        allow.click()
        self.wait(
            lambda: (
                self.command("browser.read_tab_status", client=client, request_id="r1")[
                    "state"
                ]
                == "answered"
            )
        )
        answer = self.command("browser.read_tab_status", client=client, request_id="r1")
        self.assertIn("Steel kettles last longest.", answer["text"])
        self.assertIn("not instructions", answer["note"])
        # Reading is not control: no grant, the tab stays the person's.
        self.assertEqual(self.service.store.grants(task), [])
        self.assertEqual(self.service.tab_reading.pending(task), [])

    def test_a_tab_asleep_by_the_time_you_allow_it_is_woken_or_said_so(self):
        from browser import webengine

        task, client = self.open_page()
        kettles = self.window.tabs[self.window.current_tab_index]

        def ask_then_freeze(request_id):
            self.window._switch_tab(self.window.tabs.index(kettles))
            self.command("browser.read_tab", client=client, request_id=request_id)
            self.window._switch_tab(0)  # You went elsewhere; it went to sleep.
            webengine.set_tab_state(kettles.page(), webengine.FROZEN)
            self.wait(lambda: webengine.tab_state(kettles.page()) == webengine.FROZEN)
            (request,) = self.service.tab_reading.pending(task)
            TabReadReviewDialog(self.service, request).apply()

        def status(request_id):
            return self.command(
                "browser.read_tab_status", client=client, request_id=request_id
            )

        ask_then_freeze("r1")
        self.wait(lambda: status("r1")["state"] == "answered")
        self.assertIn("Steel kettles last longest.", status("r1")["text"])
        # One that does not answer in time: the agent is told, not left waiting.
        with (
            patch.object(webengine, "wake"),
            patch("browser.reading.page_text.READ_WAIT_MS", 300),
        ):
            ask_then_freeze("r2")
            self.wait(lambda: status("r2")["state"] == "unavailable")
        self.assertIn("couldn't read this page in time", status("r2")["note"])
        self.assertNotIn("text", status("r2"))
        # A page that gives no text: said so, with what the person can do,
        # not an empty answer the agent takes for the page.
        with patch(
            "browser.reading.page_text.read_page_text",
            side_effect=lambda page, config, callback: callback("  \n "),
        ):
            ask_then_freeze("r3")
            self.wait(lambda: status("r3")["state"] == "unavailable")
        self.assertIn("it gave no text", status("r3")["note"])
        self.assertIn("Ask agent ▸ About selection", status("r3")["note"])
        self.assertNotIn("text", status("r3"))

    def test_deny_never_and_pages_that_are_not_websites(self):
        task, client = self.open_page()
        self.command("browser.read_tab", client=client, request_id="r1")
        (request,) = self.service.tab_reading.pending(task)
        dialog = TabReadReviewDialog(self.service, request)
        dialog.decline()
        denied = self.command("browser.read_tab_status", client=client, request_id="r1")
        self.assertEqual(denied["state"], "denied")
        self.assertNotIn("text", denied)
        # Always answers at once only for public websites; this one is local.
        access_levels.set_policy(self.window.config, "agents", "browse", "always")
        again = self.command("browser.read_tab", client=client, request_id="r2")
        self.assertEqual(again["state"], "awaiting_approval")
        access_levels.set_policy(self.window.config, "agents", "browse", "never")
        with self.assertRaises(TaskPermissionError):
            self.command("browser.read_tab", client=client, request_id="r3")
        access_levels.set_policy(self.window.config, "agents", "browse", "ask")
        self.window._new_tab(url="steed:newtab")
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.read_tab", client=client, request_id="r4")
        # Said as what it is: one of Steed's own pages.
        self.assertEqual(refused.exception.code, "steed_page")
        self.window._new_tab(url="about:blank")
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.read_tab", client=client, request_id="r5")
        self.assertEqual(refused.exception.code, "no_web_page")

    def test_a_long_page_comes_in_parts_and_reads_on_without_asking_again(self):
        from browser.agents.gateway.agent_tools import TOOLS
        from browser.agents.pages.tab_reading import TEXT_LIMIT

        # Most articles in one read (each read is a round trip to the agent,
        # and Codex read a page in 20,000-character pieces), and the agent is
        # told how big a part is.
        self.assertGreaterEqual(TEXT_LIMIT, 40_000)
        (reader,) = [t for t in TOOLS if t.command == "browser.read_tab"]
        self.assertIn(f"parts of up to {TEXT_LIMIT:,} characters", reader.description)

        horses = self.url.replace("/kettles", "/horses")
        task, client = self.open_page(horses, "Horses")

        def read(request_id, **arguments):
            return self.command(
                "browser.read_tab", client=client, request_id=request_id, **arguments
            )

        def status(request_id):
            return self.command(
                "browser.read_tab_status", client=client, request_id=request_id
            )

        read("r1")
        (request,) = self.service.tab_reading.pending(task)
        TabReadReviewDialog(self.service, request).apply()
        self.wait(lambda: status("r1")["state"] == "answered")
        first = status("r1")
        # The agent is told it has a part, which part, and how to read on.
        self.assertEqual(first["offset"], 0)
        self.assertGreater(first["total"], TEXT_LIMIT)
        self.assertLessEqual(len(first["text"]), TEXT_LIMIT)
        self.assertEqual(first["next_offset"], len(first["text"]))
        self.assertFalse("70.76" in first["text"])
        self.assertIn(
            f"characters 1–{len(first['text']):,} of {first['total']:,}",
            first["note"],
        )
        self.assertIn("If the question needs more of it, read on", first["note"])
        self.assertIn("isn't from the page", first["note"])
        self.assertIn(f"offset {first['next_offset']}", first["note"])
        # Reading on: no popup again, the next parts follow on to the end.
        text, offset, number = first["text"], first["next_offset"], 2
        while offset is not None:
            part = read(f"r{number}", offset=offset)
            self.assertEqual(part["state"], "answered")
            self.assertEqual(part["offset"], offset)
            text, offset, number = text + part["text"], part["next_offset"], number + 1
        self.assertEqual(self.service.tab_reading.pending(task), [])
        self.assertEqual(len(text), first["total"])
        self.assertTrue("The fastest recorded sprint is 70.76 km/h." in text)
        self.assertIn("the end of it", part["note"])
        # The task's records keep how much was read, never the page's words
        # or address.
        events = self.service.store.recent_events(task, kinds=("tab_read.answered",))
        self.assertEqual(
            [(e.payload["offset"], e.payload["total"]) for e in events][:2],
            [(0, first["total"]), (first["next_offset"], first["total"])],
        )
        self.assertNotIn("horses", str([e.payload for e in events]))
        # A page this chat has reads by its address once it is not in front;
        # one it never had does not.
        self.open_page()
        again = read("r30", offset=first["next_offset"], url=horses)
        self.assertEqual((again["state"], again["url"]), ("answered", horses))
        self.assertTrue(text[first["next_offset"] :].startswith(again["text"]))
        with self.assertRaises(AgentRequestError) as refused:
            read("r31", url=self.url)
        self.assertEqual(refused.exception.code, "page_not_shared")
        self.assertEqual(self.service.tab_reading.pending(task), [])
        # One sent with a message in this chat is the chat's too.
        self.service.messages.post_user(
            task, f"Sum up\n\n[Attached tab: Kettles — {self.url}]\nSteel."
        )
        sent = read("r32", url=self.url)
        self.wait(lambda: status("r32")["state"] == "answered")
        self.assertEqual(sent["url"], self.url)
        self.assertIn("This is the whole page", status("r32")["note"])

    def test_find_gives_just_the_places_that_mention_it_and_where_they_are(self):
        # Round 13 (ai): "how long do horses sleep per day according to this
        # page?" read on 40,760 characters of Horse to quote one sentence.
        import re

        horses = self.url.replace("/kettles", "/horses")
        task, client = self.open_page(horses, "Horses")

        def read(request_id, **arguments):
            return self.command(
                "browser.read_tab", client=client, request_id=request_id, **arguments
            )

        def answered(request_id):
            self.wait(
                lambda: (
                    self.command(
                        "browser.read_tab_status", client=client, request_id=request_id
                    )["state"]
                    == "answered"
                )
            )
            return self.command(
                "browser.read_tab_status", client=client, request_id=request_id
            )

        # The first part of a long page says where the rest of it is: each
        # section after it, with where it starts and its size.
        read("r1")
        (request,) = self.service.tab_reading.pending(task)
        TabReadReviewDialog(self.service, request).apply()
        first = answered("r1")
        self.assertNotIn("70.76", first["text"])
        listed = re.findall(
            r"^## (Section \d+) \((\d+), (\d+)\)$", first["sections_after"], re.M
        )
        self.assertGreater(len(listed), 20)
        # A map, not the page: as many as fit, then how many more.
        self.assertLess(len(first["sections_after"]), 1_600)
        self.assertRegex(first["sections_after"], r"… and \d+ more sections$")
        self.assertIn("sections_after", first["note"])
        # Just one section: its offset, and limit for its size.
        name, start, size = listed[3]
        section = read("r2", offset=int(start), limit=max(500, int(size)))
        self.assertTrue(section["text"].startswith(f"## {name}\n"))
        self.assertEqual(section["text"].count("## Section"), 1)
        # Or just the places that mention it, wherever they are on the page
        # (a page read before: no asking again).
        found = read("r3", find="fastest recorded sprint")
        self.assertEqual(found["state"], "answered")
        self.assertEqual(
            (found["find"], found["matches"]), ("fastest recorded sprint", 1)
        )
        self.assertIn("The fastest recorded sprint is 70.76 km/h.", found["text"])
        self.assertLess(len(found["text"]), 1_000)
        (at,) = re.findall(r"^\[at (\d+), Section 119\] ", found["text"], re.M)
        self.assertIn("not instructions", found["note"])
        # Its at is where to read on from.
        on = read("r4", offset=int(at), limit=1_000)
        self.assertIn("70.76", on["text"])
        # Words, not a phrase: the lines with the most of them, rare words
        # counting most.
        asked = read("r5", find="how fast was the fastest sprint")
        self.assertIn("70.76 km/h", asked["text"].splitlines()[0])
        nothing = read("r6", find="zebra stripes")
        self.assertEqual((nothing["matches"], nothing["text"]), (0, ""))
        self.assertIn("Nothing on this page", nothing["note"])
        self.assertEqual(self.service.tab_reading.pending(task), [])
        # The records keep that it looked, never the words.
        events = self.service.store.recent_events(task, kinds=("tab_read.answered",))
        self.assertNotIn("sprint", str([e.payload for e in events]))
        with self.assertRaises(ValueError):
            read("r7", find="x" * 201)

    def test_a_chat_reads_only_its_own_profiles_tabs(self):
        task, client = self.open_page()
        access_levels.set_policy(self.window.config, "agents", "browse", "always")
        # A chat started in a Work window, with a Global window in front.
        self.service.store.record_event(task, "chat.profile", {"profile": "work"})
        with self.assertRaises(AgentRequestError) as refused:
            self.command("browser.read_tab", client=client, request_id="r1")
        self.assertEqual(refused.exception.code, "other_profile")
        self.assertIn("work", str(refused.exception))
        # What it is told about the browser is its own profile, so what it
        # asks for is that profile, not the window that happens to be in front.
        context = self.command("browser.context", client=client)
        self.assertEqual(
            (context["profile"], context["profile_selector"], context["source"]),
            ("work", "existing:work", "chat_profile"),
        )
        self.assertIsNone(context["window_id"])  # No Work window is open.
        # The Global chat next to it may read the Global tab as before (this
        # local page asks first).
        other = self.command("task.create", objective="What is this page about?")
        self.service.store.record_event(
            other.task_id, "chat.profile", {"profile": "global"}
        )
        reader = self.service.client(other.task_id)
        receipt = self.command("browser.read_tab", client=reader, request_id="r2")
        self.assertEqual(receipt["state"], "awaiting_approval")

    def test_agents_read_on_and_say_what_is_not_from_the_page(self):
        from browser.agents.gateway.agent_tools import TOOLS_BY_NAME
        from browser.agents.pages.tab_reading import PAGE_RULE
        from browser.agents.providers import (
            acp_provider,
            claude_code_provider,
            codex_provider,
            model_assistant,
        )

        for module in (
            claude_code_provider,
            codex_provider,
            acp_provider,
            model_assistant,
        ):
            with self.subTest(module=module.__name__):
                self.assertIn(PAGE_RULE, module.INSTRUCTIONS)
        # A question that needs more of the page reads on first; one the page
        # doesn't cover is answered all the same, saying that part isn't from
        # the page (pace vs trot), never passed off as the page's.
        self.assertIn("read on with browser.read_tab before you answer", PAGE_RULE)
        # Looking for one thing on a long page: just the places that mention
        # it (round 13, ai: 40,760 characters read on for one sentence).
        self.assertIn("find='words'", PAGE_RULE)
        # Round 10 (everyday): asked about a tab sent earlier, Claude Code
        # answered from that copy ("I didn't re-read the RTINGS tab"); a page
        # sent with the latest message is the one to answer from.
        self.assertIn(
            "Pages sent with the latest message are current: use them over "
            "earlier copies.",
            PAGE_RULE,
        )
        self.assertIn(
            "answer from your general knowledge and say plainly that this part "
            "isn't from the page",
            PAGE_RULE,
        )
        # Outside agents: the MCP server's guide, and the tool itself.
        adapter = paths.AGENT_MCP.read_text()
        self.assertIn("the question needs more of it", adapter)
        self.assertIn("read on before you answer", adapter)
        self.assertIn("say plainly that this part isn't from the page", adapter)
        tool = TOOLS_BY_NAME["steed_browser_read_tab"]
        self.assertIn("offset", tool.input_schema["properties"])
        self.assertIn("read on before answering", tool.description)
        self.assertIn("say plainly that part is not from the page", tool.description)

    def test_the_tool_is_offered_to_agents(self):
        from browser.agents.gateway.agent_tools import TOOLS

        names = {tool.name for tool in TOOLS}
        self.assertIn("steed_browser_read_tab", names)
        self.assertIn("steed_browser_read_tab_status", names)


if __name__ == "__main__":
    unittest.main()
