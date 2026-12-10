"""Bookmarks, history and recently closed tabs for extensions that ask.

Qt WebEngine gives extensions no chrome.bookmarks, chrome.history or
chrome.sessions. The stand-ins in extension_shim.js carry those calls through
the extension's bridge page (extension_bridge.py) here, where they are
answered from the extension's own profile: never another profile's, and never
incognito's (Qt WebEngine runs no extensions there, and it is refused here
too). In the private profile an extension brought into it gets the private
profile's own history and recently closed tabs (kept in memory), and no
bookmarks: its windows show another profile's, which stay out of its reach. Only an extension whose manifest asks for the permission is answered,
as in Chrome. Changes, wherever they come from (Steed's windows, sync, an
extension), reach each such extension as Chrome's events.

Steed keeps one list of bookmarks per profile, each in a folder named by its
path ("Work / Projects", "" for none), all of them on the bookmarks bar.
Extensions see it as Chrome's tree: the root ("0") holds the Bookmarks bar
("1"), with every bookmark and folder, and Other bookmarks ("2"), which stays
empty: what an extension adds there (Chrome's default place) goes to the bar's
list. A bookmark's id is Steed's own; a folder's comes from its path (and
stays while Steed runs when the folder is renamed or moved). Steed keeps one
bookmark per address, so adding an address again moves and renames the one
there; and a folder exists while it holds something, so an empty one an
extension makes lasts until Steed quits unless something is put in it.

History is Steed's: one entry per page, with its last visit and how many
visits. Recently closed tabs and windows are those Ctrl+Shift+T brings back.
"""

import hashlib
import time
from uuid import uuid4

from PyQt6.QtCore import QObject

from browser.incognito import SEARCH_NAME, is_private

ROOT, BAR, OTHER = "0", "1", "2"
PERMANENT = {ROOT: "", BAR: "Bookmarks bar", OTHER: "Other bookmarks"}
# As in Steed's bookmark folders (browser/bookmarks/bookmarks_dialog).
FOLDER_STEP = " / "
APIS = ("bookmarks", "history", "sessions")
HISTORY_RESULTS = 100
SESSION_RESULTS = 25
DAY_MS = 24 * 3600 * 1000
# More changes at once than this (an import, sync) are told as an import:
# extensions read the tree again when it ends, as after Chrome's imports.
MANY_EVENTS = 100
WEB_ONLY = "Steed keeps bookmarks of web addresses (http and https) only."
NO_BOOKMARKS = (
    "The private profile has no bookmarks of its own: its windows show another "
    "profile's."
)
ROOTS = "Can't modify the root bookmark folders."


class Refused(ValueError):
    """What Chrome would answer as an error (runtime.lastError)."""


def _words(text) -> list[str]:
    return str(text or "").casefold().split()


def _number(value, default):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return default


def _within(path, folder) -> bool:
    """Whether a folder path is the folder or inside it."""
    return path == folder or path.startswith(folder + FOLDER_STEP)


# ---------------------------------------------------------------- bookmarks


def folder_id(path: str) -> str:
    """A folder's id, from its path (the same after a restart)."""
    return "f" + hashlib.sha1(path.encode()).hexdigest()[:15]


