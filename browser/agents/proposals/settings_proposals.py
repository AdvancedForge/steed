"""Agent-proposed changes to Steed's settings, applied only after review.

The person asks "make Ctrl+K open the command palette, add an 'mdn' search
keyword and hide that cookie banner on example.com". The agent proposes the
changes as one document: preferences (any setting steed:config lists, but
how Steed treats agents), keyboard shortcuts, search keywords,
ad-blocking rules and sites, and per-site settings (zoom, JavaScript,
autoplay, pop-ups). Steed checks it and shows every change as "now → after"
in a popup; only the person's Apply changes anything. A proposal grants no
access. Proposals are kept in memory.

The memory mode (memory_mode: saver, balanced or performance, as
steed:memory chooses it) and the window's layout go the same way: the
capabilities say what they are now, and a layout proposal names only the
values that change ({"tabs": {"vertical_width": 200}}), the rest staying as
the person has it (round 10: "200px-wide vertical tabs" came as a whole
layout from Steed's defaults, which would have undone their compact spacing).
"""

import json
import re
import time
from copy import deepcopy
from dataclasses import dataclass, field

from PyQt6.QtGui import QKeySequence

from browser.agents.guide import guide_notes
from browser.agents.tasks.ids import stable_id
from browser.agents.tasks.task_policy import TaskPermissionError
from browser.engine import memory_modes
from browser.incognito import is_private
from browser.look import look
from browser.navigation import search_keywords as keywords_module
from browser.privacy.ad_blocker import MAX_OWN_RULES, MAX_RULE_LENGTH, own_rules
from browser.profiles.site_settings import CHOICES as SITE_CHOICES
from browser.profiles.site_settings import DEFAULTS as SITE_DEFAULTS
from browser.profiles.site_settings import _valid as site_value_ok
from browser.settings import config_settings

MAX_CHANGES = 100
HOST = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)


# Settings are described once, for steed:config and for agents: what a
# proposal may set is every setting steed:config changes, with the same check,
# except how Steed treats agents (their access, their tools, what they cost),
# which stays with the person. memory_mode is steed:memory's mode, a preset
# over several of them.
MEMORY_MODE = "memory_mode"

# The layout's parts, in words, for the review.
LAYOUT_LABELS = {
    "toolbar.order": "Address bar order",
    "toolbar.hidden": "Hidden toolbar buttons",
    "menus.order": "Menu order",
    "sidebar.side": "Agent sidebar side",
    "sidebar.width": "Agent sidebar width",
    "density": "Density",
    "text_size": "Browser text",
    "panels": "Action panels",
}


def _leaves(value, path=()):
    """(path, value) for every value a nested object sets."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _leaves(item, path + (str(key),))
    else:
        yield path, value


def _merged(base, changes, path=()):
    """base with changes' values put in, keeping everything they don't name;
    ValueError for a name the layout doesn't have."""
    result = deepcopy(base)
    for key, value in changes.items():
        if key not in result:
            where = ".".join(path + (str(key),))
            raise ValueError(
                f"layout.{where} is not one of Steed's layout settings; "
                "settings.capabilities shows them under layout.now."
            )
        if isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merged(result[key], value, path + (key,))
        else:
            result[key] = deepcopy(value)
    return result


def _layout_label(path):
    from browser.look.tab_appearance import LABELS as TAB_LABELS

    if len(path) == 2 and path[0] == "tabs":
        return TAB_LABELS.get(path[1], path[1].replace("_", " "))
    key = ".".join(path)
    return LAYOUT_LABELS.get(key, key.replace("_", " ").replace(".", ": "))


def _layout_value(path, value):
    from browser.look.tab_appearance import VALUE_LABELS

    if isinstance(value, bool):
        return "on" if value else "off"
    if path and path[-1] in ("width", "vertical_width") and type(value) is int:
        return f"{value} px"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or "(none)"
    if isinstance(value, str):
        return VALUE_LABELS.get(value, value.replace("_", " "))
    return str(value)


