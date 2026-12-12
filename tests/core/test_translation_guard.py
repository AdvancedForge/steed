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

import repo
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import application, keep_directory

from browser import i18n, paths

ROOT = repo.ROOT
WEB = paths.WEB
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


# Every word a Steed page shows (text, and the attributes read aloud or shown
# on hover), but what is marked translate="no" and a table's cells (its
# rows: your history, bookmarks, keywords…; their headings are checked).
SHOWN_WORDS = """(() => {
  const out = [], skip = n => n.closest(
    'script, style, svg, code, kbd, td, [translate=no], [hidden]');
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const at = n.parentElement;
    if (at && !skip(at) && n.data.trim())
      out.push([at.tagName + (at.id ? '#' + at.id : ''), n.data]);
  }
  for (const at of document.querySelectorAll(
      '[title], [aria-label], [placeholder], [data-words]'))
    for (const name of ['title', 'aria-label', 'placeholder', 'data-words'])
      if (!skip(at) && at.getAttribute(name))
        out.push([at.tagName + '@' + name, at.getAttribute(name)]);
  out.push(['title', document.title]);
  return out;
})()"""
# Keys as Qt names them ("F12 / Ctrl+Shift+I") are not words to mark.
KEYS = re.compile(r"[\s()/]*((Ctrl|Shift|Alt|Meta|F\d+)\b[+\w,;\\]*[\s()/]*)+")


def unmarked(found):
    return [f"{where}: {text.strip()!r}" for where, text in found if not marked(text)]


