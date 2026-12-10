"""The checkout's folders for tests, wherever a test file sits under tests/.

    from repo import FIXTURES, ROOT

A test never builds a path from its own __file__, so moving it to a folder of
its own changes nothing.
"""

from pathlib import Path

from browser import paths

ROOT = paths.ROOT
TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
