"""Checking watches while Steed is closed: `steed --check-watches`.

A systemd user timer (browser.watches.background_watches), or a scheduler of your
own, runs this every so often. While Steed is open it does nothing: Steed
holds its data folder's lock (browser.lock) and checks watches itself. Nor
does it when no watch is due, which it reads from watches.json before any
web engine starts, so most runs take a moment and little memory. Otherwise
it takes the lock (so Steed and it, or two of it, never check at once),
reads the due watches with Steed's own WatchService, each in its own
profile with that profile's sign-ins, ad blocking and scripts (incognito is
never watched), and quits, handing what it found to browser.watches.watch_notice,
which says so on the desktop and opens Steed at a watch's page when you
click its notification. A watch's Then… waits for Steed, which shows what
was found when it opens.

Steed starting meanwhile asks it to stop (stop_running): it quits within
seconds, and Steed looks again at the watch it was reading.
"""

import argparse
import os
import signal
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from browser.incognito import is_private

# Its command line holds this, as Steed tells it from other programs.
MODULE = "browser.watches.watch_check"
# One run's longest; anything still due waits for the next.
MOST_SECONDS = 20 * 60
# How long the ad blocker's lists may take to be ready before reading pages.
RULES_WAIT_SECONDS = 30
# How long Steed waits for a check to stop before it says it's busy.
STOP_WAIT_MS = 15000
# When it last ran and last notified you (never config.json: Steed, starting,
# has read that already and would write its own copy back).
STATE = "watch_check.json"


def due_watches(config_dir, now=None):
    """The watches due now, from watches.json alone (no web engine)."""
    from browser.utils import load_json
    from browser.watches.watches import is_due

    raw = load_json(Path(config_dir) / "watches.json", [])
    if not isinstance(raw, list):
        return []
    return [w for w in raw if isinstance(w, dict) and "id" in w and is_due(w, now)]


def stop_running(lock):
    """Steed is starting, and browser.lock is held: when a check holds it,
    ask the check to stop and return True (Steed then waits for the lock).
    False when another Steed holds it."""
    found = lock.getLockInfo()
    ok, pid = found[0], found[1]
    if not ok or pid <= 0 or pid == os.getpid():
        return False
    try:
        command = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    if MODULE.encode() not in command:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def read_state(config_dir):
    from browser.utils import load_json

    state = load_json(Path(config_dir) / STATE, {})
    return state if isinstance(state, dict) else {}


def write_state(config_dir, **values):
    from browser.utils import save_json

    state = read_state(config_dir)
    state.update(values)
    save_json(Path(config_dir) / STATE, state)


def agents_held(config):
    """Whether a check may ask no agent: Pause all agents was on when Steed
    closed, or agent features are off. A change is then told as it is."""
    from browser.config import agent_features
    from browser.watches.watches import AGENTS_HELD

    return config.get(AGENTS_HELD, False) is True or not agent_features(config)


def profile_for(registry, name):
    """A watch's profile, as Steed makes it for its pages: its own storage
    (so its sign-ins), user agent, languages, third-party cookies, privacy
    scripts, your scripts and the ad blocker. ValueError when it is gone (or
    incognito): WatchService then pauses the watch, as Steed does."""
    from browser import webengine
    from browser.custom.user_scripts import UserScripts
    from browser.privacy import cookie_banners, privacy
    from browser.profiles.profile_storage import ProfileStorage
    from browser.profiles.site_permissions import configure_permission_policy
    from browser.profiles.site_settings import SiteSettings, storage_access
    from browser.utils import get_profile_path, sanitize_profile_name

    config = registry.config
    if not isinstance(name, str) or not name or is_private(name):
        raise ValueError("Incognito and private profile pages are not watched.")
    if name == "global":
        directory = config.config_dir / "global_profile"
    elif sanitize_profile_name(name) == name:
        directory = get_profile_path(config.profiles_dir, name)
    else:
        raise ValueError("This profile was renamed or deleted.")
    storage = ProfileStorage(config)
    if not directory.is_dir() or (
        name in storage.retired and storage.retired_stub(name, directory)
    ):
        raise ValueError("This profile was renamed or deleted.")
    stored, cache = storage.prepare(name, directory)
    profile = webengine.stored_profile(
        name,
        registry,
        storage=stored,
        cache=cache,
        keep_session_cookies=bool(config.get("restore_tabs_on_startup", True)),
    )
    configure_permission_policy(profile)
    from browser.desktop import site_notifications

    # A page read in the background never notifies you, nor falls back to
    # Qt WebEngine's default presenter (a tray icon's message).
    site_notifications.refuse(profile)
    webengine.configure_web_settings(profile.settings())
    agent = webengine.browser_user_agent(profile.httpUserAgent())
    override = str(config.get("user_agent_override", "") or "").strip()
    profile.setHttpUserAgent(override or agent)
    profile.setHttpAcceptLanguage(
        webengine.page_languages(config.get("page_languages", ""))
    )
    privacy.install_fingerprint_guard(
        profile, bool(config.get("resist_fingerprinting", False))
    )
    cookie_banners.install(profile, cookie_banners.wanted(config))
    sites = SiteSettings(directory / "site_settings.json", profile).sites
    webengine.block_third_party_cookies(
        profile,
        bool(config.get("block_third_party_cookies", False)),
        [h for h, v in sites.items() if v.get("third_party_cookies") == "allow"],
        storage_access(sites),
    )
    UserScripts(directory / "user_scripts.json", profile).install(profile)
    if registry.adblock is not None:
        registry.adblock.attach(profile)
    return profile


