// Steed's choice controls (docs/design-system.md#choices): every <select> on
// a Steed page becomes a segmented control (two to four short choices) or a
// glass list that opens over the page (more, or longer, choices). The select
// stays in the page, hidden, as the source of truth: its id, value, options
// and change events are what the page's code and tests use, so a page sets
// select.value or replaces its options and the control follows, and a choice
// in the control sets the select and fires input and change as a person's
// would. <select data-control="list|segmented"> picks one; <html
// data-selects="native"> leaves a page's selects alone.
(() => {
  if (window.steedControls) return;
  const SEGMENTS = 4, SEGMENT_LABEL = 24, SEGMENT_TOTAL = 56;
  const controls = new Map();  // select -> control
  let serial = 0, open = null;
  const choices = select => [...select.options].filter(option => !option.hidden);
  const words = option => (option.label || option.textContent || '').trim();
  // "Full: a glow in each site's colour" shows as a name and what it does.
  function parts(text) {
    const at = text.indexOf(': ');
    return at > 0 && at <= 28 ? [text.slice(0, at), text.slice(at + 2)] : [text, ''];
  }
  function kind(select) {
    const wanted = select.dataset.control;
    if (wanted === 'segmented' || wanted === 'list') return wanted;
    const list = choices(select), lengths = list.map(option => words(option).length);
    return list.length >= 2 && list.length <= SEGMENTS && Math.max(...lengths) <= SEGMENT_LABEL
      && lengths.reduce((a, b) => a + b, 0) <= SEGMENT_TOTAL ? 'segmented' : 'list';
  }
  function name(select) {
    // A select named by something of its own (aria-labelledby: Memory's
    // headings) keeps that name, as it would have it for a screen reader;
    // else its <label>s name it.
    const own = (select.getAttribute('aria-labelledby') || '').split(/\s+/)
      .filter(id => id && document.getElementById(id));
    const labels = own.length ? [] : [...(select.labels || [])];
    labels.forEach(label => { if (!label.id) label.id = 'steed-label-' + (++serial); });
    const ids = own.length ? own : labels.map(label => label.id);
    return {labelledby: ids.join(' '), label: select.getAttribute('aria-label') || select.title || ''};
  }
  const native = {
    value: Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value'),
    index: Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'selectedIndex'),
    selected: Object.getOwnPropertyDescriptor(HTMLOptionElement.prototype, 'selected'),
    focus: HTMLSelectElement.prototype.focus,
  };
  // The page setting a value (select.value = …) shows in its control.
  Object.defineProperty(HTMLSelectElement.prototype, 'value', {configurable: true, enumerable: true,
    get() { return native.value.get.call(this); },
    set(value) { native.value.set.call(this, value); controls.get(this)?.sync(); }});
  Object.defineProperty(HTMLSelectElement.prototype, 'selectedIndex', {configurable: true, enumerable: true,
    get() { return native.index.get.call(this); },
    set(value) { native.index.set.call(this, value); controls.get(this)?.sync(); }});
  Object.defineProperty(HTMLOptionElement.prototype, 'selected', {configurable: true, enumerable: true,
    get() { return native.selected.get.call(this); },
    set(value) { native.selected.set.call(this, value); controls.get(this.closest('select'))?.sync(); }});
  HTMLSelectElement.prototype.focus = function (...args) {
    const control = controls.get(this);
    return control ? control.focus(...args) : native.focus.apply(this, args);
  };
  function choose(select, value) {
    if (select.value === value) return;
    native.value.set.call(select, value);
    select.dispatchEvent(new Event('input', {bubbles: true}));
    select.dispatchEvent(new Event('change', {bubbles: true}));
    controls.get(select)?.sync();
  }
  const SVG = 'http://www.w3.org/2000/svg';
  function glyph(path, cls) {
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', cls);
    const line = document.createElementNS(SVG, 'path'); line.setAttribute('d', path); svg.append(line);
    return svg;
  }
  const CHEVRON = 'M6 9l6 6 6-6', CHECK = 'M5 12.5l4.5 4.5L19 7.5';
  const swatchOf = option => option.dataset.swatch || (/^#[0-9a-f]{6}$/i.test(option.value) ? option.value : '');
  function copyPlace(select, element) {
    const style = getComputedStyle(select);
    for (const key of ['flex', 'alignSelf', 'minWidth', 'maxWidth', 'marginTop', 'marginRight', 'marginBottom', 'marginLeft'])
      if (style[key] && style[key] !== 'auto' && style[key] !== '0px' && style[key] !== 'none' && style[key] !== '0 1 auto') element.style[key] = style[key];
  }

  // ---- Segmented: two to four short choices side by side ----
  function segmented(select) {
    const group = document.createElement('div');
    group.className = 'steed-segmented'; group.setAttribute('role', 'radiogroup');
    const control = {element: group, kind: 'segmented', select};
    control.sync = () => {
      const list = choices(select), key = JSON.stringify(list.map(o => [o.value, words(o), o.disabled]));
      if (key !== control.key) {
        control.key = key; group.replaceChildren();
        for (const option of list) {
          const button = document.createElement('button');
          button.type = 'button'; button.setAttribute('role', 'radio'); button.dataset.value = option.value;
          button.textContent = words(option); button.disabled = option.disabled;
          button.translate = option.translate;  // A name stays a name (translate="no").
          if (option.title) button.title = option.title;
          button.addEventListener('click', () => { choose(select, option.value); button.focus(); });
          group.append(button);
        }
      }
      const {labelledby, label} = name(select);
      labelledby ? group.setAttribute('aria-labelledby', labelledby) : group.removeAttribute('aria-labelledby');
      label ? group.setAttribute('aria-label', label) : group.removeAttribute('aria-label');
      group.toggleAttribute('aria-disabled', select.disabled);
      group.hidden = select.hidden;
      const buttons = [...group.children];
      buttons.forEach(button => {
        const on = button.dataset.value === select.value;
        button.setAttribute('aria-checked', on); button.tabIndex = on ? 0 : -1;
        if (select.disabled) button.disabled = true;
      });
      if (!buttons.some(button => button.tabIndex === 0) && buttons[0]) buttons[0].tabIndex = 0;
    };
    control.focus = () => group.querySelector('[tabindex="0"]')?.focus();
    group.addEventListener('keydown', event => {
      const buttons = [...group.children].filter(button => !button.disabled);
      const at = buttons.indexOf(document.activeElement);
      const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
      let next = null;
      if (step) next = buttons[(at + step + buttons.length) % buttons.length];
      else if (event.key === 'Home') next = buttons[0];
      else if (event.key === 'End') next = buttons.at(-1);
      if (!next) return;
      event.preventDefault(); choose(select, next.dataset.value); next.focus();
    });
    return control;
  }

  // ---- List: a button that opens a glass list over the page ----
  function list(select) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'steed-select';
    button.setAttribute('role', 'combobox'); button.setAttribute('aria-haspopup', 'listbox'); button.setAttribute('aria-expanded', 'false');
    const text = document.createElement('span'); text.className = 'steed-select-text';
    button.append(text, glyph(CHEVRON, 'steed-select-chevron'));
    const control = {element: button, kind: 'list', select};
    control.sync = () => {
      const chosen = select.options[select.selectedIndex];
      text.textContent = chosen ? words(chosen) : '';
      text.translate = chosen ? chosen.translate : true;
      const swatch = chosen && swatchOf(chosen);
      button.style.setProperty('--swatch', swatch || 'transparent'); button.classList.toggle('swatched', !!swatch);
      const {labelledby, label} = name(select);
      labelledby ? button.setAttribute('aria-labelledby', labelledby) : button.removeAttribute('aria-labelledby');
      button.setAttribute('aria-label', label || (labelledby ? '' : (chosen ? words(chosen) : '')));
      if (!button.getAttribute('aria-label')) button.removeAttribute('aria-label');
      button.disabled = select.disabled; button.hidden = select.hidden;
      if (select.title) button.title = select.title;
      if (open?.control === control) render(control);
    };
    control.focus = () => button.focus();
    button.addEventListener('click', () => open?.control === control ? close(true) : show(control));
    button.addEventListener('keydown', event => {
      if (open?.control === control) return listKeys(event);
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key) && !event.altKey) { event.preventDefault(); show(control); }
      else if (event.key.length === 1 && /\S/.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault(); show(control); typeahead(event.key);
      }
    });
    return control;
  }
  let typed = '', typedAt = 0;
  function typeahead(letter) {
    if (!open) return;
    const now = Date.now(); typed = now - typedAt > 700 ? letter.toLowerCase() : typed + letter.toLowerCase(); typedAt = now;
    const items = [...open.box.querySelectorAll('[role=option]:not([aria-disabled=true])')];
    const start = Math.max(0, items.indexOf(open.active) + (typed.length === 1 ? 1 : 0));
    const order = [...items.slice(start), ...items.slice(0, start)];
    const match = order.find(item => item.dataset.words.startsWith(typed));
    if (match) activate(match);
  }
  function activate(item) {
    if (!open || !item) return;
    open.active?.classList.remove('active');
    open.active = item; item.classList.add('active');
    open.control.element.setAttribute('aria-activedescendant', item.id);
    item.scrollIntoView({block: 'nearest'});
  }
  function render(control) {
    const box = open.box, select = control.select;
    box.replaceChildren();
    let group = null;
    for (const option of choices(select)) {
      if (option.parentElement.tagName === 'OPTGROUP' && option.parentElement !== group) {
        group = option.parentElement;
        const heading = document.createElement('div'); heading.className = 'steed-list-group'; heading.textContent = group.label;
        heading.setAttribute('role', 'presentation'); box.append(heading);
      }
      const item = document.createElement('div');
      item.id = 'steed-option-' + (++serial); item.setAttribute('role', 'option'); item.dataset.value = option.value;
      item.dataset.words = words(option).toLowerCase();
      item.translate = option.translate;
      const chosen = option.value === select.value && option.index === select.selectedIndex;
      item.setAttribute('aria-selected', chosen);
      if (option.disabled) item.setAttribute('aria-disabled', 'true');
      item.append(glyph(CHECK, 'steed-list-check'));
      const swatch = swatchOf(option);
      if (swatch) { const dot = document.createElement('span'); dot.className = 'steed-list-swatch'; dot.style.background = swatch; item.append(dot); }
      // data-detail: a line under the name in the open list only (a model's
      // name in the box, what it is for while choosing).
      const [title, detail] = option.dataset.detail ? [words(option), option.dataset.detail] : parts(words(option));
      const lines = document.createElement('span'); lines.className = 'steed-list-text';
      const strong = document.createElement('span'); strong.className = 'steed-list-title'; strong.textContent = title; lines.append(strong);
      if (detail) { const small = document.createElement('span'); small.className = 'steed-list-detail'; small.textContent = detail; lines.append(small); }
      item.append(lines);
      if (option.title) item.title = option.title;
      item.addEventListener('pointermove', () => { if (open?.active !== item && !option.disabled) activate(item); });
      item.addEventListener('click', event => { event.preventDefault(); if (!option.disabled) { close(true); choose(select, option.value); } });
      box.append(item);
      if (chosen) activate(item);
    }
    if (!open.active) activate(box.querySelector('[role=option]:not([aria-disabled=true])'));
  }
  function place() {
    if (!open) return;
    const anchor = open.control.element.getBoundingClientRect(), box = open.box;
    const below = innerHeight - anchor.bottom - 8, above = anchor.top - 8;
    box.style.minWidth = Math.round(anchor.width) + 'px';
    box.style.maxWidth = Math.max(anchor.width, Math.min(480, innerWidth - 16)) + 'px';
    // Down when the whole list fits below, as Chrome's and Firefox's do;
    // else on the side with more room (it opened up over the card above
    // with room to spare below: round 14's walk).
    box.style.maxHeight = '360px';
    const up = box.offsetHeight + 6 > below && above > below;
    box.style.maxHeight = Math.max(120, Math.min(360, (up ? above : below) - 6)) + 'px';
    const width = box.offsetWidth, height = box.offsetHeight;
    const left = Math.min(Math.max(8, anchor.left), innerWidth - width - 8);
    box.style.left = left + 'px';
    box.style.top = (up ? anchor.top - height - 6 : anchor.bottom + 6) + 'px';
    box.style.transformOrigin = (anchor.left + anchor.width / 2 - left) + 'px ' + (up ? '100%' : '0');
    box.classList.toggle('up', up);
  }
  function show(control) {
    if (open) close(false);
    const box = document.createElement('div');
    box.className = 'steed-list'; box.setAttribute('role', 'listbox'); box.id = 'steed-list-' + (++serial);
    box.tabIndex = -1;
    const {labelledby, label} = name(control.select);
    if (labelledby) box.setAttribute('aria-labelledby', labelledby); else if (label) box.setAttribute('aria-label', label);
    open = {control, box, active: null};
    document.body.append(box);
    render(control);
    control.element.setAttribute('aria-expanded', 'true'); control.element.setAttribute('aria-controls', box.id);
    control.element.classList.add('open');
    place();
    open.active?.scrollIntoView({block: 'nearest'});
    requestAnimationFrame(() => box.classList.add('shown'));
  }
  function close(refocus) {
    if (!open) return;
    const {control, box} = open;
    open = null;
    control.element.setAttribute('aria-expanded', 'false'); control.element.removeAttribute('aria-activedescendant');
    control.element.removeAttribute('aria-controls'); control.element.classList.remove('open');
    box.classList.remove('shown'); box.classList.add('leaving');
    const gone = () => box.remove();
    box.addEventListener('transitionend', gone, {once: true}); setTimeout(gone, 260);
    if (refocus) control.element.focus();
  }
  function listKeys(event) {
    const items = [...open.box.querySelectorAll('[role=option]:not([aria-disabled=true])')];
    const at = items.indexOf(open.active);
    const page = Math.max(1, Math.floor(open.box.clientHeight / 36));
    const moves = {ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1, PageDown: at + page, PageUp: at - page};
    if (event.key in moves) { event.preventDefault(); activate(items[Math.min(items.length - 1, Math.max(0, moves[event.key]))]); }
    else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault(); const value = open.active?.dataset.value, select = open.control.select;
      close(true); if (value !== undefined) choose(select, value);
    }
    else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); }
    else if (event.key === 'Tab') close(false);
    else if (event.key.length === 1 && /\S/.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey) { event.preventDefault(); typeahead(event.key); }
  }
  document.addEventListener('pointerdown', event => {
    if (open && !open.box.contains(event.target) && !open.control.element.contains(event.target)) close(false);
  }, true);
  addEventListener('resize', () => close(false));
  document.addEventListener('scroll', event => { if (open && !open.box.contains(event.target)) place(); }, true);

  function enhance(select) {
    if (controls.has(select) || select.multiple || select.size > 1) return controls.get(select);
    const wanted = kind(select);
    const control = wanted === 'segmented' ? segmented(select) : list(select);
    copyPlace(select, control.element);
    control.element.dataset.for = select.id || '';
    select.classList.add('steed-enhanced');
    select.tabIndex = -1; select.setAttribute('aria-hidden', 'true');
    select.insertAdjacentElement('afterend', control.element);
    controls.set(select, control);
    control.sync();
    return control;
  }
  function refresh(select) {
    const control = controls.get(select);
    if (!control) return;
    if (!select.isConnected) { control.element.remove(); controls.delete(select); if (open?.control === control) close(false); return; }
    if (control.kind !== kind(select)) {
      if (open?.control === control) close(false);
      control.element.remove(); controls.delete(select); select.classList.remove('steed-enhanced');
      select.removeAttribute('tabindex'); select.removeAttribute('aria-hidden');
      enhance(select);
    } else control.sync();
  }
  // Clicking a select's label focuses its control, as with a select.
  document.addEventListener('click', event => {
    const label = event.target.closest?.('label');
    const select = label?.control;
    if (select && controls.has(select) && !controls.get(select).element.contains(event.target)) controls.get(select).focus();
  });
  const pending = new Set();
  let queued = false;
  function later(select) {
    pending.add(select);
    if (!queued) { queued = true; queueMicrotask(() => { queued = false; const all = [...pending]; pending.clear(); all.forEach(refresh); }); }
  }
  function scan(root) {
    if (document.documentElement.dataset.selects === 'native') return;
    if (root.tagName === 'SELECT') enhance(root);
    root.querySelectorAll?.('select').forEach(enhance);
  }
  new MutationObserver(records => {
    for (const record of records) {
      const element = record.target.nodeType === 1 ? record.target : record.target.parentElement;
      const select = element?.closest?.('select');
      if (select) later(select);
      for (const node of record.addedNodes) if (node.nodeType === 1) scan(node);
      for (const node of record.removedNodes) {
        if (node.nodeType !== 1) continue;
        if (node.tagName === 'SELECT') later(node);
        node.querySelectorAll?.('select').forEach(later);
      }
    }
  }).observe(document.documentElement, {childList: true, subtree: true, attributes: true, characterData: true,
    attributeFilter: ['disabled', 'hidden', 'label', 'value', 'aria-label', 'aria-labelledby', 'title', 'data-control']});
  // Which profiles a setting applies to, beside its name (a label, or the
  // name in a switch's row): scope is "every", "profile" (this one, or every
  // one when the page says so) or "this" (always this one); words are what
  // the badge says ("Every profile", "This profile only").
  function scope(name, kind, words) {
    if (!name) return null;
    let badge = name.querySelector(':scope > .steed-scope');
    if (!badge) { badge = document.createElement('span'); badge.className = 'steed-scope'; name.append(badge); }
    badge.dataset.scope = kind; badge.dataset.words = words;
    return badge;
  }
  // ---- Saved: a short check beside the setting that changed ----
  // Everything saves as you change it; this says so for 1.5 s, after the
  // setting's name (a switch's row, or its label), else after its control.
  // Its word is drawn from data-words, like the scope badge's.
  const SAVED_MS = 1500;
  function saved(field, words = 'Saved', detail = '', at = null) {
    // at: where it goes instead (a section's heading, for a group of fields).
    const name = at || field?.closest?.('.toggle-row')?.querySelector('strong') || field?.labels?.[0] || null;
    const tick = document.createElement('span');
    tick.className = 'steed-saved'; tick.setAttribute('role', 'status'); tick.dataset.words = words;
    if (detail) tick.title = detail;
    tick.append(glyph(CHECK, 'steed-saved-check'));
    if (name) { name.querySelector(':scope > .steed-saved')?.remove(); name.append(tick); }
    else {
      const after = controls.get(field)?.element || field;
      if (after.nextElementSibling?.classList.contains('steed-saved')) after.nextElementSibling.remove();
      after.insertAdjacentElement('afterend', tick);
    }
    setTimeout(() => tick.remove(), SAVED_MS);
    return tick;
  }
  // ---- Toast: a quiet note at the foot of the page ----
  // What a bigger change did (a profile created, Steed's defaults put back),
  // with one action (Undo) when it can be taken back. One at a time; it
  // waits while the pointer is on it.
  let toasted = null;
  function toast(text, {action = '', onAction = null, ms = 0} = {}) {
    toasted?.dismiss();
    const box = document.createElement('div');
    box.className = 'steed-toast'; box.setAttribute('role', 'status');
    const words = document.createElement('span'); words.className = 'steed-toast-text'; words.textContent = text;
    box.append(words);
    let timer = null;
    const shown = {element: box, dismiss() {
      if (toasted === shown) toasted = null;
      clearTimeout(timer); box.classList.remove('shown'); box.classList.add('leaving');
      setTimeout(() => box.remove(), 260);
    }};
    if (action && onAction) {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'steed-toast-action'; button.textContent = action;
      button.addEventListener('click', () => { shown.dismiss(); onAction(); });
      box.append(button);
    }
    const close = document.createElement('button');
    close.type = 'button'; close.className = 'steed-toast-close'; close.setAttribute('aria-label', 'Dismiss');
    close.append(glyph('M7 7l10 10M17 7L7 17', 'steed-toast-cross'));
    close.addEventListener('click', () => shown.dismiss());
    box.append(close);
    const wait = ms || (action ? 8000 : 5000);
    timer = setTimeout(() => shown.dismiss(), wait);
    box.addEventListener('pointerenter', () => clearTimeout(timer));
    box.addEventListener('pointerleave', () => { clearTimeout(timer); timer = setTimeout(() => shown.dismiss(), 2500); });
    document.body.append(box); toasted = shown;
    requestAnimationFrame(() => box.classList.add('shown'));
    return shown;
  }
  window.steedControls = {enhance, refresh, scope, saved, toast, controlOf: select => controls.get(select)?.element || null};
  scan(document);
})();
