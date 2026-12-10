"""Margin notes: an answer about words you selected, beside them on the page.

Ask Agent ▸ Explain, Define or Translate on a selection asks your agent a quick
question (the assistant quick jobs use: Settings → Agents → Quick jobs, your
sidebar agent unless you chose another, such as a model of your own) and shows
the answer as a soft note in the page's margin beside the words, in the
agent's colour, with a thin line to them (design reviews, 2026-12-02: "the
agent is ambient: it works on the page; the sidebar is the transcript"). A
click opens a long answer out; Keep in chat takes it to the sidebar, where
you can carry on; × or another page closes it.

The note lives in Steed's own script world, in a closed shadow root under an
element with a name of its own each time: the page's scripts can see neither
the answer nor its buttons, and nothing in the page moves (the note floats
over it, absolutely placed). Where a page can't show one (a PDF, words in a
frame, Steed's own pages) the question goes to the sidebar as before, and the
setting (selection_answers) sends every answer there.

The quick question carries only the words, the paragraph they are in, and
the page's title and address; the assistant answers with text and gets no
browser access.
"""

import json
import secrets
import weakref

from PyQt6 import sip
from PyQt6.QtCore import QObject, QUrl

from browser import webengine

PREFIX = "\x01steednote "
SETTING = "selection_answers"
WHERE = (("margin", "Beside the words, as a note"), ("sidebar", "In the agent sidebar"))
DEFAULT = "margin"
# The words sent: at most this many characters of the selection, and of the
# paragraph around it.
MOST_WORDS = 2000
MOST_AROUND = 1200

PROMPT = """{question}

The words{source}:
\"\"\"
{words}
\"\"\"
{around}
Answer for a small note beside the words on the page: plain text, at most 90
words, no heading; a short list only if it really helps."""

AROUND = """
The paragraph they are in:
\"\"\"
{around}
\"\"\"
"""

