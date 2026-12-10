"""Memory modes: presets over individual memory/performance optimizations.

Each optimization is its own config key, so steed:memory can adjust one at a
time. Choosing a mode writes that preset's value for every key; any later edit
leaves the mode reported as "custom".
"""

import os
import re

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

MODES = ("saver", "balanced", "performance")
MODE_LABELS = {
    "saver": "Memory saver",
    "balanced": "Balanced",
    "performance": "Performance",
    "custom": "Custom",
}

# key -> label, help, choices [(value, text)], preset per mode.
OPTIMIZATIONS = {
    "cookie_idle_seconds": {
        # Said once above the sign-in sharing settings: what it is, in words
        # ("Sign-in sharing" read as jargon: power, round 11).
        "intro": "Sign-in sharing uses your Global profile's sign-ins in your "
        "other profiles.",
        "label": "Sign-in sharing rests after",
        "help": "Sharing your Global profile's sign-ins with your other profiles "
        "(and the cookie list) uses about 60 MB in each profile while it works; "
        "it rests after this long without changes and wakes at the next one.",
        "choices": [
            (5, "5 seconds"),
            (30, "30 seconds"),
            (300, "5 minutes"),
            (0, "Never rests"),
        ],
        "presets": {"saver": 5, "balanced": 30, "performance": 0},
    },
    "cookie_inspection": {
        "label": "Sign-in sharing starts",
        "help": "Only when needed: when you show a profile that shares your "
        "Global profile's sign-ins, or a site you chose from the cookie list; "
        "while nothing is shared it doesn't run. With Steed: in every profile at "
        "once. Takes full effect at the next start.",
        "choices": [("always", "With Steed"), ("needed", "Only when needed")],
        "presets": {"saver": "needed", "balanced": "always", "performance": "always"},
    },
    "cookie_wake_interval_seconds": {
        "label": "Sign-in sharing catches up",
        "help": "Sites change cookies all the time while you browse. Catching up "
        "less often lets sharing rest most of the time; shared sign-ins then "
        "reach your other profiles up to this much later. Opening the cookie "
        "list always catches up at once.",
        "choices": [
            (0, "At every change"),
            (20, "At most every 20 seconds"),
            (60, "At most every minute"),
        ],
        "presets": {"saver": 20, "balanced": 0, "performance": 0},
    },
    "restore_tabs_lazily": {
        "label": "Restored tabs",
        "help": "When Steed starts, load only the tab you see and each other "
        "restored tab when you first select it. Starting is faster and uses less "
        "memory with many tabs; a tab you have not opened yet takes a moment to "
        "load the first time.",
        "choices": [(True, "Load when selected"), (False, "Load all at startup")],
        "presets": {"saver": True, "balanced": True, "performance": False},
    },
    "tab_freeze_minutes": {
        "label": "Freeze background tabs",
        "help": "A frozen tab keeps its page but stops running scripts and timers, "
        "saving CPU and battery. It resumes instantly when you return, but chat "
        "and mail tabs stop receiving updates while frozen.",
        "choices": [(2, "After 2 minutes"), (10, "After 10 minutes"), (0, "Never")],
        "presets": {"saver": 2, "balanced": 0, "performance": 0},
    },
    "tab_discard_minutes": {
        "label": "Unload background tabs",
        "help": "An unloaded tab frees its renderer's memory and reloads when you "
        "return to it, at the same scroll position and with typed text kept. "
        "Tabs playing audio, "
        "shared with an agent, with DevTools open or still loading are kept.",
        "choices": [
            (15, "After 15 minutes"),
            (60, "After 1 hour"),
            (240, "After 4 hours"),
            (0, "Never"),
        ],
        "presets": {"saver": 15, "balanced": 240, "performance": 0},
    },
    "native_interface": {
        "label": "Simpler tabs and menus",
        "help": "Plain system-style tabs, menus and dialogs use about 12 MB less "
        "for each, but tabs lose Steed's styling and can't be dragged between "
        "windows. The tabs change in new windows and after a restart.",
        "choices": [(False, "Steed's own"), (True, "Simpler, lighter")],
        # It changes how Steed looks, so no mode switches it: only you do.
        "default": False,
    },
    "palette_keep_seconds": {
        "label": "Command palette",
        "help": "How long the palette stays loaded after you close it. Preloading "
        "builds it when a window opens, so it opens at once the first time.",
        "choices": [
            (0, "Free immediately"),
            (60, "Keep for a minute"),
            (-1, "Preload and keep"),
        ],
        "presets": {"saver": 0, "balanced": 60, "performance": -1},
    },
    "auto_saver": {
        "label": "When the computer runs low on memory",
        "help": "Switch Steed to Memory saver while available system memory is "
        "below 10%, unloading background tabs that can safely reload (not ones "
        "you used in the last 15 minutes), and return to your settings once it "
        "is above 20% again. Your saved choices are not changed.",
        "choices": [(True, "Switch to Memory saver"), (False, "Keep my settings")],
        "presets": {"saver": True, "balanced": True, "performance": False},
    },
    "trim_freed_memory": {
        "label": "Return freed memory",
        "help": "After tabs or windows close, hand memory Steed no longer uses back "
        "to the system (Linux/glibc). Costs a few milliseconds.",
        "choices": [(True, "On"), (False, "Off")],
        "presets": {"saver": True, "balanced": True, "performance": False},
    },
}

