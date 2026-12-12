"""What you type into a Steed page, kept while Memory saver unloads it: the
page's scripts that watch the typing (HtmlSurface runs them as it loads), check
it before the page sleeps (engine/page_sleep.py) and put it back when it wakes.
"""

# Whether you typed into the page since it loaded, and the fields you typed
# into; and where a field is (__steedPlace): its id, or its place under the
# nearest element with one, the same each time the page shows its state.
TYPING_WATCH = """(() => {
  if (window.__steedTyped !== undefined) return;
  window.__steedTyped = false;
  window.__steedFields = new Set();
  window.__steedPlace = field => {
    if (field.id) return '#' + CSS.escape(field.id);
    const steps = [];
    let node = field;
    while (node.parentElement && node !== document.body && !node.id) {
      const parent = node.parentElement;
      const same = [...parent.children].filter(child => child.tagName === node.tagName);
      steps.unshift(node.tagName.toLowerCase() + ':nth-of-type(' + (same.indexOf(node) + 1) + ')');
      node = parent;
    }
    if (node !== document.body && !node.id) return '';
    return (node === document.body ? 'body' : '#' + CSS.escape(node.id)) + ' > ' + steps.join(' > ');
  };
  document.addEventListener('input', event => {
    const field = event.target;
    if (field && (field.isContentEditable || field.tagName === 'TEXTAREA'
        || (field.tagName === 'INPUT' && !/^(checkbox|radio|button|submit)$/.test(field.type)))) {
      window.__steedTyped = true;
      window.__steedFields.add(field);
    }
  }, true);
})()"""

# Where the page's fields are once it has shown its state, just after it
# loads: a draft in one of them can come back when the page wakes (a field
# made later, an editor opened with a click say, would not be there).
DRAFT_PLACES = """(() => {
  if (window.__steedPlace)
    window.__steedPlaces = new Set([...document.querySelectorAll('input, textarea')]
      .map(window.__steedPlace).filter(Boolean));
})()"""

# The most of what you typed a sleeping page keeps (characters); more stays
# loaded.
DRAFT_LIMIT = 256 * 1024

# Asked before the page sleeps: whether it must stay loaded for what you typed
# (typed), what you typed to put back when it wakes (drafts: [place, text]),
# and where it and its scrolling parts were scrolled to (to come back there).
# It stays loaded for a password, a file, rich text, or a field that would not
# be there again.
SLEEP_CHECK = (
    """(() => {
  const fields = window.__steedFields, places = window.__steedPlaces;
  let typed = window.__steedTyped !== false, size = 0;
  const drafts = [];
  if (typed && fields && places) {
    typed = false;
    for (const field of fields) {
      if (!field.isConnected) continue;
      const place = window.__steedPlace(field);
      size += String(field.value || '').length;
      if (field.isContentEditable || field.type === 'password' || field.type === 'file'
          || !place || !places.has(place) || size > LIMIT) { typed = true; break; }
      drafts.push([place, String(field.value)]);
    }
  }
  return {
    typed,
    drafts: typed ? [] : drafts,
    scroll: [[null, (document.scrollingElement || document.body).scrollTop]].concat(
      Array.from(document.querySelectorAll('[id]'))
        .filter(element => element.scrollTop > 0)
        .map(element => [element.id, element.scrollTop]))
  };
})()"""
).replace("LIMIT", str(DRAFT_LIMIT))

# Woken, the page gets what you had typed back, as typing would put it there
# (an input event, so the page shows what goes with it); it counts as typed.
DRAFT_RESTORE = """(drafts => {
  for (const [place, value] of drafts) {
    let field = null;
    try { field = document.querySelector(place); } catch (_) {}
    if (!field || !('value' in field)) continue;
    window.__steedTyped = true;
    if (window.__steedFields) window.__steedFields.add(field);
    if (field.value === value) continue;
    field.value = value;
    field.dispatchEvent(new Event('input', {bubbles: true}));
  }
})"""
