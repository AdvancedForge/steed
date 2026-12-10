"""Words that mean one thing each: "private window" isn't both an agent's
own window and Steed's incognito and private profile (the walk after round
20: Settings → Agents said "Reading public sites in a private window" under
the Privacy heading "Private windows")."""

import re
import unittest

import repo

from browser import paths
from browser.agents.access import access_levels

ROOT = repo.ROOT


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


if __name__ == "__main__":
    unittest.main()