def _at(value, path):
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value


# How Steed treats agents themselves stays with the person (steed:config
# marks those settings; access levels and approve-everything are not
# preferences at all). Every other setting can be proposed; one that weakens
# security or privacy is marked in the review.
AGENT_SETTINGS = frozenset(s.key for s in config_settings.SETTINGS if s.agents)
WEAKENS = {
    "safe_browsing": False,
    "https_first": False,
    "strip_tracking": False,
    "resist_fingerprinting": False,
    "remember_pages": True,
    "secure_dns": "off",
    "global_cookie_sharing_mode": "all_profiles",
    "block_third_party_cookies": False,
}


def weakens(key, value):
    if key in ("user_agent_override", "cookie_banner_skip"):
        return bool(value)
    if key in ("cookie_banners", "cookie_banners_agents"):
        return value == "accept"
    if key == "global_cookie_sharing_mode":
        return value in ("on_switch", "all_profiles")  # Sharing at all.
    return key in WEAKENS and WEAKENS[key] == value


def not_proposable(setting):
    """Why an agent may not propose a setting, or ""."""
    if setting.key == guide_notes.KEY:
        # Guidance, never permission: proposed with the whole new text, which
        # the person reads in the review before anything is saved.
        return ""
    if setting.agents:
        return (
            f"{setting.key} decides how Steed treats agents: only the person "
            "changes it."
        )
    if not setting.editable:
        found = config_settings.link(setting)
        return f"{setting.key} is changed in {found['where'] if found else 'its page'}."
    return ""


def proposable():
    """Every preference a proposal may set: its label for the review, by key."""
    found = {MEMORY_MODE: "Memory mode"}
    for setting in config_settings.SETTINGS:
        if not not_proposable(setting):
            found[setting.key] = config_settings.label(setting) or setting.key
    return found


def _preference(key, value):
    """A proposed value, checked as steed:config checks it."""
    if key == MEMORY_MODE:
        if value not in memory_modes.MODES:
            raise ValueError("memory_mode is one of: saver, balanced, performance.")
        return value
    setting = config_settings.described(key)
    if setting is None or setting.record:
        raise ValueError(
            f"{str(key)[:80]!r} is not one of Steed's settings; find it with "
            "settings.capabilities and search."
        )
    reason = not_proposable(setting)
    if reason:
        raise ValueError(reason)
    if key == guide_notes.KEY:
        return _notes(value)
    return config_settings.clean(key, value)


# How an agent proposes the person's notes for agents (Settings → Agents).
NOTES_HOW = (
    "preferences {agent_guide_notes: {topic: its whole new text}}, naming only "
    'the topics that change ("" removes one). Agents read each note with the '
    "guide's section for its topic (everywhere: with every section); the "
    "person reads the whole text before it is saved. Guidance, never permission."
)


def _notes(value):
    """Proposed notes for agents, {topic: whole new text}, checked."""
    if not isinstance(value, dict) or not value:
        raise ValueError(
            "agent_guide_notes is {topic: its whole new text}, naming only the "
            'topics that change ("" removes one).'
        )
    return {topic: guide_notes.clean(topic, text) for topic, text in value.items()}


def _sequence(value):
    """A portable shortcut, "" for none; or ValueError."""
    if value == "":
        return ""
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Write shortcuts like Ctrl+Shift+K.")
    sequence = QKeySequence(value)
    text = sequence.toString(QKeySequence.SequenceFormat.PortableText)
    if sequence.isEmpty() or sequence.count() != 1 or not text:
        raise ValueError(f"{value!r} is not a shortcut Steed understands.")
    return text


