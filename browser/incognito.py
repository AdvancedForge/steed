"""Incognito windows and the private profile.

Settings → Privacy & security → Incognito and the private profile → Private
browsing (config.json's incognito_mode) chooses which are offered:

- "fresh" (the default): every new incognito window starts empty, with an
  off-the-record engine profile of its own. Tabs and windows opened from it
  share it, and it is forgotten once its last window and download are gone.
  No extensions: Qt WebEngine runs none off the record.
- "private": one private profile, kept until Steed quits. All its windows
  share it; closing them doesn't forget it, Forget private profile does.
  Ctrl+Shift+N opens it.
- "both": New incognito window (Ctrl+Shift+N) and New private profile window
  (Ctrl+Alt+Shift+N).

The words never change with the mode: "incognito" always starts fresh, and
"private profile" always lasts until Steed quits.

The private profile is an engine profile that is not off the record, so
extensions can run in it, but its folder is in memory ($XDG_RUNTIME_DIR, else
a temporary folder of yours), its cookies and cache stay in memory, and the
folder goes when Steed quits or the profile is forgotten; one a crash left
behind is swept when Steed starts. Like incognito it has no agents, sync,
saved sessions or history on disk, and it isn't one of your profiles.
"""

import atexit
import hashlib
import logging
import os
import shutil
import stat
import tempfile
from pathlib import Path
from uuid import uuid4

logger = logging.getLogger(__name__)

SETTING = "incognito_mode"
MODES = ("fresh", "private", "both")
DEFAULT = "fresh"
# Incognito windows' profile name (each window's own engine profile).
SEARCH_NAME = "search"
# The private profile's: no profile of yours can have it (a name typed with
# a colon becomes "_private"), so it never meets a folder of yours.
PRIVATE_NAME = ":private"
PRIVATE_NAMES = (SEARCH_NAME, PRIVATE_NAME)


def is_private(name) -> bool:
    """An incognito window's profile or the private profile: nothing of it is
    kept once Steed quits, and agents, sync and saved sessions leave it out."""
    return name in PRIVATE_NAMES


def mode(config) -> str:
    value = config.get(SETTING, DEFAULT)
    return value if value in MODES else DEFAULT


def offered(config) -> tuple:
    """The kinds of private window the menus offer, the first on Ctrl+Shift+N."""
    return {
        "fresh": (SEARCH_NAME,),
        "private": (PRIVATE_NAME,),
        "both": (SEARCH_NAME, PRIVATE_NAME),
    }[mode(config)]


def first(config) -> str:
    """What Ctrl+Shift+N opens: incognito, or the private profile."""
    return offered(config)[0]


# The menus' commands for each kind (browser/menus/commands.py ids).
COMMANDS = {
    SEARCH_NAME: ("new_incognito_window", "switch_to_incognito"),
    PRIVATE_NAME: ("new_private_window", "switch_to_private", "forget_private_profile"),
}
# Steed's own keys for them, by mode: the kind Ctrl+Shift+N opens takes
# Ctrl+Shift+N and Ctrl+Shift+0; with both, the private profile takes
# Ctrl+Alt+Shift+N and Ctrl+Alt+Shift+0 (Ctrl+Shift+P is the command palette
# and Ctrl+Alt+N New profile in new window). Yours (Keyboard shortcuts…)
# replace them.
KEYS = {
    "fresh": {
        "new_incognito_window": ["Ctrl+Shift+N"],
        "switch_to_incognito": ["Ctrl+Shift+0"],
    },
    "private": {
        "new_private_window": ["Ctrl+Shift+N"],
        "switch_to_private": ["Ctrl+Shift+0"],
    },
    "both": {
        "new_incognito_window": ["Ctrl+Shift+N"],
        "switch_to_incognito": ["Ctrl+Shift+0"],
        "new_private_window": ["Ctrl+Alt+Shift+N"],
        "switch_to_private": ["Ctrl+Alt+Shift+0"],
    },
}


def commands(config) -> dict:
    """{command id: (offered, Steed's own keys)} for incognito's and the
    private profile's commands, as the mode offers them."""
    kinds = offered(config)
    keys = KEYS[mode(config)]
    return {
        command: (kind in kinds, list(keys.get(command, [])))
        for kind, ids in COMMANDS.items()
        for command in ids
    }


# ---------- The private profile's folder in memory ----------


def _root() -> Path:
    """Where Steed keeps private profiles while it runs: the desktop
    session's runtime folder (in memory, yours alone), else a folder of
    yours in the temporary folder."""
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    if runtime and os.path.isdir(runtime) and os.access(runtime, os.W_OK):
        return Path(runtime) / "steed-private"
    return Path(tempfile.gettempdir()) / f"steed-private-{os.getuid()}"


def _own_folder(path: Path) -> bool:
    """path is a real folder of yours that only you can open (made so if
    missing); False for anything else (another user's, a link)."""
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = path.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        return False
    if stat.S_IMODE(info.st_mode) & 0o077:
        try:
            path.chmod(0o700)
        except OSError:
            return False
    return True


def memory_folder(config_dir) -> Path:
    """This data folder's private profiles' place in memory (one Steed runs
    on a data folder at a time, so its leftovers are its own)."""
    key = hashlib.sha256(str(Path(config_dir).resolve()).encode()).hexdigest()[:16]
    return _root() / key


def new_folder(config_dir) -> Path:
    """A new private profile's folder, its own each time it is made (the
    engine may still write to a forgotten one's for a moment)."""
    base = memory_folder(config_dir)
    if not _own_folder(base.parent) or not _own_folder(base):
        raise OSError(f"Can't keep a private profile in {base}")
    folder = base / uuid4().hex
    folder.mkdir(mode=0o700)
    return folder


def remove(folder) -> None:
    """A private profile's folder goes, whatever is in it."""
    if folder is None:
        return
    if os.path.islink(folder) or os.path.isfile(folder):
        try:
            os.unlink(folder)
        except OSError:
            pass
        return
    shutil.rmtree(folder, ignore_errors=True)


# The folders of private profiles that went while Steed runs. The engine can
# write to one after its profile went (its storage flushing, under load
# seconds later), so sweep_gone removes them again: a moment after, and as
# Steed exits, whenever the write landed. Only these: a data folder's new
# private profile (Forget, or a window after quitting in the same process,
# as tests do) is never touched.
_GONE = set()


def let_go(folder) -> None:
    """A private profile went: its folder goes now, and again whenever
    sweep_gone runs."""
    if folder is None:
        return
    folder = Path(folder)
    _GONE.add(folder)
    remove(folder)
    _drop_if_empty(folder.parent)


def sweep_gone() -> None:
    """What the engine wrote late to went private profiles' folders goes,
    and their data folder's place once nothing else is in it. Run a moment
    after one goes and when Steed exits (atexit); after a crash the next
    start's sweep() removes what is left."""
    for folder in list(_GONE):
        remove(folder)
        _drop_if_empty(folder.parent)


def _drop_if_empty(path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass  # Missing, or another private profile's folder is in it.


atexit.register(sweep_gone)


def sweep(config_dir) -> None:
    """Steed starts: private profiles left by a Steed that crashed (or was
    stopped) on this data folder go."""
    remove(memory_folder(config_dir))
