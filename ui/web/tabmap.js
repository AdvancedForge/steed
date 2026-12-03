const $ = id => document.getElementById(id);
let bridge = null, state = null;
// The card with the keyboard (a tab's id), kept across redraws.
let focusedId = null;
// Moving with the keyboard: {tabs, cluster, label, targets, at}; with the
// mouse: {tabs, cluster}. A state that comes meanwhile waits until it lands.
let carrying = null, dragging = null, waiting = false, arriving = false;
const KINDS_TAG = {group: 'Group', topic: 'Suggested', site: 'Suggested', loose: 'Not in a group', pinned: ''};
const SUGGESTION = new Set(['topic', 'site', 'suggested']);

function command(action, values = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context: state.context, action, ...values}));
}
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function svg(path, className) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  node.setAttribute('viewBox', '0 0 24 24'); node.setAttribute('aria-hidden', 'true');
  if (className) node.setAttribute('class', className);
  const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  line.setAttribute('d', path); node.append(line);
  return node;
}
const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;
function say(text) { $('live').textContent = ''; requestAnimationFrame(() => { $('live').textContent = text; }); }

// ---------- Drawing ----------

function matches(card, query) {
  if (!query) return true;
  const text = ((card.full || card.title) + ' ' + card.site + ' ' + card.group).toLowerCase();
  return query.split(/\s+/).every(word => text.includes(word));
}

function tile(card, item) {
  const node = element('div', 'tile');
  node.dataset.id = card.id;
  node.dataset.cluster = item.id;
  node.setAttribute('role', 'button');
  node.tabIndex = -1;
  node.draggable = !card.pinned;
  node.classList.toggle('current', card.current);
  node.classList.toggle('asleep', card.asleep);
  const where = [card.site, card.current ? 'the tab in front' : '', card.group ? 'in the group ' + card.group : '',
    card.pinned ? 'pinned' : '', card.asleep ? 'asleep' : ''].filter(Boolean).join(', ');
  node.setAttribute('aria-label', (card.full || card.title) + (where ? ' — ' + where : ''));
  node.title = card.full || card.title;
  if (card.current) node.setAttribute('aria-current', 'page');
  const icon = element('span', 'icon');
  if (card.icon && card.icon.startsWith('data:image/png;base64,')) {
    const image = element('img'); image.alt = ''; image.src = card.icon; icon.append(image);
  } else {
    icon.append(element('span', 'letter', ((card.page ? 'S' : '') || card.site || card.title || '?').replace(/^www\./, '')[0] || '?'));
  }
  const title = element('span', 'title', card.title || 'New Tab');
  const site = element('span', 'site', card.site || (card.page ? 'Steed' : ''));
  if (card.audible) site.prepend(element('span', 'flag', '♪ '));
  const shut = element('button', 'shut');
  shut.type = 'button'; shut.tabIndex = -1;
  shut.setAttribute('aria-label', 'Close ' + (card.title || 'this tab')); shut.title = 'Close tab (Delete)';
  shut.append(svg('M6 6l12 12M18 6L6 18'));
  node.append(icon, title, site, shut);
  const holder = element('li'); holder.append(node);
  return holder;
}