def check(document):
    """A cleaned proposal, or ValueError saying what is wrong."""
    allowed = {
        "summary",
        "preferences",
        "shortcuts",
        "search_keywords",
        "blocking",
        "sites",
        "layout",
        "style",
    }
    if not isinstance(document, dict) or set(document) - allowed:
        raise ValueError(
            "Use only summary, preferences, shortcuts, search_keywords, "
            "blocking, sites, layout and style."
        )
    # Style's own values (the page card, glass, bars, accent…), the
    # profile's: only what changes, like {"lumen": {"card_radius": 18}}.
    style = look.check(document.get("style"))
    layout = document.get("layout", {})
    if not isinstance(layout, dict):
        raise ValueError(
            'layout names only what changes, like {"tabs": {"vertical_width": 200}}.'
        )
    summary = " ".join(str(document.get("summary", "")).split())[:300]
    preferences = document.get("preferences", {})
    if not isinstance(preferences, dict):
        raise ValueError("preferences is an object of setting: value.")
    preferences = {key: _preference(key, value) for key, value in preferences.items()}
    shortcuts = {}
    raw = document.get("shortcuts", {})
    if not isinstance(raw, dict):
        raise ValueError("shortcuts is an object of command name: shortcut.")
    for name, value in raw.items():
        if not isinstance(name, str) or not 1 <= len(name) <= 80:
            raise ValueError("Name commands as the menus do.")
        shortcuts[name] = _sequence(value)
    if len(set(v for v in shortcuts.values() if v)) != len(
        [v for v in shortcuts.values() if v]
    ):
        raise ValueError("Give each shortcut to one command only.")
    search = document.get("search_keywords", {})
    if not isinstance(search, dict) or set(search) - {"add", "remove"}:
        raise ValueError('search_keywords has "add" and "remove".')
    added = {}
    for keyword, value in (search.get("add") or {}).items():
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError('Add keywords as {"mdn": ["MDN", "https://…{q}"]}.')
        keyword, name, url = keywords_module.clean(keyword, *value)
        added[keyword] = [name, url]
    removed = [str(k).strip().lower() for k in search.get("remove") or []]
    blocking = document.get("blocking", {})
    lists = ("add_rules", "remove_rules", "allow_sites", "block_sites")
    if not isinstance(blocking, dict) or set(blocking) - set(lists):
        raise ValueError("blocking has " + ", ".join(lists) + ".")
    cleaned_blocking = {}
    for key in lists:
        values = blocking.get(key) or []
        if not isinstance(values, list):
            raise ValueError(f"blocking.{key} is a list.")
        if key.endswith("rules"):
            for rule in values:
                if (
                    not isinstance(rule, str)
                    or not rule.strip()
                    or len(rule) > MAX_RULE_LENGTH
                    or "\n" in rule
                ):
                    raise ValueError("Write each blocking rule on its own line.")
            cleaned_blocking[key] = [rule.strip() for rule in values]
        else:
            hosts = [str(h).strip().lower().lstrip(".") for h in values]
            if not all(HOST.match(h) for h in hosts):
                raise ValueError("Name sites by host, like example.com.")
            cleaned_blocking[key] = hosts
    sites = document.get("sites", {})
    if not isinstance(sites, dict):
        raise ValueError("sites is an object of host: settings.")
    cleaned_sites = {}
    for host, settings in sites.items():
        host = str(host).strip().lower()
        if not HOST.match(host) or not isinstance(settings, dict):
            raise ValueError("Name sites by host, like example.com.")
        for key, value in settings.items():
            if (
                key not in SITE_DEFAULTS
                # Yours alone: forgetting a site, and the frames you let use
                # their cookies when they asked.
                or key in ("forget", "storage_access")
                or not site_value_ok(key, value)
            ):
                raise ValueError(f"{value!r} is not a valid {key} for {host}.")
        cleaned_sites[host] = dict(settings)
    changes = (
        len(preferences)
        + (len(list(_leaves(layout))) if layout else 0)
        + len(style)
        + len(shortcuts)
        + len(added)
        + len(removed)
        + sum(len(v) for v in cleaned_blocking.values())
        + sum(len(v) for v in cleaned_sites.values())
    )
    if not changes:
        raise ValueError("The proposal changes nothing.")
    if changes > MAX_CHANGES:
        raise ValueError(f"Propose at most {MAX_CHANGES} changes at once.")
    return {
        "summary": summary,
        "preferences": dict(preferences),
        "shortcuts": shortcuts,
        "search_keywords": {"add": added, "remove": removed},
        "blocking": cleaned_blocking,
        "sites": cleaned_sites,
        "layout": deepcopy(layout),
        "style": look.nested(style),
    }


