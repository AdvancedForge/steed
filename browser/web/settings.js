const $ = id => document.getElementById(id);
let bridge = null, state = null, context = null, sequence = 0, version = 0, busy = null;
let profilesKey = null, renameTarget = null, lastIntent = null, reviewId = null;
// Each change is saved as you make it, and a short check beside it says so
// (design reviews, 2026-12-02: the ~10 px "Saved." bar at the foot is gone);
// what a profile action did shows in a toast.
let tickFor = null, noticeShown = null;
const fields = [...document.querySelectorAll('[data-pref]')];
// Each section's name keeps room for its bold self (settings.css), so the
// list keeps its width whichever section is current.
for (const button of document.querySelectorAll('.settings-nav [data-section]')) button.dataset.label = button.textContent.trim();
function show(id, value) { $(id).hidden = !value; }
function text(id, value) { $(id).textContent = value || ''; }
function command(action, data = {}, blocking = false) {
  if (!bridge || !state || (blocking && busy !== null)) return;
  const next = ++sequence;
  if (blocking) { busy = next; lock(); }
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: next, action, ...data}));
}
function lock() {
  for (const button of document.querySelectorAll('button[data-action]')) button.disabled = busy !== null || button.dataset.unavailable === 'true';
  for (const field of fields) field.disabled = busy !== null || (field.id === 'default_profile' && !state?.profiles_available);
}
function renderProfiles(profiles) {
  const key = JSON.stringify(profiles);
  if (key === profilesKey) return;
  profilesKey = key;
  const list = $('profile-list');
  list.replaceChildren();
  for (const profile of profiles) {
    const row = document.createElement('article'); row.className = 'profile-row'; row.dataset.profile = profile.id;
    const header = document.createElement('div'); header.className = 'profile-header';
    const name = document.createElement('strong'); name.textContent = profile.label; header.append(name);
    // Which profile Global is, when you point at it (it puzzled people: round 11).
    if (profile.name === 'global') { name.className = 'term'; name.title = steedT('Global is the profile Steed comes with.'); }
    for (const [label, on, extra] of [[steedT('Current'), profile.current, 'current'], [steedT('Startup'), profile.default, ''], [steedT('Session only'), profile.private, '']]) {
      if (!on) continue; const badge = document.createElement('span'); badge.className = 'badge ' + extra; badge.textContent = label; header.append(badge);
    }
    const help = document.createElement('p'); help.className = 'help'; help.textContent = profile.reason || steedT('Separate accounts, cookies and saved tabs.');
    const buttons = document.createElement('div'); buttons.className = 'inline-actions';
    for (const [label, action, allowed] of [[steedT('Switch'), 'switch', !profile.current], [steedT('New window'), 'open_window', true], [steedT('Rename'), 'rename_form', profile.can_rename], [steedT('Delete'), 'archive', profile.can_delete]]) {
      const button = document.createElement('button'); button.textContent = label; button.dataset.action = action; button.dataset.profile = profile.id; button.dataset.unavailable = String(!allowed); button.disabled = !allowed; buttons.append(button);
    }
    row.append(header, help, buttons); list.append(row);
  }
  const selected = $('default_profile').value;
  $('default_profile').replaceChildren(...profiles.filter(p => !p.private).map(p => new Option(p.label, p.name)));
  if (!profiles.length) $('default_profile').append(new Option(state.preferences.default_profile, state.preferences.default_profile));
  $('default_profile').value = selected;
  if (renameTarget && !profiles.some(p => p.id === renameTarget && p.can_rename)) { renameTarget = null; show('rename-form', false); }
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
  const switched = context !== next.context;
  state = next; context = next.context; sequence = Math.max(sequence, next.ack);
  if (switched || next.ack >= busy) busy = null;
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  for (const panel of document.querySelectorAll('[data-panel]')) panel.hidden = panel.dataset.panel !== next.section;
  // A section's own sub-page (Agents → Website chats) keeps its section lit.
  const lit = document.querySelector(`[data-panel="${next.section}"]`)?.dataset.parent || next.section;
  for (const button of document.querySelectorAll('.settings-nav [data-section]')) {
    if (button.dataset.section === lit) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
  }
  webChats(next);
  renderProfiles(next.profiles);
  // General → Language: Steed's languages and yours (before its value is set).
  choicesOf($('language'), next.languages);
  // View → Text size: the desktop's (saying how large it is) and Steed's.
  choicesOf($('text_size'), next.text_sizes);
  // Each language in its own words (yours, the first, in Steed's).
  for (const option of $('language').options) option.translate = option.value === 'system';
  if (switched || next.draft_version >= version) {
    for (const field of fields) {
      const value = next.preferences[field.dataset.pref];
      if (field.type === 'checkbox') field.checked = value;
      else if (field.value !== value) field.value = value;
    }
    version = next.draft_version;
  }
  // The same words as Style's (one home per setting, the other a mirror).
  choicesOf($('tab_position'), next.tab_positions);
  choicesOf($('browser_colours'), next.browser_colours_choices);
  if ($('tab_position') && document.activeElement !== $('tab_position')) $('tab_position').value = next.tab_position;
  if ($('density') && next.density) $('density').value = next.density;
  if ($('browser_colours') && document.activeElement !== $('browser_colours')) $('browser_colours').value = next.browser_colours;
  if ($('browser_colours')) $('browser_colours').disabled = next.private;
  accent(next.accent);
  scopeBadges(next);
  mostUsed(next);
  if ($('bookmarks_bar_mode') && document.activeElement !== $('bookmarks_bar_mode')) $('bookmarks_bar_mode').value = next.bookmarks_bar;
  text('default-status', next.default_browser ? steedT('Steed opens links from other apps.') : steedT('Open links from other apps in Steed.'));
  $('make-default').hidden = !!next.default_browser;
  show('error', !!next.error); text('error', next.error);
  said(next);
  show('external', next.external_changes); show('private', next.private);
  text('effective-ua', next.effective_ua || steedT('The engine default is used when no override is set.'));
  text('ua-warning', next.ua_warning); $('ua-warning').hidden = !next.ua_warning;
  text('profile-intent', {rename: steedT('Choose an inactive profile below, then select Rename.'), archive: steedT('Choose an inactive profile below, then select Delete. Its data is kept, so it can be recovered.'), switch: steedT('Switch here or use the Profile quick-switch shortcuts.')}[next.intent] || '');
  for (const b of document.querySelectorAll('[data-destination]')) b.dataset.unavailable = String(!next.window_links);
  for (const id of ['create-profile', 'create-profile-here']) $(id).dataset.unavailable = String(!next.profiles_available);
  // Each profile has its own extensions: a new one can start with these.
  const extensions = next.extensions || [];
  show('new-profile-extensions-row', extensions.length > 0);
  text('new-profile-extensions-names', extensions.length ? steedT("{names}: each runs there as its own copy, with its own settings, and follows this profile.", {names: extensions.join(', ')}) : '');
  $('customize-newtab').dataset.unavailable = String(!next.window_links || next.private);
  if (switched) { renameTarget = null; show('rename-form', false); }
  show('review-overlay', !!next.review);
  document.querySelector('.settings-shell').inert = !!next.review || !$('agents-off').hidden;
  if (next.review) {
    const rename = next.review.kind === 'rename';
    text('review-title', rename ? steedT('Rename “{name}”?', {name: next.review.source}) : steedT('Delete “{name}”?', {name: next.review.source}));
    text('review-description', rename ? steedT("The new name will be “{name}”. This keeps the profile's browsing data and existing identity.", {name: next.review.name}) : steedT("It leaves your profiles at once. Its data (history, cookies, passwords, extensions) is kept: its folder moves to deleted_profiles in Steed's data folder, so it can be recovered. Other profiles are not touched."));
    text('confirm-review', rename ? steedT('Rename profile') : steedT('Delete profile'));
    if (reviewId !== next.review.id) $('cancel-review').focus();
  }
  reviewId = next.review?.id || null;
  if (lastIntent !== next.intent_revision) {
    // A section opened (from here or a menu) starts at its top.
    if (lastIntent !== null) $('settings-content').scrollTop = 0;
    lastIntent = next.intent_revision;
    if (next.intent === 'create') $('new-profile-name').focus();
    // Another browser's settings address (about:config): search, ready.
    if (next.intent === 'search') $('settings-search').focus();
    // A setting the palette found ("dark": Dark appearance): shown (its
    // More options opened), lit up, and focused for Space to switch it.
    const wanted = typeof next.intent === 'string' && next.intent.startsWith('find:') ? $(next.intent.slice(5)) : null;
    if (wanted && wanted.closest('[data-panel]')) {
      for (let fold = wanted.closest('details'); fold; fold = fold.parentElement?.closest('details')) fold.open = true;
      // The ring goes on its card when the card holds this setting alone,
      // else on its row (rounded) inside the card.
      const card = wanted.closest('.settings-card'), row = wanted.closest('.toggle-row');
      found = card && card.querySelectorAll('.toggle-row').length <= 1 ? card : row || card || wanted;
      requestAnimationFrame(() => wanted.focus({preventScroll: true}));
    }
  }
  lock();
  return true;
}};
// The setting a change was made in, for its check once it is saved: the
// first change of a turn (a list's choice that fills its address field too
// keeps the check by the list).
let marking = false;
document.addEventListener('change', event => {
  const field = event.target;
  if (marking || !(field instanceof Element) || !field.closest('[data-panel]')) return;
  // A list that only chooses what is shown (Notes for agents' topic) saves nothing.
  if (field.hasAttribute('data-chooser')) return;
  if (field.id.startsWith('new-profile') || field.closest('#profile-list, #rename-form')) return;
  marking = true; queueMicrotask(() => { marking = false; });
  tickFor = {field, sequence: sequence + 1};
}, true);
function said(next) {
  const notice = next.notice || '', key = next.ack + '|' + notice;
  if (!notice || next.error || key === noticeShown) return;
  noticeShown = key;
  // "Saved." and "Saved. New chats start with it." in the language Steed is
  // shown in: a check, the rest when you point at it; anything else a toast.
  const done = steedT('Saved.');
  if (notice !== done && !notice.startsWith(done + ' ')) { window.steedControls?.toast(notice); return; }
  if (tickFor && next.ack >= tickFor.sequence) {
    window.steedControls?.saved(tickFor.field, steedT('Saved'), notice === done ? '' : notice);
    tickFor = null;
  }
}
// Each change is saved as you make it, as in other browsers' settings: a
// switch or a choice at once, a typed field when you leave it (or press
// Enter); typing only updates the draft.
for (const field of fields) {
  const value = () => field.type === 'checkbox' ? field.checked : field.value;
  const typed = field.tagName === 'INPUT' && field.type !== 'checkbox';
  if (typed) field.addEventListener('input', () => command('edit', {key: field.dataset.pref, value: value(), version: ++version}));
  field.addEventListener('change', () => command('set', {key: field.dataset.pref, value: value(), version: ++version}));
}
$('tab_position').addEventListener('change', () => command('tab_position', {position: $('tab_position').value}));
$('density').addEventListener('change', () => command('density', {value: $('density').value}));
$('browser_colours').addEventListener('change', () => command('browser_colours', {value: $('browser_colours').value}));
// Which profiles each setting applies to, as a quiet badge after its name
// (design reviews, 2026-12-02): every profile, or this profile only (marked
// data-scope="profile": its colours and accent).
function choicesOf(select, choices) {
  const key = JSON.stringify(choices || []);
  if (!select || !choices || select.dataset.choices === key) return;
  const value = select.value;
  select.replaceChildren(...choices.map(([v, label]) => new Option(label, v)));
  select.dataset.choices = key; select.value = value;
}
function scopeBadges(next) {
  if (!next.scopes || !window.steedControls?.scope) return;
  for (const field of document.querySelectorAll('[data-panel] :is(select, input[data-pref], input[role=switch])')) {
    if (field.id.startsWith('new-profile') || field.closest('#profile-list, #rename-form')) continue;
    const kind = field.dataset.scope === 'profile' ? 'this' : 'every';
    const name = field.closest('.toggle-row')?.querySelector('strong') || field.labels?.[0];
    window.steedControls.scope(name, kind, next.scopes[kind]);
  }
}
// All pages: a site map, each page with an icon in its group's colour
// (design reviews, 2026-12-02: 30 cards of the same weight), the ones you
// open most first.
const SVG_NS = 'http://www.w3.org/2000/svg';
const ICONS = {
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2',
  bookmarks: 'M6 3h12v18l-6-4-6 4z',
  downloads: 'M12 3v12M7 10l5 5 5-5M5 21h14',
  import: 'M10 17l5-5-5-5M15 12H3M21 4v16',
  sync: 'M4 12a8 8 0 0 1 14-5.3L20 9M20 4v5h-5M20 12a8 8 0 0 1-14 5.3L4 15M4 20v-5h5',
  export_settings: 'M14 3H6v18h12V7zM14 3v4h4M12 18v-7M9 14l3-3 3 3',
  import_settings: 'M14 3H6v18h12V7zM14 3v4h4M12 11v7M9 15l3 3 3-3',
  sessions: 'M8 8h12v11H8zM4 5h12v3M4 5v11h4',
  session_history: 'M4 5h16v14H4zM4 9h16M12 12v3l2 1.5',
  'tab-groups': 'M4 5h6v6H4zM14 5h6v6h-6zM4 15h6v4H4zM14 15h6v4h-6z',
  library: 'M4 5h6l2 3h8v11H4z',
  passwords: 'M10.8 12.2L20 3M16 7l3 3M8 19a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  cookies: 'M12 3a9 9 0 1 0 9 9 4 4 0 0 1-4-4 4 4 0 0 1-5-5zM8.5 13h.01M12 16.5h.01M15.5 14h.01M9 9.5h.01',
  permissions: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4',
  adblock: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM7.5 7.5l9 9',
  style: 'M12 3a9 9 0 0 0 0 18c1.1 0 2-.9 2-2s.9-2 2-2h2a3 3 0 0 0 3-3c0-6-4-11-9-11zM7.5 11h.01M10 7.5h.01M14.5 7.5h.01',
  layout: 'M3 4h18v16H3zM3 9h18M9 9v11',
  'newtab-settings': 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z',
  welcome: 'M5 21V4M5 4h11l-2 4 2 4H5',
  pages: 'M7 3h7l5 5v13H7zM14 3v5h5',
  packs: 'M3 7l9-4 9 4-9 4zM3 7v10l9 4 9-4V7M12 11v10',
  agents: 'M4 5h16v11H9l-5 4z',
  'agent-setup': 'M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0zM12 16v5',
  watches: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  automations: 'M13 2L4 14h7l-1 8 9-12h-7z',
  skills: 'M12 3l2.7 5.5 6 .9-4.4 4.2 1 6-5.3-2.8-5.3 2.8 1-6-4.4-4.2 6-.9z',
  access: 'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4',
  tasks: 'M9 3h6v3H9zM7 4.5H5V21h14V4.5h-2M9 14l2 2 4-4',
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  connections: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
  services: 'M12 8v8M8 12h8M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z',
  panels: 'M4 20V10M10 20V4M16 20v-7M21 20H3',
  apps: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  shortcuts: 'M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M7 14h10',
  dictation: 'M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3',
  'read-aloud': 'M4 9h4l5-4v14l-5-4H4zM17 9a4 4 0 0 1 0 6M19.5 6.5a8 8 0 0 1 0 11',
  userscripts: 'M8 8l-4 4 4 4M16 8l4 4-4 4M14 4l-4 16',
  memory: 'M7 7h10v10H7zM9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4',
  features: 'M12 2l9 5v10l-9 5-9-5V7zM12 22V12M21 7l-9 5-9-5',
  config: 'M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4',
  web_chats: 'M7 9h10M7 13h6M4 4h16v13H8l-4 4z',
  add_assistant: 'M12 4v16M4 12h16',
  site: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18',
  dock: 'M3 4h18v16H3zM15 4v16',
  share: 'M12 3v12M8 7l4-4 4 4M5 13v7h14v-7',
  relay: 'M4 7h12l-3-3M20 17H8l3 3',
};
function pageOf(item) { return item.dataset.page || item.dataset.destination || item.dataset.section || item.dataset.tool || ''; }
function decorate(item) {
  if (item.querySelector(':scope > .directory-icon')) return;
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', 'directory-icon');
  const path = document.createElementNS(SVG_NS, 'path'); path.setAttribute('d', ICONS[pageOf(item)] || 'M5 5h14v14H5z');
  svg.append(path); item.prepend(svg);
  if (!item.dataset.group) item.dataset.group = item.closest('[data-group]')?.dataset.group || '';
}
for (const item of document.querySelectorAll('.directory-item')) decorate(item);
// Agents → Website chats: each chatbot's website, a card that opens it in
// the chat sidebar (it was a menu floating over the cards: design reviews,
// 2026-12-02).
let webChatsKey = null;
function webChats(next) {
  const box = $('web-chat-sites'), sites = next.web_chats || [], key = JSON.stringify(sites);
  if (!box || key === webChatsKey) return;
  webChatsKey = key;
  box.replaceChildren(...sites.map(([label, url]) => {
    const card = document.createElement('button'), name = document.createElement('strong'), where = document.createElement('small');
    card.className = 'directory-item'; card.dataset.action = 'web_chat'; card.dataset.url = url; card.dataset.tool = 'site';
    card.translate = false;  // A chatbot's name and its site.
    name.textContent = label; where.textContent = new URL(url).host;
    card.append(name, where); decorate(card); return card;
  }));
}
let mostUsedKey = null;
function mostUsed(next) {
  const box = $('most-used'), pages = next.most_used || [];
  const key = pages.join();
  if (!box || key === mostUsedKey) return;
  mostUsedKey = key;
  box.replaceChildren(...pages.map(page => document.querySelector(
    `[data-panel=everything] .directory:not(.most-used) :is([data-page="${page}"], [data-destination="${page}"])`)?.cloneNode(true)).filter(Boolean));
  $('most-used-heading').hidden = box.hidden = !box.children.length;
}
// View → Accent colour: Automatic, one of Steed's, or your own; at once.
function accent(value) {
  const list = $('accent_choice'), own = $('accent_own');
  if (!list || !value) return;
  const choices = value.choices.map(([hex, name]) => hex + name).join();
  if (list.dataset.choices !== choices) {
    list.dataset.choices = choices;
    const automatic = list.options[0], yours = list.options[list.options.length - 1];
    list.replaceChildren(automatic, ...value.choices.map(([hex, name]) => new Option(name, hex)), yours);
  }
  const known = value.choices.some(([hex]) => hex === value.chosen);
  if (document.activeElement !== list) list.value = !value.chosen ? '' : known ? value.chosen : 'own';
  if (document.activeElement !== own && value.shown) own.value = value.shown;
  list.disabled = own.disabled = value.private;
}
$('accent_choice').addEventListener('change', () => {
  const chosen = $('accent_choice').value;
  if (chosen === 'own') $('accent_own').click();
  else command('accent', {value: chosen});
});
$('accent_own').addEventListener('change', () => command('accent', {value: $('accent_own').value}));
$('bookmarks_bar_mode').addEventListener('change', () => command('bookmarks_bar', {value: $('bookmarks_bar_mode').value}));
document.addEventListener('click', event => {
  const nav = event.target.closest('button[data-section]');
  if (nav) { command('navigate', {section: nav.dataset.section}); return; }
  const button = event.target.closest('button[data-action]');
  if (!button || button.disabled) return;
  const action = button.dataset.action, profile = button.dataset.profile;
  if (action === 'rename_form') { renameTarget = profile; $('rename-name').value = state.profiles.find(p => p.id === profile).name; show('rename-form', true); $('rename-name').focus(); }
  else if (action === 'cancel_rename') { renameTarget = null; show('rename-form', false); }
  else if (action === 'review_rename') command('rename', {profile: renameTarget, name: $('rename-name').value}, true);
  // A new window (the main button, and Enter), or this window, keeping its tabs.
  else if (action === 'create') command('create', {name: $('new-profile-name').value, look: $('new-profile-look').checked, extensions: !$('new-profile-extensions-row').hidden && $('new-profile-extensions').checked, where: button.dataset.where === 'here' ? 'here' : 'window'}, true);
  else if (action === 'confirm') command('confirm', {review: state.review.id}, true);
  else if (['switch', 'open_window', 'archive'].includes(action)) command(action, {profile}, true);
  else if (action === 'web_chat') command('web_chat', {url: button.dataset.url}, true);
  else if (action === 'web_chat_tool') command('web_chat_tool', {tool: button.dataset.tool}, true);
  else if (action === 'open') {
    // Where the button is: a menu it opens (Website chats) drops from it.
    const box = button.getBoundingClientRect();
    command('open', {destination: button.dataset.destination, x: Math.round(box.left), y: Math.round(box.bottom)}, true);
  }
  else if (action === 'open_page') command(event.ctrlKey || event.metaKey ? 'open_page_tab' : 'open_page', {page: button.dataset.page}, true);
  else command(action, {}, true);
});
// Middle-click (or Ctrl+click) on a page's button opens it in a new tab, as
// links do in Chrome's settings; a click shows it here.
document.addEventListener('mousedown', event => {
  if (event.button === 1 && event.target.closest('button[data-action=open_page]')) event.preventDefault();
});
document.addEventListener('auxclick', event => {
  const button = event.target.closest('button[data-action=open_page]');
  if (event.button !== 1 || !button || button.disabled) return;
  event.preventDefault();
  command('open_page_tab', {page: button.dataset.page}, true);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && state?.review) { event.preventDefault(); command('cancel_review', {}, true); }
});
// Enter in a small form's field (a new profile's name, a new name for one)
// presses its main button, as in a dialog: it did nothing, and the person had
// to scroll to find Create (power review, round 12). Settings' own fields
// save on Enter as they are.
document.addEventListener('keydown', event => {
  if (event.key !== 'Enter' || event.isComposing || !event.target.matches?.('input[type=text]:not([data-pref])')) return;
  const main = event.target.closest('.settings-card')?.querySelector('.inline-actions button.primary:not(:disabled)');
  if (main && !main.closest('[hidden]')) { event.preventDefault(); main.click(); }
});
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });

