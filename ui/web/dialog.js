let state = null, bridge = null, sequence = 0, context = null, seen = new Set(), placed = false;
const nodes = new Map(), $ = id => document.getElementById(id);
// The glyphs of empty lists (24 px line drawings in the page's ink).
const EMPTY_GLYPHS = {
  downloads: '<path d="M12 4v11"/><path d="m7.5 10.5 4.5 4.5 4.5-4.5"/><path d="M5 19h14"/>',
  history: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>',
  bookmarks: '<path d="m12 4 2.4 4.9 5.4.8-3.9 3.8.9 5.4L12 16.4l-4.8 2.5.9-5.4-3.9-3.8 5.4-.8z"/>',
  files: '<path d="M4 7.5A1.5 1.5 0 0 1 5.5 6h4l2 2h7A1.5 1.5 0 0 1 20 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z"/><path d="M12 11v5"/><path d="M9.5 13.5h5"/>',
  skills: '<path d="m5 19 9-9"/><path d="m14 10 2-2"/><path d="M17 3v3"/><path d="M15.5 4.5h3"/><path d="M19.5 9v2"/><path d="M18.5 10h2"/><path d="M9 4v2"/><path d="M8 5h2"/>',
  permissions: '<path d="M12 3.5 5 6.2v5c0 4.2 2.9 7.8 7 8.8 4.1-1 7-4.6 7-8.8v-5z"/><path d="m9 12 2 2 4-4"/>',
  list: '<rect x="4" y="5" width="16" height="14" rx="2.5"/><path d="M8 10h8"/><path d="M8 14h5"/>',
};
// What a dragged row carries: its token, for the list it is dropped on.
const ROW_TYPE = 'application/x-steed-row';
function command(action, id, value, extra = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, id, value, ...extra}));
}
function children(container, definitions) {
  const wanted = [];
  for (const node of definitions.filter(Boolean)) {
    seen.add(node.id);
    let entry = nodes.get(node.id);
    if (!entry || entry.kind !== node.kind) { entry = build(node); nodes.set(node.id, entry); }
    update(entry, node); wanted.push(entry.element);
    // A select's own choice control (controls.js) stays beside it: dropped
    // on the page's next drawing, the desktop's list showed in its place,
    // 4 px taller, moving what was below (round 18).
    const control = entry.element.tagName === 'SELECT' && window.steedControls?.controlOf(entry.element);
    if (control) wanted.push(control);
  }
  for (const element of [...container.children]) if (!wanted.includes(element)) element.remove();
  wanted.forEach((element, index) => { if (container.children[index] !== element) container.insertBefore(element, container.children[index] || null); });
}
// Small pictures of Steed's own things in use, for their pages while empty
// (ui/terms.py, by name): fixed markup, never page text, drawn in the page's
// own colours (dialog.css).
const PICTURES = {
  watches: '<rect class="p-card" x="16" y="10" width="208" height="100" rx="14"/><circle class="p-soft" cx="44" cy="38" r="15"/><path class="p-stroke" d="M34 38s4-6 10-6 10 6 10 6-4 6-10 6-10-6-10-6z"/><circle class="p-accent" cx="44" cy="38" r="2.5"/><text class="strong" x="68" y="35">Kettle, under £40</text><text x="68" y="51">Checked 2 h ago</text><rect class="p-soft" x="174" y="39" width="40" height="18" rx="9"/><text class="accent" x="194" y="52" text-anchor="middle">£38</text><polyline class="p-spark" points="34,94 62,86 90,90 118,80 146,84 174,74 200,78"/><circle class="p-accent" cx="200" cy="78" r="4"/>',
  packs: '<path class="p-card" d="M70 10h78l22 22v78H70z"/><path class="p-stroke" d="M148 10v22h22"/><rect class="p-soft" x="84" y="42" width="72" height="18" rx="6"/><text x="92" y="55">reading</text><rect class="p-soft" x="84" y="64" width="72" height="18" rx="6"/><text x="92" y="77">/summary</text><rect class="p-soft" x="84" y="86" width="72" height="18" rx="6"/><text x="92" y="99">every day</text>',
  pages: '<rect class="p-card" x="40" y="8" width="160" height="104" rx="14"/><text class="strong" x="56" y="32">steed:reading</text><rect class="p-soft" x="56" y="46" width="12" height="12" rx="3"/><rect class="p-line" x="76" y="48" width="96" height="8" rx="4"/><rect class="p-soft" x="56" y="66" width="12" height="12" rx="3"/><rect class="p-line" x="76" y="68" width="76" height="8" rx="4"/><rect class="p-accent" x="56" y="86" width="12" height="12" rx="3"/><rect class="p-line" x="76" y="88" width="88" height="8" rx="4"/>',
  panels: '<rect class="p-card" x="12" y="10" width="140" height="100" rx="14"/><rect class="p-line" x="26" y="28" width="96" height="8" rx="4"/><rect class="p-line" x="26" y="44" width="110" height="8" rx="4"/><rect class="p-line" x="26" y="60" width="84" height="8" rx="4"/><rect class="p-agent" x="160" y="10" width="68" height="46" rx="12"/><circle class="p-accent" cx="178" cy="33" r="8"/><text class="strong" x="192" y="38">18°</text><rect class="p-agent" x="160" y="62" width="68" height="48" rx="12"/><rect class="p-soft" x="168" y="72" width="52" height="10" rx="5"/><rect class="p-soft" x="168" y="88" width="38" height="10" rx="5"/>',
};
function build(node) {
  const entry = {kind: node.kind}, el = tag => document.createElement(tag);
  let element;
  if (node.kind === 'label') element = el('p');
  else if (node.kind === 'image') element = el('img');
  else if (node.kind === 'picture') element = el('figure');
  else if (node.kind === 'group') element = el('section');
  else if (node.kind === 'button') {
    element = el('button'); element.onclick = () => command('click', node.id);
  } else if (node.kind === 'input' || node.kind === 'text' || node.kind === 'number') {
    element = el(node.kind === 'text' ? 'textarea' : 'input');
    if (node.kind !== 'text') element.type = node.kind === 'number' ? 'number' : node.secret ? 'password' : 'text';
    element.oninput = () => command(node.kind === 'number' ? 'number' : 'edit', node.id, node.kind === 'number' ? Number(element.value) : element.value);
    if (node.kind === 'input') element.onkeydown = event => { if (event.key === 'Enter') { event.preventDefault(); command('enter', node.id); } };
  } else if (node.kind === 'combo') {
    element = el(node.editable ? 'input' : 'select');
    element[node.editable ? 'oninput' : 'onchange'] = () => command(node.editable ? 'edit' : 'choose', node.id, node.editable ? element.value : Number(element.value));
    if (node.editable) {
      element.type = 'text'; element.placeholder = node.placeholder || ''; entry.list = el('datalist'); entry.list.id = 'options-' + node.id; element.setAttribute('list', entry.list.id);
      // Enter in a typed choice (a bookmark's folder) saves, as in a text field.
      element.onkeydown = event => { if (event.key === 'Enter') { event.preventDefault(); command('enter', node.id); } };
    }
  } else if (node.kind === 'tabs') {
    element = el('section'); entry.nav = el('nav'); entry.body = el('div'); element.append(entry.nav, entry.body);
  } else if (node.kind === 'table') element = el('div');
  else element = el('div');
  element.dataset.control = node.id; entry.element = element;
  return entry;
}
// How a button reads: destructive ones warn, Close/Cancel stay quiet (and
// Close is hidden on full pages, whose header closes the tab).
function tone(text) {
  const label = String(text || '').replace(/[.…]+$/, '').trim();
  if (/^close$/i.test(label)) return 'close';
  if (/^(cancel|later|not now|decline|skip)$/i.test(label)) return 'quiet';
  if (/^(delete|remove|clear|revoke|deny|forget|reset|disconnect|ungroup|cancel (task|selected))/i.test(label)) return 'danger';
  return '';
}
function update(entry, node) {
  const element = entry.element;
  element.dataset.footer = !!node.footer;
  // (Keeping the mark controls.js puts on a select it shows as its own.)
  const enhanced = element.classList.contains('steed-enhanced');
  element.className = 'control ' + (node.kind === 'group' ? 'form-group' : node.kind === 'label' ? 'form-label' : node.kind === 'table' ? 'table-wrap' : node.kind);
  if (enhanced) element.classList.add('steed-enhanced');
  if (node.kind === 'table') { element.classList.toggle('empty', !node.count); element.classList.toggle('drop-zone', !!node.drop_files); }
  element.disabled = !node.enabled;
  // What a field is called (its form row's label, or its Qt accessible
  // name): its name for a screen reader, a choice's radio group's too.
  if (['input', 'text', 'number', 'combo'].includes(node.kind)) {
    if (node.name) element.setAttribute('aria-label', node.name); else element.removeAttribute('aria-label');
  }
  if (node.role) element.dataset.role = node.role; else delete element.dataset.role;
  if (node.kind === 'picture') {
    if (element.dataset.picture !== node.name || element.dataset.caption !== node.text) {
      element.dataset.picture = node.name; element.dataset.caption = node.text;
      const art = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      art.setAttribute('viewBox', '0 0 240 120'); art.setAttribute('aria-hidden', 'true');
      art.innerHTML = PICTURES[node.name] || '';
      const caption = document.createElement('figcaption'); caption.textContent = node.text;
      element.replaceChildren(art, caption);
    }
  } else if (node.kind === 'image') {
    if (element.src !== node.value) element.src = node.value;
    element.alt = node.text;
    // An icon at its own size (drawn larger, so it stays crisp).
    element.classList.toggle('icon', !!node.size);
    element.style.width = element.style.height = node.size ? node.size + 'px' : '';
  } else if (node.kind === 'label' || node.kind === 'button') {
    // Checkable buttons are drawn as switches (dialog.css), not "✓ text".
    element.textContent = node.text;
    if (node.kind === 'button' && node.detail) {
      const title = document.createElement('strong'), detail = document.createElement('small');
      title.textContent = node.text; detail.textContent = node.detail;
      element.replaceChildren(title, detail);
    }
    if (node.status) { element.setAttribute('role', 'status'); element.setAttribute('aria-live', 'polite'); }
    // A checkable button that opens something ("…") is a button, not a
    // switch; a check box is a switch whatever its words end with ("Site
    // permissions: … per-site zoom, JavaScript…": power, round 18).
    if (node.checkable && (node.box || !node.text.endsWith('…'))) { element.setAttribute('aria-pressed', node.checked); element.classList.add('toggle'); }
    else element.removeAttribute('aria-pressed');
    if (node.kind === 'button') { element.dataset.tone = node.tone === 'neutral' ? '' : node.tone || tone(node.text); element.dataset.primary = !!node.primary; element.dataset.default = !!node.default; element.dataset.keep = !!node.keep; }
  } else if (['input','text','number'].includes(node.kind)) {
    if (document.activeElement !== element && element.value !== String(node.value)) element.value = node.value;
    element.readOnly = !!node.readonly; element.placeholder = node.secret && node.has_value ? steedT('Stored value unchanged; type to replace') : node.placeholder || '';
    if (node.maximum !== undefined) { if (node.kind === 'number') { element.min = node.minimum; element.max = node.maximum; element.step = node.step; } else element.maxLength = node.maximum; }
  } else if (node.kind === 'combo') {
    const key = JSON.stringify([node.options, node.unavailable, node.option_tips]);
    if (entry.options !== key) {
      const target = entry.list || element; target.replaceChildren();
      node.options.forEach((text, index) => {
        const option = document.createElement('option'); option.value = node.editable ? text : index; option.textContent = text;
        // A choice that can't be made here is greyed out, and says why.
        option.disabled = (node.unavailable || []).includes(index);
        if (node.option_tips?.[index]) option.title = node.option_tips[index];
        target.append(option);
      });
      entry.options = key;
    }
    if (document.activeElement !== element) element.value = node.editable ? node.value : node.selected;
    if (entry.list && entry.list.parentElement !== document.body) document.body.append(entry.list);
  } else if (node.kind === 'group') {
    if (!entry.body) { entry.heading = document.createElement('h2'); entry.body = document.createElement('div'); element.append(entry.heading, entry.body); }
    entry.heading.textContent = node.title || ''; entry.heading.hidden = !node.title;
    children(entry.body, node.children || []);
  }
  else if (node.kind === 'tabs') {
    const key = JSON.stringify([node.labels, node.selected, node.tab_enabled, node.tab_visible]);
    // Hidden sections (nothing in them yet) are left out, keyboard included.
    const shown = index => node.tab_enabled[index] && (!node.tab_visible || node.tab_visible[index]);
    if (entry.tabs !== key) {
      const restoreFocus = entry.nav.contains(document.activeElement);
      entry.nav.replaceChildren();
      entry.nav.setAttribute('role', 'tablist');
      // Named for a screen reader: by its group's title, else the page's.
      if (node.title) entry.nav.setAttribute('aria-label', node.title);
      else entry.nav.setAttribute('aria-labelledby', 'title');
      node.labels.forEach((name, index) => {
        const button = document.createElement('button'); button.textContent = name;
        button.disabled = !node.tab_enabled[index]; button.setAttribute('role', 'tab');
        button.hidden = !!node.tab_visible && !node.tab_visible[index];
        button.id = 'tab-' + node.id + '-' + index;
        button.tabIndex = index === node.selected ? 0 : -1;
        button.setAttribute('aria-controls', 'panel-' + node.id);
        button.setAttribute('aria-selected', index === node.selected);
        button.onclick = () => command('choose', node.id, index);
        button.onkeydown = event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
          event.preventDefault();
          const enabled = node.labels.map((_, i) => i).filter(shown);
          const target = event.key === 'Home' ? enabled[0] : event.key === 'End' ? enabled[enabled.length - 1] : enabled[(enabled.indexOf(index) + (event.key === 'ArrowRight' ? 1 : enabled.length - 1)) % enabled.length];
          if (target !== undefined) command('choose', node.id, target);
        };
        entry.nav.append(button);
      });
      entry.body.id = 'panel-' + node.id; entry.body.setAttribute('role', 'tabpanel');
      entry.body.setAttribute('aria-labelledby', 'tab-' + node.id + '-' + node.selected);
      if (restoreFocus) entry.nav.children[node.selected]?.focus();
      entry.tabs = key;
    }
    children(entry.body, node.children || []);
  } else if (node.kind === 'table') {
    const key = JSON.stringify(node);
    if (entry.rows === key) return;
    const focusedRow = document.activeElement?.closest('[data-row]')?.dataset.row;
    const restoreFocus = element.contains(document.activeElement);
    entry.rows = key; element.replaceChildren();
    const table = document.createElement('table'), head = document.createElement('thead'), body = document.createElement('tbody'), header = document.createElement('tr');
    node.headers.forEach(text => { const th = document.createElement('th'); th.textContent = text; header.append(th); });
    // What each row offers as it is pointed at: a column of its own, unnamed.
    if (node.row_actions?.length) header.append(document.createElement('th'));
    head.append(header); table.append(head, body);
    // A list drawn its own way (History's timeline: no column headings).
    if (node.variant) table.dataset.variant = node.variant;
    // A grid (a treegrid where folders open): only there do screen readers
    // say which rows are chosen, which a plain table's rows never announce.
    const tree = node.rows.some(item => item.expandable || item.depth > 0);
    table.setAttribute('role', tree ? 'treegrid' : 'grid');
    if (node.name) table.setAttribute('aria-label', node.name);
    else if (document.getElementById('title')) table.setAttribute('aria-labelledby', 'title');
    if (node.multiple) table.setAttribute('aria-multiselectable', 'true');
    head.hidden = node.variant === 'timeline';
    // Rows that can be chosen (not the headings between them: History's days).
    const choosable = node.rows.filter(item => !item.heading);
    const rowOf = (tr, step) => { let next = step > 0 ? tr.nextElementSibling : tr.previousElementSibling; while (next && next.classList.contains('row-heading')) next = step > 0 ? next.nextElementSibling : next.previousElementSibling; return next; };
    node.rows.forEach(row => {
      if (row.heading) {
        // A heading over the rows under it (Today, Yesterday, a date).
        const tr = document.createElement('tr'); tr.className = 'row-heading';
        const th = document.createElement('th'); th.scope = 'colgroup'; th.colSpan = Math.max(1, (node.headers.length || row.cells.length) + (node.row_actions?.length ? 1 : 0));
        th.textContent = row.cells[0] || ''; tr.append(th); body.append(tr); return;
      }
      const tr = document.createElement('tr'); tr.dataset.row = row.id; tr.tabIndex = row.selected || (!node.rows.some(item => item.selected) && row === choosable[0]) ? 0 : -1; tr.setAttribute('aria-selected', row.selected);
      // A folder says how deep it is and whether it is open.
      if (tree) { tr.setAttribute('aria-level', (row.depth || 0) + 1); if (row.expandable) tr.setAttribute('aria-expanded', row.expanded); }
      const send = (action, value, additive = false, extra = {}) => command(action, node.id, value, {item: row.id, additive, ...extra});
      // Rows that open somewhere (bookmarks), as in Chrome: a middle-click or
      // Ctrl+click opens one in a new tab behind (Shift: in front), Shift
      // with Enter or a double-click in a new window.
      const opens = !!node.opens, how = event => event.shiftKey ? 'tab' : 'background';
      tr.onclick = event => {
        if (opens && (event.ctrlKey || event.metaKey)) { if (event.detail <= 1) send('open', how(event)); return; }
        send('select', null, event.ctrlKey || event.metaKey);
      };
      tr.ondblclick = event => {
        if (opens && (event.ctrlKey || event.metaKey)) return;
        if (opens && event.shiftKey) send('open', 'window'); else send('activate');
      };
      // A row that drags (a bookmark) onto a row of a list that takes it (a
      // folder in the bookmark manager).
      if (node.drags) {
        tr.draggable = true;
        tr.ondragstart = event => { event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData(ROW_TYPE, row.id); tr.classList.add('dragging'); };
        tr.ondragend = () => tr.classList.remove('dragging');
      }
      if (node.drops) {
        const carried = event => event.dataTransfer?.types.includes(ROW_TYPE);
        tr.ondragover = event => { if (!carried(event)) return; event.preventDefault(); event.dataTransfer.dropEffect = 'move'; tr.classList.add('drop-into'); };
        tr.ondragleave = () => tr.classList.remove('drop-into');
        tr.ondrop = event => {
          tr.classList.remove('drop-into');
          const source = carried(event) ? event.dataTransfer.getData(ROW_TYPE) : '';
          if (!/^[0-9a-f]{24}$/.test(source)) return;
          event.preventDefault(); send('drop', null, false, {source});
        };
      }
      if (opens) {
        tr.onmousedown = event => { if (event.button === 1) event.preventDefault(); };
        tr.onauxclick = event => { if (event.button === 1) { event.preventDefault(); send('open', how(event)); } };
      }
      // Right-click: the row's menu (Open, Copy, Remove…) where the list has one.
      // It opens where the click was (a key opens it at the row).
      tr.oncontextmenu = event => {
        event.preventDefault();
        const box = tr.getBoundingClientRect(), mouse = event.button === 2;
        send('menu', null, false, {x: Math.round(mouse ? event.clientX : box.left + 12), y: Math.round(mouse ? event.clientY : box.bottom)});
      };
      tr.onkeydown = event => {
        if (event.key === 'Enter') {
          event.preventDefault();
          if (opens && event.shiftKey) send('open', 'window');
          else if (opens && (event.ctrlKey || event.metaKey)) send('open', 'background');
          else send('activate');
        }
        else if (event.key === ' ') { event.preventDefault(); send('select'); }
        else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault(); const next = rowOf(tr, event.key === 'ArrowDown' ? 1 : -1);
          if (next) { next.tabIndex = 0; next.focus(); command('select', node.id, null, {item: next.dataset.row}); }
        }
      };
      row.cells.forEach((text, index) => {
        const td = document.createElement('td');
        // The row's icon (a file's kind, a page's site), where the list has them.
        if (index === (node.icon_column || 0) && row.icon && node.icons?.[row.icon]) { const icon = document.createElement('img'); icon.className = 'row-icon'; icon.alt = ''; icon.src = node.icons[row.icon]; td.append(icon); }
        if (index === 0) {
          // A folder inside a folder sits under it.
          if (row.depth > 0) td.style.paddingInlineStart = (12 + 18 * Math.min(row.depth, 12)) + 'px';
          // Named by the row, for a screen reader: "Skill: Summarize this
          // page", not a bare "checkbox".
          const named = row.cells.find(cell => String(cell || '').trim()) || steedT('this row');
          if (row.checkable) { const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.checked = row.checked; checkbox.setAttribute('aria-label', named); checkbox.onclick = event => { event.stopPropagation(); send('check', checkbox.checked); }; td.append(checkbox); }
          // A disclosure chevron, turned down while open (a "−" box read as
          // a control of its own: design review).
          if (row.expandable) {
            const button = document.createElement('button'); button.type = 'button'; button.className = 'row-disclosure';
            button.setAttribute('aria-expanded', row.expanded); button.setAttribute('aria-label', row.expanded ? steedT('Close folder') : steedT('Open folder'));
            button.innerHTML = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4.5 2.5 8 6l-3.5 3.5"/></svg>';
            button.onclick = event => { event.stopPropagation(); send('expand'); }; td.append(button);
          } else if (node.rows.some(item => item.expandable)) td.classList.add('leaf');
          if (node.reorder) for (const [label, direction, way] of [['↑', -1, 'up'], ['↓', 1, 'down']]) { const button = document.createElement('button'); button.className = 'row-button'; button.textContent = label; button.setAttribute('aria-label', way === 'up' ? steedT('Move {name} up', {name: named}) : steedT('Move {name} down', {name: named})); button.title = way === 'up' ? steedT('Move up') : steedT('Move down'); button.onclick = event => { event.stopPropagation(); send('move', direction); }; td.append(button); }
        }
        // A list's row of two lines (a bookmark's name, then its address):
        // the second smaller and quieter, under the first, past the icon.
        const lines = !node.headers.length ? text.split('\n') : [text];
        if (lines.length > 1) {
          const title = document.createElement('span'); title.className = 'row-title'; title.textContent = lines[0];
          const sub = document.createElement('span'); sub.className = 'row-sub'; sub.textContent = lines.slice(1).join('\n');
          td.append(title, sub);
        } else td.append(document.createTextNode(text));
        // Its whole text, where the cell shows only part (on hover).
        if (row.tips?.[index]) td.title = row.tips[index];
        // Only genuinely long values (addresses, paths) may break mid-word.
        if (/\S{28,}/.test(text)) td.classList.add('long');
        tr.append(td);
      });
      if (node.row_actions?.length) {
        // Shown as the row is pointed at or has the keyboard: nothing
        // appears or moves when a row is chosen (design review: History).
        const cell = document.createElement('td'); cell.className = 'row-actions';
        node.row_actions.forEach((label, index) => {
          const button = document.createElement('button'); button.type = 'button'; button.tabIndex = -1;
          button.textContent = label; button.dataset.tone = tone(label);
          button.onclick = event => { event.stopPropagation(); send('row_action', index); };
          button.ondblclick = event => event.stopPropagation();
          cell.append(button);
        });
        tr.append(cell);
      }
      body.append(tr);
    });
    const paging = document.createElement('div'); paging.className = 'table-paging';
    const count = document.createElement('span'); count.className = 'row-count'; count.textContent = node.count ? steedT('Showing {first}–{last} of {count}', {first: steedT.number(node.offset + 1), last: steedT.number(node.offset + node.rows.length), count: steedT.number(node.count)}) : (node.empty || steedT('Nothing here yet'));
    paging.append(count);
    // One page of rows needs no count under it; empty lists still say so.
    paging.hidden = node.count > 0 && node.count <= 500;
    if (node.count > 500) for (const [label, direction] of [['Previous', -1], ['Next', 1]]) {
      const button = document.createElement('button'); button.textContent = label;
      button.disabled = direction < 0 ? !node.offset : node.offset + node.rows.length >= node.count;
      button.onclick = () => command('page', node.id, direction); paging.append(button);
    }
    element.append(table, paging);
    // Nothing in it yet: what goes here, with a glyph, and its main action.
    if (!node.count && (node.empty_title || node.empty_action)) {
      paging.hidden = true;
      const empty = document.createElement('div'); empty.className = 'empty-state';
      const glyph = document.createElement('div'); glyph.className = 'empty-glyph'; glyph.setAttribute('aria-hidden', 'true');
      glyph.innerHTML = '<svg viewBox="0 0 24 24">' + (EMPTY_GLYPHS[node.empty_icon] || EMPTY_GLYPHS.list) + '</svg>';
      empty.append(glyph);
      if (node.empty_title) { const title = document.createElement('p'); title.className = 'empty-title'; title.textContent = node.empty_title; empty.append(title); }
      if (node.empty) { const line = document.createElement('p'); line.className = 'empty-text'; line.textContent = node.empty; empty.append(line); }
      if (node.empty_action) {
        const button = document.createElement('button'); button.type = 'button'; button.className = 'empty-action';
        button.textContent = node.empty_action; button.onclick = () => command('empty_action', node.id);
        empty.append(button);
      }
      element.append(empty);
    }
    if (restoreFocus) [...body.children].find(row => row.dataset.row === focusedRow)?.focus();
    // How many rows are chosen, said aloud as it changes where several can be.
    const picked = choosable.filter(item => item.selected).length;
    if (node.multiple && !document.getElementById('steed-announce')) announce('');
    if (node.multiple && entry.picked !== undefined && picked !== entry.picked && (picked > 1 || entry.picked > 1)) {
      announce(steedT.n('{n} selected', '{n} selected', picked));
    }
    entry.picked = picked;
  }
}
// Said to a screen reader without moving the keyboard (a polite status,
// kept for the page's life so each change is heard).
function announce(text) {
  let region = document.getElementById('steed-announce');
  if (!region) {
    region = document.createElement('p'); region.id = 'steed-announce'; region.className = 'sr-only';
    region.setAttribute('role', 'status'); region.setAttribute('aria-live', 'polite');
    document.body.append(region);
  }
  region.textContent = text;
}
// One main action per row of buttons: the one marked primary, else, beside a
// Cancel (or Later), the first button that neither warns nor stays quiet.
function emphasize() {
  const rows = new Set([...document.querySelectorAll('#controls button.control:not(.toggle)')].map(button => button.parentElement));
  for (const row of rows) {
    const buttons = [...row.children].filter(child => child.matches('button.control:not(.toggle)'));
    const marked = buttons.find(button => button.dataset.primary === 'true');
    const quiet = buttons.some(button => ['quiet', 'close'].includes(button.dataset.tone));
    const main = marked || (quiet && buttons.length > 1 ? buttons.find(button => !button.dataset.tone) : null);
    for (const button of buttons) button.classList.toggle('primary', button === main);
  }
}
window.steedUI = {render(next) {
  if (context !== next.context) { context = next.context; sequence = 0; placed = false; nodes.clear(); $('controls').replaceChildren(); }
  state = next; document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  document.body.classList.toggle('workspace-page', !!next.workspace);
  document.body.classList.toggle('compact-page', !!next.compact);
  // Files are being dragged over a page that takes them (File library).
  document.body.classList.toggle('dropping', !!next.dropping);
  // A popover under a toolbar control (the bookmark star): rounded glass.
  document.body.classList.toggle('popover-page', !!next.popover);
  document.documentElement.classList.toggle('popover', !!next.popover);
  document.querySelector('.dialog-header').hidden = next.header === false;
  document.body.dataset.page = next.workspace || 'dialog';
  // One page design: Steed's pages are a centred column, without a sidebar;
  // the menus and Settings → Everything lead between them.
  $('workspace-nav').hidden = true;
  $('workspace-picker').hidden = true;
  $('scope').hidden = !next.workspace || (!next.several_profiles && next.profile !== 'search');
  const profileName = next.profile === 'search' ? 'Incognito' : 'Profile: ' + next.profile.charAt(0).toUpperCase() + next.profile.slice(1);
  $('scope').textContent = next.shared ? steedT('All profiles') : profileName;
  $('scope').title = next.shared ? steedT('This page is the same in every profile.')
    : next.profile === 'search' ? steedT('Incognito windows keep nothing once the last one closes.')
    : steedT('This page shows what belongs to this profile. Switch with the profile button in the toolbar.');
  $('title').textContent = next.title; $('error').textContent = next.error; $('error').hidden = !next.error;
  // Shown in the Settings tab: Open in new tab moves it to a tab of its own.
  $('new-tab').hidden = !next.new_tab;
  // A page in a tab closes with its tab's own ×: no second one inside it
  // (design review). Escape still leaves a page shown in place.
  $('close').hidden = !!next.workspace;
  seen = new Set(); children($('controls'), next.children);
  emphasize();
  // A dialog's first text field has the keyboard, its text selected, as in
  // a native dialog: typing a tab group's name right away goes into it.
  // Without one, its default button has it, so Enter presses that (Cancel
  // in YOLO's confirmation, Deny in an agent's question).
  if (!placed && !next.workspace) {
    const field = $('controls').querySelector('input[type=text]:not(:disabled):not([readonly]), input[type=password]:not(:disabled):not([readonly]), textarea:not(:disabled):not([readonly])')
      || $('controls').querySelector('button.control[data-default="true"]:not(:disabled)');
    // A default button takes the keyboard without a focus ring (a ring on
    // Deny beside a filled Allow read as two main buttons) until Tab moves.
    if (field && (!document.activeElement || document.activeElement === document.body)) {
      if (field.matches('button')) {
        field.dataset.resting = 'true';
        const wake = event => { if (event.type === 'blur' || event.key === 'Tab') { delete field.dataset.resting; document.removeEventListener('keydown', wake, true); field.removeEventListener('blur', wake); } };
        document.addEventListener('keydown', wake, true); field.addEventListener('blur', wake);
      }
      field.focus(); field.select?.();
    }
    placed = !!field;
  }
  for (const [id, entry] of nodes) if (!seen.has(id)) { entry.list?.remove(); nodes.delete(id); }
  // A dialog is as tall as what it holds (Steed keeps it within the screen):
  // the whole page, its header, padding and the last row's margin included,
  // so its buttons never sit below a fold you have to scroll to (the 1px
  // frame around the page is the 2 added). A popover (the bookmark star's)
  // too: at a fixed height its Remove and Done were cut off at its foot.
  if (!next.workspace && (!next.compact || next.popover) && next.header !== false) requestAnimationFrame(() => {
    const height = Math.ceil(document.querySelector('.dialog-main').getBoundingClientRect().height) + 2;
    if (Math.abs(height - (window.steedFitted || 0)) > 1) { window.steedFitted = height; command('fit', null, height); }
  });
  return true;
}, focus() {
  // The field the page opens on, such as History's search box.
  const field = state?.focus && nodes.get(state.focus)?.element;
  if (field) { field.focus(); field.select?.(); }
}};
$('close').onclick = () => command('close');
$('new-tab').onclick = () => command('new_tab');
$('workspace-picker').onchange = event => command('workspace', null, event.target.value);
document.addEventListener('keydown', event => { if (event.key === 'Escape') command('close'); });
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
