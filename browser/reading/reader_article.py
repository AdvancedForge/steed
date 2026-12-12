"""Reader view's article, without its panel: the scripts that pick it out of a
page (in Steed's own script world) and tell whether a page reads as one, and
the check of what they return.
"""

import json

from PyQt6.QtCore import QUrl

BLOCK_TYPES = ("h1", "h2", "h3", "p", "li", "quote", "pre", "caption", "img")
MAX_BLOCKS = 600
MAX_TEXT = 20000
MIN_ARTICLE = 400  # characters; less is not an article

# Footnote markers are dropped, so their numbers never run into the words
# ("consoles.1", "(~2%).23"): a raised link to a note, a bracketed mark
# ("[2]", "[citation needed]"), and a note's link back ("^", "↩").
# Other raised text (m², 1st) stays.
FOOTNOTES = r"""
const isFootnote = node => node.tagName === 'SUP'
  ? !!node.querySelector('a[href^="#"]') || /^\[[^\]]*\]$/.test(node.textContent.trim())
  : node.tagName === 'A' && /^#/.test(node.getAttribute('href') || '')
    && /^[\s^↩↑⤴]+$/.test(node.textContent);
const dropFootnotes = root => root.querySelectorAll('sup, a').forEach(
  node => isFootnote(node) && node.remove());
"""
# A block of the page's text spaced as the page shows it: Defuddle puts a
# space between inline elements, so Wikipedia's pronunciation /vɪm/ (a span a
# letter) read "/ v ɪ m /" and "<b>v</b>i <b>im</b>proved" "v i im proved"
# (power, round 12). Found in the page's shown text (footnote marks aside),
# a block takes its spaces from there; text not found there (rewritten by
# the extractor, or hidden) stays as it was.
PAGE_SPACING = r"""
let shownText = null;
const pageSpacing = () => {
  if (shownText) return shownText;
  const text = ((document.body && document.body.innerText) || '')
    .replace(/\[[^\[\]\n]{1,40}\]/g, '');
  const letters = [], gaps = new Uint8Array(text.length + 1);
  let gap = false;
  for (let i = 0; i < text.length; i++) {
    if (/\s/.test(text[i])) { gap = true; continue; }
    if (gap && letters.length) gaps[letters.length] = 1;
    gap = false;
    letters.push(text[i]);
  }
  return (shownText = {letters: letters.join(''), gaps});
};
const respace = value => {
  const bare = value.replace(/\s+/g, '');
  if (bare.length < 2 || bare.length === value.length) return value;
  const shown = pageSpacing(), at = shown.letters.indexOf(bare);
  if (at < 0) return value;
  let out = bare[0];
  for (let i = 1; i < bare.length; i++) out += (shown.gaps[at + i] ? ' ' : '') + bare[i];
  return out;
};
"""
EXTRACT = (
    r"""(() => {"""
    + FOOTNOTES
    + PAGE_SPACING
    + r"""
  const MAX_BLOCKS = 600, MAX_CHARS = 250000;
  const noise = /comment|footer|footnote|sidebar|sponsor|\bad[s-]|advert|promo|related|share|social|\bnav|menu|cookie|banner|subscribe|newsletter|popup|modal/i;
  const content = /article|content|main|post|entry|story|body/i;
  const text = e => (e.innerText || '').trim();
  const linkShare = e => {
    let links = 0;
    e.querySelectorAll('a').forEach(a => { links += text(a).length; });
    return links / (text(e).length || 1);
  };
  const scores = new Map();
  document.querySelectorAll('p, pre, blockquote, li').forEach(p => {
    const length = text(p).length;
    if (length < 30) return;
    let node = p.parentElement;
    for (let depth = 0; node && depth < 3; depth++, node = node.parentElement) {
      scores.set(node, (scores.get(node) || 0) + (1 + Math.min(length / 100, 3)) / (depth + 1));
    }
  });
  let best = null, top = 0;
  for (const [node, raw] of scores) {
    const name = (typeof node.className === 'string' ? node.className : '') + ' ' + node.id;
    let score = raw * (1 - linkShare(node));
    if (noise.test(name) && !content.test(name)) score *= 0.3;
    if (node.tagName === 'ARTICLE' || node.tagName === 'MAIN') score *= 1.3;
    if (score > top) { top = score; best = node; }
  }
  if (!best) return JSON.stringify({ok: false});
  const kinds = {H1: 'h2', H2: 'h2', H3: 'h3', H4: 'h3', H5: 'h3', H6: 'h3', P: 'p', LI: 'li',
    BLOCKQUOTE: 'quote', PRE: 'pre', FIGCAPTION: 'caption', IMG: 'img'};
  let images = 0;
  const selector = Object.keys(kinds).join(',');
  const blocks = []; let chars = 0;
  for (const node of best.querySelectorAll(selector)) {
    if (blocks.length >= MAX_BLOCKS || chars >= MAX_CHARS) break;
    // Text inside a list item or quote belongs to that block.
    const outer = node.parentElement && node.parentElement.closest(selector);
    if (outer && best.contains(outer)) continue;
    let hidden = false;
    for (let up = node; up && up !== best; up = up.parentElement) {
      const name = (typeof up.className === 'string' ? up.className : '') + ' ' + up.id;
      if (up.hidden || up.getAttribute('aria-hidden') === 'true' || (noise.test(name) && !content.test(name))) { hidden = true; break; }
    }
    if (hidden || !node.getClientRects().length) continue;
    const kind = kinds[node.tagName];
    if (kind === 'img') {
      // Only images the page shows at a useful size, from the web.
      const box = node.getBoundingClientRect();
      const source = node.currentSrc || node.src || '';
      if (images < 30 && box.width >= 120 && box.height >= 60 && /^https?:/.test(source)) {
        blocks.push({type: 'img', text: (node.alt || '').trim().slice(0, 300) || ' ', src: source.slice(0, 2000)});
        images++;
      }
      continue;
    }
    let value = kind === 'pre' ? node.innerText.replace(/\s+$/, '') : text(node).replace(/\s+/g, ' ');
    if (kind !== 'pre' && [...node.querySelectorAll('sup, a')].some(isFootnote)) {
      // A copy without its footnote markers (the page itself is not changed).
      const copy = node.cloneNode(true);
      dropFootnotes(copy);
      value = respace(copy.textContent.replace(/\s+/g, ' ').trim());
    }
    if (!value || (kind !== 'pre' && kind[0] !== 'h' && value.length < 40 && linkShare(node) > 0.5)) continue;
    blocks.push({type: kind, text: value.slice(0, 20000)});
    chars += value.length;
  }
  const meta = name => {
    const tag = document.querySelector(`meta[property="${name}"], meta[name="${name}"]`);
    return tag ? (tag.getAttribute('content') || '').trim() : '';
  };
  const bylineNode = document.querySelector('[rel="author"], .byline, .author, [itemprop="author"]');
  return JSON.stringify({
    ok: true,
    title: meta('og:title') || document.title || '',
    byline: meta('author') || (bylineNode ? text(bylineNode).replace(/\s+/g, ' ').slice(0, 200) : ''),
    site: meta('og:site_name') || location.hostname,
    blocks,
  });
})()"""
)