// A setting's details: behind a quiet ⓘ after its line, opened with a click
// (never by pointing at it). It was a blue "More" after every line (design
// reviews, 2026-12-02); an icon has no words for search or the line to count.
function infoIcon() {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true');
  for (const d of ['M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z', 'M12 11v5', 'M12 7.5h.01']) {
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path'); path.setAttribute('d', d); svg.append(path);
  }
  return svg;
}
for (const more of document.querySelectorAll('.more')) {
  const toggle = document.createElement('button');
  toggle.type = 'button'; toggle.className = 'more-toggle'; toggle.title = steedT('More about this');
  toggle.setAttribute('aria-expanded', 'false'); toggle.setAttribute('aria-label', steedT('More about this'));
  toggle.append(infoIcon());
  more.after(toggle);
}
document.addEventListener('click', event => {
  const toggle = event.target.closest('.more-toggle');
  if (!toggle) return;
  // Inside a switch's label: it opens the details, never flips the switch.
  event.preventDefault(); event.stopPropagation();
  const open = toggle.getAttribute('aria-expanded') !== 'true';
  toggle.setAttribute('aria-expanded', String(open));
  toggle.previousElementSibling.classList.toggle('open', open);
}, true);

// The search engine: a choice from the list, or Other… for any address.
function syncSearchChoice() {
  const field = $('search_engine'), choice = $('search_choice');
  if (!field || !choice) return;
  const known = [...choice.options].some(o => o.value === field.value);
  if (!choice.dataset.custom) choice.value = known ? field.value : 'custom';
  $('search_custom').hidden = choice.value !== 'custom';
}
if ($('search_choice')) {
  $('search_choice').addEventListener('change', () => {
    const choice = $('search_choice'), field = $('search_engine');
    choice.dataset.custom = choice.value === 'custom' ? '1' : '';
    if (choice.value !== 'custom') {
      field.value = choice.value;
      field.dispatchEvent(new Event('input'));
      field.dispatchEvent(new Event('change'));
    }
    $('search_custom').hidden = choice.value !== 'custom';
    if (choice.value === 'custom') field.focus();
  });
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncSearchChoice(); return done; };
}

