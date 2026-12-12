"""Reader view: article text only, shown in a sealed page, closed on navigation."""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.reading.reader_article import MIN_ARTICLE, article
from browser.window.browser_window import BrowserWindow

PARAGRAPH = (
    "Steed keeps the reading calm. This sentence is long enough to count as "
    "article text, and it repeats so the article is clearly the main content."
)
ARTICLE = f"""<!doctype html><title>Story</title>
<meta property="og:site_name" content="Example News"><meta name="author" content="Ada">
<nav class="menu"><a href="/a">Home</a> <a href="/b">World</a> <a href="/c">Sports</a></nav>
<aside class="sidebar related"><p>Related: something else entirely that is not the story at all.</p></aside>
<article><h1>The headline</h1>
{"".join(f"<p>{PARAGRAPH} ({n})</p>" for n in range(8))}
<img src="/pic.png" alt="A picture" width="300" height="200">
<img src="/fake.png" alt="Not a picture" width="300" height="200">
<img src="/big.png" alt="Too big" width="300" height="200">
<img src="/pic.png" alt="icon" width="16" height="16">
<h2>A section</h2><ul><li>First point that is reasonably descriptive.</li><li>Second point.</li></ul>
<p>&lt;img src=x onerror="document.title='pwned'"&gt; shown as text</p>
<div class="comments"><p>A comment that should not appear in the reader at all, really.</p></div>
</article>""".encode()
SHORT = b"<title>Short</title><p>Hello.</p><a href='/x'>Link</a>"
# A buying guide laid out as Tom's Hardware's is: an intro, then each pick in
# a box marked aria-hidden while a sign-up wall decides, though you see it;
# every article extractor drops the picks.
PICK = (
    "The {} is nicely priced for a full-sized keyboard with business-friendly "
    "looks and your choice of switches, and it types quietly all day long. "
)
GUIDE = (
    "<title>Best budget keyboards</title><header><nav>"
    + " ".join(f"<a href='/{n}'>Section {n}</a>" for n in range(6))
    + "</nav></header><main><article><h1>Best budget keyboards</h1><p>"
    + "Like most tech, the best keyboards don't come cheap. " * 10
    + "</p>"
    + "".join(
        f'<div class="product-container" aria-hidden="true"><h3>{n}. Board {n}</h3>'
        f"<p>{PICK.format(f'Board {n}') * 2}</p></div>"
        for n in range(1, 9)
    )
    + "</article></main>"
).encode()
# An essay laid out the old way: text in <font> with <br>s, and the only <p>
# a short epigraph (where Steed's own extractor picks the epigraph).
ESSAY_TEXT = " ".join(
    f"Essay sentence {n} carries the actual argument forward." for n in range(60)
)
ESSAY = (
    "<title>An essay</title><table><tr><td><img src='/logo.gif' width=20 height=20>"
    "<a href='/a'>Home</a> <a href='/b'>Essays</a></td><td>"
    "<p>The best lack all conviction, while the worst are full of intensity.</p>"
    "<font size=2>"
    + "<br><br>".join(ESSAY_TEXT[i : i + 400] for i in range(0, len(ESSAY_TEXT), 400))
    + "</font></td></tr></table>"
).encode()

# Footnote markers as an encyclopedia writes them: raised links to the notes,
# a bracketed "citation needed", and the notes' links back.
FOOTNOTED = (
    '<meta charset="utf-8"><title>Web browser</title><main><h1>Web browser</h1>'
    "<p>Browsers run on many devices, including smartwatches and consoles."
    '<sup id="r1" class="reference"><a href="#note-1">[1]</a></sup> '
    + PARAGRAPH
    + " The rest share about (~2%)."
    '<sup class="reference"><a href="#note-2">[2]</a></sup>'
    '<sup class="reference"><a href="#note-3">[3]</a></sup></p>'
    "<p>The area is 3 m<sup>2</sup> and it came 1<sup>st</sup>. "
    + PARAGRAPH
    + '<sup class="noprint"><i>[<a href="/wiki/Citation_needed">citation needed'
    "</a>]</i></sup></p>"
    + "".join(f"<p>{PARAGRAPH} ({n})</p>" for n in range(4))
    + '<h2>Notes</h2><ol><li id="note-1"><a href="#r1">^</a> A synthetic note.</li>'
    '<li id="note-2"><a href="#r1">↩</a> Another synthetic note.</li></ol></main>'
).encode()


