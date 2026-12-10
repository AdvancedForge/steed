"""Tabs gathered into clusters by topic, with no agent: by the words their
titles share, then by site. Tab groups and pinned tabs are clusters of their
own; what fits nowhere is "Other tabs". The tab map (browser/tabs/tab_map.py) draws them.

Each tab is a dict: {"id", "title", "url", "group" (its group's id, or None),
"group_name", "pinned"}. A cluster is a dict: {"id", "kind", "name", "tabs"
(tab ids, in the window's order), "group" (a group's id, for kind "group")}.
Kinds: "pinned", "group", "topic" (shared title words), "site", "suggested"
(named by your agent) and "loose" (the rest).
"""

import re
from collections import Counter
from urllib.parse import urlsplit

from browser.reading.page_text import COMMON_WORDS

# Words that say nothing about a topic: little English words, and the words
# pages put in every title.
STOP = COMMON_WORDS | frozenset(
    "about after again also and any are because been before being but can "
    "could did does doing for from had has have how into its just like more "
    "most not now off once only our out over own same should some such than "
    "then there they very was were what when where which while who whom why "
    "will with would you your yours".split()
    + "account dashboard free help inbox loading log login official online "
    "results sign signin signup settings untitled welcome website".split()
)
# A title's own site name, before or after one of these ("… - YouTube").
SEPARATOR = re.compile(r"\s+[-|–—·•:»]\s+")
WORD = re.compile(r"[^\W_](?:[\w'’+#.-]*[\w+#])?")
# Second-level names under a country's domain (bbc.co.uk, abc.net.au).
SECOND_LEVEL = frozenset("ac co com edu gov net org".split())
LOOSE_NAME = "Other tabs"


def site_of(url):
    """A tab's site: its domain without www or subdomains ("github.com" for
    gist.github.com, "bbc.co.uk"), "steed" for Steed's own pages, "" for
    pages of no site (about:blank)."""
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return ""
    if parts.scheme == "steed":
        return "steed"
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or parts.scheme not in ("http", "https", "file", "ftp"):
        return ""
    labels = host.split(".")
    if host.replace(".", "").isdigit() or len(labels) < 2:
        return host
    keep = (
        3
        if (len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL)
        else 2
    )
    return ".".join(labels[-keep:])


def _letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _names_site(segment, site):
    """Whether a part of a title is the site's own name ("GitHub",
    "RTINGS.com", "Lonely Planet" for lonelyplanet.com)."""
    if not site or site == "steed" or len(segment.split()) > 3:
        return False
    letters = _letters(segment.removesuffix(".com"))
    labels = [label for label in site.split(".")[:-1] if len(label) >= 3]
    return bool(letters) and any(
        letters == label or letters.startswith(label) or label.startswith(letters)
        for label in labels
    )


def split_title(title, url, known=frozenset()):
    """(what a title is about, the site's name in it or ""): "Hotels in Lisbon
    - Booking.com" is about "Hotels in Lisbon" on "Booking.com". known: the
    parts a site's titles repeat (repeated_parts), its name too ("The New
    York Times" on nytimes.com)."""
    title = " ".join(str(title or "").split())
    site = site_of(url)
    cuts = list(SEPARATOR.finditer(title))
    if cuts:
        last, first = cuts[-1], cuts[0]
        end, start = title[last.end() :], title[: first.start()]
        if _names_site(end, site) or (site, "end", end) in known:
            return title[: last.start()], end
        if _names_site(start, site) or (site, "start", start) in known:
            return title[first.end() :], start
    return title, ""


def repeated_parts(tabs):
    """{(site, "end" or "start", text)}: the part before the first or after
    the last separator that two tabs or more of one site share: the site's
    own name, whatever it is ("The New York Times" on nytimes.com), never a
    topic of its own."""
    counts = Counter()
    for tab in tabs:
        title = " ".join(str(tab["title"] or "").split())
        cuts = list(SEPARATOR.finditer(title))
        site = site_of(tab["url"])
        if not cuts or not site:
            continue
        for kind, text in (
            ("end", title[cuts[-1].end() :]),
            ("start", title[: cuts[0].start()]),
        ):
            if 0 < len(text.split()) <= 5:
                counts[(site, kind, text)] += 1
    return frozenset(part for part, count in counts.items() if count > 1)


def _key(word):
    """A word as compared: lower case, "'s" and a plural's s dropped."""
    key = word.lower().replace("’", "'").removesuffix("'s").strip("'.-")
    if len(key) > 3 and key.endswith("s") and not key.endswith(("ss", "us", "is")):
        key = key[:-1]
    return key


def title_words(title, url, known=frozenset()):
    """[(key, word as written)] for the words of a title that can say what it
    is about, in order, each once: no little or common words, numbers or the
    site's own name."""
    about, _ = split_title(title, url, known)
    found, seen = [], set()
    for word in WORD.findall(about):
        plain = word.lower().strip("'.-")
        key = _key(word)
        if (
            not key
            or plain in STOP
            or key in STOP
            or not re.search(r"[^\W\d_]", key)
            or (len(key) < 3 and not (len(word) == 2 and word.isupper()))
            or key in seen
        ):
            continue
        seen.add(key)
        found.append((key, re.sub(r"['’]s$", "", word).strip("'.-")))
    return found


