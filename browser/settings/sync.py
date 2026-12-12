"""Sync between computers through a folder you choose (Tools → Import and Sync → Sync…).

Each computer writes its own file, <folder>/steed-sync/device-<id>.json, and
reads the others'; a folder kept in step by Syncthing, Nextcloud, Dropbox or a
USB stick carries them. Nothing goes to a Steed server.

What syncs is ticked kind by kind (KINDS; sync_kinds). Every item (a bookmark
by address, a saved group, a reading-list page by address, a search keyword, a
Chrome Web Store extension by id, a setting by name, a part of a profile's
Style, a login by site and username) is a record with the
time it last changed; deleting one leaves a dated marker. Merging keeps each
item's newest record, so changes and deletions on any computer reach the
others. On a computer's first sync its items count as oldest, so they never
overwrite newer changes made elsewhere. Markers older than 90 days are dropped.
A deletion never beats a change it didn't see (keep_changes), and each such
conflict, and each item removed here because another computer deleted it, is
listed in Sync… (sync_state.json), a removed bookmark with Put back.

Profiles sync by name, between profiles that exist on both computers; incognito
never syncs. Open tabs are not merged: each computer writes the pages it has
open, and the others list them under Tabs from other devices. Passwords,
passkeys, addresses and cards sync only with a sync passphrase: each
profile's are sealed with a key stretched from it (Argon2id, then
XSalsa20-Poly1305), so the folder holds no readable password, and a computer
syncs them only while that profile's vault is unlocked.
"""

import base64
import hashlib
import hmac
import json
import secrets
import socket
import time
from pathlib import Path

import nacl.exceptions
import nacl.pwhash
import nacl.secret
from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from browser.bookmarks.reading_list import ReadingList, _entry
from browser.extensions import extensions
from browser.i18n import N_
from browser.incognito import is_private
from browser.navigation import search_keywords
from browser.passwords.password_vault import MEMLIMIT, OPSLIMIT, VaultError, master_key
from browser.tabs.tab_manager import _saved_group
from browser.utils import load_json, save_json

VERSION = 1
FOLDER = "steed-sync"
KEY_FILE = "passwords.json"
TOMBSTONE_SECONDS = 90 * 24 * 3600
MAX_FILE_BYTES = 64 << 20
PERIOD_MS = 5 * 60 * 1000
SETTLE_MS = 5000
KEYRING_ATTRIBUTES = {"application": "steed", "purpose": "sync-passwords"}
CHECK = b"steed sync passphrase"
# What can sync, each ticked by you in Sync…. Those that synced before there
# was a choice start ticked; newer ones wait for your tick.
KINDS = {
    "bookmarks": "Bookmarks",
    "saved_groups": "Saved tab groups",
    "reading_list": "Reading list",
    "search_keywords": "Search keywords",
    "extensions": "Extensions from the Chrome Web Store",
    "settings": "Settings",
    "style": "Style (each profile's colours, fonts and CSS)",
    "tabs": "Open tabs (listed on the others under Tabs from other devices)",
    "history": N_("History (sealed with your sync passphrase)"),
}
DEFAULT_KINDS = (
    "bookmarks",
    "saved_groups",
    "reading_list",
    "search_keywords",
    "extensions",
)


def chosen_kinds(config):
    """The kinds you ticked (Steed's choice until you tick any)."""
    raw = config.get("sync_kinds")
    if not isinstance(raw, list):
        return set(DEFAULT_KINDS)
    return {kind for kind in raw if kind in KINDS}


# ------------------------------------------------------------- merging records


def _valid(record):
    return (
        isinstance(record, dict)
        and isinstance(record.get("m"), (int, float))
        and "d" in record
    )


def own_records(previous, local, now, *, first=False, known=()):
    """This computer's records: unchanged items keep their time, changes get now.

    previous is what this computer wrote last time. On its first sync it has
    none, and items another computer already knows get time 0, so the other
    computer's version (or deletion) wins."""
    records = {}
    for key, data in local.items():
        old = previous.get(key)
        if _valid(old) and old["d"] == data:
            records[key] = old
        else:
            stale = first and key in known
            records[key] = {"m": 0.0 if stale else now, "d": data}
    for key, old in previous.items():
        if key not in local and _valid(old):
            records[key] = old if old["d"] is None else {"m": now, "d": None}
    return records


def merge(sources, now):
    """The newest record of each item from [(device, records), ...]."""
    best = {}
    for device, records in sources:
        for key, record in records.items() if isinstance(records, dict) else []:
            if not isinstance(key, str) or not _valid(record):
                continue
            rank = (float(record["m"]), device)
            if key not in best or rank > best[key][0]:
                best[key] = (rank, record)
    return {
        key: record
        for key, (_, record) in best.items()
        if record["d"] is not None or now - record["m"] < TOMBSTONE_SECONDS
    }


def items(records, clean):
    """key -> data of the live records whose data is still valid."""
    found = {}
    for key, record in records.items():
        if record["d"] is not None:
            data = clean(record["d"])
            if data is not None:
                found[key] = data
    return found


SEALED = ("passwords", "passkeys", "addresses", "cards")