DEFAULT_MODE = "balanced"


def preset(mode):
    """The values a mode sets (settings outside the modes are left alone)."""
    return {
        key: spec["presets"][mode]
        for key, spec in OPTIMIZATIONS.items()
        if "presets" in spec
    }


# Settings no mode changes, and their defaults.
OWN_DEFAULTS = {
    key: spec["default"] for key, spec in OPTIMIZATIONS.items() if "presets" not in spec
}


_UNSET = object()


def _stored_mode(config):
    """The mode the stored settings match, ignoring settings never stored.

    A setting added in a newer Steed is missing from older configurations;
    it follows the mode the rest match instead of turning the mode into Custom.
    """
    stored = {}
    for key in preset(DEFAULT_MODE):
        value = config.get(key, _UNSET)
        if value is not _UNSET:
            stored[key] = value
    # The default first: with little stored, several modes match.
    for name in (DEFAULT_MODE, *(m for m in MODES if m != DEFAULT_MODE)):
        chosen = preset(name)
        if all(chosen[key] == value for key, value in stored.items()):
            return name
    return DEFAULT_MODE


def values(config):
    """Effective optimization values; unknown or invalid ones fall back."""
    defaults = {**OWN_DEFAULTS, **preset(_stored_mode(config))}
    result = {}
    for key, spec in OPTIMIZATIONS.items():
        value = config.get(key, defaults[key])
        allowed = [choice for choice, _ in spec["choices"]]
        result[key] = value if _valid(value, allowed) else defaults[key]
    return result


def _valid(value, allowed):
    return any(type(value) is type(choice) and value == choice for choice in allowed)


def mode(config):
    """The preset these values match, or "custom"."""
    current = values(config)
    for name in MODES:
        if all(current[key] == value for key, value in preset(name).items()):
            return name
    return "custom"


def schedule(current):
    """When background tabs freeze and unload with these values, in words
    (steed:memory says it beside its figures, so none frozen or unloaded
    yet reads as not yet, rather than as not working)."""
    steps = []
    for key, verb in (
        ("tab_freeze_minutes", "freeze"),
        ("tab_discard_minutes", "unload"),
    ):
        if current[key]:
            after = dict(OPTIMIZATIONS[key]["choices"])[current[key]]
            steps.append(f"{verb} {after[0].lower()}{after[1:]}")
    if not steps:
        return "Background tabs stay loaded."
    return "Tabs you leave in the background " + " and ".join(steps) + "."


def _span(minutes):
    """2 → "2 min", 60 → "1 hour", 240 → "4 hours"."""
    if minutes % 60:
        return f"{minutes} min"
    hours = minutes // 60
    return f"{hours} hour" + ("" if hours == 1 else "s")


