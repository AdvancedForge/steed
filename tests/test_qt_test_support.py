"""The test harness (qt_test_support): a test's kept folder outlives Qt
WebEngine, so the engine writing late to a profile there never fails a run."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# A test process in brief: the application, then a test's folder kept with
# keep_directory, as every window test does. At exit it says whether the
# folder was still there when the harness let go of the engine.
CHILD = """
import os, sys, tempfile
from pathlib import Path
sys.path[:0] = [{tests!r}, {root!r}]
import qt_test_support
from browser import qt_cleanup

qt_test_support.application()
kept = tempfile.TemporaryDirectory()
qt_test_support.keep_directory(kept)
(Path(kept.name) / "storage").mkdir()
before = qt_cleanup.release_leftovers

def engine_going(app):
    print("kept while the engine ran:", os.path.isdir(kept.name), flush=True)
    before(app)

qt_cleanup.release_leftovers = engine_going
print("folder:", kept.name, flush=True)
"""


class KeptFolderTests(unittest.TestCase):
    def test_a_kept_folder_goes_only_once_the_engine_is_gone(self):
        # Python's own clean-up of a TemporaryDirectory ran at exit before
        # the harness's (it registers its exit hook with the first one, after
        # the harness's): the folder went while the engine could still write
        # there, and a late write failed the run with "Directory not empty".
        with tempfile.TemporaryDirectory() as scratch:
            script = Path(scratch) / "child.py"
            script.write_text(
                CHILD.format(tests=str(ROOT / "tests"), root=str(ROOT)),
                encoding="utf-8",
            )
            env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
            done = subprocess.run(
                [sys.executable, str(script)],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("kept while the engine ran: True", done.stdout, done.stderr)
        folder = next(
            line.split(": ", 1)[1]
            for line in done.stdout.splitlines()
            if line.startswith("folder: ")
        )
        self.assertFalse(Path(folder).exists())


if __name__ == "__main__":
    unittest.main()
