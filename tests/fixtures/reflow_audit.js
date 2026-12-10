// Reflow (WCAG 1.4.10): on a narrow window (a page about 320 CSS pixels
// wide, as at 300-400% zoom) nothing on one of Steed's pages may make it
// scroll sideways or be cut off by its box, except content that scrolls in
// a box of its own (a wide table, a code block, a text field) and words
// ending in an ellipsis (they say they go on). Returns [{what, where}].
// Used by tests/window/test_accessibility.py.
(() => {
  const width = document.documentElement.clientWidth;
  const found = [];
  const shown = el => {
    if (el.closest('[hidden], [inert], [aria-hidden="true"]')) return false;
    if (typeof el.checkVisibility === 'function'
        && !el.checkVisibility({checkOpacity: false, checkVisibilityCSS: true})) return false;
    const box = el.getBoundingClientRect();
    // Words for screen readers only (a 1-pixel box) are not cut off.
    return box.width > 1 && box.height > 1;
  };
  const where = el => {
    const bits = [el.localName];
    if (el.id) bits.push('#' + el.id);
    const cls = typeof el.className === 'string' ? el.className.trim() : '';
    if (cls) bits.push('.' + cls.split(/\s+/).slice(0, 3).join('.'));
    for (const name of ['data-control', 'data-pref', 'data-section']) {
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
  const words = el => [...el.childNodes].some(n => n.nodeType === Node.TEXT_NODE && n.nodeValue.trim());
  const operable = el => el.matches('button, a[href], input, select, textarea, [tabindex], [role=button]');
  // Boxes that may scroll sideways: data (a table, code, a text field) and
  // a row of tabs the arrows move along.
  const mayScroll = box => box.matches('.table-wrap, pre, textarea, input, [role=tablist]')
    || !!box.querySelector(':scope > table, :scope > pre');
  const scrolls = box => ['auto', 'scroll'].includes(getComputedStyle(box).overflowX);
  // The nearest box that scrolls itself, or that cuts what leaves it.
  const holder = el => {
    for (let up = el.parentElement; up && up !== document.body && up !== document.documentElement; up = up.parentElement) {
      const x = getComputedStyle(up).overflowX;
      if (x === 'auto' || x === 'scroll') return {scrolls: up};
      if (x === 'hidden' || x === 'clip') return {cuts: up};
    }
    return {};
  };
  const scroller = document.scrollingElement || document.documentElement;
  if (scroller.scrollWidth > width + 1) {
    found.push({what: 'the page scrolls sideways (' + scroller.scrollWidth + ' > ' + width + ')', where: 'html'});
  }
  // A page's own scrolling box (Settings', Style's) wider than it shows.
  for (const box of document.body.querySelectorAll('*')) {
    if (shown(box) && scrolls(box) && !mayScroll(box) && box.scrollWidth > box.clientWidth + 1) {
      // What sticks out: the innermost things past its right edge.
      const edge = box.getBoundingClientRect().left + box.clientWidth + 1;
      const out = [...box.querySelectorAll('*')].filter(el => shown(el)
        && el.getBoundingClientRect().right > edge
        && ![...el.children].some(child => shown(child) && child.getBoundingClientRect().right > edge));
      found.push({what: 'scrolls sideways (' + box.scrollWidth + ' > ' + box.clientWidth + '): '
        + out.slice(0, 3).map(where).join('; '), where: where(box)});
    }
  }
  // A bar pinned in place (sticky or fixed, across most of the page) that
  // covers much of a short window leaves little room to read the rest (a
  // column of its own beside the page covers nothing).
  for (const el of document.body.querySelectorAll('*')) {
    const position = getComputedStyle(el).position;
    const box = el.getBoundingClientRect();
    if ((position === 'sticky' || position === 'fixed') && shown(el)
        && box.width > innerWidth * 0.5 && box.height > innerHeight * 0.4) {
      found.push({what: 'pinned, it covers ' + Math.round(100 * el.getBoundingClientRect().height / innerHeight)
        + '% of the window', where: where(el)});
    }
  }
  for (const el of document.body.querySelectorAll('*')) {
    if (found.length > 40 || !shown(el) || !(words(el) || operable(el))) continue;
    const box = el.getBoundingClientRect();
    const around = holder(el);
    if (around.scrolls) continue;
    const style = getComputedStyle(el);
    if (box.right > width + 1 || box.left < -1) {
      found.push({what: 'reaches past the window (' + Math.round(box.left) + ' to ' + Math.round(box.right) + ' of ' + width + ')', where: where(el)});
    } else if (around.cuts) {
      const edge = around.cuts.getBoundingClientRect();
      if (box.right > edge.right + 1 || box.left < edge.left - 1) {
        found.push({what: 'cut off by ' + where(around.cuts), where: where(el)});
      }
    }
    if (words(el) && ['hidden', 'clip'].includes(style.overflowX) && style.textOverflow !== 'ellipsis'
        && el.clientWidth > 1 && el.scrollWidth > el.clientWidth + 1) {
      found.push({what: 'cuts its own words (' + el.scrollWidth + ' > ' + el.clientWidth + ')', where: where(el)});
    }
  }
  return found;
})()
