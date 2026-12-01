const $ = id => document.getElementById(id);
let bridge = null, state = null, shown = [], selected = 0;

function command(action, values = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context: state.context, action, ...values}));
}

// How well the query matches a text, best first: 6 the whole of it, 5 its
// start, 4 the start of its words (each word typed), 3 inside it, 2 each word
// inside it, 1 letters that start its words or run on ("nt": New Tab); 0 not
// at all. Letters scattered through a word ("pin" in "Print") don't count.
const SEPARATORS = /[\s›·/.\-_:,;()…&?=]+/;
function tier(query, text) {
  if (!query) return 1;
  const haystack = (text || '').toLowerCase();
  if (!haystack) return 0;
  if (haystack === query || haystack.replace(/…$/, '') === query) return 6;
  if (haystack.startsWith(query)) return 5;
  const terms = query.split(/\s+/).filter(Boolean), words = haystack.split(SEPARATORS).filter(Boolean);
  if (terms.every(term => words.some(word => word.startsWith(term)))) return 4;
  if (haystack.includes(query)) return 3;
  if (terms.every(term => haystack.includes(term))) return 2;
  return initials(query.replace(/\s+/g, ''), haystack) ? 1 : 0;
}
function initials(query, haystack) {
  if (query.length < 2) return false;
  let position = -1;
  for (const char of query) {
    if (haystack[position + 1] === char) { position++; continue; }
    let next = position;
    do next = haystack.indexOf(char, next + 1);
    while (next > 0 && !SEPARATORS.test(haystack[next - 1]));
    if (next < 0) return false;
    position = next;
  }
  return true;
}
// A row's score: the title counts most, then the words a command is known by,
// then its menu path or address (each capped below a title's own start).
function score(query, row) {
  const title = tier(query, row.title), known = Math.min(tier(query, row.keywords), 4), detail = Math.min(tier(query, row.detail), 4);
  const best = Math.max(title && title * 10 + 2, known && known * 10 + 1, detail && detail * 10 - 5);
  return best > 0 ? best : null;
}

function filter() {
  let query = $('query').value.trim().toLowerCase(), kind = null;
  const prefixes = {'>': 'command', '@': 'tab', '#': 'history', '*': 'bookmark'};
  if (prefixes[query[0]]) { kind = prefixes[query[0]]; query = query.slice(1).trim(); }
  const ranked = [];
  for (const row of state.rows) {
    // * lists saved tab groups with the bookmarks.
    if (kind && row.kind !== kind && !(kind === 'bookmark' && row.kind === 'group') && !(kind === 'tab' && row.kind === 'closed')) continue;
    // With nothing typed, show tabs rather than every command or visited page.
    if (!kind && !query && row.kind !== 'tab') continue;
    const best = query ? score(query, row) : 0;
    if (best === null) continue;
    ranked.push([best + ({tab: 0.5, group: 0.4, bookmark: 0.3}[row.kind] || 0), row]);
  }
  // Stable: rows that score the same keep their order (history newest first).
  ranked.sort((a, b) => b[0] - a[0]);
  shown = ranked.slice(0, 60).map(entry => entry[1]);
  selected = 0;
  draw();
}

function draw() {
  const list = $('results'); list.replaceChildren();
  shown.forEach((row, index) => {
    const item = document.createElement('li');
    item.setAttribute('role', 'option');
    item.setAttribute('aria-selected', index === selected ? 'true' : 'false');
    item.className = row.kind + (index === selected ? ' selected' : '') + (row.current ? ' current' : '');
    const badge = document.createElement('span'); badge.className = 'badge'; badge.textContent = {tab: 'Tab', closed: 'Closed tab', history: 'History', bookmark: 'Bookmark', group: 'Group'}[row.kind] || 'Command';
    const text = document.createElement('span'); text.className = 'text';
    const title = document.createElement('span'); title.className = 'title'; title.textContent = row.title;
    const detail = document.createElement('span'); detail.className = 'detail'; detail.textContent = row.detail || '';
    text.append(title, detail); item.append(badge, text);
    if (row.shortcut) { const key = document.createElement('kbd'); key.textContent = row.shortcut; item.append(key); }
    item.onmousemove = () => { if (selected !== index) { selected = index; draw(); } };
    item.onclick = () => command('choose', {id: row.id});
    list.append(item);
  });
  $('empty').hidden = shown.length > 0;
  list.querySelector('.selected')?.scrollIntoView({block: 'nearest'});
}

$('query').addEventListener('input', filter);
$('query').addEventListener('keydown', event => {
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    if (shown.length) { selected = (selected + (event.key === 'ArrowDown' ? 1 : shown.length - 1)) % shown.length; draw(); }
  } else if (event.key === 'Enter') {
    event.preventDefault();
    if (shown[selected]) command('choose', {id: shown[selected].id});
  } else if (event.key === 'Escape') {
    event.preventDefault(); command('close');
  }
});

window.steedPalette = {focus() { $('query').focus(); $('query').select(); }};
window.steedUI = {render(next) {
  if (!next || !Array.isArray(next.rows)) return true;
  const fresh = !state || state.context !== next.context;
  state = next;
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  if (fresh) { $('query').value = next.mode ? next.mode + ' ' : ''; filter(); }
  $('query').focus();
  return true;
}};
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
