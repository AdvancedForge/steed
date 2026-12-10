"""The tab map's clusters, made without an agent (browser/tabs/tab_clusters.py)."""

import random
import time
import unittest

from browser.tabs.tab_clusters import cluster, site_of, split_title, title_words


def tabs(*pages, groups=None, pinned=()):
    """Tab dicts for [(title, url)]; groups: {index: (group id, name)}."""
    groups = groups or {}
    return [
        {
            "id": f"t{index}",
            "title": title,
            "url": url,
            "group": groups.get(index, (None, None))[0],
            "group_name": groups.get(index, (None, None))[1],
            "pinned": index in pinned,
        }
        for index, (title, url) in enumerate(pages)
    ]


TRIP = [
    (
        "Lisbon travel guide - Lonely Planet",
        "https://www.lonelyplanet.com/portugal/lisbon",
    ),
    ("Hotels in Lisbon - Booking.com", "https://www.booking.com/city/pt/lisbon.html"),
    ("Flights to Lisbon - Google Flights", "https://www.google.com/travel/flights"),
]
HEADPHONES = [
    ("Sony WH-1000XM5 review - RTINGS.com", "https://www.rtings.com/headphones/sony"),
    ("Bose QC Ultra vs Sony WH-1000XM5 - RTINGS.com", "https://www.rtings.com/compare"),
]


def by_name(clusters):
    return {c["name"]: (c["kind"], c["tabs"]) for c in clusters}


