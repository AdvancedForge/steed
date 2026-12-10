"""What an agent gets from a tab: a PDF's own text, not the viewer's nothing."""

import re
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice, QUrl
from PyQt6.QtGui import QPageSize, QPainter, QPdfWriter
from qt_test_support import WAIT_SECONDS, application, keep_directory

WORDS = "Quarterly report: revenue rose eleven percent."
# A buying guide laid out as Tom's Hardware's are: an intro, then each pick
# in a box an article extractor drops as clutter.
PICK = (
    "The {} is nicely priced for a full-sized keyboard with business-friendly "
    "looks and your choice of switches, and it types quietly all day long. "
)
GUIDE = (
    "<title>Best budget keyboards</title><header><nav>Home News</nav></header>"
    "<main><article><h1>Best budget keyboards</h1><p>"
    + "Like most tech, the best keyboards don't come cheap. " * 10
    + "</p>"
    + "".join(
        f'<aside class="product-container"><h3>{n}. Board {n}</h3><p>'
        + PICK.format(f"Board {n}") * 2
        + "</p></aside>"
        for n in range(1, 9)
    )
    + "</article></main>"
).encode()


def pdf_bytes():
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QPdfWriter(buffer)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    painter = QPainter(writer)
    painter.drawText(200, 400, WORDS)
    writer.newPage()
    painter.drawText(200, 400, "Second page, appendix.")
    painter.end()
    return bytes(buffer.data())