class TranslationGuardTests(unittest.TestCase):
    maxDiff = None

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
        from browser.window.browser_window import BrowserWindow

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
            "browser/menus/commands.py; other words in tr() (docs/translation.md).",
        )

    def page_and_script(self, name):
        """A Steed page's own words (data-i18n) and its script's (steedT())."""
        page = i18n.translate_html((WEB / f"{name}.html").read_text(encoding="utf-8"))
        # A dialog's title is its own (setWindowTitle, marked where set).
        page = page.replace("{{TITLE}}", "")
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
            self.unwrapped(ROOT / "browser/menus/command_palette.py"),
            [],
            "browser/menus/command_palette.py: shown text not in tr()",
        )

    def unwrapped(self, path, functions=None):
        """Literal text handed straight to Qt as what it shows (a label,
        placeholder, list item or tooltip) in path, or in its functions named:
        anything but a key (entry["name"]) outside tr() and its kin."""
        shown = {
            "QAction": (0,),
            "QListWidgetItem": (0,),
            "QTableWidgetItem": (0,),
            "QLabel": (0,),
            "QPushButton": (0,),
            "QCheckBox": (0,),
            "QRadioButton": (0,),
            "QGroupBox": (0,),
            "QMenu": (0,),
            "addAction": (0,),
            "addMenu": (0,),
            "addItem": (0,),
            "addItems": (0,),
            "addTab": (1,),
            "setText": (0,),
            "setTitle": (0,),
            "setToolTip": (0,),
            "setStatusTip": (0,),
            "setPlaceholderText": (0,),
            "setAccessibleName": (0,),
            "setWindowTitle": (0,),
            "setHorizontalHeaderLabels": (0,),
            "setHeaderLabels": (0,),
            "showMessage": (0,),
            "information": (1, 2),
            "warning": (1, 2),
            "question": (1, 2),
            "critical": (1, 2),
            "getText": (1, 2),
            "placeholder": (1,),
        }
        # What a Qt widget is said to show by keyword, and Steed's own
        # properties a page shows (an empty list's words).
        keywords = {"placeholderText", "toolTip", "windowTitle", "text"}
        properties = {"empty", "empty_title", "empty_action"}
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
                texts = [
                    node.args[index]
                    for index in shown.get(name, ())
                    if index < len(node.args)
                ]
                texts += [k.value for k in node.keywords if k.arg in keywords]
                if (
                    name == "setProperty"
                    and len(node.args) == 2
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value in properties
                ):
                    texts.append(node.args[1])
                for text in texts:
                    for part in self.direct_constants(text):
                        if (
                            isinstance(part.value, str)
                            and re.search(r"[A-Za-z]{2}", part.value)
                            and "://" not in part.value
                        ):
                            found.append(f"{path.name}:{node.lineno}: {part.value!r}")
        return found

    @classmethod
    def direct_constants(cls, node):
        """The literal text an expression shows as it is: its strings, and
        those of its f-strings, joins and choices, but not a key inside
        another call (icon("star"), keys.get("reload")) or a subscript, nor
        anything in tr() and its kin. fill() and with_keys() show their
        first argument."""
        if isinstance(node, ast.Constant):
            yield node
        elif isinstance(node, ast.JoinedStr):
            yield from (v for v in node.values if isinstance(v, ast.Constant))
        elif isinstance(node, ast.BinOp):
            yield from cls.direct_constants(node.left)
            yield from cls.direct_constants(node.right)
        elif isinstance(node, ast.IfExp):
            yield from cls.direct_constants(node.body)
            yield from cls.direct_constants(node.orelse)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                yield from cls.direct_constants(item)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in ("fill", "with_keys") and node.args:
                yield from cls.direct_constants(node.args[0])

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

        from browser.window.browser_window import BrowserWindow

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

    # Files whose every shown word is marked: a new one fails here.
    MARKED_FILES = (
        "browser/bookmarks/import_dialog.py",
        "browser/menus/shortcuts_dialog.py",
        "browser/navigation/search_keywords_dialog.py",
        "browser/surfaces/management_pages.py",
        "browser/bookmarks/bookmarks_dialog.py",
        "browser/downloads/download_dialog.py",
        "browser/navigation/address_bar.py",
    )

    def test_finished_files_hand_qt_only_marked_words(self):
        found = []
        for name in self.MARKED_FILES:
            found += self.unwrapped(ROOT / name)
        self.assertEqual(found, [], "Shown text not in tr() (docs/translation.md)")

    def shown_unmarked(self, surface, names=()):
        """The words a Steed page shows that are not marked (en-XA)."""
        results = []
        surface.page.runJavaScript(SHOWN_WORDS, results.append)
        self.wait(lambda: bool(results))
        return [
            f"{where}: {text.strip()!r}"
            for where, text in results[0]
            if not marked(text)
            and text.strip() not in names
            and not KEYS.fullmatch(text)
            # An address (an example one too) is not a word to translate.
            and "://" not in text
        ]

    def open_dialog(self, window, opener):
        before = list(window._html_dialogs)
        opener()
        self.wait(lambda: len(window._html_dialogs) > len(before))
        host = window._html_dialogs[-1]
        self.wait(lambda: host.surface.ready)
        self.wait(
            lambda: self.js(host, "!document.querySelector('#controls > .loading')")
        )
        return host

    def test_history_bookmarks_and_downloads_are_marked(self):
        # Steed's own pages people open most (Ctrl+H, Ctrl+Shift+O, Ctrl+J)
        # were English in every language: every word they show is marked.
        from browser.window.browser_window import BrowserWindow

        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        for name in ("history", "bookmarks", "downloads"):
            tab = window._new_tab(url="steed:" + name, return_tab=True)
            self.wait(
                lambda t=tab: (
                    getattr(t, "workspace_controller", None) is not None
                    and t.workspace_controller.surface.ready
                )
            )
            host = tab.workspace_controller
            self.wait(
                lambda h=host: self.js(
                    h, "!document.querySelector('#controls > .loading')"
                )
            )
            self.assertEqual(self.shown_unmarked(host.surface), [], name)
            self.assertNotEqual(tab.title(), name)
            self.assertTrue(marked(tab.title()), tab.title())

    def test_the_agent_sidebar_passwords_and_memory_pages_mark_their_html(self):
        # Their own pages' words (not yet their scripts' or what Steed sends
        # them: docs/translation.md says what is left).
        for name in ("agents", "passwords", "memory"):
            page = i18n.translate_html(
                (WEB / f"{name}.html").read_text(encoding="utf-8")
            )
            found = texts(page)
            self.assertGreater(len(found), 10, name)
            self.assertEqual(unmarked(found), [], f"{name}.html: data-i18n")

    def test_the_dialogs_settings_opens_are_marked(self):
        # Import, Keyboard shortcuts and Search keywords stayed English in
        # French (w18 walks): every word they show is marked now, their
        # page's own (dialog.html, dialog.js) too.
        from browser.window.browser_window import BrowserWindow

        self.page_and_script("dialog")
        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        for opener in (
            window._open_import,
            window.edit_shortcuts,
            window._open_search_keywords,
        ):
            host = self.open_dialog(window, opener)
            self.assertEqual(self.shown_unmarked(host.surface), [], opener.__name__)
            host.close()

    def script_prose(self, name):
        """Literal sentences a page's script shows outside steedT()."""
        script = (WEB / f"{name}.js").read_text(encoding="utf-8")
        script = re.sub(r"//[^\n]*", "", script)
        script = i18n.SCRIPT_TEXT.sub("", script)
        return [
            literal
            for literal in re.findall(r"'([^'\\\n]*)'|\"([^\"\\\n]*)\"", script)
            for literal in literal
            if re.search(r"[A-Za-z]{2,}[ :,.?!…][A-Za-z“]", literal)
            and not re.search(r"[#\[\]()=>{}]|^\.|\.[a-z]+$", literal)
        ]

    def test_the_error_page_is_marked(self):
        # A page that couldn't load said "Can't find …", Try again and
        # Details in English whatever the language: its words are marked,
        # and its script (drawn over the engine's page, with no steedT)
        # gets them from Steed, with the page's language and direction.
        import json

        from PyQt6.QtCore import QUrl

        from browser.navigation import error_page

        found = []
        for kind, name, code in (
            ("dns", "net::ERR_NAME_NOT_RESOLVED", 0),
            ("refused", "net::ERR_CONNECTION_REFUSED", 0),
            ("reset", "net::ERR_CONNECTION_RESET", 0),
            ("timeout", "net::ERR_TIMED_OUT", 0),
            ("offline", "net::ERR_INTERNET_DISCONNECTED", 0),
            ("certificate", "net::ERR_CERT_AUTHORITY_INVALID", 0),
            ("redirects", "net::ERR_TOO_MANY_REDIRECTS", 0),
            ("proxy", "net::ERR_PROXY_CONNECTION_FAILED", 0),
            ("blocked", "net::ERR_BLOCKED_BY_CLIENT", 0),
            ("http", "", 503),
            ("other", "net::ERR_FAILED", 0),
        ):
            page = error_page.describe(
                QUrl("https://gogle.com/"), code, name, known=["google.com"], back=True
            )
            self.assertEqual(page["kind"], kind)
            found += [(kind, page["title"]), (kind, page["help"])]
            found += [(kind, label) for _, label in page["actions"]]
        drawn = error_page.script(page, "t", dark=False, css="", effects="full")
        data = json.loads(drawn[drawn.rindex("})(") + 3 : drawn.rindex(")")])
        found += [("words", text) for text in data["words"].values()]
        found.append(("ask", error_page.ask_text(QUrl("https://a.test/"), "ERR_X")))
        self.assertEqual(unmarked(found), [])
        self.assertEqual(data["lang"], i18n.PSEUDO_LONG)
        self.assertEqual(self.script_prose("error"), [], "error.js: shown text")

    def test_every_word_of_new_tab_is_marked(self):
        # New Tab (built in Python, Steed's most seen page) said "Search or
        # enter a web address", Customize and its choices in English in
        # every language: every word is marked now, in each of its looks.
        from browser.window.browser_window import BrowserWindow

        window = BrowserWindow()
        self.windows.append(window)
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        found = []
        for changes in (
            {"hero": "greeting", "background": "photo"},
            {"hero": "clock", "background": "color", "layout": "classic"},
            {"hero": "words", "background": "image", "photo_source": "folder"},
        ):
            state = pages.state(profile)
            state["settings"].update(changes)
            pages._commit(profile, state)
            pages.keep_open.add(profile)
            pages.keep_more.add(profile)
            page = pages.render(profile, "newtab").decode()
            self.assertIn('class="customize kept"', page)
            found += texts(page)
        found += texts(pages.render("search", "newtab").decode())
        self.assertGreater(len(found), 80)
        self.assertEqual(unmarked(found), [], "New Tab: tr_html()/tr_attr()")

    def test_the_toolbar_says_only_marked_words(self):
        # The toolbar's tips and names (Reload, the star, the site button,
        # Downloads, the profile button…) stayed English: every one is
        # marked now, as each button shows it.
        from PyQt6.QtWidgets import QLineEdit, QWidget

        from browser.window.browser_window import BrowserWindow

        window = BrowserWindow()
        window.show()
        self.windows.append(window)
        bar = window.address_bar
        bar.show_zoom(100, 125)
        bar.show_profile("Work", private=False, shown=True)
        found = []
        for widget in [bar, *bar.findChildren(QWidget)]:
            for say in ("toolTip", "accessibleName", "statusTip"):
                found.append((f"{type(widget).__name__}.{say}", getattr(widget, say)()))
            if hasattr(widget, "text") and not isinstance(widget, QLineEdit):
                found.append((f"{type(widget).__name__}.text", widget.text()))
            if isinstance(widget, QLineEdit):
                found.append(("placeholder", widget.placeholderText()))
            for action in widget.actions():
                found += [("action", action.text()), ("action tip", action.toolTip())]
        names = {"Work", "W"}
        self.assertGreater(len([f for f in found if f[1].strip()]), 20)
        self.assertEqual(
            [
                line
                for line in unmarked(found)
                if line.split(": ", 1)[1].strip("'\"") not in names
                and not KEYS.fullmatch(line.split(": ", 1)[1].strip("'\""))
            ],
            [],
        )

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
        # The window's methods: browser_window.py and its parts.
        window = sorted((ROOT / "browser/window").glob("*.py"))
        self.assertEqual(
            [line for path in window for line in self.unwrapped(path, functions)], []
        )
        # Bookmarks and history → Tabs from other devices (sync).
        self.assertEqual(
            self.unwrapped(ROOT / "browser/settings/synced_tabs.py", {"fill_menu"}), []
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
        from browser.window.browser_window import BrowserWindow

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
        from browser.window.browser_window import BrowserWindow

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
        from browser.newtab import start_pages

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
        # Its first two :root blocks are still the light and dark palettes
        # (page_style.palette reads them): a block for the direction put
        # before them left every page without --bg.
        from browser.look.page_style import palette

        self.assertEqual(palette()["bg"], "#f5f7fb")
        self.assertEqual(palette(dark=True)["bg"], "#151b25")

    def test_what_moves_along_the_line_turns_right_to_left(self):
        # Left after round 21: right to left, a progress bar's sweep and
        # Welcome's slides still moved left to right. What moves along the
        # line (a translateX, a sweep's background-position) turns with
        # --inline-sign (-1 right to left); what is the same both ways (a
        # centring) says so.
        along = re.compile(r"translate(?:X|3d)?\(\s*(?!0(?:px|%)?\s*[,)]|none)")
        frames = re.compile(r"@keyframes[^{]*\{(?:[^{}]|\{[^{}]*\})*\}")
        sheets = {
            path.name: path.read_text(encoding="utf-8") for path in WEB.glob("*.css")
        }
        from browser.newtab import start_pages

        for name in dir(start_pages):
            if name.endswith("_CSS") and isinstance(getattr(start_pages, name), str):
                sheets[f"start_pages.{name}"] = getattr(start_pages, name)

        def turns(text):
            return "--inline-sign" in text or "both directions" in text

        found = [
            f"{name}:{number}: {line.strip()[:100]}"
            for name, text in sheets.items()
            for number, line in enumerate(text.splitlines(), 1)
            if along.search(line) and not turns(line)
        ]
        found += [
            f"{name}: {block[:100]}"
            for name, text in sheets.items()
            for block in frames.findall(text)
            if "background-position" in block and not turns(block)
        ]
        self.assertEqual(found, [], "Multiply by var(--inline-sign, 1)")
        self.assertIn(":root[dir=rtl] { --inline-sign: -1; }", sheets["root.css"])

    def test_steeds_pages_and_menus_mirror_right_to_left(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication

        from browser.window.browser_window import BrowserWindow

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
        from browser.menus.commands import id_of
        from browser.surfaces.html_menu import HtmlMenu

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
        from browser.newtab.start_pages import welcome_steps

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
