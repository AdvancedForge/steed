"""Keep checking while Steed is closed (Watches → Keep checking while Steed
is closed): how watches are checked when Steed isn't open.

- "off" (the default until you choose): only while Steed is open;
- "timer": a systemd user timer runs `steed --check-watches` every 15
  minutes (browser.watches.watch_check), which checks the watches that are due and
  quits;
- "own": you run that command yourself, from a scheduler of your own.

A systemd user timer because it is the lightest thing that runs on time
with Steed closed: nothing stays in memory between checks (a background
process, as Chrome keeps for its background apps, would), missed runs
happen after the computer wakes (Persistent=true; cron skips them), it runs
in your desktop session (so its notifications reach you), and it goes
cleanly with two files and one command. Where there is no systemd, your own
scheduler runs the same command.

Steed asks before turning it on (after your first watch, or on the Watches
page): it adds something to your system, and a watch that asks your agent
uses your plan's usage or tokens whether Steed is open or not.
"""

import hashlib
import os
import shlex
import shutil
import subprocess
from pathlib import Path

from browser import paths

KEY = "watch_background"
ASKED = "watch_background_asked"
CHOICES = (
    ("off", "Only while Steed is open"),
    ("timer", "Also while it's closed, with a timer on this computer"),
    ("own", "Also while it's closed, from my own scheduler"),
)
MODES = tuple(value for value, _ in CHOICES)
# Every 15 minutes: the shortest time a watch waits between looks.
WAKE = "*:0/15"
# Set, Steed adds nothing to this system (the tests set it).
OFF_ENV = "STEED_NO_BACKGROUND_WATCHES"
# Another systemctl to use (a command line): a wrapper of yours, or a test's.
SYSTEMCTL_ENV = "STEED_SYSTEMCTL"
COST = (
    "A watch that asks your agent about a change uses your plan's usage or "
    "tokens each time it's checked, whether Steed is open or not."
)


def mode(config):
    """How watches are checked while Steed is closed: one of MODES."""
    value = config.get(KEY, "off") if config is not None else "off"
    return value if value in MODES else "off"


def project():
    return paths.ROOT


def _usual(config_dir):
    return Path(config_dir).resolve() == (Path.home() / ".custom_browser").resolve()


def command(config_dir, *, always_folder=False):
    """The command that checks, as a list: steed --check-watches, with the
    data folder when it isn't the usual one (always, for the timer)."""
    found = [str(project() / "steed"), "--check-watches"]
    if always_folder or not _usual(config_dir):
        found += ["--data-dir", str(Path(config_dir).resolve())]
    return found


def command_line(config_dir):
    """The command for your own scheduler, as you would type it."""
    return shlex.join(command(config_dir))


def unit(config_dir):
    """The timer's name: steed-watches, or one of its own for another data
    folder (a second Steed), so each checks its own watches."""
    if _usual(config_dir):
        return "steed-watches"
    digest = hashlib.sha256(str(Path(config_dir).resolve()).encode()).hexdigest()
    return f"steed-watches-{digest[:10]}"


def units_dir():
    home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(home) / "systemd" / "user"


def _quoted(argument):
    """One ExecStart argument, as systemd reads it."""
    if any(character in argument for character in "\n\r\0"):
        raise ValueError("Steed's folder has a line break in its name.")
    escaped = (
        argument.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("%", "%%")
        .replace("$", "$$")
    )
    return f'"{escaped}"'


def _environment(name, value):
    """An Environment= line, as systemd reads it (no $ expansion there)."""
    if any(character in value for character in "\n\r\0"):
        raise ValueError(f"{name} has a line break in it.")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'Environment="{name}={escaped}"\n'


def service_text(config_dir):
    line = " ".join(_quoted(part) for part in command(config_dir, always_folder=True))
    # Steed's own PATH: the check finds the agents Steed finds (a timer's
    # PATH often lacks ~/.local/bin and the like).
    path = os.environ.get("PATH", "")
    return (
        "# Added by Steed (Watches → Keep checking while Steed is closed).\n"
        "[Unit]\n"
        "Description=Steed: check watches that are due while Steed is closed\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={line}\n"
        + (_environment("PATH", path) if path else "")
        + "Nice=10\n"
        "IOSchedulingClass=idle\n"
        "TimeoutStartSec=30min\n"
    )


