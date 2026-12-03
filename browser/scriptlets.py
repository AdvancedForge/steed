"""Scriptlets: the small scripts filter lists ask Steed to run in a site's
pages ("example.com##+js(set-constant, ads.enabled, false)"). They are
uBlock Origin's way of switching off what blocking addresses can't: an ad a
site serves from its own servers, a check for ad blockers, a video player's
ads.

Steed runs its own versions (browser/data/scriptlets.js) under uBlock
Origin's names and arguments, in the page's own world before the page's
scripts, in frames too, by site: ScriptletIndex finds a site's, and
page_source() makes the script a profile runs on that site's pages. Ones
marked trusted (they change what a site's pages get back from its servers)
run only from lists Steed trusts. A name Steed has no version of is left out,
as are rules for every site ("##+js(…)" with no site), as uBlock Origin does.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent / "data" / "scriptlets.js"
# "example.com##+js(name, args…)" and its exception "example.com#@#+js(…)".
MARKERS = (("##+js(", False), ("#@#+js(", True))
# An exception "#@#+js()" turns every scriptlet off on its sites.
EVERY = ("", ())
_HELPER = re.compile(r"^(?:function (\w+)\(|const (\w+) =)", re.M)
_USES = re.compile(r"\bsteed\w+")


def is_rule(line) -> bool:
    """Whether a filter line is a scriptlet rule (or exception)."""
    return "#+js(" in line


@lru_cache(maxsize=1)
def library():
    """The scriptlets by name: (function name, code, trusted), the names
    lists use for each, and the shared helpers by name."""
    text = LIBRARY.read_text(encoding="utf-8")
    blocks = re.split(r"^//@", text, flags=re.M)[1:]
    helpers, scriptlets, names = {}, {}, {}
    for block in blocks:
        head, _, code = block.partition("\n")
        kind, *aliases = head.split()
        if kind == "helpers":
            # One entry per top-level definition, with the comment above it.
            starts = [m.start() for m in _HELPER.finditer(code)]
            for index, start in enumerate(starts):
                end = starts[index + 1] if index + 1 < len(starts) else len(code)
                begin = code.rfind("\n\n", 0, start)
                chunk = code[start:end]
                comment = code[begin + 2 if begin != -1 else 0 : start]
                lines = comment.splitlines()
                kept = [line for line in lines if line.startswith("//")]
                match = _HELPER.match(chunk)
                name = match.group(1) or match.group(2)
                helpers[name] = "\n".join(kept + [chunk.rstrip()])
            continue
        function = re.search(r"^function (\w+)\(", code, re.M).group(1)
        canonical = aliases[0]
        scriptlets[canonical] = (function, code.strip(), kind == "trusted")
        for alias in aliases:
            names[alias] = canonical
    return helpers, scriptlets, names


def canonical(name):
    """The name Steed knows a scriptlet by, or None ("set.js" is "set")."""
    names = library()[2]
    name = name.strip()
    found = names.get(name)
    if found is None and name.endswith(".js"):
        found = names.get(name[:-3])
    return found


def split_arguments(text):
    r"""A rule's "+js(…)" contents as uBlock Origin reads them: separated by
    commas ("\," is a comma inside one), spaces around each dropped; one in
    quotes ('…', "…" or backticks) is taken as it is, commas and all."""
    found = []
    at, end = 0, len(text)
    while True:
        while at < end and text[at] == " ":
            at += 1
        if at < end and text[at] in "'\"\x60":
            quote, close, kept = text[at], at + 1, []
            while close < end and text[close] != quote:
                if text[close] == "\\" and close + 1 < end and text[close + 1] == quote:
                    close += 1
                kept.append(text[close])
                close += 1
            after = close + 1
            while after < end and text[after] == " ":
                after += 1
            if close < end and (after == end or text[after] == ","):
                found.append("".join(kept))
                if after == end:
                    return found
                at = after + 1
                continue
        kept = []
        while at < end and text[at] != ",":
            if text[at] == "\\" and at + 1 < end and text[at + 1] == ",":
                at += 1
            kept.append(text[at])
            at += 1
        found.append("".join(kept).strip())
        if at >= end:
            return found
        at += 1


def parse(line):
    """(sites, exception, name, arguments) of a scriptlet rule, or None.
    sites is the text before the marker ("example.com,~www.example.com")."""
    found = [(marker, exception) for marker, exception in MARKERS if marker in line]
    if not found:
        return None
    marker, exception = found[0]
    at = line.find(marker)
    line = line.rstrip()
    if not line.endswith(")"):
        return None
    parts = split_arguments(line[at + len(marker) : -1])
    return line[:at], exception, parts[0] if parts else "", tuple(parts[1:])


def _ascii(host):
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def site_keys(host):
    """What rules for a host are filed under: the host and the domains it is
    in ("www.example.com", "example.com", "com"), as entities with any
    ending ("example.*", for example.com and example.co.uk), and "*"."""
    labels = host.split(".")
    keys = [".".join(labels[i:]) for i in range(len(labels))]
    for strip in (1, 2):
        # Two labels only for endings such as "co.uk" and "com.au".
        if len(labels) <= strip or (strip == 2 and len(labels[-2]) > 3):
            continue
        keys += [
            ".".join(labels[i : len(labels) - strip]) + ".*"
            for i in range(len(labels) - strip)
        ]
    keys.append("*")
    return keys


def _under(host, sites):
    return any(host == site or host.endswith("." + site) for site in sites)


class ScriptletIndex:
    """The scriptlets of some filter lists, by site. sources: (rules,
    trusted) pairs; trusted lists may use trusted scriptlets."""

    def __init__(self, sources=()):
        # Each different call (name, arguments) once; rules refer to them.
        self.calls = []
        numbers = {}
        self.by_site = {}
        self.exceptions = {}
        self.rules = 0
        for rules, trusted in sources:
            for line in rules:
                if not is_rule(line):
                    continue
                parsed = parse(line)
                if parsed is None:
                    continue
                sites, exception, name, arguments = parsed
                found = canonical(name) if name else ""
                if found is None:
                    continue  # A scriptlet Steed hasn't.
                if found and library()[1][found][2] and not trusted and not exception:
                    continue  # Trusted ones only from trusted lists.
                call = (found, arguments)
                hosts = [_ascii(s.strip().lower()) for s in sites.split(",")]
                hosts = [host for host in hosts if host and not host.startswith("/")]
                skipped = tuple(h[1:] for h in hosts if h.startswith("~"))
                hosts = [h for h in hosts if not h.startswith("~")]
                if exception:
                    for host in hosts or ["*"]:
                        self.exceptions.setdefault(host, set()).add(
                            EVERY if not found else call
                        )
                    continue
                if not hosts and not skipped:
                    continue  # Every site: left out, as uBlock Origin does.
                number = numbers.get(call)
                if number is None:
                    number = numbers[call] = len(self.calls)
                    self.calls.append(call)
                for host in hosts or ["*"]:
                    self.by_site.setdefault(host, []).append((number, skipped))
                self.rules += 1

    def __bool__(self):
        return bool(self.calls)

    def calls_for(self, host):
        """The (name, arguments) calls a host's pages run, in list order."""
        if not self.calls or not host:
            return []
        host = host.lower().rstrip(".")
        keys = site_keys(host)
        off = set()
        for key in keys:
            off |= self.exceptions.get(key, set())
        if EVERY in off:
            return []
        numbers = set()
        for key in keys:
            for number, skipped in self.by_site.get(key, ()):
                if skipped and _under(host, skipped):
                    continue
                numbers.add(number)
        calls = [self.calls[number] for number in sorted(numbers)]
        return [call for call in calls if call not in off]