def keep_changes(local, records, seen, theirs, merged, now, first):
    """A deletion never silently beats a change it didn't see (as Chrome's and
    Firefox's sync keep a changed bookmark another computer deleted):

    - an item here that another computer deleted is kept when it changed here
      since the last sync, or when this computer syncs it for the first time
      ("deleted there");
    - an item deleted here that another computer changed since is kept, as
      that computer has it ("deleted here").

    merged is changed in place. Returns the conflicts: {key, kept (its data),
    other (device), how}, how "both" when two computers changed one item
    (the later change is kept, kept None when it is the other's)."""
    found = []
    for key in set(records) | set(merged):
        ours, best, before = records.get(key), merged.get(key), seen.get(key)
        # What other computers changed since this one last synced (a
        # computer that hasn't synced since shows older records: not changes).
        unseen = [
            (dev, record)
            for dev, recs in theirs
            for record in [_dict(recs).get(key)]
            if _valid(record)
            and record != before
            and (not _valid(before) or record["m"] > before["m"])
        ]
        changed_here = _valid(ours) and ours != before and ours["m"] == now
        other = next((dev for dev, r in unseen if r["d"] is None), None)
        if key in local and (best is None or best["d"] is None):
            # Changed here after this computer saw the deletion (put back, or
            # added again): that is newer, whatever the other clock says.
            seen_it = best is not None and best == before
            if first or (changed_here and (other is not None or seen_it)):
                stamp = max(now, best["m"] + 0.001 if best else now)
                merged[key] = {"m": stamp, "d": local[key]}
                if first or other is not None:
                    found.append(
                        {
                            "key": key,
                            "kept": local[key],
                            "other": other,
                            "how": "deleted there",
                        }
                    )
        elif key in local and changed_here and best == ours and other is not None:
            # Changed here after another computer deleted it: the change is
            # newer and stays; said all the same.
            found.append(
                {"key": key, "kept": local[key], "other": other, "how": "deleted there"}
            )
        elif changed_here and ours["d"] is None and _valid(before) and before["d"]:
            live = [(dev, r) for dev, r in unseen if r["d"] is not None]
            if live:
                dev, record = max(live, key=lambda pair: pair[1]["m"])
                merged[key] = {"m": now, "d": record["d"]}
                found.append(
                    {
                        "key": key,
                        "kept": record["d"],
                        "other": dev,
                        "how": "deleted here",
                    }
                )
        elif changed_here and ours["d"] is not None and best is not None:
            rivals = [
                (dev, r)
                for dev, r in unseen
                if r["d"] is not None and r["d"] != ours["d"]
            ]
            if rivals:
                dev, _ = max(rivals, key=lambda pair: pair[1]["m"])
                found.append(
                    {
                        "key": key,
                        "kept": best["d"],
                        "other": dev,
                        "how": "both",
                        "here": best == ours,
                    }
                )
    return found


def conflict_text(found, item, other, first=False):
    """A conflict in a line, as Sync… shows it."""
    if found["how"] == "deleted there":
        if first:
            return f"{item} had been deleted on {other}; kept here, as this computer had it."
        return f"{item} was deleted on {other} but changed here: kept."
    if found["how"] == "deleted here":
        return f"{item} was deleted here but changed on {other}: kept {other}'s."
    whose = "this computer's" if found.get("here") else f"{other}'s"
    return f"{item} was changed here and on {other}: kept {whose}, the later change."


def describe_item(key, data):
    """An item as people know it: a bookmark's title, a group's name…"""
    if isinstance(data, dict):
        for field in ("title", "name", "username"):
            if isinstance(data.get(field), str) and data[field]:
                return data[field][:80]
    return str(key)[:80]


# ------------------------------------------------------- what each item looks like


def _bookmark(data):
    if (
        isinstance(data, dict)
        and isinstance(data.get("url"), str)
        and isinstance(data.get("title"), str)
        and isinstance(data.get("folder", ""), str)
    ):
        return {"url": data["url"], "title": data["title"], "folder": data["folder"]}
    return None


def _extension(data):
    if (
        isinstance(data, dict)
        and isinstance(data.get("name"), str)
        and isinstance(data.get("enabled"), bool)
    ):
        return {"name": data["name"][:100], "enabled": data["enabled"]}
    return None


def _keyword(data):
    try:
        _, name, url = search_keywords.clean("k", *data)
    except (TypeError, ValueError):
        return None
    return [name, url]


def _login(data):
    names = ("origin", "username", "password", "title", "totp", "notes")
    if not isinstance(data, dict) or not all(
        isinstance(data.get(name), str) for name in names
    ):
        return None
    if not all(isinstance(data.get(n), (int, float)) for n in ("created", "updated")):
        return None
    return {
        **{name: data[name] for name in names},
        **{n: float(data[n]) for n in ("created", "updated")},
    }


def _passkey(data):
    from browser.passwords.password_vault import _passkey as clean

    record = clean({**data, "last_used": 0.0}) if isinstance(data, dict) else None
    if record is not None:
        record.pop("last_used")  # Each computer keeps its own.
    return record


class Collection:
    """One kind of item in one place: read() and write() its key -> data."""

    def __init__(self, read, write, clean):
        self.read, self.write, self.clean = read, write, clean


def profile_collections(registry, name, directory):
    """Bookmarks, saved groups and the reading list of one profile."""
    pages = registry.start_pages
    groups_file = directory / "saved_groups.json"
    reading = ReadingList(directory)

    def read_groups():
        raw = load_json(groups_file, [])
        found = [_saved_group(item) for item in raw] if isinstance(raw, list) else []
        return {group["group_id"]: group for group in found if group is not None}

    def write_extensions(found):
        # Store extensions to have; the profile, if open, installs them now.
        extensions.set_synced(directory, found)
        registry.extensions.reconcile(name)

    def write_groups(groups):
        ordered = sorted(groups.values(), key=lambda g: g["saved_at"], reverse=True)
        save_json(groups_file, ordered)

    return {
        "bookmarks": Collection(
            lambda: {b["url"]: _bookmark(b) for b in pages.state(name)["bookmarks"]},
            lambda found: pages.replace_bookmarks(name, list(found.values())),
            _bookmark,
        ),
        "saved_groups": Collection(read_groups, write_groups, _saved_group),
        "reading_list": Collection(
            lambda: {entry["url"]: entry for entry in reading.entries()},
            lambda found: reading.replace_all(list(found.values())),
            _entry,
        ),
        "extensions": Collection(
            lambda: extensions.synced(directory),
            lambda found: write_extensions(found),
            _extension,
        ),
    }


