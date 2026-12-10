"""Steed as the desktop's default browser (Linux, freedesktop tools).

Links from other apps open in the default browser named by
`xdg-settings get default-web-browser`. Steed registers its desktop entry
(the same one install_launcher.py writes) with the web link and page types,
then asks xdg-settings to make it the default, or xdg-mime where xdg-settings
cannot (some desktops).
"""

import os
import shutil
import subprocess
from pathlib import Path

from browser import paths
from browser.i18n import tr

ENTRY = "steed.desktop"
# Web links, and pages or documents opened from a file manager.
MIME_TYPES = (
    "x-scheme-handler/http",
    "x-scheme-handler/https",
    "text/html",
    "application/xhtml+xml",
)
TIMEOUT = 5


def applications_dir() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    return Path(data) / "applications"


def entry_path() -> Path:
    return applications_dir() / ENTRY


def ensure_entry(project: Path | None = None) -> Path:
    """Write (or update) Steed's desktop entry; its path."""
    from browser.install_launcher import desktop_entry

    project = project or paths.ROOT
    path = entry_path()
    contents = desktop_entry(project)
    try:
        current = path.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current != contents:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        tool = shutil.which("update-desktop-database")
        if tool:
            _run([tool, str(path.parent)])
    return path


def _run(command) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            command, capture_output=True, text=True, timeout=TIMEOUT, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None


def current() -> str | None:
    """The default browser's desktop entry, or None when it cannot be told."""
    tool = shutil.which("xdg-settings")
    if tool:
        found = _run([tool, "get", "default-web-browser"])
        if found is not None and found.returncode == 0 and found.stdout.strip():
            return found.stdout.strip()
    tool = shutil.which("xdg-mime")
    if tool:
        found = _run([tool, "query", "default", "x-scheme-handler/https"])
        if found is not None and found.returncode == 0 and found.stdout.strip():
            return found.stdout.strip()
    return None


def is_default() -> bool:
    return current() == ENTRY


def make_default() -> str:
    """Make Steed the default browser; what happened, in words. Raises
    OSError when the desktop offers no way to do it."""
    ensure_entry()
    settings = shutil.which("xdg-settings")
    if settings:
        done = _run([settings, "set", "default-web-browser", ENTRY])
        if done is not None and done.returncode == 0:
            return tr("Steed is now your default browser.")
    mime = shutil.which("xdg-mime")
    if mime:
        done = _run([mime, "default", ENTRY, *MIME_TYPES])
        if done is not None and done.returncode == 0:
            return tr("Steed now opens web links and pages from other apps.")
    raise OSError(
        tr(
            "Your desktop did not accept the change. Choose Steed in your system "
            "settings under Default applications."
        )
    )


# ---- The other browsers on this computer ----------------------------------


def _desktop_entry(path: Path) -> dict | None:
    """The [Desktop Entry] keys of a .desktop file, or None if unreadable."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    keys, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            keys.setdefault(key.strip(), value.strip())
    return keys


def other_browsers() -> list[dict]:
    """The web browsers installed besides Steed, the desktop's default first:
    [{"name": "Firefox", "entry": "firefox.desktop", "exec": "firefox %u"}]."""
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    dirs = [
        data,
        *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"),
    ]
    found = {}
    for base in dirs:
        folder = Path(base) / "applications"
        try:
            paths = sorted(folder.glob("*.desktop"))
        except OSError:
            continue
        for path in paths:
            if path.name in found:
                continue  # The user's own entry hides the system one.
            keys = _desktop_entry(path)
            found[path.name] = keys
            if (
                keys is None
                or path.name.startswith("steed")
                or keys.get("Type", "Application") != "Application"
                or "x-scheme-handler/https" not in keys.get("MimeType", "").split(";")
                or keys.get("NoDisplay", "").lower() == "true"
                or keys.get("Hidden", "").lower() == "true"
                or not keys.get("Exec")
            ):
                found[path.name] = None
    default = current()
    browsers = [
        {
            "name": keys.get("Name", entry.removesuffix(".desktop")).removesuffix(
                " Web Browser"
            ),
            "entry": entry,
            "exec": keys["Exec"],
        }
        for entry, keys in found.items()
        if keys is not None
    ]
    return sorted(browsers, key=lambda browser: browser["entry"] != default)


def open_in(browser: dict, url: str) -> bool:
    """Open a web address in another browser (from other_browsers()); False
    when it could not be started."""
    import re
    import shlex
    import subprocess

    try:
        words = shlex.split(browser["exec"])
    except ValueError:
        return False
    command = []
    for word in words:
        if word in ("%u", "%U", "%f", "%F"):
            command.append(url)
        elif word := re.sub(r"%[a-zA-Z%]", "", word):
            command.append(word)  # Other field codes (%i, %c…) mean nothing here.
    if url not in command:
        command.append(url)
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    return True
