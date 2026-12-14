"""The person's notes for agents (Settings → Agents → Notes for agents): a
plain note for each topic of Steed's guide (agent-guide.md), and one for
every topic. Agents read a topic's note, and the one for every topic, with
the guide's section for it (agent_guide.read and practices), never in every
request. A note is guidance: it changes no permission, grant or approval.

Kept in config.json as agent_guide_notes, {topic: text}, for all of Steed
like the rest of Settings → Agents: every profile's agents read the same
notes. An agent may propose a change (settings.propose); the person sees
the whole new text and approves it first.
"""

from browser.agents.guide.agent_guide import EVERYWHERE, TOPICS
from browser.i18n import N_

KEY = "agent_guide_notes"
NOTE_TOPICS = (EVERYWHERE, *TOPICS)
# Characters a note may hold: room for a few points, and small enough that
# an answer carrying two topics' notes stays small.
MOST = 2_000
# What Settings calls each note: the guide's own titles.
LABELS = {
    EVERYWHERE: N_("Everywhere"),
    "style": N_("Style and look"),
    "layout": N_("Layouts"),
    "settings": N_("Settings"),
    "automations": N_("Automations, routines and watches"),
    "tabs": N_("Tabs and pages"),
    "creations": N_("Your own pages, apps and dashboards"),
    "files": N_("Files and the library"),
    "connectors": N_("Connectors and apps"),
    "private": N_("Sign-ins and private data"),
    "cost": N_("Cost"),
}


def clean(topic, text):
    """A note as it is kept (its lines without spaces at their ends), or
    ValueError with a plain reason."""
    if topic not in NOTE_TOPICS:
        raise ValueError(
            f"{str(topic)[:40]!r} is not a topic of the guide; use one of: "
            + ", ".join(NOTE_TOPICS)
            + "."
        )
    if not isinstance(text, str):
        raise ValueError("A note is plain text.")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    text = "\n".join(line.rstrip() for line in lines).strip()
    if any(ord(c) < 32 and c not in "\n\t" for c in text):
        raise ValueError("A note is plain text.")
    if len(text) > MOST:
        raise ValueError(
            f"A note holds at most {MOST:,} characters; this one has {len(text):,}."
        )
    return text


def notes(config):
    """{topic: text} the person wrote, in the guide's order (the one for
    every topic first); {} when there are none."""
    stored = config.get(KEY, {}) if config is not None else {}
    if not isinstance(stored, dict):
        return {}
    found = {}
    for topic in NOTE_TOPICS:
        text = stored.get(topic)
        if isinstance(text, str) and text.strip():
            found[topic] = text.strip()[:MOST]
    return found


def changed(config, changes):
    """The notes with changes put in ({topic: text}, "" removes one), or
    ValueError when one can't be."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Name a topic and its note.")
    after = notes(config)
    for topic, text in changes.items():
        text = clean(topic, text)
        if text:
            after[topic] = text
        else:
            after.pop(topic, None)
    return {topic: after[topic] for topic in NOTE_TOPICS if topic in after}


def save(config, changes):
    """Save changes to the notes (checked first, all or none); the notes now."""
    after = changed(config, changes)
    config.set(KEY, after)
    return after
