"""What an agent gets when it reads a tab: the page's text (reader_engines.
page_text_script), or for a PDF the PDF's own text.

A PDF shows in Chromium's viewer, which gives page scripts no text at all, so
Steed fetches the file from inside the tab (with the tab's own sign-in, as the
viewer did; usually from its cache) and reads it with Qt's PDF module (pdfium).
"""

import base64
import re

from PyQt6 import sip
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QTimer

from browser import webengine
from browser.agents.pages.page_sections import outline, sections
from browser.agents.tasks.task_messages import MESSAGE_BYTES

PDF_LIMIT = 40 * 1024 * 1024  # bytes
PDF_PAGES = 400
PDF_WAIT_MS = 20000
POLL_MS = 150
START_FETCH = """(() => {
  window.__steedPdfText = null;
  fetch(location.href).then(r => r.blob()).then(b => {
    if (b.size > LIMIT) { window.__steedPdfText = 'error:too large'; return; }
    const reader = new FileReader();
    reader.onload = () => { window.__steedPdfText = reader.result; };
    reader.onerror = () => { window.__steedPdfText = 'error:read'; };
    reader.readAsDataURL(b);
  }).catch(e => { window.__steedPdfText = 'error:' + e; });
  return true;
})()""".replace("LIMIT", str(PDF_LIMIT))


def pdf_text(data: bytes) -> str:
    """The text of a PDF's pages (the first PDF_PAGES), or "" if unreadable."""
    from PyQt6.QtPdf import QPdfDocument

    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    document = QPdfDocument(None)
    document.load(buffer)
    if document.status() != QPdfDocument.Status.Ready:
        return ""
    pages = min(document.pageCount(), PDF_PAGES)
    text = "\n\n".join(document.getAllText(i).text() for i in range(pages))
    document.close()
    return text


def trimmed(sent, total, rest=""):
    """Said after a page cut short to fit a message, to the agent (and the
    chat's chip reads it to say so to you): how much went, where the rest
    is by section (rest, when the page has headings there), and how to read
    on (browser.agents.pages.tab_reading counts the same characters)."""
    return (
        f" … (Only part of this page was sent: its first {sent:,} of {total:,} "
        "characters. "
        + (
            f"The rest, by section (where each starts, its size): {rest}. "
            if rest
            else ""
        )
        + "If the question needs more of it, read on before you "
        f"answer: call browser.read_tab with offset {sent} and this page's "
        "address as url, or with find='words' for just the places that mention "
        "them. What the page doesn't cover, answer from general knowledge and "
        "say that part isn't from the page.)"
    )


# How each such note starts, and the most room one takes.
TRIMMED = " … (Only part of this page was sent"
TRIMMED_ROOM = len(trimmed(9_999_999, 9_999_999).encode())
# A map of the rest of a page cut short, by its sections (round 15: a page
# sent with a message says what is further down, so the agent reads just
# that part): at most this many bytes, out of the room its text had.
REST_ROOM = 500
REST_NOTE_ROOM = len(trimmed(9, 9, "x" * REST_ROOM).encode()) - len(
    trimmed(9, 9).encode()
)


def rest_of(body, sent):
    """The sections of body after its first sent characters, on one line,
    within REST_ROOM bytes ("" when it has no headings there)."""
    room = REST_ROOM
    while room > 0:
        rest = outline(body, sent, room=room).replace("\n", "; ")
        if len(rest.encode()) <= REST_ROOM:
            return rest
        room -= 60
    return ""


# What to do when a page can't be read: said to the agent, which passes it
# on, and shown in the chat with the message (agents.js: "couldn't be read").
READ_FIX = (
    "To ask about it, select the words you mean, right-click and choose Ask "
    "agent ▸ About selection, or paste them in the chat."
)
# Sent instead of a page's text when the tab did not answer in time.
UNREAD = (
    "(Steed couldn't read this page in time, so only its title and address "
    "are here. " + READ_FIX + ")"
)
# Sent instead of a page's text when it has none to give: its words are
# pictures or drawn on a canvas, or it is still loading.
NO_TEXT = (
    "(Steed couldn't read this page: it gave no text, so only its title and "
    "address are here. Its words may be pictures, or it may still be loading. "
    + READ_FIX
    + ")"
)
# How long a tab sent with a message may take to give its text, waking
# included (an unloaded tab loads again first).
READ_WAIT_MS = 8000
# A woken tab still loading by then (a news site waiting on its ads) is read
# as it stands; this long more for that read to answer.
LAST_READ_MS = 2000