// Search keywords ("w steed"), listed under the search engine; the button
// opens them to add, change or remove.
function syncKeywords(next) {
  const list = $('search_keywords_list');
  if (!list || !Array.isArray(next.search_keywords)) return;
  list.replaceChildren();
  for (const [keyword, name, yours] of next.search_keywords) {
    const item = document.createElement('span'), key = document.createElement('code');
    item.className = 'keyword'; key.textContent = keyword; item.translate = false;  // Names.
    item.append(key, document.createTextNode(' ' + (yours ? steedT('{name} (yours)', {name}) : name)));
    list.append(item);
  }
  if (!next.search_keywords.length) list.textContent = steedT('None yet.');
}
if ($('search_keywords_list')) {
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncKeywords(next); return done; };
}

// Secure DNS: a provider from the list, or Other… for any address; the
// provider only matters while Secure DNS is on.
function syncDnsChoice() {
  const field = $('secure_dns_server'), choice = $('secure_dns_choice');
  if (!field || !choice) return;
  const known = [...choice.options].some(o => o.value === field.value);
  if (!choice.dataset.custom) choice.value = known ? field.value : 'custom';
  $('secure_dns_custom').hidden = choice.value !== 'custom';
  $('secure_dns_more').hidden = $('secure_dns').value === 'off';
  // What it does as it is set: "can't see" read as true while it was Off.
  $('secure_dns_said').textContent = {
    off: steedT('Off: your network can see which sites you look up.'),
    automatic: steedT("Your network can't see or change which sites you look up, unless the provider can't be reached."),
    strict: steedT("Your network can't see or change which sites you look up."),
  }[$('secure_dns').value] || '';
}
if ($('secure_dns_choice')) {
  $('secure_dns_choice').addEventListener('change', () => {
    const choice = $('secure_dns_choice'), field = $('secure_dns_server');
    choice.dataset.custom = choice.value === 'custom' ? '1' : '';
    if (choice.value !== 'custom') {
      field.value = choice.value;
      field.dispatchEvent(new Event('input'));
      field.dispatchEvent(new Event('change'));
    }
    $('secure_dns_custom').hidden = choice.value !== 'custom';
    if (choice.value === 'custom') field.focus();
  });
  $('secure_dns').addEventListener('change', syncDnsChoice);
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncDnsChoice(); return done; };
}