# The note, in Steed's own script world (STEED_WORLD): mounted beside the
# selection, or {ok: false} where the page can't show one.
MOUNT = r"""
((p) => {
  const W = 300, GAP = 36, EDGE = 12;
  const notes = window.__steedNotes || (window.__steedNotes = new Map());
  const say = (action, id) => { try { console.debug('\x01steednote ' + JSON.stringify({token: p.token, action, id})); } catch (error) {} };
  const selection = getSelection();
  if (!selection || !selection.rangeCount || selection.isCollapsed) return {ok: false};
  const range = selection.getRangeAt(0).cloneRange();
  const anchor = range.commonAncestorContainer;
  const element = anchor.nodeType === 1 ? anchor : anchor.parentElement;
  if (!element || element.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])')) return {ok: false};
  const boxes = () => [...range.getClientRects()].filter(r => r.width >= 1 && r.height >= 1);
  if (!boxes().length) return {ok: false};
  // The paragraph the words are in, for the agent.
  const block = element.closest('p, li, dd, dt, blockquote, td, th, figcaption, h1, h2, h3, h4, h5, h6, pre') || element;
  let around = (block.innerText || '').replace(/\s+/g, ' ').trim();
  if (around.length > p.most) {
    const at = Math.max(0, around.indexOf(p.words.slice(0, 40)));
    around = around.slice(Math.max(0, at - p.most / 2), at + p.most / 2);
  }
  const make = (tag, className, text) => { const node = document.createElement(tag); if (className) node.className = className; if (text) node.textContent = text; return node; };
  const host = document.createElement(p.element);
  for (const [key, value] of Object.entries({all: 'initial', position: 'absolute', left: '0', top: '0', width: '0', height: '0',
    overflow: 'visible', display: 'block', 'pointer-events': 'none', 'z-index': '2147483647'})) host.style.setProperty(key, value, 'important');
  let root;
  try { root = host.attachShadow({mode: 'closed'}); } catch (error) { return {ok: false}; }
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(p.css);
  root.adoptedStyleSheets = [sheet];
  // The note wears the page's light or dark (it sits on the page), or dark
  // where Steed shows websites dark.
  const shade = node => { const m = node && getComputedStyle(node).backgroundColor.match(/[\d.]+/g); return m && (m.length < 4 || +m[3] > 0.5) ? m.slice(0, 3).map(Number) : null; };
  const back = shade(document.body) || shade(document.documentElement);
  const dark = p.dark_pages || (back ? (0.2126 * back[0] + 0.7152 * back[1] + 0.0722 * back[2]) / 255 < 0.45
    : matchMedia('(prefers-color-scheme: dark)').matches && getComputedStyle(document.documentElement).colorScheme.includes('dark'));
  const wrap = make('div', 'wrap' + (dark ? ' dark' : ''));
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'link'); svg.setAttribute('width', '1'); svg.setAttribute('height', '1');
  const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  svg.append(line);
  const marks = make('div', 'marks');
  const note = make('section', 'note thinking');
  note.setAttribute('role', 'note'); note.setAttribute('aria-label', p.label + ': your agent\'s note');
  note.draggable = true;
  const head = make('div', 'head'), dot = make('span', 'dot'), kind = make('span', 'kind', p.label), who = make('span', 'who', p.agent);
  const close = make('button', 'close', '×');
  close.type = 'button'; close.title = 'Close'; close.setAttribute('aria-label', 'Close the note');
  head.append(dot, kind, who, close);
  const body = make('div', 'body');
  body.setAttribute('aria-live', 'polite');
  const thinking = make('span', 'dots');
  thinking.setAttribute('aria-label', p.agent + ' is answering');
  for (let i = 0; i < 3; i++) thinking.append(make('i'));
  body.append(thinking);
  const foot = make('div', 'foot');
  const keep = make('button', 'keep', p.keep);
  keep.type = 'button';
  foot.append(keep);
  foot.hidden = true;
  note.append(head, body, foot);
  wrap.append(svg, marks, note);
  root.append(wrap);
  // Plain text with **bold**, code and short lists, built as text.
  const inline = (target, text) => {
    for (const part of text.split(/(\*\*[^*]+\*\*|\x60[^\x60]+\x60)/)) {
      if (/^\*\*[^*]+\*\*$/.test(part)) target.append(make('b', '', part.slice(2, -2)));
      else if (/^\x60[^\x60]+\x60$/.test(part)) target.append(make('code', '', part.slice(1, -1)));
      else if (part) target.append(document.createTextNode(part.replace(/(^|\s)[*_]([^*_\s][^*_]*)[*_]/g, '$1$2')));
    }
  };
  const bullet = /^\s*(?:[-*•]|\d+[.)])\s+/;
  const render = text => {
    body.replaceChildren();
    for (const para of text.trim().split(/\n\s*\n/)) {
      const lines = para.split('\n').map(l => l.trim()).filter(Boolean);
      if (!lines.length) continue;
      if (lines.length > 1 && lines.every(l => bullet.test(l))) {
        const list = make('ul');
        for (const l of lines) { const item = make('li'); inline(item, l.replace(bullet, '')); list.append(item); }
        body.append(list);
      } else { const block = make('p'); inline(block, lines.join(' ').replace(/^#+\s*/, '')); body.append(block); }
    }
  };
  const remove = () => {
    host.remove(); notes.delete(p.id);
    if (notes.size) return;
    removeEventListener('resize', window.__steedNotesPlace);
    document.removeEventListener('scroll', window.__steedNotesPlace, {capture: true});
    window.__steedNotesGrew.disconnect();
  };
  const place = () => {
    const rects = boxes();
    if (!rects.length) return;
    const vw = document.documentElement.clientWidth, sx = scrollX, sy = scrollY;
    const top = Math.min(...rects.map(r => r.top)), bottom = Math.max(...rects.map(r => r.bottom));
    const left = Math.min(...rects.map(r => r.left));
    const first = rects[0], last = rects[rects.length - 1];
    // The column the words are in: their paragraph's box (not a word's own),
    // or a wider block around it that still leaves room beside it for the
    // note (the right first, as in a book's margin).
    let column = null, side = 'below';
    for (let el = element; el && el !== document.documentElement; el = el.parentElement) {
      const display = getComputedStyle(el).display;
      if (display.startsWith('inline') || display === 'contents') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 120 || r.height < 1) continue;
      const roomRight = vw - r.right >= W + GAP + EDGE, roomLeft = r.left >= W + GAP + EDGE;
      if (side === 'below') side = roomRight ? 'right' : roomLeft ? 'left' : 'none';
      if (side === 'none' || (side === 'right' ? !roomRight : !roomLeft)) break;
      column = r;
    }
    if (!column) side = 'below';
    let x, y, from;
    // The line runs in the gutter, from the column's edge level with the
    // words to the note (never across the text); the words are underlined.
    if (side === 'right') {
      x = Math.min(column.right + GAP, vw - W - EDGE); y = top - 10;
      from = [Math.min(column.right + 6, x - 4), last.top + last.height / 2];
    } else if (side === 'left') {
      x = Math.max(EDGE, column.left - GAP - W); y = top - 10;
      from = [Math.max(column.left - 6, x + W + 4), first.top + first.height / 2];
    } else {
      x = Math.max(EDGE, Math.min(left - 16, vw - W - EDGE)); y = bottom + 14;
      from = [Math.max(x + 18, Math.min(last.left + last.width / 2, x + W - 18)), bottom + 2];
    }
    // Below the other notes it would cover.
    const height = note.offsetHeight || 80;
    for (let tries = 0; tries < 8; tries++) {
      const hit = [...notes.values()].find(o => o.id !== p.id && o.box && x < o.box.x - sx + W && o.box.x - sx < x + W
        && y + sy < o.box.y + o.box.h + 8 && o.box.y < y + sy + height + 8);
      if (!hit) break;
      y = hit.box.y + hit.box.h + 10 - sy;
    }
    note.style.left = (x + sx) + 'px'; note.style.top = (y + sy) + 'px';
    entry.box = {x: x + sx, y: y + sy, h: height};
    const to = side === 'right' ? [x, y + 17] : side === 'left' ? [x + W, y + 17] : [from[0], y];
    const ax = from[0] + sx, ay = from[1] + sy, bx = to[0] + sx, by = to[1] + sy, bend = (bx - ax) / 2;
    line.setAttribute('d', side === 'below' ? 'M' + ax + ' ' + ay + ' L' + bx + ' ' + by
      : 'M' + ax + ' ' + ay + ' C' + (ax + bend) + ' ' + ay + ' ' + (bx - bend) + ' ' + by + ' ' + bx + ' ' + by);
    note.style.setProperty('--origin', side === 'right' ? 'left top' : side === 'left' ? 'right top' : 'center top');
    marks.replaceChildren(...rects.map(r => {
      const mark = make('i', 'mark');
      mark.style.left = (r.left + sx) + 'px'; mark.style.top = (r.bottom + sy - 1) + 'px'; mark.style.width = r.width + 'px';
      return mark;
    }));
  };
  const entry = {
    id: p.id, place, remove,
    // For Steed's own checks (this world only): what the note says, its
    // state, and pressing its buttons.
    text: () => body.innerText, state: () => note.className, side: () => note.style.getPropertyValue('--origin'),
    at: () => ({left: parseFloat(note.style.left), top: parseFloat(note.style.top), width: note.offsetWidth}),
    press: name => ({close, keep})[name].click(),
    drag: () => { const data = new DataTransfer(); note.dispatchEvent(new DragEvent('dragstart', {dataTransfer: data, bubbles: true})); return [...data.types].map(type => [type, data.getData(type)]); },
    fill: q => {
      note.classList.remove('thinking');
      if (q.answer) { render(q.answer); note.classList.add('answered'); }
      else { body.replaceChildren(make('p', 'failed', q.error || '')); note.classList.add('failed'); keep.textContent = q.retry; }
      foot.hidden = false;
      // A short answer shows whole; a long one opens out with a click.
      requestAnimationFrame(() => { note.classList.toggle('long', body.scrollHeight > body.clientHeight + 2); place(); });
    },
  };
  close.addEventListener('click', event => { event.stopPropagation(); remove(); say('close', p.id); });
  keep.addEventListener('click', event => { event.stopPropagation(); say('keep', p.id); });
  note.addEventListener('click', () => { if (note.classList.contains('long') || note.classList.contains('open')) { note.classList.toggle('open'); place(); } });
  note.addEventListener('keydown', event => { if (event.key === 'Escape') { event.stopPropagation(); remove(); say('close', p.id); } });
  // Dragged to the sidebar, it is kept there: only a pass Steed checks
  // goes with it, never the answer.
  note.addEventListener('dragstart', event => {
    event.dataTransfer.setData('application/x-steed-note', p.pass);
    event.dataTransfer.effectAllowed = 'copy';
  });
  if (notes.get(p.id)) notes.get(p.id).remove();
  notes.set(p.id, entry);
  document.documentElement.append(host);
  place();
  // Placed again as the page moves under it: the window resized, a box
  // scrolled inside the page (an app's own scrolling pane), the page grew.
  if (!window.__steedNotesPlace) {
    let queued = false;
    window.__steedNotesPlace = () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; for (const n of notes.values()) n.place(); });
    };
    window.__steedNotesGrew = new ResizeObserver(window.__steedNotesPlace);
  }
  addEventListener('resize', window.__steedNotesPlace);
  document.addEventListener('scroll', window.__steedNotesPlace, {capture: true, passive: true});
  if (document.body) window.__steedNotesGrew.observe(document.body);
  return {ok: true, around, title: document.title};
})
"""