@dataclass(frozen=True)
class SettingsProposal:
    task_id: str
    request_id: str
    document: dict = field(default_factory=dict)
    state: str = "awaiting_approval"

    @property
    def request_key(self):
        return "settings:" + self.task_id + ":" + self.request_id


# Settings a search returns at once.
MOST_FOUND = 15


def _brief(value):
    """A value as an agent reads it; a long structured one in a few words."""
    if isinstance(value, (dict, list)) and len(json.dumps(value)) > 600:
        return f"{len(value)} entries (too long to show here)"
    return value


def _show(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value) if value not in ("", None) else "(none)"


class SettingsProposals:
    def __init__(self, service):
        self.service = service
        self.requests = {}  # (task, request id) -> dict

    @property
    def config(self):
        return self.service.profiles.config

    def profile(self):
        """The profile a proposal's Style and site changes are for unless
        the person chooses another: the one the last-used window shows."""
        window = self._window()
        manager = getattr(window, "profile_manager", None)
        name = getattr(manager, "current_profile_name", None)
        return name if isinstance(name, str) and not is_private(name) else "global"

    def _window(self):
        registry = self.service.profiles
        owner = getattr(registry, "last_active_owner", None) or next(
            iter(getattr(registry, "owners", ()) or ()), None
        )
        return owner.parent() if owner is not None else None

    def capabilities(self, setting=None, search=None):
        """What may be proposed: with setting (a name) or search (words),
        just those settings, each with its type, choices or range, default
        and description (as steed:config lists them); else every setting's
        value now, the layout, shortcuts, keywords, blocking and sites."""
        if setting is not None or search is not None:
            return self.settings_found(setting, search)
        from browser.menus import shortcuts

        window = self._window()
        commands = {}
        if window is not None:
            # Yours by the commands' English labels (agents are told
            # Steed in English, whatever language its menus show).
            mine = shortcuts.named(
                window, shortcuts.overrides(self.config), english=True
            )
            commands = {
                name: mine.get(name, "") or ", ".join(shortcuts._defaults(action))
                for name, action in shortcuts.commands(window, english=True)
            }
        return {
            # Each setting an agent may propose, as it is now; its type,
            # choices, default and description come with setting or search.
            "preferences": {
                key: memory_modes.mode(self.config)
                if key == MEMORY_MODE
                # Whole with setting=agent_guide_notes.
                else _brief(guide_notes.notes(self.config))
                if key == guide_notes.KEY
                else config_settings.current(
                    self.config, config_settings.described(key)
                )
                for key in proposable()
            },
            "settings_help": "Pass setting (a name) or search (words) for a "
            "setting's type, choices or range, default and description.",
            "layout": self.layout_capabilities(),
            # Style's own values for the profile in use (its page card,
            # glass, bars, accent…): what each can be, and what it is now.
            "style": {
                "now": look.nested(look.now(self.service.profiles, self.profile())),
                "values": {
                    ".".join(path): (
                        f"{field.kind} {field.spec[0]} to {field.spec[1]}"
                        if field.kind == "int"
                        else "one of " + ", ".join(field.spec)
                        if field.kind == "choice"
                        else field.kind
                    )
                    + (f": {field.about}" if field.about else "")
                    for path, field in look.STYLE.items()
                },
            },
            "shortcuts": commands,
            "search_keywords": {
                keyword: name
                for keyword, (name, _) in keywords_module.keywords(self.config).items()
            },
            "blocking": {
                "own_rules": len(own_rules(self.config)),
                "rule_limit": MAX_OWN_RULES,
                "syntax": "EasyList/Adblock Plus: ||ads.example^ blocks, "
                "example.com##.selector hides, @@||example.com^ allows.",
            },
            "sites": {
                key: list(values)
                for key, values in SITE_CHOICES.items()
                if key != "forget"
            }
            | {"zoom": "0.25 to 5.0"},
            "example": {
                "summary": "Palette on Ctrl+K, an MDN keyword, no cookie banner",
                "shortcuts": {"Command palette…": "Ctrl+K"},
                "search_keywords": {
                    "add": {
                        "mdn": ["MDN", "https://developer.mozilla.org/search?q={q}"]
                    }
                },
                "blocking": {"add_rules": ["example.com##.cookie-banner"]},
                "sites": {"example.com": {"zoom": 1.25}},
                "request_id": "settings-1",
            },
            "notes": "The person sees every change as now → after and must press "
            "Apply. Any setting steed:config lists can be proposed except how "
            "Steed treats agents; "
            "a change that weakens security or privacy is marked in the review. "
            "memory_mode is steed:memory's mode (custom: the person set its "
            'parts one by one). layout names only what changes ({"tabs": '
            '{"vertical_width": 200}, "density": "compact"}); everything else '
            "stays as layout.now shows it. style names only Style's values that "
            'change ({"lumen": {"card_radius": 18}, "glass": true}), for the '
            "profile in use unless the person chooses another; your own CSS and "
            "theme colours are proposed with steed_start_page_propose.",
        }

    def settings_found(self, name=None, words=None):
        """One setting by name, or those matching words (at most MOST_FOUND),
        as steed:config describes them; never a secret or Steed's records."""
        if name is not None:
            if name == MEMORY_MODE:
                return {"settings": [self._memory_row()]}
            setting = config_settings.described(name)
            if setting is None or setting.record:
                raise ValueError(
                    f"{name[:80]!r} is not one of Steed's settings; try search."
                )
            return {"settings": [self._agent_row(setting)]}
        rows = [
            (setting, config_settings.row(self.config, setting))
            for setting in config_settings.SETTINGS
        ]
        found = [
            self._agent_row(setting, row)
            for setting, row in rows
            if config_settings.matches(row, words or "")
        ]
        memory = self._memory_row()
        if config_settings.matches(
            {
                "key": MEMORY_MODE,
                "about": memory["about"],
                "choices": memory["choices"],
            },
            words or "",
        ):
            found.insert(0, memory)
        result = {"settings": found[:MOST_FOUND], "found": len(found)}
        if len(found) > MOST_FOUND:
            result["more"] = "Narrow the search to see the rest."
        return result

    def _agent_row(self, setting, row=None):
        """A setting as an agent reads it: short, with what it may propose."""
        row = row or config_settings.row(self.config, setting)
        found = {
            "name": setting.key,
            "type": row["type"],
            "now": _brief(row["value"]),
            "default": _brief(row["default"]),
            "about": setting.about,
        }
        for key in ("label", "choices", "range", "restart"):
            if row.get(key):
                found[key] = row[key]
        if row["link"]:
            found["where"] = row["link"]["where"]
        reason = not_proposable(setting)
        if reason:
            found["proposable"] = False
            found["why"] = reason
        if setting.key in WEAKENS:
            found["weakens_when"] = WEAKENS[setting.key]
        if setting.key == guide_notes.KEY:
            found.update(
                now=guide_notes.notes(self.config),
                topics=list(guide_notes.NOTE_TOPICS),
                most=guide_notes.MOST,
                propose=NOTES_HOW,
            )
        return found

    def _memory_row(self):
        return {
            "name": MEMORY_MODE,
            "type": "choice",
            "now": memory_modes.mode(self.config),
            "default": memory_modes.DEFAULT_MODE,
            "about": "steed:memory's mode, a preset over the memory settings "
            "(custom: they were set one by one).",
            "choices": [[m, memory_modes.MODE_LABELS[m]] for m in memory_modes.MODES],
        }

    def layout_capabilities(self):
        """The window's layout now, and the values each part takes."""
        from browser.look.layout_components import TEXT_SIZES
        from browser.look.layout_preferences import (
            DENSITIES,
            SIDEBAR_SIDES,
            SIDEBAR_WIDTH_RANGE,
            TOOLBAR_ITEMS,
            TOOLBAR_ORDER,
        )
        from browser.look.tab_appearance import capabilities as tab_capabilities

        tabs = tab_capabilities()
        tabs.pop("default", None)
        return {
            "now": self._layout_now().to_dict()["layout"],
            "values": {
                "tabs": tabs,
                "density": list(DENSITIES),
                "text_size": list(TEXT_SIZES),
                "sidebar": {
                    "side": list(SIDEBAR_SIDES),
                    "width": list(SIDEBAR_WIDTH_RANGE),
                },
                "toolbar": {
                    "order": list(TOOLBAR_ORDER),
                    "hidden": list(TOOLBAR_ITEMS),
                },
            },
        }

    def _layout_now(self):
        from browser.look.layout_preferences import preferences_from_config

        return preferences_from_config(self.config)

    def _layout_after(self, changes, current=None):
        """(before, after): the layout now, and with only these values
        changed; ValueError when one isn't Steed's to take."""
        from browser.look.layout_format import parse_layout

        current = current if current is not None else self._layout_now()
        before = current.to_dict()["layout"]
        after = _merged(before, changes)
        parse_layout(json.dumps({"version": 3, "name": "Agent", "layout": after}))
        return before, after

    def changes(self, document):
        """Every change as (area, what, now, after), for the review."""
        from browser.menus import shortcuts

        rows = []
        labels = proposable()
        for key, value in document["preferences"].items():
            if key == MEMORY_MODE:
                rows.append(
                    (
                        "Setting",
                        labels[key],
                        memory_modes.MODE_LABELS[memory_modes.mode(self.config)],
                        memory_modes.MODE_LABELS[value],
                    )
                )
                continue
            if key == guide_notes.KEY:
                rows += self._note_rows(value)
                continue
            setting = config_settings.described(key)
            rows.append(
                (
                    "Setting",
                    labels.get(key, key)
                    + (" (weakens security or privacy)" if weakens(key, value) else ""),
                    config_settings.shown(
                        setting, config_settings.current(self.config, setting)
                    ),
                    config_settings.shown(setting, value),
                )
            )
        style = look.flat(document.get("style"))
        if style:
            rows += [
                ("Style", *row)
                for row in look.rows(self.service.profiles, self.profile(), style)
            ]
        if document.get("layout"):
            before, after = self._layout_after(document["layout"])
            for path, _ in _leaves(document["layout"]):
                rows.append(
                    (
                        "Layout",
                        _layout_label(path),
                        _layout_value(path, _at(before, path)),
                        _layout_value(path, _at(after, path)),
                    )
                )
        window = self._window()
        mine = shortcuts.overrides(self.config)
        if window is not None:  # Under the names the menus show now.
            mine = shortcuts.named(window, mine)
        for name, value in document["shortcuts"].items():
            if window is not None:
                name = shortcuts.command_name(window, name)
            rows.append(
                ("Shortcut", name, _show(mine.get(name, "(Steed's own)")), _show(value))
            )
        current = keywords_module.keywords(self.config)
        for keyword, (name, url) in document["search_keywords"]["add"].items():
            before = current.get(keyword)
            rows.append(
                (
                    "Search keyword",
                    keyword,
                    f"{before[0]}" if before else "(none)",
                    f"{name}: {url}",
                )
            )
        for keyword in document["search_keywords"]["remove"]:
            rows.append(("Search keyword", keyword, "kept", "removed"))
        labels = {
            "add_rules": ("Blocking rule", "(none)", "added"),
            "remove_rules": ("Blocking rule", "kept", "removed"),
            "allow_sites": ("Blocking on", "on", "off for this site"),
            "block_sites": ("Blocking on", "off for this site", "on"),
        }
        for key, values in document["blocking"].items():
            area, now, after = labels[key]
            rows += [(area, value, now, after) for value in values]
        for host, settings in document["sites"].items():
            for key, value in settings.items():
                rows.append(("Site " + host, key, "", _show(value)))
        return rows

    def _note_rows(self, changes):
        """Each note for agents a proposal changes, its whole text now and
        after (the review shows the new one in full below its table)."""
        now = guide_notes.notes(self.config)
        return [
            (
                "Notes for agents",
                guide_notes.LABELS[topic],
                now.get(topic) or "(none)",
                text or "(removed)",
            )
            for topic, text in changes.items()
        ]

    def propose(self, task_id, request_id, document):
        self.service._usable()
        self.service._active(task_id)
        if not stable_id(request_id):
            raise ValueError("Invalid request ID")
        cleaned = check(document)
        if cleaned["layout"]:
            self._layout_after(cleaned["layout"])
        settings = {
            k: v
            for k, v in cleaned["preferences"].items()
            if k not in (MEMORY_MODE, guide_notes.KEY)
        }
        if settings:
            # The same checks as Settings and steed:config, on the settings
            # as they would be (a search address, a DNS server, a rules file).
            config_settings.validate(self.config, settings)
        key = (task_id, request_id)
        if key in self.requests:
            entry = self.requests[key]
            if entry["document"] != cleaned:
                raise ValueError("Request ID is already bound to a different proposal")
            return self._receipt(entry)
        pending = [
            e
            for (t, _), e in self.requests.items()
            if t == task_id and e["state"] == "awaiting_approval"
        ]
        if len(pending) >= 3:
            raise TaskPermissionError("settings_proposal_limit")
        entry = {
            "task_id": task_id,
            "request_id": request_id,
            "document": cleaned,
            "state": "awaiting_approval",
            "created": time.time(),
        }
        self.requests[key] = entry
        self.service.store.record_event(
            task_id,
            "settings.requested",
            {"request_id": request_id, "changes": len(self.changes(cleaned))},
        )
        self.service.changed.emit()
        return self._receipt(entry)

    def _receipt(self, entry):
        receipt = {"request_id": entry["request_id"], "state": entry["state"]}
        if entry.get("skipped"):
            receipt["skipped"] = entry["skipped"]
        return receipt

    def status(self, task_id, request_id):
        self.service._usable()
        entry = self.requests.get((task_id, request_id))
        if entry is None:
            raise KeyError("Settings proposal does not belong to this task")
        return self._receipt(entry)

    def pending(self, task_id):
        return [
            SettingsProposal(task_id, e["request_id"], e["document"], e["state"])
            for (task, _), e in self.requests.items()
            if task == task_id and e["state"] == "awaiting_approval"
        ]

    def resolve(self, task_id, request_id, *, approve=False, profile=None):
        """Trusted UI only. profile: whose per-site settings change."""
        entry = self.requests.get((task_id, request_id))
        if entry is None or entry["state"] != "awaiting_approval":
            raise ValueError("This proposal is no longer waiting.")
        if approve:
            entry["skipped"] = self._apply(entry["document"], profile)
        entry["state"] = "applied" if approve else "denied"
        self.service.store.record_event(
            task_id, "settings." + entry["state"], {"request_id": request_id}
        )
        self.service.changed.emit()
        return self._receipt(entry)

    def _apply(self, document, profile):
        """Apply a reviewed proposal; returns what could not be applied."""
        from browser.menus import shortcuts

        skipped = []
        config, registry = self.config, self.service.profiles
        preferences = dict(document["preferences"])
        mode = preferences.pop(MEMORY_MODE, None)
        notes = preferences.pop(guide_notes.KEY, None)
        if notes:
            # Into the notes as they are now: the topics it names, nothing else.
            try:
                guide_notes.save(config, notes)
            except (ValueError, OSError) as error:
                skipped.append(f"notes for agents: {error}")
        if preferences:
            # As steed:config applies a change (dark_mode with Style's
            # Theme, ad blocking's lists…); every window follows below.
            config_settings.apply(registry, preferences, self._window(), refresh=False)
        if mode is not None:
            memory_modes.apply_mode(config, mode)
        style = look.flat(document.get("style"))
        if style:
            # Before the layout: a personality sets the density, which a
            # density named in the layout then overrides.
            try:
                skipped += look.apply(registry, profile or self.profile(), style)
            except (ValueError, OSError) as error:
                skipped.append(f"style: {error}")
        if document.get("layout"):
            skipped += self._apply_layout(document["layout"])
        window = self._window()
        if document["shortcuts"]:
            # A command named by its label (in any case) or its id.
            for name, value in document["shortcuts"].items():
                if window is not None and shortcuts.find(window, name) is not None:
                    shortcuts.change(window, name, value)
                else:
                    skipped.append(f"shortcut for {name!r}: no such command")
        search = document["search_keywords"]
        if search["add"] or search["remove"]:
            custom = dict(config.get("search_keywords", {}) or {})
            custom.update(search["add"])
            for keyword in search["remove"]:
                custom.pop(keyword, None)
            config.set("search_keywords", custom)
        blocking = document["blocking"]
        if any(blocking.values()):
            rules = [
                r
                for r in own_rules(config)
                if r not in blocking.get("remove_rules", [])
            ]
            rules += [r for r in blocking.get("add_rules", []) if r not in rules]
            if len(rules) > MAX_OWN_RULES:
                skipped.append("blocking rules past the limit")
                rules = rules[:MAX_OWN_RULES]
            exceptions = set(config.get("adblock_exceptions", []) or [])
            exceptions |= set(blocking.get("allow_sites", []))
            exceptions -= set(blocking.get("block_sites", []))
            config.update(
                {"adblock_rules": rules, "adblock_exceptions": sorted(exceptions)}
            )
            blocker = getattr(registry, "adblock", None)
            if blocker is not None:
                blocker.refresh_settings()
                blocker.refresh_rules()
        if document["sites"]:
            settings = registry.site_settings(profile) if profile else None
            if settings is None:
                skipped.append("site settings: choose a profile")
            else:
                for host, values in document["sites"].items():
                    for key, value in values.items():
                        settings.set(host, key, value)
        for owner in list(getattr(registry, "owners", ()) or ()):
            refresh = getattr(owner, "refresh_settings", None)
            if refresh is not None:
                try:
                    refresh()
                except (OSError, RuntimeError, ValueError):
                    skipped.append("some engine settings until Steed restarts")
        changed = getattr(registry, "settings_changed", None)
        if changed is not None:
            changed.emit()
        return skipped

    def _apply_layout(self, changes):
        """Put the reviewed layout values in, keeping the rest of the
        window's layout as it is now; what couldn't be, in words."""
        from browser.look.layout_preferences import LayoutPreferences

        commit = getattr(self.service.profiles, "commit_layout", None)
        if commit is None:
            return ["layout: not available here"]
        try:
            current = self._layout_now()
            _, after = self._layout_after(changes, current)
            whole = current.to_dict()
            whole["layout"], whole["active"] = after, None
            commit(LayoutPreferences(whole), base=current)
        except ValueError as error:
            return [f"layout: {error}"]
        return []

    def cancel_task(self, task_id, *, interrupted=False):
        for key in [k for k in self.requests if k[0] == task_id]:
            self.requests.pop(key)["state"] = "cancelled"
