"""Telling you what a check while Steed is closed found
(browser.watches.watch_check): a desktop notification for each watch, which opens
Steed at that watch's page when you click it.

A notification service tells the program that showed a notification about a
click, and only while that program runs. The check itself quits as soon as
it has looked (its web engine is heavy), so it hands what it found to this
small program (Qt's D-Bus only, no web engine): it shows each notification
and waits for a click, until each is clicked or closed, or for at most
CLICK_WAIT_SECONDS, then quits. A click starts Steed with the page's address
(a Steed already open opens it in a tab). Where the notification service
can't report clicks (no "actions" capability), the text says what to do in
Steed instead, as before, and it quits at once.

Started by the systemd timer's check, it runs in a scope of its own
(systemd-run --scope): the timer's service ends when the check quits, and
would take everything it started with it.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

MODULE = "browser.watches.watch_notice"
# How long it waits for a click. Most desktops keep a notification in their
# list once it leaves the screen; after this, clicking it opens nothing.
CLICK_WAIT_SECONDS = 30 * 60
# Notifications from one check at most (the rest wait for Steed).
MOST = 20
# Another command to open a watch's page with (a command line; the address
# is added at its end): one of yours, or a test's.
OPEN_ENV = "STEED_WATCH_OPEN"
KINDS = ("news", "needs_me")


def notice(kind, title, url, found="", then="", then_mode="ask"):
    """What a check hands over for one notification."""
    return {
        "kind": kind,
        "title": str(title)[:200],
        "url": str(url),
        "found": str(found)[:2000],
        "then": str(then)[:500],
        "then_mode": "now" if then_mode == "now" else "ask",
    }


def _clean(item):
    if not isinstance(item, dict) or item.get("kind") not in KINDS:
        return None
    fields = ("title", "url", "found", "then", "then_mode")
    if not all(isinstance(item.get(name, ""), str) for name in fields):
        return None
    url = item.get("url", "")
    if not url.lower().startswith(("https://", "http://")):
        return None
    return notice(
        item["kind"],
        item.get("title", ""),
        url,
        item.get("found", ""),
        item.get("then", ""),
        item.get("then_mode", "ask"),
    )


def words(item, clickable):
    """(summary, body) of a notification: what to click, or, where clicks
    don't reach Steed, what to do in Steed."""
    from browser.i18n import fill, tr

    title = item["title"]
    if item["kind"] == "needs_me":
        summary = fill(tr("Sign in again to keep watching {title}"), title=title)
        if clickable:
            body = tr(
                "The page now asks you to sign in. Click to open it in Steed and "
                "sign in; watching picks up where it left off."
            )
        else:
            body = tr(
                "The page now asks you to sign in. Open it in Steed and sign in; "
                "watching picks up where it left off."
            )
        return summary, body
    found, then = item["found"], item["then"]
    if then and item["then_mode"] == "now":
        if clickable:
            text = tr(
                "{found} Click to open it in Steed, where your agent starts on: {then}"
            )
        else:
            text = tr("{found} Your agent starts on it when you open Steed: {then}")
    elif then:
        if clickable:
            text = tr(
                "{found} Click to open it in Steed, which then offers to have your "
                "agent start on: {then}"
            )
        else:
            text = tr("{found} Open Steed to have your agent start on: {then}")
    elif clickable:
        text = tr("{found} Click to open the page in Steed.")
    else:
        text = "{found}"
    return title, fill(text, found=found, then=then)


def open_command(config_dir, url):
    """Steed (on this data folder) opening url; or your own command's."""
    chosen = os.environ.get(OPEN_ENV, "").strip()
    if chosen:
        return [*shlex.split(chosen), url]
    from browser.watches.background_watches import _usual, project

    found = [str(project() / "steed")]
    if not _usual(config_dir):
        found += ["--data-dir", str(Path(config_dir).resolve())]
    return [*found, url]


def open_page(config_dir, url):
    """Start Steed with the watch's page, on its own (it outlives this)."""
    try:
        subprocess.Popen(
            open_command(config_dir, url),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def hand_off(config_dir, notices, environment):
    """From a check, as it quits: show notices and wait for clicks, in a
    program of their own (in a scope of its own under a systemd timer).
    Where that can't start, they show without waiting for a click."""
    if not notices or environment.get("STEED_NO_DESKTOP_NOTIFICATIONS"):
        return
    from browser.watches.background_watches import project

    payload = json.dumps(
        {"data_dir": str(config_dir), "notices": notices[:MOST]}
    ).encode()
    plain = [sys.executable, "-m", MODULE]

    def start(command):
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            cwd=project(),
            env=environment,
        )
        try:
            process.stdin.write(payload)
            process.stdin.close()
        except OSError:
            pass  # It ended already: it couldn't start.
        return process

    if not (environment.get("INVOCATION_ID") and shutil.which("systemd-run")):
        try:
            start(plain)
        except OSError:
            pass
        return
    try:
        process = start(["systemd-run", "--user", "--scope", "--quiet", "--", *plain])
        if process.wait(timeout=2) == 0:
            return  # Nothing to wait for.
    except subprocess.TimeoutExpired:
        return  # Waiting for a click, in its scope.
    except OSError:
        pass
    # Without a scope of its own it would end with the timer's service: the
    # notices show now, with what to do in Steed, and nothing waits.
    try:
        start([*plain, "--no-wait"]).wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run(data_dir, notices, wait=True):
    """Show the notices; with wait, until each is clicked or closed (or
    CLICK_WAIT_SECONDS), a click opening its page in Steed."""
    from PyQt6.QtCore import QCoreApplication, QTimer
    from PyQt6.QtDBus import QDBusConnection, QDBusServiceWatcher

    app = QCoreApplication.instance() or QCoreApplication(["steed-watch-notice"])
    from browser.desktop.desktop_notify import SERVICE, DesktopNotifier

    notifier = DesktopNotifier()
    if not notifier.available:
        return 0
    clickable = wait and notifier.can_click()
    for item in notices:
        summary, body = words(item, clickable)
        on_click = None
        if clickable:

            def on_click(url=item["url"]):
                open_page(data_dir, url)

        notifier.notify(summary, body, on_click=on_click, expire_ms=-1)
    if not notifier.callbacks:
        return 0

    def settled():
        if not notifier.callbacks:
            app.quit()

    notifier.settled.connect(settled)
    # The notification service went (the desktop session ended, or it was
    # restarted): nothing of it can be clicked any more.
    watcher = QDBusServiceWatcher(
        SERVICE,
        QDBusConnection.sessionBus(),
        QDBusServiceWatcher.WatchModeFlag.WatchForUnregistration,
    )
    watcher.serviceUnregistered.connect(lambda _name: app.quit())
    QTimer.singleShot(CLICK_WAIT_SECONDS * 1000, app.quit)
    app.exec()
    return 0


def _language(config):
    """The notifications in Steed's language (Settings → General)."""
    from browser import i18n

    try:
        folder = i18n.user_folder(config)
        i18n.use(i18n.choose(config.get("language", i18n.SYSTEM), folder), folder)
    except Exception:  # Its words in English, then.
        pass


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        raw = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 1
    if not isinstance(raw, dict) or not isinstance(raw.get("data_dir"), str):
        return 1
    notices = [
        found for found in map(_clean, raw.get("notices") or []) if found is not None
    ][:MOST]
    if not notices:
        return 0
    from browser.config import DATA_ENV, Config

    os.environ[DATA_ENV] = raw["data_dir"]
    config = Config()
    _language(config)
    return run(config.config_dir, notices, wait="--no-wait" not in argv)


if __name__ == "__main__":
    sys.exit(main())