def bookmark_tree(bookmarks, empty=(), aliases=None) -> dict:
    """Chrome's tree from Steed's list: {id: node}, a folder's node with the
    ids of its children in order. A folder stands where its first bookmark
    is (as on the bookmarks bar); empty folders come last."""
    aliases = aliases or {}
    reserved = set(aliases.values())
    nodes = {ROOT: {"id": ROOT, "title": "", "children": [BAR, OTHER], "index": 0}}
    for identity in (BAR, OTHER):
        nodes[identity] = {
            "id": identity,
            "parentId": ROOT,
            "title": PERMANENT[identity],
            "children": [],
        }
    paths = {"": BAR}

    def folder(path):
        if path not in paths:
            above, _, title = path.rpartition(FOLDER_STEP)
            parent = folder(above)
            identity = aliases.get(path)
            if identity is None or identity in nodes:
                # A renamed folder keeps its id: no other folder takes it.
                identity, number = folder_id(path), 0
                while identity in reserved or identity in nodes:
                    number += 1
                    identity = folder_id(f"{path}\n{number}")
            paths[path] = identity
            nodes[identity] = {
                "id": identity,
                "parentId": parent,
                "title": title,
                "children": [],
                "path": path,
            }
            nodes[parent]["children"].append(identity)
        return paths[path]

    for bookmark in bookmarks:
        parent = folder(bookmark.get("folder") or "")
        nodes[bookmark["id"]] = {
            "id": bookmark["id"],
            "parentId": parent,
            "title": bookmark["title"],
            "url": bookmark["url"],
        }
        nodes[parent]["children"].append(bookmark["id"])
    for path in empty:
        folder(path)
    for node in nodes.values():
        for index, child in enumerate(node.get("children", [])):
            nodes[child]["index"] = index
    return nodes


def chrome_node(nodes, identity, depth=0) -> dict:
    """A node as Chrome gives it; with depth, its children that far down
    (-1: all the way)."""
    node = nodes[identity]
    found = {"id": identity, "title": node["title"], "syncing": False}
    if identity != ROOT:
        found["parentId"] = node["parentId"]
        found["index"] = node["index"]
    if "url" in node:
        found["url"] = node["url"]
        return found
    found["dateGroupModified"] = 0
    if identity in (BAR, OTHER):
        found["folderType"] = "bookmarks-bar" if identity == BAR else "other"
    if depth:
        found["children"] = [
            chrome_node(nodes, child, depth - 1) for child in node["children"]
        ]
    return found


def search(nodes, query) -> list[dict]:
    """bookmarks.search: every word in a title or address; or an exact
    address or title."""
    url = title = None
    words = _words(query)
    if isinstance(query, dict):
        words, url, title = _words(query.get("query")), query.get("url"), None
        title = query.get("title")
    found = []
    for identity, node in nodes.items():
        if identity in PERMANENT:
            continue
        if url is not None and node.get("url") != url:
            continue
        if title is not None and node["title"] != title:
            continue
        text = (node["title"] + " " + node.get("url", "")).casefold()
        if all(word in text for word in words):
            found.append(chrome_node(nodes, identity))
    return found


def _out_of_order(old, new) -> set:
    """Of the ids in both lists, those that moved among the others: all but
    the longest run that kept its order."""
    seen = set(old)
    common = [identity for identity in new if identity in seen]
    place = {identity: index for index, identity in enumerate(old)}
    tails, ends, before = [], [], [None] * len(common)
    for index, identity in enumerate(common):
        value, low, high = place[identity], 0, len(tails)
        while low < high:
            middle = (low + high) // 2
            if tails[middle] < value:
                low = middle + 1
            else:
                high = middle
        if low == len(tails):
            tails.append(value)
            ends.append(index)
        else:
            tails[low], ends[low] = value, index
        before[index] = ends[low - 1] if low else None
    kept, at = set(), ends[-1] if ends else None
    while at is not None:
        kept.add(common[at])
        at = before[at]
    return set(common) - kept