# Settings that belong to one computer stay on it: where its files are, how it
# uses its memory and graphics, its dictation engine and system voice.
DEVICE_PAGES = {"memory", "dictation"}
DEVICE_SETTINGS = {
    "download_dir",
    "cookie_banner_rules_file",
    "link_rules_file",
    "read_aloud_system_voice",
    "embeddings_service",
    "embeddings_model",
}


def syncable_settings():
    """The settings that sync: changed by name, never a secret, not one
    computer's own."""
    from browser.settings import config_settings

    return {
        setting.key: setting
        for setting in config_settings.SETTINGS
        if setting.editable
        and not config_settings.secret(setting.key)
        and setting.page not in DEVICE_PAGES
        and setting.key not in DEVICE_SETTINGS
    }


def settings_collection(registry):
    """Each setting is an item; a value from elsewhere is checked as Settings
    checks yours, and one this Steed can't take is left as it is."""
    from browser.settings import config_settings

    config = registry.config
    known = syncable_settings()

    def read():
        return {key: config_settings.current(config, s) for key, s in known.items()}

    def write(found):
        here = read()
        changes = {}
        for key, value in found.items():
            if key in known and not config_settings._same(here[key], value):
                try:
                    changes[key] = config_settings.clean(key, value)
                except ValueError:
                    continue
        if not changes:
            return
        try:
            changes = config_settings.validate(config, changes)
        except ValueError:
            # Settings' rules across settings (secure DNS needs a server…):
            # each that passes alone.
            kept = {}
            for key, value in changes.items():
                try:
                    kept.update(config_settings.validate(config, {key: value}))
                except ValueError:
                    continue
            changes = kept
        if changes:
            config_settings.apply(registry, changes)

    return Collection(read, write, lambda data: data)


def style_collection(registry, name):
    """A profile's Style, each part (accent, CSS, theme…) an item."""
    from browser.look.page_style import DEFAULTS, clean_style

    styles = registry.page_style

    def read():
        value = styles.get(name)
        return {key: value[key] for key in DEFAULTS}

    def write(found):
        value = styles.get(name)
        changed = {**value, **{k: v for k, v in found.items() if k in DEFAULTS}}
        try:
            changed = clean_style(changed)
        except (ValueError, TypeError):
            return
        if changed != value:
            styles.save(name, changed)

    return Collection(read, write, lambda data: data)


def keyword_collection(config):
    def read():
        custom = config.get("search_keywords", {})
        return {
            key: _keyword(value)
            for key, value in (custom.items() if isinstance(custom, dict) else [])
            if _keyword(value) is not None
        }

    return Collection(
        read, lambda found: config.set("search_keywords", dict(found)), _keyword
    )


# ------------------------------------------------------------------ passwords


class SyncKey:
    """The key that seals synced passwords: in the system keyring, or memory."""

    def __init__(self, keyring=True):
        self.keyring = keyring
        self._key = None

    def _collection(self):
        import secretstorage

        connection = secretstorage.dbus_init()
        collection = secretstorage.get_default_collection(connection)
        if collection.is_locked():
            collection.unlock()
        return collection

    def get(self):
        if self._key is None and self.keyring:
            try:
                found = list(self._collection().search_items(KEYRING_ATTRIBUTES))
                if found:
                    key = base64.b64decode(found[0].get_secret())
                    if len(key) == nacl.secret.SecretBox.KEY_SIZE:
                        self._key = key
            except Exception:
                pass
        return self._key

    def store(self, key):
        self._key = key
        if self.keyring:
            try:
                collection = self._collection()
                for item in collection.search_items(KEYRING_ATTRIBUTES):
                    item.delete()
                collection.create_item(
                    "Steed sync passphrase key",
                    KEYRING_ATTRIBUTES,
                    base64.b64encode(key),
                )
            except Exception:
                pass  # Kept for this session only.

    def forget(self):
        self._key = None
        if self.keyring:
            try:
                for item in self._collection().search_items(KEYRING_ATTRIBUTES):
                    item.delete()
            except Exception:
                pass


def passphrase_key(folder, passphrase, opslimit=OPSLIMIT, memlimit=MEMLIMIT):
    """The sealing key from a passphrase, checked against the folder's.

    The first computer to set one writes the salt and a sealed check value to
    <folder>/steed-sync/passwords.json; the others must use the same one."""
    if len(passphrase) < 8:
        raise VaultError("Choose a sync passphrase of at least 8 characters.")
    path = Path(folder) / FOLDER / KEY_FILE
    header = load_json(path, {})
    if header:
        try:
            salt = base64.b64decode(header["salt"])
            opslimit, memlimit = int(header["opslimit"]), int(header["memlimit"])
            check = base64.b64decode(header["check"])
        except (KeyError, TypeError, ValueError):
            raise VaultError("The sync folder's passphrase file is damaged.") from None
        key = master_key(passphrase, salt, opslimit, memlimit)
        try:
            if nacl.secret.SecretBox(key).decrypt(check) != CHECK:
                raise nacl.exceptions.CryptoError
        except nacl.exceptions.CryptoError:
            raise VaultError(
                "That is not the passphrase the other computers use."
            ) from None
        return key
    salt = secrets.token_bytes(nacl.pwhash.argon2id.SALTBYTES)
    key = master_key(passphrase, salt, opslimit, memlimit)
    check = nacl.secret.SecretBox(key).encrypt(CHECK)
    save_json(
        path,
        {
            "version": VERSION,
            "salt": base64.b64encode(salt).decode(),
            "opslimit": opslimit,
            "memlimit": memlimit,
            "check": base64.b64encode(bytes(check)).decode(),
        },
    )
    return key


