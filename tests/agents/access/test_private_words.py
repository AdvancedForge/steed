"""Words that mean one thing each: "private window" isn't both an agent's
own window and Steed's incognito and private profile (the walk after round
20: Settings → Agents said "Reading public sites in a private window" under
the Privacy heading "Private windows"; round 21 left the agent sidebar's own
notes, approvals, steps and pill still saying it)."""

import ast
import re
import unittest

import repo

from browser import paths
from browser.agents.access import access_levels

ROOT = repo.ROOT


def strings(path):
    """A module's string constants, its docstrings left out."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node,
            (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


class PrivateWordsTests(unittest.TestCase):
    def test_settings_name_incognito_and_agents_windows_apart(self):
        for name, about in access_levels.MODES.values():
            self.assertNotIn("private window", about.lower(), name)
        tour = (ROOT / "browser/newtab/start_pages.py").read_text(encoding="utf-8")
        self.assertNotIn("websites in a private", tour)
        page = (paths.WEB / "settings.html").read_text(encoding="utf-8")
        headings = re.findall(r'<h3 class="directory-group"[^>]*>([^<]+)</h3>', page)
        self.assertIn("Incognito and the private profile", headings)
        self.assertNotIn("Private windows", headings)

    def test_texts_point_to_the_privacy_headings_settings_has(self):
        # Round 20 renamed Settings → Privacy & security's "Private windows"
        # to "Incognito and the private profile", and the private profile's
        # "nothing can be installed here" still sent people to the old one.
        # Whatever Steed says that points there names a heading it has.
        page = (paths.WEB / "settings.html").read_text(encoding="utf-8")
        privacy = re.search(
            r'<section data-panel="privacy".*?</section>', page, re.DOTALL
        ).group(0)
        headings = set(
            re.findall(r'<h3 class="directory-group"[^>]*>([^<]+)</h3>', privacy)
        )
        place = re.compile(
            r"Settings → Privacy (?:&|&amp;) security → ([^().\n→]+?)\s*(?:[).→]|$)"
        )
        texts = [
            (path, text)
            for path in [
                *sorted((ROOT / "browser").rglob("*.py")),
                ROOT / "agent_mcp.py",
            ]
            for text in strings(path)
        ] + [
            (path, path.read_text(encoding="utf-8"))
            for path in sorted(paths.WEB.glob("*.*"))
            if path.suffix in (".html", ".js")
        ]
        named = [
            (path.relative_to(ROOT).as_posix(), heading)
            for path, text in texts
            for heading in place.findall(text)
        ]
        # The private profile's note at least.
        self.assertIn("browser/extensions/extensions.py", dict(named))
        self.assertEqual([n for n in named if n[1] not in headings], [])

    def test_agents_texts_call_its_window_its_own(self):
        # What Steed shows or tells about an agent's own window (the sidebar's
        # notes, approvals, steps, the pill over its page, Settings and
        # steed:config, and what agents are told, which they repeat to you)
        # names it as Settings does: its own window, not a private one.
        files = [
            *sorted((ROOT / "browser/agents").rglob("*.py")),
            *sorted((ROOT / "browser/window").glob("agent_*_part.py")),
            ROOT / "browser/settings/config_settings.py",
            ROOT / "agent_mcp.py",
        ]
        said = re.compile(r"private (window|page|task session)", re.IGNORECASE)
        found = [
            (path.relative_to(ROOT).as_posix(), text)
            for path in files
            for text in strings(path)
            if said.search(text)
        ]
        self.assertEqual(found, [])
        page = (paths.WEB / "settings.html").read_text(encoding="utf-8")
        card = re.search(r'<div id="new-chats".*?</div>', page, re.DOTALL)
        self.assertNotIn("private window", card.group(0).lower())


if __name__ == "__main__":
    unittest.main()