# A name in straight quotes around a link, as an encyclopedia writes it
# (Defuddle put spaces inside the quotes: " Quantum ").
QUOTED = (
    '<meta charset="utf-8"><title>Firefox</title><main><h1>Firefox</h1>'
    + "".join(
        "<p>Firefox began incorporating new technology under the codename"
        ' "<a href="/wiki/Firefox_Quantum">Quantum</a>" to promote'
        ' <a href="/wiki/Parallel_computing">parallelism</a> and a more intuitive'
        f' interface, said "<b>the</b> team" ({n}).</p>'
        for n in range(6)
    )
    + "</main>"
).encode()


# An encyclopedia's pronunciation, a span a letter, and a word half in bold:
# Defuddle put a space between each ("/ v ɪ m /", "v i im proved").
IPA = (
    '<meta charset="utf-8"><title>Vim</title><main><h1>Vim (text editor)</h1>'
    '<p><b>Vim</b> (<span class="IPA" lang="en-fonipa"><a href="/wiki/IPA">/'
    '<span style="border-bottom:1px dotted"><span title="v">v</span>'
    '<span title="i">ɪ</span><span title="m">m</span></span>/</a></span>;'
    '<sup class="reference"><a href="#note-5">[5]</a></sup> short for <b>v</b>i'
    " <b>im</b>proved) is a free and open-source text editor that runs in a"
    " terminal and as a graphical program called gvim.</p>"
    + "".join(
        f"<p>Water is H<sub>2</sub>O, energy is mc<sup>2</sup>, and <i>Bram</i>"
        f" <b>Moolenaar</b> wrote the editor in the early nineties ({n}).</p>"
        for n in range(6)
    )
    + "</main>"
).encode()


