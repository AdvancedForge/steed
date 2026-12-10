"""A page's text by its sections, and the places in it that mention some words.

Pages read for agents come as Markdown where the page has an article
(browser/reading/reader_engines: "## Sleep patterns"), so their headings say where each
part of the page is. An agent given only part of a long page (a page sent
with a message, a first read) gets a map of the rest: each section with where
it starts (the offset browser.read_tab reads on from) and its size, so it can
read just the part it needs. One looking for something passes find="words"
and gets only the places that mention them, each with a little text around it
and where it is (round 13, ai: "how long do horses sleep?" read on 40,760
characters of Horse to find one sentence).
"""

import math
import re

HEADING = re.compile(r"^(#{1,6})[ \t]+(\S.*?)[ \t#]*$", re.MULTILINE)
WORD = re.compile(r"[^\W_]+", re.UNICODE)
# Places shown for one find, and the text either side of each.
PASSAGES = 8
REACH = 300
# Places close together make one piece, up to this long.
PIECE_MOST = 1_200
# The most a list of sections takes (a long page's map, not the page).
OUTLINE_ROOM = 1_500


def sections(text):
    """[(level, title, start, size)] for the Markdown headings in text, in
    order: start is where the heading's line begins, and its size runs to the
    next heading (of any level)."""
    found = [
        (len(m[1]), " ".join(m[2].split())[:100], m.start())
        for m in HEADING.finditer(text or "")
    ]
    return [
        (
            level,
            title,
            start,
            (found[i + 1][2] if i + 1 < len(found) else len(text)) - start,
        )
        for i, (level, title, start) in enumerate(found)
    ]


def outline(text, start=0, room=OUTLINE_ROOM):
    """The sections of text from start on, one line each ("## Sleep patterns
    (52310, 2104)": where it starts and how long it is, in characters), within
    room characters: the deepest headings go first when they don't all fit.
    "" when the text has no headings there."""
    found = [s for s in sections(text) if s[2] >= start]
    if not found:
        return ""
    lines = []
    for deepest in range(6, 0, -1):
        fewer = [
            f"{'#' * level} {title} ({at}, {size})"
            for level, title, at, size in found
            if level <= deepest
        ]
        if not fewer:
            break  # Shallower headings than these: none.
        lines = fewer
        if sum(len(line) + 1 for line in lines) <= room:
            break
    kept, used = [], 0
    for line in lines:
        if used + len(line) + 1 > room - 40:
            left = len(lines) - len(kept)
            kept.append(f"… and {left} more section{'s' if left > 1 else ''}")
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join(kept)


def _section_at(found, position):
    title = ""
    for _, name, at, _ in found:
        if at > position:
            break
        title = name
    return title


# Words a question is made of that say nothing about where to look.
COMMON = frozenset(
    "a an and any are as at be by can did do does for from has have how i in "
    "is it its me much my of on or page per says say site tell that the their "
    "them there these this those to was were what when where which who why "
    "with you your".split()
)


def _stem(word):
    """A word as it starts in its other forms: "horses" finds "horse"."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _lines(lowered, start):
    """(line start, line) for each line of lowered from start on."""
    position = start
    for line in lowered[start:].split("\n"):
        yield position, line
        position += len(line) + 1


def passages(text, find, start=0, most=PASSAGES, reach=REACH):
    """The places in text from start on that mention find: the whole phrase
    where it appears, else the lines with the most of its words (a word at the
    start of a longer one counts: "sleep" finds "sleeping"). Returns
    ([(at, section, piece)], how many places in all, where to look on from for
    more of them, or None): at is where piece starts in text (the offset to
    read on from), section the heading it is under. Headings themselves are
    left out when the text under them matches too."""
    text = text or ""
    lowered = text.lower()
    phrase = " ".join((find or "").lower().split())
    words = [w for w in dict.fromkeys(WORD.findall(phrase)) if w not in COMMON]
    if not phrase:
        return [], 0, None
    spots = []  # (match position, match length)
    index = lowered.find(phrase, start)
    while index != -1:
        spots.append((index, len(phrase)))
        index = lowered.find(phrase, index + len(phrase))
    ranked = bool(not spots and words)
    if ranked:
        patterns = [re.compile(r"(?<![^\W_])" + re.escape(_stem(w))) for w in words]
        lines = [
            (at, line, [p.search(line) for p in patterns])
            for at, line in _lines(lowered, start)
        ]
        # A word most lines have ("horses" on Horse) says less than a rare
        # one ("sleep"): each counts by how few lines have it.
        weights = [
            math.log((len(lines) + 1) / (sum(1 for _, _, h in lines if h[i]) + 0.5))
            for i in range(len(words))
        ]
        scored = []
        for at, _line, hits in lines:
            if any(hits):
                score = sum(w for w, hit in zip(weights, hits, strict=True) if hit)
                first = min(hit.start() for hit in hits if hit)
                # To the last place in the line a word is (within a piece).
                last = max(
                    (m.end() for p in patterns for m in p.finditer(_line)),
                    default=first,
                )
                length = min(max(last - first, 1), PIECE_MOST - 2 * reach)
                scored.append((score, at + first, length))
        count = len(scored)
        # The lines that mention the most of the words, in page order.
        scored.sort(key=lambda s: (-s[0], s[1]))
        spots = sorted((at, length) for _, at, length in scored[:most])
    else:
        count = len(spots)

    def heading(spot):
        line_start = lowered.rfind("\n", 0, spot) + 1
        return lowered.startswith("#", line_start)

    if any(not heading(spot) for spot, _ in spots):
        dropped = [s for s in spots if heading(s[0])]
        spots = [s for s in spots if not heading(s[0])]
        if not ranked:
            count -= len(dropped)
    found = sections(text)
    spans, shown = [], 0  # [begin, end, line_start, line_end]
    for spot, length in spots:
        line_start = lowered.rfind("\n", 0, spot) + 1
        line_end = lowered.find("\n", spot)
        line_end = len(text) if line_end == -1 else line_end
        begin = max(line_start, spot - reach)
        end = min(line_end, spot + length + reach)
        last = spans[-1] if spans else None
        if last and spot + length <= last[1]:
            shown += 1  # Inside the piece before.
            continue
        if last and begin <= last[1] and last[3] == line_end:
            if end - last[0] <= PIECE_MOST:
                last[1] = end  # Further on in the same lines: one piece.
                shown += 1
                continue
            begin = last[1]
        if len(spans) >= most:
            break
        spans.append([begin, end, line_start, line_end])
        shown += 1
    pieces = [
        (
            begin,
            _section_at(found, begin),
            ("…" if begin > line_start else "")
            + " ".join(text[begin:end].split())
            + ("…" if end < line_end else ""),
        )
        for begin, end, line_start, line_end in spans
    ]
    rest = spots[shown][0] if shown < len(spots) and not ranked else None
    return pieces, count, rest


def passages_text(pieces):
    """Passages as the agent reads them: "[at 52310, Sleep patterns] …"."""
    return "\n".join(
        f"[at {at}{', ' + section if section else ''}] {piece}"
        for at, section, piece in pieces
    )
