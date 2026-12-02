const $ = id => document.getElementById(id);
let bridge = null, state = null, context = null, sequence = 0, version = 0, busy = null;
let profilesKey = null, renameTarget = null, lastIntent = null, reviewId = null;
// Each change is saved as you make it, and a short check beside it says so
// (design reviews, 2026-12-02: the ~10 px "Saved." bar at the foot is gone);
// what a profile action did shows in a toast.
let tickFor = null, noticeShown = null;
const fields = [...document.querySelectorAll('[data-pref]')];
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
    if (profile.name === 'global') { name.className = 'term'; name.title = 'Global is the profile Steed comes with.'; }
    for (const [label, on, extra] of [['Current', profile.current, 'current'], ['Startup', profile.default, ''], ['Session only', profile.private, '']]) {
      if (!on) continue; const badge = document.createElement('span'); badge.className = 'badge ' + extra; badge.textContent = label; header.append(badge);
    }
    const help = document.createElement('p'); help.className = 'help'; help.textContent = profile.reason || 'Separate accounts, cookies and saved tabs.';
    const buttons = document.createElement('div'); buttons.className = 'inline-actions';
    for (const [label, action, allowed] of [['Switch', 'switch', !profile.current], ['New window', 'open_window', true], ['Rename', 'rename_form', profile.can_mutate], ['Delete', 'archive', profile.can_mutate]]) {
      const button = document.createElement('button'); button.textContent = label; button.dataset.action = action; button.dataset.profile = profile.id; button.dataset.unavailable = String(!allowed); button.disabled = !allowed; buttons.append(button);
    }
    row.append(header, help, buttons); list.append(row);
  }
  const selected = $('default_profile').value;
  $('default_profile').replaceChildren(...profiles.filter(p => !p.private).map(p => new Option(p.label, p.name)));
  if (!profiles.length) $('default_profile').append(new Option(state.preferences.default_profile, state.preferences.default_profile));
  $('default_profile').value = selected;
  if (renameTarget && !profiles.some(p => p.id === renameTarget && p.can_mutate)) { renameTarget = null; show('rename-form', false); }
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
  for (const button of document.querySelectorAll('[data-section]')) {
    if (button.dataset.section === next.section) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
  }
  renderProfiles(next.profiles);
  if (switched || next.draft_version >= version) {
    for (const field of fields) {
      const value = next.preferences[field.dataset.pref];
      if (field.type === 'checkbox') field.checked = value;
      else if (field.value !== value) field.value = value;
    }
    version = next.draft_version;
  }
  if ($('tab_position') && document.activeElement !== $('tab_position')) $('tab_position').value = next.tab_position;
  if ($('density') && next.density) $('density').value = next.density;
  if ($('browser_colours') && document.activeElement !== $('browser_colours')) $('browser_colours').value = next.browser_colours;
  if ($('browser_colours')) $('browser_colours').disabled = next.private;
  accent(next.accent);
  scopeBadges(next);
  if ($('bookmarks_bar_mode') && document.activeElement !== $('bookmarks_bar_mode')) $('bookmarks_bar_mode').value = next.bookmarks_bar;
  text('default-status', next.default_browser ? 'Steed opens links from other apps.' : 'Open links from other apps in Steed.');
  $('make-default').hidden = !!next.default_browser;
  show('error', !!next.error); text('error', next.error);
  said(next);
  show('external', next.external_changes); show('private', next.private);
  text('effective-ua', next.effective_ua || 'The engine default is used when no override is set.');
  text('ua-warning', next.ua_warning); $('ua-warning').hidden = !next.ua_warning;
  text('profile-intent', {rename: 'Choose an inactive profile below, then select Rename.', archive: 'Choose an inactive profile below, then select Delete. Its data is kept, so it can be recovered.', switch: 'Switch here or use the Profile quick-switch shortcuts.'}[next.intent] || '');
  for (const b of document.querySelectorAll('[data-destination]')) b.dataset.unavailable = String(!next.window_links);
  for (const id of ['create-profile', 'create-profile-here']) $(id).dataset.unavailable = String(!next.profiles_available);
  // Each profile has its own extensions: a new one can start with these.
  const extensions = next.extensions || [];
  show('new-profile-extensions-row', extensions.length > 0);
  text('new-profile-extensions-names', extensions.length ? extensions.join(', ') + ". Each profile has its own extensions; their settings stay in this one." : '');
  $('customize-newtab').dataset.unavailable = String(!next.window_links || next.private);
  if (switched) { renameTarget = null; show('rename-form', false); }
  show('review-overlay', !!next.review);
  document.querySelector('.settings-shell').inert = !!next.review;
  if (next.review) {
    const rename = next.review.kind === 'rename';
    text('review-title', rename ? `Rename “${next.review.source}”?` : `Delete “${next.review.source}”?`);
    text('review-description', rename ? `The new name will be “${next.review.name}”. This keeps the profile's browsing data and existing identity.` : 'It leaves your profiles at once. Its data (history, cookies, passwords, extensions) is kept: its folder moves to deleted_profiles in Steed\'s data folder, so it can be recovered. Other profiles are not touched.');
    text('confirm-review', rename ? 'Rename profile' : 'Delete profile');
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
  if (field.id.startsWith('new-profile') || field.closest('#profile-list, #rename-form')) return;
  marking = true; queueMicrotask(() => { marking = false; });
  tickFor = {field, sequence: sequence + 1};
}, true);
function said(next) {
  const notice = next.notice || '', key = next.ack + '|' + notice;
  if (!notice || next.error || key === noticeShown) return;
  noticeShown = key;
  if (!notice.startsWith('Saved')) { window.steedControls?.toast(notice); return; }
  // "Saved. New chats start with it.": the rest when you point at the check.
  if (tickFor && next.ack >= tickFor.sequence) {
    window.steedControls?.saved(tickFor.field, 'Saved', notice === 'Saved.' ? '' : notice);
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
function scopeBadges(next) {
  if (!next.scopes || !window.steedControls?.scope) return;
  for (const field of document.querySelectorAll('[data-panel] :is(select, input[data-pref], input[role=switch])')) {
    if (field.id.startsWith('new-profile') || field.closest('#profile-list, #rename-form')) continue;
    const kind = field.dataset.scope === 'profile' ? 'this' : 'every';
    const name = field.closest('.toggle-row')?.querySelector('strong') || field.labels?.[0];
    window.steedControls.scope(name, kind, next.scopes[kind]);
  }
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

// A setting's details: behind a small More after its line, opened with a
// click (never by pointing at it). Its label is drawn by CSS, so searching
// and the line's text never count it.
for (const more of document.querySelectorAll('.more')) {
  const toggle = document.createElement('button');
  toggle.type = 'button'; toggle.className = 'more-toggle';
  toggle.setAttribute('aria-expanded', 'false'); toggle.setAttribute('aria-label', 'More about this');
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
    item.className = 'keyword'; key.textContent = keyword;
    item.append(key, document.createTextNode(' ' + name + (yours ? ' (yours)' : '')));
    list.append(item);
  }
  if (!next.search_keywords.length) list.textContent = 'None yet.';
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
    off: 'Off: your network can see which sites you look up.',
    automatic: "Your network can't see or change which sites you look up, unless the provider can't be reached.",
    strict: "Your network can't see or change which sites you look up.",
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

// Agents → Quick jobs: your sidebar agent (the default), or another; and how
// hard they think (as each agent is set, by default).
function syncQuickJobs(next) {
  for (const id of ['quick_jobs', 'quick_effort', 'chat_effort', 'chat_replies']) {
    const jobs = next?.[id], select = $(id);
    if (!jobs || !select) continue;
    const key = JSON.stringify(jobs.choices);
    if (select.dataset.known !== key) {
      select.replaceChildren(...jobs.choices.map(([value, label]) => new Option(label, value)));
      select.dataset.known = key;
    }
    if (document.activeElement !== select) select.value = jobs.value;
  }
}
if ($('quick_jobs')) {
  for (const id of ['quick_jobs', 'quick_effort', 'chat_effort', 'chat_replies'])
    if ($(id)) $(id).addEventListener('change', () => command(id, {value: $(id).value}));
  const render = window.steedUI.render;
  window.steedUI.render = next => { const done = render(next); syncQuickJobs(next); return done; };
}

// Agents → New chats: the agent and model a new chat starts with, what
// Claude Code and Codex bring, the page you're on, when an unused agent stops
// (round 14: their one home, out of the agent sidebar).
const NEW_CHATS = [['new_chat_agent', 'agent'], ['new_chat_model', 'model'], ['new_chat_claude_tools', 'claude_tools'],
  ['new_chat_codex_extras', 'codex_extras'], ['new_chat_page', 'page_offer'], ['new_chat_rest', 'rest']];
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
  $('new_chat_model_row').hidden = (chats.model?.choices || []).length < 2;
  // What the chosen model is for, in plain words ("Fast, for everyday questions.").
  const said = (chats.model?.hints || {})[chats.model?.value || ''] || '';
  $('new_chat_model_hint').textContent = said ? said[0].toUpperCase() + said.slice(1) + '.' : '';
  $('new_chat_model_hint').hidden = !said;
}
if ($('new_chat_agent')) {
  for (const [id, key] of NEW_CHATS)
    $(id).addEventListener('change', () => command('new_chats', {key: key === 'rest' ? 'rest_minutes' : key, value: $(id).value}));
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
  $('search-none').textContent = none ? `No settings match “${query.trim()}”. Try other words, or Everything for Steed's other pages.` : '';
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