# Whether a page reads as an article, the way Firefox decides to show its
# Reader View button (Readability's isProbablyReaderable): visible paragraphs
# of 140 characters or more, outside comments, menus and the like, add up to
# a score over 20.
READERABLE = r"""(() => {
  const unlikely = /-ad-|hidden|^hid$| hid$| hid |^hid |banner|combx|comment|community|cover-wrap|disqus|extra|footer|gdpr|header|legends|menu|related|remark|replies|rss|shoutbox|sidebar|skyscraper|social|sponsor|supplemental|ad-break|agegate|pagination|pager|popup|yom-remote/i;
  const likely = /and|article|body|column|content|main|shadow/i;
  let score = 0;
  for (const node of document.querySelectorAll('p, pre, article')) {
    if (!node.getClientRects().length) continue;
    const name = (typeof node.className === 'string' ? node.className : '') + ' ' + node.id;
    if (unlikely.test(name) && !likely.test(name)) continue;
    if (node.matches('li p')) continue;
    const length = (node.textContent || '').trim().length;
    if (length < 140) continue;
    score += Math.sqrt(length - 140);
    if (score > 20) return true;
  }
  return false;
})()"""


def article(raw) -> dict | None:
    """Check the page's answer; None when it is not a readable article."""
    try:
        data = (
            json.loads(raw) if isinstance(raw, str) and len(raw) < 4_000_000 else None
        )
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("ok") is not True:
        return None
    blocks = []
    for block in data.get("blocks", [])[:MAX_BLOCKS]:
        if not isinstance(block, dict) or not isinstance(block.get("text"), str):
            continue
        if block.get("type") == "img":
            source = QUrl(block.get("src") if isinstance(block.get("src"), str) else "")
            if source.scheme() in ("http", "https") and source.isValid():
                alt = block["text"].strip()[:300]
                blocks.append({"type": "img", "text": alt, "src": source.toString()})
        elif block.get("type") in BLOCK_TYPES and block["text"].strip():
            blocks.append({"type": block["type"], "text": block["text"][:MAX_TEXT]})
    if (
        sum(len(b["text"]) for b in blocks if b["type"] not in ("h2", "img"))
        < MIN_ARTICLE
    ):
        return None

    def short(key, limit):
        value = data.get(key)
        return value.strip()[:limit] if isinstance(value, str) else ""

    words = sum(len(b["text"].split()) for b in blocks if b["type"] != "img")
    return {
        "title": short("title", 300),
        "byline": short("byline", 200),
        "site": short("site", 200),
        "minutes": max(1, round(words / 230)),
        "blocks": blocks,
        # The article view left out most of the page: this is its main
        # content (reader_engines.extract_script), and the reader says so.
        "whole": data.get("whole") is True,
    }