def timer_text(config_dir):
    return (
        "# Added by Steed (Watches → Keep checking while Steed is closed).\n"
        "[Unit]\n"
        "Description=Steed: check your watches while Steed is closed\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar={WAKE}\n"
        "Persistent=true\n"
        "RandomizedDelaySec=60\n"
        "AccuracySec=1min\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def _files(config_dir):
    folder, name = units_dir(), unit(config_dir)
    return {
        folder / f"{name}.service": service_text(config_dir),
        folder / f"{name}.timer": timer_text(config_dir),
    }


def _program():
    chosen = os.environ.get(SYSTEMCTL_ENV, "").strip()
    return shlex.split(chosen) if chosen else ["systemctl"]


def available():
    """Why Steed can't add its timer here, in a sentence; "" when it can."""
    if os.environ.get(OFF_ENV):
        return "Steed was started not to add anything to this system."
    if shutil.which(_program()[0]) is None:
        return "This computer has no systemd, so use your own scheduler."
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    if not os.environ.get(SYSTEMCTL_ENV) and not Path(runtime, "systemd").is_dir():
        return "No systemd session is running for you, so use your own scheduler."
    return ""


def _systemctl(*arguments, check=True):
    try:
        done = subprocess.run(
            [*_program(), "--user", *arguments],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        if check:
            raise OSError(str(error)) from error
        return None
    if check and done.returncode:
        said = (done.stderr or done.stdout or "").strip().splitlines()
        raise OSError(said[-1] if said else f"systemctl said {done.returncode}")
    return done


def installed(config_dir):
    return any(path.exists() for path in _files(config_dir))


def install(config_dir):
    """Add the timer and start it; OSError in plain words when it can't be,
    leaving nothing behind."""
    why = available()
    if why:
        raise OSError(why)
    files = _files(config_dir)
    try:
        units_dir().mkdir(parents=True, exist_ok=True)
        for path, text in files.items():
            path.write_text(text, encoding="utf-8")
        _systemctl("daemon-reload")
        _systemctl("enable", "--now", f"{unit(config_dir)}.timer")
    except (OSError, ValueError):
        remove(config_dir)
        raise


def remove(config_dir):
    """Stop the timer (and a check under way) and remove both files."""
    name = unit(config_dir)
    if not installed(config_dir):
        return
    if not os.environ.get(OFF_ENV):
        _systemctl("disable", "--now", f"{name}.timer", check=False)
        _systemctl("stop", f"{name}.service", check=False)
    for path in _files(config_dir):
        path.unlink(missing_ok=True)
    if not os.environ.get(OFF_ENV):
        _systemctl("daemon-reload", check=False)
        _systemctl("reset-failed", f"{name}.service", f"{name}.timer", check=False)


def choose(config, value):
    """Keep checking while Steed is closed, or not: the timer is added or
    removed first, then the choice is kept. OSError (in plain words) when
    the timer can't be added; nothing changes then."""
    if value not in MODES:
        raise ValueError("Choose how watches are checked while Steed is closed.")
    if value == "timer":
        install(config.config_dir)
    else:
        remove(config.config_dir)
    config.set(KEY, value)
    config.set(ASKED, True)


def refresh(config):
    """As Steed starts: the timer runs this checkout (moved, or its data
    folder renamed). Only a timer that is there is rewritten."""
    if mode(config) != "timer" or available():
        return
    files = _files(config.config_dir)
    present = {path: text for path, text in files.items() if path.exists()}
    if not present:
        return
    changed = False
    for path, text in present.items():
        if path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
            changed = True
    if changed:
        _systemctl("daemon-reload", check=False)


def how_it_looks(config):
    """When Steed looks at watched pages, as the Watch form, the Watches page
    and an agent's proposal say it."""
    chosen = mode(config)
    where = "Steed looks at the page itself, with your sign-ins"
    if chosen == "timer":
        return (
            f"{where}, on each watch's schedule: while Steed is open, and while "
            "it's closed too (a timer on this computer looks for watches that "
            "are due every 15 minutes)."
        )
    if chosen == "own":
        return (
            f"{where}: while it's open, and while it's closed whenever your "
            "own scheduler runs its check."
        )
    return (
        f"{where}, and only while Steed is open: nothing is checked while it's "
        "closed, and missed looks happen soon after it starts."
    )