def site_label(tabs, site, known=frozenset()):
    """What a site is called in its tabs' titles ("YouTube"), else its
    domain; Steed's own pages are "Steed"."""
    if site == "steed":
        return "Steed"
    names = Counter(
        name
        for tab in tabs
        if (name := split_title(tab["title"], tab["url"], known)[1])
    )
    return names.most_common(1)[0][0] if names else site


def _topic_name(members, words):
    """The words every member's title shares, as the first title writes them
    (at most three): "Sony WH-1000XM5", "Lisbon"."""
    shared = set.intersection(*(set(k for k, _ in words[t["id"]]) for t in members))
    name = [word for key, word in words[members[0]["id"]] if key in shared][:3]
    text = " ".join(name)
    return text[:1].upper() + text[1:] if text[:1].islower() else text


def cluster(tabs, by="topics", suggested=None):
    """The tabs' clusters, in the order the map shows them: pinned tabs, tab
    groups (in the window's order), then topics, sites or your agent's
    suggestions (largest first), then the other tabs.

    by: "topics" (shared title words, then site) or "sites" (site only).
    suggested: [(name, [tab id…])] from your agent, which replaces both for
    the tabs in no group."""
    tabs = list(tabs)
    order = {tab["id"]: index for index, tab in enumerate(tabs)}
    clusters = []
    pinned = [tab["id"] for tab in tabs if tab.get("pinned")]
    if pinned:
        clusters.append(
            {"id": "pinned", "kind": "pinned", "name": "Pinned", "tabs": pinned}
        )
    groups = {}
    for tab in tabs:
        if tab.get("pinned") or not tab.get("group"):
            continue
        groups.setdefault(tab["group"], []).append(tab)
    for group, members in groups.items():
        clusters.append(
            {
                "id": "group:" + str(group),
                "kind": "group",
                "name": members[0].get("group_name") or "Group",
                "tabs": [tab["id"] for tab in members],
                "group": group,
            }
        )
    pool = [tab for tab in tabs if not tab.get("pinned") and not tab.get("group")]
    found = []
    if suggested is not None:
        known = {tab["id"] for tab in pool}
        taken = set()
        for name, ids in suggested:
            members = [i for i in ids if i in known and i not in taken]
            if members and name:
                taken.update(members)
                found.append(("suggested", name, members))
        rest = [tab for tab in pool if tab["id"] not in taken]
    else:
        rest = pool
        known = repeated_parts(tabs)
        if by != "sites":
            found, rest = _by_words(pool, known)
        sites, rest = _by_site(rest, known)
        found += sites
    found.sort(key=lambda item: (-len(item[2]), min(order[i] for i in item[2])))
    names = Counter()
    for kind, name, members in found:
        names[name] += 1
        suffix = f" {names[name]}" if names[name] > 1 else ""
        clusters.append(
            {
                "id": f"{kind}:{name}{suffix}",
                "kind": kind,
                "name": name + suffix,
                "tabs": sorted(members, key=order.get),
            }
        )
    if rest:
        clusters.append(
            {
                "id": "loose",
                "kind": "loose",
                "name": LOOSE_NAME,
                "tabs": [tab["id"] for tab in rest],
            }
        )
    return clusters


def _by_words(pool, known=frozenset()):
    """Topics from the words titles share, the most shared first (a word on
    several sites before one on a single site, then the longer word), until
    no word is shared by two tabs left; ([("topic", name, ids)], the rest)."""
    words = {tab["id"]: title_words(tab["title"], tab["url"], known) for tab in pool}
    sites = {tab["id"]: site_of(tab["url"]) for tab in pool}
    left = [tab for tab in pool if sites[tab["id"]] != "steed"]
    steed = [tab for tab in pool if sites[tab["id"]] == "steed"]
    topics = []
    while True:
        holders = {}
        for tab in left:
            for key, _ in words[tab["id"]]:
                holders.setdefault(key, []).append(tab)
        shared = [
            (key, members) for key, members in holders.items() if len(members) > 1
        ]
        if not shared:
            break
        key, members = max(
            shared,
            key=lambda item: (
                len(item[1]),
                len({sites[t["id"]] for t in item[1]}) > 1,
                len(item[0]),
                # The same choice every time, whatever the dict's order.
                [-ord(c) for c in item[0]],
            ),
        )
        topics.append(
            ("topic", _topic_name(members, words), [t["id"] for t in members])
        )
        taken = {t["id"] for t in members}
        left = [tab for tab in left if tab["id"] not in taken]
    return topics, left + steed


def _by_site(pool, known=frozenset()):
    """Sites with two tabs or more; ([("site", name, ids)], the rest)."""
    by_site = {}
    for tab in pool:
        by_site.setdefault(site_of(tab["url"]), []).append(tab)
    found, rest = [], []
    for site, members in by_site.items():
        if site and len(members) > 1:
            found.append(
                ("site", site_label(members, site, known), [t["id"] for t in members])
            )
        else:
            rest.extend(members)
    order = {tab["id"]: index for index, tab in enumerate(pool)}
    rest.sort(key=lambda tab: order[tab["id"]])
    return found, rest
