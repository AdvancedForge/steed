"""Settings export and import: a profile's settings in one file, chosen by group.

Tools → Import and sync → Export settings… writes one JSON file holding the
groups you tick: Settings (every setting Settings and steed:config change by
name, and your search keywords), Style (this profile's colours, fonts and CSS,
and the layout's spacing, text size, sidebar and tabs), Shortcuts and menus
(your keyboard shortcuts, the toolbar, menu order and action panels),
Bookmarks, Site permissions (what each site may use, and per-site settings
such as zoom and JavaScript), the Extensions list (Chrome Web Store extensions
to install) and Watches and automations.

Import settings… reads a file and checks all of it before anything changes: a
damaged, cut-off or altered file is refused whole. It then lists each change
against what this profile has now and applies only the ones you tick. Imports
add and change; they never delete a bookmark, a shortcut or a site's choice.
Watches and automations arrive paused (they can run your agent).

Never in the file: passwords, passkeys, addresses and cards (Passwords →
Export makes its own file), keys and tokens (a setting whose name looks like
one is left out), history and cookies, what agents may do (their access,
sites and commands: a file must never grant an agent anything or name a
program to run), and Steed's own records (window size, tips seen).
"""

import json
import re
import time
from copy import deepcopy

from browser.incognito import is_private

KIND = "steed-settings"
VERSION = 1
MAX_BYTES = 4 << 20
GROUPS = {
    "settings": "Settings",
    "style": "Style",
    "shortcuts": "Shortcuts and menus",
    "bookmarks": "Bookmarks",
    "site_permissions": "Site permissions",
    "extensions": "Extensions list",
    "watches": "Watches and automations",
}
# The layout's parts, by the group they travel in.
STYLE_LAYOUT = {
    "sidebar": "Agent sidebar side and width",
    "density": "Spacing (density)",
    "text_size": "Browser text size",
    "tabs": "Tab strip",
}
MENU_LAYOUT = {
    "toolbar": "Toolbar buttons and their order",
    "menus": "Menu order",
    "panels": "Action panels",
}
MAX_ITEMS = 2000
MAX_SHORTCUTS = 400


def _text(value, most=400):
    return isinstance(value, str) and len(value) <= most


def _settings():
    """The settings a file may carry: those changed by name, never a secret."""
    from browser.settings import config_settings

    return {
        setting.key: setting
        for setting in config_settings.SETTINGS
        if setting.editable and not config_settings.secret(setting.key)
    }


# ----- Export ----------------------------------------------------------------


def _layout_parts(config, parts):
    from browser.look.layout_preferences import preferences_from_config

    layout = preferences_from_config(config).to_dict()["layout"]
    return {part: deepcopy(layout[part]) for part in parts}


def _profile_rules(registry, profile):
    """This profile's saved site permissions: its own and those for every profile."""
    key = registry.start_pages.profile_key(profile, create=False)
    found = []
    for rule in registry.site_permissions.rules():
        if rule["private"]:
            continue
        if rule["mode"] == "global" or (key and rule["key"] == key):
            found.append(
                {
                    "origin": rule["origin"],
                    "feature": rule["feature"],
                    "decision": rule.get("decision", "allow"),
                    "everywhere": rule["mode"] == "global",
                }
            )
    return found


def _profile_dir(registry, profile):
    config = registry.config
    if profile == "global":
        return config.config_dir / "global_profile"
    from browser.utils import get_profile_path

    return get_profile_path(config.profiles_dir, profile)


def _watch(watch):
    return {
        "url": watch["url"],
        "title": watch.get("title", ""),
        "instruction": watch.get("instruction", ""),
        "selector": watch.get("selector"),
        "every": watch.get("every", "hourly"),
        "then": watch.get("then", ""),
        "then_mode": watch.get("then_mode", "ask"),
    }


def _automation(item):
    from browser.automation import automations

    clean = automations.check(item)
    if clean["trigger"]["kind"] == "watch":
        # Watch ids are this computer's: it comes in to be run by hand.
        clean["trigger"] = {"kind": "manual"}
    return clean


