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
    const mark = () => { note.textContent = chrome[key] ? 'Yours · ' + chrome[key] : 'Automatic · ' + (state.chrome_auto[key] || ''); clear.hidden = !chrome[key]; swatchNamed(input, label); };
    input.oninput = () => { chrome[key] = input.value; mark(); };
    clear.type = 'button'; clear.className = 'link'; clear.textContent = 'Automatic';
    clear.onclick = () => { delete chrome[key]; input.value = state.chrome_auto[key] || '#000000'; mark(); autosave(); };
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
let paletteCss = null, paletteShown = null;
// Each swatch shows the colour in use: yours, your CSS's, or the page's own
// (the New Tab photo's while pages match the browser), never a default the
// page doesn't wear.
function paletteFields() {
  paletteShown = JSON.stringify(state.palettes);
  const base = {...state.palettes[$('dark_mode').checked ? 'dark' : 'light']};
  if ($('accent').value !== state.defaults.accent) { base.accent = $('accent').value; base['accent-hover'] = $('accent').value; }
  const grid = $('palette-fields'); grid.replaceChildren();
  paletteCss = state.values.css || '';
  for (const [token, label] of Object.entries(state.guide.colors)) {
    const key = token.slice(2), wrap = document.createElement('div'), heading = document.createElement('label'), input = document.createElement('input');
    heading.htmlFor = 'color-' + key; heading.textContent = label;
    const fromCss = cssSets(token) ? inEffect(token) : '';
    input.id = heading.htmlFor; input.type = 'color'; input.value = fromCss || colors[key] || base[key];
    input.oninput = () => { colors[key] = input.value; swatchNamed(input, label); };
    swatchNamed(input, label); wrap.append(heading, input);
    if (fromCss) {
      const note = document.createElement('code'); note.className = 'from-css';
      note.textContent = 'Set by your CSS · ' + fromCss;
      input.title = label + ' · ' + fromCss + ' · set by your own CSS below (' + token + '), which wins over this colour';
      wrap.append(note);
    }
    grid.append(wrap);
  }
}
// A swatch says its name and hex when you point at it ("Accent · #355ed6").
function swatchNamed(input, label) { input.title = label + ' · ' + input.value; input.setAttribute('aria-label', label + ', ' + input.value); }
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
let lumenKept = {};
function fillLumen(value) {
  const all = {...(state?.guide?.lumen_defaults || {}), ...(value || {})};
  lumenKept = {light_colors: all.light_colors || {}};
  for (const key of LUMEN_RANGES) { const node = $('lumen-' + key); if (node && all[key] !== undefined) { node.value = all[key]; sliderShown(node); } }
  if (all.follow_site !== undefined) $('lumen-follow_site').checked = all.follow_site;
  if (all.font) $('lumen-font').value = all.font;
  if (all.titles) $('lumen-titles').value = all.titles;
}
// Every slider shows its value at the end of its track (design reviews,
// 2026-12-02: values hid in the labels, and widths were number fields).
function sliderShown(input) {
  const out = input.closest('.slider')?.querySelector('output');
  if (out) out.textContent = input.value + (input.dataset.unit || '');
}
function slidersShown() { for (const input of document.querySelectorAll('.slider input[type=range]')) sliderShown(input); }
document.addEventListener('input', event => { if (event.target.matches?.('.slider input[type=range]')) sliderShown(event.target); }, true);
// A mini window pinned beside the page (at its top when narrow) shows the
// page card's corners, the space around it, its shadow and light as you move
// them (design reviews, 2026-12-02: nothing previewed the sliders).
const PREVIEW_SCALE = 0.6;  // The mini window is about this size of a real one.
function preview() {
  const box = $('style-preview');
  if (!box) return;
  const value = key => Number($('lumen-' + key).value);
  box.style.setProperty('--mini-radius', value('card_radius') * PREVIEW_SCALE + 'px');
  box.style.setProperty('--mini-margin', value('card_margin') * PREVIEW_SCALE + 'px');
  box.style.setProperty('--mini-shadow', value('card_shadow') / 100);
  box.style.setProperty('--mini-light', value('light') / 100);
  box.classList.toggle('glass', $('glass').checked);
}
document.addEventListener('input', event => { if (event.target.closest?.('.style-shell')) preview(); }, true);
document.addEventListener('change', event => { if (event.target.closest?.('.style-shell')) preview(); }, true);
function slider(input, unit) {
  const wrap = document.createElement('div'), out = document.createElement('output');
  input.type = 'range'; input.dataset.unit = unit; wrap.className = 'slider';
  wrap.append(input, out); return wrap;
}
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
    // The personality has its own sliders (showPersonality).
    if (key === 'personality') { personality = {...value}; continue; }
    if (key === 'lumen') { fillLumen(value); continue; }
    const node = $(key); if (typeof value === 'boolean') node.checked = value; else node.value = value;
  }
  if (state) { paletteFields(); chromeFields(); }
  accentShown();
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
// Tab style: a picture of each style to choose from, not words such as
// "Rounded (Chrome-like)" (design reviews, 2026-12-02). The list stays,
// hidden, as what is saved.
function tabStyles() {
  const select = $('tab-style');
  if (!select) return;
  select.hidden = true;
  const group = document.createElement('div');
  group.className = 'tab-styles'; group.setAttribute('role', 'radiogroup');
  if (select.labels[0]) { select.labels[0].id = select.labels[0].id || 'tab-style-label'; group.setAttribute('aria-labelledby', select.labels[0].id); }
  const pick = value => {
    select.value = value;
    select.dispatchEvent(new Event('input', {bubbles: true})); select.dispatchEvent(new Event('change', {bubbles: true}));
    sync();
  };
  const sync = () => { for (const tile of group.children) { const on = tile.dataset.value === select.value; tile.setAttribute('aria-checked', on); tile.tabIndex = on ? 0 : -1; } };
  for (const option of select.options) {
    const tile = document.createElement('button'), thumb = document.createElement('span'), name = document.createElement('span');
    tile.type = 'button'; tile.className = 'tab-style'; tile.setAttribute('role', 'radio'); tile.dataset.value = option.value;
    thumb.className = 'thumb thumb-' + option.value; thumb.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < 3; i++) { const tab = document.createElement('i'); if (i === 1) tab.className = 'on'; thumb.append(tab); }
    name.textContent = option.textContent;
    tile.append(thumb, name);
    tile.addEventListener('click', () => pick(option.value));
    group.append(tile);
  }
  group.addEventListener('keydown', event => {
    const tiles = [...group.children], at = tiles.indexOf(document.activeElement);
    const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
    if (!step || at < 0) return;
    event.preventDefault();
    const next = tiles[(at + step + tiles.length) % tiles.length];
    pick(next.dataset.value); next.focus();
  });
  select.parentElement.append(group);
  sync();
}
function widthState() { const width = $('tab-vertical_width'); if (width) width.disabled = !['left', 'right'].includes($('tab-position').value); }
function layoutFields(layout, values = layout.values) {
  const grid = $('tab-fields'), flags = $('tab-flags');
  grid.replaceChildren(); flags.replaceChildren();
  for (const [key, options] of Object.entries(layout.choices))
    grid.append(select('tab-' + key, layout.labels[key], options, values.tabs[key]));
  const width = document.createElement('input');
  const widthRow = slider(width, ' px');
  width.min = layout.width[0]; width.max = layout.width[1]; width.step = 10; width.value = values.tabs.vertical_width;
  const widthField = field('tab-vertical_width', layout.labels.vertical_width, width);
  widthField.append(widthRow); widthRow.prepend(width); grid.append(widthField);
  grid.append(select('layout-density', 'Density', layout.densities.map(d => [d, d[0].toUpperCase() + d.slice(1)]), values.density));
  grid.append(select('layout-text_size', 'Browser text', layout.text_sizes.map(d => [d, d[0].toUpperCase() + d.slice(1)]), values.text_size));
  for (const key of layout.flags) {
    const wrap = document.createElement('label'), box = document.createElement('input');
    wrap.className = 'check'; box.type = 'checkbox'; box.id = 'tab-' + key; box.checked = values.tabs[key];
    box.addEventListener('input', () => { layoutDirty = true; });
    wrap.append(box, document.createTextNode(layout.labels[key])); flags.append(wrap);
  }
  tabStyles();
  widthState();
  // Layout: the address bar's buttons, menus, sidebar and panels (a page
  // of its own until round 9).
  layoutEdit = JSON.parse(JSON.stringify({toolbar: values.toolbar, menus: values.menus, sidebar: values.sidebar, panels: values.panels}));
  for (const panel of layoutEdit.panels) panel.order = [...panel.actions, ...Object.keys(layout.panel_actions).filter(n => !panel.actions.includes(n))];
  $('sidebar-side').value = layoutEdit.sidebar.side;
  $('sidebar-width').min = layout.sidebar_range[0]; $('sidebar-width').max = layout.sidebar_range[1];
  $('sidebar-width').value = layoutEdit.sidebar.width;
  renderToolbar(); renderMenus(); renderPanels(); slidersShown();
  layoutDirty = false; layoutShown = JSON.stringify(values);
}
let layoutEdit = null;
// Saved as you change them, the layout's fields are drawn again from what is
// saved: the keyboard stays on the control it was on.
function relayout(layout) {
  const held = document.activeElement, section = $('layout-section'), tabs = $('tabs-section');
  const inside = held && (section.contains(held) || tabs.contains(held));
  const id = inside && held.id, row = inside && held.closest('[data-row]'), label = inside && held.getAttribute('aria-label');
  layoutFields(layout);
  if (!inside) return;
  const again = id ? $(id) : row && document.querySelector('[data-row="' + row.dataset.row + '"] [aria-label="' + label + '"]');
  if (again && !again.disabled) again.focus();
}
function edited() { layoutDirty = true; updateDirty(); }
// A button's edit (↑, ↓, a panel added or removed) is saved at once, as a
// choice is (autosave).
function done() { edited(); autosave(); }
// Each row moves by its handle: drag it, or press ↑ or ↓ (Home, End) on it
// (design reviews, 2026-12-02: 24 px ↑ and ↓ buttons were fiddly). The moved
// row keeps the keyboard.
function grip() {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 16 16'); svg.setAttribute('aria-hidden', 'true');
  for (const [x, y] of [[5.5, 3.5], [10.5, 3.5], [5.5, 8], [10.5, 8], [5.5, 12.5], [10.5, 12.5]]) {
    const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    dot.setAttribute('cx', x); dot.setAttribute('cy', y); dot.setAttribute('r', 1.4); svg.append(dot);
  }
  return svg;
}
function moves(list, index, redraw, name, focusId) {
  const handle = document.createElement('button');
  handle.type = 'button'; handle.className = 'drag-handle';
  handle.setAttribute('aria-label', 'Move ' + name); handle.title = 'Drag to move, or press ↑ or ↓';
  handle.setAttribute('aria-describedby', 'reorder-help');
  handle.append(grip());
  const refocus = () => document.querySelector('[data-row="' + focusId + '"] .drag-handle')?.focus();
  const moveTo = to => {
    to = Math.max(0, Math.min(list.length - 1, to));
    if (to === index) return;
    list.splice(to, 0, list.splice(index, 1)[0]);
    redraw(); done(); refocus();
  };
  handle.addEventListener('keydown', event => {
    const to = {ArrowUp: index - 1, ArrowDown: index + 1, Home: 0, End: list.length - 1}[event.key];
    if (to === undefined) return;
    event.preventDefault(); moveTo(to);
  });
  handle.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    const row = handle.closest('li'), parent = row.parentElement;
    try { handle.setPointerCapture(event.pointerId); } catch (error) { /* A synthetic pointer. */ }
    row.classList.add('dragging');
    const follow = moved => {
      const rows = [...parent.children].filter(other => other !== row);
      const after = rows.find(other => { const box = other.getBoundingClientRect(); return moved.clientY < box.top + box.height / 2; });
      parent.insertBefore(row, after || null);
    };
    const drop = () => {
      handle.removeEventListener('pointermove', follow); handle.removeEventListener('pointerup', drop);
      handle.removeEventListener('pointercancel', drop);
      row.classList.remove('dragging');
      const to = [...parent.children].indexOf(row);
      if (to !== index) moveTo(to); else refocus();
    };
    handle.addEventListener('pointermove', follow); handle.addEventListener('pointerup', drop);
    handle.addEventListener('pointercancel', drop);
  });
  return handle;
}
function renderToolbar() {
  const target = $('toolbar-list'), labels = state.layout.toolbar_labels; target.replaceChildren();
  const order = layoutEdit.toolbar.order;
  order.forEach((name, index) => {
    const row = document.createElement('li'), label = document.createElement('label');
    row.dataset.row = 'toolbar-' + name;
    if (state.layout.fixed.includes(name)) { label.className = 'fixed'; label.textContent = labels[name]; }
    else {
      const box = document.createElement('input'); box.type = 'checkbox'; box.id = 'show-' + name;
      box.checked = !layoutEdit.toolbar.hidden.includes(name);
      box.onchange = () => {
        const hidden = layoutEdit.toolbar.hidden.filter(n => n !== name);
        layoutEdit.toolbar.hidden = box.checked ? hidden : [...hidden, name]; edited();
      };
      label.append(box, document.createTextNode(labels[name]));
    }
    row.append(moves(order, index, renderToolbar, labels[name], 'toolbar-' + name), label); target.append(row);
  });
}
function renderMenus() {
  const target = $('menu-list'), labels = state.layout.menu_labels; target.replaceChildren();
  layoutEdit.menus.forEach((name, index) => {
    const row = document.createElement('li'), label = document.createElement('span');
    row.dataset.row = 'menu-' + name; label.textContent = labels[name];
    row.append(moves(layoutEdit.menus, index, renderMenus, labels[name], 'menu-' + name), label); target.append(row);
  });
}
function renderPanels() {
  const target = $('panel-list'), names = state.layout.panel_actions; target.replaceChildren();
  layoutEdit.panels.forEach((panel, number) => {
    const box = document.createElement('fieldset'), legend = document.createElement('legend');
    box.className = 'panel'; legend.textContent = 'Panel ' + (number + 1);
    const title = document.createElement('input'); title.type = 'text'; title.maxLength = 48; title.value = panel.title; title.id = 'panel-title-' + number;
    title.oninput = () => { panel.title = title.value.trim(); edited(); };
    const where = document.createElement('select'); where.id = 'panel-placement-' + number;
    for (const [value, text] of [['top', 'Above the page'], ['bottom', 'Below the page']]) where.append(new Option(text, value, false, panel.placement === value));
    where.onchange = () => { panel.placement = where.value; edited(); };
    const look = document.createElement('select'); look.id = 'panel-emphasis-' + number;
    for (const [value, text] of [['neutral', 'Plain'], ['accent', 'In the accent colour']]) look.append(new Option(text, value, false, panel.emphasis === value));
    look.onchange = () => { panel.emphasis = look.value; edited(); };
    const fields = document.createElement('div'); fields.className = 'grid three';
    for (const [node, text] of [[title, 'Name'], [where, 'Where'], [look, 'Look']]) {
      const wrap = document.createElement('div'), label = document.createElement('label');
      label.htmlFor = node.id; label.textContent = text; wrap.append(label, node); fields.append(wrap);
    }
    const list = document.createElement('ol'), note = document.createElement('p');
    list.className = 'order-list'; note.className = 'hint'; note.setAttribute('role', 'status');
    const draw = () => {
      list.replaceChildren();
      panel.order.forEach((name, index) => {
        const row = document.createElement('li'), label = document.createElement('label'), check = document.createElement('input');
        row.dataset.row = 'panel-' + number + '-' + name; check.type = 'checkbox'; check.checked = panel.actions.includes(name);
        check.onchange = () => {
          const chosen = panel.order.filter(n => n === name ? check.checked : panel.actions.includes(n));
          if (!chosen.length || chosen.length > state.layout.max_actions) {
            check.checked = !check.checked;
            note.textContent = 'Keep one to ' + state.layout.max_actions + ' actions in a panel.'; return;
          }
          note.textContent = ''; panel.actions = chosen; edited();
        };
        label.append(check, document.createTextNode(names[name]));
        row.append(moves(panel.order, index, () => { panel.actions = panel.order.filter(n => panel.actions.includes(n)); draw(); }, names[name], 'panel-' + number + '-' + name), label);
        list.append(row);
      });
    };
    draw();
    const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = 'Remove this panel';
    remove.onclick = () => { layoutEdit.panels.splice(number, 1); renderPanels(); done(); };
    box.append(legend, fields, list, note, remove); target.append(box);
  });
  $('add-panel').disabled = layoutEdit.panels.length >= state.layout.max_panels;
}
$('add-panel').onclick = () => {
  const actions = [...state.layout.panel_defaults];
  layoutEdit.panels.push({id: '', title: 'Quick actions', placement: 'top', emphasis: 'neutral', actions,
    order: [...actions, ...Object.keys(state.layout.panel_actions).filter(n => !actions.includes(n))]});
  renderPanels(); done();
  $('panels-section').open = true;
};
$('sidebar-side').onchange = () => { layoutEdit.sidebar.side = $('sidebar-side').value; edited(); };
$('sidebar-width').oninput = () => { layoutEdit.sidebar.width = Number($('sidebar-width').value); edited(); };
function named() {
  const list = $('named-list'), names = state.layout.named;
  const chosen = list.value; list.replaceChildren();
  for (const name of names) list.append(new Option(name + (name === state.layout.active ? ' (in use)' : ''), name));
  if (!names.length) list.append(new Option('None yet', ''));
  if (names.includes(chosen)) list.value = chosen;
  list.disabled = $('named-use').disabled = $('named-delete').disabled = !names.length;
}
for (const [id, op] of [['named-use', 'use'], ['named-delete', 'delete'], ['named-save', 'save']]) $(id).onclick = () => {
  const name = op === 'save' ? $('named-name').value.trim() : $('named-list').value;
  if (!name) return;
  if (op === 'use') { layoutDirty = false; layoutShown = null; }
  command('named', {op, name});
  if (op === 'save') $('named-name').value = '';
};
function collectLayout() {
  const layout = state.layout, tabs = {};
  for (const key of Object.keys(layout.choices)) tabs[key] = $('tab-' + key).value;
  for (const key of layout.flags) tabs[key] = $('tab-' + key).checked;
  tabs.vertical_width = Number($('tab-vertical_width').value);
  return {tabs, density: $('layout-density').value, text_size: $('layout-text_size').value,
    toolbar: layoutEdit.toolbar, menus: layoutEdit.menus, sidebar: layoutEdit.sidebar,
    panels: layoutEdit.panels.map(({id, title, placement, emphasis, actions}) => ({id, title, placement, emphasis, actions}))};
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
  // Dark appearance: Settings → View's own switch, mirrored here.
  $('dark_mode').checked = next.dark;
  // Incognito windows are always dark, in their own purple.
  $('dark_mode').disabled = next.private;
  choicesOf($('colours'), next.browser_colours);
  if (document.activeElement !== $('colours')) $('colours').value = next.colours;
  $('colours').disabled = next.private;
  $('theme-hint').textContent = next.private ? 'Incognito windows are always dark.' : "Every window and Steed's pages, at once.";
  if (context !== next.context) { context = next.context; sequence = 0; fill(next.values); $('style_scope').value = 'this'; restSaved = null; }
  // A personality changed the look: its fields below show what it set.
  personality = {...(next.values.personality || {})};
  if (next.personality && next.personality.revision !== personalityShown) {
    if (personalityShown !== null) { fillLumen(next.values.lumen); restSaved = null; }
    personalityShown = next.personality.revision;
  }
  showPersonality(next.personality);
  // Your agent changed the look (Describe a look): the fields show what it
  // set, and what you typed in your own CSS stays as you typed it.
  if (next.talk && next.talk.revision !== talkRevision) {
    if (talkRevision !== null && next.talk.moved.length) {
      const css = $('css').value; fill(next.values); $('css').value = css; restSaved = null;
    }
    talkRevision = next.talk.revision;
  }
  showTalk(next.talk, next.talk_offered);
  guide(); chromeFields(); document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  // Your CSS changed (applied here or elsewhere): the colours it sets follow.
  // So do the page's own colours (a new photo).
  if ((next.values.css || '') !== paletteCss || JSON.stringify(next.palettes) !== paletteShown) paletteFields();
  // Show newly saved values unless the user is in the middle of editing them.
  let relaid = false;
  if (!layoutDirty && JSON.stringify(next.layout.values) !== layoutShown) { relayout(next.layout); layoutFrom = next.layout.values; relaid = true; }
  named();
  // Opened at a part of the page (steed:layout: Layout).
  if (next.section && next.section_token !== sectionShown) {
    sectionShown = next.section_token;
    requestAnimationFrame(() => { const part = $(next.section + '-section'); if (part) part.scrollIntoView({block: 'start'}); });
  }
  // Which profile "This profile only" is (Global: the one Steed comes with).
  $('style_scope').title = next.scope;
  $('error').textContent = next.error; $('error').hidden = !next.error;
  said(next);
  $('conflict').hidden = !next.external_changes;
  // Incognito's style lasts for its windows: never every profile's.
  $('style_scope').disabled = next.private;
  if (next.ack >= sequence) busy = false;
  $('save').disabled = busy;
  // What is saved, as the form shows it: the rest of the page saves itself
  // (autosave), your CSS waits for Save CSS.
  if (restSaved === null) restSaved = restState();
  else if (!busy && saving && !next.error) restSaved = restSent;
  // Another window's layout: what is saved now.
  else if (relaid && !busy && !saving && autoTimer === null && !autoPending) restSaved = restState();
  if (!busy) saving = false;
  if (!busy && autoPending) { autoPending = false; autosave(); }
  if (!busy) flushPersonality();
  updateDirty();
  accentShown();
  slidersShown();
  preview();
  badges();
  return true;
}};
// Which profiles each setting applies to, as a quiet badge after its name,
// the same as Settings' (design reviews, 2026-12-02): data-scope on it or
// around it says "every" (light or dark, tabs and layout), "this" (always
// this profile: its colours' source) or "profile" (this one, or every one
// with Use this style in all my profiles). A group of fields (the colours,
// the toolbar's buttons) has one, on its heading (data-badge).
// Style's scope, at the top: this profile only (the default each time the
// page opens), or every profile and new ones (what you change is saved as
// the style they all share).
const everyProfile = () => $('style_scope').value === 'every';
function choicesOf(select, choices) {
  const key = JSON.stringify(choices || []);
  if (!select || !choices || select.dataset.choices === key) return;
  const value = select.value;
  select.replaceChildren(...choices.map(([v, label]) => new Option(label, v)));
  select.dataset.choices = key; select.value = value;
}
function badges() {
  if (!state?.scopes || !window.steedControls?.scope) return;
  const words = kind => kind === 'profile' ? state.scopes[everyProfile() ? 'every' : 'this'] : state.scopes[kind];
  const kindOf = node => node.closest('[data-scope]')?.dataset.scope || 'profile';
  for (const name of document.querySelectorAll('.style-shell [data-badge]')) window.steedControls.scope(name, kindOf(name), words(kindOf(name)));
  for (const field of document.querySelectorAll('.style-shell :is(select, input, textarea)')) {
    if (field.type === 'hidden' || field.closest('[data-badge-group]') || !field.labels?.length) continue;
    const name = field.closest('.toggle-row')?.querySelector('strong') || field.labels[0];
    window.steedControls.scope(name, kindOf(field), words(kindOf(field)));
  }
}
$('style_scope').addEventListener('change', badges);
// The saved layout the fields were filled from: only what you change is
// saved over another window's changes.
let saving = false, sectionShown = 0, layoutFrom = null;
// Everything here but your own CSS is saved as you change it, as in the rest
// of Settings: Save changes, when everything else saved at once, read as
// saved when it wasn't (power, rounds 11 and 12). Your CSS waits for Save
// CSS: half-typed rules would restyle every page as you typed.
let restSaved = null, restSent = null, autoPending = false, autoTimer = null;
function restState() { const values = formValues(); delete values.css; return JSON.stringify([values, collectLayout(), everyProfile()]); }
function cssDirty() { return !!state && $('css').value !== (state.values.css || ''); }
// Not saved as you change them: your CSS, the light-or-dark and colours
// choices (saved by their own commands) and a saved layout's name.
const OWN_SAVE = new Set(['css', 'dark_mode', 'colours', 'accent_choice', 'accent_own', 'style_scope', 'named-name', 'named-list', 'personality-boldness', 'personality-airiness', 'talk-text']);
function autosave() {
  clearTimeout(autoTimer);
  autoTimer = setTimeout(() => {
    autoTimer = null;
    if (!state || restSaved === null || restState() === restSaved) return;
    if (busy) { autoPending = true; return; }
    send(false);
  }, 150);
}
function send(withCss) {
  const values = formValues();
  if (!withCss) values.css = state.values.css || '';
  // One save for the whole page, Tabs & toolbar and Layout included.
  // Saved values show again once they differ from what the fields show.
  const layout = collectLayout();
  restSent = restState(); layoutDirty = false; saving = true;
  command('save', {values, all_profiles: everyProfile(), layout, layout_from: layoutFrom});
}
document.addEventListener('change', event => {
  const target = event.target;
  if (!state || !(target instanceof Element) || OWN_SAVE.has(target.id) || target.closest('#named-section')) return;
  autosave();
}, true);
function formValues() {
  const values = {};
  for (const [key, value] of Object.entries(state.defaults)) values[key] = key === 'colors' ? {...colors} : key === 'chrome' ? {...chrome} : key === 'lumen' ? collectLumen() : key === 'theme' ? state.values.theme : key === 'personality' ? {...personality} : typeof value === 'boolean' ? $(key).checked : typeof value === 'number' ? Number($(key).value) : $(key).value;
  return values;
}
// Personality: calm to bold, dense to airy; presets put both sliders
// somewhere. It applies as you move (saved by its own command, with one
// Undo), and the fields it sets below show their new values.
let personality = {}, personalityShown = null, personalityWanted = null, personalityTimer = null;
function showPersonality(next) {
  if (!next) return;
  for (const [id, key] of [['personality-boldness', 'boldness'], ['personality-airiness', 'airiness']])
    if (document.activeElement !== $(id) && personalityWanted === null) $(id).value = next[key];
  for (const button of document.querySelectorAll('[data-preset]')) {
    const [boldness, airiness] = next.presets[button.dataset.preset] || [];
    button.setAttribute('aria-pressed', boldness === next.boldness && airiness === next.airiness);
  }
  $('personality-undo').hidden = !next.undo;
}
function flushPersonality() {
  if (personalityWanted === null || busy) return;
  const [boldness, airiness] = personalityWanted; personalityWanted = null;
  mark(null, document.querySelector('#personality-section h2'));
  command('personality', {boldness, airiness, all_profiles: everyProfile()});
}
function wantPersonality(boldness, airiness) {
  personalityWanted = [boldness, airiness];
  clearTimeout(personalityTimer); personalityTimer = setTimeout(flushPersonality, 120);
}
for (const id of ['personality-boldness', 'personality-airiness'])
  $(id).addEventListener('input', () => wantPersonality(Number($('personality-boldness').value), Number($('personality-airiness').value)));