# Fill a note (its answer, or why there is none); remove notes.
FILL = (
    "((p) => { const n = window.__steedNotes && window.__steedNotes.get(p.id);"
    " if (n) n.fill(p); return !!n; })"
)
REMOVE = (
    "((ids) => { for (const id of ids) { const n = window.__steedNotes &&"
    " window.__steedNotes.get(id); if (n) n.remove(); } return true; })"
)

CSS = """
:host { all: initial; }
.wrap { --agent: #6a3fc4; --agent-text: #5a31b5; --card: rgb(251 249 255 / .96); --ink: #1d1a26;
  --muted: #5f5a6e; --edge: rgb(106 63 196 / .28); --soft: rgb(106 63 196 / .10);
  --ease: cubic-bezier(.2, .8, .2, 1); position: absolute; left: 0; top: 0; }
.wrap.dark { --agent: #c4a8ff; --agent-text: #d8c6ff; --card: rgb(31 28 42 / .96); --ink: #eeeaf7;
  --muted: #a8a2bb; --edge: rgb(196 168 255 / .30); --soft: rgb(196 168 255 / .12); }
svg.link { position: absolute; left: 0; top: 0; overflow: visible; pointer-events: none; }
svg.link path { fill: none; stroke: var(--agent); stroke-width: 1.25; stroke-linecap: round; opacity: .6;
  stroke-dasharray: 1200; stroke-dashoffset: 1200; animation: draw .45s .08s var(--ease) forwards; }
.mark { position: absolute; height: 2px; border-radius: 1px; background: var(--agent); opacity: .5;
  pointer-events: none; }
.note { position: absolute; width: 300px; box-sizing: border-box; padding: 10px 12px 12px;
  pointer-events: auto; font: 400 13px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  color: var(--ink); text-align: left; background: var(--card); border: 1px solid var(--edge);
  border-radius: 14px; box-shadow: 0 8px 24px rgb(0 0 0 / .16), 0 0 0 4px var(--soft);
  backdrop-filter: blur(16px) saturate(1.4); transform-origin: var(--origin, left top);
  animation: arrive .19s var(--ease) both; cursor: default; }
.note.long, .note.open { cursor: pointer; }
.head { display: flex; align-items: center; gap: 6px; min-height: 22px; font-size: 12px;
  font-weight: 650; color: var(--agent-text); }
.dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--agent);
  box-shadow: 0 0 0 3px var(--soft); }
.note.thinking .dot { animation: pulse 1.2s ease-in-out infinite; }
.who { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  color: var(--muted); font-weight: 500; }
.close { all: unset; margin-left: auto; display: grid; place-items: center; flex: none; width: 22px;
  height: 22px; border-radius: 6px; color: var(--muted); font-size: 16px; line-height: 1;
  cursor: pointer; }
.close:hover { background: var(--soft); color: var(--ink); }
.close:focus-visible, .keep:focus-visible { outline: 2px solid var(--agent); outline-offset: 2px; }
.body { margin-top: 6px; max-height: 9em; overflow: hidden; }
.note.long:not(.open) .body { -webkit-mask-image: linear-gradient(#000 62%, transparent);
  mask-image: linear-gradient(#000 62%, transparent); }
.note.open .body { max-height: min(60vh, 420px); overflow: auto; }
.body p { margin: 0 0 6px; } .body p:last-child { margin-bottom: 0; }
.body ul { margin: 0 0 6px; padding-left: 18px; } .body li { margin: 2px 0; }
.body code { font: 12px/1.4 ui-monospace, monospace; padding: 0 3px; border-radius: 4px;
  background: var(--soft); }
.body .failed { color: var(--muted); }
.dots { display: inline-flex; gap: 4px; padding: 6px 0 2px; }
.dots i { width: 6px; height: 6px; border-radius: 50%; background: var(--agent); opacity: .35;
  animation: blink 1s ease-in-out infinite; }
.dots i:nth-child(2) { animation-delay: .15s; } .dots i:nth-child(3) { animation-delay: .3s; }
.foot { display: flex; gap: 8px; margin-top: 10px; } .foot[hidden] { display: none; }
.keep { all: unset; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--edge);
  color: var(--agent-text); font-size: 12px; font-weight: 600; cursor: pointer; }
.keep:hover { background: var(--soft); }
@keyframes arrive { from { opacity: 0; transform: scale(.96) translateY(4px); } }
@keyframes draw { to { stroke-dashoffset: 0; } }
@keyframes blink { 50% { opacity: 1; } }
@keyframes pulse { 50% { box-shadow: 0 0 0 6px var(--soft); } }
@keyframes fade { from { opacity: 0; } }
@media (prefers-reduced-motion: reduce) {
  .note { animation: fade .12s both; }
  svg.link path { animation: none; stroke-dashoffset: 0; }
  .dots i, .note.thinking .dot { animation: none; opacity: .7; }
}
"""