function draw() {
  const sky = $('sky');
  // A redraw keeps the keyboard on its card (the old one goes away).
  const held = !!document.activeElement?.classList?.contains('tile');
  const scroll = sky.scrollTop;
  const query = $('find').value.trim().toLowerCase();
  sky.replaceChildren();
  const wide = sky.clientWidth >= 2 * 340 + 18 + 64;
  let shownTabs = 0, order = 0;
  for (const item of state.clusters) {
    const cards = item.tabs.map(id => state.cards[id]).filter(card => card && matches(card, query));
    if (!cards.length) continue;
    shownTabs += cards.length;
    const section = element('section', 'cluster kind-' + item.kind);
    section.dataset.id = item.id;
    section.dataset.kind = item.kind;
    if (item.color) section.style.setProperty('--hue', item.color);
    section.style.setProperty('--order', String(order++));
    section.classList.toggle('wide', wide && cards.length > 6);
    const head = element('header', 'cluster-head');
    head.draggable = item.kind !== 'pinned';
    const name = element('h2', '', item.name);
    name.id = 'cluster-' + order;
    section.setAttribute('aria-labelledby', name.id);
    head.append(element('span', 'dot'), name, element('span', 'count', String(cards.length)));
    const tag = item.kind === 'suggested' ? (state.agent ? 'From ' + state.agent : 'From your agent') : KINDS_TAG[item.kind];
    if (tag) head.append(element('span', 'tag', tag));
    if (SUGGESTION.has(item.kind)) {
      const make = element('button', 'make', 'Make group');
      make.type = 'button';
      make.dataset.make = item.id;
      make.setAttribute('aria-label', `Make “${item.name}” a tab group`);
      head.append(make);
    }
    const list = element('ul', 'tiles');
    list.setAttribute('role', 'list');
    for (const card of cards) list.append(tile(card, item));
    section.append(head, list);
    sky.append(section);
  }
  if (!shownTabs && query) sky.append(element('p', 'empty-find', `No tab matches “${$('find').value.trim()}”.`));
  if (!query) {
    const zone = element('section', 'cluster new-zone');
    zone.dataset.id = 'new';
    zone.dataset.kind = 'new';
    zone.append(element('span', 'plus', '+'), element('strong', '', 'New group'),
      element('span', '', 'Drop a tab or a suggestion here'));
    sky.append(zone);
  }
  sky.scrollTop = scroll;
  const groups = state.clusters.filter(item => item.kind === 'group').length;
  const suggestions = state.clusters.filter(item => SUGGESTION.has(item.kind)).length;
  const count = Object.keys(state.cards).length;
  $('summary').textContent = [plural(count, 'tab'), groups ? plural(groups, 'group') : '',
    suggestions ? plural(suggestions, 'suggestion') : ''].filter(Boolean).join(' · ');
  $('status').textContent = state.status || '';
  const arrange = $('arrange');
  if (arrange.value !== state.arrange) { arrange.value = state.arrange; }
  arrange.disabled = state.suggested;
  const suggest = $('suggest');
  suggest.hidden = !state.agents;
  suggest.disabled = state.asking;
  suggest.setAttribute('aria-busy', state.asking ? 'true' : 'false');
  $('suggest-label').textContent = state.asking ? 'Asking…' : state.suggested ? 'Back to ' + (state.arrange === 'sites' ? 'sites' : 'topics') : 'Suggest groups';
  suggest.title = state.suggested ? 'Show the clusters Steed made again'
    : `Ask ${state.agent || 'your agent'} to name groups for the tabs in no group (it sees only their titles and addresses)`;
  roving(held);
  requestAnimationFrame(() => { pack(); lines(); });
}

// Each cluster spans as many 4px rows as it is tall (masonry).
function pack() {
  for (const section of document.querySelectorAll('.sky > .cluster')) {
    section.style.gridRowEnd = '';
    section.style.gridRowEnd = 'span ' + Math.max(1, Math.ceil((section.offsetHeight + 18) / 4));
  }
}

// One card takes the keyboard (Tab reaches it; arrows move from it).
function tiles() { return [...document.querySelectorAll('.tile')]; }
function roving(held) {
  const all = tiles();
  const chosen = all.find(node => node.dataset.id === focusedId) || all.find(node => node.classList.contains('current')) || all[0];
  for (const node of all) node.tabIndex = node === chosen ? 0 : -1;
  if (chosen && held) chosen.focus({preventScroll: true});
}
function focusTile(node) {
  if (!node) return;
  focusedId = node.dataset.id;
  for (const other of tiles()) other.tabIndex = other === node ? 0 : -1;
  node.focus();
  node.scrollIntoView({block: 'nearest'});
}

// Faint lines through each cluster's tabs, star to star: a constellation.
function lines() {
  for (const section of document.querySelectorAll('.cluster:not(.new-zone)')) {
    section.querySelector(':scope > .lines')?.remove();
    const icons = [...section.querySelectorAll('.tile .icon')];
    if (icons.length < 2 || icons.length > 60) continue;
    // Layout positions (offsets), not on-screen ones: right while the
    // clusters still move in.
    const points = icons.map(icon => {
      const card = icon.parentElement, list = card.offsetParent;
      return [list.offsetLeft + card.offsetLeft + icon.offsetLeft + icon.offsetWidth / 2,
        list.offsetTop + card.offsetTop + icon.offsetTop + icon.offsetHeight / 2];
    });
    const art = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    art.setAttribute('class', 'lines'); art.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', points.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' '));
    art.append(path);
    section.prepend(art);
  }
}

// ---------- Going, closing, finding ----------