def seal(key, records):
    raw = json.dumps(records).encode()
    return base64.b64encode(bytes(nacl.secret.SecretBox(key).encrypt(raw))).decode()


def unseal(key, sealed):
    """The records in a sealed passwords section, or None if it will not open."""
    try:
        raw = nacl.secret.SecretBox(key).decrypt(base64.b64decode(sealed))
        records = json.loads(raw)
    except (nacl.exceptions.CryptoError, TypeError, ValueError):
        return None
    return records if isinstance(records, dict) else None


def _logins_of(vault):
    return Collection(
        vault.synced_logins,
        lambda found: vault.replace_synced(list(found.values())),
        _login,
    )


def _autofill(kind):
    def clean(data):
        from browser.passwords.password_vault import _autofill_record

        record = (
            _autofill_record(kind, {**data, "id": ""})
            if isinstance(data, dict)
            else None
        )
        if record is None:
            return None
        for name in ("id", "last_used"):
            record.pop(name)  # Each computer keeps its own.
        return record

    def of(vault):
        return Collection(
            lambda: vault.synced_autofill(kind),
            lambda found: vault.replace_synced_autofill(kind, list(found.values())),
            clean,
        )

    return of


def _passkeys_of(vault):
    return Collection(
        vault.synced_passkeys,
        lambda found: vault.replace_synced_passkeys(list(found.values())),
        _passkey,
    )


# ------------------------------------------------------------------ history

# How far back history syncs, in days (Sync… or steed:config's
# sync_history_days), and how many pages a profile's history sends at most:
# each computer's file is read whole, so it stays small.
HISTORY_DAYS = 30
MAX_HISTORY = 5000


def history_days(config):
    value = config.get("sync_history_days", HISTORY_DAYS)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return HISTORY_DAYS
    return max(1, min(365, int(value)))


def _history_record(url, record):
    """A page's record from another computer, if this Steed would keep it:
    an address its history takes as it is, the time of its last visit and
    its title then (or, deleted, None)."""
    from browser.history.browsing_history import BrowsingHistory

    if not _valid(record) or not isinstance(url, str):
        return False
    if record["d"] is not None and not (
        isinstance(record["d"], dict) and isinstance(record["d"].get("title"), str)
    ):
        return False
    entry = BrowsingHistory._entry(url, "")
    return entry is not None and entry.url == url


def history_records(history, cutoff, most=MAX_HISTORY):
    """A profile's pages visited since cutoff (the latest most), each a
    record whose time is its last visit: so the latest visit anywhere wins,
    and a deletion made after it."""
    recent = sorted(
        (entry for entry in history.entries() if entry.time >= cutoff),
        key=lambda entry: entry.time,
        reverse=True,
    )[:most]
    return {e.url: {"m": e.time, "d": {"title": e.title}} for e in recent}


def merge_history(
    device, local, mine, theirs, now, cutoff, most=MAX_HISTORY, deleted=None
):
    """History's records after this sync: each page's latest event on any
    computer, a visit or a deletion, by when it happened. A page this
    computer sent before and no longer has was deleted here (a dated
    marker, dated when you deleted it: deleted(address) gives the time the
    service noted, or None; else now), unless it only grew too old to send. Not
    two changes to tell apart, so no conflicts: a page visited after it was
    deleted elsewhere stays, and one deleted after its last visit goes
    everywhere."""
    records = dict(local)
    floor = cutoff
    if len(local) >= most:
        floor = max(floor, min(record["m"] for record in local.values()))
    for url, old in _dict(mine).items():
        if url in records or not _history_record(url, old):
            continue
        if old["d"] is None:
            records[url] = old  # Deleted before: carried.
        elif old["m"] >= floor:
            # Deleted here since: when you deleted it, if that was noted.
            when = deleted(url) if callable(deleted) else None
            if isinstance(when, bool) or not isinstance(when, (int, float)):
                when = now
            records[url] = {"m": min(max(float(when), old["m"]), now), "d": None}
    theirs = [
        (dev, {u: r for u, r in _dict(found).items() if _history_record(u, r)})
        for dev, found in theirs
    ]
    merged = merge([(device, records), *theirs], now)
    live = sorted(
        (r["m"], u)
        for u, r in merged.items()
        if r["d"] is not None and r["m"] >= cutoff
    )[-most:]
    gone = sorted((r["m"], u) for u, r in merged.items() if r["d"] is None)[-most:]
    return {u: merged[u] for _, u in live + gone}


def apply_history(history, merged, cutoff):
    """Bring this computer's history in step with merged: pages visited
    elsewhere since, and deletions made elsewhere after a page's last visit
    here. Whether anything changed."""
    current = {entry.url: entry for entry in history.entries()}
    visits, removed = {}, []
    for url, record in merged.items():
        here = current.get(url)
        if record["d"] is None:
            if here is not None and here.time <= record["m"]:
                removed.append(url)
        elif record["m"] >= cutoff and (here is None or here.time < record["m"]):
            visits[url] = (record["m"], record["d"]["title"])
    if visits or removed:
        history.merge_synced(visits, removed)
    return bool(visits or removed)