def short_schedule(current):
    """A mode's tab timings in a few words, for its button on steed:memory
    ("Freeze after 2 min, unload after 15 min"): what Memory saver does was
    only said after choosing it."""
    steps = [
        f"{verb} after {_span(current[key])}"
        for key, verb in (
            ("tab_freeze_minutes", "freeze"),
            ("tab_discard_minutes", "unload"),
        )
        if current[key]
    ]
    if not steps:
        return "Tabs stay loaded"
    text = ", ".join(steps)
    return text[0].upper() + text[1:]


def tabs_go_soon(current):
    """Whether background tabs freeze, or unload within the hour: then keeping
    one loaded is an everyday choice, on the tab's own menu."""
    return (
        bool(current["tab_freeze_minutes"]) or 0 < current["tab_discard_minutes"] <= 60
    )


def apply_mode(config, name):
    if name not in MODES:
        raise ValueError("Choose memory saver, balanced or performance.")
    for key, value in preset(name).items():
        config.set(key, value)


def set_value(config, key, value):
    if key not in OPTIMIZATIONS:
        raise ValueError("Unknown memory setting.")
    allowed = [choice for choice, _ in OPTIMIZATIONS[key]["choices"]]
    if not _valid(value, allowed):
        raise ValueError("Choose one of the listed values.")
    config.set(key, value)


def effective(config):
    """Values in force now: Memory saver's while the system is short of memory."""
    current = values(config)
    if current["auto_saver"] and monitor().low:
        # Settings outside the modes (the interface) stay as chosen.
        return {**current, **preset("saver"), "auto_saver": True}
    return current


# Set once the interface left on by the old Memory saver has been put back.
SAVER_INTERFACE_CHECKED = "saver_interface_checked"


def forget_old_saver_interface(config):
    """Once: simpler tabs and menus that Memory saver switched on, when it
    still did (until November 2026), go back to Steed's own. Left on with
    every mode setting still as Memory saver set them, they came with it;
    with anything else, you chose them, and they stay."""
    if config.get(SAVER_INTERFACE_CHECKED):
        return
    changes = {SAVER_INTERFACE_CHECKED: True}
    if config.get("native_interface") is True and _stored_mode(config) == "saver":
        changes["native_interface"] = False
    try:
        config.update(changes)
    except OSError:
        pass  # Not saved: checked again at the next start.


def apply_process_policies(config):
    """Apply the app-wide parts; windows apply tab and palette behaviour."""
    from browser.engine import memory_trim
    from browser.profiles import cookie_snapshot
    from browser.surfaces.interface_mode import set_native

    forget_old_saver_interface(config)
    current = effective(config)
    cookie_snapshot.set_policy(
        current["cookie_idle_seconds"] * 1000,
        current["cookie_wake_interval_seconds"] * 1000,
    )
    memory_trim.set_enabled(current["trim_freed_memory"])
    set_native(current["native_interface"])
    return current


def _pss_kb(pid):
    try:
        with open(f"/proc/{pid}/smaps_rollup") as stream:
            for line in stream:
                if line.startswith("Pss:"):
                    return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return 0


