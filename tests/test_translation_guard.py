"""Text in Steed's translated surfaces is marked for translation (browser/i18n.py,
docs/translation.md): its menus, its command palette, Settings' headings and
Welcome. Each is shown in a made-up language (en-XA) that brackets every
marked text; anything plain wasn't marked, and fails here, by name. And the
translation template (browser/locale/steed.pot) has every marked text."""

import ast
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import application, keep_directory

from browser import i18n

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "ui" / "web"
# What is never translated: Steed's name.
BRANDS = {"Steed"}


def marked(text):
    """Whether a text was shown through the made-up language (its brackets),
    or has nothing to translate."""
    text = text.strip()
    return (
        "[" in text
        or "]" in text
        or text in BRANDS
        or not re.search(r"[A-Za-z]{2}", text)
    )


class Texts(HTMLParser):
    """A page's text and its title, aria-label and placeholder attributes
    (and the words a shortcut is said in: data-format, data-none), each with
    the tags around it. What is marked translate="no" (a brand, a language
    in its own words, an example address) is left out."""

    SKIP = ("script", "style", "svg", "kbd", "code")
    VOID = ("input", "meta", "br", "img", "hr", "link", "source", "wbr")
    SHOWN = ("title", "aria-label", "placeholder", "data-format", "data-none")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found, self.open = [], []

    def kept(self):
        return any(values.get("translate") == "no" for _, values in self.open)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.open.append((tag, values))
        if not self.kept():
            for name in self.SHOWN:
                if values.get(name):
                    self.found.append((self.path() + f"@{name}", values[name]))
        if tag in self.VOID:
            self.open.pop()

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.open.pop()

    def handle_endtag(self, tag):
        while self.open:
            if self.open.pop()[0] == tag:
                break

    def handle_data(self, data):
        if (
            data.strip()
            and not self.kept()
            and not any(tag in self.SKIP for tag, _ in self.open)
        ):
            self.found.append((self.path(), data))

    def path(self):
        return " ".join(
            tag + "".join("." + c for c in (values.get("class") or "").split()[:1])
            for tag, values in self.open
        )


def texts(html):
    parser = Texts()
    parser.feed(html)
    return parser.found


def unmarked(found):
    return [f"{where}: {text.strip()!r}" for where, text in found if not marked(text)]


class TranslationGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        i18n.use(i18n.PSEUDO_LONG)
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        i18n.use(i18n.ENGLISH)
        self.home.stop()

    def test_every_menu_item_is_marked(self):
        from browser.browser_window import BrowserWindow

        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        # The lists that fill as they open, filled now.
        window._fill_closed_windows_menu()
        window._fill_workspaces_menu()
        window._fill_saved_groups_menu()
        window._fill_extensions_menu()
        window._fill_profile_windows_menu()
        window._profile_menu_showing()
        window._fill_synced_tabs_menu()
        found, seen = [], set()

        def walk(menu, path):
            for action in menu.actions():
                if action.isSeparator():
                    continue
                if not action.property("steed_user_text"):
                    found.append((path, action.text()))
                sub = action.menu()
                if sub is not None and id(sub) not in seen:
                    seen.add(id(sub))
                    walk(sub, f"{path} › {action.text()}")

        for name, menu in window._layout_menus.items():
            walk(menu, name)
        walk(window.browser_menu, "☰")
        self.assertGreater(len(found), 150)
        self.assertEqual(
            unmarked(found),
            [],
            "Menu text not marked for translation: a new command goes in "
            "ui/commands.py; other words in tr() (docs/translation.md).",
        )

    def page_and_script(self, name):
        """A Steed page's own words (data-i18n) and its script's (steedT())."""
        page = i18n.translate_html((WEB / f"{name}.html").read_text(encoding="utf-8"))
        self.assertEqual(unmarked(texts(page)), [], f"{name}.html: data-i18n")
        script = (WEB / f"{name}.js").read_text(encoding="utf-8")
        script = re.sub(r"//[^\n]*", "", script)
        script = i18n.SCRIPT_TEXT.sub("", script)
        # Class names and selectors are not shown.
        script = re.sub(
            r"(className\s*=\s*|classList\.\w+\(|querySelector(?:All)?\(|closest\()"
            r"('[^']*'|\"[^\"]*\")",
            "",
            script,
        )
        prose = [
            literal
            for literal in re.findall(r"'([^'\\\n]*)'|\"([^\"\\\n]*)\"", script)
            for literal in literal
            if re.search(r"[A-Za-z]{2,}[ :,.?!…][A-Za-z“]", literal)
            and not re.search(r"[#\[\]()=>{}]|^\.|\.[a-z]+$", literal)
            # A value such as "local:own" is not shown.
            and not re.fullmatch(r"[a-z_]+:[a-z_]+", literal)
        ]
        self.assertEqual(prose, [], f"{name}.js: shown text not in steedT()")

    def test_every_word_of_the_palette_is_marked(self):
        self.page_and_script("palette")
        # The plain (Qt) palette's words, in Python.
        self.assertEqual(
            self.unwrapped(ROOT / "ui" / "command_palette.py"),
            [],
            "ui/command_palette.py: shown text not in tr()",
        )

    def unwrapped(self, path, functions=None):
        """Literal text handed straight to Qt as what it shows (a label,
        placeholder, list item or tooltip) in path, or in its functions named:
        anything but a key (entry["name"]) outside tr() and its kin."""
        shown = {
            "QAction": 0,
            "QListWidgetItem": 0,
            "QLabel": 0,
            "QPushButton": 0,
            "addAction": 0,
            "addMenu": 0,
            "setText": 0,
            "setTitle": 0,
            "setToolTip": 0,
            "setStatusTip": 0,
            "setPlaceholderText": 0,
            "setAccessibleName": 0,
            "placeholder": 1,
        }
        tree = ast.parse(path.read_text(encoding="utf-8"))
        scopes = (
            [
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name in functions
            ]
            if functions
            else [tree]
        )
        found = []
        for scope in scopes:
            for node in ast.walk(scope):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", "")
                if name not in shown or len(node.args) <= shown[name]:
                    continue
                text = node.args[shown[name]]
                keys = {
                    id(sub.slice)
                    for sub in ast.walk(text)
                    if isinstance(sub, ast.Subscript)
                }
                for part in ast.walk(text):
                    if (
                        isinstance(part, ast.Constant)
                        and isinstance(part.value, str)
                        and re.search(r"[A-Za-z]{2}", part.value)
                        and id(part) not in keys
                        and not self.inside_tr(text, part)
                    ):
                        found.append(f"{path.name}:{node.lineno}: {part.value!r}")
        return found

    @staticmethod
    def inside_tr(argument, literal):
        """Whether literal is inside tr() (or its kin) within argument."""
        for node in ast.walk(argument):
            if (
                isinstance(node, ast.Call)
                and (getattr(node.func, "id", None) or getattr(node.func, "attr", None))
                in ("tr", "trn", "tr_html", "tr_attr", "N_")
                and any(literal is sub for sub in ast.walk(node))
            ):
                return True
        return False

    def test_the_page_menu_is_marked_and_finds_its_items_by_what_they_do(self):
        # The page's right-click menu found the engine's items by their
        # English names ("Open link in new window", "Copy", "View page
        # source"): named in another language, the link menu lost Open link
        # in incognito window, and the search and Ask agent their places.
        # Each is found by what it does now, and every word is marked.
        from PyQt6.QtCore import QPoint, Qt, QUrl
        from PyQt6.QtTest import QTest
        from PyQt6.QtWebEngineCore import QWebEnginePage

        from browser.browser_window import BrowserWindow

        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        tab = window._new_tab(url="about:blank", return_tab=True)
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setHtml(
            '<p id=t style="position:absolute;left:20px;top:0;font-size:30px">'
            "Plain words here</p><a href='https://example.com/x' style='position:"
            "absolute;left:20px;top:120px;font-size:30px'>A link</a>",
            QUrl("https://doc.test/"),
        )
        self.wait(lambda: bool(loaded))
        # As a translated engine names its items.
        web = QWebEnginePage.WebAction
        for action, name in (
            (web.Back, "Précédent"),
            (web.Copy, "Copier"),
            (web.OpenLinkInNewWindow, "Ouvrir le lien dans une nouvelle fenêtre"),
            (web.ViewSource, "Afficher le code source"),
        ):
            tab.page().action(action).setText(name)
        target = tab.focusProxy() or tab

        def menu_at(point):
            QTest.mouseClick(
                target,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
                point,
            )
            self.wait(lambda: window._html_menu is not None)
            popup = window._html_menu
            self.wait(lambda: popup.surface.ready and popup.entries)
            items = [a for a in popup.stack[0].actions() if not a.isSeparator()]
            agent = next(a.menu() for a in items if a.text() == i18n.tr("Ask agent"))
            inner = [a for a in agent.actions() if not a.isSeparator()]
            words = [a.text() for a in items + inner] + [
                a.statusTip() for a in items + inner if a.statusTip()
            ]
            texts = [a.text() for a in items]
            popup.close()
            self.wait(lambda: window._html_menu is None)
            return texts, words

        page, words = menu_at(QPoint(600, 400))
        self.assertLess(
            page.index(i18n.tr("Ask agent")), page.index(i18n.tr("View page source"))
        )
        self.assertEqual(page[0], i18n.tr("Back"))
        self.assertEqual(unmarked([("page menu", w) for w in words]), [])
        tab.page().runJavaScript(
            "getSelection().selectAllChildren(document.getElementById('t'))"
        )
        self.wait(lambda: tab.hasSelection())
        selection, words = menu_at(QPoint(60, 46))
        self.assertEqual(selection[0], i18n.tr("Copy"))
        self.assertIn("DuckDuckGo", selection[1])
        self.assertEqual(unmarked([("selection menu", w) for w in words]), [])
        tab.page().runJavaScript("getSelection().removeAllRanges()")
        self.wait(lambda: not tab.hasSelection())
        link, words = menu_at(QPoint(40, 150))
        after = link.index(i18n.tr("Open link in new window")) + 1
        self.assertEqual(link[after], i18n.tr("Open link in incognito window"))
        self.assertEqual(unmarked([("link menu", w) for w in words]), [])

    def test_steeds_menus_own_words_are_marked(self):
        # Steed's HTML menus: their title, Back and "Open in Settings", and
        # the zoom row's tips (the items are the Qt menus', above).
        self.page_and_script("menu")

    def test_the_menus_lists_are_marked_where_they_are_filled(self):
        # Filled after the menus are labelled (commands.assign()), so their
        # own words are in tr() where they are made.
        functions = {
            "_fill_skills_menu",
            "_fill_automations_menu",
            "_fill_commands_menu",
            "_fill_extensions_menu",
            "_fill_closed_windows_menu",
            "_closed_window_label",
            "_fill_workspaces_menu",
            "_fill_saved_groups_menu",
            "_fill_profile_windows_menu",
            "_profile_menu_showing",
            "_update_zoom",
        }
        self.assertEqual(
            self.unwrapped(ROOT / "browser" / "browser_window.py", functions), []
        )
        # Bookmarks and history → Tabs from other devices (sync).
        self.assertEqual(
            self.unwrapped(ROOT / "ui" / "synced_tabs.py", {"fill_menu"}), []
        )

    def test_every_word_of_settings_is_marked(self):
        # Settings in French mixed the languages in one card ("Navigateur par
        # défaut" over "Open links from other apps in Steed.": w18 walks):
        # every word of its page and its script is marked now, not only its
        # headings.
        self.assertGreater(
            len(texts((WEB / "settings.html").read_text(encoding="utf-8"))), 450
        )
        self.page_and_script("settings")

    def test_settings_shows_only_marked_words(self):
        # What Steed sends Settings is marked too: choices, notes, badges,
        # what a profile can't do. Shown in the made-up language, every word
        # on the page is bracketed but names (an agent's, a profile's).
        from browser.browser_window import BrowserWindow

        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        window._open_settings("general")
        dialog = window.settings_dialog
        self.wait(lambda: dialog.surface.ready)
        self.wait(lambda: self.js(dialog, "!!state && !!state.new_chats"))
        found = self.js(
            dialog,
            """(() => {
              const out = [], skip = n => n.closest(
                'script, style, svg, code, kbd, [translate=no]');
              const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
              for (let n; (n = walk.nextNode());) {
                const at = n.parentElement;
                if (at && !skip(at) && n.data.trim())
                  out.push([at.tagName + (at.id ? '#' + at.id : ''), n.data]);
              }
              for (const at of document.querySelectorAll('[title], [aria-label], [placeholder], [data-words]'))
                for (const name of ['title', 'aria-label', 'placeholder', 'data-words'])
                  if (!skip(at) && at.getAttribute(name))
                    out.push([at.tagName + '@' + name, at.getAttribute(name)]);
              return out;
            })()""",
        )
        self.assertGreater(len(found), 500)
        names = {"Global", "Codex", "Claude Code", "YOLO"}
        # Keys as Qt names them ("F12 / Ctrl+Shift+I") are not words to mark.
        keys = re.compile(r"[\s()/]*((Ctrl|Shift|Alt|Meta|F\d+)\b[+\w,;\\]*[\s()/]*)+")
        self.assertEqual(
            [
                f"{where}: {text.strip()!r}"
                for where, text in found
                if not marked(text)
                and text.strip() not in names
                and not keys.fullmatch(text)
            ],
            [],
            "Settings shows words not marked for translation",
        )

    def test_settings_section_names_fit_on_one_line(self):
        # "Confidentialité et sécurité" wrapped to two lines in Settings'
        # section list (w18 walks): the list grows to its longest name, in
        # every language, and keeps its width as the current one turns bold.
        from browser.browser_window import BrowserWindow

        for language in ("fr-CA", i18n.PSEUDO_LONG):
            i18n.use(language)
            window = BrowserWindow()
            window.show()
            self.windows.append(window)
            window._open_settings("general")
            dialog = window.settings_dialog
            dialog.resize(1100, 800)
            self.wait(lambda d=dialog: d.surface.ready)
            found = self.js(
                dialog,
                """(() => {
                  const nav = document.querySelector('.settings-nav'), out = [];
                  const widths = new Set();
                  const buttons = nav.querySelectorAll('button[data-section]');
                  for (const button of buttons) {
                    // Each in turn the current one (bold).
                    for (const other of buttons) other.removeAttribute('aria-current');
                    button.setAttribute('aria-current', 'page');
                    const range = document.createRange();
                    range.selectNodeContents(button);
                    const lines = new Set([...range.getClientRects()].map(
                      rect => Math.round(rect.top)));
                    out.push([button.textContent.trim(), lines.size]);
                    widths.add(Math.round(nav.getBoundingClientRect().width));
                  }
                  return {lines: out, widths: [...widths]};
                })()""",
            )
            if language == "fr-CA":
                self.assertIn(
                    "Confidentialité et sécurité", [n for n, _ in found["lines"]]
                )
            self.assertEqual(
                [name for name, lines in found["lines"] if lines != 1],
                [],
                f"{language}: section names on more than one line",
            )
            self.assertEqual(len(found["widths"]), 1, found["widths"])
            dialog.close()

    def test_steeds_pages_have_no_left_or_right_of_their_own(self):
        # Right to left (Arabic, Hebrew…), Steed's pages mirror: their
        # stylesheets say start and end (margin-inline, inset-inline,
        # text-align: start), never left or right, but where a rule is the
        # same both ways (a centred notice, a tab's two flares), said so.
        physical = re.compile(
            r"(?<![-\w])(margin-left|margin-right|padding-left|padding-right|"
            r"border-left|border-right|left|right)\s*:|text-align\s*:\s*(left|right)|"
            r"float\s*:\s*(left|right)|border-(top|bottom)-(left|right)-radius"
        )
        sheets = {
            path.name: path.read_text(encoding="utf-8") for path in WEB.glob("*.css")
        }
        from services import start_pages

        for name in dir(start_pages):
            if name.endswith("_CSS") and isinstance(getattr(start_pages, name), str):
                sheets[f"start_pages.{name}"] = getattr(start_pages, name)
        found = [
            f"{name}:{number}: {line.strip()[:100]}"
            for name, text in sheets.items()
            for number, line in enumerate(text.splitlines(), 1)
            if physical.search(line) and "both directions" not in line
        ]
        self.assertGreater(len(sheets), 20)
        self.assertEqual(
            found, [], "Use margin-inline, inset-inline, text-align: start"
        )

    def test_steeds_pages_and_menus_mirror_right_to_left(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication

        from browser.browser_window import BrowserWindow

        i18n.use(i18n.PSEUDO_RTL)
        QApplication.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.addCleanup(QApplication.setLayoutDirection, Qt.LayoutDirection.LeftToRight)
        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        window._open_settings("general")
        dialog = window.settings_dialog
        dialog.resize(1100, 800)
        self.wait(lambda: dialog.surface.ready)
        found = self.js(
            dialog,
            """(() => {
              const box = s => document.querySelector(s).getBoundingClientRect();
              const current = document.querySelector('.settings-nav [aria-current=page]');
              const bar = getComputedStyle(current, '::before');
              return {dir: document.documentElement.dir,
                      nav: box('.settings-nav').left, content: box('.settings-content').left,
                      bar: [bar.left, bar.right],
                      align: getComputedStyle(current).textAlign};
            })()""",
        )
        # The section list on the right, its current one's bar on its right.
        self.assertEqual(found["dir"], "rtl")
        self.assertGreater(found["nav"], found["content"])
        self.assertEqual(found["bar"][1], "0px", found)
        self.assertEqual(found["align"], "start")
        dialog.close()
        # The ☰ menu: each row's label at the right, its shortcut at the
        # left; a sub-menu opens on the left.
        from ui.commands import id_of
        from ui.html_menu import HtmlMenu

        menu = window._layout_menus["tabs"]
        popup = HtmlMenu(menu, window, window.mapToGlobal(window.rect().center()))
        self.addCleanup(popup.close)
        popup.show()
        self.wait(lambda: popup.surface.ready and popup.entries)
        rows = self.js(
            popup,
            """[...document.querySelectorAll('nav button')].filter(b =>
                 b.querySelector('.shortcut') && b.querySelector('.shortcut').textContent)
               .map(b => [b.querySelector('.label').getBoundingClientRect().left,
                          b.querySelector('.shortcut').getBoundingClientRect().left])""",
        )
        self.assertTrue(rows)
        self.assertEqual([r for r in rows if r[0] < r[1]], [])
        sub = next(
            a.menu()
            for a in menu.actions()
            if a.menu() is not None and id_of(a) != "zoom"
        )
        popup._open_child(sub, popup.y() + 10)
        self.wait(lambda: popup.child is not None and popup.child.isVisible())
        self.assertLess(popup.child.x(), popup.x())
        # New Tab (built in Python) is right to left too.
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        shown = []
        tab.loadFinished.connect(shown.append)
        self.wait(lambda: bool(shown))
        found = []
        tab.page().runJavaScript(
            "[document.documentElement.dir, document.documentElement.lang]",
            found.append,
        )
        self.wait(lambda: bool(found))
        self.assertEqual(found[0], ["rtl", i18n.PSEUDO_RTL])

    def wait(self, predicate, timeout=20):
        import time

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def js(self, dialog, code):
        results = []
        dialog.surface.page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def test_every_word_of_welcome_is_marked(self):
        from services.start_pages import welcome_steps

        for agents in (True, False):
            page = welcome_steps(
                "photo",
                True,
                ready=("Codex", "Claude Code"),
                given={"ai": "daily", "weight": "light", "notify": "off"},
                agents=agents,
                look="",
            )
            found = texts(page)
            self.assertGreater(len(found), 90)
            self.assertEqual(unmarked(found), [], "Welcome: tr_html()/tr()")

    def test_the_template_has_every_marked_text(self):
        from browser import i18n_extract

        with patch("builtins.print"):
            stale = i18n_extract.main(["--check"])
        self.assertEqual(
            stale,
            0,
            "browser/locale/steed.pot is out of date: run "
            ".venv/bin/python -m browser.i18n_extract --update",
        )


if __name__ == "__main__":
    unittest.main()
