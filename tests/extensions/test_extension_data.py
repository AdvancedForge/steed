"""Bookmarks, history and recently closed tabs as extensions see them
(browser/extensions/extension_data): Steed's list as Chrome's tree, its events, and
moves, renames and refusals as Chrome makes them."""

import copy
import unittest

from PyQt6.QtCore import QObject, pyqtSignal

from browser.extensions import extension_data as data

EXTENSION = "abcdefghijklmnopabcdefghijklmnop"


def bookmark(number, folder="", title=None):
    return {
        "id": f"{number:032x}",
        "url": f"https://example.com/{number}",
        "title": title or f"Page {number}",
        "folder": folder,
    }


class Pages(QObject):
    """Steed's bookmark store, as start_pages keeps it."""

    changed = pyqtSignal(str)

    def __init__(self, bookmarks):
        super().__init__()
        self.lists = {"p": bookmarks, "other": [bookmark(99)]}

    def state(self, profile):
        return {"bookmarks": copy.deepcopy(self.lists.get(profile, []))}

    def set_bookmarks(self, profile, bookmarks):
        urls = [b["url"] for b in bookmarks]
        if len(set(urls)) != len(urls):
            raise ValueError("That address is already bookmarked")
        self.lists[profile] = copy.deepcopy(bookmarks)
        self.changed.emit(profile)


class Registry(QObject):
    def __init__(self, bookmarks):
        super().__init__()
        self.start_pages = Pages(bookmarks)


class Extensions(QObject):
    def __init__(self, registry, permissions):
        super().__init__(registry)
        self.permissions = permissions

    def available(self, name):
        return name != "search"

    def installed(self, name):
        return [{"id": EXTENSION, "enabled": True, "path": ""}]

    def listed(self, name):
        # As Steed's: its own and those brought in (here none).
        return self.installed(name)


class Bridges(QObject):
    def __init__(self, extensions):
        super().__init__()
        self.extensions = extensions
        self.pages = {("p", EXTENSION): object(), ("other", EXTENSION): object()}
        self.answers, self.sent = [], []

    def manifest(self, entry):
        return {"permissions": self.extensions.permissions}

    def _answer(self, key, ask, value=None, error=None):
        self.answers.append({"error": error} if error else {"value": value})

    def send(self, name, extension_id, message):
        self.sent.append((name, message["name"], message["args"]))

    def windows(self, name):
        return []