def _checker_class():
    from PyQt6.QtCore import QCoreApplication, QObject, QTimer

    class Checker(QObject):
        """What WatchService needs of Steed's profile registry, for one run:
        the settings, each watch's profile, whether agents are held."""

        def __init__(self, config):
            super().__init__()
            from browser.watches.watches import WatchService

            self.config = config
            self.profiles = {}
            self._tasks = SimpleNamespace(agents_paused=agents_held(config))
            self.adblock = None
            self.began = time.monotonic()
            self.looking = False
            self.finished = False
            self.watches = WatchService(self, background=True)
            self.watches.fired.connect(self._fired)
            self.watches.signed_out.connect(self._signed_out)
            self.timer = QTimer(self)
            self.timer.setInterval(250)
            self.timer.timeout.connect(self._step)

        def get(self, name):
            if name not in self.profiles:
                self.profiles[name] = profile_for(self, name)
            return self.profiles[name]

        def start(self):
            from browser.privacy import secure_dns
            from browser.privacy.ad_blocker import AdBlocker

            if self.finished:
                return
            secure_dns.apply(self.config)
            # Pages read as in Steed, ads and all left out: a page read
            # with ads would seem to change at every look.
            self.adblock = AdBlocker(self.config, self)
            self.adblock.update_timer.stop()  # Steed keeps the lists up to date.
            self.timer.start()

        def _step(self):
            waited = time.monotonic() - self.began
            if not self.looking:
                if self.adblock.compiling and waited < RULES_WAIT_SECONDS:
                    return
                self.looking = True
                self.watches.tick()
                return
            service = self.watches
            idle = service.current is None and service.judge is None
            if (idle and service.due() is None) or waited > MOST_SECONDS:
                self.stop()

        def stop(self):
            """Done, or asked to stop (Steed is starting): the look under way
            ends unsaved, so it is looked at again."""
            if self.finished:
                return
            self.finished = True
            self.timer.stop()
            self.watches.close()
            write_state(self.config.config_dir, ran=time.time())
            QTimer.singleShot(0, QCoreApplication.quit)

        def release(self):
            """Pages go before profiles."""
            from PyQt6.QtCore import QEvent

            from browser import webengine

            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            webengine.delete_profiles(list(self.profiles.values()))
            self.profiles.clear()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        # ----- Telling you -----

        def _fired(self, watch, summary):
            from browser.desktop.notifications import plain_text
            from browser.watches.watch_notice import notice

            self.notify(
                notice(
                    "news",
                    watch["title"],
                    watch.get("url", ""),
                    plain_text(summary),
                    plain_text(watch.get("then") or ""),
                    watch.get("then_mode"),
                )
            )

        def _signed_out(self, watch):
            from browser.watches.watch_notice import notice

            self.notify(notice("needs_me", watch["title"], watch.get("url", "")))

        def notify(self, told):
            """On the desktop, as Settings → General → Notifications says;
            "only inside Steed" waits for Steed (the Watches page). Shown as
            the check quits, by browser.watches.watch_notice, which opens the page
            in Steed when you click it."""
            from browser.desktop.notifications import GAPS, settings
            from browser.watches.watch_notice import MOST

            where, often = settings(self.config)
            kind = told["kind"]
            if where != "desktop" or (often == "needs_me" and kind != "needs_me"):
                return
            now = time.time()
            last = read_state(self.config.config_dir).get("notified") or 0
            gap = GAPS.get(often)
            if kind != "needs_me" and gap and now - last < gap:
                return
            if len(_told) < MOST:
                _told.append(told)
                write_state(self.config.config_dir, notified=now)

    return Checker