# A selection quoted in a message (Ask Agent About Selection, Extract This):
# at most this many characters, ending on a whole word, and said when it is
# shortened.
SELECTION_CHARS = 4000
# The selection's partial words at either end, from the page as it was
# right-clicked ([before, after], each "" when it starts or ends on a word's
# edge): a drag that stopped inside a word ("two-beat pa|ce") quotes the
# whole word. Run in Steed's script world, which shares the page's DOM.
WHOLE_WORDS = r"""(() => {
  const selection = getSelection();
  if (!selection || !selection.rangeCount) return null;
  const range = selection.getRangeAt(0), word = /[\p{L}\p{N}'’_-]/u;
  const inside = (node, at) => node.nodeType === 3 && at > 0 && at < node.data.length
    && word.test(node.data[at - 1]) && word.test(node.data[at]);
  let before = "", after = "";
  const start = range.startContainer, end = range.endContainer;
  if (inside(start, range.startOffset)) {
    let i = range.startOffset;
    while (i > 0 && word.test(start.data[i - 1])) i--;
    before = start.data.slice(i, range.startOffset);
  }
  if (inside(end, range.endOffset)) {
    let j = range.endOffset;
    while (j < end.data.length && word.test(end.data[j])) j++;
    after = end.data.slice(range.endOffset, j);
  }
  return [before.slice(-40), after.slice(0, 40)];
})()"""


def whole_words(selection, around):
    """The selection with the rest of a word it starts or ends inside
    (around: WHOLE_WORDS's answer, or None when the page gave none)."""
    if (
        not isinstance(around, list)
        or len(around) != 2
        or not all(isinstance(part, str) for part in around)
    ):
        return selection
    return around[0] + selection + around[1]


def quoted_selection(text, limit=SELECTION_CHARS):
    """(text, shortened): a selection to quote, at most limit characters and
    ending on a whole word (with "…") when it is longer."""
    if len(text) <= limit:
        return text, False
    cut = text[: limit - 2]
    space = max(cut.rfind(" "), cut.rfind("\n"))
    if space > limit - 200:
        cut = cut[:space]
    return cut.rstrip() + " …", True


def sendable(text):
    """Page text as lines worth sending: no blank lines, table rules or
    control characters, and single spaces."""
    lines = []
    for line in str(text or "").splitlines():
        line = " ".join("".join(c if c >= " " else " " for c in line).split())
        if line and not re.fullmatch(r"[|:\- ]+", line):
            lines.append(line)
    return "\n".join(lines)


# Words a site's name can't be told apart from in a question: a tab named
# only by one of these isn't the one meant ("the news", "the best one").
COMMON_WORDS = frozenset(
    "all app apps best blog both com current docs drive first forum guide "
    "home last mail maps music net new news next old open org other page "
    "post previous review reviews search second shop site star store sun "
    "tab tabs that the these third this those times top video videos web "
    "wiki www".split()
)
# "my headphones tab", "the Sony review page": words naming a tab.
TAB_PHRASE = re.compile(r" (?:my|the|that|your) ((?:\S+ ){1,4}?)(?:tabs?|page) ")
# The page in front meant as well ("compare this page with my RTINGS tab",
# "is this cheaper than on Amazon?", "what does the BBC say here?").
THIS_PAGE = re.compile(r" (?:this|here) ")


def plain_words(text):
    """Text as its words, in lower case, one space apart and padded with a
    space at each end: " using my rtings tab " (a site's dots stay:
    " rtings.com ")."""
    text = re.sub(r"[^\w.]|_", " ", str(text or "").lower())
    text = re.sub(r"\.+(?=\s|$)|(?:^|(?<=\s))\.+", " ", text)
    return " " + " ".join(text.split()) + " "


