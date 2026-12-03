"""Tests stay silent: whoever runs them shouldn't hear tones and videos."""

import os
import shlex
import unittest

import qt_test_support  # noqa: F401  (sets up the test environment)


class QuietTests(unittest.TestCase):
    def test_the_engine_is_muted_for_every_test(self):
        flags = shlex.split(os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""))
        self.assertIn("--mute-audio", flags)


if __name__ == "__main__":
    unittest.main()