def build(registry, profile, groups):
    """The file's contents for the chosen groups of profile."""
    if is_private(profile):
        raise ValueError("Switch to a regular profile to export its settings.")
    groups = [g for g in GROUPS if g in set(groups)]
    if not groups:
        raise ValueError("Tick at least one group to export.")
    from browser.extensions import extensions
    from browser.menus import shortcuts
    from browser.settings import config_settings

    config = registry.config
    found = {}
    if "settings" in groups:
        found["settings"] = {
            "values": {
                key: config_settings.current(config, setting)
                for key, setting in _settings().items()
            },
            "search_keywords": _keywords(config.get("search_keywords", {})),
        }
    if "style" in groups:
        found["style"] = {
            "page_style": registry.page_style.get(profile),
            "layout": _layout_parts(config, STYLE_LAYOUT),
        }
    if "shortcuts" in groups:
        found["shortcuts"] = {
            "shortcuts": shortcuts.overrides(config),
            "layout": _layout_parts(config, MENU_LAYOUT),
        }
    if "bookmarks" in groups:
        found["bookmarks"] = [
            {"url": b["url"], "title": b["title"], "folder": b.get("folder", "")}
            for b in registry.start_pages.state(profile)["bookmarks"]
        ]
    if "site_permissions" in groups:
        store = registry.site_settings(profile)
        found["site_permissions"] = {
            "permissions": _profile_rules(registry, profile),
            "sites": {host: dict(values) for host, values in store.sites.items()},
        }
    if "extensions" in groups:
        found["extensions"] = extensions.synced(_profile_dir(registry, profile))
    if "watches" in groups:
        found["watches"] = {
            "watches": [
                _watch(w) for w in registry.watches.list() if w["profile"] == profile
            ],
            "automations": [
                _automation(a)
                for a in registry.automations.list()
                if a["profile"] == profile
            ],
        }
    return {
        "kind": KIND,
        "version": VERSION,
        "exported": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "profile": profile,
        "groups": found,
    }


def dumps(document):
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


# ----- Reading a file: everything checked before anything changes ------------


def _keywords(raw):
    from browser.navigation import search_keywords

    found = {}
    for keyword, value in raw.items() if isinstance(raw, dict) else []:
        try:
            keyword, name, url = search_keywords.clean(keyword, *value)
        except (TypeError, ValueError):
            continue
        found[keyword] = [name, url]
    return found


def _read_settings(raw, left_out):
    from browser.navigation import search_keywords
    from browser.settings import config_settings

    if not isinstance(raw, dict) or not isinstance(raw.get("values", {}), dict):
        raise ValueError("Its settings are not a list of names and values.")
    known = _settings()
    values = {}
    for key, value in raw.get("values", {}).items():
        if key not in known:
            if not config_settings.secret(key):
                left_out.append(f"The setting {str(key)[:60]} (this Steed has none)")
            continue
        try:
            values[key] = config_settings.clean(key, value)
        except ValueError as error:
            raise ValueError(f"Setting {key}: {error}") from None
    keywords = {}
    raw_keywords = raw.get("search_keywords", {})
    if not isinstance(raw_keywords, dict) or len(raw_keywords) > MAX_ITEMS:
        raise ValueError("Its search keywords are not keywords.")
    for keyword, value in raw_keywords.items():
        try:
            keyword, name, url = search_keywords.clean(keyword, *value)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Search keyword {str(keyword)[:20]}: {error}") from None
        keywords[keyword] = [name, url]
    return {"values": values, "search_keywords": keywords}


def _read_layout(raw, parts):
    from browser.look.layout_format import parse_layout
    from browser.look.layout_preferences import default_appearance

    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - set(parts):
        raise ValueError("Its layout is not Steed's layout format.")
    layout = {**default_appearance(), **raw}
    document = json.dumps({"version": 3, "name": "Imported", "layout": layout})
    try:
        checked = parse_layout(document).appearance
    except ValueError as error:
        raise ValueError(f"Its layout: {error}") from None
    return {part: checked[part] for part in raw}


def _read_style(raw):
    from browser.look.page_style import DEFAULTS, LATER_SETTINGS, clean_style

    if not isinstance(raw, dict):
        raise ValueError("Its style is not Steed's style format.")
    found = {}
    if "page_style" in raw:
        value = raw["page_style"]
        if isinstance(value, dict) and set(DEFAULTS) - set(value) <= LATER_SETTINGS:
            value = {**deepcopy(DEFAULTS), **value}
        try:
            found["page_style"] = clean_style(value)
        except (ValueError, TypeError) as error:
            raise ValueError(f"Its style: {error}") from None
    found["layout"] = _read_layout(raw.get("layout"), STYLE_LAYOUT)
    return found