// Tracking rules: your own file only when chosen.
function syncLinkRules() {
  const choice = $('link_rules');
  if (choice) $('link_rules_own').hidden = choice.value !== 'file';
}
if ($('link_rules')) {
  $('link_rules').addEventListener('change', syncLinkRules);
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncLinkRules(); return done; };
}

// Agents → Spending: ask before a chat passes an amount, and a day's alert
// (the same two as on Agent activity). A chat's "Ask me before it passes an
// amount…" opens Settings here.
let spendingIntent = null;
// And the size a chat passes before its one-time note ("note").
const SPENDING = [['chat_cost_ask', 'chat'], ['day_cost_alert', 'day'], ['long_chat_note', 'note']];
function syncSpending(next) {
  const spending = next?.spending;
  if (!spending || !$('chat_cost_ask')) return;
  for (const [id, kind] of SPENDING) {
    const select = $(id), choices = spending[kind + '_choices'] || [], key = JSON.stringify(choices);
    if (select.dataset.known !== key) {
      select.replaceChildren(...choices.map(([value, label]) => new Option(label, value)));
      select.dataset.known = key;
    }
    if (document.activeElement !== select || select.value === '__other') select.value = spending[kind];
  }
  if (next.intent === 'spending' && spendingIntent !== next.intent_revision) {
    $('spending').scrollIntoView({block: 'start'});
    $('chat_cost_ask').focus();
  }
  spendingIntent = next.intent_revision;
}
if ($('chat_cost_ask')) {
  for (const [id, kind] of SPENDING)
    $(id).addEventListener('change', () => command('spending', {kind, value: $(id).value}));
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncSpending(next); return done; };
}

