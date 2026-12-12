"""Margin notes (browser/reading/margin_notes.py): Ask Agent ▸ Explain, Define or
Translate answers beside the selected words, in a note the page's scripts
can't see, with the page's layout untouched; Keep in chat takes it to the
sidebar; × or another page closes it; pages that can't show one, and the
setting, send the question to the sidebar as before."""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agents.chat.ask_agent_support import FakeSidebar, Request
from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QUrl, pyqtSignal
from PyQt6.QtWidgets import QMenu
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.reading import margin_notes
from browser.window.browser_window import EXPLAIN_SELECTION, BrowserWindow

# A narrow column with room beside it, under a policy that allows no style
# or script of the page's own: the note brings its own.
ARTICLE = (
    "<!doctype html><title>Plants</title><body>"
    '<table width="520" cellpadding="0"><tr><td>'
    '<p id="para">Plants turn light into sugar by <b id="word">photosynthesis</b>,'
    " using water and the air around them.</p><p>More about leaves.</p>"
    "</td></tr></table></body>"
)
OTHER = "<!doctype html><title>Other</title><p>Another page.</p>"
# An app's own scrolling pane, the page itself still.
PANE = (
    "<!doctype html><title>Pane</title><style>html, body { margin: 0; height: 100%;"
    " overflow: hidden } #pane { height: 300px; width: 500px; overflow: auto }"
    " #pane p { margin: 0 0 400px }</style><div id='pane'><p>Intro.</p>"
    "<p id='para'>Plants make sugar by <b id='word'>photosynthesis</b>.</p>"
    "<p>End.</p></div>"
)