def _session_bus():
    """A timer's environment may lack the desktop's bus address; it is the
    usual one in the user's runtime folder."""
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    if Path(runtime, "bus").exists():
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"


# Asked to stop (Steed is starting, or systemd stops it): from the moment
# the lock is taken, before the engine runs too.
_asked = {"stop": False, "then": None}
# What this check tells you on the desktop (browser.watches.watch_notice.notice),
# handed to browser.watches.watch_notice once it has let go of the lock.
_told = []


def _stop_asked(*_):
    _asked["stop"] = True
    if _asked["then"] is not None:
        _asked["then"]()


def run(config):
    """Look at the due watches, with a web engine nobody sees, and quit."""
    if _asked["stop"]:
        return 0
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "--disable-gpu" not in flags.split():
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{flags} --disable-gpu".strip()
    _session_bus()
    from PyQt6.QtCore import QCoreApplication, Qt, QTimer
    from PyQt6.QtWidgets import QApplication

    from browser.webengine import prepare_engine_environment

    prepare_engine_environment()
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    made = QApplication.instance() is None
    app = QApplication.instance() or QApplication(["steed-watch-check"])
    app.setApplicationName("Custom Browser")
    app.setOrganizationName("CustomBrowser")
    app.setQuitOnLastWindowClosed(False)
    checker = _checker_class()(config)
    _asked["then"] = lambda: QTimer.singleShot(0, checker.stop)
    # Python sees a signal only when it runs: a beat now and then.
    beat = QTimer()
    beat.timeout.connect(lambda: None)
    beat.start(200)
    QTimer.singleShot(0, checker.start)
    if _asked["stop"]:
        _asked["then"]()
    try:
        code = app.exec()
    finally:
        _asked["then"] = None
        beat.stop()
        checker.release()
        checker.deleteLater()
        from browser.engine.qt_cleanup import finish, release_leftovers

        # Its own application goes before Python's end (see qt_cleanup).
        if made:
            finish(app)
        else:
            release_leftovers(app)
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="steed --check-watches",
        description="Check Steed's watches that are due, while Steed is closed.",
    )
    parser.add_argument(
        "--data-dir", help="Steed's data folder (default: ~/.custom_browser)"
    )
    args = parser.parse_args(argv)
    # As it came (not the offscreen engine's): what shows what was found,
    # and Steed if a click opens it, start with it.
    environment = dict(os.environ)
    from browser.config import DATA_ENV, Config

    if args.data_dir:
        os.environ[DATA_ENV] = args.data_dir
    config = Config()
    from browser.watches import background_watches

    if background_watches.mode(config) == "off":
        print(
            "Checking watches while Steed is closed is off "
            "(Watches → Keep checking while Steed is closed)."
        )
        return 0
    from PyQt6.QtCore import QLockFile

    lock = QLockFile(str(config.config_dir / "browser.lock"))
    if not lock.tryLock(0):
        print("Steed is open and checks its watches itself (or a check runs).")
        return 0
    previous = {
        number: signal.signal(number, _stop_asked)
        for number in (signal.SIGTERM, signal.SIGINT)
    }
    try:
        due = due_watches(config.config_dir)
        if not due:
            write_state(config.config_dir, ran=time.time())
            print("No watch is due.")
            return 0
        print(f"Looking at {len(due)} watch{'es' if len(due) != 1 else ''}.")
        return run(config)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        lock.unlock()
        if _told:
            bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            if bus:
                environment.setdefault("DBUS_SESSION_BUS_ADDRESS", bus)
            from browser.watches.watch_notice import hand_off

            hand_off(config.config_dir, list(_told), environment)
            _told.clear()


if __name__ == "__main__":
    sys.exit(main())