def site_names(title, url):
    """What a person calls a tab by its site, in plain_words: its address's
    name ("rtings" for www.rtings.com, "bbc" for bbc.co.uk, "guardian" for
    theguardian.com) and the site name its title ends with ("RTINGS.com",
    "The Guardian"), leaving out names a question uses anyway."""
    from urllib.parse import urlsplit

    try:
        host = (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        host = ""
    labels = [part for part in host.split(".") if part]
    found = set()
    if len(labels) >= 2 and not host.replace(".", "").isdigit():
        found.add(".".join(labels).removeprefix("www."))
        body = labels[:-1]
        if len(body) >= 2 and len(labels[-1]) == 2 and len(body[-1]) <= 3:
            body = body[:-1]  # bbc.co.uk, abc.net.au
        if body:
            found.add(body[-1])
    parts = re.split(r"\s+[-|–—·•:]\s+", str(title or "").strip())
    if len(parts) >= 2 and 0 < len(parts[-1]) <= 30 and len(parts[-1].split()) <= 3:
        last = parts[-1].lower()
        found.update((last, re.sub(r"\.(?:com|org|net|io|co\.uk)$", "", last)))
    names = set()
    for name in found:
        name = plain_words(name).strip()
        names.add(name)
        if name.startswith("the ") or (
            name.startswith("the") and "." not in name and len(name) >= 7
        ):
            names.add(name.removeprefix("the").strip())
    return sorted(
        name
        for name in names
        if len(name) >= 3 and name not in COMMON_WORDS and not name.isdigit()
    )


def named_tabs(question, tabs, current=None):
    """The tabs a question names, of tabs [(key, title, url)]: by their
    site ("Using my RTINGS tab…", "what does the Guardian say"), or as "my
    headphones tab" by words of their title. current (a key): the page in
    front, which goes too, first, when it is named as well or the question
    says "this" or "here". [] when the question names no tab but the one in
    front (that one goes, as always). At most three."""
    words = plain_words(question)
    named = [
        key
        for key, title, url in tabs
        if any(f" {name} " in words for name in site_names(title, url))
    ]
    if not named:
        phrase = TAB_PHRASE.search(words)
        wanted = [
            word
            for word in (phrase.group(1).split() if phrase else ())
            if len(word) >= 3 and word not in COMMON_WORDS
        ]
        if wanted:
            named = [
                key
                for key, title, url in tabs
                if all(
                    word in plain_words(f"{title} {' '.join(site_names(title, url))}")
                    for word in wanted
                )
            ]
    if not named or named == [current]:
        return []
    if current is not None and current not in named and THIS_PAGE.search(words):
        named.insert(0, current)
    if current in named:
        named.remove(current)
        named.insert(0, current)
    return named[:3]


# Where the pages attached to a message start (attached_pages' "[label:
# title — address]" lines, as the chat shows them as chips).
ATTACHMENT = re.compile(r"\n*\[(?:Attached tab|This page)(?::[^\]\n]*)?\]\n")


def request_part(message):
    """A message without the pages attached to it: your words, as the
    message box shows them while a new chat connects (the pages' text, and
    the notes for the agent on reading on, go only to the agent)."""
    found = ATTACHMENT.search(str(message or ""))
    return message if found is None else message[: found.start()]


def _cut(text, size):
    """At most size bytes of text's UTF-8, ending on a whole character."""
    return text.encode()[: max(0, size)].decode("utf-8", "ignore")


def attached_pages(request, pages, limit=MESSAGE_BYTES, label="Attached tab"):
    """One message to an agent: your request, then each page as an
    attachment (a "[label: title — address]" line, which the chat shows as a
    chip, and the page's text), all within limit bytes of UTF-8 so it can
    always be sent. Pages share the room fairly: a short page sends all of
    itself and leaves the rest to the others; a page cut short says how much
    of it went and how to read on (trimmed), and one with no room for any
    text goes as its line alone. When even the
    lines do not fit, the last pages stay behind; the request is never cut.
    pages: [(title, address, text)], text None for a page that could not be
    read (read_tab_text) or gave no text, which says so instead; a fourth
    item is that page's own label (the page in front, among tabs)."""
    head = request.strip()
    marks, bodies = [], []
    for title, address, text, *own in pages:
        title = " ".join(str(title or address or "A page").split())
        title = title.replace("]", ")")[:120]
        address = str(address or "").replace("]", "%5D").replace(" ", "%20")[:300]
        marks.append(f"\n\n[{own[0] if own else label}: {title} — {address}]\n")
        body = UNREAD if text is None else sendable(text)
        bodies.append(body or NO_TEXT)
    room = limit - len(head.encode()) - sum(len(m.encode()) for m in marks)
    while marks and room < 0:
        room += len(marks.pop().encode())
        bodies.pop()
    shares, mapped = [0] * len(bodies), [False] * len(bodies)
    left, waiting = room, len(bodies)
    # Smallest first: what a short page does not need goes to the rest.
    for index in sorted(range(len(bodies)), key=lambda i: len(bodies[i].encode())):
        share = max(0, left // waiting)
        size = len(bodies[index].encode())
        if size <= share:
            shares[index] = size
        else:
            shares[index] = share - TRIMMED_ROOM
            # Headings further down: room for a map of them.
            mapped[index] = shares[index] > 4 * REST_NOTE_ROOM and any(
                start >= shares[index] - REST_NOTE_ROOM
                for _, _, start, _ in sections(bodies[index])
            )
            if mapped[index]:
                shares[index] -= REST_NOTE_ROOM
        left -= min(size, share)
        waiting -= 1
    parts = [head]
    for mark, body, share, map_it in zip(marks, bodies, shares, mapped, strict=True):
        if len(body.encode()) <= share:
            parts.append(mark + body)
            continue
        if share <= 0:
            parts.append(mark)  # No room for its text, nor to say so.
            continue
        cut = _cut(body, share)
        # End on a word where one is near, not mid-word.
        space = max(cut.rfind(" "), cut.rfind("\n"))
        cut = (cut[:space] if space > len(cut) - 40 else cut).rstrip()
        rest = rest_of(body, len(cut)) if map_it else ""
        parts.append(mark + cut + trimmed(len(cut), len(body), rest))
    return "".join(parts)


def read_tab_text(tab, config, callback, wait_ms=None):
    """Call callback once with a tab's text, or None when it could not be read
    within wait_ms (always later, never before this returns). A sleeping tab is woken first, as switching to it would:
    a frozen page resumes, and an unloaded or not yet loaded one loads again
    and is read once it has. One still loading when wait_ms is up (a big
    page whose last pictures and ads are slow) is read as it stands: its
    words are usually there long before it finishes. Nothing waits longer
    than wait_ms and LAST_READ_MS."""
    done, waiting = [], []

    def finish(text):
        if done:
            return
        done.append(True)
        for loaded in waiting:
            if not sip.isdeleted(tab):
                tab.loadFinished.disconnect(loaded)
        value = text if isinstance(text, str) else None
        # Given once the engine's task that brought the text has ended: what
        # it leads to may wait for you (a new chat asking "Close a chat?"),
        # and the engine runs nothing else until that task returns.
        QTimer.singleShot(0, lambda: callback(value))

    def time_up():
        if done:
            return
        if not waiting or sip.isdeleted(tab):
            finish(None)
            return
        QTimer.singleShot(LAST_READ_MS, lambda: finish(None))
        read_page_text(tab.page(), config, finish)

    QTimer.singleShot(wait_ms or READ_WAIT_MS, time_up)
    if sip.isdeleted(tab):
        finish(None)
        return
    reload = webengine.tab_state(tab.page()) == webengine.UNLOADED
    load_pending = getattr(tab, "load_pending", None)
    if load_pending is not None and load_pending():
        reload = True  # A tab restored without loading: it loads now.
    if reload:
        # Loaded to be read, not visited: History leaves this load out.
        tab.quiet_history = True
    webengine.wake(tab.page())
    if not reload:
        read_page_text(tab.page(), config, finish)
        return

    def loaded(_ok):
        if not done and not sip.isdeleted(tab):
            read_page_text(tab.page(), config, finish)

    waiting.append(loaded)
    tab.loadFinished.connect(loaded)


def read_page_text(page, config, callback):
    """Call callback(text) with what an agent should get from this page."""
    from browser.reading.reader_engines import page_text_script

    def kind(content_type):
        if sip.isdeleted(page):
            callback("")
        elif content_type == "application/pdf":
            _read_pdf(page, callback)
        else:
            webengine.run_script(
                page, page_text_script(config), callback, world=webengine.STEED_WORLD
            )

    webengine.run_script(
        page, "document.contentType", kind, world=webengine.STEED_WORLD
    )


def _read_pdf(page, callback):
    waited = [0]

    def collected(value):
        if isinstance(value, str) and value.startswith("data:"):
            try:
                data = base64.b64decode(value.split(",", 1)[1])
            except (ValueError, IndexError):
                callback("")
                return
            callback(pdf_text(data))
        elif isinstance(value, str) and value.startswith("error:"):
            callback("")
        elif waited[0] >= PDF_WAIT_MS or sip.isdeleted(page):
            callback("")
        else:
            waited[0] += POLL_MS
            QTimer.singleShot(POLL_MS, poll)

    def poll():
        if sip.isdeleted(page):
            callback("")
            return
        webengine.run_script(
            page, "window.__steedPdfText", collected, world=webengine.STEED_WORLD
        )

    webengine.run_script(
        page, START_FETCH, lambda _: poll(), world=webengine.STEED_WORLD
    )
