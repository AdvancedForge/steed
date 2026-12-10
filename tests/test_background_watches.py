"""Keep checking while Steed is closed: Steed asks first, adds a systemd
user timer (a stand-in systemctl here, and a folder of the test's own) that
runs steed --check-watches, and turning it off removes it cleanly; your own
scheduler gets the command instead."""

import json
import os
import shlex
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import repo
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import application, keep_directory

from browser.config import DATA_ENV, Config
from browser.watches import background_watches as background

FAKE = repo.FIXTURES / "fake_systemctl.py"


class Stand:
    """A folder of the test's own for units, data and systemctl's calls."""

    def start(self, test, engine=False):
        folder = tempfile.TemporaryDirectory()
        if engine:  # Removed once the engine is done with it.
            keep_directory(folder)
        else:
            test.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.log = self.root / "systemctl.log"
        environment = {
            "XDG_CONFIG_HOME": str(self.root / "config"),
            background.SYSTEMCTL_ENV: shlex.join([sys.executable, str(FAKE)]),
            "FAKE_SYSTEMCTL_LOG": str(self.log),
            DATA_ENV: str(self.root / "steed"),
        }
        patcher = patch.dict(os.environ, environment)
        patcher.start()
        test.addCleanup(patcher.stop)
        os.environ.pop(background.OFF_ENV, None)
        os.environ.pop("FAKE_SYSTEMCTL_FAIL", None)
        self.units = self.root / "config" / "systemd" / "user"
        return self

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]


class TimerTests(unittest.TestCase):
    def setUp(self):
        self.stand = Stand().start(self)
        self.config = Config()
        self.name = background.unit(self.config.config_dir)

    def test_keep_checking_adds_a_timer_and_turning_it_off_removes_it(self):
        background.choose(self.config, "timer")
        service = (self.stand.units / f"{self.name}.service").read_text()
        timer = (self.stand.units / f"{self.name}.timer").read_text()
        steed = str(background.project() / "steed")
        self.assertIn(f'ExecStart="{steed}" "--check-watches" "--data-dir"', service)
        self.assertIn(str(self.config.config_dir), service)
        self.assertIn("Type=oneshot", service)
        # The check finds the agents Steed finds.
        self.assertIn(f'Environment="PATH={os.environ["PATH"]}"', service)
        self.assertIn("OnCalendar=*:0/15", timer)
        self.assertIn("Persistent=true", timer)
        self.assertEqual(
            self.stand.calls(),
            [
                ["--user", "daemon-reload"],
                ["--user", "enable", "--now", f"{self.name}.timer"],
            ],
        )
        self.assertEqual(background.mode(self.config), "timer")
        self.assertTrue(self.config.get(background.ASKED))
        background.choose(self.config, "off")
        self.assertEqual(list(self.stand.units.iterdir()), [])
        calls = self.stand.calls()[2:]
        self.assertEqual(calls[0], ["--user", "disable", "--now", f"{self.name}.timer"])
        self.assertIn(["--user", "stop", f"{self.name}.service"], calls)
        self.assertIn(["--user", "daemon-reload"], calls)
        self.assertEqual(background.mode(self.config), "off")

    def test_a_timer_that_cant_be_added_leaves_nothing_behind(self):
        os.environ["FAKE_SYSTEMCTL_FAIL"] = "enable"
        with self.assertRaises(OSError) as raised:
            background.choose(self.config, "timer")
        self.assertIn("masked", str(raised.exception))
        self.assertEqual(background.mode(self.config), "off")
        self.assertEqual(list(self.stand.units.iterdir()), [])

    def test_your_own_scheduler_adds_nothing_and_gets_the_command(self):
        background.choose(self.config, "own")
        self.assertEqual(self.stand.calls(), [])
        self.assertFalse(self.stand.units.exists())
        line = background.command_line(self.config.config_dir)
        self.assertEqual(
            shlex.split(line),
            [
                str(background.project() / "steed"),
                "--check-watches",
                "--data-dir",
                str(self.config.config_dir),
            ],
        )

    def test_without_systemd_it_says_so_and_adds_nothing(self):
        with patch.dict(os.environ, {background.OFF_ENV: "1"}):
            self.assertTrue(background.available())
            with self.assertRaises(OSError):
                background.choose(self.config, "timer")
        self.assertEqual(self.stand.calls(), [])
        self.assertEqual(background.mode(self.config), "off")

    def test_each_data_folder_has_its_own_timer_and_a_moved_checkout_follows(self):
        usual = Path.home() / ".custom_browser"
        self.assertEqual(background.unit(usual), "steed-watches")
        self.assertNotEqual(self.name, "steed-watches")
        self.assertEqual(background.command(usual)[1:], ["--check-watches"])
        background.choose(self.config, "timer")
        moved = self.stand.root / "Steed moved"
        with patch.object(background, "project", return_value=moved):
            background.refresh(self.config)
        service = (self.stand.units / f"{self.name}.service").read_text()
        self.assertIn(f'ExecStart="{moved}/steed"', service)
        self.assertEqual(self.stand.calls()[-1], ["--user", "daemon-reload"])

    def test_odd_folder_names_stay_one_argument(self):
        self.assertEqual(
            background._quoted('a "b" 100% $HOME'), '"a \\"b\\" 100%% $$HOME"'
        )
        with self.assertRaises(ValueError):
            background._quoted("a\nb")
        self.assertEqual(
            background._environment("PATH", '/a b/%x:"$y'),
            'Environment="PATH=/a b/%%x:\\"$y"\n',
        )