def tree_events(old, new) -> list[tuple[str, list]]:
    """Chrome's bookmark events for the change from one tree to another."""
    events = []
    gone = {identity for identity in old if identity not in new}
    for identity in [i for i in old if i in gone]:
        node = old[identity]
        if node.get("parentId") in gone:
            continue  # In a folder removed too: that folder's event says so.
        info = {
            "parentId": node["parentId"],
            "index": node["index"],
            "node": chrome_node(old, identity, -1),
        }
        events.append(("onRemoved", [identity, info]))
    queue = [ROOT]
    while queue:  # Folders before what they hold.
        identity = queue.pop(0)
        queue.extend(new[identity].get("children", []))
        if identity not in old:
            events.append(("onCreated", [identity, chrome_node(new, identity)]))
    moved = set()
    for identity, node in new.items():
        before = old.get(identity)
        if before is None or identity in PERMANENT:
            continue
        if before["title"] != node["title"] or before.get("url") != node.get("url"):
            change = {"title": node["title"]}
            if "url" in node:
                change["url"] = node["url"]
            events.append(("onChanged", [identity, change]))
        if before["parentId"] != node["parentId"]:
            moved.add(identity)
    for identity, node in new.items():
        if "children" in node and identity in old:
            moved |= _out_of_order(old[identity]["children"], node["children"])
    for identity in [i for i in new if i in moved]:
        info = {
            "parentId": new[identity]["parentId"],
            "index": new[identity]["index"],
            "oldParentId": old[identity]["parentId"],
            "oldIndex": old[identity]["index"],
        }
        events.append(("onMoved", [identity, info]))
    return events


# ------------------------------------------------------------------ history


def history_id(url: str) -> str:
    """An entry's id: a number, as Chrome's are, from its address."""
    return str(int(hashlib.sha1(url.encode()).hexdigest()[:13], 16))


def history_item(entry) -> dict:
    return {
        "id": history_id(entry.url),
        "url": entry.url,
        "title": entry.title,
        "lastVisitTime": entry.time * 1000,
        "visitCount": entry.visits,
        "typedCount": 0,
    }


def history_search(entries, query, now_ms) -> list[dict]:
    """history.search, the newest first: from a day ago unless asked."""
    query = query if isinstance(query, dict) else {}
    start = _number(query.get("startTime"), now_ms - DAY_MS)
    end = _number(query.get("endTime"), now_ms)
    most = _number(query.get("maxResults"), HISTORY_RESULTS)
    words = _words(query.get("text"))
    found = []
    for entry in entries:
        if not start <= entry.time * 1000 <= end:
            continue
        text = (entry.title + " " + entry.url).casefold()
        if all(word in text for word in words):
            found.append(history_item(entry))
            if most and len(found) >= most:
                break
    return found


# ----------------------------------------------------------- the API itself


