"""Steed's guide for agents (agent-guide.md beside this module): best
practices for each kind of work an agent can do in Steed, one section per
topic, readable by people as plain Markdown.

Agents get a section when they are about to do that kind of work, never the
whole guide in every request (each request re-reads all it carries): a
discovery answer carries its section as best_practices (TaskService), the
tools without one point to their topic in their description, and guide.read
returns any one section.
"""

import re

from browser import paths

# The topics, in the guide's order (each a "## Title (`topic`)" heading).
TOPICS = (
    "style",
    "layout",
    "settings",
    "automations",
    "tabs",
    "creations",
    "files",
    "connectors",
    "private",
    "cost",
)
# Characters a section may take as agents get it: short and practical. The
# look's takes more (light and dark, colours that go together, contrast).
MOST = 800
STYLE_MOST = 2_100
HEADING = re.compile(r"^## (.+?) \(`([a-z]+)`\)[ \t]*$", re.MULTILINE)
# A point's wrapped lines, as one line (the indentation costs tokens).
WRAPPED = re.compile(r"\n[ \t]+(?=\S)")

_read = {}


def sections():
    """{topic: (title, points)} as the guide says them now (read again when
    the file changes, so an edited guide is what agents get)."""
    stamp = paths.AGENT_GUIDE.stat().st_mtime_ns
    if _read.get("stamp") != stamp:
        source = paths.AGENT_GUIDE.read_text(encoding="utf-8")
        marks = list(HEADING.finditer(source))
        found = {}
        for mark, after in zip(marks, [*marks[1:], None], strict=True):
            end = after.start() if after is not None else len(source)
            found[mark[2]] = (
                mark[1],
                WRAPPED.sub(" ", source[mark.end() : end]).strip(),
            )
        _read.update(stamp=stamp, sections=found)
    return _read["sections"]


def section(topic):
    """One topic as an agent gets it: its title, then its points."""
    title, points = sections()[topic]
    return f"{title}\n{points}"


def practices(*topics):
    """The sections a discovery answer carries (best_practices)."""
    return "\n\n".join(section(topic) for topic in topics)


def read(topic=None):
    """What guide.read answers: one topic's section, or the list of topics."""
    found = sections()
    if topic is None:
        return {
            "topics": {name: title for name, (title, _) in found.items()},
            "read": "guide.read with a topic",
        }
    if topic not in found:
        raise ValueError("topic is one of: " + ", ".join(found))
    title, points = found[topic]
    return {"topic": topic, "title": title, "guide": points}
