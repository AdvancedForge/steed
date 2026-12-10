const $ = id => document.getElementById(id);
let bridge = null, state = null, shown = [], selected = 0;
// What the search is limited to: a chip before the box (removable with its ×
// or Backspace), not characters in it ("%>theme" found nothing: design
// review). Typed at the start, or chosen in the footer, a prefix becomes one.
let scope = '';
const SCOPES = {'>': [steedT('Commands and settings'), 'command'], '%': [steedT('Tabs'), 'tab'],
  '#': [steedT('History'), 'history'], '*': [steedT('Bookmarks'), 'bookmark'], '@': [steedT('Ask your agent'), null]};
const PLACEHOLDERS = {'>': steedT('Search commands and settings'), '%': steedT('Search your tabs'),
  '#': steedT('Search your history'), '*': steedT('Search your bookmarks'), '@': steedT('Ask your agent about this page')};
const EVERYTHING = steedT('Search tabs, history, commands and settings, or @ to ask your agent');
// Where agents are off (incognito, the private profile, or Settings), the
// box and its footer don't offer them (the walk after round 21).
const EVERYTHING_NO_AGENTS = steedT('Search tabs, history, commands and settings');
const AGENTS_OFF = {
  incognito: steedT('Agents are off in incognito. % searches your tabs.'),
  private: steedT('Agents are off in the private profile. % searches your tabs.'),
  settings: steedT('Agents are off (Settings → Agents). % searches your tabs.'),
};
// What each row is, said beside it (and to screen readers).
const BADGES = {tab: steedT('Tab'), closed: steedT('Closed tab'), history: steedT('History'), bookmark: steedT('Bookmark'),
  group: steedT('Group'), ask: steedT('Ask'), setting: steedT('Setting')};
// 16 px line icons for what each row is (a column of TAB / SETTING labels
// read as a table: design review); the words stay for screen readers.
const KIND_ICONS = {
  tab: 'M3 6h18v13H3zM3 10h18M8 6v4', closed: 'M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3',
  history: 'M12 7v5l3 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z',
  bookmark: 'M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z',
  group: 'M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5',
  ask: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z',
  setting: 'M4 8h10M18 8h2M4 16h2M10 16h10M16 6v4M8 14v4',
  command: 'M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3z',
};
function kindIcon(kind) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', 'kind-icon');
  const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  path.setAttribute('d', KIND_ICONS[kind] || KIND_ICONS.command); svg.append(path);
  return svg;
}
// Agents off here (incognito, the private profile, or Settings): "@" makes
// no "Ask your agent" chip; typed, it stays in the box and says so.
function agentsOff() { return !!state && !state.ask; }
function setScope(next) {
  if (next === '@' && agentsOff()) next = '';
  scope = SCOPES[next] ? next : '';
  $('scope').hidden = !scope;
  $('scope-key').textContent = scope;
  $('scope-name').textContent = scope ? SCOPES[scope][0] : '';
  $('query').placeholder = PLACEHOLDERS[scope] || (state && !state.ask ? EVERYTHING_NO_AGENTS : EVERYTHING);
  for (const button of document.querySelectorAll('[data-scope]')) button.setAttribute('aria-pressed', button.dataset.scope === scope ? 'true' : 'false');
}
// A prefix at the start of the box (typed, or set as the box's value) goes
// to the chip; the rest stays where it was.
function absorb() {
  const query = $('query'), value = query.value;
  if (!value || !SCOPES[value[0]] || (value[0] === '@' && agentsOff())) return;
  const rest = value.slice(1).replace(/^\s+/, '');
  const caret = Math.max(0, (query.selectionStart ?? value.length) - (value.length - rest.length));
  setScope(value[0]);
  query.value = rest;
  query.setSelectionRange(caret, caret);
}

function command(action, values = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context: state.context, action, ...values}));
}