// Agents → Notes for agents: a plain note for each topic of Steed's guide,
// and one for every topic. The list chooses the note the box shows; the box
// saves when you leave it, and says how much room is left, and when it's full.
let noteTopic = 'everywhere';
function noteRoom() {
  const box = $('agent-note-text'), line = $('agent-note-count');
  const most = state?.agent_notes?.most || box.maxLength, used = box.value.length, full = used >= most;
  line.classList.toggle('warning', full);
  line.textContent = full
    ? steedT("That's the most a note holds: {most} characters.", {most: steedT.number(most)})
    : steedT('{count} of {most} characters', {count: steedT.number(used), most: steedT.number(most)});
}
function showNote() {
  const notes = state?.agent_notes;
  if (!notes) return;
  const box = $('agent-note-text'), chosen = notes.choices.find(([topic]) => topic === noteTopic);
  box.value = notes.notes[noteTopic] || '';
  box.setAttribute('aria-label', steedT('Your note: {topic}', {topic: chosen ? chosen[1] : noteTopic}));
  noteRoom();
}
function syncAgentNotes(next) {
  const notes = next?.agent_notes, select = $('agent_note_topic');
  if (!notes || !select) return;
  const choices = notes.choices.map(([topic, label]) => [topic, notes.notes[topic] ? steedT('{topic} (has a note)', {topic: label}) : label]);
  const key = JSON.stringify(choices);
  if (select.dataset.known !== key) {
    select.replaceChildren(...choices.map(([value, label]) => new Option(label, value)));
    select.dataset.known = key;
  }
  select.value = noteTopic;
  $('agent-note-text').maxLength = notes.most;
  // What you are writing stays as it is until you leave the box.
  if (document.activeElement !== $('agent-note-text')) showNote();
}
if ($('agent_note_topic')) {
  $('agent_note_topic').addEventListener('change', () => { noteTopic = $('agent_note_topic').value; showNote(); });
  $('agent-note-text').addEventListener('input', noteRoom);
  $('agent-note-text').addEventListener('change', () => command('agent_note', {topic: noteTopic, value: $('agent-note-text').value}));
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncAgentNotes(next); return done; };
}