class WatchesPageTests(unittest.TestCase):
    """Asked after the first watch; the Watches page's own row."""

    def setUp(self):
        self.app = application()
        self.stand = Stand().start(self, engine=True)
        self.home = patch("pathlib.Path.home", return_value=self.stand.root)
        self.home.start()
        self.addCleanup(self.home.stop)
        from browser.window.browser_window import BrowserWindow

        self.window = BrowserWindow()
        self.window.show()
        self.config = self.window.config
        self.service = self.window.profile_manager.registry.watches

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def settle(self, seconds=0.3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_steed_asks_once_after_the_first_watch_and_keep_checking_adds_it(self):
        from browser.watches import keep_checking

        asked = []
        with patch.object(
            keep_checking, "ask", side_effect=lambda w, c: asked.append(w)
        ):
            self.settle()  # The window's watch alerts are set up.
            self.service.add("https://shop.example/", "global", "Shop")
            self.settle()
            self.service.add("https://blog.example/", "global", "Blog")
            self.settle()
        self.assertEqual(asked, [self.window])
        self.assertEqual(self.stand.calls(), [])  # Asking adds nothing.
        self.assertEqual(background.mode(self.config), "off")

        from browser.surfaces.prompts import MessageBox

        said = []

        def keep(box):
            said.append(box.informativeText())
            next(b for b in box.buttons() if b.text() == "Keep checking").click()
            return 0

        with patch.object(MessageBox, "exec", keep):
            self.assertTrue(keep_checking.ask(self.window, self.config))
        self.assertIn("plan's usage or tokens", said[0])
        self.assertIn("removes the timer", said[0])
        self.assertEqual(background.mode(self.config), "timer")
        self.assertTrue(background.installed(self.config.config_dir))

    def test_the_watches_page_turns_it_on_and_off_and_shows_your_command(self):
        from browser.surfaces.management_pages import controller

        page = controller(self.window, "watches")
        self.addCleanup(page.deleteLater)
        row = page.keep_checking
        self.assertIn("plan's usage or tokens", row.note.text())
        self.assertFalse(row.command.isVisibleTo(page))
        row.choice.setCurrentIndex(row.choice.findData("timer"))
        self.assertTrue(background.installed(self.config.config_dir))
        self.assertEqual(background.mode(self.config), "timer")
        self.assertIn("removes it", row.note.text())
        row.choice.setCurrentIndex(row.choice.findData("own"))
        self.assertFalse(background.installed(self.config.config_dir))
        self.assertTrue(row.command.isVisibleTo(page))
        self.assertIn("--check-watches", row.command.text())
        row.choice.setCurrentIndex(row.choice.findData("off"))
        self.assertEqual(background.mode(self.config), "off")
        # A timer that can't be added says why and changes nothing.
        os.environ["FAKE_SYSTEMCTL_FAIL"] = "enable"
        row.choice.setCurrentIndex(row.choice.findData("timer"))
        self.assertIn("Couldn't add the timer", row.status.text())
        self.assertEqual(row.choice.currentData(), "off")
        self.assertFalse(background.installed(self.config.config_dir))


if __name__ == "__main__":
    unittest.main()