document.addEventListener('click', event => {
  if (carrying) return;
  const target = event.target;
  if (target.closest('#close')) { command('close'); return; }
  if (target.closest('#suggest')) { command(state.suggested ? 'unsuggest' : 'suggest'); return; }
  const make = target.closest('[data-make]');
  if (make) { command('make', {cluster: make.dataset.make}); return; }
  const node = target.closest('.tile');
  if (node && target.closest('.shut')) { closeTab(node); return; }
  if (node) { command('go', {id: node.dataset.id}); return; }
  // The sky between clusters (not the bar): back to the page, as Escape.
  if (target === $('sky') || target === $('map')) command('close');
});
document.addEventListener('auxclick', event => {
  const node = event.target.closest('.tile');
  if (event.button === 1 && node) { event.preventDefault(); closeTab(node); }
});
function closeTab(node) {
  const all = tiles(), at = all.indexOf(node);
  const next = all[at + 1] || all[at - 1];
  if (next) focusedId = next.dataset.id;
  command('close_tab', {id: node.dataset.id});
}
$('find').addEventListener('input', () => { draw(); });
$('find').addEventListener('keydown', event => {
  if (event.key === 'Enter') {
    event.preventDefault();
    const first = tiles()[0];
    if (first) command('go', {id: first.dataset.id});
  } else if (event.key === 'ArrowDown') {
    event.preventDefault(); focusTile(tiles()[0]);
  } else if (event.key === 'Escape') {
    event.preventDefault(); event.stopPropagation();
    if ($('find').value) { $('find').value = ''; draw(); focusTile(tiles().find(node => node.dataset.id === focusedId) || tiles()[0]); }
    else command('close');
  }
});
$('arrange').addEventListener('change', () => { command('arrange', {by: $('arrange').value}); });

// ---------- The keyboard on the cards ----------

// The card nearest in a direction, by where cards are on screen.
function nearest(from, key) {
  const a = from.getBoundingClientRect();
  const ax = a.left + a.width / 2, ay = a.top + a.height / 2;
  let best = null, bestScore = Infinity;
  for (const node of tiles()) {
    if (node === from) continue;
    const b = node.getBoundingClientRect();
    const bx = b.left + b.width / 2, by = b.top + b.height / 2;
    const dx = bx - ax, dy = by - ay;
    const ahead = key === 'ArrowDown' ? dy > 4 : dy < -4;
    if (!ahead) continue;
    const score = Math.abs(dy) * 1 + Math.abs(dx) * 2;
    if (score < bestScore) { best = node; bestScore = score; }
  }
  return best;
}

document.addEventListener('keydown', event => {
  if (carrying) { carry(event); return; }
  if (event.target === $('find')) return;
  if (event.key === 'Escape') { event.preventDefault(); command('close'); return; }
  const node = event.target.closest?.('.tile');
  if (!node) return;
  const all = tiles(), at = all.indexOf(node);
  let next = null;
  if (event.key === 'ArrowRight') next = all[at + 1];
  else if (event.key === 'ArrowLeft') next = all[at - 1];
  else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') next = nearest(node, event.key);
  else if (event.key === 'Home') next = all[0];
  else if (event.key === 'End') next = all[all.length - 1];
  else if (event.key === 'Enter') { event.preventDefault(); command('go', {id: node.dataset.id}); return; }
  else if (event.key === 'Delete' || event.key === 'Backspace') { event.preventDefault(); closeTab(node); return; }
  else if (event.key === ' ') { event.preventDefault(); pickUp(node, event.shiftKey); return; }
  else if (event.key.length === 1 && !event.ctrlKey && !event.altKey && !event.metaKey) {
    // Typing finds a tab.
    event.preventDefault();
    const find = $('find'); find.focus(); find.value += event.key; draw(); return;
  }
  if (next) { event.preventDefault(); focusTile(next); }
});

