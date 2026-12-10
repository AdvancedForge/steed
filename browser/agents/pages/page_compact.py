"""A page snapshot as agents read it by default: one line per target.

page.inspect's full form repeats seventeen field names for every control, so
a busy page's controls came to 80-100k characters. The compact form keeps
everything an agent acts on (each target's id, role, label, link, value,
operations, states, constraints, form, help and error text), leaves out empty
fields and writes each target as one line; on real pages its target list was
3-9 times smaller. Agents ask for detail="full" to get every field as JSON.

A long page comes in parts: the start of its text and its first controls,
with where to read on (round 9: Wikipedia's Horse came to 59,370 characters,
which Claude Code saved to a file and then asked the person to let it search
with shell commands). find gives only the controls matching some words and
the text around them; role, one kind of control.

detail="text" is the page's words alone, by section (its headings marked as
"## Heading"), in larger parts and without a control in sight: for reading,
when controls (54-73% of a compact look) are not what the agent needs.
"""

import re
from urllib.parse import unquote, urlsplit

from browser.agents.pages.page_sections import outline, passages, passages_text

HOW_TO_READ = (
    'targets: one line each: [target_id] role "label" then, when present: '
    "-> link address, = current value, {operations}, (states and flags), "
    "!constraints, form: method action, -- description, error: message. "
    "Use target_id with page.act, page.navigate, page.submit and the rest; "
    "to fill a form, give every field to page.fill in one call. A long page "
    "comes in parts (more says where to read on); find='words' gives only "
    "the controls matching them and the text around them."
)
# A first look at a page: the start of its text and its first controls, about
# 20,000 characters at most (Claude Code saves anything near 25,000 tokens to
# a file instead of reading it).
TEXT_PART = 6_000
# Round 15: with short target IDs ("b12" for 32 characters), as many controls
# as 9,000 characters held before fit in 7,000.
TARGETS_PART = 7_000
OUTLINE_LINES = 60
# Looking for something: the controls that match, and the text around it.
FOUND_TARGETS = 30
EXCERPTS, EXCERPT_REACH = 6, 180
# Kinds of control role= accepts besides an exact role ("field": anything you
# fill in or tick).
FIELD_KINDS = frozenset({"input", "textarea", "select", "checkbox", "radio"})
WORD = re.compile(r"[^\W_]+", re.UNICODE)
# Reading only the words: a part of this many characters (no controls beside it).
TEXT_ONLY_PART = 12_000


def _short(url, origin):
    if not url:
        return ""
    if origin and url.startswith(origin):
        return url[len(origin) :] or "/"
    return url


def target_line(target, origin=""):
    label = " ".join((target.label or "").split())[:200]
    line = f'[{target.target_id}] {target.role or target.kind} "{label}"'
    if target.href:
        line += f" -> {_short(target.href, origin)}"
    if target.value_text:
        line += f' = "{" ".join(target.value_text.split())[:120]}"'
    if target.operations:
        line += " {" + ",".join(target.operations) + "}"
    flags = [*target.states]
    for name in ("required", "invalid", "read_only"):
        if getattr(target, name):
            flags.append(name)
    if not target.enabled:
        flags.append("disabled")
    if flags:
        line += " (" + ",".join(flags) + ")"
    if target.constraints:
        line += " !" + ",".join(target.constraints)
    if target.form_action:
        method = (target.form_method or "GET").upper()
        line += f" form: {method} {_short(target.form_action, origin)}"
    if target.description:
        line += " -- " + " ".join(target.description.split())[:160]
    if target.error_message:
        line += " error: " + " ".join(target.error_message.split())[:160]
    return line


def outline_line(item):
    text = " ".join((item.text or "").split())[:160]
    if item.kind == "heading":
        return f"{'#' * max(1, item.level)} {text}"
    parts = [item.kind]
    if item.role and item.role != item.kind:
        parts.append(item.role)
    if text:
        parts.append(f'"{text}"')
    if item.columns:
        parts.append("[" + " | ".join(item.columns) + "]")
    if item.count:
        parts.append(f"{item.count} {'rows' if item.kind == 'table' else 'items'}")
    if item.ordered:
        parts.append("ordered")
    if item.expanded is not None:
        parts.append("expanded" if item.expanded else "collapsed")
    return " ".join(parts)


def _words(text):
    return [w.lower() for w in WORD.findall(text or "")]


def _matches(target, words):
    """How many of the words this target's name, link or help has."""
    href = unquote(target.href or "")
    found = set(_words(" ".join((target.label, target.description, href))))
    return sum(1 for word in set(words) if word in found)


def _of_role(target, role):
    if role == "field":
        return target.kind in FIELD_KINDS or bool(
            {"enter", "select"} & set(target.operations)
        )
    return role in (target.role, target.kind)