// Agents → Quick jobs: your sidebar agent (the default), or another (a model
// on this computer, or your own endpoint: its address and model, here); what
// happens when a model of yours gives an answer that doesn't fit; and how
// hard they think (as each agent is set, by default).
// A line's details that change with what is chosen (its ⓘ shows when there
// are some).
function moreText(id, text) {
  const more = $(id);
  if (!more) return;
  more.textContent = text ? ' ' + text : '';
  if (more.nextElementSibling?.classList.contains('more-toggle')) more.nextElementSibling.hidden = !text;
}
let quickOwn = false;  // "Your own endpoint…" chosen: its fields show.
let quickUsed = null;  // Its address and model, sent with Use it.
function syncQuickJobs(next) {
  const local = next?.quick_jobs?.local;
  // Your own endpoint, once it is what quick jobs use: its fields close.
  if (quickOwn && quickUsed && local?.chosen && local.address === quickUsed.address
      && local.model === quickUsed.model) quickOwn = false;
  for (const id of ['quick_jobs', 'quick_effort', 'chat_effort', 'chat_replies', 'quick_fallback']) {
    const jobs = id === 'quick_fallback' ? next?.quick_jobs?.local?.fallback : next?.[id], select = $(id);
    if (!jobs || !select) continue;
    const key = JSON.stringify(jobs.choices);
    if (select.dataset.known !== key) {
      select.replaceChildren(...jobs.choices.map(([value, label]) => new Option(label, value)));
      select.dataset.known = key;
    }
    if (id === 'quick_jobs' && quickOwn) select.value = 'local:own';
    else if (document.activeElement !== select) select.value = jobs.value;
  }
  if (!local || !$('quick_local_note')) return;
  $('quick_local_own').hidden = !quickOwn;
  $('quick_fallback_row').hidden = !local.chosen || quickOwn;
  $('quick_local_note').textContent = local.note || '';
  moreText('quick_local_more', local.more);
  $('quick_local_look').disabled = !!local.looking;
  for (const [id, key] of [['quick_local_address', 'address'], ['quick_local_model', 'model']])
    if (document.activeElement !== $(id) && !$(id).value) $(id).value = local[key] || '';
}
if ($('quick_jobs')) {
  for (const id of ['quick_jobs', 'quick_effort', 'chat_effort', 'chat_replies', 'quick_fallback'])
    if ($(id)) $(id).addEventListener('change', () => {
      const value = $(id).value;
      if (id === 'quick_jobs') {
        quickOwn = value === 'local:own';
        if (quickOwn) {
          if (state) syncQuickJobs(state);
          $('quick_local_address').focus();
          return;
        }
      }
      command(id, {value});
    });
  $('quick_local_use').addEventListener('click', () => {
    quickUsed = {address: $('quick_local_address').value.trim().replace(/\/+$/, ''), model: $('quick_local_model').value.trim()};
    command('quick_local', {value: 'use', address: $('quick_local_address').value, model: $('quick_local_model').value});
  });
  $('quick_local_look').addEventListener('click', () => command('quick_local', {value: 'look', address: '', model: ''}));
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncQuickJobs(next); return done; };
}

// Agents → New chats: the agent and model a new chat starts with, what
// Claude Code and Codex bring, the page you're on, when an unused agent stops
// (round 14: their one home, out of the agent sidebar).
const NEW_CHATS = [['new_chat_agent', 'agent'], ['new_chat_model', 'model'], ['new_chat_claude_tools', 'claude_tools'],
  ['new_chat_codex_extras', 'codex_extras'], ['new_chat_page', 'page_offer'], ['new_chat_rest', 'rest'],
  ['new_chat_agent_pages', 'agent_pages'], ['new_chat_agent_pages_most', 'agent_pages_most']];