def _read_shortcuts(raw):
    from PyQt6.QtGui import QKeySequence

    from browser.menus import shortcuts

    if not isinstance(raw, dict) or not isinstance(raw.get("shortcuts", {}), dict):
        raise ValueError("Its shortcuts are not command names and keys.")
    found = {}
    keys = raw.get("shortcuts", {})
    if len(keys) > MAX_SHORTCUTS:
        raise ValueError("It has too many shortcuts.")
    for name, sequence in keys.items():
        if not _text(name, 100) or not name.strip() or not _text(sequence, 60):
            raise ValueError("Its shortcuts are not command names and keys.")
        portable = QKeySequence.SequenceFormat.PortableText
        if sequence and QKeySequence.fromString(sequence, portable).isEmpty():
            raise ValueError(f"The shortcut for {name} is not a key: {sequence}.")
        # By the command's id, as Steed keeps them (a file from before
        # commands had ids names them by label).
        found[shortcuts.saved_name(name)] = sequence
    return {
        "shortcuts": found,
        "layout": _read_layout(raw.get("layout"), MENU_LAYOUT),
    }


def _read_bookmarks(raw):
    from browser.bookmarks.bookmark_format import bookmark_name
    from browser.newtab.start_pages import web_url

    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        raise ValueError("Its bookmarks are not a list of bookmarks.")
    found = {}
    for number, item in enumerate(raw, 1):
        try:
            url = web_url(item["url"])
            title = bookmark_name(" ".join(str(item["title"]).split())[:200])
            folder = bookmark_name(item.get("folder", ""), optional=True)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"Bookmark {number}: {error}") from None
        found.setdefault(url, {"url": url, "title": title, "folder": folder})
    return list(found.values())


HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9-]{1,63})*$")


def _read_permissions(raw):
    from browser.agents.tasks.task_policy import origin_url
    from browser.profiles.site_permissions import DECISIONS, FEATURES
    from browser.profiles.site_settings import _valid

    if not isinstance(raw, dict):
        raise ValueError("Its site permissions are not Steed's format.")
    rules = raw.get("permissions", [])
    sites = raw.get("sites", {})
    if not isinstance(rules, list) or not isinstance(sites, dict):
        raise ValueError("Its site permissions are not Steed's format.")
    if len(rules) > 200 or len(sites) > MAX_ITEMS:
        raise ValueError("It has too many site permissions.")
    found = []
    for number, rule in enumerate(rules, 1):
        try:
            if set(rule) != {"origin", "feature", "decision", "everywhere"}:
                raise ValueError("unknown fields")
            if rule["feature"] not in FEATURES or rule["decision"] not in DECISIONS:
                raise ValueError("unknown permission")
            if type(rule["everywhere"]) is not bool:
                raise ValueError("unknown scope")
            if origin_url(rule["origin"]) != rule["origin"]:
                raise ValueError("not an exact site")
        except (ValueError, TypeError) as error:
            raise ValueError(f"Site permission {number}: {error}") from None
        found.append(dict(rule))
    checked = {}
    for host, values in sites.items():
        if (
            not isinstance(host, str)
            or not HOST.match(host)
            or not isinstance(values, dict)
            or not all(_valid(k, v) for k, v in values.items())
        ):
            raise ValueError(f"The settings for {str(host)[:60]} are not valid.")
        if values:
            checked[host] = dict(values)
    return {"permissions": found, "sites": checked}


def _read_extensions(raw):
    from browser.extensions.extensions import _STORE_ID

    if not isinstance(raw, dict) or len(raw) > 500:
        raise ValueError("Its extensions are not a list of extensions.")
    found = {}
    for key, value in raw.items():
        if (
            not _STORE_ID.match(str(key))
            or not isinstance(value, dict)
            or not _text(value.get("name"), 100)
            or not isinstance(value.get("enabled"), bool)
        ):
            raise ValueError(f"Extension {str(key)[:40]} is not a store extension.")
        found[key] = {"name": value["name"], "enabled": value["enabled"]}
    return found


