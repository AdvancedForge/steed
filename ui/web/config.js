const $ = id => document.getElementById(id);
let state = null, bridge = null, sequence = 0, context = null;
const sent = new Map(), built = new Map();
function command(action, extra = {}) {
  if (!bridge || !state) return 0;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, ...extra}));
  return sequence;
}
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function set(key, value) { sent.set(key, command('set', {key, value})); }
function text(value) {
  if (typeof value === 'string') return value || '(none)';
  return JSON.stringify(value, null, 1).replace(/\n\s*/g, ' ');
}
// One control per kind: a switch, a number, a list to choose from, a line
// of text, a list (one item per line), or the value read-only.
function control(row) {
  const kind = row.kind;
  if (!row.editable) {
    const shown = element('code', 'readonly', row.shown.slice(0, 600));
    shown.title = row.shown.slice(0, 4000);
    return shown;
  }
  let input;
  if (kind === 'bool') {
    input = document.createElement('input'); input.type = 'checkbox'; input.setAttribute('role', 'switch');
    input.onchange = () => set(row.key, input.checked);
  } else if (kind === 'int' || kind === 'float') {
    input = document.createElement('input'); input.type = 'number';
    input.min = row.range[0]; input.max = row.range[1]; input.step = kind === 'int' ? 1 : 0.01;
    input.onchange = () => set(row.key, input.value.trim() === '' || isNaN(Number(input.value)) ? input.value : Number(input.value));
  } else if (kind === 'choice') {
    input = document.createElement('select');
    for (const [value, label] of row.choices || []) {
      const option = element('option', '', label === String(value) ? label : label + ' (' + JSON.stringify(value) + ')');
      option.value = JSON.stringify(value); input.append(option);
    }
    input.onchange = () => set(row.key, JSON.parse(input.value));
  } else if (kind === 'list') {
    input = document.createElement('textarea'); input.rows = 2; input.spellcheck = false;
    input.placeholder = row.choices ? 'One per line: ' + row.choices.map(c => c[0]).join(', ') : 'One per line';
    input.onchange = () => set(row.key, input.value.split('\n').map(line => line.trim()).filter(Boolean));
  } else {
    input = document.createElement('input'); input.type = 'text'; input.maxLength = 4096;
    input.spellcheck = false; input.autocomplete = 'off';
    input.onchange = () => set(row.key, input.value);
  }
  input.className = 'value-input'; input.setAttribute('aria-label', row.key);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') { show(row.key, true); input.blur(); }
  });
  return input;
}
function fill(input, row) {
  if (!input || !row.editable) return;
  if (row.kind === 'bool') input.checked = row.value === true;
  else if (row.kind === 'choice') input.value = JSON.stringify(row.value);
  else if (row.kind === 'list') input.value = Array.isArray(row.value) ? row.value.join('\n') : '';
  else input.value = row.value === null || row.value === undefined ? '' : String(row.value);
}
function build(row) {
  const line = element('div', 'setting'); line.setAttribute('role', 'row'); line.dataset.key = row.key;
  const name = element('div', 'name'); name.setAttribute('role', 'cell');
  const title = element('div', 'title'), code = element('code', 'key', row.key), mark = element('span', 'mark', 'modified');
  title.append(code, mark);
  const about = element('p', 'about', row.about), restart = element('p', 'restart', row.restart || '');
  restart.hidden = !row.restart;
  const invalid = element('p', 'invalid'), refused = element('p', 'refused'); refused.setAttribute('role', 'alert');
  name.append(title, about, restart, invalid, refused);
  if (row.link) {
    // Where else it changes: its switch in Settings, or its own page.
    const open = element('a', 'open', row.link.label); open.href = '#'; open.title = row.link.where;
    open.onclick = event => { event.preventDefault(); command('open', {key: row.key}); };
    name.append(open);
  }
  const value = element('div', 'value'); value.setAttribute('role', 'cell');
  const input = control(row); value.append(input);
  const fallback = element('div', 'default'); fallback.setAttribute('role', 'cell');
  fallback.append(element('span', 'caption', 'Default '), element('span', 'default-value', row.default_shown));
  const type = element('div', 'type', row.type + (row.range ? ' ' + row.range[0] + '–' + row.range[1] : '')); type.setAttribute('role', 'cell');
  const actions = element('div', 'actions'); actions.setAttribute('role', 'cell');
  const reset = element('button', 'reset', 'Reset'); reset.onclick = () => { sent.set(row.key, command('reset', {key: row.key})); };
  reset.title = 'Back to ' + row.default_shown;
  if (row.editable) actions.append(reset);
  line.append(name, value, fallback, type, actions);
  return {line, input, mark, invalid, refused, reset, about, row};
}
function show(key, force) {
  const item = built.get(key), row = state.rows.find(r => r.key === key);
  if (!item || !row) return;
  item.row = row;
  const focused = document.activeElement === item.input;
  const answered = sent.has(key) && state.ack >= sent.get(key);
  if (force || !focused || answered) fill(item.input, row);
  if (answered) sent.delete(key);
  item.line.classList.toggle('modified', row.modified);
  item.mark.hidden = !row.modified;
  // Reset only where there is something to put back, as in about:config.
  item.reset.style.visibility = row.modified ? 'visible' : 'hidden';
  item.invalid.textContent = row.invalid || ''; item.invalid.hidden = !row.invalid;
  const refused = (state.errors || {})[key] || '';
  item.refused.textContent = refused; item.refused.hidden = !refused;
  item.line.classList.toggle('has-error', !!refused);
}
function matches(row, words) {
  const haystack = [row.key, row.key.replace(/_/g, ' '), row.about, row.label || '', (row.link || {}).where || '',
    ...(row.choices || []).map(choice => String(choice[1]))].join(' ').toLowerCase();
  return words.every(word => haystack.includes(word));
}
function filter() {
  if (!state) return;
  const words = $('search').value.toLowerCase().split(/\s+/).filter(Boolean);
  const only = $('modified-only').checked;
  let shown = 0;
  for (const row of state.rows) {
    const visible = (!only || row.modified) && matches(row, words);
    built.get(row.key).line.hidden = !visible;
    if (visible) shown++;
  }
  const modified = state.rows.filter(row => row.modified).length;
  $('count').textContent = state.rows.length + ' settings · ' + modified + ' modified' + (shown !== state.rows.length ? ' · ' + shown + ' shown' : '');
  $('empty').hidden = shown > 0;
  $('empty').textContent = only && !modified ? 'Nothing is changed from its default.' : 'No setting matches.';
}
function records(list) {
  const target = $('record-rows'); target.replaceChildren();
  for (const record of list) {
    const line = element('div', 'record'), head = element('div', 'title');
    head.append(element('code', 'key', record.key));
    const value = element('code', 'readonly', record.stored ? text(record.value).slice(0, 300) : '(not yet)');
    line.append(head, element('p', 'about', record.about), value);
    target.append(line);
  }
  $('records-count').textContent = '(' + list.length + ', read-only)';
}
window.steedUI = {render(next) {
  state = next;
  if (context !== next.context) { context = next.context; sequence = 0; sent.clear(); }
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  const keys = next.rows.map(row => row.key).join(' ');
  if ($('rows').dataset.keys !== keys) {
    $('rows').replaceChildren(); built.clear();
    for (const row of next.rows) { const item = build(row); built.set(row.key, item); $('rows').append(item.line); }
    $('rows').dataset.keys = keys;
  }
  for (const row of next.rows) show(row.key, false);
  $('notice').textContent = next.notice || ''; $('notice').hidden = !next.notice;
  const out = next.left_out || {};
  let said = 'Keys, tokens and passwords are never here: Steed keeps them in your desktop\'s keyring and each profile\'s password vault, not in config.json.';
  if (out.secrets) said += ' ' + out.secrets + (out.secrets === 1 ? ' entry that looks like one is' : ' entries that look like one are') + ' left out.';
  if (out.unknown) said += ' ' + out.unknown + (out.unknown === 1 ? ' entry' : ' entries') + ' this Steed doesn\'t use ' + (out.unknown === 1 ? 'is' : 'are') + ' left out too.';
  $('left-out').textContent = said;
  records(next.records || []);
  filter();
  return true;
}};
$('search').addEventListener('input', filter);
$('modified-only').addEventListener('change', filter);
$('open-settings').addEventListener('click', event => { event.preventDefault(); command('open_page', {page: 'settings'}); });
for (const link of document.querySelectorAll('#notes a[data-page]')) {
  link.addEventListener('click', event => { event.preventDefault(); command('open_page', {page: link.dataset.page}); });
}
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