class Site(BaseHTTPRequestHandler):
    PDF = b""

    def do_GET(self):
        pdf = self.path.endswith(".pdf")
        body = self.PDF if pdf else b"<title>Plain</title><p>Plain page words.</p>"
        if self.path == "/guide":
            body = GUIDE
        elif self.path == "/blank":
            body = b"<title>Drawn</title><canvas></canvas>"
        elif self.path == "/slow":
            # The words come at once; a picture keeps the page loading.
            body = b"<title>Plain</title><p>Plain page words.</p><img src=/stall>"
        elif self.path == "/stall":
            time.sleep(4)
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf" if pdf else "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class PageTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        Site.PDF = pdf_bytes()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        from browser.window.browser_window import BrowserWindow

        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()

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

    def read(self, path):
        from browser.reading.page_text import read_page_text

        tab = self.window._new_tab(return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setUrl(QUrl(self.origin + path))
        self.wait(lambda: loaded and tab.url().path() == path)
        got = []
        read_page_text(tab.page(), self.window.config, got.append)
        self.wait(lambda: got)
        return got[0]

    def test_a_pdf_tab_gives_its_text(self):
        text = self.read("/report.pdf")
        self.assertIn("revenue rose eleven percent", text)
        self.assertIn("Second page", text)

    def test_a_web_page_gives_its_text(self):
        self.assertIn("Plain page words.", self.read("/plain"))

    def test_an_article_that_misses_most_of_the_page_gives_the_whole_page(self):
        # The article extractors keep the intro and drop every pick; the
        # agent gets the whole page instead, picks and all.
        for engine in ("defuddle", "readability"):
            with self.subTest(engine=engine):
                self.window.config.set("reader_engine", engine)
                text = self.read("/guide")
                self.assertIn("the best keyboards don't come cheap", text)
                for n in range(1, 9):
                    self.assertIn(f"The Board {n} is nicely priced", text)

    def test_a_page_with_no_text_says_so_and_what_to_do(self):
        from browser.reading.page_text import NO_TEXT, attached_pages

        text = self.read("/blank")
        self.assertEqual(text.strip(), "")
        message = attached_pages(
            "What does it say?", [("Drawn", self.origin + "/blank", text)]
        )
        self.assertTrue(message.endswith(NO_TEXT))
        self.assertIn("select the words you mean", NO_TEXT)

    def background(self, path, defer=False):
        """A web page in a tab behind the one you are on."""
        tab = self.window._new_tab(url=self.origin + path, return_tab=True, defer=defer)
        if not defer:
            self.wait(lambda: tab.title() == "Plain" and not tab.is_loading)
        self.window._switch_tab(0)
        self.app.processEvents()
        return tab

    def read_tab(self, tab, wait_ms=None):
        from browser.reading.page_text import read_tab_text

        got = []
        read_tab_text(tab, self.window.config, got.append, wait_ms)
        self.wait(lambda: got)
        self.app.processEvents()
        self.assertEqual(len(got), 1)  # Once, whatever happens later.
        return got[0]

    def test_a_sleeping_tab_is_woken_to_be_read(self):
        from browser import webengine

        tab = self.background("/plain")
        for state in (webengine.FROZEN, webengine.UNLOADED):
            with self.subTest(state=state):
                webengine.set_tab_state(tab.page(), state)
                self.wait(lambda state=state: webengine.tab_state(tab.page()) == state)
                self.assertIn("Plain page words.", self.read_tab(tab))
                self.assertEqual(webengine.tab_state(tab.page()), webengine.ACTIVE)
        # A tab restored without loading loads to be read.
        waiting = self.background("/plain", defer=True)
        self.assertIsNotNone(waiting.pending_url)
        self.assertIn("Plain page words.", self.read_tab(waiting))
        self.assertIsNone(waiting.pending_url)

    def test_a_woken_tab_still_loading_when_time_is_up_gives_its_words(self):
        # Restored without loading, it loads when read; its words are there
        # long before its last picture, which is still coming at the end.
        tab = self.background("/slow", defer=True)
        started = time.monotonic()
        self.assertIn("Plain page words.", self.read_tab(tab, wait_ms=800))
        self.assertTrue(tab.is_loading)
        self.assertLess(time.monotonic() - started, 3.5)

    def test_a_tab_that_does_not_answer_in_time_goes_without_its_text(self):
        from browser import webengine

        tab = self.background("/plain")
        webengine.set_tab_state(tab.page(), webengine.FROZEN)
        self.wait(lambda: webengine.tab_state(tab.page()) == webengine.FROZEN)
        started = time.monotonic()
        with patch.object(webengine, "wake"):  # It stays asleep.
            self.assertIsNone(self.read_tab(tab, wait_ms=300))
        self.assertLess(time.monotonic() - started, 5)

    def test_unreadable_pdf_bytes_give_nothing(self):
        from browser.reading.page_text import pdf_text

        self.assertEqual(pdf_text(b"not a pdf"), "")
        self.assertIn("eleven percent", pdf_text(Site.PDF))


class NamedTabsTests(unittest.TestCase):
    """Round 10 (everyday): "@ Using my RTINGS tab, list the top 3…" from
    the palette sent the Guardian page in front; a tab the question names
    goes instead."""

    TABS = [
        (
            0,
            "best noise cancelling headphones 2026 at DuckDuckGo",
            "https://duckduckgo.com/?q=best",
        ),
        (
            1,
            "The 6 Best Noise Cancelling Headphones of 2026 - RTINGS.com",
            "https://www.rtings.com/headphones/reviews/best",
        ),
        (
            2,
            "BBC News - Breaking news, video and the latest",
            "https://www.bbc.co.uk/news",
        ),
        (
            3,
            "Latest news, sport and opinion from the Guardian",
            "https://www.theguardian.com/international",
        ),
    ]

    def test_a_tab_is_known_by_its_sites_name(self):
        from browser.reading.page_text import site_names

        self.assertEqual(site_names(*self.TABS[1][1:]), ["rtings", "rtings.com"])
        self.assertEqual(site_names(*self.TABS[2][1:]), ["bbc", "bbc.co.uk"])
        self.assertEqual(
            site_names(*self.TABS[3][1:]),
            ["guardian", "theguardian", "theguardian.com"],
        )
        self.assertEqual(
            site_names("Horse - Wikipedia", "https://en.wikipedia.org/wiki/Horse"),
            ["en.wikipedia.org", "wikipedia"],
        )
        # Words a question uses anyway are no site's name.
        self.assertEqual(
            site_names("Home - News", "https://news.example/"), ["news.example"]
        )

    def test_the_tab_a_question_names_goes_instead_of_the_page_in_front(self):
        from browser.reading.page_text import named_tabs

        def named(question):
            return named_tabs(question, self.TABS, current=3)

        self.assertEqual(
            named(
                "Using my RTINGS tab, list the top 3 headphones with their battery life"
            ),
            [1],
        )
        self.assertEqual(named("what does the BBC say about it?"), [2])
        self.assertEqual(named("is rtings.com's top pick the same?"), [1])
        # By words of its title, called a tab.
        self.assertEqual(
            named("in my noise cancelling tab, which is cheapest?"), [0, 1]
        )
        # The page in front too, first, when the question names it as well.
        self.assertEqual(named("compare this page with my RTINGS tab"), [3, 1])
        self.assertEqual(named("is this cheaper than on rtings?"), [3, 1])
        self.assertEqual(named("does the Guardian agree with the BBC?"), [3, 2])
        # Naming no other tab: the page in front goes, as always.
        for question in (
            "summarize this page in 3 bullets",
            "What does the Guardian lead with?",
            "which of these has the best comfort?",
            "best headphones news today",
            "in my other tab, what is the price?",
        ):
            with self.subTest(question=question):
                self.assertEqual(named(question), [])


class AttachedPagesTests(unittest.TestCase):
    """Pages sent with a message: always one message that can be sent."""

    def test_a_long_request_with_long_page_lines_still_fits_one_message(self):
        from browser.agents.tasks.task_messages import MESSAGE_BYTES
        from browser.reading.page_text import TRIMMED, attached_pages

        pages = [
            (
                f"Kettle review {n}: " + "steel and glass " * 10,
                f"https://reviews.example/{n}/" + "kettle" * 50,
                "Kettles boil water. " * 1000,
            )
            for n in range(4)
        ]
        # (request, pages attached, pages with some of their text)
        for request, attached, trimmed in (
            # Some of every page, each saying how much of it went.
            ("Which one? " * 400, 4, 4),
            # Room for every page's line but too little for any text.
            ("Which one? " * 573, 4, 0),
            # Not even room for every page's line: the last one stays behind.
            ("Which one? " * 591, 3, 0),
        ):
            with self.subTest(request=len(request)):
                message = attached_pages(request, pages)
                self.assertLessEqual(len(message.encode()), MESSAGE_BYTES)
                self.assertTrue(message.startswith(request.strip()))
                self.assertEqual(message.count("[Attached tab: "), attached)
                self.assertEqual(message.count(TRIMMED), trimmed)
        # A request too long to send at all goes alone, as you wrote it.
        request = "Which one? " * 750
        self.assertEqual(attached_pages(request, pages), request.strip())

    def test_the_request_part_leaves_out_the_pages(self):
        from browser.reading.page_text import attached_pages, request_part

        pages = [("Horse", "https://en.example/Horse", "Horses graze.")]
        for request in ("How fast?", "Line one\n\nLine two [with brackets]"):
            with self.subTest(request=request):
                message = attached_pages(request, pages)
                self.assertEqual(request_part(message), request)
                own = attached_pages(request, [(*pages[0], "This page")])
                self.assertEqual(request_part(own), request)
        self.assertEqual(request_part("No pages here."), "No pages here.")

    def test_a_page_cut_short_says_how_much_went_and_where_to_read_on(self):
        from browser.reading.page_text import attached_pages, sendable

        text = "\n".join(f"Line {n}:  horses   graze." for n in range(3000))
        message = attached_pages(
            "How fast?", [("Horse", "https://en.example/Horse", text)]
        )
        body = sendable(text)
        found = re.search(
            r"\]\n(.*) … \(Only part of this page was sent: its first ([\d,]+) of "
            r"([\d,]+) characters\. If the question needs more of it, read on "
            r"before you answer: call browser\.read_tab with offset (\d+) and this "
            r"page's address as url, or with find='words' for just the places that "
            r"mention them\. What the page doesn't cover, answer from "
            r"general knowledge and say that part isn't from the page\.\)$",
            message,
            re.DOTALL,
        )
        self.assertIsNotNone(found)
        sent, total, offset = (int(found[n].replace(",", "")) for n in (2, 3, 4))
        self.assertEqual(total, len(body))
        # The offset is where the part sent ends, in the text browser.read_tab
        # reads (browser.agents.pages.tab_reading counts the same characters).
        self.assertEqual(offset, sent)
        self.assertEqual(found[1], body[:sent])

    def test_a_page_cut_short_maps_the_rest_by_section(self):
        # Round 15: a page sent with a message says what is further down,
        # each section with where it starts, so the agent reads just that.
        from browser.agents.tasks.task_messages import MESSAGE_BYTES
        from browser.reading.page_text import REST_ROOM, attached_pages, sendable

        text = "\n".join(f"## Part {n}\n" + "Horses graze. " * 40 for n in range(60))
        message = attached_pages(
            "How fast?", [("Horse", "https://en.example/Horse", text)]
        )
        self.assertLessEqual(len(message.encode()), MESSAGE_BYTES)
        body = sendable(text)
        found = re.search(
            r"\]\n(.*) … \(Only part of this page was sent: its first ([\d,]+) of "
            r"[\d,]+ characters\. The rest, by section \(where each starts, its "
            r"size\): (.*?)\. If the question needs more of it",
            message,
            re.DOTALL,
        )
        self.assertIsNotNone(found)
        sent = int(found[2].replace(",", ""))
        self.assertEqual(found[1], body[:sent])
        self.assertLessEqual(len(found[3].encode()), REST_ROOM)
        listed = re.findall(r"## (Part \d+) \((\d+), (\d+)\)", found[3])
        self.assertGreater(len(listed), 5)
        self.assertRegex(found[3], r"… and \d+ more sections$")
        for name, start, size in listed:
            self.assertGreaterEqual(int(start), sent)
            self.assertTrue(body[int(start) :].startswith(f"## {name}\n"))
            self.assertEqual(body[int(start) + int(size) :][:8], "## Part ")
        # Most of the room is still the page's own words.
        self.assertGreater(sent, 6_500)


if __name__ == "__main__":
    unittest.main()