def _without_comments(code):
    return "\n".join(
        line for line in code.splitlines() if not line.lstrip().startswith("//")
    )


def script(calls, left_alone=()):
    """JavaScript that makes the calls, with only the code they need; it does
    nothing in a frame of a page on a site left alone."""
    helpers, scriptlets, _ = library()
    blocks, functions = [], []
    for name, _ in calls:
        function, code, _ = scriptlets[name]
        if function not in functions:
            functions.append(function)
            blocks.append(code)
    # The helpers those use, and the helpers they use in turn.
    wanted, pending = set(), set(_USES.findall("\n".join(blocks)))
    while pending:
        name = pending.pop()
        if name in helpers and name not in wanted:
            wanted.add(name)
            pending |= set(_USES.findall(helpers[name])) - wanted
    shared = [code for name, code in helpers.items() if name in wanted]
    lines = [
        "(() => {",
        "'use strict';",
        "try {",
        "  const origins = location.ancestorOrigins;",
        "  if (origins && origins.length) {",
        "    const top = new URL(origins[origins.length - 1]).hostname;",
        f"    const alone = {json.dumps(sorted(left_alone))};",
        "    if (alone.some((s) => top === s || top.endsWith('.' + s))) return;",
        "  }",
        "} catch (error) {}",
        *map(_without_comments, shared + blocks),
    ]
    for name, arguments in calls:
        function = scriptlets[name][0]
        given = ", ".join(json.dumps(argument) for argument in arguments)
        lines.append(f"try {{ {function}({given}); }} catch (error) {{}}")
    lines.append("})();")
    return "\n".join(lines)


def page_source(host, calls, left_alone=()):
    """The script a profile runs at the start of the host's pages and frames
    (its own address, any port), as a Greasemonkey-style user script."""
    header = ["// ==UserScript=="]
    for scheme in ("http", "https"):
        header.append(f"// @include {scheme}://{host}/*")
        header.append(f"// @include {scheme}://{host}:*/*")
    header.append("// ==/UserScript==")
    return "\n".join(header) + "\n" + script(calls, left_alone)


def standalone(name):
    """A scriptlet run on its own, without arguments (a stand-in script)."""
    return script([(name, ())])