def _excerpts(text, find, words):
    """Up to EXCERPTS pieces of text around the words looked for (the whole
    phrase first), each EXCERPT_REACH characters either side."""
    lowered = text.lower()
    spots = [m.start() for m in re.finditer(re.escape(find.lower()), lowered)]
    if not spots:
        for word in sorted(set(words), key=len, reverse=True):
            spots = [m.start() for m in re.finditer(re.escape(word), lowered)]
            if spots:
                break
    pieces, end = [], -1
    for spot in spots:
        start = max(0, spot - EXCERPT_REACH)
        if start <= end:
            continue  # Inside the piece before.
        end = min(len(text), spot + len(find) + EXCERPT_REACH)
        pieces.append(
            ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
        )
        if len(pieces) >= EXCERPTS:
            break
    return pieces, len(spots)


# A site's own tick boxes count as fields in a page's summary.
TOGGLE_ROLES = frozenset({"checkbox", "radio", "switch"})
SUMMARY_FIELDS = 10


def _field(target):
    return target.kind in FIELD_KINDS or (
        target.kind == "custom" and target.role in TOGGLE_ROLES
    )


def page_summary(snapshot):
    """What a page has, in a few lines, before any of it: how much text in
    how many sections, how many links, buttons and fields, and each form
    with its fields and the button that sends it, so an agent asks for just
    the part it needs (find, role, text_offset)."""
    cut = set(snapshot.limitations).union(*(f.limitations for f in snapshot.frames))
    characters = sum(len(frame.text) for frame in snapshot.frames)
    headings = sum(
        1
        for frame in snapshot.frames
        for item in frame.outline
        if item.kind == "heading"
    )
    counts = {"link": 0, "button": 0, "field": 0}
    forms, fields = [], []
    for frame in snapshot.frames:
        origin = frame.origin or "{0.scheme}://{0.netloc}".format(urlsplit(frame.url))
        for target in frame.targets:
            label = " ".join((target.label or "").split())[:40] or target.role
            if target.kind == "link":
                counts["link"] += 1
            elif target.kind == "button":
                counts["button"] += 1
                if target.form_action and fields:
                    method = (target.form_method or "GET").upper()
                    forms.append(
                        (
                            f"{method} {_short(target.form_action, origin)}",
                            f'{target.target_id} "{label}"',
                            fields,
                        )
                    )
                    fields = []
            elif _field(target):
                counts["field"] += 1
                fields.append(label)

    def many(count, name):
        return f"{count} {name}{'' if count == 1 else 's'}"

    read = sum(len(frame.targets) for frame in snapshot.frames)
    lines = [
        f"{characters:,}{'+' if 'text_truncated' in cut else ''} characters of text"
        + (
            f" in {headings} section{'' if headings == 1 else 's'} (outline)"
            if headings
            else ""
        )
        + "; "
        + (f"in the first {read} controls read: " if "targets_truncated" in cut else "")
        + f"{many(counts['link'], 'link')}, {many(counts['button'], 'button')}, "
        f"{many(counts['field'], 'field')}"
    ]
    for action, button, names in forms[:3]:
        listed = ", ".join(names[:SUMMARY_FIELDS])
        if len(names) > SUMMARY_FIELDS:
            listed += f" and {len(names) - SUMMARY_FIELDS} more"
        lines.append(f"form {action}, sent by {button}: {listed}")
    if len(forms) > 3:
        lines.append(f"and {len(forms) - 3} more forms")
    return "\n".join(lines)