# ------------------------------------------------------- tabs on other computers

MAX_TAB_WINDOWS = 20
MAX_TABS = 500


def _tab(item):
    """A tab as other computers see it: a web page's address and title."""
    if not isinstance(item, dict):
        return None
    url, title = item.get("url"), item.get("title")
    if not isinstance(url, str) or len(url) > 4096:
        return None
    if not url.lower().startswith(("https://", "http://")):
        return None  # Steed's pages and files are this computer's.
    title = " ".join(title.split())[:200] if isinstance(title, str) else ""
    return {"url": url, "title": title}


def tab_windows(raw):
    """Windows of tabs, checked and bounded: [[{url, title}]]."""
    windows, count = [], 0
    for window in raw[:MAX_TAB_WINDOWS] if isinstance(raw, list) else []:
        tabs = [t for t in map(_tab, window if isinstance(window, list) else []) if t]
        tabs = tabs[: max(0, MAX_TABS - count)]
        count += len(tabs)
        if tabs:
            windows.append(tabs)
    return windows


def open_tabs(directory):
    """A profile's windows open now in this Steed (not those kept for later)."""
    from browser.tabs.tab_manager import _OPEN, NOT_LIVE

    windows = _OPEN.get(str(Path(directory) / "tabs.json"), {})
    return tab_windows(
        [
            [{"url": s.url, "title": s.title} for s in states]
            for key, states in list(windows.items())
            if not key.startswith(NOT_LIVE)
        ]
    )


def other_tabs(folder, device, profile):
    """The other computers' open tabs in this profile, the latest first:
    [{device, name, written, windows}]."""
    found = []
    for path in device_files(folder):
        data = read_device(path)
        if data is None or data["device"] == device:
            continue
        windows = tab_windows(_dict(data.get("tabs")).get(profile))
        if windows:
            written = data.get("written")
            found.append(
                {
                    "device": data["device"],
                    "name": str(data.get("name") or "Another computer")[:60],
                    "written": float(written)
                    if isinstance(written, (int, float))
                    else 0.0,
                    "windows": windows,
                }
            )
    found.sort(key=lambda entry: entry["written"], reverse=True)
    return found


# ----------------------------------------------------------------- one sync


def device_files(folder):
    return sorted((Path(folder) / FOLDER).glob("device-*.json"))


def read_device(path):
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not (
        isinstance(data, dict)
        and data.get("version") == VERSION
        and isinstance(data.get("device"), str)
    ):
        return None
    return data


def sync_folder(
    folder, device, name, sources, *, key=None, now=None, history_days=HISTORY_DAYS
):
    """Merge this computer's items with the other computers' files.

    sources: {"global": {kind: Collection}, "profiles": {profile: {kind:
    Collection}}, "vaults": {profile: vault or None}, "tabs": {profile:
    windows open here}, when open tabs sync, "history": {profile:
    BrowsingHistory}, when history syncs (sealed with key, as passwords
    are), "history_deleted": {profile: function(address) giving when you
    deleted it, or None}}.
    Returns a summary; its "history_synced" lists the profiles whose history
    merged."""
    now = time.time() if now is None else now
    folder = Path(folder)
    if not folder.is_dir():
        raise OSError(f"The sync folder {folder} is not available.")
    own_path = folder / FOLDER / f"device-{device}.json"
    previous = read_device(own_path) if own_path.exists() else None
    previous = previous or {}
    others = [
        data
        for path in device_files(folder)
        if path != own_path
        for data in [read_device(path)]
        if data is not None and data["device"] != device
    ]
    changed, conflicts, removed, history_synced = [], [], [], []
    names = {d["device"]: str(d.get("name") or "another computer")[:60] for d in others}

    def one(label, collection, mine, theirs, where=(None, "")):
        # Never synced here before: local items count as oldest.
        local = collection.read()
        first = not isinstance(mine, dict)
        known = {key for _, records in theirs for key in _dict(records)}
        records = own_records(_dict(mine), local, now, first=first, known=known)
        merged = merge([(device, records), *theirs], now)
        profile, kind = where
        sealed = kind in SEALED
        for found in keep_changes(
            local, records, _dict(mine), theirs, merged, now, first
        ):
            other = names.get(found["other"], "another computer")
            item = (
                "An item"
                if sealed
                else f"“{describe_item(found['key'], found['kept'])}”"
            )
            conflicts.append(
                {
                    "profile": profile,
                    "kind": kind,
                    "text": conflict_text(found, item, other, first),
                }
            )
        result = items(merged, collection.clean)
        for key in [] if sealed else sorted(local.keys() - result.keys()):
            by = next(
                (d for d, recs in theirs if _dict(recs).get(key) == merged.get(key)),
                None,
            )
            removed.append(
                {
                    "profile": profile,
                    "kind": kind,
                    "item": describe_item(key, local[key]),
                    "data": local[key] if kind == "bookmarks" else None,
                    "by": names.get(by, "another computer"),
                }
            )
        if result != local:
            collection.write(result)
            changed.append(label)
        return merged

    out = {"version": VERSION, "device": device, "name": name, "written": now}
    out["global"] = {}
    for kind, collection in sources.get("global", {}).items():
        mine = _dict(previous.get("global")).get(kind)
        theirs = [
            (d["device"], d.get("global", {}).get(kind, {}))
            for d in others
            if isinstance(d.get("global"), dict)
        ]
        out["global"][kind] = one(kind, collection, mine, theirs, (None, kind))
    out["profiles"] = {}
    old_profiles = _dict(previous.get("profiles"))
    for profile, collections in sources.get("profiles", {}).items():
        section = out["profiles"][profile] = {}
        mine_all = _dict(old_profiles.get(profile))
        theirs_all = [
            (d["device"], _dict(_dict(d.get("profiles")).get(profile))) for d in others
        ]
        for kind, collection in collections.items():
            theirs = [(dev, _dict(s.get(kind))) for dev, s in theirs_all]
            section[kind] = one(
                f"{profile}: {kind}",
                collection,
                mine_all.get(kind),
                theirs,
                (profile, kind),
            )
        vault = sources.get("vaults", {}).get(profile)
        for kind, collection in (
            ("passwords", _logins_of),
            ("passkeys", _passkeys_of),
            ("addresses", _autofill("addresses")),
            ("cards", _autofill("cards")),
        ):
            sealed = mine_all.get(kind)
            if key is None or vault is None or not vault.unlocked:
                if isinstance(sealed, str):
                    section[kind] = sealed  # Carried until it can be opened.
                continue
            mine = unseal(key, sealed) if isinstance(sealed, str) else None
            theirs = []
            for dev, s in theirs_all:
                if isinstance(s.get(kind), str):
                    opened = unseal(key, s[kind])
                    if opened is not None:
                        theirs.append((dev, opened))
            merged = one(
                f"{profile}: {kind}", collection(vault), mine, theirs, (profile, kind)
            )
            # Sealing again would differ (a new nonce); keep it while unchanged.
            section[kind] = sealed if merged == mine else seal(key, merged)
        history = sources.get("history", {}).get(profile)
        sealed = mine_all.get("history")
        if history is not None and key is None:
            if isinstance(sealed, str):
                section["history"] = sealed  # Carried until it can be opened.
        elif history is not None:
            mine = unseal(key, sealed) if isinstance(sealed, str) else None
            theirs = []
            for dev, s in theirs_all:
                if isinstance(s.get("history"), str):
                    opened = unseal(key, s["history"])
                    if opened is not None:
                        theirs.append((dev, opened))
            cutoff = now - history_days * 24 * 3600
            local = history_records(history, cutoff)
            deleted = _dict(sources.get("history_deleted")).get(profile)
            merged = merge_history(
                device, local, mine, theirs, now, cutoff, deleted=deleted
            )
            if apply_history(history, merged, cutoff):
                changed.append(f"{profile}: history")
            section["history"] = sealed if merged == mine else seal(key, merged)
            history_synced.append(profile)
    if "tabs" in sources:
        # Not merged: each computer says what it has open.
        tabs = {p: tab_windows(w) for p, w in sources["tabs"].items()}
        out["tabs"] = {p: w for p, w in tabs.items() if w}
    if {**out, "written": None} != {**previous, "written": None}:
        save_json(own_path, out)
    return {
        "changed": changed,
        "devices": [d.get("name", "") for d in others],
        "conflicts": conflicts,
        "removed": removed,
        "history_synced": history_synced,
    }