def _process_tree(root):
    """(pid, type) for Steed and every helper it started (Linux /proc)."""
    parents = {}
    try:
        entries = [entry for entry in os.listdir("/proc") if entry.isdigit()]
    except OSError:
        return []
    for entry in entries:
        try:
            with open(f"/proc/{entry}/stat") as stream:
                # The command name may contain spaces; the parent follows ") X ".
                parents[int(entry)] = int(stream.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
    found, frontier = [], [root]
    while frontier:
        parent = frontier.pop()
        for pid, owner in parents.items():
            if owner == parent:
                found.append(pid)
                frontier.append(pid)
    result = [(root, "browser")]
    for pid in found:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as stream:
                arguments = stream.read().split(b"\0")
        except OSError:
            continue
        # Chromium rewrites helper titles into one space-separated string.
        match = re.search(rb"--type=([a-z-]+)", b" ".join(arguments))
        kind = match.group(1).decode() if match else "helper"
        result.append((pid, kind))
    return result


# Programs Steed started (no engine process type), by what runs: the program
# itself, or the script an interpreter runs (its name without the extension;
# "codex-…" is one of Codex's own). Not by a word anywhere in the command
# line: Claude Code's carries its tools' settings, a chat folder and
# agent_mcp.py among them, so it was named Codex.
PROGRAMS = {
    "claude": "Claude Code",
    "codex": "Codex",
    "gemini": "Gemini CLI",
    "agent_mcp": "Agent tools",
    "dictation_worker": "Dictation",
    "bwrap": "Sandboxed code",
}
# Programs that run a script named after them (python3.12, node, sh…).
INTERPRETER = re.compile(
    r"(python|node|nodejs|bun|deno|ruby|perl|bash|dash|zsh|sh)[\d.]*"
)
# An interpreter's options that take the next word as their value.
OPTION_VALUES = {"-W", "-X", "-r", "--require", "--import", "--loader"}


def program_name(arguments):
    """A program's name from its command line (a list of str): Claude Code,
    Codex, Agent tools, or its own file's name for another."""
    if not arguments:
        return ""
    name = os.path.basename(arguments[0])
    stem = name.split(".", 1)[0]
    if INTERPRETER.fullmatch(name):
        words = iter(arguments[1:])
        for word in words:
            if word in ("-c", "-e", "--eval", "-p", "--print"):
                break  # Code given inline: the interpreter is the program.
            if word == "-m":  # A module: python -m browser.dictation.dictation_worker.
                name = next(words, name)
                stem = name.rsplit(".", 1)[-1]
                break
            if word in OPTION_VALUES:
                next(words, None)
            elif not word.startswith("-"):
                name = os.path.basename(word)
                stem = name.split(".", 1)[0]
                break
    for program, label in PROGRAMS.items():
        if stem == program or stem.startswith(program + "-"):
            return label
    return name or "A program"


def _program(pid):
    """What a program Steed started is, in a word or two; "" once it has
    ended (nothing left of it but its exit status)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as stream:
            arguments = [a for a in stream.read().split(b"\0") if a]
    except OSError:
        return ""
    return program_name([a.decode(errors="replace") for a in arguments])


# steed:memory's parts, which add up to the total: Steed's own process (the
# app, the web engine, and drawing every page: Qt WebEngine draws in it),
# the pages' processes, page processes without a page (sites' background
# workers, see _page_pids), the engine's other helpers, and programs Steed
# started (an assistant's runtime).
def _part(kind):
    if kind == "browser":
        return "steed"
    if kind == "renderer":
        return "pages"
    if kind == "helper":
        return "programs"
    return "engine"


def _page_pids():
    """The processes that show a page: every tab, Steed's own pages (each in
    a view) and sign-in sharing's hidden pages. A page process with none of
    these runs sites' background work: a site's service worker, which keeps
    its process (and the memory its tab used) for up to a minute after its
    last tab has unloaded or closed, or an extension's."""
    from PyQt6.QtWidgets import QApplication

    from browser import webengine
    from browser.profiles import cookie_snapshot

    pids = set()
    for widget in QApplication.allWidgets():
        if webengine.is_view(widget):
            pids.add(webengine.renderer_pid(widget.page()))
    for snapshot in list(cookie_snapshot._SNAPSHOTS):
        if not snapshot.closed:
            for page in (snapshot.inspected, getattr(snapshot, "frontend", None)):
                pids.add(webengine.renderer_pid(page))
    pids.discard(0)
    return pids


def _lifecycle(tab):
    """A tab's state as you see it (BrowserTab.lifecycle): one of Steed's
    pages has its own, its empty page under it gone."""
    from browser import webengine

    found = getattr(tab, "lifecycle", None)
    return found() if callable(found) else webengine.tab_state(tab.page())


