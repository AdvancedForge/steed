"""Steed signed in to a local site, quitting and starting again.

Run by test_sign_in.RestartTests as its own process for each start: write
signs in (a "remember me" cookie and one for the visit) and keeps
localStorage and IndexedDB data; read reports what each profile still has,
and what an incognito window sees. Prints one line: RESULT {json}.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, Qt, QTimer
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from browser import webengine  # noqa: E402
from browser.config import Config  # noqa: E402
from browser.webengine import prepare_engine_environment  # noqa: E402
from browser.window.browser_window import BrowserWindow  # noqa: E402


def run(data, phase, site, profiles, restore):
    result = {}
    with patch("pathlib.Path.home", return_value=data):
        Config().set("restore_tabs_on_startup", restore)
        prepare_engine_environment()
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        app = QApplication(["signin-restart"])
        app.setQuitOnLastWindowClosed(False)

        def wait(predicate, seconds=30):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
                if predicate():
                    return True
                time.sleep(0.01)
            raise RuntimeError(f"Timed out in {phase}: {result}")

        def load(window, url, prefix):
            tab = window._new_tab(url=url, return_tab=True)
            wait(lambda: tab.title().startswith(prefix) and not tab.page().isLoading())
            return tab

        def storage(window):
            tab = load(window, site + "/storage", "storage:")
            found = []
            webengine.run_script(
                tab.page(),
                "JSON.stringify(window.kept)",
                found.append,
                world=webengine.PAGE_WORLD,
            )
            wait(lambda: found)
            return json.loads(found[0])

        windows = []
        try:
            for profile in profiles:
                window = BrowserWindow(profile)
                window.show()
                windows.append(window)
                if phase == "write":
                    load(window, f"{site}/callback?user={profile}-user", "rp:")
                    tab = load(window, site + "/storage#write", "storage:")
                    # The site's page stays open, as it would when you quit.
                    window._navigate_tab_to_url(tab, site + "/")
                    wait(lambda tab=tab: tab.title().startswith("rp:"))
                result[profile] = {
                    "page": load(window, site + "/", "rp:").title(),
                    "storage": storage(window),
                }
            if phase == "read":
                incognito = windows[0].open_in_incognito(site + "/")
                windows.append(incognito)
                wait(lambda: incognito.tabs[0].title().startswith("rp:"))
                result["incognito"] = {
                    "page": incognito.tabs[0].title(),
                    "storage": storage(incognito),
                }
        finally:
            # As Steed itself quits: windows (their pages) go before the
            # profiles and the application.
            for window in windows:
                if not sip.isdeleted(window):
                    window.close()
            QTimer.singleShot(500, app.quit)
            app.exec()
            from browser.engine.qt_cleanup import release_leftovers

            release_leftovers(app)
            sip.delete(app)
    print("RESULT", json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--phase", choices=("write", "read"), required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--profiles", default="default")
    parser.add_argument("--restore", choices=("on", "off"), default="on")
    args = parser.parse_args()
    run(
        args.data, args.phase, args.site, args.profiles.split(","), args.restore == "on"
    )