def png_bytes():
    from PyQt6.QtCore import QBuffer, QIODevice
    from PyQt6.QtGui import QColor, QImage

    image = QImage(300, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


IMAGES = {}


class Pages(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (
            SHORT
            if self.path == "/short"
            # The page's title and its article's headline are the same words.
            else ARTICLE.replace(
                b"<title>Story</title>", b"<title>The headline</title>"
            )
            if self.path == "/same-title"
            else ESSAY
            if self.path == "/essay"
            else FOOTNOTED
            if self.path == "/footnotes"
            else QUOTED
            if self.path == "/quoted"
            else IPA
            if self.path == "/ipa"
            else GUIDE
            if self.path == "/guide"
            else IMAGES.get(self.path, ARTICLE)
        )
        self.send_response(200)
        self.send_header(
            "Content-Type", "image/png" if self.path in IMAGES else "text/html"
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ArticleTests(unittest.TestCase):
    def test_image_types_come_from_the_bytes(self):
        from browser.reading.reader_view import image_type

        self.assertEqual(image_type(b"\x89PNG\r\n\x1a\nrest"), "image/png")
        self.assertEqual(image_type(b"\xff\xd8\xff\xe0"), "image/jpeg")
        self.assertEqual(image_type(b"RIFF1234WEBPVP8 "), "image/webp")
        self.assertEqual(image_type(b"\x00\x00\x00\x1cftypavif"), "image/avif")
        for other in (b"<svg xmlns=", b"<script>", b"", b"GIF8"):
            self.assertIsNone(image_type(other))

    def test_rejects_short_or_malformed_answers_and_cleans_blocks(self):
        for raw in (
            None,
            "x",
            "[]",
            '{"ok": false}',
            json.dumps({"ok": True, "blocks": []}),
        ):
            self.assertIsNone(article(raw))
        text = "word " * (MIN_ARTICLE // 4)
        content = article(
            json.dumps(
                {
                    "ok": True,
                    "title": "T" * 400,
                    "site": 5,
                    "blocks": [
                        {"type": "p", "text": text},
                        {"type": "script", "text": "bad"},
                        {"type": "p", "text": 7},
                        {"type": "h2", "text": "   "},
                    ],
                }
            )
        )
        self.assertEqual([b["type"] for b in content["blocks"]], ["p"])
        self.assertEqual(len(content["title"]), 300)
        self.assertEqual(content["site"], "")
        self.assertGreaterEqual(content["minutes"], 1)


class ReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        IMAGES.update(
            {
                "/pic.png": png_bytes(),
                "/fake.png": b"<script>alert(1)</script>",
                "/big.png": b"\x89PNG\r\n\x1a\n" + b"0" * 2_100_000,
            }
        )
        cls.server = HTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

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
        self.window.resize(1000, 700)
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

    def js(self, page, source):
        out = []
        webengine.run_script(page, source, out.append, world=webengine.PAGE_WORLD)
        self.wait(lambda: out)
        return out[0]

    def open(self, path="/story"):
        tab = self.window._new_tab(url=self.origin + path, return_tab=True)
        self.wait(lambda: not tab.page().isLoading() and tab.title())
        return tab

    def reader(self, tab):
        self.window._toggle_reader()
        self.wait(lambda: tab.reader_panel is not None)
        panel = tab.reader_panel
        self.wait(lambda: panel.surface.ready)
        self.wait(
            lambda: self.js(
                panel.surface.page, "document.getElementById('title').textContent"
            )
        )
        return panel

    def test_article_text_only_and_nothing_from_the_site_runs(self):
        tab = self.open()
        panel = self.reader(tab)
        page = panel.surface.page
        text = self.js(page, "document.body.innerText")
        self.assertIn("The headline", text)
        self.assertIn("A section", text)
        self.assertIn("Second point.", text)
        self.assertIn("Example News".upper(), text.upper())
        self.assertIn("Ada", text)
        for absent in ("Sports", "Related:", "A comment that should not"):
            self.assertNotIn(absent, text)
        self.assertIn('<img src=x onerror="document.title', text)
        # The only images are the reader's own, holding inline data at most.
        sources = self.js(
            page, "[...document.images].map(i => i.getAttribute('src') || '')"
        )
        self.assertTrue(all(s == "" or s.startswith("data:image/") for s in sources))
        self.assertNotEqual(tab.title(), "pwned")
        self.assertEqual(self.js(page, "document.querySelectorAll('ul li').length"), 2)

    def test_a_headline_that_repeats_the_title_shows_once(self):
        tab = self.open("/same-title")
        panel = self.reader(tab)
        text = self.js(panel.surface.page, "document.body.innerText")
        self.assertEqual(text.count("The headline"), 1)

    def test_images_are_fetched_checked_and_can_be_hidden(self):
        # Image checks come after extraction, whichever engine; Steed's own
        # keeps every image the page shows (Defuddle drops an image whose file
        # is also used as an icon, as /pic.png is here).
        self.window.config.set("reader_engine", "steed")
        tab = self.open()
        panel = self.reader(tab)
        page = panel.surface.page
        images = [b for b in panel.content["blocks"] if b["type"] == "img"]
        # Images the page could not show, and the 16-pixel icon, are left out.
        self.assertEqual([b["text"] for b in images], ["A picture"])
        shown = (
            "[...document.querySelectorAll('figure:not([hidden]) img')].map(i => i.alt)"
        )
        self.wait(lambda: self.js(page, shown) == ["A picture"])
        # Steed's own checks: real image bytes only, and a size limit.
        for path in ("/fake.png", "/big.png"):
            panel.content["blocks"].append(
                {"type": "img", "text": path, "src": self.origin + path}
            )
        panel.fetch_images()
        self.wait(lambda: not panel.replies)
        self.assertTrue(
            self.js(
                page, "document.querySelector('figure:not([hidden]) img').src"
            ).startswith("data:image/png;base64,")
        )
        self.assertEqual(len(panel.images), 1)
        panel.command(
            {
                "context": panel.context,
                "sequence": panel.sequence + 1,
                "action": "images",
                "show": False,
            }
        )
        self.assertFalse(self.window.config.get("reader_images"))
        self.wait(lambda: self.js(page, shown) == [])

    def test_photo_theme_takes_the_new_tab_photos_colours(self):
        from PyQt6.QtGui import QColor, QImage

        pages = self.window.profile_manager.registry.start_pages
        image = QImage(160, 90, QImage.Format.Format_RGB32)
        image.fill(QColor("#2a6f97"))
        with (
            patch.object(pages, "theme_tint", return_value="#2a6f97"),
            patch.object(pages, "background_image", return_value=("k", image)),
        ):
            tab = self.open()
            panel = self.reader(tab)
            self.assertEqual(panel.options()[0], "photo")  # The default.
            look = panel.photo_look()
            self.assertTrue(look["backdrop"].startswith("data:image/jpeg;base64,"))
            background = QColor(look["palette"]["bg"])
            self.assertGreater(background.blue(), background.red())  # Its hue.
            page = panel.surface.page
            self.wait(
                lambda: self.js(
                    page, "document.documentElement.classList.contains('reader-photo')"
                )
            )
            self.assertEqual(
                self.js(
                    page,
                    "getComputedStyle(document.documentElement)"
                    ".getPropertyValue('--reader-bg').trim()",
                ),
                look["palette"]["bg"],
            )
        # Other themes keep their own colours and no photo.
        panel.command(
            {
                "context": panel.context,
                "sequence": panel.sequence + 1,
                "action": "theme",
                "theme": "sepia",
            }
        )
        self.wait(
            lambda: (
                not self.js(
                    page, "document.documentElement.classList.contains('reader-photo')"
                )
            )
        )

    def test_controls_persist_and_f9_or_navigation_closes(self):
        tab = self.open()
        panel = self.reader(tab)

        def send(**command):
            panel.command(
                {"context": panel.context, "sequence": panel.sequence + 1, **command}
            )

        send(action="theme", theme="sepia")
        send(action="size", step=1)
        self.assertEqual(self.window.config.get("reader_theme"), "sepia")
        self.assertEqual(self.window.config.get("reader_font_size"), 20)
        send(action="theme", theme="neon")
        self.assertEqual(self.window.config.get("reader_theme"), "sepia")
        self.window._toggle_reader()
        self.assertIsNone(tab.reader_panel)
        panel = self.reader(tab)
        tab.setUrl(QUrl(self.origin + "/next"))
        self.wait(lambda: tab.reader_panel is None)
        self.assertTrue(panel.disposed)

    def test_every_colour_button_sets_its_colours(self):
        # Sepia and Dark did nothing (everyday review, round 9): the page's
        # root is marked data-theme (light or dark) too, so the colour
        # buttons' wiring caught it, and every click anywhere then set the
        # colours back to Light.
        tab = self.open()
        panel = self.reader(tab)
        page = panel.surface.page

        def settled():
            end = time.monotonic() + 0.4
            while time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.01)

        colours = {"sepia": "#f4ecd8", "dark": "#16191f", "light": "#fbfaf7"}
        for theme in ("sepia", "dark", "light", "photo"):
            self.js(
                page,
                f"document.querySelector('.themes [data-theme={theme}]').click(); true",
            )
            self.wait(lambda t=theme: self.window.config.get("reader_theme") == t)
            settled()
            self.assertEqual(self.window.config.get("reader_theme"), theme)
            self.wait(
                lambda t=theme: (
                    self.js(page, "document.documentElement.dataset.reader") == t
                )
            )
            if theme in colours:
                self.assertEqual(
                    self.js(
                        page,
                        "getComputedStyle(document.documentElement)"
                        ".getPropertyValue('--reader-bg').trim()",
                    ),
                    colours[theme],
                )
        # Other buttons leave the colours alone.
        self.js(page, "document.getElementById('larger').click(); true")
        self.wait(lambda: self.window.config.get("reader_font_size") == 20)
        settled()
        self.assertEqual(self.window.config.get("reader_theme"), "photo")

    def test_the_bars_buttons_say_what_they_do(self):
        # "Photo colours" and a greyed Highlight that did nothing puzzled
        # the AI review (round 9): the colours are named as such, each
        # button says what it does, and Highlight says how to use it.
        tab = self.open()
        panel = self.reader(tab)
        page = panel.surface.page
        self.assertEqual(
            self.js(page, "document.getElementById('themes-label').textContent"),
            "Colours",
        )
        titles = self.js(
            page,
            "[...document.querySelectorAll('.reader-bar button')]"
            ".map(b => [b.textContent, b.title || b.getAttribute('aria-label')])",
        )
        self.assertTrue(all(title for _, title in titles), titles)
        # "Photo" was no name for a colour scheme (power review, r11): it
        # matches Steed's theme, in the New Tab photo's colours.
        self.assertNotIn("Photo", dict(titles))
        self.assertIn("New Tab photo", dict(titles)["Match theme"])
        self.js(page, "document.getElementById('highlight').click(); true")
        self.wait(lambda: not self.js(page, "document.getElementById('hint').hidden"))
        self.assertIn(
            "Select some words",
            self.js(page, "document.getElementById('hint').textContent"),
        )

    def test_the_bar_is_a_size_stepper_colour_swatches_and_choices(self):
        # Design reviews: nine equal pills (A−, A+, four colours, Images,
        # Highlight, Exit reader) grouped into a size stepper, a segmented
        # theme, a pictures toggle; Highlight once words are selected; a
        # typeface and a line length (60-80 characters); Exit a × (and the
        # address bar's reader button).
        tab = self.open()
        panel = self.reader(tab)
        page = panel.surface.page
        groups = self.js(
            page,
            "[...document.querySelectorAll('.reader-bar .group')].map(g =>"
            " [g.getAttribute('role'),"
            " g.getAttribute('aria-label') || g.getAttribute('aria-labelledby'),"
            " g.querySelectorAll('button').length])",
        )
        self.assertEqual(
            groups,
            [
                ["group", "Text size", 2],
                ["radiogroup", "themes-label", 4],
                ["radiogroup", "Typeface", 2],
                ["radiogroup", "Line length", 3],
            ],
        )
        self.assertEqual(
            self.js(page, "document.getElementById('size').textContent"), "19"
        )
        self.assertEqual(
            self.js(page, "document.getElementById('close').textContent.trim()"), ""
        )
        self.assertEqual(
            self.js(
                page, "document.getElementById('images').getAttribute('aria-pressed')"
            ),
            "true",
        )
        reader = "getComputedStyle(document.querySelector('.reader'))"
        serif = self.js(page, f"{reader}.fontFamily")
        self.js(page, "document.querySelector('.fonts [data-font=sans]').click(); true")
        self.wait(lambda: self.window.config.get("reader_font") == "sans")
        self.wait(lambda: self.js(page, f"{reader}.fontFamily") != serif)
        self.assertEqual(
            self.js(
                page,
                "document.querySelector('.fonts [data-font=sans]').getAttribute('aria-checked')",
            ),
            "true",
        )
        # The panel's own layout stays Qt's (the choices have a name of their
        # own, not QWidget.layout).
        from PyQt6.QtWidgets import QVBoxLayout

        self.assertIsInstance(panel.layout(), QVBoxLayout)
        self.assertEqual(panel.type_choices(), ("sans", 68))
        narrow = self.js(page, f"parseFloat({reader}.maxWidth)")
        self.js(
            page, "document.querySelector('.widths [data-width=\"80\"]').click(); true"
        )
        self.wait(lambda: self.window.config.get("reader_width") == 80)
        self.wait(lambda: self.js(page, f"parseFloat({reader}.maxWidth)") > narrow)
        panel.command(
            {
                "context": panel.context,
                "sequence": panel.sequence + 1,
                "action": "width",
                "width": 7,
            }
        )
        self.assertEqual(self.window.config.get("reader_width"), 80)  # Not one of them.
        # Highlight: not there until words in the article are selected.
        highlight = "document.getElementById('highlight').hidden"
        self.assertTrue(self.js(page, highlight))
        self.js(
            page,
            "(() => { const p = document.querySelector('#body p');"
            " const r = document.createRange(); r.setStart(p.firstChild, 0);"
            " r.setEnd(p.firstChild, 5); getSelection().removeAllRanges();"
            " getSelection().addRange(r); return true; })()",
        )
        self.wait(lambda: not self.js(page, highlight))

    def test_a_caption_shows_only_with_its_picture(self):
        # Design reviews: the article opened on an orphan caption ("External
        # anatomy of a horse") whose picture had not come, or was hidden.
        tab = self.open()
        panel = self.reader(tab)
        page = panel.surface.page
        blocks = [
            {"type": "caption", "text": "An orphan caption"},
            {"type": "p", "text": PARAGRAPH},
            {"type": "img", "text": "Horse", "src": "https://example.com/h.png"},
            {"type": "caption", "text": "Anatomy of a horse"},
            {"type": "caption", "text": "Before its picture"},
            {"type": "img", "text": "Foal", "src": "https://example.com/f.png"},
        ]
        dot = (
            "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAA"
            "DUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        )
        show = (
            "(images => { const next = structuredClone(state); next.context = 'c';"
            f" next.article = {{...next.article, blocks: {json.dumps(blocks)}}};"
            " next.images = images; next.show_images = true;"
            " window.steedUI.render(next); return true; })"
        )
        self.js(page, f"{show}({{}})")
        body = "document.getElementById('body')"
        self.assertNotIn("orphan", self.js(page, f"{body}.textContent"))
        self.assertEqual(
            self.js(
                page,
                "[...document.querySelectorAll('#body figure')].map(f =>"
                " [f.hidden, f.querySelector('figcaption')?.textContent || ''])",
            ),
            [[True, "Anatomy of a horse"], [True, "Before its picture"]],
        )
        self.assertNotIn("Anatomy", self.js(page, f"{body}.innerText"))
        # Its picture comes: the caption with it, under it.
        self.js(page, f"{show}({{2: {json.dumps(dot)}}})")
        self.wait(lambda: "Anatomy of a horse" in self.js(page, f"{body}.innerText"))
        self.assertNotIn("Before its picture", self.js(page, f"{body}.innerText"))

    def test_a_link_preview_does_not_come_back_after_reader_view(self):
        # Find's Escape left a link focused; leaving reader view (F9) gave
        # the page its keyboard back, and Wikipedia's link preview, which
        # opens on a focused link, stayed on screen (power review, round 9).
        tab = self.open()
        preview = (
            "(() => { const a = document.createElement('a'); a.id = 'l';"
            " a.href = '/next'; a.textContent = 'Firefox';"
            " const card = document.createElement('div'); card.id = 'card';"
            " card.hidden = true; card.textContent = 'Preview';"
            " a.addEventListener('focus', () => { card.hidden = false; });"
            " a.addEventListener('blur', () => { card.hidden = true; });"
            " document.body.prepend(a, card); a.focus(); return !card.hidden; })()"
        )
        self.window.activateWindow()
        tab.setFocus()
        self.wait(lambda: self.js(tab.page(), "document.hasFocus()"))
        self.assertTrue(self.js(tab.page(), preview))
        self.reader(tab)
        self.window._toggle_reader()
        self.wait(lambda: tab.reader_panel is None)
        self.assertTrue(self.js(tab.page(), "document.getElementById('card').hidden"))
        self.assertNotEqual(
            self.js(tab.page(), "document.activeElement && document.activeElement.id"),
            "l",
        )

    def test_the_exit_button_names_reader_views_shortcut_now(self):
        from browser.menus import shortcuts

        tab = self.open()
        panel = self.reader(tab)

        def label():  # The × at the bar's end, by its name.
            return self.js(panel.surface.page, "document.getElementById('close').title")

        self.assertEqual(label(), "Exit reader (F9)")
        shortcuts.change(self.window, "Reader view", "Ctrl+Alt+R")
        self.wait(lambda: label() == "Exit reader (Ctrl+Alt+R)")
        shortcuts.change(self.window, "Reader view", "")
        self.wait(lambda: label() == "Exit reader")

    def test_the_address_bar_offers_reader_view_on_a_readable_page(self):
        # No Reader View button in the address bar: the reviewer found it
        # only through the palette. It shows on an article, as in Firefox.
        bar = self.window.address_bar
        story = self.open("/story")
        self.wait(lambda: bar.reader_action.isVisible())
        self.assertEqual(bar.reader_action.toolTip(), "Reader view (F9)")
        self.open("/short")
        self.wait(lambda: not bar.reader_action.isVisible())
        self.window._switch_tab(self.window.tabs.index(story))
        self.assertTrue(bar.reader_action.isVisible())
        # Clicking it opens the article, and again leaves it.
        bar.reader_action.trigger()
        self.wait(lambda: story.reader_panel is not None)
        self.assertTrue(bar.reader_open)
        self.assertEqual(bar.reader_action.toolTip(), "Leave reader view (F9)")
        bar.reader_action.trigger()
        self.wait(lambda: story.reader_panel is None)
        self.assertFalse(bar.reader_open)
        self.assertTrue(bar.reader_action.isVisible())
        # Steed's own pages have none.
        self.window._new_tab(url="steed:settings")
        self.wait(lambda: not bar.reader_action.isVisible())

    def test_pages_without_an_article_say_so(self):
        tab = self.open("/short")
        self.window._toggle_reader()
        self.wait(lambda: "no article" in self.window.status_bar.currentMessage())
        self.assertIsNone(tab.reader_panel)
        self.window._new_tab(url="steed:memory")
        self.window._toggle_reader()
        self.assertIn("web pages", self.window.status_bar.currentMessage())

    def read_with(self, engine, path):
        from browser.reading.reader_article import article
        from browser.reading.reader_engines import extract_script

        self.window.config.set("reader_engine", engine)
        tab = self.open(path)
        out = []
        webengine.run_script(
            tab.page(),
            extract_script(self.window.config),
            out.append,
            world=webengine.STEED_WORLD,
        )
        self.wait(lambda: out)
        return article(out[0])

    def test_every_engine_finds_the_story_and_leaves_the_rest(self):
        for engine in ("defuddle", "readability", "steed"):
            with self.subTest(engine=engine):
                found = self.read_with(engine, "/story")
                text = " ".join(b["text"] for b in found["blocks"])
                self.assertIn("This sentence is long enough", text)
                self.assertIn("Second point.", text)
                for absent in ("Sports", "Related:", "A comment that should not"):
                    self.assertNotIn(absent, text)

    def test_an_article_view_that_leaves_out_most_of_a_page_shows_it_all(self):
        for engine in ("defuddle", "readability", "steed"):
            with self.subTest(engine=engine):
                found = self.read_with(engine, "/guide")
                text = " ".join(b["text"] for b in found["blocks"])
                self.assertTrue(found["whole"])
                self.assertIn("the best keyboards don't come cheap", text)
                for n in range(1, 9):
                    self.assertIn(f"The Board {n} is nicely priced", text)
                self.assertNotIn("Section 3", text)  # The menu stays out.
        # An article that is the page stays the article.
        self.assertFalse(self.read_with("defuddle", "/story")["whole"])
        # The reader says why it shows more than an article.
        self.window.config.set("reader_engine", "defuddle")
        panel = self.reader(self.open("/guide"))
        page = panel.surface.page
        self.assertFalse(self.js(page, "document.getElementById('whole').hidden"))
        self.assertIn(
            "left out most of this page", self.js(page, "document.body.innerText")
        )
        self.assertIn(
            "The Board 8 is nicely priced", self.js(page, "document.body.innerText")
        )
        self.window._toggle_reader()
        panel = self.reader(self.open("/story"))
        self.assertTrue(
            self.js(panel.surface.page, "document.getElementById('whole').hidden")
        )

    def test_footnote_markers_never_run_into_the_words(self):
        for engine in ("defuddle", "readability", "steed"):
            with self.subTest(engine=engine):
                found = self.read_with(engine, "/footnotes")
                text = " ".join(b["text"] for b in found["blocks"])
                self.assertIn("smartwatches and consoles. Steed keeps", text)
                self.assertIn("about (~2%).", text)
                for marker in ("consoles.1", "consoles.[1]", "(~2%).2", "[2]", "["):
                    self.assertNotIn(marker, text)
                # Other raised text stays, and the notes are still there.
                self.assertIn("3 m2 and it came 1st.", text)
                self.assertIn("A synthetic note.", text)
                self.assertNotIn("^", text)
                self.assertNotIn("↩", text)

    def test_words_in_quotes_around_a_link_keep_no_stray_spaces(self):
        # Reader showed the codename " Quantum " on Wikipedia's Firefox page.
        for engine in ("defuddle", "readability", "steed"):
            with self.subTest(engine=engine):
                found = self.read_with(engine, "/quoted")
                text = " ".join(b["text"] for b in found["blocks"])
                self.assertIn('codename "Quantum" to promote parallelism', text)
                self.assertIn('said "the team" (0)', text)
                self.assertNotIn('" Quantum "', text)

    def test_inline_text_reads_as_the_page_shows_it(self):
        # Power review, round 12: Reader showed Wikipedia's /vɪm/ as
        # "/ v ɪ m /". Spans and bold letters inside a word stay joined, and
        # words the page spaces stay spaced.
        for engine in ("defuddle", "readability", "steed"):
            with self.subTest(engine=engine):
                found = self.read_with(engine, "/ipa")
                text = " ".join(b["text"] for b in found["blocks"])
                if engine != "readability":  # Readability leaves it out.
                    self.assertIn("Vim (/vɪm/; short for vi improved)", text)
                self.assertIn("short for vi improved)", text)
                self.assertIn("Water is H2O, energy is mc2, and Bram Moolenaar", text)
                for stray in ("/ v ɪ m /", "v i im proved", "H 2 O", "mc 2"):
                    self.assertNotIn(stray, text)

    def test_defuddle_and_readability_read_old_style_essays(self):
        steed = self.read_with("steed", "/essay")
        self.assertIsNone(steed)  # Only the short epigraph: not an article.
        for engine in ("defuddle", "readability"):
            with self.subTest(engine=engine):
                found = self.read_with(engine, "/essay")
                text = " ".join(b["text"] for b in found["blocks"])
                self.assertIn("Essay sentence 59", text)
                self.assertNotIn("Essays", text.split("Essay sentence 0")[0][-20:])

    def test_agents_get_the_article_or_the_whole_page(self):
        from browser.reading.reader_engines import page_text_script

        tab = self.open("/story")

        def text(config):
            out = []
            webengine.run_script(
                tab.page(),
                page_text_script(config),
                out.append,
                world=webengine.STEED_WORLD,
            )
            self.wait(lambda: out)
            return out[0]

        article_text = text({"reader_engine": "defuddle", "agent_page_text": "article"})
        self.assertIn("## A section", article_text)  # Markdown keeps structure.
        self.assertNotIn("Sports", article_text)
        whole = text({"reader_engine": "defuddle", "agent_page_text": "page"})
        self.assertIn("Sports", whole)
        self.assertEqual(text({"reader_engine": "steed"}), whole)
        # No article: the whole page, whatever the choice.
        short = self.open("/short")
        out = []
        webengine.run_script(
            short.page(),
            page_text_script({"reader_engine": "defuddle"}),
            out.append,
            world=webengine.STEED_WORLD,
        )
        self.wait(lambda: out)
        self.assertIn("Hello.", out[0])

    def test_agents_get_markdown_from_one_reading_of_the_page(self):
        # Defuddle read the whole page twice for an agent, once for HTML and
        # again for Markdown, leaving twice the garbage in the page's memory
        # (a Wikipedia tab Steed read held 334 MB: power, round 12).
        from browser.reading.reader_engines import page_text_script

        tab = self.open("/story")

        def steed(script):
            out = []
            webengine.run_script(
                tab.page(), script, out.append, world=webengine.STEED_WORLD
            )
            self.wait(lambda: out)
            return out[0]

        steed(
            "(() => { window.steedClones = 0;"
            " const clone = Node.prototype.cloneNode;"
            " Node.prototype.cloneNode = function (...args) {"
            " if (this.nodeType === Node.DOCUMENT_NODE) window.steedClones++;"
            " return clone.apply(this, args); }; return true; })()"
        )
        config = {"reader_engine": "defuddle", "agent_page_text": "article"}
        self.assertIn("## A section", steed(page_text_script(config)))  # Markdown.
        self.assertEqual(steed("window.steedClones"), 1)


if __name__ == "__main__":
    unittest.main()