class TreeTests(unittest.TestCase):
    def test_steeds_list_as_chromes_tree(self):
        nodes = data.bookmark_tree(
            [bookmark(1, "Work"), bookmark(2), bookmark(3, "Work / Deep")],
            empty=["Empty"],
        )
        bar = data.chrome_node(nodes, data.BAR, -1)
        self.assertEqual(
            [c["title"] for c in bar["children"]], ["Work", "Page 2", "Empty"]
        )
        work = bar["children"][0]
        self.assertEqual([c["title"] for c in work["children"]], ["Page 1", "Deep"])
        self.assertEqual(work["children"][1]["children"][0]["url"], bookmark(3)["url"])
        self.assertEqual(data.chrome_node(nodes, data.OTHER, -1)["children"], [])
        # A folder's id comes from where it is: the same after a restart.
        self.assertEqual(
            work["id"], data.bookmark_tree([bookmark(1, "Work")])[work["id"]]["id"]
        )
        found = data.search(nodes, "page 3")
        self.assertEqual([n["id"] for n in found], [bookmark(3)["id"]])
        self.assertEqual(len(data.search(nodes, {"url": bookmark(2)["url"]})), 1)
        self.assertEqual([n["title"] for n in data.search(nodes, "deep")], ["Deep"])

    def test_events_for_a_change(self):
        old = data.bookmark_tree([bookmark(1, "A"), bookmark(2, "A"), bookmark(3)])
        new = data.bookmark_tree(
            [bookmark(3, title="Renamed"), bookmark(4, "B"), bookmark(5, "B")]
        )
        events = data.tree_events(old, new)
        names = [(name, args[0]) for name, args in events]
        folder_a, folder_b = data.folder_id("A"), data.folder_id("B")
        # A removed folder is one event, holding what was in it.
        self.assertEqual(names[0], ("onRemoved", folder_a))
        self.assertEqual(len(events[0][1][1]["node"]["children"]), 2)
        # A new folder comes before what it holds.
        self.assertEqual(
            names[1:4],
            [
                ("onCreated", folder_b),
                ("onCreated", bookmark(4)["id"]),
                ("onCreated", bookmark(5)["id"]),
            ],
        )
        self.assertIn(("onChanged", bookmark(3)["id"]), names)

    def test_only_what_moved_is_said_to_move(self):
        old = data.bookmark_tree([bookmark(n) for n in range(1, 6)])
        new = data.bookmark_tree([bookmark(n) for n in (2, 3, 4, 5, 1)])
        moved = [args[0] for name, args in data.tree_events(old, new)]
        self.assertEqual(moved, [bookmark(1)["id"]])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.registry = Registry([bookmark(1), bookmark(2), bookmark(3)])
        self.extensions = Extensions(self.registry, ["bookmarks"])
        self.bridges = Bridges(self.extensions)
        self.data = data.ExtensionData(self.bridges)

    def call(self, method, *args, name="p"):
        self.bridges.answers.clear()
        self.data.handle(
            (name, EXTENSION),
            {"ask": 1, "api": "bookmarks", "method": method, "args": list(args)},
        )
        (answer,) = self.bridges.answers
        return answer

    def value(self, method, *args):
        answer = self.call(method, *args)
        self.assertNotIn("error", answer, method)
        return answer["value"]

    def order(self):
        return [b["id"] for b in self.registry.start_pages.lists["p"]]

    def test_moving_within_a_folder_counts_as_chrome_does(self):
        one, two, three = (bookmark(n)["id"] for n in (1, 2, 3))
        # Chrome: the index is where it goes before it leaves its place.
        self.value("move", one, {"index": 2})
        self.assertEqual(self.order(), [two, one, three])
        self.value("move", three, {"index": 0})
        self.assertEqual(self.order(), [three, two, one])
        self.value("move", three, {"index": 0})
        self.assertEqual(self.order(), [three, two, one])

    def test_folders_made_renamed_and_moved_keep_their_ids(self):
        folder = self.value("create", {"parentId": "1", "title": "Saved"})
        self.assertEqual(self.value("getChildren", folder["id"]), [])
        made = self.value(
            "create",
            {"parentId": folder["id"], "url": "https://steed.example/", "index": 0},
        )
        # No title: its address, as Steed names bookmarks.
        self.assertEqual(made["title"], "https://steed.example/")
        renamed = self.value("update", folder["id"], {"title": "Kept / tabs"})
        self.assertEqual((renamed["id"], renamed["title"]), (folder["id"], "Kept/tabs"))
        self.assertEqual(
            self.registry.start_pages.lists["p"][-1]["folder"], "Kept/tabs"
        )
        # A new folder with the old name is another folder.
        again = self.value("create", {"parentId": "1", "title": "Saved"})
        self.assertNotEqual(again["id"], folder["id"])
        self.value("move", folder["id"], {"parentId": again["id"]})
        (moved,) = self.value("get", folder["id"])
        self.assertEqual(moved["parentId"], again["id"])
        self.assertEqual(
            self.registry.start_pages.lists["p"][-1]["folder"], "Saved / Kept/tabs"
        )
        self.assertIn(
            "into itself",
            self.call("move", again["id"], {"parentId": folder["id"]})["error"],
        )
        self.assertIn("non-empty", self.call("remove", again["id"])["error"])
        self.value("removeTree", again["id"])
        self.assertNotIn(
            "https://steed.example/",
            [b["url"] for b in self.registry.start_pages.lists["p"]],
        )

    def test_other_bookmarks_and_one_bookmark_per_address(self):
        made = self.value("create", {"url": bookmark(1)["url"], "title": "Again"})
        # Chrome's default place is Other bookmarks: Steed keeps it on the bar.
        self.assertEqual((made["parentId"], made["id"]), ("1", bookmark(1)["id"]))
        self.assertEqual(len(self.registry.start_pages.lists["p"]), 3)
        self.assertIn(
            "already",
            self.call("update", made["id"], {"url": bookmark(2)["url"]})["error"],
        )
        self.assertIn(
            "web addresses", self.call("create", {"url": "file:///etc/x"})["error"]
        )
        for method, args in (("remove", ["0"]), ("update", ["1", {"title": "x"}])):
            self.assertIn("root", self.call(method, *args)["error"])

    def test_events_reach_those_asking_in_that_profile_only(self):
        self.value("getTree")
        self.registry.start_pages.set_bookmarks("p", [bookmark(1), bookmark(2)])
        self.assertEqual(
            [(n, e) for n, e, _ in self.bridges.sent], [("p", "onRemoved")]
        )
        self.bridges.sent.clear()
        self.registry.start_pages.set_bookmarks("other", [bookmark(98)])
        self.registry.start_pages.set_bookmarks("search", [bookmark(97)])
        self.assertEqual(self.bridges.sent, [])
        # Incognito is refused, and so is an extension not asking.
        self.assertIn("error", self.call("getTree", name="search"))
        self.extensions.permissions = ["history"]
        self.assertIn("permission", self.call("getTree")["error"])


if __name__ == "__main__":
    unittest.main()