def usage(windows):
    """Live memory figures for steed:memory; None where /proc is unavailable.

    Each process counts its proportional set size (PSS): memory several of
    Steed's processes share is split between them, so the figures add up
    (summed resident sizes count it once per process, overstating)."""
    from browser import webengine
    from browser.profiles import cookie_snapshot

    processes = _process_tree(os.getpid())
    showing = _page_pids()
    by_kind = {}
    parts = {
        name: [0, 0] for name in ("steed", "pages", "background", "engine", "programs")
    }
    programs = {}  # name -> [processes, kB]
    pss = {}
    for pid, kind in processes:
        part = _part(kind)
        if part == "pages" and pid not in showing:
            part = "background"
        name = _program(pid) if part == "programs" else ""
        if part == "programs" and not name:
            continue  # Ended: it uses nothing.
        pss[pid] = _pss_kb(pid)
        by_kind.setdefault(kind, [0, 0])
        by_kind[kind][0] += 1
        by_kind[kind][1] += pss[pid]
        parts[part][0] += 1
        parts[part][1] += pss[pid]
        if name:
            programs.setdefault(name, [0, 0])
            programs[name][0] += 1
            programs[name][1] += pss[pid]
    parts = {
        name: {"count": count, "mb": kb // 1024} for name, (count, kb) in parts.items()
    }
    tabs = dict.fromkeys(webengine.TAB_STATES, 0)
    # Which tabs use the most: each page runs in a process of its own, or
    # one it shares with other tabs of its site; those are listed together.
    heavy = {}
    # Which profile each tab is in, said when tabs of more than one are
    # listed (Global's and Work's tabs read as one list: power, round 9).
    from browser.newtab.start_pages import profile_title

    profiles = set()
    for window in windows:
        private = window.profile_manager.is_private()
        profile = profile_title(window.profile_manager.current_profile_name)
        profiles.add(profile)
        for tab in window.tabs:
            tabs[_lifecycle(tab)] += 1
            pid = webengine.renderer_pid(tab.page())
            if pid not in pss or getattr(tab, "workspace_name", None):
                continue  # Unloaded, or one of Steed's own pages.
            group = heavy.setdefault(
                pid,
                {
                    "pid": pid,
                    "mb": pss[pid] // 1024,
                    "names": [],
                    # Tabs of one process are of one profile (profiles never
                    # share a process).
                    "profile": profile,
                    "unload": False,
                    "unloading": False,
                },
            )
            group["names"].append(
                (
                    "An incognito tab"
                    if window.profile_manager.is_search_profile()
                    else "A private profile tab"
                )
                if private
                else tab.title() or tab.url().host()
            )
            group["unload"] = group["unload"] or can_unload(window, tab)
            # Asked to unload, it is saving its state first: its figure is
            # about to go, so the page says so rather than show it as current.
            group["unloading"] = group["unloading"] or bool(
                getattr(tab, "unloading", False)
            )
    snapshots = [s for s in list(cookie_snapshot._SNAPSHOTS) if not s.closed]
    return {
        "available": len(processes) > 1 or by_kind.get("browser", [0, 0])[1] > 0,
        # The parts as shown, so they add up to it exactly.
        "total_mb": sum(part["mb"] for part in parts.values()),
        "parts": parts,
        # Each program by name, heaviest first, "×2" for two of them: as
        # many as the part counts.
        "programs": [
            name + (f" ×{count}" if count > 1 else "")
            for name, (count, _) in sorted(
                programs.items(), key=lambda item: (-item[1][1], item[0])
            )
        ],
        "processes": {
            kind: {"count": count, "mb": kb // 1024}
            for kind, (count, kb) in sorted(by_kind.items())
        },
        "tabs": tabs,
        "heavy": sorted(heavy.values(), key=lambda group: -group["mb"])[:HEAVY_SHOWN],
        "profiles": len(profiles),
        "inspectors": {
            "awake": sum(not s.sleeping for s in snapshots),
            "total": len(snapshots),
        },
    }


# How many of the tabs using the most memory steed:memory lists.
HEAVY_SHOWN = 8


# When memory runs low, tabs you used this recently stay loaded (Memory
# saver's own timer unloads them later if it is still low): going back to a
# tab you just left should not reload it.
RECENT_SECONDS = 15 * 60


def can_unload(window, tab, asked=True) -> bool:
    """Whether this tab can be unloaded now: any tab in the background that
    need not keep running (playing sound, shared with an agent, still
    loading, kept loaded…), is not unloaded already and has let Steed unload
    it before (a site that never finishes saving stays loaded).

    The engine's own advice also keeps a tab that opened another, or was
    opened by one, loaded. Steed follows it when it unloads by itself (not
    asked), and then also keeps the tabs you used in the last RECENT_SECONDS;
    when you ask, those go too: links you open in the background are such
    tabs, and keeping them left Free memory now unloading one tab of
    seventeen."""
    from time import monotonic

    from browser import webengine

    page = tab.page()
    if not asked and monotonic() - getattr(tab, "last_active", 0) < RECENT_SECONDS:
        return False
    return (
        tab in window.tabs
        and window.tabs.index(tab) != window.current_tab_index
        and not window._tab_keeps_running(tab)
        and _lifecycle(tab) != webengine.UNLOADED
        and not getattr(tab, "unloading", False)
        and getattr(tab, "unload_failures", 0) < 3
        and (asked or webengine.lightest_state(page) != webengine.ACTIVE)
    )


def unload_tabs(windows, pid=None, asked=True):
    """Unload the background tabs that can be (only those in process pid, if
    given); how many."""
    from browser import webengine

    unloaded = 0
    for window in windows:
        for tab in list(window.tabs):
            if pid is not None and webengine.renderer_pid(tab.page()) != pid:
                continue
            if can_unload(window, tab, asked):
                # The window lets the site save its state first.
                window._discard_tab(tab)
                unloaded += 1
    return unloaded


def free_now(windows, asked=True):
    """Release what can be released immediately, whatever the mode. asked:
    you pressed Free memory now (not low memory, which follows the engine's
    advice on which tabs to keep)."""
    from browser.engine import memory_trim
    from browser.profiles import cookie_snapshot

    unloaded = unload_tabs(windows, asked=asked)
    for window in windows:
        palette = window._palette
        if palette is not None and not palette.isVisible():
            window._release_palette()
    # Sign-in sharing's helpers rest; one in the middle of a check rests as
    # soon as it ends, and is counted (it was passed over: round 19).
    slept = sum(snapshot.rest() for snapshot in list(cookie_snapshot._SNAPSHOTS))
    memory_trim.release_now()
    return {"unloaded": unloaded, "inspectors": slept}


# A site's service worker keeps the process its last tab ran in, and all the
# tab used there (measured: a 280 MB test page's 280 MB, YouTube's 577 MB),
# until the engine stops the idle worker about 30 seconds after its last
# event: on steed:memory, unloading the tab moved its memory to "Background
# work". Unloading is for freeing memory, so when an unloaded tab was its
# site's last open page in its profile, Steed ends that process itself, as
# Chrome's task manager's End process does; the site's worker starts again
# in a new process when the site next needs it. A closed tab's ends as the
# engine decides.
LEFTOVER_CHECK_MS = 1000
_leftovers = {}  # pid -> (its start time, profile, site)
_leftover_timer = None


def _started(pid):
    """When a process started (clock ticks since boot), or None once it has
    ended: a pid used again by another process does not match."""
    try:
        with open(f"/proc/{pid}/stat") as stream:
            return int(stream.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _site(url):
    """A page's site, roughly as the engine shares processes: its host's last
    two labels (sites under co.uk count as one, which only keeps more)."""
    return ".".join(url.host().lower().rstrip(".").split(".")[-2:])


def _profile_key(page):
    from PyQt6 import sip

    return sip.unwrapinstance(page.profile())


def end_leftover_soon(page, pid):
    """A web tab in process pid has just unloaded: in a moment, end the
    process if all it still runs is that site's background work."""
    if pid <= 0 or page is None or page.url().scheme() not in ("http", "https"):
        return
    started = _started(pid)
    if started is None:
        return  # It ended with the page.
    global _leftover_timer
    _leftovers[pid] = (started, _profile_key(page), _site(page.url()))
    if _leftover_timer is None:
        _leftover_timer = QTimer()
        _leftover_timer.setSingleShot(True)
        _leftover_timer.timeout.connect(end_leftovers)
    _leftover_timer.start(LEFTOVER_CHECK_MS)


def _open_pages():
    """Every page Steed has: tabs (unloaded ones too), pages in views,
    sign-in sharing's hidden pages and background pages (watches...)."""
    from PyQt6 import sip
    from PyQt6.QtWidgets import QApplication

    from browser import webengine
    from browser.profiles import cookie_snapshot
    from browser.window.browser_window import BrowserWindow

    pages = list(webengine.hidden_pages())
    for widget in QApplication.allWidgets():
        if webengine.is_view(widget):
            pages.append(widget.page())
        elif isinstance(widget, BrowserWindow):
            pages.extend(tab.page() for tab in widget.tabs)
    for snapshot in list(cookie_snapshot._SNAPSHOTS):
        if not snapshot.closed:
            pages.append(snapshot.inspected)
            pages.append(getattr(snapshot, "frontend", None))
    return [page for page in pages if page is not None and not sip.isdeleted(page)]


def end_leftovers():
    """End the processes unloaded tabs left running only their site's
    background work: none of Steed's pages runs in it, and no page of that
    site is open in that profile (its worker may be serving one). How many."""
    import signal

    from browser import webengine

    pending = dict(_leftovers)
    _leftovers.clear()
    if not pending:
        return 0
    pages = _open_pages()
    used = {webengine.renderer_pid(page) for page in pages}
    open_sites = {
        (_profile_key(page), _site(page.url()))
        for page in pages
        if webengine.tab_state(page) != webengine.UNLOADED
    }
    renderers = {pid for pid, kind in _process_tree(os.getpid()) if kind == "renderer"}
    ended = 0
    for pid, (started, profile, site) in pending.items():
        if pid in used or pid not in renderers or _started(pid) != started:
            continue  # A page runs in it again, or it has ended.
        if (profile, site) in open_sites:
            # Its worker may be serving that page: it ends with the site's
            # last tab, when that unloads.
            _leftovers[pid] = (started, profile, site)
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
        ended += 1
    if ended:
        events().tab_unloaded.emit()
    return ended


# Below this share of system memory available, auto saver switches on; it
# switches off again above RECOVER_SHARE, so it does not flap.
LOW_SHARE = 0.10
RECOVER_SHARE = 0.20
PRESSURE_POLL_MS = 10000


def system_memory():
    """(available, total) bytes from /proc/meminfo, or None."""
    fields = {}
    try:
        with open("/proc/meminfo") as stream:
            for line in stream:
                name, _, rest = line.partition(":")
                if name in ("MemAvailable", "MemTotal"):
                    fields[name] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    if "MemAvailable" not in fields or not fields.get("MemTotal"):
        return None
    return fields["MemAvailable"], fields["MemTotal"]


class Events(QObject):
    """What steed:memory refreshes for at once, rather than at its next
    look: a tab has finished unloading."""

    tab_unloaded = pyqtSignal()


_events = None


def events():
    global _events
    if _events is None:
        _events = Events()
    return _events


_monitor = None


def monitor():
    global _monitor
    if _monitor is None:
        _monitor = PressureMonitor()
    return _monitor


class PressureMonitor(QObject):
    """Polls system memory; `changed` fires when low memory starts or ends."""

    changed = pyqtSignal(bool)

    def __init__(self, reader=system_memory):
        super().__init__()
        self.reader = reader
        self.low = False
        self.share = None
        self.timer = QTimer(self)
        self.timer.setInterval(PRESSURE_POLL_MS)
        self.timer.timeout.connect(self.check)

    def start(self):
        if not self.timer.isActive():
            self.timer.start()
            self.check()

    def check(self):
        reading = self.reader()
        if reading is None:
            return
        available, total = reading
        self.share = available / total
        low = self.share < (RECOVER_SHARE if self.low else LOW_SHARE)
        if low != self.low:
            self.low = low
            self.changed.emit(low)
