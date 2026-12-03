"""Labels people read are in sentence case, as Steed's pages are (both
design reviews, 2026-12-02): menus, sub-menus, the command palette, dialog
titles, buttons and tooltips. Names keep their capitals (Steed, Codex,
Claude Code, the Chrome Web Store, New Tab the page); the person's own text
(profiles, groups, bookmarks, extensions, commands) is theirs.

Labels are keys too (shortcuts saved by name): one saved under a label's old
Title Case name keeps working, saved again under the new one."""

import ast
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtGui import QKeySequence
from qt_test_support import application, keep_directory

ROOT = Path(__file__).resolve().parent.parent
# Words that keep their capital anywhere in a label: names, and New Tab (the
# page, as Settings names it: "Customize New Tab…").
NAMES = {
    "Steed",
    "Steed's",
    "Codex",
    "Claude",
    "Chrome",
    "ChatGPT",
    "Gemini",
    "Google",
    "Bitwarden",
    "Welcome",
    "I",
    "OAuth",
    "Unsplash",
    "Lorem",
    "Picsum",
    "Moonshine",
    "English",
    "Python",
    # A place in the agent file library, named as the library names it.
    "Trash",
}
# Names of more than one word: products, New Tab the page, and choices a
# message names as they are written ("you chose Always ask").
PHRASES = (
    "Claude Code",
    "Chrome Web Store",
    "New Tab",
    "Always ask",
    "Ask every time",
    "Local image",
)
# Whole labels that are names: Qt's application name (its data folders go
# by it), shown as the window's title before a page has one.
EXEMPT = {"Custom Browser"}
# Calls whose text is a label (menus, titles, buttons, tooltips); for the
# dialogs' helpers, the argument that is the title.
LABEL_CALLS = {
    "QAction": 0,
    "addAction": 0,
    "addMenu": 0,
    "QMenu": 0,
    "setWindowTitle": 0,
    "QPushButton": 0,
    "addButton": 0,
    "QCheckBox": 0,
    "QRadioButton": 0,
    "QGroupBox": 0,
    "setTitle": 0,
    "setText": 0,
    "setToolTip": 0,
    "setStatusTip": 0,
    "setAccessibleName": 0,
    "warning": 1,
    "information": 1,
    "question": 1,
    "critical": 1,
    "getText": 1,
    "getItem": 1,
    "getSaveFileName": 1,
    "getOpenFileName": 1,
    "getExistingDirectory": 1,
}


def title_case_words(text):
    """The words of a label that are capitalised but shouldn't be: after
    the first, not a name or an acronym, not opening a bracket or a new
    phrase (after "·", "→", "▸" or ":")."""
    for phrase in PHRASES:
        text = text.replace(phrase, " ".join("name" for _ in phrase.split()))
    found = []
    words = list(re.finditer(r"[A-Za-z][A-Za-z'’-]*", text))
    for previous, word in zip(words, words[1:], strict=False):
        between = text[previous.end() : word.start()]
        name = word.group()
        if (
            name[0].isupper()
            and name not in NAMES
            and not name.isupper()
            and not any(c.isupper() for c in name[1:])
            and not any(mark in between for mark in '(·→▸:"/+.?')
        ):
            found.append(name)
    return found