def _read_watches(raw):
    from PyQt6.QtCore import QUrl

    from browser.watches.watches import INTERVALS, MAX_WATCHES, THEN_MODES

    if not isinstance(raw, dict):
        raise ValueError("Its watches are not Steed's format.")
    watches, automations = raw.get("watches", []), raw.get("automations", [])
    if not isinstance(watches, list) or not isinstance(automations, list):
        raise ValueError("Its watches are not Steed's format.")
    if len(watches) > MAX_WATCHES or len(automations) > 200:
        raise ValueError("It has too many watches or automations.")
    found = []
    for number, watch in enumerate(watches, 1):
        url = QUrl(watch.get("url", "")) if isinstance(watch, dict) else QUrl()
        if (
            url.scheme() not in ("http", "https")
            or not url.host()
            or watch.get("every") not in INTERVALS
            or watch.get("then_mode", "ask") not in THEN_MODES
            or not all(
                _text(watch.get(name, ""), 1000)
                for name in ("title", "instruction", "then")
            )
            or not (watch.get("selector") is None or _text(watch["selector"], 999))
        ):
            raise ValueError(f"Watch {number} is not a watch Steed can keep.")
        found.append(_watch(watch))
    checked = []
    for number, item in enumerate(automations, 1):
        try:
            checked.append(_automation(item))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise ValueError(f"Automation {number}: {error}") from None
    return {"watches": found, "automations": checked}


READERS = {
    "settings": _read_settings,
    "style": _read_style,
    "shortcuts": _read_shortcuts,
    "bookmarks": _read_bookmarks,
    "site_permissions": _read_permissions,
    "extensions": _read_extensions,
    "watches": _read_watches,
}


def read(data):
    """A settings file's contents, every part checked: {profile, exported,
    groups: {group: contents}, left_out: [text]}. ValueError, saying why,
    when any part is not right: then nothing in it may be applied."""
    if isinstance(data, bytes):
        if len(data) > MAX_BYTES:
            raise ValueError("That file is too big to be Steed's settings.")
        try:
            data = data.decode("utf-8")
        except UnicodeError:
            raise ValueError("That file is not Steed's settings.") from None
    if not isinstance(data, str) or len(data) > MAX_BYTES:
        raise ValueError("That file is too big to be Steed's settings.")
    try:
        raw = json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError(
            "That file is not Steed's settings, or it was cut off: nothing changed."
        ) from None
    if not isinstance(raw, dict) or raw.get("kind") != KIND:
        raise ValueError("That file is not Steed's settings.")
    if type(raw.get("version")) is not int or raw["version"] > VERSION:
        raise ValueError("Those settings are from a newer Steed; update Steed first.")
    groups = raw.get("groups")
    if not isinstance(groups, dict) or not groups:
        raise ValueError("That file holds no settings.")
    found = {
        "profile": str(raw.get("profile", ""))[:60],
        "exported": str(raw.get("exported", ""))[:40],
        "groups": {},
        "left_out": [],
    }
    for group, contents in groups.items():
        if group not in READERS:
            found["left_out"].append(f"{str(group)[:40]} (this Steed doesn't have it)")
            continue
        try:
            if group == "settings":
                found["groups"][group] = _read_settings(contents, found["left_out"])
            else:
                found["groups"][group] = READERS[group](contents)
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError(
                f"{GROUPS[group]} in that file are not right, so nothing changed: "
                f"{error}"
            ) from None
    if not found["groups"]:
        raise ValueError("Nothing in that file is a setting this Steed has.")
    return found


# ----- What would change -----------------------------------------------------


def _change(group, key, label, careful=False, detail=""):
    return {
        "id": f"{group}:{key}",
        "group": group,
        "label": label,
        "careful": careful,
        "detail": detail,
    }


def _style_detail(before, after):
    return ", ".join(
        key.replace("_", " ") for key in after if before.get(key) != after.get(key)
    )