function syncNewChats(next) {
  const chats = next?.new_chats;
  if (!chats) return;
  // Claude Code's and Codex's rows show when that agent is set up here.
  $('new_chat_claude_row').hidden = !chats.claude_tools;
  $('new_chat_codex_row').hidden = !chats.codex_extras;
  for (const [id, key] of NEW_CHATS) {
    const choice = chats[key], select = $(id);
    if (!select || !choice) continue;
    const known = JSON.stringify(choice.choices);
    if (select.dataset.known !== known) {
      select.replaceChildren(...choice.choices.map(([value, label]) => new Option(label, value)));
      select.dataset.known = known;
    }
    if (document.activeElement !== select || select.value.startsWith('__')) select.value = choice.value;
  }
  // Keep one chat ready: on or off, and the memory it holds.
  if (chats.keep_ready && $('new_chat_ready')) {
    $('new_chat_ready').checked = !!chats.keep_ready.value;
    $('new_chat_ready_note').textContent = chats.keep_ready.note || '';
    moreText('new_chat_ready_more', chats.keep_ready.more);
  }
  $('new_chat_model_row').hidden = (chats.model?.choices || []).length < 2;
  // What the chosen model is for, in plain words ("Fast, for everyday questions.").
  const said = (chats.model?.hints || {})[chats.model?.value || ''] || '';
  $('new_chat_model_hint').textContent = said ? said[0].toUpperCase() + said.slice(1) + '.' : '';
  $('new_chat_model_hint').hidden = !said;
}
if ($('new_chat_agent')) {
  for (const [id, key] of NEW_CHATS)
    $(id).addEventListener('change', () => command('new_chats', {key: key === 'rest' ? 'rest_minutes' : key, value: $(id).value}));
  $('new_chat_ready').addEventListener('change', () => command('new_chats', {key: 'keep_ready', value: $('new_chat_ready').checked ? 'on' : 'off'}));
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncNewChats(next); return done; };
}

// Agents → How much agents ask first: the mode (YOLO asks you first, in
// Steed), with what the chosen one means right below it. The menu always
// shows what is set (or the choice YOLO's confirmation is asking about):
// cancelled, it goes back, even while it still has the keyboard.
function syncAgentMode(next) {
  const mode = next?.agent_mode, select = $('agent_mode');
  if (!mode || !select) return;
  const key = JSON.stringify(mode.choices);
  if (select.dataset.known !== key) {
    select.replaceChildren(...mode.choices.map(([value, label]) => new Option(label, value)));
    select.dataset.known = key;
  }
  const shown = mode.asking || mode.value;
  if (select.value !== shown) select.value = shown;
  const chosen = mode.choices.find(([value]) => value === select.value);
  $('agent_mode_help').textContent = chosen ? chosen[2] : '';
}
if ($('agent_mode')) {
  $('agent_mode').addEventListener('change', () => command('agent_mode', {value: $('agent_mode').value}));
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncAgentMode(next); return done; };
}

// Agents → Agent features: turning it off asks first, in one line, what
// stops (design reviews, 2026-12-02); watches and automations that keep
// running without an agent can be paused with it, in the same question.
function agentsOff(open) {
  const box = $('agents-off');
  box.hidden = !open;
  document.querySelector('.settings-shell').inert = open || !!state?.review;
  if (!open) return;
  const off = state?.agent_off || {paused: 0, others: []}, paused = off.paused;
  text('agents-off-said', paused ? steedT.n('The sidebar, Ask agent, @ questions and errands go away, and the watch or automation that uses an agent pauses. Nothing is deleted.', 'The sidebar, Ask agent, @ questions and errands go away, and the {n} watches and automations that use an agent pause. Nothing is deleted.', paused)
    : steedT('The sidebar, Ask agent, @ questions and errands go away. Nothing is deleted.'));
  const others = off.others || [];
  show('agents-off-also-row', others.length > 0);
  text('agents-off-also-label', steedT.n("Also pause the one that doesn't use an agent", "Also pause the {n} that don't use an agent", others.length));
  const named = others.slice(0, 5).join(', ');
  text('agents-off-also-names', others.length > 5 ? steedT('{names} and {n} more', {names: named, n: steedT.number(others.length - 5)}) : named);
  $('agents-off-also').checked = false;
  $('agents-off-keep').focus();
}
$('agent_features').addEventListener('click', event => {
  // On, a click (or Space) asks before it goes off: the box has already
  // changed when its click is heard, and preventDefault puts it back.
  if ($('agent_features').checked) return;
  event.preventDefault(); agentsOff(true);
});
$('agents-off-keep').addEventListener('click', () => { agentsOff(false); $('agent_features').focus(); });
$('agents-off-confirm').addEventListener('click', () => {
  const also = $('agents-off-also').checked;
  agentsOff(false);
  tickFor = {field: $('agent_features'), sequence: sequence + 1};
  command('agent_features_off', {also});
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('agents-off').hidden) { event.preventDefault(); $('agents-off-keep').click(); }
});
// Sharing Global's sign-ins: when Steed starts only matters while sharing.
function syncSharing() {
  const mode = $('global_cookie_sharing_mode');
  if (mode) $('sharing_startup_row').hidden = mode.value === 'off';
}
if ($('global_cookie_sharing_mode')) {
  $('global_cookie_sharing_mode').addEventListener('change', syncSharing);
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncSharing(); return done; };
}
// Privacy → Private browsing: the line under the choice says what it does.
function syncIncognito() {
  const mode = $('incognito_mode'), line = $('incognito_mode_line');
  if (mode && line) line.textContent = line.dataset[mode.value] || line.dataset.fresh;
}
if ($('incognito_mode')) {
  $('incognito_mode').addEventListener('change', syncIncognito);
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncIncognito(); return done; };
}
// Forget private profile now: while the private profile is offered, and on
// once there is one to forget.
if ($('forget_private')) {
  const render = window.steedUI.render;
  window.steedUI.render = next => {
    const done = render(next);
    const button = $('forget_private');
    // Offered, or kept from when it was (until Steed quits).
    button.hidden = !(next.private_offered || next.private_made);
    button.dataset.unavailable = String(!next.private_made);
    button.disabled = busy !== null || !next.private_made;
    // Greyed, it says why (it was greyed with no word: the walk after round 20).
    button.title = next.private_made
      ? steedT('Closes its windows and forgets its sign-ins and site data now.')
      : steedT('Nothing to forget: the private profile is made when you open its first window.');
    // Private profile: Bring in extensions from your profiles… while it is offered.
    $('private_extensions').hidden = !(next.private_offered && next.private_bring_in);
    return done;
  };
}