def _dict(value):
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------- the service


STATE_FILE = "sync_state.json"
MAX_EVENTS = 50
# While history syncs, each page you delete from it is noted with when you
# deleted it (<config>/sync_history_deleted.json) until a sync carries the
# deletion: one made while the folder was out of reach, or Steed closed, then
# counts from when you made it, so a visit made elsewhere since still wins.
# Nothing is noted while history doesn't sync (DeletionNotes).
DELETIONS_FILE = "sync_history_deleted.json"
MAX_DELETIONS = 10000


def _deletion_key(salt, url):
    return hmac.new(salt, url.encode("utf-8"), hashlib.sha256).hexdigest()


class DeletionNotes:
    """When you deleted pages from history, until a sync carries it: a file
    of {"salt", "profiles": {profile: {key: when}}}, each page by a keyed
    hash of its address (HMAC-SHA256 with the file's own random salt, made
    when the file is first written), never the address or its title: the
    file doesn't say what you deleted, and another Steed's file hashes the
    same address otherwise. Sync finds a page's time by hashing the
    addresses it sent before (lookups). The file goes once it is empty."""

    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        """(salt or None, {profile: {key: when}})."""
        raw = load_json(self.path, {}) if self.path.exists() else {}
        raw = raw if isinstance(raw, dict) else {}
        try:
            salt = base64.b64decode(raw.get("salt", ""), validate=True)
        except (TypeError, ValueError):
            salt = b""
        found = {}
        for profile, pages in _dict(raw.get("profiles")).items():
            kept = {
                key: float(when)
                for key, when in _dict(pages).items()
                if isinstance(key, str)
                and len(key) == 64
                and isinstance(when, (int, float))
                and not isinstance(when, bool)
            }
            if isinstance(profile, str) and kept:
                found[profile] = kept
        return (salt if len(salt) == 32 else None), found

    def _write(self, salt, found):
        found = {profile: pages for profile, pages in found.items() if pages}
        try:
            if found and salt:
                save_json(
                    self.path,
                    {
                        "version": VERSION,
                        "salt": base64.b64encode(salt).decode(),
                        "profiles": found,
                    },
                )
            else:
                self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def note(self, profile, urls, now):
        """These pages of a profile were deleted now."""
        salt, found = self.read()
        if salt is None:
            salt, found = secrets.token_bytes(32), {}
        pages = found.setdefault(profile, {})
        for url in urls:
            if isinstance(url, str):
                key = _deletion_key(salt, url)
                pages.pop(key, None)
                pages[key] = now
        # Only what a sync can still use: newer than the markers it keeps.
        for name, noted in found.items():
            recent = [(k, t) for k, t in noted.items() if now - t < TOMBSTONE_SECONDS]
            found[name] = dict(recent[-MAX_DELETIONS:])
        self._write(salt, found)

    @staticmethod
    def lookups(salt, found):
        """{profile: function(address) giving when you deleted it, or None}."""
        if salt is None:
            return {}
        return {
            profile: lambda url, pages=pages: pages.get(_deletion_key(salt, url))
            for profile, pages in found.items()
        }

    def forget(self, carried, profiles, existing):
        """A sync merged these profiles' history: the deletions it carried
        (carried, as read() gave them) need no note any more (one made since
        stays), nor do those of a profile that is no longer there."""
        salt, found = self.read()
        found = {p: pages for p, pages in found.items() if p in existing}
        for profile in profiles:
            pages = found.get(profile, {})
            for key, when in carried.get(profile, {}).items():
                if pages.get(key) == when:
                    del pages[key]
        self._write(salt, found)

    def drop(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


# What Sync… calls each kind in what it says sync did.
LABELS = {
    **KINDS,
    "passwords": "Passwords",
    "passkeys": "Passkeys",
    "addresses": "Addresses",
    "cards": "Cards",
}


def _event(item):
    if not (
        isinstance(item, dict)
        and isinstance(item.get("text"), str)
        and isinstance(item.get("time"), (int, float))
    ):
        return None
    bookmark = _bookmark(item.get("bookmark")) if item.get("bookmark") else None
    profile = item.get("profile")
    return {
        "time": float(item["time"]),
        "text": item["text"][:300],
        "profile": profile if isinstance(profile, str) else None,
        "bookmark": bookmark,
    }


class SyncService(QObject):
    """Syncs on start, every few minutes and soon after bookmarks change."""

    synced = pyqtSignal(str)

    def __init__(self, registry, key=None):
        super().__init__(registry)
        self.registry = registry
        self.config = registry.config
        self.key = key or SyncKey()
        self.notes = DeletionNotes(self.config.config_dir / DELETIONS_FILE)
        self.status = "Not set up."
        self.last = None
        self.timer = QTimer(self)
        self.timer.setInterval(PERIOD_MS)
        self.timer.timeout.connect(self.run)
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.setInterval(SETTLE_MS)
        self.settle.timeout.connect(self.run)
        self._running = False
        registry.start_pages.changed.connect(lambda _: self.soon())
        registry.passwords.changed.connect(lambda _: self.soon())
        registry.extensions.changed.connect(lambda _: self.soon())
        registry.settings_changed.connect(self.soon)
        registry.page_style.changed.connect(self.soon)
        registry.history_deleted.connect(self._history_deleted)
        self.configure()

    @property
    def folder(self):
        value = str(self.config.get("sync_folder", "") or "").strip()
        return Path(value).expanduser() if value else None

    def device(self):
        device = self.config.get("sync_device", "")
        if not (isinstance(device, str) and len(device) == 32):
            device = secrets.token_hex(16)
            self.config.set("sync_device", device)
        return device

    def configure(self):
        """Start or stop syncing after the folder setting changes."""
        self._drop_deletions()
        if self.folder is None:
            self.timer.stop()
            self.settle.stop()
            self.status = "Not set up."
        else:
            self.status = self.last_synced() or "Not synced yet."
            self.timer.start()
            self.settle.start()

    def soon(self):
        if self.folder is not None and not self._running:
            self.settle.start()

    def set_folder(self, folder):
        self.config.set("sync_folder", str(folder) if folder else "")
        self.configure()

    def set_passphrase(self, passphrase, passwords=True):
        """Check (or create) the folder's passphrase and keep its key; with
        passwords, passwords sync from now on (history, when ticked, is
        sealed with the same key)."""
        if self.folder is None:
            raise VaultError("Choose a sync folder first.")
        self.key.store(passphrase_key(self.folder, passphrase))
        if passwords:
            self.config.set("sync_passwords", True)

    def sealing(self):
        """Whether anything needs the passphrase's key: passwords, or history."""
        return bool(self.config.get("sync_passwords", False)) or (
            "history" in chosen_kinds(self.config)
        )

    def stop_passwords(self):
        self.config.set("sync_passwords", False)
        if not self.sealing():
            self.key.forget()

    def set_kinds(self, kinds):
        """Sync only these; an unticked kind neither leaves nor reaches here."""
        self.config.set("sync_kinds", [k for k in KINDS if k in set(kinds)])
        if not self.sealing():
            self.key.forget()
        self._drop_deletions()
        self.soon()

    def history_waits(self):
        """History is ticked, but there is no passphrase to seal it with."""
        return "history" in chosen_kinds(self.config) and self.key.get() is None

    def history_syncs(self):
        """History is ticked, with a folder to sync it through."""
        return self.folder is not None and "history" in chosen_kinds(self.config)

    # ----- Deletions from history, dated when you made them (DeletionNotes)

    def _history_deleted(self, profile, urls):
        """You deleted pages from a profile's history: noted with the time,
        while history syncs, for the next sync to date their deletion; with
        the folder in reach, that sync comes soon, so the note is short-lived."""
        if not self.history_syncs() or is_private(profile) or not urls:
            return
        self.notes.note(profile, urls, time.time())
        if self.folder.is_dir():
            self.soon()

    def _drop_deletions(self):
        """History no longer syncs (unticked, or no folder): nothing of what
        you deleted is kept."""
        if not self.history_syncs():
            self.notes.drop()

    def sources(self):
        config = self.config
        profiles = {"global": config.config_dir / "global_profile"}
        for path in sorted(config.profiles_dir.iterdir()):
            if (
                path.is_dir()
                and not is_private(path.name)
                and self.registry.storage.active(path.name, path)
            ):
                profiles[path.name] = path
        passwords = bool(config.get("sync_passwords", False))
        vaults = {}
        for name in profiles:
            vault = self.registry.passwords.vault(name) if passwords else None
            vaults[name] = vault if vault is not None and vault.unlocked else None
        kinds = chosen_kinds(config)
        found = {}
        if "search_keywords" in kinds:
            found["search_keywords"] = keyword_collection(config)
        if "settings" in kinds:
            found["settings"] = settings_collection(self.registry)
        collections = {}
        for name, path in profiles.items():
            mine = profile_collections(self.registry, name, path)
            if "style" in kinds:
                mine["style"] = style_collection(self.registry, name)
            collections[name] = {k: c for k, c in mine.items() if k in kinds}
        result = {"global": found, "profiles": collections, "vaults": vaults}
        if "tabs" in kinds:
            result["tabs"] = {name: open_tabs(path) for name, path in profiles.items()}
        if "history" in kinds:
            result["history"] = {
                name: self.registry.get_history(name) for name in profiles
            }
        return result

    def other_tabs(self, profile):
        """Other computers' open tabs in profile, or None when open tabs
        don't sync here (no folder, or not ticked)."""
        folder = self.folder
        if folder is None or "tabs" not in chosen_kinds(self.config):
            return None
        return other_tabs(folder, self.device(), profile)

    # ----- What sync did, kept for Sync… (in <config>/sync_state.json)

    @property
    def state_path(self):
        return self.config.config_dir / STATE_FILE

    def state(self):
        """{last (time or 0), devices, events: [{time, text, profile,
        bookmark}]} as last saved; events newest first."""
        raw = load_json(self.state_path, {})
        raw = raw if isinstance(raw, dict) else {}
        last = raw.get("last")
        devices = raw.get("devices")
        events = raw.get("events")
        return {
            "last": float(last) if isinstance(last, (int, float)) else 0.0,
            "devices": [str(d)[:60] for d in devices][:20]
            if isinstance(devices, list)
            else [],
            "events": [
                e for e in map(_event, events if isinstance(events, list) else []) if e
            ][:MAX_EVENTS],
        }

    def _keep(self, result, when):
        state = self.state()
        events = []
        for found in result["conflicts"]:
            label = LABELS.get(found["kind"], found["kind"])
            events.append(
                {"time": when, "text": f"{label}: {found['text']}", "profile": None}
            )
        for found in result["removed"]:
            label = LABELS.get(found["kind"], found["kind"])
            events.append(
                {
                    "time": when,
                    "text": f"{label}: “{found['item']}” was deleted on "
                    f"{found['by']}, so it went here too.",
                    "profile": found["profile"],
                    "bookmark": found["data"] if found["kind"] == "bookmarks" else None,
                }
            )
        state.update(
            last=when,
            devices=[n for n in result["devices"] if n],
            events=(events + state["events"])[:MAX_EVENTS],
        )
        save_json(self.state_path, state)
        return events

    def put_back(self, index):
        """Bring back a bookmark sync removed here; it reaches the others too."""
        state = self.state()
        if not 0 <= index < len(state["events"]):
            raise ValueError("That is no longer in the list.")
        event = state["events"][index]
        if not event["bookmark"] or not event["profile"]:
            raise ValueError("Only a removed bookmark can be put back.")
        found = event["bookmark"]
        self.registry.start_pages.add_bookmark(
            event["profile"], found["url"], found["title"], folder=found["folder"]
        )
        del state["events"][index]
        save_json(self.state_path, state)
        self.soon()
        return found

    def clear_events(self):
        state = self.state()
        state["events"] = []
        save_json(self.state_path, state)

    def last_synced(self):
        """ "Last synced today 14:30 with laptop." or ""."""
        state = self.state()
        if not state["last"]:
            return ""
        from datetime import datetime

        when = datetime.fromtimestamp(state["last"])
        today = when.date() == datetime.now().date()
        stamp = when.strftime("today %H:%M" if today else "%b %d %H:%M")
        others = ", ".join(state["devices"]) or "no other computer yet"
        return f"Last synced {stamp} with {others}."

    def run(self):
        """Sync now; returns the status shown in Tools → Import and Sync → Sync…."""
        folder = self.folder
        if folder is None or self._running:
            return self.status
        self._running = True
        try:
            key = self.key.get() if self.sealing() else None
            sources = self.sources()
            noted = None
            if "history" in sources:
                noted = self.notes.read()
                sources["history_deleted"] = DeletionNotes.lookups(*noted)
            result = sync_folder(
                folder,
                self.device(),
                socket.gethostname(),
                sources,
                key=key,
                history_days=history_days(self.config),
            )
        except (OSError, VaultError) as error:
            self.status = f"Not synced: {error}"
        else:
            if noted is not None:
                self.notes.forget(
                    noted[1], result["history_synced"], sources["history"]
                )
            self.last = time.time()
            others = ", ".join(n for n in result["devices"] if n) or "none yet"
            stamp = time.strftime("%H:%M", time.localtime(self.last))
            self.status = f"Synced at {stamp}. Other computers: {others}."
            if result["changed"]:
                self.status += " Updated " + ", ".join(result["changed"]) + "."
            try:
                events = self._keep(result, self.last)
            except OSError:
                events = []
            if events:
                count = len(events)
                self.status += f" {count} thing{'s' * (count != 1)} to look at below."
            if self.history_waits():
                from browser.i18n import tr

                self.status += " " + tr(
                    "History waits for the sync passphrase, which seals it."
                )
        finally:
            self._running = False
        self.synced.emit(self.status)
        return self.status