class ExtensionData(QObject):
    """Answers the stand-ins' calls and sends them their events."""

    def __init__(self, bridges):
        super().__init__(bridges)
        self.bridges = bridges
        self.extensions = bridges.extensions
        self._empty = {}  # profile -> [paths of empty folders extensions made]
        self._aliases = {}  # profile -> {path: id} of folders renamed or moved
        self._trees = {}  # profile -> the bookmark tree extensions were told
        self._visits = {}  # profile -> {url: (time, visits)} they were told
        self._closed = {}  # profile -> ids of the recently closed they were told
        self._watching = set()  # what is followed: "bookmarks", (profile, "history")

    # -- whose, and may it

    @property
    def registry(self):
        return self.extensions.parent()

    def _manifest(self, name, extension_id) -> dict:
        entry = next(
            (e for e in self.extensions.listed(name) if e["id"] == extension_id),
            None,
        )
        return (self.bridges.manifest(entry) if entry else None) or {}

    def _may(self, name, extension_id, permission) -> bool:
        permissions = self._manifest(name, extension_id).get("permissions")
        return isinstance(permissions, list) and permission in permissions

    def _asking(self, name, api) -> list[str]:
        """The switched-on extensions of a profile asking for an API."""
        if name == SEARCH_NAME or not self.extensions.available(name):
            return []
        if api == "bookmarks" and is_private(name):
            return []
        return [
            entry["id"]
            for entry in self.extensions.listed(name)
            if entry["enabled"]
            and (name, entry["id"]) in self.bridges.pages
            and self._may(name, entry["id"], api)
        ]

    def handle(self, key, message):
        """One call from an extension's stand-ins: answer it."""
        name, extension_id = key
        ask, api = message.get("ask"), message.get("api")
        method = message.get("method")
        args = message.get("args") if isinstance(message.get("args"), list) else []
        try:
            if api not in APIS or not isinstance(method, str):
                raise Refused("Unknown call.")
            if name == SEARCH_NAME or self.registry is None:
                raise Refused("Not available in incognito.")
            if api == "bookmarks" and is_private(name):
                raise Refused(NO_BOOKMARKS)
            if not self._may(name, extension_id, api):
                raise Refused(f'The extension must ask for the "{api}" permission.')
            run = getattr(self, f"_{api}_{method}", None)
            if run is None:
                raise Refused(f"chrome.{api}.{method} is not available in Steed.")
            self.watch(name)
            value = run(name, extension_id, *args)
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.bridges._answer(key, ask, error=str(error) or "The call failed.")
            return
        self.bridges._answer(key, ask, value)

    def _send(self, name, api, events):
        if not events:
            return
        if api == "bookmarks" and len(events) > MANY_EVENTS:
            events = [("onImportBegan", []), ("onImportEnded", [])]
        for extension_id in self._asking(name, api):
            for event, args in events:
                self.bridges.send(
                    name,
                    extension_id,
                    {"type": "event", "api": api, "name": event, "args": args},
                )

    def watch(self, name):
        """Follow a profile's bookmarks, history and closed tabs while an
        extension there asks for them (from its first call, or Steed's
        start)."""
        registry = self.registry
        if registry is None or name == SEARCH_NAME:
            return
        if self._asking(name, "bookmarks"):
            if "bookmarks" not in self._watching:
                self._watching.add("bookmarks")
                registry.start_pages.changed.connect(self._bookmarks_changed)
            if name not in self._trees:
                self._trees[name] = self._tree(name)
        if self._asking(name, "history"):
            history = registry.get_history(name)
            if (name, "history") not in self._watching:
                self._watching.add((name, "history"))
                history.changed.connect(lambda n=name: self._history_changed(n))
            if name not in self._visits:
                self._visits[name] = self._visit_times(history)
        if self._asking(name, "sessions"):
            if name not in self._closed:
                self._closed[name] = self._closed_ids(name)

    # -- bookmarks

    def _list(self, name):
        return self.registry.start_pages.state(name)["bookmarks"]

    def _tree(self, name, bookmarks=None):
        bookmarks = self._list(name) if bookmarks is None else bookmarks
        held = {b.get("folder") or "" for b in bookmarks}
        # An empty folder an extension made goes once something is in it.
        self._empty[name] = [
            path
            for path in self._empty.get(name, [])
            if not any(_within(h, path) for h in held)
        ]
        return bookmark_tree(bookmarks, self._empty[name], self._aliases.get(name))

    def _keep_ids(self, name, old, new):
        """Folders renamed or moved in Steed's windows keep their ids: a new
        folder holding the very bookmarks a gone one held is that one."""

        def held(nodes, identity):
            return frozenset(
                c for c in nodes[identity]["children"] if "url" in nodes[c]
            )

        gone = {i for i, n in old.items() if "path" in n and i not in new}
        found = False
        for identity, node in new.items():
            if "path" not in node or identity in old or not held(new, identity):
                continue
            same = next((g for g in gone if held(old, g) == held(new, identity)), None)
            if same is not None:
                aliases = self._aliases.setdefault(name, {})
                aliases.pop(old[same]["path"], None)
                aliases[node["path"]] = same
                gone.discard(same)
                found = True
        return found

    def _bookmarks_changed(self, name):
        if name not in self._trees:
            return
        if not self._asking(name, "bookmarks"):
            del self._trees[name]
            return
        new = self._tree(name)
        if self._keep_ids(name, self._trees[name], new):
            new = self._tree(name)
        old, self._trees[name] = self._trees[name], new
        self._send(name, "bookmarks", tree_events(old, new))

    def _save(self, name, bookmarks):
        self.registry.start_pages.set_bookmarks(name, bookmarks)
        self._bookmarks_changed(name)  # Empty folders change no list.

    def _node(self, nodes, identity, *, folder=False):
        if not isinstance(identity, str) or identity not in nodes:
            raise Refused("Can't find bookmark for id.")
        if folder and "children" not in nodes[identity]:
            raise Refused("Parameter 'parentId' does not specify a folder.")
        return nodes[identity]

    @staticmethod
    def _path(nodes, identity) -> str:
        return "" if identity in PERMANENT else nodes[identity]["path"]

    def _place(self, name, nodes, parent, index, skip=None):
        """Where in Steed's list something put at index of a folder goes:
        before the first bookmark of the child there (None: at the end). As
        in Chrome, a node moved within its folder counts where it is now
        (skip: it)."""
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            return None
        order = {b["id"]: n for n, b in enumerate(self._list(name))}

        def first(identity):
            if "url" in nodes[identity]:
                return identity
            found = [f for f in map(first, nodes[identity]["children"]) if f]
            return min(found, key=order.get) if found else None

        for child in nodes[parent]["children"][index:]:
            if child == skip:
                continue
            found = first(child)
            if found is not None:
                return found
        return None

    @staticmethod
    def _put(bookmarks, moving, before):
        """The list with some bookmarks (ids) put before another."""
        block = [b for b in bookmarks if b["id"] in moving]
        rest = [b for b in bookmarks if b["id"] not in moving]
        at = next((n for n, b in enumerate(rest) if b["id"] == before), len(rest))
        return rest[:at] + block + rest[at:]

    @staticmethod
    def _folder_name(text):
        # A folder's name cannot hold Steed's folder step (" / ").
        title = " ".join(str(text or "").split())[:200].replace(FOLDER_STEP, "/")
        return title or "New folder"

    @staticmethod
    def _web(url):
        from browser.newtab.start_pages import web_url

        try:
            return web_url(url)
        except ValueError as error:
            raise Refused(WEB_ONLY) from error

    def _bookmarks_get(self, name, _extension, ids=None, *_):
        nodes = self._tree(name)
        wanted = ids if isinstance(ids, list) else [ids]
        for identity in wanted:
            self._node(nodes, identity)
        return [chrome_node(nodes, identity) for identity in wanted]

    def _bookmarks_getChildren(self, name, _extension, identity=None, *_):
        nodes = self._tree(name)
        node = self._node(nodes, identity)
        return [chrome_node(nodes, child) for child in node.get("children", [])]

    def _bookmarks_getSubTree(self, name, _extension, identity=None, *_):
        nodes = self._tree(name)
        self._node(nodes, identity)
        return [chrome_node(nodes, identity, -1)]

    def _bookmarks_getTree(self, name, _extension, *_):
        return [chrome_node(self._tree(name), ROOT, -1)]

    def _bookmarks_getRecent(self, name, _extension, count=None, *_):
        if not isinstance(count, int) or count < 1:
            raise Refused("numberOfItems cannot be less than 1.")
        nodes = self._tree(name)
        recent = [b["id"] for b in reversed(self._list(name))][:count]
        return [chrome_node(nodes, identity) for identity in recent]

    def _bookmarks_search(self, name, _extension, query=None, *_):
        if not isinstance(query, (str, dict)):
            raise Refused("A search needs a query.")
        return search(self._tree(name), query)

    def _bookmarks_create(self, name, _extension, details=None, *_):
        details = details if isinstance(details, dict) else {}
        nodes = self._tree(name)
        parent = details.get("parentId", OTHER)
        if parent == ROOT:
            raise Refused(ROOTS)
        self._node(nodes, parent, folder=True)
        path = self._path(nodes, parent)
        if details.get("url") is None:  # A folder.
            title = self._folder_name(details.get("title"))
            folder = path + FOLDER_STEP + title if path else title
            if not any(n.get("path") == folder for n in nodes.values()):
                self._empty.setdefault(name, []).append(folder)
            self._bookmarks_changed(name)
            nodes = self._tree(name)
            identity = next(i for i, n in nodes.items() if n.get("path") == folder)
            return chrome_node(nodes, identity)
        url = self._web(details["url"])
        title = " ".join(str(details.get("title") or "").split())[:200] or url
        bookmarks = self._list(name)
        mine = next((b for b in bookmarks if b["url"] == url), None)
        if mine is None:  # One bookmark per address, as Steed keeps them.
            mine = {"id": uuid4().hex, "url": url}
            bookmarks.append(mine)
        mine.update(title=title, folder=path)
        before = self._place(name, nodes, parent, details.get("index"))
        if before != mine["id"]:
            bookmarks = self._put(bookmarks, {mine["id"]}, before)
        self._save(name, bookmarks)
        return chrome_node(self._tree(name), mine["id"])

    def _bookmarks_update(self, name, _extension, identity=None, changes=None, *_):
        changes = changes if isinstance(changes, dict) else {}
        nodes = self._tree(name)
        if identity in PERMANENT:
            raise Refused(ROOTS)
        node = self._node(nodes, identity)
        if "url" not in node:
            if changes.get("url") is not None:
                raise Refused("Can't set URL of a bookmark folder.")
            if changes.get("title") is not None:
                above = node["path"].rpartition(FOLDER_STEP)[0]
                title = self._folder_name(changes["title"])
                self._move_folder(
                    name,
                    nodes,
                    node["path"],
                    above + FOLDER_STEP + title if above else title,
                )
            return chrome_node(self._tree(name), identity)
        bookmarks = self._list(name)
        mine = next(b for b in bookmarks if b["id"] == identity)
        if changes.get("url") is not None:
            url = self._web(changes["url"])
            if any(b["url"] == url and b["id"] != identity for b in bookmarks):
                raise Refused("That address is already bookmarked.")
            mine["url"] = url
        if changes.get("title") is not None:
            mine["title"] = " ".join(str(changes["title"]).split())[:200] or mine["url"]
        self._save(name, bookmarks)
        return chrome_node(self._tree(name), identity)

    def _move_folder(self, name, nodes, old, new, before=None, *, move=False):
        """A folder renamed or moved: what it holds goes along, and its id
        and theirs stay (while Steed runs)."""
        if new == old and not move:
            return
        if new != old and any(n.get("path") == new for n in nodes.values()):
            raise Refused("A folder of that name is already there.")
        aliases = self._aliases.setdefault(name, {})
        for path in [p for p in aliases if _within(p, old)]:
            del aliases[path]  # Its old place is free for another folder.
        for node in list(nodes.values()):
            if "path" in node and _within(node["path"], old):
                aliases[new + node["path"][len(old) :]] = node["id"]
        bookmarks = self._list(name)
        inside = set()
        for bookmark in bookmarks:
            if _within(bookmark.get("folder") or "", old):
                bookmark["folder"] = new + bookmark["folder"][len(old) :]
                inside.add(bookmark["id"])
        self._empty[name] = [
            new + path[len(old) :] if _within(path, old) else path
            for path in self._empty.get(name, [])
        ]
        if move:
            bookmarks = self._put(bookmarks, inside, before)
        self._save(name, bookmarks)

    def _bookmarks_move(self, name, _extension, identity=None, where=None, *_):
        where = where if isinstance(where, dict) else {}
        nodes = self._tree(name)
        if identity in PERMANENT:
            raise Refused(ROOTS)
        node = self._node(nodes, identity)
        parent = where.get("parentId", node["parentId"])
        if parent == ROOT:
            raise Refused(ROOTS)
        self._node(nodes, parent, folder=True)
        path = self._path(nodes, parent)
        before = self._place(name, nodes, parent, where.get("index"), identity)
        if "url" in node:
            bookmarks = self._list(name)
            next(b for b in bookmarks if b["id"] == identity)["folder"] = path
            self._save(name, self._put(bookmarks, {identity}, before))
        else:
            if _within(path, node["path"]):
                raise Refused("Can't move a folder into itself or a folder in it.")
            new = path + FOLDER_STEP + node["title"] if path else node["title"]
            self._move_folder(name, nodes, node["path"], new, before, move=True)
        return chrome_node(self._tree(name), identity)

    def _bookmarks_remove(self, name, _extension, identity=None, *_):
        self._remove(name, identity, tree=False)

    def _bookmarks_removeTree(self, name, _extension, identity=None, *_):
        self._remove(name, identity, tree=True)

    def _remove(self, name, identity, *, tree):
        nodes = self._tree(name)
        if identity in PERMANENT:
            raise Refused(ROOTS)
        node = self._node(nodes, identity)
        bookmarks = self._list(name)
        if "url" in node:
            gone = {identity}
        else:
            if node["children"] and not tree:
                raise Refused("Can't remove non-empty folder (use recursive to force).")
            gone = {
                b["id"]
                for b in bookmarks
                if _within(b.get("folder") or "", node["path"])
            }
            self._empty[name] = [
                p for p in self._empty.get(name, []) if not _within(p, node["path"])
            ]
        self._save(name, [b for b in bookmarks if b["id"] not in gone])

    # -- history

    @staticmethod
    def _visit_times(history):
        return {e.url: (e.time, e.visits) for e in history.entries()}

    def _history_changed(self, name):
        if name not in self._visits:
            return
        if not self._asking(name, "history"):
            del self._visits[name]
            return
        history = self.registry.get_history(name)
        entries = history.entries()
        old = self._visits[name]
        self._visits[name] = new = self._visit_times(history)
        events = [
            ("onVisited", [history_item(entry)])
            for entry in reversed(entries)
            if entry.url not in old
            or new[entry.url][0] > old[entry.url][0]
            or new[entry.url][1] > old[entry.url][1]
        ]
        gone = [url for url in old if url not in new]
        if gone:
            removed = {"allHistory": not new, "urls": [] if not new else gone}
            events.append(("onVisitRemoved", [removed]))
        self._send(name, "history", events)

    def _history_search(self, name, _extension, query=None, *_):
        entries = self.registry.get_history(name).entries()
        return history_search(entries, query, time.time() * 1000)

    @staticmethod
    def _url(details):
        url = details.get("url") if isinstance(details, dict) else None
        if not isinstance(url, str) or not url:
            raise Refused("Url is invalid.")
        return url

    def _history_getVisits(self, name, _extension, details=None, *_):
        url = self._url(details)
        entry = next(
            (e for e in self.registry.get_history(name).entries() if e.url == url),
            None,
        )
        if entry is None:
            return []
        # Steed keeps a page's last visit only.
        return [
            {
                "id": history_id(url),
                "visitId": history_id(url),
                "visitTime": entry.time * 1000,
                "referringVisitId": "0",
                "transition": "link",
                "isLocal": True,
            }
        ]

    def _history_addUrl(self, name, _extension, details=None, *_):
        url = self._url(details)
        history = self.registry.get_history(name)
        if history._entry(url, "") is None:
            raise Refused("Steed's history keeps web addresses (http and https) only.")
        title = next((e.title for e in history.entries() if e.url == url), "")
        history.record(url, title)

    def _history_deleteUrl(self, name, _extension, details=None, *_):
        self.registry.get_history(name).remove(self._url(details))

    def _history_deleteRange(self, name, _extension, details=None, *_):
        details = details if isinstance(details, dict) else {}
        start, end = details.get("startTime"), details.get("endTime")
        if _number(start, None) is None or _number(end, None) is None:
            raise Refused("A range needs startTime and endTime.")
        self.registry.get_history(name).remove_between(start / 1000, end / 1000)

    def _history_deleteAll(self, name, _extension, *_):
        self.registry.get_history(name).clear()

    # -- recently closed tabs and windows

    def _windows(self, name):
        windows = self.bridges.windows(name)
        active = [w for w in windows if w.isActiveWindow()]
        return active + [w for w in windows if w not in active]

    @staticmethod
    def _closed_tab(state, index, named, session_id):
        tab = {
            "index": index,
            "windowId": 1,
            "active": False,
            "highlighted": False,
            "selected": False,
            "pinned": bool(state.pinned),
            "incognito": False,
            "discarded": True,
            "autoDiscardable": True,
            "groupId": -1,
        }
        if session_id:
            tab["sessionId"] = session_id
        if named:  # As in Chrome: addresses and titles with "tabs".
            tab["url"], tab["title"] = state.url, state.title
        return tab

    def _sessions(self, name, extension_id) -> list[dict]:
        """The recently closed tabs and windows, the newest first."""
        named = self._may(name, extension_id, "tabs")
        found = [
            {
                "lastModified": int(closed.closed_at),
                "tab": self._closed_tab(
                    closed.state, closed.index, named, "t" + closed.state.tab_id
                ),
            }
            for closed in self.registry.closed_tabs.entries(name)
        ]
        windows = self._windows(name)
        for entry in windows[0].closed_windows() if windows else []:
            window = {
                "sessionId": "w" + entry["id"],
                "type": "normal",
                "state": "normal",
                "focused": False,
                "incognito": False,
                "alwaysOnTop": False,
                "tabs": [
                    self._closed_tab(state, index, named, None)
                    for index, state in enumerate(entry["tabs"])
                ],
            }
            found.append({"lastModified": int(entry["when"]), "window": window})
        found.sort(key=lambda session: session["lastModified"], reverse=True)
        return found

    def _closed_ids(self, name):
        tabs = [c.state.tab_id for c in self.registry.closed_tabs.entries(name)]
        windows = self._windows(name)
        return tabs + [
            e["id"] for e in (windows[0].closed_windows() if windows else [])
        ]

    def sessions_changed(self, name):
        """Recently closed tabs or windows changed (BrowserWindow)."""
        if name not in self._closed:
            return
        if not self._asking(name, "sessions"):
            del self._closed[name]
            return
        now = self._closed_ids(name)
        if now != self._closed[name]:
            self._closed[name] = now
            self._send(name, "sessions", [("onChanged", [])])

    def _sessions_getRecentlyClosed(self, name, extension_id, details=None, *_):
        details = details if isinstance(details, dict) else {}
        most = details.get("maxResults", SESSION_RESULTS)
        if not isinstance(most, int) or not 0 <= most <= SESSION_RESULTS:
            raise Refused(f"maxResults must be from 0 to {SESSION_RESULTS}.")
        return self._sessions(name, extension_id)[:most]

    def _sessions_getDevices(self, name, _extension, *_):
        return []  # Steed's sync does not share open tabs.

    def _sessions_restore(self, name, extension_id, session_id=None, *_):
        windows = self._windows(name)
        if not windows:
            raise Refused("No Steed window of this profile is open.")
        found = self._sessions(name, extension_id)
        if session_id is None:
            if not found:
                raise Refused("There are no recently closed tabs or windows.")
            session = found[0]
        else:
            session = next(
                (
                    s
                    for s in found
                    if (s.get("tab") or s.get("window"))["sessionId"] == session_id
                ),
                None,
            )
            if session is None:
                raise Refused(f'Invalid session id: "{session_id}".')
        identity = (session.get("tab") or session.get("window"))["sessionId"]
        if "tab" in session:
            windows[0]._restore_closed_tab(identity[1:])
        else:
            windows[0].reopen_window_entry(identity[1:])
        return session