// Search settings by their words, across every section. Matching settings
// show in their sections, still working; a section's name opens it, and
// Enter opens the first match's section at it. Choosing a section ends it.
const searchBox = $('settings-search');
let query = '', found = null;
const opened = new Set();  // Advanced sections opened to show a match.
const plain = text => text.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
function says(node, terms) {
  const extra = [node, ...node.querySelectorAll('[data-keywords], [placeholder]')]
    .map(n => (n.dataset?.keywords || '') + ' ' + (n.placeholder || '')).join(' ');
  const text = plain(node.textContent + ' ' + extra);
  return terms.every(term => text.includes(term));
}
function miss(node, missing) { node.classList.toggle('search-miss', missing); }
function applySearch() {
  const terms = plain(query).split(/\s+/).filter(Boolean);
  const searching = terms.length > 0;
  document.body.classList.toggle('searching', searching);
  for (const node of document.querySelectorAll('.search-miss, .search-first')) node.classList.remove('search-miss', 'search-first');
  if (!searching) { for (const details of opened) details.open = false; opened.clear(); }
  let first = null;
  for (const panel of document.querySelectorAll('[data-panel]')) {
    if (!searching) { panel.hidden = !state || panel.dataset.panel !== state.section; continue; }
    let any = false;
    for (const child of panel.children) {
      if (child.classList.contains('section-heading')) continue;
      if (child.classList.contains('settings-card')) {
        // A card of many switches shows just the ones that match.
        const rows = [...child.querySelectorAll(':scope > .toggle-row')];
        const hits = rows.filter(row => says(row, terms));
        if (rows.length > 1 && hits.length) {
          for (const part of child.children) miss(part, !hits.includes(part));
          hits[0].classList.add('search-first');
        }
        const shown = hits.length > 0 || says(child, terms);
        miss(child, !shown);
        if (shown && child.tagName === 'DETAILS' && !child.open) { child.open = true; opened.add(child); }
        // A card's More options open when the words found are in them.
        for (const more of shown ? child.querySelectorAll('details.card-more:not([open])') : [])
          if (says(more, terms)) { more.open = true; opened.add(more); }
        if (shown) { any = true; first = first || child; }
      } else if (child.classList.contains('most-used')) {
        miss(child, true);  // The same pages are found in their own groups.
      } else if (child.classList.contains('directory')) {
        let some = false;
        for (const item of child.children) {
          const shown = says(item, terms);
          miss(item, !shown);
          if (shown) { some = true; first = first || item; }
        }
        miss(child, !some); any = any || some;
      } else if (!child.matches('h3.directory-group')) {
        miss(child, true);
      }
    }
    // A group's heading only over settings shown under it.
    let heading = null, shownUnder = false;
    const close = () => { if (heading) miss(heading, !shownUnder); };
    for (const child of panel.children) {
      if (child.matches('h3.directory-group')) { close(); heading = child; shownUnder = false; }
      else if (!child.classList.contains('section-heading') && !child.classList.contains('search-miss')) shownUnder = true;
    }
    close();
    panel.hidden = !any;
  }
  const none = searching && !first;
  $('search-none').hidden = !none;
  $('search-none').textContent = none ? steedT("No settings match “{words}”. Try other words, or All pages for Steed's other pages.", {words: query.trim()}) : '';
  return first;
}
function openAt(node) {
  const panel = node.closest('[data-panel]');
  if (!panel) return;
  query = ''; searchBox.value = ''; found = node;
  opened.delete(node.closest('details'));  // It stays open to be seen.
  applySearch();
  command('navigate', {section: panel.dataset.panel});
}
searchBox.addEventListener('input', () => { query = searchBox.value; applySearch(); $('settings-content').scrollTop = 0; });
searchBox.addEventListener('keydown', event => {
  if (event.key === 'Enter') { const first = applySearch(); if (first) { event.preventDefault(); openAt(first); } }
  else if (event.key === 'Escape' && searchBox.value) { event.preventDefault(); event.stopPropagation(); searchBox.value = query = ''; applySearch(); }
});
document.addEventListener('click', event => {
  const heading = event.target.closest('.section-heading h2');
  if (heading && document.body.classList.contains('searching')) openAt(heading);
  else if (event.target.closest('button[data-section]') && query) { searchBox.value = query = ''; applySearch(); }
}, true);
{
  const render = window.steedUI.render;
  let section = null;
  window.steedUI.render = next => {
    // Settings opened at a section (New Profile…, a link from another page)
    // shows that section, not the results of an earlier search.
    if (section !== null && section !== next.intent_revision && query) { query = ''; searchBox.value = ''; applySearch(); }
    section = next.intent_revision;
    const done = render(next);
    applySearch();
    if (found && found.closest('[data-panel]')?.dataset.panel === next.section) {
      const node = found; found = null;
      requestAnimationFrame(() => {
        node.scrollIntoView({block: 'center'});
        node.classList.add('found');
        setTimeout(() => node.classList.remove('found'), 1600);
      });
    }
    return done;
  };
}