def shown_text(node):
    """A string the code shows, as written ("Reload {n} tabs" as "Reload 2
    tabs"), or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) else "2"
            for part in node.values
        )
    return None


def is_label(text):
    """Short text that names something, not a sentence (sentences may
    name a label as it is written)."""
    text = text.strip()
    return (
        bool(text)
        and text not in EXEMPT
        and len(text.split()) <= 8
        and not text.endswith((".", "!"))
        and "\n" not in text
    )


class SentenceCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def window(self):
        from browser.browser_window import BrowserWindow

        window = BrowserWindow()
        self.windows.append(window)
        return window

    def test_every_menu_and_palette_command_is_in_sentence_case(self):
        from ui.command_palette import menu_commands
        from ui.menu_layout import label

        window = self.window()
        wrong = {}
        menus = list(window._layout_menus.values()) + [window.browser_menu]
        seen = set()
        while menus:
            menu = menus.pop()
            if id(menu) in seen:
                continue
            seen.add(id(menu))
            wrong.update(
                {label(menu.menuAction()): title_case_words(label(menu.menuAction()))}
            )
            for action in menu.actions():
                if action.menu() is not None:
                    menus.append(action.menu())
                elif not action.isSeparator():
                    wrong[label(action)] = title_case_words(label(action))
        for _, text, _ in menu_commands(window._layout_menus):
            wrong[text] = title_case_words(text)
        self.assertGreater(len(wrong), 150)  # Every menu was walked.
        self.assertEqual({k: v for k, v in wrong.items() if v}, {})

    def test_dialog_titles_buttons_and_tooltips_are_in_sentence_case(self):
        wrong = []
        sources = [ROOT / "main.py"]
        for folder in ("browser", "ui", "services"):
            sources += sorted((ROOT / folder).rglob("*.py"))
        for path in sources:
            for node in ast.walk(ast.parse(path.read_text())):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", None))
                at = LABEL_CALLS.get(name)
                if at is None or len(node.args) <= at:
                    continue
                for part in ast.walk(node.args[at]):
                    text = shown_text(part)
                    if text is not None and is_label(text) and title_case_words(text):
                        where = f"{path.relative_to(ROOT)}:{part.lineno}"
                        wrong.append(f"{where} {text!r}")
        self.assertEqual(wrong, [])

    def test_steed_pages_headings_buttons_and_choices_are_in_sentence_case(self):
        # Steed's pages were sentence case; a few were not ("Password
        # Checkup", "User Scripts & Styles"). Their pages' names (Settings,
        # Style) and the names of things keep their capitals.
        names = NAMES | {"Settings", "Style"}
        kept = {
            "Brave Search",
            "Bahasa Indonesia",
            "Tiếng Việt",
            "Mona Sans, Steed's own",
            "Explain, Define and Translate answer",  # Ask agent's three.
            "Sites and more in Agent permissions",  # The page's name.
        }
        tags = "h1|h2|h3|h4|button|label|strong|summary|option|th|legend|a"
        wrong = []
        for path in sorted((ROOT / "ui" / "web").glob("*.html")):
            text = path.read_text(encoding="utf-8")
            for found in re.finditer(rf"<({tags})\b[^>]*>([^<]{{2,80}})</\1>", text):
                shown = found.group(2).replace("&amp;", "&")
                if shown in kept:
                    continue
                words = [w for w in title_case_words(shown) if w not in names]
                if words:
                    wrong.append(f"{path.name}: {shown!r}")
        self.assertEqual(wrong, [])

    def test_the_docs_name_menu_items_as_the_menus_write_them(self):
        # docs/ walks people through menus ("Tools → Customize → Keyboard
        # shortcuts…"): each item it names in bold or on a path reads as the
        # menu writes it.
        menu_calls = {"QAction", "addAction", "addMenu", "QMenu"}
        labels = {}
        sources = [ROOT / "main.py"]
        for folder in ("browser", "ui", "services"):
            sources += sorted((ROOT / folder).rglob("*.py"))
        for path in sources:
            for node in ast.walk(ast.parse(path.read_text())):
                name = getattr(getattr(node, "func", None), "attr", None) or getattr(
                    getattr(node, "func", None), "id", None
                )
                if not (isinstance(node, ast.Call) and name in menu_calls):
                    continue
                if node.args and isinstance(node.args[0], ast.Constant):
                    text = str(node.args[0].value).replace("&&", "&")
                    text = text.rstrip("…").strip()
                    if len(text.split()) >= 2:
                        labels[text.casefold()] = text
        self.assertGreater(len(labels), 150)
        wrong = []
        documents = sorted((ROOT / "docs").glob("*.md")) + [ROOT / "README.md"]
        for path in documents:
            flat = " ".join(path.read_text(encoding="utf-8").split())
            named = re.findall(r"\*\*([^*]+)\*\*", flat)
            named += re.findall(r"→ ([^→,.;:()*]+?)(?=[,.;:()*]| →| \(|$)", flat)
            for span in named:
                for part in re.split(r"\s*[→▸›]\s*", span):
                    part = part.strip(" *.,;:()").rstrip("…").strip()
                    known = labels.get(part.casefold())
                    # Lower case is the docs' prose ("your reading list").
                    if known and part != known and title_case_words(part):
                        wrong.append(f"{path.name}: {part!r}, the menu says {known!r}")
        self.assertEqual(sorted(set(wrong)), [])

    def test_shortcuts_saved_under_old_title_case_labels_keep_working(self):
        # A config from before the change: shortcuts saved by the menus'
        # Title Case names, one of them a name renamed before that.
        from browser import shortcuts

        first = self.window()
        first.config.set(
            "shortcuts",
            {
                "Command Palette…": "Ctrl+Alt+P",
                "Agent Sidebar": "Ctrl+Alt+A",
                "Reader View": "",
                "Agent Chat Tab": "Ctrl+Alt+J",  # Agents in a Tab, then.
            },
        )
        window = self.window()
        commands = dict(shortcuts.commands(window))

        def keys(name):
            return [
                k.toString(QKeySequence.SequenceFormat.PortableText)
                for k in commands[name].shortcuts()
            ]

        self.assertEqual(keys("Command palette…"), ["Ctrl+Alt+P"])
        self.assertEqual(keys("Agent sidebar"), ["Ctrl+Alt+A"])
        self.assertEqual(keys("Reader view"), [])
        self.assertEqual(keys("Agents in a tab"), ["Ctrl+Alt+J"])
        # Saved again under the commands' ids (ui/commands.py).
        self.assertEqual(
            window.config.get("shortcuts"),
            {
                "command_palette": "Ctrl+Alt+P",
                "agent_sidebar": "Ctrl+Alt+A",
                "reader_view": "",
                "agents_in_a_tab": "Ctrl+Alt+J",
            },
        )


if __name__ == "__main__":
    unittest.main()
