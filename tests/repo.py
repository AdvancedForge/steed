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


def python_files():
    """Every .py file in Steed's packages (paths.PACKAGES), in their order.

    A package folder with none fails: a test that reads every module would
    otherwise pass by reading nothing once that folder is moved away."""
    found = []
    for folder in paths.PACKAGES:
        files = sorted((ROOT / folder).rglob("*.py"))
        if not files:
            raise AssertionError(
                f"{folder}/ holds no Python files: update paths.PACKAGES"
            )
        found += files
    return found


def module_name(path):
    """browser/x/y.py -> browser.x.y; a package's __init__.py -> the package."""
    parts = Path(path).resolve().relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
