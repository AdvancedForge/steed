"""One QApplication per test process; join engine cleanup before removing data."""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtWidgets import QApplication

from browser.webengine import prepare_engine_environment

_application = None
_directories = []

# How long tests wait for asynchronous engine work. Waits return as soon as
# their condition holds, so this only bounds failures; it is generous because
# a heavily loaded machine can take many seconds to start renderers and
# helper processes. STEED_TEST_WAIT overrides it (seconds).
WAIT_SECONDS = float(os.environ.get("STEED_TEST_WAIT", "30"))


# One-time tips stay out of the way of tests (test_tips turns them on).
os.environ.setdefault("STEED_NO_TIPS", "1")
# Nor do desktop notifications reach your desktop while tests run; tests of
# them replace DesktopNotifier.notify and see every call.
os.environ.setdefault("STEED_NO_DESKTOP_NOTIFICATIONS", "1")
# Nor add a timer to your system for watches (test_background_watches uses
# a stand-in systemctl and its own folder).
os.environ.setdefault("STEED_NO_BACKGROUND_WATCHES", "1")
# Nor ask a real Codex for its models (test_agent_models uses a stand-in).
os.environ.setdefault("STEED_NO_MODEL_LISTING", "1")
# Nor read your own Codex settings (its default model): an empty Codex home.
os.environ["CODEX_HOME"] = tempfile.mkdtemp(prefix="steed-test-codex-")
atexit.register(shutil.rmtree, os.environ["CODEX_HOME"], True)
# Nor reach your desktop's session bus: the password vault keeps its key in
# the desktop's keyring, so tests would read and write your real keyring, and
# a locked one stops a test at an unlock prompt on your screen.
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent/steed-test-bus"
# Nor reach your printers: no test puts anything on paper. CUPS's clients
# (Qt's print dialog, lp) ask this server, which isn't there; tests of
# printing hand the page to a stand-in print command.
os.environ["CUPS_SERVER"] = "/nonexistent/steed-test-cups.sock"
# Silent: tests play tones and videos, and an offscreen page still plays
# through the speakers of whoever runs them.
_flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
if "--mute-audio" not in _flags.split():
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{_flags} --mute-audio".strip()


def application():
    global _application
    if _application is None:
        prepare_engine_environment()
        # Tests never fetch real New Tab photos: a closed local port fails at
        # once (tests of the photos point these at their own server).
        import browser.newtab.newtab_photo as photos

        photos.LIST_URL = "http://127.0.0.1:9/list?page={page}"
        photos.IMAGE_URL = "http://127.0.0.1:9/id/{id}.jpg"
        photos.COMMONS_URL = "http://127.0.0.1:9/commons?{letter}"
        # Nor dangerous-site lists; and a program download is kept without
        # asking (test_safety asks).
        import browser.privacy.safe_browsing as safety
        from browser.downloads import download_manager

        safety.BASE = "http://127.0.0.1:9/"
        safety.LISTS = {kind: safety.BASE + kind for kind in safety.LISTS}
        download_manager.confirm_program = lambda name, parent: True
        # Nor uBlock Origin's lists (tests of them serve their own).
        from browser.privacy import ad_blocker

        ad_blocker.UBLOCK = tuple(
            f"http://127.0.0.1:9/ublock-{n}.txt" for n in range(len(ad_blocker.UBLOCK))
        )
        # Downloads saved without asking go to a folder of the test run, never
        # the person's own Downloads.
        _downloads = Path(tempfile.mkdtemp(prefix="steed-test-downloads-"))
        _directories.append(_TemporaryFolder(_downloads))
        download_manager.download_folder = lambda: _downloads
        # Nor ask GitHub or PyPI about updates.
        import browser.engine.updates as updates

        updates.PYPI = "http://127.0.0.1:9/{name}"
        # Which coding agents are installed here never decides a test (and
        # tests never start the person's own Claude Code or Codex).
        import browser.agents.providers.agent_once as agent_once

        agent_once.installed_agents = lambda: []
        updates.PROJECT = Path("/nonexistent-steed-checkout")
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        _application = QApplication.instance() or QApplication(["steed-tests"])
        from browser.look.lumen import apply_ui_font

        apply_ui_font(_application)
        _application.setQuitOnLastWindowClosed(False)
        _report_callback_errors()
    return _application


CALLBACK_ERRORS = []


def _report_callback_errors():
    """An error in Python code Qt calls (an event filter, a slot) is printed
    and the run continues, as in Steed; at the end the run fails and lists
    them, so no such error passes unnoticed."""
    import atexit
    import os
    import sys
    import traceback

    def hook(kind, value, trace):
        text = "".join(traceback.format_exception(kind, value, trace))
        CALLBACK_ERRORS.append(text)
        sys.stderr.write(text)

    def verdict():
        if CALLBACK_ERRORS:
            sys.stderr.write(
                f"\n{len(CALLBACK_ERRORS)} error(s) in Qt callbacks during the "
                "tests; the first:\n" + CALLBACK_ERRORS[0]
            )
            sys.stderr.flush()
            os._exit(1)

    sys.excepthook = hook
    atexit.register(verdict)


class _TemporaryFolder:
    """A folder made with mkdtemp, removed with the others at exit."""

    def __init__(self, path):
        self.path = path

    def cleanup(self):
        import shutil

        shutil.rmtree(self.path, ignore_errors=True)


def keep_directory(directory):
    """Engine storage may still be flushing after pages/profiles are
    destroyed: the folder goes at exit, once the application and its engine
    are gone (shutdown). A TemporaryDirectory's own clean-up is detached for
    that: Python's exit hook for it is registered with the first
    TemporaryDirectory, after shutdown's, so it ran first (exit hooks run
    last-registered first), while Qt WebEngine could still write a profile's
    storage there; "Directory not empty" then failed the run (December 2026,
    test_settings_proposals and test_cookie_banners, on main too)."""
    finalizer = getattr(directory, "_finalizer", None)
    if finalizer is not None:
        finalizer.detach()
    _directories.append(directory)


@atexit.register
def shutdown():
    global _application
    if _application is not None and not sip.isdeleted(_application):
        from browser.engine.qt_cleanup import release_leftovers

        release_leftovers(_application)
        sip.delete(_application)
    _application = None
    import shutil

    for directory in _directories:
        path = getattr(directory, "path", None) or directory.name
        shutil.rmtree(path, ignore_errors=True)
    _directories.clear()