def changes(registry, profile, found):
    """Each change the file would make here, in groups' order: {id, group,
    label, careful, detail}. careful ones (how agents work) start unticked."""
    from browser.extensions import extensions
    from browser.look.layout_preferences import preferences_from_config
    from browser.menus import shortcuts
    from browser.settings import config_settings

    config = registry.config
    groups = found["groups"]
    result = []
    if "settings" in groups:
        known = _settings()
        for key, value in groups["settings"]["values"].items():
            setting = known[key]
            now = config_settings.current(config, setting)
            if config_settings._same(now, value):
                continue
            name = config_settings.label(setting) or key
            result.append(
                _change(
                    "settings",
                    key,
                    f"{name}: {config_settings.shown(setting, now)} → "
                    f"{config_settings.shown(setting, value)}",
                    careful=setting.agents,
                    detail=setting.about,
                )
            )
        mine = _keywords(config.get("search_keywords", {}))
        for keyword, value in groups["settings"]["search_keywords"].items():
            if mine.get(keyword) != value:
                verb = "Change" if keyword in mine else "Add"
                result.append(
                    _change(
                        "settings",
                        "keyword:" + keyword,
                        f"{verb} search keyword “{keyword}”: {value[0]}",
                        detail=value[1],
                    )
                )
    layout = preferences_from_config(config).to_dict()["layout"]
    for group, parts in (("style", STYLE_LAYOUT), ("shortcuts", MENU_LAYOUT)):
        if group not in groups:
            continue
        if group == "style" and "page_style" in groups["style"]:
            before = registry.page_style.get(profile)
            after = groups["style"]["page_style"]
            if before != after:
                result.append(
                    _change(
                        "style",
                        "page_style",
                        "This profile's colours, fonts and page CSS",
                        detail="Changes: " + _style_detail(before, after),
                    )
                )
        if group == "shortcuts":
            mine = shortcuts.overrides(config)
            for name, keys in groups["shortcuts"]["shortcuts"].items():
                if mine.get(name) != keys:
                    now = mine.get(name, "Steed's own")
                    result.append(
                        _change(
                            "shortcuts",
                            "key:" + name,
                            f"Shortcut for {shortcuts.shown_name(name)}:"
                            f" {now or 'none'} → {keys or 'none'}",
                        )
                    )
        for part, value in groups[group]["layout"].items():
            if layout[part] != value:
                result.append(_change(group, "layout:" + part, parts[part]))
    if "bookmarks" in groups:
        mine = {b["url"]: b for b in registry.start_pages.state(profile)["bookmarks"]}
        for item in groups["bookmarks"]:
            here = mine.get(item["url"])
            where = f" in {item['folder']}" if item["folder"] else ""
            if here is None:
                label = f"Add bookmark “{item['title']}”{where}"
            elif (here["title"], here.get("folder", "")) != (
                item["title"],
                item["folder"],
            ):
                label = f"Change bookmark “{here['title']}” to “{item['title']}”{where}"
            else:
                continue
            result.append(_change("bookmarks", item["url"], label, detail=item["url"]))
    if "site_permissions" in groups:
        from browser.profiles.site_permissions import FEATURES

        have = {
            (r["origin"], r["feature"], r["decision"], r["everywhere"])
            for r in _profile_rules(registry, profile)
        }
        for rule in groups["site_permissions"]["permissions"]:
            if (
                tuple(rule[k] for k in ("origin", "feature", "decision", "everywhere"))
                in have
            ):
                continue
            verb = "Allow" if rule["decision"] == "allow" else "Block"
            scope = " (every profile)" if rule["everywhere"] else ""
            result.append(
                _change(
                    "site_permissions",
                    f"{rule['origin']}|{rule['feature']}",
                    f"{verb} {FEATURES[rule['feature']][0].lower()} for "
                    f"{rule['origin']}{scope}",
                )
            )
        store = registry.site_settings(profile)
        for host, values in groups["site_permissions"]["sites"].items():
            differs = {k: v for k, v in values.items() if store.get(host).get(k) != v}
            if differs:
                shown = ", ".join(
                    f"{k.replace('_', ' ')} {v}" for k, v in differs.items()
                )
                result.append(
                    _change("site_permissions", "site:" + host, f"{host}: {shown}")
                )
    if "extensions" in groups:
        mine = extensions.synced(_profile_dir(registry, profile))
        for key, value in groups["extensions"].items():
            here = mine.get(key)
            if here is None:
                label = f"Install extension “{value['name']}” from the Chrome Web Store"
            elif here["enabled"] != value["enabled"]:
                state = "on" if value["enabled"] else "off"
                label = f"Switch extension “{value['name']}” {state}"
            else:
                continue
            result.append(_change("extensions", key, label))
    if "watches" in groups:
        from browser.watches.watches import INTERVAL_LABELS

        mine = {
            (w["url"], w.get("instruction", ""))
            for w in registry.watches.list()
            if w["profile"] == profile
        }
        for index, watch in enumerate(groups["watches"]["watches"]):
            if (watch["url"], watch["instruction"]) in mine:
                continue
            every = INTERVAL_LABELS[watch["every"]].lower()
            result.append(
                _change(
                    "watches",
                    f"watch:{index}",
                    f"Watch “{watch['title'] or watch['url']}” ({every}), paused",
                    detail=watch["instruction"] or watch["url"],
                )
            )
        names = {
            a["name"] for a in registry.automations.list() if a["profile"] == profile
        }
        for index, item in enumerate(groups["watches"]["automations"]):
            if item["name"] in names:
                continue
            result.append(
                _change(
                    "watches",
                    f"automation:{index}",
                    f"Automation “{item['name']}”, paused",
                )
            )
    return result