def answers_beside(config):
    """Whether answers about a selection go beside the words (else to the
    sidebar): Settings → Agents."""
    value = config.get(SETTING, DEFAULT) if config is not None else DEFAULT
    return value != "sidebar"


def prompt(question, words, around="", title="", address=""):
    """What the assistant is asked: the question, the words and where they
    are."""
    named = " ".join(part for part in (f"“{title}”" if title else "", address) if part)
    source = f" (from the page {named})" if named else ""
    words = words[:MOST_WORDS]
    around = " ".join(str(around or "").split())[:MOST_AROUND]
    extra = AROUND.format(around=around) if around and around != words else ""
    return PROMPT.format(question=question, source=source, words=words, around=extra)


class Note:
    """One note: its words and question, and its answer once given."""

    def __init__(self, note_id, tab, words, question, label, address):
        self.id = note_id
        self.tab = weakref.ref(tab)
        self.words, self.question, self.label = words, question, label
        self.address = address
        self.title = ""
        self.answer = ""
        self.agent = ""
        self.asking = None
        # What a drag to the sidebar carries: this, never the answer.
        self.pass_ = secrets.token_hex(12)


class MarginNotes(QObject):
    """A window's margin notes."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        # Every message from a note carries this; the page never sees it.
        self.token = secrets.token_hex(16)
        self.notes = {}
        self._watched = weakref.WeakSet()

    # ----- Asking ------------------------------------------------------

    def ask(self, tab, words, question, label):
        """Answer beside the words when this page can show a note; False
        (nothing asked) when the answer belongs in the sidebar."""
        from browser.agents.providers import agent_once

        window = self.window
        if not answers_beside(window.config) or not window.asks_with_page(tab):
            return False
        command = agent_once.agent_command(window.config)
        words = " ".join(str(words or "").split())
        if command is None or not words:
            return False
        address = _page(tab.url())
        note = Note(secrets.token_hex(8), tab, words, question, label, address)
        name = agent_once.agent_name(command)
        note.agent = name[:1].upper() + name[1:]
        self.notes[note.id] = note
        self._watch(tab)
        params = {
            "token": self.token,
            "id": note.id,
            "pass": note.pass_,
            "words": words[:200],
            "label": label,
            "agent": note.agent,
            "keep": "Keep in chat",
            "dark_pages": bool(window.config.get("dark_pages", False)),
            "most": MOST_AROUND,
            "element": "steed-note-" + secrets.token_hex(4),
            "css": CSS,
        }

        def mounted(result):
            if self.notes.get(note.id) is not note or sip.isdeleted(tab):
                return
            if not isinstance(result, dict) or result.get("ok") is not True:
                # No note here (a PDF, words in a frame): the sidebar answers.
                self.notes.pop(note.id, None)
                window.ask_agent(tab, selection=words, question=question)
                return
            note.title = str(result.get("title") or "")[:200]
            ask = agent_once.AgentOnce(
                command,
                prompt(question, words, result.get("around", ""), note.title, address),
                self,
            )
            note.asking = ask
            ask.answered.connect(lambda text: self._answered(note, text))
            ask.failed.connect(lambda reason: self._failed(note, reason))

        webengine.run_script(
            tab.page(),
            f"{MOUNT}({json.dumps(params)})",
            mounted,
            world=webengine.STEED_WORLD,
        )
        return True

    def _answered(self, note, text):
        note.asking = None
        note.answer = str(text or "").strip() or "(No answer.)"
        self._fill(note, {"answer": note.answer})

    def _failed(self, note, reason):
        note.asking = None
        self._fill(note, {"error": str(reason), "retry": "Ask in chat"})

    def _fill(self, note, values):
        tab = note.tab()
        if tab is None or sip.isdeleted(tab) or self.notes.get(note.id) is not note:
            return
        webengine.run_script(
            tab.page(),
            f"{FILL}({json.dumps({'id': note.id, **values})})",
            world=webengine.STEED_WORLD,
        )

    # ----- From the note -----------------------------------------------

    def received(self, tab, message):
        """A note's button (its console message, with the window's token)."""
        try:
            said = json.loads(message[len(PREFIX) :])
        except ValueError:
            return
        if not isinstance(said, dict) or said.get("token") != self.token:
            return
        note = self.notes.get(said.get("id"))
        if note is None or note.tab() is not tab:
            return
        if said.get("action") == "close":
            self._drop(note)
        elif said.get("action") == "keep":
            self.keep(note.id)

    def keep(self, note_id):
        """Keep in chat: the question and its answer go to a chat about this
        page in the sidebar, where you can carry on; the note goes. Not
        answered (yet, or at all): the question goes to the sidebar as Ask
        Agent's always did. True once kept."""
        note = self.notes.get(note_id)
        tab = note.tab() if note is not None else None
        if tab is None or sip.isdeleted(tab) or tab not in self.window.tabs:
            return False
        if not note.answer:
            self._drop(note)
            self.window.ask_agent(tab, selection=note.words, question=note.question)
            return True
        if not self.window.keep_note_in_chat(tab, note):
            # No chat to keep it in (no agent can start one): the note stays.
            self.window.status_bar.showMessage(
                "No chat could open to keep the note: set up an agent in the sidebar.",
                6000,
            )
            return False
        self._drop(note)
        return True

    def kept_by_pass(self, value):
        """A note dropped on the sidebar (its pass): kept as Keep in chat
        keeps it. True once kept."""
        note = next(
            (
                n
                for n in self.notes.values()
                if isinstance(value, str) and secrets.compare_digest(n.pass_, value)
            ),
            None,
        )
        return self.keep(note.id) if note is not None else False

    # ----- Going -----------------------------------------------------------

    def _watch(self, tab):
        if tab in self._watched:
            return
        self._watched.add(tab)
        tab.urlChanged.connect(lambda url, tab=tab: self._page_changed(tab, url))
        tab.destroyed.connect(lambda *_: self._tab_gone())

    def _page_changed(self, tab, url):
        """Another page (not another part of this one): its notes go."""
        if sip.isdeleted(tab):
            return
        address = _page(url)
        for note in [n for n in self.notes.values() if n.tab() is tab]:
            if note.address != address:
                self._drop(note)

    def _tab_gone(self):
        for note in [n for n in self.notes.values() if n.tab() is None]:
            self._drop(note, remove=False)

    def _drop(self, note, remove=True):
        """A note goes: its question stops, its box leaves the page."""
        self.notes.pop(note.id, None)
        if note.asking is not None:
            note.asking.stop()
            note.asking = None
        tab = note.tab()
        if remove and tab is not None and not sip.isdeleted(tab):
            webengine.run_script(
                tab.page(),
                f"{REMOVE}({json.dumps([note.id])})",
                world=webengine.STEED_WORLD,
            )

    def close(self):
        """The window closes: every question stops."""
        for note in list(self.notes.values()):
            self._drop(note, remove=False)


def _page(url):
    """A page's address without its #part (a part of it is the same page)."""
    return QUrl(url).adjusted(QUrl.UrlFormattingOption.RemoveFragment).toString()
