// Steed's accessibility audit: what a screen reader user or someone on the
// keyboard alone would miss on one of Steed's pages. Returns {issues, info};
// each issue is {kind, what, where}. Used by tests/window/test_accessibility.py.
(() => {
  const issues = [];
  const info = {};
  const NAMED = new Set(['button', 'link', 'checkbox', 'radio', 'switch', 'tab',
    'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option', 'combobox',
    'listbox', 'slider', 'spinbutton', 'textbox', 'searchbox', 'treeitem',
    'dialog', 'alertdialog', 'img', 'progressbar', 'meter', 'radiogroup',
    'tablist', 'tabpanel', 'menu', 'tree', 'grid', 'treegrid']);
  // Where a screen reader says what is chosen (aria-selected): an option, a
  // tab, a tree's item, a grid's cell, or a row of a grid or treegrid. On a
  // plain table's row it is never read out.
  const SELECTS = new Set(['option', 'tab', 'treeitem', 'gridcell', 'columnheader',
    'rowheader']);
  const TABLE_PARTS = {tr: 'row', td: 'cell', th: 'columnheader'};
  // Roles whose name comes from what they contain.
  const FROM_CONTENT = new Set(['button', 'link', 'checkbox', 'radio', 'switch',
    'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option',
    'treeitem', 'cell', 'gridcell', 'heading', 'tooltip', 'row', 'columnheader',
    'rowheader']);
  // Roles a person operates: each must take the keyboard (or sit in a
  // widget that moves it among them with arrows).
  const OPERABLE = new Set(['button', 'link', 'checkbox', 'radio', 'switch',
    'tab', 'slider', 'spinbutton', 'combobox', 'textbox', 'searchbox',
    'menuitem', 'menuitemcheckbox', 'menuitemradio', 'treeitem', 'option']);
  const TEXT_INPUTS = new Set(['', 'text', 'email', 'url', 'tel', 'password',
    'number', 'search']);

  const hiddenByAria = el => !!el.closest('[aria-hidden="true"]');
  const shown = el => {
    if (!el.isConnected || el.closest('[hidden], [inert]')) return false;
    if (typeof el.checkVisibility === 'function'
        && !el.checkVisibility({checkOpacity: false, checkVisibilityCSS: true})) return false;
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  const role = el => {
    const given = (el.getAttribute('role') || '').trim().split(/\s+/)[0];
    if (given) return given;
    const tag = el.localName;
    if (tag === 'a' || tag === 'area') return el.hasAttribute('href') ? 'link' : '';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return el.multiple || el.size > 1 ? 'listbox' : 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'img') return el.getAttribute('alt') === '' ? 'presentation' : 'img';
    if (tag === 'dialog') return 'dialog';
    if (tag === 'progress') return 'progressbar';
    if (tag === 'meter') return 'meter';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (['button', 'submit', 'reset', 'image'].includes(type)) return 'button';
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'range') return 'slider';
      if (type === 'number') return 'spinbutton';
      if (type === 'search') return 'searchbox';
      if (type === 'hidden' || type === 'file' || type === 'color') return type;
      return 'textbox';
    }
    return '';
  };
  const cssText = (el, which) => {
    const content = getComputedStyle(el, which).content;
    const quoted = content && content.match(/^"(.*)"$/);
    return quoted ? quoted[1] : '';
  };
  // A simplified accessible name computation (accname 1.2).
  const contentOf = (node, seen) => {
    if (node.nodeType === Node.TEXT_NODE) return node.nodeValue;
    if (node.nodeType !== Node.ELEMENT_NODE || seen.has(node)) return '';
    seen.add(node);
    const el = node;
    if (el.getAttribute('aria-hidden') === 'true') return '';
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return '';
    const label = (el.getAttribute('aria-label') || '').trim();
    if (label) return ' ' + label + ' ';
    if (el.localName === 'img') return ' ' + (el.getAttribute('alt') || '') + ' ';
    if (el.localName === 'svg') {
      const title = el.querySelector(':scope > title');
      return title ? ' ' + title.textContent + ' ' : '';
    }
    if (['input', 'select', 'textarea'].includes(el.localName)) return '';
    let text = cssText(el, '::before');
    for (const child of el.childNodes) text += contentOf(child, seen);
    text += cssText(el, '::after');
    return style.display.startsWith('inline') ? text : ' ' + text + ' ';
  };
  const byIds = (el, attribute) => (el.getAttribute(attribute) || '').trim()
    .split(/\s+/).filter(Boolean).map(id => document.getElementById(id));
  const nameOf = el => {
    const labelledBy = byIds(el, 'aria-labelledby').filter(Boolean);
    if (labelledBy.length) {
      const text = labelledBy.map(n => n.getAttribute('aria-label') || n.textContent)
        .join(' ').trim();
      if (text) return text;
    }
    const label = (el.getAttribute('aria-label') || '').trim();
    if (label) return label;
    const kind = role(el);
    if (['input', 'select', 'textarea', 'meter', 'progress'].includes(el.localName)) {
      for (const owner of el.labels || []) {
        const text = contentOf(owner, new Set()).replace(/\s+/g, ' ').trim();
        if (text) return text;
      }
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (['button', 'submit', 'reset'].includes(type)) {
        return el.value || (type === 'reset' ? 'Reset' : 'Submit');
      }
      if (type === 'image' && el.alt) return el.alt;
    }
    if (el.localName === 'img') {
      const alt = el.getAttribute('alt');
      if (alt !== null) return alt.trim();
    }
    if (FROM_CONTENT.has(kind) || el.localName === 'summary') {
      const text = contentOf(el, new Set()).replace(/\s+/g, ' ').trim();
      if (text) return text;
    }
    const title = (el.getAttribute('title') || '').trim();
    if (title) return title;
    return (el.getAttribute('placeholder') || '').trim();
  };
  const where = el => {
    const bits = [el.localName];
    if (el.id) bits.push('#' + el.id);
    const cls = typeof el.className === 'string' ? el.className.trim() : '';
    if (cls) bits.push('.' + cls.split(/\s+/).slice(0, 3).join('.'));
    for (const name of ['data-control', 'data-action', 'data-pref', 'data-id']) {
      if (el.hasAttribute(name)) bits.push('[' + name + '=' + el.getAttribute(name) + ']');
    }
    let path = bits.join('');
    let up = el.parentElement;
    for (let i = 0; i < 2 && up && up !== document.body; i++, up = up.parentElement) {
      const upCls = typeof up.className === 'string' ? up.className.trim().split(/\s+/)[0] : '';
      path = up.localName + (up.id ? '#' + up.id : upCls ? '.' + upCls : '') + ' > ' + path;
    }
    return path;
  };
  const add = (kind, el, what) => issues.push({kind, what: what || '', where: where(el)});
  const natively = el => el.matches('a[href], area[href], button, input, select, '
    + 'textarea, summary, iframe, [contenteditable=""], [contenteditable="true"]');
  const focusable = el => !el.disabled && (natively(el) || el.hasAttribute('tabindex'));
  // Composite widgets that move the keyboard among their items themselves.
  const managed = el => {
    const owner = el.closest('[aria-activedescendant], [role="listbox"], [role="menu"], '
      + '[role="menubar"], [role="tree"], [role="grid"], [role="tablist"], '
      + '[role="radiogroup"], [role="toolbar"]');
    return !!owner && owner !== el;
  };

  const all = [...document.querySelectorAll('*')];
  for (const el of all) {
    if (!shown(el)) continue;
    const kind = role(el);
    if (NAMED.has(kind) && !hiddenByAria(el) && !nameOf(el)) {
      add('unnamed', el, kind + ' has no accessible name');
    }
    if (OPERABLE.has(kind) && !focusable(el) && !managed(el) && !el.disabled
        && el.getAttribute('aria-disabled') !== 'true') {
      add('unfocusable', el, kind + ' cannot take the keyboard');
    }
    if (hiddenByAria(el) && focusable(el) && el.getAttribute('tabindex') !== '-1') {
      add('hidden-focusable', el, 'takes the keyboard inside aria-hidden');
    }
    const index = parseInt(el.getAttribute('tabindex'), 10);
    if (index > 0) add('tabindex', el, 'tabindex ' + index + ' changes the order');
    if (el.hasAttribute('aria-selected')) {
      const part = kind || TABLE_PARTS[el.localName] || '';
      const grid = el.closest('[role="grid"], [role="treegrid"]');
      if (!SELECTS.has(part) && !(grid && ['row', 'cell'].includes(part))) {
        add('silent-selection', el, (part || el.localName)
          + ' says aria-selected where a screen reader never announces it');
      }
    }
    for (const attribute of ['aria-labelledby', 'aria-describedby', 'aria-controls']) {
      if (byIds(el, attribute).some(found => !found)) {
        add('broken-reference', el, attribute + ' names a missing id');
      }
    }
  }
  info.lang = document.documentElement.getAttribute('lang') || '';
  if (!info.lang) issues.push({kind: 'lang', what: 'the page has no language', where: 'html'});
  info.live = [...document.querySelectorAll('[aria-live], [role="status"], [role="alert"], [role="log"]')]
    .map(where);
  info.headings = [...document.querySelectorAll('h1, h2, h3, [role="heading"]')].filter(shown).length;
  info.tabbable = all.filter(el => shown(el) && focusable(el) && !hiddenByAria(el)
    && el.tabIndex >= 0).length;

  // Contrast: text against the colours actually behind it.
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const pen = canvas.getContext('2d', {willReadFrequently: true});
  const rgba = value => {
    pen.clearRect(0, 0, 1, 1);
    pen.fillStyle = '#000';
    pen.fillStyle = value;
    pen.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  };
  const over = (top, under) => {
    const a = top[3];
    return [0, 1, 2].map(i => top[i] * a + under[i] * (1 - a)).concat(1);
  };
  const luminance = c => {
    const [r, g, b] = c.slice(0, 3).map(v => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
  const rootStyle = getComputedStyle(document.documentElement);
  const canvasColour = rgba(rootStyle.getPropertyValue('--canvas').trim() || '#fff');
  const behind = el => {
    const layers = [];
    let opacity = 1;
    let unsure = false;
    for (let up = el; up; up = up.parentElement) {
      const style = getComputedStyle(up);
      opacity *= parseFloat(style.opacity) || 1;
      if (style.backgroundImage !== 'none') unsure = true;
      const colour = rgba(style.backgroundColor);
      if (colour[3] > 0) layers.push(colour);
      if (colour[3] >= 1) break;
    }
    let colour = layers.length && layers[layers.length - 1][3] >= 1 ? [] : canvasColour;
    for (const layer of layers.reverse()) colour = colour.length ? over(layer, colour) : layer;
    return {colour, opacity, unsure};
  };
  const checked = new Set();
  const walker = document.createTreeWalker(document.body || document.documentElement,
    NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const el = node.parentElement;
    if (!el || checked.has(el) || !node.nodeValue.trim()) continue;
    checked.add(el);
    if (!shown(el) || el.closest('[disabled], [aria-disabled="true"], :disabled, script, style, noscript')) continue;
    const style = getComputedStyle(el);
    const ink = rgba(style.color);
    const ground = behind(el);
    if (ground.unsure) continue;
    const text = over([...ink.slice(0, 3), ink[3] * ground.opacity], ground.colour);
    const found = ratio(text, ground.colour);
    const size = parseFloat(style.fontSize);
    const large = size >= 24 || (size >= 18.6 && parseInt(style.fontWeight, 10) >= 700);
    const needed = large ? 3 : 4.5;
    if (found + 0.005 < needed) {
      add('contrast', el, found.toFixed(2) + ':1 for "' + node.nodeValue.trim().slice(0, 40)
        + '" (' + style.color + ' on ' + ground.colour.map(Math.round).slice(0, 3).join(',') + ')');
    }
  }
  return {issues, info};
})()