# ----- Applying the ticked changes -------------------------------------------


def apply(registry, profile, found, chosen):
    """Apply the changes whose ids are in chosen; the settings ones are
    checked together first (a ValueError then changes nothing). Returns the
    labels of what changed."""
    from browser.extensions import extensions
    from browser.look.layout_preferences import (
        LayoutPreferences,
        preferences_from_config,
    )
    from browser.settings import config_settings

    if is_private(profile):
        raise ValueError("Switch to a regular profile to import settings into it.")
    chosen = set(chosen)
    picked = [c for c in changes(registry, profile, found) if c["id"] in chosen]
    if not picked:
        raise ValueError("Tick what to change.")
    config = registry.config
    groups = found["groups"]

    def keys(group, prefix=""):
        return [
            c["id"].split(":", 1)[1][len(prefix) :]
            for c in picked
            if c["group"] == group and c["id"].split(":", 1)[1].startswith(prefix)
        ]

    # Settings first, checked together with Settings' own rules.
    values = {
        key: groups["settings"]["values"][key]
        for key in keys("settings")
        if not key.startswith("keyword:")
    }
    if values:
        values = config_settings.validate(config, values)
    if values:
        config_settings.apply(registry, values)
    words = keys("settings", "keyword:")
    if words:
        custom = _keywords(config.get("search_keywords", {}))
        custom.update({w: groups["settings"]["search_keywords"][w] for w in words})
        config.set("search_keywords", custom)
    if "page_style" in keys("style"):
        registry.page_style.save(profile, groups["style"]["page_style"])
    parts = {
        **{p: groups["style"]["layout"][p] for p in keys("style", "layout:")},
        **{p: groups["shortcuts"]["layout"][p] for p in keys("shortcuts", "layout:")},
    }
    if parts:
        document = preferences_from_config(config).to_dict()
        document["layout"].update(deepcopy(parts))
        document["active"] = None
        registry.commit_layout(LayoutPreferences(document))
    names = keys("shortcuts", "key:")
    if names:
        _set_shortcuts(
            registry, {n: groups["shortcuts"]["shortcuts"][n] for n in names}
        )
    urls = set(keys("bookmarks"))
    if urls:
        pages = registry.start_pages
        for item in groups["bookmarks"]:
            if item["url"] in urls:
                pages.add_bookmark(
                    profile, item["url"], item["title"], folder=item["folder"]
                )
    picked_rules = set(keys("site_permissions"))
    if picked_rules:
        _set_permissions(registry, profile, groups["site_permissions"], picked_rules)
    ids = keys("extensions")
    if ids:
        directory = _profile_dir(registry, profile)
        wanted = extensions.synced(directory)
        wanted.update({i: groups["extensions"][i] for i in ids})
        extensions.set_synced(directory, wanted)
        registry.extensions.reconcile(profile)
    for key in keys("watches", "watch:"):
        watch = groups["watches"]["watches"][int(key)]
        added = registry.watches.add(
            watch["url"],
            profile,
            watch["title"],
            watch["instruction"],
            watch["selector"],
            every=watch["every"],
            then=watch["then"],
            then_mode=watch["then_mode"],
        )
        registry.watches.pause(added["id"])
    for key in keys("watches", "automation:"):
        added = registry.automations.add(
            groups["watches"]["automations"][int(key)], profile
        )
        registry.automations.pause(added["id"])
    return [c["label"] for c in picked]


def _set_shortcuts(registry, chosen):
    from PyQt6.QtWidgets import QApplication

    from browser.menus import shortcuts

    mine = shortcuts.overrides(registry.config)
    mine.update(chosen)
    registry.config.set("shortcuts", mine)
    for window in QApplication.topLevelWidgets():
        if hasattr(window, "_layout_menus") and not getattr(window, "_closing", True):
            shortcuts.apply(window)


def _set_permissions(registry, profile, contents, picked):
    key = registry.start_pages.profile_key(profile, create=True)
    for rule in contents["permissions"]:
        if f"{rule['origin']}|{rule['feature']}" in picked:
            registry.site_permissions.remember(
                rule["origin"],
                rule["feature"],
                "global" if rule["everywhere"] else "profile",
                key=key,
                profile=profile,
                decision=rule["decision"],
            )
    store = registry.site_settings(profile)
    for host, values in contents["sites"].items():
        if "site:" + host in picked:
            for name, value in values.items():
                store.set(host, name, value)
