const $ = id => document.getElementById(id);
// The colour buttons only: the page's root is marked data-theme too (light or
// dark), and wiring it made every click set the colours back (Sepia and Dark
// did nothing: everyday review, round 9).
const themeButtons = [...document.querySelectorAll('.themes button[data-theme]')];
const fontButtons = [...document.querySelectorAll('.fonts button[data-font]')];
const widthButtons = [...document.querySelectorAll('.widths button[data-width]')];
let state = null, bridge = null, sequence = 0, context = null;
function command(action, extra = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, ...extra}));
}
function render(article) {
  $('site').textContent = article.site;
  $('title').textContent = article.title;
  $('meta').textContent = [article.byline, article.minutes + ' min read'].filter(Boolean).join(' · ');
  // Not the article alone: said, so you know why it is longer.
  $('whole').hidden = !article.whole;
  const body = $('body'); body.replaceChildren();
  let list = null, titled = false;
  const plain = text => String(text || '').replace(/\s+/g, ' ').trim().toLowerCase();
  // A caption belongs to the picture beside it (after it, or before it): it
  // goes in that picture's figure, shown and hidden with it. One with no
  // picture beside it is not shown (design reviews: an orphan caption
  // opened an article whose picture had not come).
  const blocks = article.blocks, captionOf = new Map();
  blocks.forEach((block, i) => {
    if (block.type !== 'caption') return;
    const picture = blocks[i - 1]?.type === 'img' && !captionOf.has(i - 1) ? i - 1 : blocks[i + 1]?.type === 'img' ? i + 1 : -1;
    if (picture >= 0 && !captionOf.has(picture)) captionOf.set(picture, i);
  });
  for (const [index, block] of article.blocks.entries()) {
    // The article's own first heading repeats the title shown above it.
    if (!titled && /^h[1-3]$/.test(block.type) && plain(block.text) === plain(article.title)) {
      titled = true;
      continue;
    }
    if (block.type !== 'li') list = null;
    let node;
    if (block.type === 'img') {
      const figure = document.createElement('figure'), image = document.createElement('img');
      figure.className = 'image'; figure.hidden = true;
      image.alt = block.text.trim(); image.dataset.index = String(index);
      figure.append(image); body.append(figure);
      if (captionOf.has(index)) {
        const caption = document.createElement('figcaption'), at = captionOf.get(index);
        caption.dataset.block = String(at); caption.textContent = blocks[at].text;
        figure.append(caption);
      }
      continue;
    }
    if (block.type === 'caption') continue;  // In its picture's figure, or not shown.
    if (block.type === 'li') {
      if (!list) { list = document.createElement('ul'); body.append(list); }
      node = document.createElement('li'); list.append(node);
    } else {
      node = document.createElement({quote: 'blockquote'}[block.type] || block.type);
      body.append(node);
    }
    node.dataset.block = String(index);
    node.textContent = block.text;
  }
}
// Highlights: spans of one block's text, drawn as marks over the plain text.
let marked = '';
function paintHighlights(highlights) {
  const key = JSON.stringify(highlights);
  if (key === marked) return;
  marked = key;
  for (const node of document.querySelectorAll('[data-block]')) {
    const index = Number(node.dataset.block), text = state.article.blocks[index].text;
    const spans = highlights.filter(h => h.block === index).sort((a, b) => a.start - b.start);
    node.replaceChildren();
    let at = 0;
    for (const span of spans) {
      if (span.start < at) continue;
      node.append(document.createTextNode(text.slice(at, span.start)));
      const mark = document.createElement('mark');
      mark.textContent = text.slice(span.start, span.end);
      mark.dataset.id = span.id;
      if (span.note) { mark.title = span.note; mark.classList.add('noted'); }
      mark.onclick = () => openNote(span);
      node.append(mark);
      at = span.end;
    }
    node.append(document.createTextNode(text.slice(at)));
  }
}
// Where a selection sits in its block's plain text, or null.
function selected() {
  const selection = document.getSelection();
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null;
  const range = selection.getRangeAt(0);
  const block = node => (node.nodeType === 1 ? node : node.parentElement)?.closest('[data-block]');
  const start = block(range.startContainer), end = block(range.endContainer);
  if (!start || start !== end) return null;
  const before = document.createRange();
  before.selectNodeContents(start);
  before.setEnd(range.startContainer, range.startOffset);
  const offset = before.toString().length, length = range.toString().length;
  return length ? {block: Number(start.dataset.block), start: offset, end: offset + length} : null;
}
let noting = null;
function openNote(span) {
  noting = span;
  $('note-text').value = span.note || '';
  $('note-editor').hidden = false;
  $('note-text').focus();
}
function closeNote() { noting = null; $('note-editor').hidden = true; }
// Highlight shows once words in the article are selected (a greyed button
// puzzled the AI review, round 9, and the design reviews); a click without
// any still says how.
let hintTimer = null;
function hint(text) {
  $('hint').textContent = text; $('hint').hidden = false;
  clearTimeout(hintTimer); hintTimer = setTimeout(() => { $('hint').hidden = true; }, 4000);
}
document.addEventListener('selectionchange', () => { $('highlight').hidden = !selected(); });
$('highlight').onmousedown = event => event.preventDefault();  // Keeps the selection.
$('highlight').onclick = () => {
  const span = selected();
  if (span) { command('highlight', span); document.getSelection().removeAllRanges(); $('hint').hidden = true; }
  else hint('Select some words in one paragraph first, then click Highlight. Click a highlight to add a note.');
};
$('note-editor').onsubmit = event => {
  event.preventDefault();
  if (noting) command('note', {id: noting.id, text: $('note-text').value});
  closeNote();
};
$('unhighlight').onclick = () => { if (noting) command('unhighlight', {id: noting.id}); closeNote(); };
$('note-close').onclick = closeNote;
let shown = null;
window.steedUI = {render(next) {
  state = next;
  if (context !== next.context) { context = next.context; sequence = 0; }
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  document.documentElement.dataset.reader = next.theme;
  // Photo theme: colours from the New Tab photo (checked hex), a blur of it.
  const root = document.documentElement.style, palette = next.theme === 'photo' ? next.palette || {} : {};
  for (const key of ['bg', 'ink', 'muted', 'rule', 'accent']) {
    const value = palette[key];
    if (typeof value === 'string' && /^#[0-9a-fA-F]{6}$/.test(value)) root.setProperty('--reader-' + key, value);
    else root.removeProperty('--reader-' + key);
  }
  const backdrop = next.theme === 'photo' && /^data:image\/jpeg;base64,[A-Za-z0-9+\/=]+$/.test(next.backdrop || '') ? next.backdrop : '';
  if (backdrop) root.setProperty('--reader-photo', `url("${backdrop}")`); else root.removeProperty('--reader-photo');
  document.documentElement.classList.toggle('reader-photo', !!backdrop);
  document.documentElement.style.setProperty('--reader-size', next.size + 'px');
  document.documentElement.style.setProperty('--reader-width', next.width + 'ch');
  document.documentElement.dataset.face = next.font;  // Not data-font: the bar's buttons are.
  $('size').textContent = String(next.size);
  for (const button of themeButtons) button.setAttribute('aria-checked', String(button.dataset.theme === next.theme));
  for (const button of fontButtons) button.setAttribute('aria-checked', String(button.dataset.font === next.font));
  for (const button of widthButtons) button.setAttribute('aria-checked', String(Number(button.dataset.width) === next.width));
  // One article per reader page; settings changes keep the reading position.
  if (shown !== next.context) { shown = next.context; marked = ''; render(next.article); }
  paintHighlights(next.highlights || []);
  // Images arrive after the text; each is set once, as an inline image.
  for (const image of document.querySelectorAll('img[data-index]')) {
    const source = next.images[image.dataset.index];
    if (source && !image.src) { image.src = source; image.parentElement.hidden = false; }
    if (!next.show_images) image.parentElement.hidden = true;
    else if (image.src) image.parentElement.hidden = false;
  }
  $('images').setAttribute('aria-pressed', String(next.show_images));
  const exit = next.exit_key ? `Exit reader (${next.exit_key})` : 'Exit reader';
  $('close').title = exit; $('close').setAttribute('aria-label', exit);
  return true;
}};
$('smaller').onclick = () => command('size', {step: -1});
$('larger').onclick = () => command('size', {step: 1});
$('close').onclick = () => command('close');
$('images').onclick = () => command('images', {show: !state.show_images});
for (const button of themeButtons) button.onclick = () => command('theme', {theme: button.dataset.theme});
for (const button of fontButtons) button.onclick = () => command('font', {font: button.dataset.font});
for (const button of widthButtons) button.onclick = () => command('width', {width: Number(button.dataset.width)});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  if (!$('note-editor').hidden) closeNote(); else command('close');
});
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