def compact_snapshot(snapshot, *, find="", role="", text_offset=0, target_offset=0):
    """A PageSnapshot as a plain record with text target lines: the start of
    a long page (from text_offset and target_offset), or with find, the
    controls matching those words and the text around them; with role, only
    that kind of control."""
    words = _words(find)
    role = (role or "").strip().lower()
    chosen = []
    for frame in snapshot.frames:
        for target in frame.targets:
            if role and not _of_role(target, role):
                continue
            score = _matches(target, words) if words else 1
            if score:
                chosen.append((frame.frame_id, target, score))
    if words and chosen:
        best = max(score for _, _, score in chosen)
        chosen = [entry for entry in chosen if entry[2] == best]
    total = len(chosen)
    lines, room, shown = {}, TARGETS_PART, 0
    for frame_id, target, _ in chosen[0 if words else target_offset :]:
        frame = next(f for f in snapshot.frames if f.frame_id == frame_id)
        origin = frame.origin or "{0.scheme}://{0.netloc}".format(urlsplit(frame.url))
        line = target_line(target, origin)
        if shown >= (FOUND_TARGETS if words else len(chosen)) or (
            shown and len(line) + 1 > room
        ):
            break
        lines.setdefault(frame_id, []).append(line)
        room -= len(line) + 1
        shown += 1
    more = {}
    first = 0 if words else min(target_offset, total)
    if first + shown < total and not words:
        more["target_next_offset"] = first + shown
    # A first look stops at 200 controls and 32,000 characters of a long
    # page: there are more than it counted.
    cut = set(snapshot.limitations)
    more["targets"] = (
        f"{shown} of {total}"
        + ("+" if "targets_truncated" in cut else "")
        + (" matching" if words else "")
    )
    # The frames' text as one: this look shows [text_offset, end).
    frames, position, matches = [], 0, 0
    end = text_offset + TEXT_PART
    for frame in snapshot.frames:
        text = frame.text
        if words:
            pieces, count = _excerpts(text, find.strip(), words)
            matches += count
            shown_text = "\n".join(pieces)
        else:
            start = max(text_offset - position, 0)
            shown_text = text[start : max(min(end - position, len(text)), start)]
        position += len(text)
        frames.append(
            {
                "frame_id": frame.frame_id,
                "parent_frame_id": frame.parent_frame_id,
                "url": frame.url,
                "text": shown_text,
                "outline": []
                if words or role or text_offset or target_offset
                else [outline_line(item) for item in frame.outline[:OUTLINE_LINES]],
                "targets": "\n".join(lines.get(frame.frame_id, [])),
                "limitations": list(frame.limitations),
                **({"scroll": frame.scroll} if frame.scroll else {}),
            }
        )
    if words:
        more["text"] = f"{matches} places mention it" if matches else "not in the text"
    elif end < position or text_offset:
        more["text"] = (
            f"characters {min(text_offset, position):,}–{min(end, position):,} "
            f"of {position:,}" + ("+" if "text_truncated" in cut else "")
        )
        if end < position:
            more["text_next_offset"] = end
    return {
        "snapshot_id": snapshot.snapshot_id,
        "session_id": snapshot.session_id,
        "url": snapshot.url,
        "title": snapshot.title,
        "revision": snapshot.revision,
        "detail": "compact",
        **(
            {}
            if words or role or text_offset or target_offset
            else {"summary": page_summary(snapshot)}
        ),
        "how_to_read": HOW_TO_READ,
        **({"find": find.strip()} if words else {}),
        **({"role": role} if role else {}),
        "more": more,
        "frames": frames,
        "limitations": list(snapshot.limitations),
        "guidance": list(snapshot.guidance),
        "source": snapshot.source,
    }


def _marked(text, headings):
    """A frame's text with its headings on lines of their own, marked as
    Markdown ("## Gaits"), in the order the page has them; a heading whose
    words are not found after the one before is left as it is."""
    out, position = [], 0
    for heading in headings:
        name = " ".join((heading.text or "").split())
        at = text.find(name, position) if name else -1
        if at < 0:
            continue
        out.append(text[position:at].strip())
        out.append(f"{'#' * max(1, heading.level)} {name}")
        position = at + len(name)
    out.append(text[position:].strip())
    return "\n".join(piece for piece in out if piece)


def sectioned_text(snapshot):
    """The words of every frame read, by section: the main page first, each
    other frame after a line naming it."""
    pieces = []
    for frame in snapshot.frames:
        if not frame.text:
            continue
        marked = _marked(
            frame.text, [item for item in frame.outline if item.kind == "heading"]
        )
        if frame.parent_frame_id is not None:
            marked = f"[Frame: {frame.url}]\n{marked}"
        pieces.append(marked)
    return "\n\n".join(pieces)


def text_snapshot(snapshot, *, find="", text_offset=0):
    """A PageSnapshot as its words alone, by section: a part of
    TEXT_ONLY_PART characters from text_offset, with the sections after it
    when it stops before the end; or with find, the places that mention
    those words, each with where it starts (the text_offset to read on
    from)."""
    text = sectioned_text(snapshot)
    total = len(text)
    limits = set(snapshot.limitations).union(
        *(frame.limitations for frame in snapshot.frames)
    )
    cut = "+" if "text_truncated" in limits else ""
    found = " ".join((find or "").split())
    shown, more, sections = "", {}, ""
    if found:
        pieces, count, rest = passages(text, found, min(text_offset, total))
        shown = passages_text(pieces)
        more["text"] = (
            f"{count} places mention it, each after [at N, its section]: "
            "N is the text_offset to read on from"
            if count
            else "not in the text"
        )
        if rest is not None:
            more["text_next_offset"] = rest
    else:
        start = min(text_offset, total)
        shown = text[start : start + TEXT_ONLY_PART]
        end = start + len(shown)
        if end < total:
            space = max(shown.rfind(" "), shown.rfind("\n"))
            if space > len(shown) - 200:
                shown = shown[: space + 1]
                end = start + len(shown)
            more["text_next_offset"] = end
            sections = outline(text, end)
        more["text"] = f"characters {start:,}–{end:,} of {total:,}{cut}"
    if "outline_truncated" in limits:
        more["sections"] = (
            "only the first headings were read: sections further down are not "
            "marked (a section named there may run on past its end)"
        )
    return {
        "snapshot_id": snapshot.snapshot_id,
        "session_id": snapshot.session_id,
        "url": snapshot.url,
        "title": snapshot.title,
        "revision": snapshot.revision,
        "detail": "text",
        **({"find": found} if found else {}),
        "more": more,
        **({"sections_after": sections} if sections else {}),
        "text": shown,
        "limitations": sorted(limits),
        "guidance": list(snapshot.guidance),
        "source": snapshot.source,
    }