class ClusterTests(unittest.TestCase):
    def test_tabs_whose_titles_share_words_are_one_topic_across_sites(self):
        found = by_name(cluster(tabs(*TRIP, *HEADPHONES)))
        self.assertEqual(found["Lisbon"], ("topic", ["t0", "t1", "t2"]))
        # Named by every word they share, as the first title writes them.
        self.assertEqual(found["Sony WH-1000XM5"], ("topic", ["t3", "t4"]))
        self.assertEqual(len(found), 2)

    def test_a_site_name_or_a_common_word_never_makes_a_topic(self):
        pages = [
            ("Cat video compilation - YouTube", "https://www.youtube.com/watch?v=1"),
            ("Lofi beats to study to - YouTube", "https://www.youtube.com/watch?v=2"),
            ("Home - Example", "https://example.com/"),
            ("Home - Other place", "https://other.net/"),
        ]
        found = by_name(cluster(tabs(*pages)))
        # The two videos share only their site: a site cluster, named as
        # their titles name it.
        self.assertEqual(found["YouTube"], ("site", ["t0", "t1"]))
        # "Home" is no topic: the rest are other tabs.
        self.assertEqual(found["Other tabs"], ("loose", ["t2", "t3"]))
        self.assertNotIn("Home", found)

    def test_a_name_a_sites_titles_repeat_is_its_name_not_a_topic(self):
        # Every New York Times tab ended "- The New York Times": they all
        # gathered as one topic, "York Times", whatever they were about.
        pages = [
            ("Lisbon's trams - The New York Times", "https://www.nytimes.com/1"),
            ("Sourdough at home - The New York Times", "https://www.nytimes.com/2"),
            ("Violin lessons - The New York Times", "https://www.nytimes.com/3"),
            ("Lisbon hotels - Booking.com", "https://www.booking.com/1"),
        ]
        found = by_name(cluster(tabs(*pages)))
        self.assertEqual(found["Lisbon"], ("topic", ["t0", "t3"]))
        self.assertEqual(found["The New York Times"], ("site", ["t1", "t2"]))
        self.assertEqual(len(found), 2)

    def test_title_words_leave_out_the_site_and_little_words(self):
        words = [w for _, w in title_words(*HEADPHONES[1])]
        self.assertEqual(words, ["Bose", "QC", "Ultra", "Sony", "WH-1000XM5"])
        # A plural is the same word ("hotels", "hotel").
        keys = [k for k, _ in title_words("Cheap hotels near me", "https://a.com")]
        self.assertIn("hotel", keys)
        self.assertEqual(
            split_title(
                "asyncio — Asynchronous I/O — Python 3.12 documentation",
                "https://docs.python.org/3/library/asyncio.html",
            ),
            ("asyncio — Asynchronous I/O", "Python 3.12 documentation"),
        )
        self.assertEqual(
            split_title("GitHub - steed/browser", "https://github.com/x")[1], "GitHub"
        )
        self.assertEqual(site_of("https://gist.github.com/a"), "github.com")
        self.assertEqual(site_of("https://www.bbc.co.uk/news"), "bbc.co.uk")
        self.assertEqual(site_of("steed:settings"), "steed")
        self.assertEqual(site_of("about:blank"), "")

    def test_groups_and_pinned_tabs_are_their_own_clusters(self):
        pages = [
            ("Mail", "https://mail.example.com/"),
            *TRIP,
            ("Lisbon trams", "https://trams.example.org/"),
        ]
        found = cluster(
            tabs(*pages, groups={2: ("g1", "Trip"), 4: ("g1", "Trip")}, pinned={0})
        )
        self.assertEqual(
            [(c["kind"], c["name"], c["tabs"]) for c in found],
            [
                ("pinned", "Pinned", ["t0"]),
                # A group, as in the window, whatever its tabs' words.
                ("group", "Trip", ["t2", "t4"]),
                ("topic", "Lisbon", ["t1", "t3"]),
            ],
        )
        self.assertEqual(found[1]["group"], "g1")
        self.assertEqual(found[1]["id"], "group:g1")

    def test_by_site_ignores_title_words(self):
        found = by_name(cluster(tabs(*TRIP, *HEADPHONES), by="sites"))
        self.assertEqual(found["RTINGS.com"], ("site", ["t3", "t4"]))
        self.assertEqual(found["Other tabs"], ("loose", ["t0", "t1", "t2"]))
        self.assertNotIn("Lisbon", found)

    def test_steed_pages_gather_as_steed(self):
        pages = [
            ("New tab", "steed:newtab"),
            ("Settings", "steed:settings"),
            *HEADPHONES,
        ]
        found = by_name(cluster(tabs(*pages)))
        self.assertEqual(found["Steed"], ("site", ["t0", "t1"]))

    def test_your_agents_groups_replace_topics_for_tabs_in_no_group(self):
        pages = [*TRIP, *HEADPHONES]
        found = cluster(
            tabs(*pages, groups={4: ("g1", "Audio")}),
            suggested=[
                ("Trip to Lisbon", ["t0", "t1", "missing"]),
                ("Audio again", ["t4"]),  # In a group already: not suggested.
                ("", ["t2"]),  # No name: no group.
            ],
        )
        self.assertEqual(
            [(c["kind"], c["name"], c["tabs"]) for c in found],
            [
                ("group", "Audio", ["t4"]),
                ("suggested", "Trip to Lisbon", ["t0", "t1"]),
                ("loose", "Other tabs", ["t2", "t3"]),
            ],
        )

    def test_every_tab_is_in_one_cluster_and_fifty_and_more_are_fast(self):
        rng = random.Random(7)
        topics = ["lisbon", "python", "garden", "budget", "violin", "camera", "recipe"]
        sites = ["a.com", "b.org", "c.net", "d.io", "e.co.uk", "f.dev"]
        words = ["notes", "plans", "kit", "ideas", "prices", "photos", "tips"]
        pages = [
            (
                f"{rng.choice(topics).title()} {rng.choice(words)} {n} - Site",
                f"https://www.{rng.choice(sites)}/{n}",
            )
            for n in range(400)
        ]
        made = tabs(
            *pages,
            groups={n: (f"g{n % 3}", f"G{n % 3}") for n in range(0, 40, 7)},
            pinned={1, 2},
        )
        started = time.perf_counter()
        found = cluster(made)
        took = time.perf_counter() - started
        self.assertLess(took, 1.0)
        ids = [i for c in found for i in c["tabs"]]
        self.assertEqual(sorted(ids), sorted(t["id"] for t in made))
        self.assertEqual(len(ids), len(set(ids)))
        # The same tabs, the same clusters, every time.
        self.assertEqual(found, cluster(made))
        self.assertEqual(len({c["id"] for c in found}), len(found))


if __name__ == "__main__":
    unittest.main()
