let bridge = null, state = null, context = null, sequence = 0, key = null, hover = null;
function command(action, id, button, extra = {}) {
  if (!bridge || !state) return;
  const rect = button?.getBoundingClientRect();
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, id, x: rect ? Math.min(innerWidth, rect.right) : 0, y: rect ? rect.top : 0, ...extra}));
}
// A label cut short ("Clear Browsing Dat…"): the panel asks to be as wide as
// its longest label and shortcut (Steed keeps it within a limit).
// (Measured to the fraction of a pixel: half a pixel short already cuts.)
function fitLabels() {
  const text = document.createRange();
  // Measured in the page's own pixels while the menu still grows in (its
  // scale would make every label look shorter).
  const scale = document.body.getBoundingClientRect().width / (document.body.offsetWidth || 1) || 1;
  const extra = Math.max(0, ...[...document.querySelectorAll('nav .label')].map(label => {
    text.selectNodeContents(label);
    return (text.getBoundingClientRect().width - label.getBoundingClientRect().width) / scale;
  }));
  if (extra > 0.01) command('fit', null, null, {width: Math.ceil(innerWidth + extra + 2)});
}
// Line icons (24px grid, drawn in the row's ink) for the items people look for.
const ICONS = {
  plus: 'M12 5v14M5 12h14',
  // An empty ring: "none" among colour dots (No container, Automatic).
  ring: 'M12 18.5a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13z',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  keyboard: 'M3 7h18v10H3zM7 10h.01M11 10h.01M15 10h.01M8 14h8',
  speaker: 'M4 9h4l5-4v14l-5-4H4zM16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12',
  print: 'M7 9V4h10v5M7 17H5v-6h14v6h-2M7 14h10v6H7z',
  window: 'M4 5h16v14H4zM4 9h16',
  expand: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5',
  undo: 'M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3',
  close: 'M6 6l12 12M18 6 6 18',
  back: 'M15 18l-6-6 6-6',
  forward: 'M9 18l6-6-6-6',
  reload: 'M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5',
  home: 'M4 11l8-7 8 7M6 9.5V20h12V9.5',
  layers: 'M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5',
  clock: 'M12 7v5l3 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z',
  star: 'M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z',
  bookmarks: 'M7 3h10v18l-5-4-5 4z',
  spark: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  columns: 'M4 4h7v16H4zM13 4h7v16h-7z',
  gear: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12a7 7 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-2-1.2L14 3h-4l-.5 2.6a7 7 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6a7 7 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 2 1.2L10 21h4l.5-2.6a7 7 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2z',
  brush: 'M14 4l6 6-8.5 8.5a3 3 0 0 1-4.2 0l-1.8-1.8a3 3 0 0 1 0-4.2zM4 20l3-3',
  layout: 'M4 4h16v16H4zM4 9h16M10 9v11',
  key: 'M14.5 9.5a4.5 4.5 0 1 1-1.3-3.2M13 11l8 8M18 16l2-2M16 14l2-2',
  download: 'M12 4v11M7 10l5 5 5-5M5 20h14',
  mic: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM6 11a6 6 0 0 0 12 0M12 17v4',
  puzzle: 'M9 4h4v3a1.5 1.5 0 0 0 3 0V4h4v6h-3a1.5 1.5 0 0 0 0 3h3v7h-6v-3a1.5 1.5 0 0 0-3 0v3H4v-6h3a1.5 1.5 0 0 0 0-3H4V4z',
  import: 'M12 3v12M7 10l5 5 5-5M4 15v5h16v-5',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  lock: 'M6 11h12v10H6zM8.5 11V7.5a3.5 3.5 0 0 1 7 0V11',
  unlocked: 'M6 11h12v10H6zM8.5 11V7.5a3.5 3.5 0 0 1 6.8-1.2',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13',
  exit: 'M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM16 16l4.5 4.5',
  command: 'M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3z',
  'zoom-in': 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM16 16l4.5 4.5M8 11h6M11 8v6',
  'zoom-out': 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM16 16l4.5 4.5M8 11h6',
  book: 'M4 5a2 2 0 0 1 2-2h13v15H6a2 2 0 0 0-2 2zM4 19a2 2 0 0 0 2 2h13',
  translate: 'M4 5h9M8.5 3v2M6 5c.5 3 3 6 6 7M11 5c-.5 3-3 6-6.5 7M13 20l4-9 4 9M14.5 17h5',
  camera: 'M4 8h3l2-3h6l2 3h3v11H4zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z',
  save: 'M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6',
  code: 'M9 7l-5 5 5 5M15 7l5 5-5 5',
  chat: 'M5 5h14v10H10l-5 4z',
  eye: 'M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 21a7.5 7.5 0 0 1 15 0',
  users: 'M9 12a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM3 20a6 6 0 0 1 12 0M16 5.2a3.5 3.5 0 0 1 0 6.6M17.5 14.5A6 6 0 0 1 21 20',
  cookie: 'M20.5 12.5A8.5 8.5 0 1 1 11.5 3.5a3 3 0 0 0 4 4 3 3 0 0 0 5 5zM9 10h.01M14 15h.01M9 15h.01',
  incognito: 'M3 11h18M6 11l2-6h8l2 6M7.5 18.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM16.5 18.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM10 16h4',
  private: 'M13 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM4 19c.6-3 2.9-4.8 6-4.8 1.1 0 2.1.2 3 .7M14 15h7v5h-7zM15.5 15v-1.5a2 2 0 0 1 4 0V15',
  wrench: 'M14.5 6.5a4 4 0 0 0 5 5L12 19a2.1 2.1 0 0 1-3-3l7.5-7.5a4 4 0 0 0-2-2zM14.5 6.5l3-3',
  tab: 'M3 6h18v13H3zM3 10h18M8 6v4',
  panel: 'M4 5h16v14H4zM15 5v14',
  chevron: 'M9 6l6 6-6 6',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  folder: 'M3 6.5h6l2 2h10V19H3z',
  pause: 'M8 5v14M16 5v14',
  play: 'M7 5l12 7-12 7z',
};
const ALONG = new Set(['back', 'forward', 'chevron']);
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.classList.add('icon');
  // Arrows along the line face the other way right to left (menu.css).
  if (ALONG.has(name)) svg.classList.add('along');
  if (ICONS[name]) { const path = document.createElementNS('http://www.w3.org/2000/svg', 'path'); path.setAttribute('d', ICONS[name]); svg.append(path); }
  return svg;
}
window.steedUI = {render(next) {
  // Shown from here on, all of it in the frame this call draws (menu.css).
  document.documentElement.classList.add('drawn');
  if (context !== next.context) { context = next.context; sequence = 0; key = null; clearTimeout(hover); }
  state = next; document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  document.documentElement.classList.toggle('glass', !!next.glass);
  document.documentElement.classList.toggle('motion', !!next.motion);
  // It grows from where it was opened (its button, the pointer, its row).
  const [x, y] = next.origin || [0, 0];
  document.documentElement.style.setProperty('--origin', x + 'px ' + y + 'px');
  // The browser's toolbar colours (checked: six-digit hex only).
  const css = {menu: '--surface', field: '--field', ink: '--ink', muted: '--muted', border: '--border', hover: '--soft', accent: '--accent'};
  for (const [key, name] of Object.entries(css)) {
    const value = next.colors?.[key];
    if (typeof value === 'string' && /^#[0-9a-fA-F]{6}$/.test(value)) document.documentElement.style.setProperty(name, value);
    else document.documentElement.style.removeProperty(name);
  }
  document.getElementById('title').textContent = next.title;
  // Right-click menus show only their items: no title bar or settings footer.
  document.body.classList.toggle('context-menu', !!next.context_menu && !next.back && !next.titled);
  // The ☰ menu itself: all rows, no title (Settings is one of them).
  document.body.classList.toggle('bare', !!next.bare);
  document.querySelector('footer').hidden = !!next.context_menu || !!next.plain;
  document.getElementById('back').hidden = !next.back;
  // Measured once laid out, at every update (the first can come before
  // the panel has its size).
  requestAnimationFrame(fitLabels);
  const signature = JSON.stringify(next.rows); if (key === signature) return true; key = signature;
  const items = document.getElementById('items'); items.replaceChildren();
  items.classList.toggle('marks', next.rows.some(row => row.checkable || row.checked));
  // Icons on every row or on none: a panel whose rows don't all have one
  // shows none (half the ☰ rows had icons: design review).
  const named = next.rows.filter(row => !row.separator && !row.header);
  items.classList.toggle('icons', named.length > 0 && named.every(row => row.icon || row.image));
  const span = (cls, text) => { const element = document.createElement('span'); element.className = cls; element.textContent = text; return element; };
  for (const row of next.rows) {
    if (row.separator) { items.append(document.createElement('hr')); continue; }
    if (row.header) {
      // A status line (the site menu's "Connection is secure"): an icon, the
      // words and a detail, at full strength, not a disabled row.
      const block = document.createElement('div'); block.className = 'status-row'; block.setAttribute('role', 'note');
      if (row.tone) block.dataset.tone = row.tone;
      const mark = icon(row.icon); mark.setAttribute('class', 'status-icon');
      const text = document.createElement('div'); text.className = 'text'; text.append(span('label', row.text));
      if (row.detail) text.append(span('detail', row.detail));
      block.append(mark, text);
      if (row.count) block.append(span('count', row.count));
      items.append(block); continue;
    }
    if (row.zoom) {
      // Zoom − 100% + and full screen on one row, as in Chrome: the menu
      // stays open while you zoom.
      const group = document.createElement('div'); group.className = 'zoom-row';
      group.setAttribute('role', 'group'); group.setAttribute('aria-label', row.text);
      const name = document.createElement('span'); name.className = 'label'; name.textContent = row.text;
      group.append(icon(row.icon), name);
      for (const [action, text, tip] of [['zoom-out', '−', steedT('Zoom out')], ['zoom-reset', row.zoom + '%', steedT('Reset zoom')], ['zoom-in', '+', steedT('Zoom in')], ['full-screen', '', steedT('Full screen')]]) {
        const button = document.createElement('button'); button.className = action; button.title = tip;
        button.setAttribute('aria-label', action === 'zoom-reset' ? `${tip} (now ${text})` : tip);
        if (text) button.textContent = text; else button.append(icon('expand'));
        button.onclick = () => command(action, row.id, button);
        group.append(button);
      }
      items.append(group); continue;
    }
    const button = document.createElement('button'); button.disabled = !row.enabled; button.dataset.action = row.id; button.setAttribute('role', 'menuitem');
    // What the item does, when you point at it.
    if (row.tip) button.title = row.tip;
    // An extension's own icon (a small PNG), else Steed's line icon.
    if (row.image && !row.checked) {
      const image = document.createElement('img'); image.className = 'icon image'; image.alt = ''; image.src = row.image;
      button.append(image);
    } else button.append(icon(row.checked ? 'check' : row.icon)); button.classList.toggle('checked', !!row.checked);
    button.append(span('mark', row.checked ? '✓' : ''));
    if (row.detail || typeof row.progress === 'number') {
      // Two lines (a download: its name, then how far it has got), with a
      // thin bar while it runs (-1: its size is unknown).
      button.classList.add('rich');
      const text = document.createElement('span'); text.className = 'text'; text.append(span('label', row.text));
      if (row.detail) text.append(span('detail', row.detail));
      if (typeof row.progress === 'number') {
        const bar = span('progress', ''), fill = span('fill', '');
        if (row.progress < 0) bar.classList.add('unknown'); else fill.style.width = Math.round(Math.min(1, row.progress) * 100) + '%';
        bar.append(fill); text.append(bar);
      }
      button.append(text);
    } else button.append(span('label', row.text));
    button.append(span('shortcut', row.shortcut));
    // A sub-menu's chevron: a 12 px line icon, not a "›" character.
    if (row.submenu) { const chevron = icon('chevron'); chevron.setAttribute('class', 'arrow'); button.append(chevron); }
    button.onclick = () => { clearTimeout(hover); command('activate', row.id, button); };
    // Only sub-menus open on hover; anything else waits for a click.
    if (row.submenu) button.onpointerenter = () => { clearTimeout(hover); hover = setTimeout(() => command("hover", row.id, button), 300); };
    button.onpointerleave = () => clearTimeout(hover);
    if (row.buttons?.length) {
      // Its own small buttons at the end (Show in folder, Cancel).
      const wrap = document.createElement('div'); wrap.className = 'row-with-buttons';
      wrap.append(button);
      row.buttons.forEach(([name, tip], index) => {
        const extra = document.createElement('button'); extra.className = 'row-button'; extra.title = tip;
        extra.setAttribute('aria-label', tip + ': ' + row.text); extra.disabled = !row.enabled; extra.append(icon(name));
        extra.onclick = () => command('row-button', row.id, extra, {index});
        wrap.append(extra);
      });
      items.append(wrap); continue;
    }
    items.append(button);
  }
  // Opened from the keyboard (→ or Enter on its row): its first row has it.
  if (next.focus_first && !document.activeElement?.closest('nav')) rows()[0]?.focus();
  return true;
}};
function rows() { return [...document.querySelectorAll('nav button:not(:disabled)')]; }
document.getElementById('back').onclick = () => command('back');
// Once it has grown in, its labels are measured again at full size.
document.body.addEventListener('animationend', () => fitLabels());
// The keyboard, as in other menus: Escape closes this panel (a sub-menu
// first, then the menu it came from), ↑ ↓ Home End move, → or Enter opens a
// sub-menu, ← goes back to the menu it came from, Enter chooses, and a letter
// goes to the next row starting with it. Right to left, ← opens and → goes
// back (the sub-menu opens on the left).
document.addEventListener('keydown', event => {
  const rtl = document.documentElement.dir === 'rtl';
  const inward = rtl ? 'ArrowLeft' : 'ArrowRight', outward = rtl ? 'ArrowRight' : 'ArrowLeft';
  const buttons = rows(), index = buttons.indexOf(document.activeElement), focused = buttons[index];
  const row = focused && state?.rows.find(item => item.id === focused.dataset.action);
  if (event.key === 'Escape') { event.preventDefault(); command('close'); }
  else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const next = index < 0 ? (step > 0 ? 0 : buttons.length - 1) : (index + step + buttons.length) % buttons.length;
    buttons[next]?.focus();
  }
  else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); (event.key === 'Home' ? buttons[0] : buttons.at(-1))?.focus(); }
  else if ((event.key === inward || event.key === 'Enter' || event.key === ' ') && row?.submenu) { event.preventDefault(); clearTimeout(hover); command('open', row.id, focused); }
  else if (event.key === outward) { event.preventDefault(); command('left'); }
  else if (event.key.length === 1 && /\S/.test(event.key) && !event.ctrlKey && !event.altKey && !event.metaKey) {
    const letter = event.key.toLowerCase();
    const label = button => (button.querySelector('.label')?.textContent || '').trim().toLowerCase();
    const after = [...buttons.slice(index + 1), ...buttons.slice(0, index + 1)];
    const match = after.find(button => label(button).startsWith(letter));
    if (match) { event.preventDefault(); match.focus(); }
  }
});
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });

document.getElementById("open-settings").onclick = () => command("settings");
