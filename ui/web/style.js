const $ = id => document.getElementById(id);
let state = null, bridge = null, sequence = 0, context = null, busy = false;
let colors = {}, chrome = {};
function chromeFields() {
  const grid = $('chrome-fields'); grid.replaceChildren();
  for (const [key, label] of Object.entries(state.chrome_fields)) {
    const wrap = document.createElement('div'), heading = document.createElement('label'), input = document.createElement('input');
    const note = document.createElement('code'), clear = document.createElement('button');
    heading.htmlFor = 'chrome-' + key; heading.textContent = label;
    input.id = heading.htmlFor; input.type = 'color'; input.value = chrome[key] || state.chrome_auto[key] || '#000000';
    const mark = () => { note.textContent = chrome[key] ? 'Yours · ' + chrome[key] : 'Automatic · ' + (state.chrome_auto[key] || ''); clear.hidden = !chrome[key]; };
    input.oninput = () => { chrome[key] = input.value; mark(); };
    clear.type = 'button'; clear.className = 'link'; clear.textContent = 'Automatic';
    clear.onclick = () => { delete chrome[key]; input.value = state.chrome_auto[key] || '#000000'; mark(); };
    mark(); wrap.append(heading, input, note, clear); grid.append(wrap);
  }
}
// Your own CSS comes last and wins: a colour it sets shows what is in effect
// (as this page draws it), and says so, rather than the colour it overrides.
function cssSets(token) {
  return new RegExp('(^|[\\s;{])' + token + '\\s*:').test(state.values.css || '');
}
function inEffect(token) {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
  if (!raw) return '';
  const probe = document.createElement('canvas').getContext('2d');
  probe.fillStyle = '#000000'; probe.fillStyle = raw;
  return /^#[0-9a-f]{6}$/i.test(probe.fillStyle) ? probe.fillStyle : '';
}
let paletteCss = null;
function paletteFields() {
  const base = {...state.palettes[$('theme').value]};
  if ($('accent').value !== state.defaults.accent) { base.accent = $('accent').value; base['accent-hover'] = $('accent').value; }
  const grid = $('palette-fields'); grid.replaceChildren();
  paletteCss = state.values.css || '';
  for (const [token, label] of Object.entries(state.guide.colors)) {
    const key = token.slice(2), wrap = document.createElement('div'), heading = document.createElement('label'), input = document.createElement('input');
    heading.htmlFor = 'color-' + key; heading.textContent = label;
    const fromCss = cssSets(token) ? inEffect(token) : '';
    input.id = heading.htmlFor; input.type = 'color'; input.value = fromCss || colors[key] || base[key];
    input.oninput = () => { colors[key] = input.value; };
    input.title = token; wrap.append(heading, input);
    if (fromCss) {
      const note = document.createElement('code'); note.className = 'from-css';
      note.textContent = 'Set by your CSS · ' + fromCss;
      input.title = token + ' is set by your own CSS below, which wins over this colour';
      wrap.append(note);
    }
    grid.append(wrap);
  }
}
function guide() {
  const target = $('css-guide'); target.replaceChildren();
  const table = document.createElement('table');
  for (const [name, description] of Object.entries({...state.guide.colors, ...state.guide.tokens, ...state.guide.selectors})) {
    const row = document.createElement('tr'), key = document.createElement('td'), value = document.createElement('td');
    key.textContent = name; value.textContent = description; row.append(key, value); table.append(row);
  }
  const note = document.createElement('p'); note.className = 'hint'; note.textContent = state.guide.precedence;
  target.append(table, note);
}
// Lumen: the fields shown here; fixed light colours (set by an agent or the
// style's JSON) are kept as they are.
const LUMEN_RANGES = ['light', 'card_radius', 'card_margin', 'card_shadow'];
const LUMEN_UNITS = {light: '%', card_shadow: '%', card_radius: ' px', card_margin: ' px'};
let lumenKept = {};
function fillLumen(value) {
  const all = {...(state?.guide?.lumen_defaults || {}), ...(value || {})};
  lumenKept = {light_colors: all.light_colors || {}};
  for (const key of LUMEN_RANGES) { const node = $('lumen-' + key); if (node && all[key] !== undefined) { node.value = all[key]; showLumen(key); } }
  if (all.follow_site !== undefined) $('lumen-follow_site').checked = all.follow_site;
  if (all.font) $('lumen-font').value = all.font;
  if (all.titles) $('lumen-titles').value = all.titles;
}
function showLumen(key) { $('lumen-' + key + '-value').textContent = $('lumen-' + key).value + LUMEN_UNITS[key]; }
for (const key of LUMEN_RANGES) $('lumen-' + key).addEventListener('input', () => showLumen(key));
function collectLumen() {
  const value = {...lumenKept, follow_site: $('lumen-follow_site').checked, font: $('lumen-font').value, titles: $('lumen-titles').value};
  for (const key of LUMEN_RANGES) value[key] = Number($('lumen-' + key).value);
  return value;
}
function fill(values) {
  colors = {...values.colors}; chrome = {...(values.chrome || {})};
  for (const [key, value] of Object.entries(values)) {
    // Light or dark is Steed's one setting (state.dark), not part of the form.
    if (key === 'colors' || key === 'chrome' || key === 'theme') continue;
    if (key === 'lumen') { fillLumen(value); continue; }
    const node = $(key); if (typeof value === 'boolean') node.checked = value; else node.value = value;
  }
  if (state) { paletteFields(); chromeFields(); }
}
function command(action, extra = {}) {
  if (!bridge || !state || busy) return;
  busy = true; $('save').disabled = true;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, ...extra}));
}
let layoutDirty = false, layoutShown = null;
function field(id, label, input) {
  const wrap = document.createElement('div'), heading = document.createElement('label');
  heading.htmlFor = id; heading.textContent = label; input.id = id;
  input.addEventListener('input', () => { layoutDirty = true; widthState(); });
  wrap.append(heading, input); return wrap;
}
function select(id, label, options, value) {
  const node = document.createElement('select');
  for (const [optionValue, text] of options) {
    const option = document.createElement('option'); option.value = optionValue; option.textContent = text; node.append(option);
  }
  node.value = value; return field(id, label, node);
}
function widthState() { const width = $('tab-vertical_width'); if (width) width.disabled = !['left', 'right'].includes($('tab-position').value); }
function layoutFields(layout, values = layout.values) {
  const grid = $('tab-fields'), flags = $('tab-flags');
  grid.replaceChildren(); flags.replaceChildren();
  for (const [key, options] of Object.entries(layout.choices))
    grid.append(select('tab-' + key, layout.labels[key], options, values.tabs[key]));
  const width = document.createElement('input');
  width.type = 'number'; width.min = layout.width[0]; width.max = layout.width[1]; width.value = values.tabs.vertical_width;
  grid.append(field('tab-vertical_width', layout.labels.vertical_width + ' (px)', width));
  grid.append(select('layout-density', 'Control spacing', layout.densities.map(d => [d, d[0].toUpperCase() + d.slice(1)]), values.density));
  grid.append(select('layout-text_size', 'Browser text', layout.text_sizes.map(d => [d, d[0].toUpperCase() + d.slice(1)]), values.text_size));
  for (const key of layout.flags) {
    const wrap = document.createElement('label'), box = document.createElement('input');
    wrap.className = 'check'; box.type = 'checkbox'; box.id = 'tab-' + key; box.checked = values.tabs[key];
    box.addEventListener('input', () => { layoutDirty = true; });
    wrap.append(box, document.createTextNode(layout.labels[key])); flags.append(wrap);
  }
  widthState();
  layoutDirty = false; layoutShown = JSON.stringify(values);
}
function collectLayout() {
  const layout = state.layout, tabs = {};
  for (const key of Object.keys(layout.choices)) tabs[key] = $('tab-' + key).value;
  for (const key of layout.flags) tabs[key] = $('tab-' + key).checked;
  tabs.vertical_width = Number($('tab-vertical_width').value);
  return {tabs, density: $('layout-density').value, text_size: $('layout-text_size').value};
}
// Shortcuts the page mentions, as they are now (they can be changed in
// Keyboard Shortcuts): data-keys names the command; data-format places them.
function showKeys(keys) {
  for (const node of document.querySelectorAll('[data-keys]')) {
    if (!keys || !(node.dataset.keys in keys)) continue;  // Unknown: keep Steed's text.
    const shown = keys[node.dataset.keys];
    node.textContent = shown ? (node.dataset.format || '{}').replace('{}', shown) : (node.dataset.none || '');
  }
}
window.steedUI = {render(next) {
  showKeys(next.keys);
  state = next;
  $('theme').value = next.dark ? 'dark' : 'light';
  // Incognito windows are always dark.
  $('theme').disabled = next.private;
  $('theme-hint').textContent = next.private ? 'Incognito windows are always dark.' : "Applies at once, to every window and Steed's pages. It is the same setting as Dark appearance in Settings → View.";
  if (context !== next.context) { context = next.context; sequence = 0; fill(next.values); $('all_profiles').checked = false; }
  guide(); chromeFields(); document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  // Your CSS changed (applied here or elsewhere): the colours it sets follow.
  if ((next.values.css || '') !== paletteCss) paletteFields();
  // Show newly saved values unless the user is in the middle of editing them.
  if (!layoutDirty && JSON.stringify(next.layout.values) !== layoutShown) layoutFields(next.layout);
  $('profile').textContent = 'Editing: ' + next.profile;
  for (const key of ['error', 'notice']) { $(key).textContent = next[key]; $(key).hidden = !next[key]; }
  $('conflict').hidden = !next.external_changes;
  $('all_profiles').disabled = next.private;
  if (next.ack >= sequence) busy = false;
  $('save').disabled = busy;
  return true;
}};
$('save').onclick = () => {
  const values = {};
  for (const [key, value] of Object.entries(state.defaults)) values[key] = key === 'colors' ? {...colors} : key === 'chrome' ? {...chrome} : key === 'lumen' ? collectLumen() : key === 'theme' ? state.values.theme : typeof value === 'boolean' ? $(key).checked : typeof value === 'number' ? Number($(key).value) : $(key).value;
  // One Apply for the whole page, Tabs & toolbar included.
  // Saved values show again once they differ from what the fields show.
  const layout = collectLayout();
  layoutDirty = false;
  // Said at once, beside the button: the new look takes a moment.
  $('error').hidden = true; $('notice').textContent = 'Applying…'; $('notice').hidden = false;
  command('save', {values, all_profiles: $('all_profiles').checked, layout});
};
$('reset').onclick = () => {
  fill(state.defaults);
  layoutFields(state.layout, state.layout.defaults);
  layoutDirty = true;
};
// Light or dark applies at once (the rest waits for Apply).
$('theme').onchange = () => { paletteFields(); command('theme', {value: $('theme').value}); };
// The other appearance pages, Settings → View and Layout.
for (const link of document.querySelectorAll('[data-open]')) link.onclick = () => command('open', {destination: link.dataset.open});
$('reset-palette').onclick = () => { colors = {}; $('accent').value = state.defaults.accent; paletteFields(); };
$('reload').onclick = () => { layoutDirty = false; layoutShown = null; command('reload'); };
$('chrome-keep').onclick = () => { chrome = {...state.chrome_auto, ...chrome}; chromeFields(); };
$('chrome-auto').onclick = () => { chrome = {}; chromeFields(); };
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