// Space picks a card up (Shift+Space: its whole cluster); arrows choose
// where it goes, Space or Enter drops it there, Escape puts it back.
function targetsFor(from) {
  return [...document.querySelectorAll('.cluster')].filter(section =>
    section.dataset.id !== from && section.dataset.kind !== 'pinned');
}
function pickUp(node, whole) {
  if (node.closest('.cluster')?.dataset.kind === 'pinned') { say('A pinned tab stays out of groups. Unpin it first.'); return; }
  const card = state.cards[node.dataset.id];
  const section = node.closest('.cluster');
  const cluster = whole ? section.dataset.id : null;
  const label = whole ? `the cluster ${section.querySelector('h2').textContent}` : card.title;
  const targets = targetsFor(section.dataset.id);
  if (!targets.length) return;
  carrying = {tabs: whole ? [] : [card.id], cluster, label, from: section.dataset.id, targets, at: 0};
  document.body.classList.add('moving');
  (whole ? section : node).classList.add('carried');
  aim(0);
  say(`Picked up ${label}. Arrow keys choose where it goes, Space drops it, Escape puts it back. Over ${describe(targets[0])}.`);
}
function describe(section) {
  if (section.dataset.kind === 'new') return 'New group';
  const name = section.querySelector('h2')?.textContent || '';
  const kind = section.dataset.kind;
  return kind === 'group' ? `the group ${name}` : kind === 'loose' ? 'Other tabs, out of any group' : `the suggestion ${name}, which becomes a group`;
}
function aim(at) {
  const targets = carrying.targets;
  carrying.at = (at + targets.length) % targets.length;
  document.querySelectorAll('.drop-into').forEach(n => n.classList.remove('drop-into'));
  const section = targets[carrying.at];
  section.classList.add('drop-into');
  section.scrollIntoView({block: 'nearest'});
}
function carry(event) {
  if (['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowLeft'].includes(event.key)) {
    event.preventDefault();
    aim(carrying.at + (event.key === 'ArrowDown' || event.key === 'ArrowRight' ? 1 : -1));
    say('Over ' + describe(carrying.targets[carrying.at]) + '.');
  } else if (event.key === ' ' || event.key === 'Enter') {
    event.preventDefault();
    const target = carrying.targets[carrying.at].dataset.id;
    const values = {tabs: carrying.tabs, cluster: carrying.cluster, target};
    say(`Dropped ${carrying.label} on ${describe(carrying.targets[carrying.at])}.`);
    putDown();
    command('drop', values);
  } else if (event.key === 'Escape') {
    event.preventDefault();
    say(`Put ${carrying.label} back.`);
    putDown();
  } else if (event.key !== 'Shift') event.preventDefault();
}
function putDown() {
  carrying = null;
  document.body.classList.remove('moving');
  document.querySelectorAll('.drop-into, .carried').forEach(n => n.classList.remove('drop-into', 'carried'));
  if (waiting) { waiting = false; draw(); }
  focusTile(tiles().find(node => node.dataset.id === focusedId));
}

// ---------- Dragging with the mouse ----------

const MAP_TYPE = 'application/x-steed-map';
document.addEventListener('dragstart', event => {
  const node = event.target.closest?.('.tile');
  const head = event.target.closest?.('.cluster-head');
  const section = event.target.closest?.('.cluster');
  if (!section || (!node && !head) || section.dataset.kind === 'pinned') { event.preventDefault(); return; }
  dragging = node ? {tabs: [node.dataset.id], cluster: null, from: section.dataset.id}
    : {tabs: [], cluster: section.dataset.id, from: section.dataset.id};
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData(MAP_TYPE, '1');
  event.dataTransfer.setData('text/plain', '');
  document.body.classList.add('moving');
  requestAnimationFrame(() => (node || section).classList.add('carried'));
});
function dropTarget(event) {
  const section = event.target.closest?.('.cluster');
  if (!dragging || !section || section.dataset.id === dragging.from || section.dataset.kind === 'pinned') return null;
  return section;
}
document.addEventListener('dragover', event => {
  const section = dropTarget(event);
  if (!section) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'move';
  if (!section.classList.contains('drop-into')) {
    document.querySelectorAll('.drop-into').forEach(n => n.classList.remove('drop-into'));
    section.classList.add('drop-into');
  }
});
document.addEventListener('dragleave', event => {
  const section = event.target.closest?.('.cluster');
  if (section && !section.contains(event.relatedTarget)) section.classList.remove('drop-into');
});
document.addEventListener('drop', event => {
  const section = dropTarget(event);
  if (!section) return;
  event.preventDefault();
  const values = {tabs: dragging.tabs, cluster: dragging.cluster, target: section.dataset.id};
  endDrag();
  command('drop', values);
});
document.addEventListener('dragend', endDrag);
function endDrag() {
  dragging = null;
  document.body.classList.remove('moving');
  document.querySelectorAll('.drop-into, .carried').forEach(n => n.classList.remove('drop-into', 'carried'));
  if (waiting) { waiting = false; draw(); }
}

new ResizeObserver(() => { if (state) requestAnimationFrame(() => { pack(); lines(); }); }).observe($('sky'));

window.steedUI = {render(next) {
  if (!next || !Array.isArray(next.clusters) || !next.cards) return true;
  const fresh = !state || state.context !== next.context;
  state = next;
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  if (fresh) {
    $('find').value = '';
    focusedId = next.current;
    carrying = dragging = null;
    document.body.classList.remove('moving');
    // The window zooms out into the map.
    $('map').classList.remove('arrive');
    void $('map').offsetWidth;
    $('map').classList.add('arrive');
    arriving = true;
  }
  if (!state.cards[focusedId]) focusedId = next.current;
  if (carrying || dragging) { waiting = true; return true; }
  draw();
  if (arriving) {
    arriving = false;
    $('sky').scrollTop = 0;
    // Once arrived, redraws (finding, a tab closing) don't arrive again.
    setTimeout(() => $('map').classList.remove('arrive'), 700);
  }
  return true;
}, focus() {
  const node = tiles().find(n => n.dataset.id === focusedId) || tiles()[0];
  if (node) focusTile(node); else $('find').focus();
}};
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