for (const button of document.querySelectorAll('[data-preset]')) button.onclick = () => {
  const [boldness, airiness] = state.personality.presets[button.dataset.preset];
  $('personality-boldness').value = boldness; $('personality-airiness').value = airiness;
  wantPersonality(boldness, airiness);
};
$('personality-middle').onclick = () => {
  $('personality-boldness').value = 50; $('personality-airiness').value = 50; wantPersonality(50, 50);
};
$('personality-undo').onclick = () => { personalityWanted = null; command('personality_undo'); };
// Only your CSS can be unsaved: it says so beside Save CSS until saved.
function updateDirty() { if (state) $('dirty').hidden = !cssDirty(); }
// Each change is saved as you make it, and a short check beside it says so
// (design reviews, 2026-12-02: no bar at the foot, whose Save CSS looked like
// the page's main action); what isn't a setting's save (a saved layout used,
// the look put back) shows in a toast.
let tickFor = null, noticeShown = null, marking = false;
function mark(field, name = null) { tickFor = {field, name, sequence: sequence + 1}; }
document.addEventListener('change', event => {
  const field = event.target;
  if (marking || !(field instanceof Element) || !field.closest('.style-shell')) return;
  if (['css', 'style_scope', 'named-name', 'named-list', 'talk-text'].includes(field.id)) return;
  marking = true; queueMicrotask(() => { marking = false; });
  mark(field);
}, true);
function said(next) {
  const notice = next.notice || '', key = next.ack + '|' + notice;
  if (!notice || next.error || key === noticeShown) return;
  noticeShown = key;
  if (tickFor && next.ack >= tickFor.sequence) {
    const {field, name} = tickFor; tickFor = null;
    window.steedControls?.saved(field, 'Saved', notice, name);
  } else if (!notice.startsWith('Saved')) window.steedControls?.toast(notice);
}
for (const event of ['input', 'change']) document.addEventListener(event, () => { if (state) updateDirty(); }, true);
// Save CSS: your CSS, with anything else not saved yet.
$('save').onclick = () => { clearTimeout(autoTimer); $('dirty').hidden = true; mark($('save'), $('css-status')); send(true); };
// Steed's own choices for everything here but your CSS, saved at once,
// with an Undo in a toast that puts back what you had.
function restore(values, layout, chosen) {
  fill({...values, css: $('css').value}); personality = {...chosen};
  layoutFields(state.layout, layout);
  layoutDirty = true; updateDirty(); autosave();
}
$('reset').onclick = () => {
  const before = [formValues(), collectLayout(), {...personality}];
  restore(state.defaults, state.layout.defaults, {});
  window.steedControls?.toast("Steed's defaults are back.", {action: 'Undo', onAction: () => restore(...before)});
};
// Light or dark applies at once (saved by its own command).
$('dark_mode').onchange = () => { paletteFields(); command('theme', {value: $('dark_mode').checked ? 'dark' : 'light'}); };
// Accent colour, the same list as Settings → View's: Automatic, one of
// Steed's, or your own; it is the browser's accent (Each browser colour).
function accentShown() {
  const list = $('accent_choice'), own = $('accent_own');
  if (!state?.accents) return;
  const key = JSON.stringify(state.accents);
  if (list.dataset.choices !== key) {
    list.dataset.choices = key;
    const automatic = list.options[0], yours = list.options[list.options.length - 1];
    list.replaceChildren(automatic, ...state.accents.map(([hex, name]) => new Option(name, hex)), yours);
  }
  const chosen = chrome.accent || '', known = state.accents.some(([hex]) => hex === chosen);
  if (document.activeElement !== list) list.value = !chosen ? '' : known ? chosen : 'own';
  if (document.activeElement !== own) own.value = chosen || state.chrome_auto?.accent || '#355ed6';
  list.disabled = own.disabled = !!state.private;
}
function chooseAccent(value) {
  if (value) chrome.accent = value.toLowerCase(); else delete chrome.accent;
  chromeFields(); accentShown(); autosave();
}
$('accent_choice').onchange = () => { const value = $('accent_choice').value; if (value === 'own') $('accent_own').click(); else chooseAccent(value); };
$('accent_own').onchange = () => chooseAccent($('accent_own').value);
// So do the browser's colours: the photo's, or neutral greys.
$('colours').onchange = () => command('colours', {value: $('colours').value});
// Settings → View, User Scripts, a layout to or from a file.
for (const link of document.querySelectorAll('[data-open]')) link.onclick = () => command('open', {destination: link.dataset.open});
$('reset-palette').onclick = () => { colors = {}; $('accent').value = state.defaults.accent; paletteFields(); autosave(); };
// Undo CSS changes: the form shows what is saved again.
$('reload').onclick = () => { layoutDirty = false; layoutShown = null; restSaved = null; command('reload'); };
$('chrome-keep').onclick = () => { chrome = {...state.chrome_auto, ...chrome}; chromeFields(); autosave(); };
$('chrome-auto').onclick = () => { chrome = {}; chromeFields(); autosave(); };
// Describe a look: your words go to your agent, which answers with changes
// to the look only; Steed makes them one after another and each control it
// moves lights up here as it goes, with one Undo for the whole change
// (design reviews, 2026-12-02: "style by talking").
let talkRevision = null, talkBatch = null, talkShown = 0, talkRows = '', talkTimer = null, talkBack = false, talkBackBatch = null;
const talkQueue = [];
const lessMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.effects === 'minimal';
function talkTarget(id) {
  const node = id ? $(id) : null;
  if (!node) return null;
  if (id === 'tab-style') return node.parentElement?.querySelector('.tab-styles') || node.parentElement;
  return node.closest('.slider, .axis, label.check, .toggle-row, .accent-row') || node.parentElement;
}
function lightNext() {
  talkTimer = null;
  const target = talkTarget(talkQueue.shift());
  if (target) {
    for (let part = target.closest('details'); part; part = part.parentElement?.closest('details')) part.open = true;
    target.scrollIntoView({block: 'center', behavior: lessMotion() ? 'auto' : 'smooth'});
    target.classList.remove('talk-lit'); void target.offsetWidth; target.classList.add('talk-lit');
    setTimeout(() => target.classList.remove('talk-lit'), 2400);
  }
  if (talkQueue.length) talkTimer = setTimeout(lightNext, 260);
  else if (talkBack) {
    // Done: back to what changed, and its Undo.
    talkBack = false;
    talkTimer = setTimeout(() => { talkTimer = null; $('talk-section').scrollIntoView({block: 'nearest', behavior: lessMotion() ? 'auto' : 'smooth'}); }, 1100);
  }
}
const TALK_SAID = {
  thinking: talk => (talk.agent || 'Your agent') + ' is choosing…',
  applying: talk => talk.summary ? 'Restyling: ' + talk.summary : 'Restyling…',
  done: talk => {
    const count = talk.moved.length;
    const summary = talk.summary && !/[.!?…]$/.test(talk.summary) ? talk.summary + '.' : talk.summary;
    return [summary, count ? 'Changed ' + count + (count === 1 ? ' setting.' : ' settings.') : 'Nothing needed changing.', talk.error].filter(Boolean).join(' ');
  },
  unchanged: talk => talk.summary,
  failed: talk => talk.error,
  undone: () => 'The look you had is back.',
};
function showTalk(talk, offered) {
  $('talk-section').hidden = !offered;
  if (!talk) return;
  const working = talk.state === 'thinking' || talk.state === 'applying';
  $('talk-send').disabled = working;
  for (const idea of document.querySelectorAll('[data-talk]')) idea.disabled = working;
  const status = $('talk-status');
  status.className = 'talk-status' + (talk.state ? ' ' + talk.state : '');
  status.textContent = (TALK_SAID[talk.state] || (() => ''))(talk);
  // What moved, as it stands (a value moved twice shows once); each control
  // lights as it moves.
  const list = $('talk-moved'), rows = JSON.stringify(talk.moved);
  const fresh = talk.batch !== talkBatch;
  if (fresh) { talkBatch = talk.batch; talkShown = 0; }
  if (rows !== talkRows) {
    const had = new Set(fresh ? [] : [...list.children].map(row => row.dataset.name));
    talkRows = rows;
    list.replaceChildren(...talk.moved.map(moved => {
      const row = document.createElement('li'), name = document.createElement('b'), was = document.createElement('span');
      row.dataset.name = moved.name; row.classList.toggle('new', !had.has(moved.name));
      name.textContent = moved.label; was.className = 'was'; was.textContent = moved.before;
      row.append(name, was, document.createTextNode('→ ' + moved.after));
      return row;
    }));
  }
  list.hidden = !talk.moved.length;
  talkQueue.push(...talk.lit.slice(talkShown));
  talkShown = talk.lit.length;
  if ((talk.state === 'done' || talk.state === 'undone') && talk.moved.length && talkBackBatch !== talk.batch) { talkBackBatch = talk.batch; talkBack = true; }
  $('talk-undo').hidden = !talk.undo;
  $('talk-used').textContent = talk.used || '';
  $('talk-actions').hidden = !talk.undo && !talk.used;
  if ((talkQueue.length || talkBack) && !talkTimer) lightNext();
}
$('talk-form').addEventListener('submit', event => {
  event.preventDefault();
  const text = $('talk-text').value.trim();
  if (!text) { $('talk-text').focus(); return; }
  command('describe', {text, all_profiles: everyProfile()});
});
for (const idea of document.querySelectorAll('[data-talk]')) idea.onclick = () => { $('talk-text').value = idea.dataset.talk; $('talk-form').requestSubmit(); };
$('talk-undo').onclick = () => command('describe_undo');
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