// How well the query matches a text, best first: 6 the whole of it, 5 its
// start, 4 the start of its words (each word typed), 3 inside it, 2 each word
// inside it, 1 initials, each letter starting one of its words ("nt": New
// Tab); 0 not at all. Letters scattered through words ("pin" in "Print", or
// "P" and "in" in "New Profile in New Window") don't count.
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
// Little words are no initials ("pin" is not Profile In New Window).
const LITTLE = new Set(['a', 'an', 'and', 'as', 'at', 'by', 'for', 'from', 'in', 'of', 'on', 'or', 'the', 'to', 'with']);
function initials(query, haystack) {
  if (query.length < 2) return false;
  const starts = haystack.split(SEPARATORS).filter(word => word && !LITTLE.has(word)).map(word => word[0]).join('');
  let position = -1;
  for (const char of query) {
    position = starts.indexOf(char, position + 1);
    if (position < 0) return false;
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

// The tabs a question names instead of the page in front ("Using my RTINGS
// tab…"), as Steed sends them (browser/reading/page_text.py named_tabs): by a site's name,
// or as "my headphones tab" by words of the title; the page in front first
// when it is named too, or the question says "this" or "here". In words for the row: "your
// rtings.com tab", or "" for the page in front, as always.
const plainWords = text => ' ' + String(text || '').toLowerCase().replace(/[^\p{L}\p{N}.]/gu, ' ')
  .replace(/\.+(?=\s|$)|(?:^|(?<=\s))\.+/g, ' ').split(/\s+/).filter(Boolean).join(' ') + ' ';
function namedPages(question) {
  const tabs = state.ask.tabs || [], current = state.ask.current ?? null;
  const common = new Set(state.ask.common || []), words = plainWords(question);
  const indexes = tabs.map((tab, index) => index);
  let named = indexes.filter(i => tabs[i].names.some(name => words.includes(' ' + name + ' ')));
  if (!named.length) {
    const phrase = words.match(/ (?:my|the|that|your) ((?:\S+ ){1,4}?)(?:tabs?|page) /);
    const wanted = phrase ? phrase[1].split(' ').filter(word => word.length >= 3 && !common.has(word)) : [];
    if (wanted.length) named = indexes.filter(i => wanted.every(word => tabs[i].words.includes(word)));
  }
  if (!named.length || (named.length === 1 && named[0] === current)) return '';
  if (current !== null && !named.includes(current) && / (?:this|here) /.test(words)) named.unshift(current);
  if (named.includes(current)) named = [current, ...named.filter(i => i !== current)];
  named = named.slice(0, 3);
  const others = [...new Set(named.filter(i => i !== current).map(i => tabs[i].site || steedT('another')))];
  const count = named.filter(i => i !== current).length;
  const tabsWords = count < 3 ? steedT.n('your {sites} tab', 'your {sites} tabs', count, {sites: listOf(others)})
    : steedT.n('{n} of your tabs', '{n} of your tabs', count);
  return named.includes(current) ? steedT('this page and {tabs}', {tabs: tabsWords}) : tabsWords;
}
// "a and b", as the language joins a list.
function listOf(items) {
  try { return new Intl.ListFormat(steedT.lang, {type: 'conjunction'}).format(items); } catch (error) { return items.join(', '); }
}

// "@question" asks your agent, as in the address bar: "@codex question" asks
// Codex, else one row for each assistant (or yours, with none set up).
function askRows(body) {
  const lower = body.toLowerCase(), agents = state.ask.agents;
  const named = agents.filter(([token]) => lower === token || lower.startsWith(token + ' '));
  const asks = named.length ? [[named[0][0], named[0][1], body.slice(named[0][0].length).trim()]]
    : agents.length ? agents.map(([token, name]) => [token, name, body.trim()])
    : [['', steedT('your assistant'), body.trim()]];
  // "With this page" only where a web page goes with it (not on New Tab).
  const page = state.ask.page;
  return asks.map(([token, name, question], index) => {
    const pages = question ? namedPages(question) : '';
    return {
    id: 'ask-' + index, kind: 'ask',
    title: question ? steedT('Ask {name}: “{question}”', {name, question})
      : page ? steedT('Ask {name} about this page', {name}) : steedT('Ask {name}', {name}),
    detail: pages ? steedT('Your assistant answers, with {pages}', {pages})
      : page ? steedT('Your assistant answers, with this page') : steedT('Your assistant answers'),
    text: token ? ('@' + token + ' ' + question).trimEnd() : '@' + body.trim(),
  };
  });
}
function filter() {
  absorb();
  const typed = $('query').value.trim();
  let query = typed.toLowerCase();
  const kind = scope ? SCOPES[scope][1] : null;
  if (scope === '@') {
    shown = state.ask ? askRows(typed) : [];
    $('empty-text').textContent = state.ask ? steedT('Nothing matches')
      : AGENTS_OFF[state.ask_off] || AGENTS_OFF.settings;
    selected = 0; draw(); return;
  }
  if (agentsOff() && typed.startsWith('@')) {
    // As the address bar does there: what follows "@" can be searched.
    shown = [];
    $('empty-text').textContent = AGENTS_OFF[state.ask_off] || AGENTS_OFF.settings;
    selected = 0; draw(); return;
  }
  $('empty-text').textContent = typed ? steedT('Nothing matches “{typed}”', {typed: shortened(typed)}) : steedT('Nothing matches');
  const ranked = [];
  for (const row of state.rows) {
    // * lists saved tab groups with the bookmarks.
    // > lists Settings' settings with the commands.
    if (kind && row.kind !== kind && !(kind === 'bookmark' && row.kind === 'group') && !(kind === 'tab' && row.kind === 'closed') && !(kind === 'command' && row.kind === 'setting')) continue;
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

function choose(row) {
  if (row.kind === 'ask') command('ask', {text: row.text});
  else command('choose', {id: row.id});
}
// What was typed, as the note and button repeat it: a long one shortened
// (the search still gets all of it).
function shortened(text) { return text.length > 80 ? text.slice(0, 79) + '…' : text; }
// Nothing matches: the words go to your search engine, in a new tab.
// What the web is searched for: what was typed ("@" left out where agents
// are off, as the address bar does).
function webWords() {
  const typed = $('query').value.trim();
  return agentsOff() ? typed.replace(/^@\s*/, '') : typed;
}
function searchWeb() {
  const text = webWords();
  if (text && scope !== '@') command('search', {text});
}

function draw() {
  const list = $('results'); list.replaceChildren();
  shown.forEach((row, index) => {
    const item = document.createElement('li');
    item.setAttribute('role', 'option');
    item.setAttribute('aria-selected', index === selected ? 'true' : 'false');
    item.className = row.kind + (index === selected ? ' selected' : '') + (row.current ? ' current' : '');
    const badge = document.createElement('span'); badge.className = 'badge'; badge.textContent = BADGES[row.kind] || steedT('Command');
    const text = document.createElement('span'); text.className = 'text';
    const title = document.createElement('span'); title.className = 'title'; title.textContent = row.title;
    const detail = document.createElement('span'); detail.className = 'detail'; detail.textContent = row.detail || '';
    text.append(title, detail); item.append(kindIcon(row.kind), badge, text);
    item.title = badge.textContent;
    if (row.shortcut) { const key = document.createElement('kbd'); key.textContent = row.shortcut; item.append(key); }
    if (row.toggle) {
      // A setting that is on or off shows which, and changes here.
      const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'switch';
      toggle.setAttribute('role', 'switch'); toggle.setAttribute('aria-checked', row.on ? 'true' : 'false');
      toggle.setAttribute('aria-label', row.title); toggle.title = row.on ? steedT('On: click to turn off') : steedT('Off: click to turn on');
      toggle.onclick = event => { event.stopPropagation(); command('toggle', {id: row.id}); };
      item.append(toggle);
    }
    item.onmousemove = () => { if (selected !== index) { selected = index; draw(); } };
    item.onclick = () => choose(row);
    list.append(item);
  });
  $('empty').hidden = shown.length > 0;
  const typed = $('query').value.trim();
  const words = webWords();
  const web = !shown.length && !!words && scope !== '@';
  $('search-web').hidden = !web;
  $('search-web').textContent = web ? steedT('Search the web for “{typed}”', {typed: shortened(words)}) : '';
  list.querySelector('.selected')?.scrollIntoView({block: 'nearest'});
  fit();
}
// As tall as what it shows, up to the height it opened at, where the rest
// scroll: one result stood over 400 px of nothing (round 18's walk).
let fitted = 0;
function fit() {
  requestAnimationFrame(() => {
    const list = $('results'), last = list.lastElementChild, box = list.getBoundingClientRect();
    const used = last ? last.getBoundingClientRect().bottom - box.top + list.scrollTop
      + parseFloat(getComputedStyle(list).paddingBottom) : 0;
    // What doesn't fit now counts too: "Nothing matches" and its button,
    // typed after a short list, were cut at the bottom and the footer gone
    // (the walk after round 20).
    const palette = document.querySelector('.palette');
    const over = Math.max(0, palette.scrollHeight - palette.clientHeight);
    const height = Math.ceil(document.body.getBoundingClientRect().height + over - box.height + used);
    if (Math.abs(height - fitted) > 1) { fitted = height; command('fit', {height}); }
  });
}

// Backspace at the start of the box takes the scope chip away (and a prefix
// typed there replaces it: absorb).
function unscope(event) {
  const query = $('query');
  if (event.key !== 'Backspace' || !scope || query.selectionStart !== 0 || query.selectionEnd !== 0
      || event.ctrlKey || event.altKey || event.metaKey) return false;
  event.preventDefault();
  setScope('');
  filter();
  return true;
}
$('scope-clear').addEventListener('click', () => { setScope(''); filter(); $('query').focus(); });
for (const button of document.querySelectorAll('[data-scope]')) {
  button.addEventListener('click', () => { setScope(button.dataset.scope); filter(); $('query').focus(); });
}
$('search-web').addEventListener('click', searchWeb);
$('query').addEventListener('input', filter);
$('query').addEventListener('keydown', event => {
  if (unscope(event)) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    if (shown.length) { selected = (selected + (event.key === 'ArrowDown' ? 1 : shown.length - 1)) % shown.length; draw(); }
  } else if (event.key === 'Enter') {
    event.preventDefault();
    if (shown[selected]) choose(shown[selected]);
    else searchWeb();
  } else if (event.key === 'Escape') {
    event.preventDefault(); command('close');
  }
});

// Focus the box. A prefix it opened with ("% " for tabs, Ctrl+Shift+E) keeps
// the caret after it: selected, the first letter typed replaced it (power
// review, r11).
// Focus the box (each opening starts it empty, its scope a chip): what was
// typed meanwhile stays as typed, never selected for the next key to replace.
window.steedPalette = {focus() {
  $('query').focus();
}, query() { return [scope, $('query').value, $('query').selectionStart]; }};
window.steedUI = {render(next) {
  if (!next || !Array.isArray(next.rows)) return true;
  const fresh = !state || state.context !== next.context;
  state = next;
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  // The footer's "@ agent" chip only where "@" asks someone.
  const agentChip = document.querySelector('[data-scope="@"]');
  if (agentChip) agentChip.hidden = !next.ask;
  // Opened again, it is at its full height: what it shows is fitted again,
  // even when the page's own height is as it was (fit sent nothing new, and
  // the palette stayed 440 px tall over one result).
  if (fresh) { fitted = 0; setScope(next.mode || ''); $('query').value = ''; filter(); }
  else { setScope(scope); const keep = selected; filter(); selected = Math.max(0, Math.min(keep, shown.length - 1)); draw(); }  // A setting changed here: its row shows it.
  $('query').focus();
  return true;
}};
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