class Pages(BaseHTTPRequestHandler):
    def do_GET(self):
        pane = self.path.startswith("/pane")
        body = (
            PANE if pane else ARTICLE if self.path.startswith("/article") else OTHER
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if not pane:
            self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class FakeAgent(QObject):
    """A quick job answered when the test says."""

    answered = pyqtSignal(str)
    failed = pyqtSignal(str)
    used = pyqtSignal(dict)
    made = []

    def __init__(self, command, prompt, parent=None):
        super().__init__(parent)
        self.prompt, self.stopped = prompt, False
        FakeAgent.made.append(self)

    def stop(self):
        self.stopped = True


class KeepingSidebar(FakeSidebar):
    def __init__(self):
        super().__init__()
        self.kept = []

    def keep_exchange(self, task_id, asked, answer, agent):
        self.kept.append((task_id, asked, answer, agent))
        return True


class MarginNoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        FakeAgent.made = []
        self.agents = [
            patch(
                "browser.agents.providers.agent_once.agent_command",
                return_value=["claude"],
            ),
            patch("browser.agents.providers.agent_once.AgentOnce", FakeAgent),
        ]
        for agent in self.agents:
            agent.start()
        self.window = BrowserWindow()
        self.window.resize(1200, 800)
        self.window.show()
        self.tab = self.window.tabs[self.window.current_tab_index]
        self.tab.setUrl(QUrl(self.base + "/article"))
        self.wait(lambda: self.tab.title() == "Plants")
        self.sidebar = KeepingSidebar()
        self.toggle = patch.object(
            self.window, "_toggle_agent_sidebar", side_effect=self.show_sidebar
        )
        self.toggle.start()

    def show_sidebar(self, visible):
        self.window.agent_sidebar = self.sidebar

    def tearDown(self):
        self.toggle.stop()
        for agent in self.agents:
            agent.stop()
        self.window.agent_sidebar = None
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

    def run_in(self, script, world=webengine.STEED_WORLD):
        found = []
        webengine.run_script(self.tab.page(), script, found.append, world=world)
        self.wait(lambda: bool(found))
        return found[0]

    def select_word(self):
        self.run_in(
            "(() => { const r = document.createRange();"
            " r.selectNodeContents(document.getElementById('word'));"
            " getSelection().removeAllRanges(); getSelection().addRange(r);"
            " return true; })()"
        )

    def explain(self, words="photosynthesis"):
        menu = QMenu()
        menu.addAction("Back")
        self.window._add_ask_agent_item(menu, self.tab, Request(selection=words))
        agent = next(a.menu() for a in menu.actions() if a.text() == "Ask agent")
        next(a for a in agent.actions() if a.text() == "Explain").trigger()

    def note(self, call):
        (note_id,) = self.window.margin_notes.notes
        return self.run_in(f"window.__steedNotes.get({json.dumps(note_id)}).{call}")

    def page_layout(self):
        """Where the page's own text is, and how wide the page is."""
        return self.run_in(
            "JSON.stringify([document.getElementById('para').getBoundingClientRect(),"
            " document.querySelector('table').getBoundingClientRect(),"
            " document.documentElement.scrollWidth])",
            webengine.PAGE_WORLD,
        )

    def test_explain_answers_beside_the_words_out_of_the_pages_reach(self):
        layout = self.page_layout()
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 1)
        (asking,) = FakeAgent.made
        # The words, the paragraph they are in and the page go to the agent
        # quick jobs use; nothing goes to the sidebar.
        self.assertTrue(asking.prompt.startswith(EXPLAIN_SELECTION))
        self.assertIn('"""\nphotosynthesis\n"""', asking.prompt)
        self.assertIn("Plants turn light into sugar by photosynthesis", asking.prompt)
        self.assertIn("“Plants” " + self.base + "/article", asking.prompt)
        self.assertEqual((self.sidebar.started, self.sidebar.drafts), (0, []))
        self.assertIn("thinking", self.note("state()"))
        asking.answered.emit("Photosynthesis is how plants **make sugar** from light.")
        self.wait(lambda: "make sugar" in self.note("text()"))
        self.assertIn("answered", self.note("state()"))
        # In the margin, right of the words' column, a line drawn to them.
        self.assertEqual(self.note("side()"), "left top")
        column = self.run_in(
            "document.querySelector('table').getBoundingClientRect().right",
            webengine.PAGE_WORLD,
        )
        self.assertGreater(self.note("at()")["left"], column)
        # The page's scripts see an empty element: no answer, no buttons; and
        # nothing on the page moved.
        hidden = self.run_in(
            "JSON.stringify([...document.documentElement.children]"
            ".filter(e => e.localName.startsWith('steed-note-'))"
            ".map(e => [e.shadowRoot, e.childElementCount, e.textContent,"
            " getComputedStyle(e).position, e.getBoundingClientRect().width,"
            " e.getBoundingClientRect().height]))",
            webengine.PAGE_WORLD,
        )
        self.assertEqual(json.loads(hidden), [[None, 0, "", "absolute", 0, 0]])
        self.assertNotIn(
            "make sugar",
            self.run_in("document.documentElement.innerText", webengine.PAGE_WORLD),
        )
        self.assertEqual(self.page_layout(), layout)
        # × closes it.
        self.note("press('close')")
        self.wait(lambda: not self.window.margin_notes.notes)
        self.assertEqual(
            self.run_in(
                "[...document.querySelectorAll('*')]"
                ".filter(e => e.localName.startsWith('steed-note-')).length",
                webengine.PAGE_WORLD,
            ),
            0,
        )

    def test_keep_in_chat_takes_the_question_and_answer_to_the_sidebar(self):
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 1)
        FakeAgent.made[0].answered.emit("How plants make sugar from light.")
        self.wait(lambda: "make sugar" in self.note("text()"))
        self.note("press('keep')")
        self.wait(lambda: bool(self.sidebar.kept))
        ((task, asked, answer, agent),) = self.sidebar.kept
        self.assertEqual(task, "new-task")
        self.assertTrue(asked.startswith("From “Plants”:\n> photosynthesis"))
        self.assertTrue(asked.endswith(EXPLAIN_SELECTION))
        self.assertEqual(
            (answer, agent), ("How plants make sugar from light.", "Claude Code")
        )
        self.assertEqual(self.window.margin_notes.notes, {})
        # No chat could open: the note stays, and the status bar says why.
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 2)
        FakeAgent.made[1].answered.emit("Sugar from light.")
        self.wait(lambda: "Sugar" in self.note("text()"))
        with patch.object(self.window, "agent_message", return_value=None):
            self.note("press('keep')")
            self.wait(
                lambda: "No chat could open" in self.window.status_bar.currentMessage()
            )
        self.assertEqual(len(self.window.margin_notes.notes), 1)
        self.note("press('close')")
        self.wait(lambda: not self.window.margin_notes.notes)
        # Not answered yet: it goes to the sidebar as a question to send.
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 3)
        self.note("press('keep')")
        self.wait(lambda: bool(self.sidebar.drafts))
        self.assertTrue(self.sidebar.drafts[-1].startswith("Explain this"))
        self.assertTrue(FakeAgent.made[2].stopped)

    def test_dragged_to_the_sidebar_it_is_kept_and_carries_no_answer(self):
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 1)
        FakeAgent.made[0].answered.emit("How plants make sugar from light.")
        self.wait(lambda: "make sugar" in self.note("text()"))
        (note,) = self.window.margin_notes.notes.values()
        # The drag holds the note's pass and nothing else: not its answer.
        self.assertEqual(
            self.note("drag()"), [["application/x-steed-note", note.pass_]]
        )
        # Dropped on the sidebar with a wrong pass: nothing; with its own,
        # kept as Keep in chat keeps it.
        self.assertFalse(self.window.margin_notes.kept_by_pass("0" * 24))
        self.assertEqual(self.sidebar.kept, [])
        self.assertTrue(self.window.margin_notes.kept_by_pass(note.pass_))
        self.assertEqual(self.sidebar.kept[0][2], "How plants make sugar from light.")
        self.assertEqual(self.window.margin_notes.notes, {})

    def test_the_note_follows_its_words_in_a_scrolling_pane(self):
        # Many sites scroll a pane of their own, not the page: the note moves
        # with the words.
        self.tab.setUrl(QUrl(self.base + "/pane"))
        self.wait(lambda: self.tab.title() == "Pane")
        self.run_in("document.getElementById('pane').scrollTop = 300; true")
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 1)
        FakeAgent.made[0].answered.emit("How plants make sugar.")
        self.wait(lambda: "make sugar" in self.note("text()"))
        top = self.note("at()")["top"]
        self.run_in("document.getElementById('pane').scrollTop = 350; true")
        self.wait(lambda: abs(self.note("at()")["top"] - (top - 50)) < 1)

    def test_another_page_closes_the_note_and_stops_its_question(self):
        self.select_word()
        self.explain()
        self.wait(lambda: len(FakeAgent.made) == 1)
        # Another part of the same page keeps it.
        self.tab.setUrl(QUrl(self.base + "/article#leaves"))
        self.wait(lambda: self.tab.url().fragment() == "leaves")
        self.assertEqual(len(self.window.margin_notes.notes), 1)
        self.tab.setUrl(QUrl(self.base + "/other"))
        self.wait(lambda: not self.window.margin_notes.notes)
        self.assertTrue(FakeAgent.made[0].stopped)

    def test_where_a_note_cant_be_the_sidebar_answers(self):
        # Words not selected on the page (in a frame, a PDF): the sidebar.
        self.run_in("getSelection().removeAllRanges(); true")
        self.explain()
        self.wait(lambda: bool(self.sidebar.drafts))
        self.assertTrue(self.sidebar.drafts[-1].startswith("Explain this"))
        self.assertEqual(FakeAgent.made, [])
        # Settings → Agents: answers in the sidebar.
        self.window.config.set(margin_notes.SETTING, "sidebar")
        self.select_word()
        self.explain()
        self.assertEqual(len(self.sidebar.drafts), 2)
        self.window.config.set(margin_notes.SETTING, "margin")
        # No assistant to ask: the sidebar, which says how to add one.
        with patch(
            "browser.agents.providers.agent_once.agent_command", return_value=None
        ):
            self.explain()
        self.assertEqual(len(self.sidebar.drafts), 3)
        self.assertEqual(FakeAgent.made, [])

    def test_a_kept_note_is_in_the_chat_and_goes_with_the_next_message(self):
        from browser.agents.chat.agent_sidebar import AgentSidebar

        service = self.window.profile_manager.registry.tasks
        future = service.broker.submit("task.create", objective="A chat")
        self.wait(future.done)
        task = future.result().task_id
        sidebar = SimpleNamespace(
            service=service,
            _carried={},
            _error="",
            _publish=lambda: None,
            refresh=lambda: None,
        )
        asked = "From “Plants”:\n> photosynthesis\n\n" + EXPLAIN_SELECTION
        self.assertTrue(
            AgentSidebar.keep_exchange(
                sidebar, task, asked, "How plants make sugar.", "Claude Code"
            )
        )
        messages = service.messages.read(task)["messages"]
        self.assertEqual(
            [(m["role"], m["text"]) for m in messages],
            [("user", asked), ("agent", "How plants make sugar.")],
        )
        # Answered: not waiting for the agent to read it.
        self.assertGreaterEqual(
            service.messages.read_sequence(task), messages[0]["sequence"]
        )
        name, earlier = sidebar._carried[task]
        self.assertEqual(name, "Claude Code (a note beside the page)")
        self.assertIn("How plants make sugar.", earlier)


class PromptTests(unittest.TestCase):
    def test_the_question_carries_the_words_and_where_they_are(self):
        found = margin_notes.prompt(
            "Define this.", "osmosis", "Water moves by osmosis.", "Cells", "https://x/"
        )
        self.assertTrue(found.startswith("Define this.\n\nThe words (from the page"))
        self.assertIn("“Cells” https://x/", found)
        self.assertIn("Water moves by osmosis.", found)
        self.assertIn("at most 90\nwords", found)
        # The words alone, when the paragraph is just them.
        self.assertNotIn("paragraph", margin_notes.prompt("Q", "osmosis", "osmosis"))

    def test_beside_the_words_unless_set_to_the_sidebar(self):
        self.assertTrue(margin_notes.answers_beside({}))
        self.assertFalse(margin_notes.answers_beside({margin_notes.SETTING: "sidebar"}))


if __name__ == "__main__":
    unittest.main()
