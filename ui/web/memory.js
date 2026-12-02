const $ = id => document.getElementById(id);
let state = null, bridge = null, sequence = 0, context = null, busy = false, editing = false;
function command(action, extra = {}) {
  if (!bridge || !state || busy) return;
  busy = true;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, ...extra}));
}
// One short line per figure; what it counts opens on click (and stays open
// through the page's refreshes).
const opened = new Set();
// "Global" says which profile it is when you point at it (it puzzled people:
// round 11); the rest stays text.
function withGlobal(text) {
  return String(text).split(/(Global)/).filter(Boolean).map(part => {
    if (part !== 'Global') return part;
    const term = document.createElement('span');
    term.className = 'term'; term.textContent = part; term.title = 'The profile Steed starts with';
    return term;
  });
}
function stat(key, value, label, details) {
  const strong = document.createElement('strong'), span = document.createElement('span');
  strong.textContent = value; span.append(...[].concat(label));
  if (!details) {
    const box = document.createElement('div'); box.className = 'stat'; box.append(strong, span); return box;
  }
  const box = document.createElement('details'), summary = document.createElement('summary'), more = document.createElement('p');
  box.className = 'stat'; box.dataset.key = key; summary.append(strong, span); more.textContent = details;
  box.append(summary, more); box.open = opened.has(key);
  box.addEventListener('toggle', () => { if (box.open) opened.add(key); else opened.delete(key); });
  return box;
}
function usage(data) {
  const target = $('usage'); target.replaceChildren();
  if (!data || !data.available) { target.append(stat('none', '—', 'Memory figures are only shown on Linux')); return; }
  const part = name => (data.parts || {})[name] || {count: 0, mb: 0};
  const count = (n, one, many) => n + ' ' + (n === 1 ? one : many);
  const tabs = data.tabs, helpers = data.inspectors;
  const pages = part('pages'), engine = part('engine'), programs = part('programs'), background = part('background');
  // The parts add up to the total: each process counts its share of what
  // processes share (PSS), not all of it.
  target.append(stat('total', data.total_mb + ' MB', 'Steed in total',
      'Everything Steed runs, with the programs it started. The figures beside it add up to this: memory Steed\'s processes share is split between them.'),
    // Qt WebEngine draws every page in Steed's own process (no GPU process).
    stat('steed', part('steed').mb + ' MB', 'Steed itself', 'The app, its browser core and drawing every page.'),
    stat('pages', pages.mb + ' MB', 'Web pages', 'Web pages and Steed\'s own pages, in ' + count(pages.count, 'process', 'processes') + '. Tabs of one site may share a process.'));
  // Page processes with no page: a site's service worker keeps its process,
  // and what its tab used, for up to a minute after its last tab closed (an
  // unloaded last tab's ends at once: memory_modes.end_leftovers).
  if (background.count) target.append(stat('background', background.mb + ' MB', 'Background work', 'Sites\' and extensions\' background work without a tab, in ' + count(background.count, 'process', 'processes') + '. Unloading a site\'s last tab ends its work at once; after closing it, it ends within a minute.'));
  if (engine.count) target.append(stat('engine', engine.mb + ' MB', 'Browser helpers', 'The web engine\'s helpers, in ' + count(engine.count, 'process', 'processes') + '.'));
  if (programs.count) target.append(stat('programs', programs.mb + ' MB', (data.programs || []).join(', '), count(programs.count, 'program', 'programs') + ' Steed started.'));
  // Every tab once, then how many run, are frozen and are unloaded, so the
  // parts add up to it ("11 tabs running" over "10 frozen · 1 unloaded" read
  // as if frozen tabs ran too: power, round 11).
  const all = tabs.active + tabs.frozen + tabs.unloaded;
  const states = [[tabs.active, 'running'], [tabs.frozen, 'frozen'], [tabs.unloaded, 'unloaded']].filter(([n]) => n);
  const split = states.length === 1 && tabs.active ? (all === 1 ? 'running' : 'all running') : states.map(([n, word]) => n + ' ' + word).join(' · ');
  target.append(
    stat('tabs', count(all, 'tab', 'tabs'), split,
      'Running: loaded and working. Frozen: paused in the background but still in memory; it comes back at once when you select it. Unloaded: closed to free its memory; the page loads again when you select it.'),
    // Sign-in sharing, and what its hidden helpers (cookie_snapshot) do now:
    // with sharing off they only read cookies for the cookie list.
    sharingStat(state.sharing || {}, helpers),
    stat('free', state.pressure.available === null ? '—' : state.pressure.available + '%', 'Of this computer\'s memory free',
      'When it runs low (below 10%), Steed can switch to Memory saver until it recovers: see the last setting below.'));
}
function sharingStat(sharing, helpers) {
  const count = (n, one, many) => n + ' ' + (n === 1 ? one : many);
  const resting = helpers.total - helpers.awake;
  const work = helpers.total === 1 ? '1 helper, ' + (helpers.awake ? 'working,' : 'resting,')
    : helpers.total ? helpers.total + ' helpers (' + [helpers.awake && helpers.awake + ' working', resting && resting + ' resting'].filter(Boolean).join(', ') + ')' : '';
  let details;
  if (sharing.on) details = 'Copying Global\'s sign-ins (cookies, not passwords) to your other profiles' + (work ? ': ' + work.replace(/,$/, '') + '.' : '.');
  else if (!sharing.mode_off && !sharing.profiles) details = 'On, but there is no other profile to copy Global\'s sign-ins to.';
  else details = 'Each profile keeps its own sign-ins: nothing is copied.' + (work ? ' ' + work + (helpers.total === 1 ? ' reads' : ' read') + ' stored cookies for the cookie list.' : '');
  // What it shares, not only its name ("Sign-in sharing" read as jargon).
  return stat('sharing', sharing.on ? 'On' : 'Off', withGlobal('Global\'s sign-ins in your other profiles'), 'Sign-in sharing. ' + details + ' Settings → Privacy & security changes it.');
}
// The tabs using the most memory, heaviest first, each with Unload.
function heavy(data) {
  const target = $('heavy'); target.replaceChildren();
  const groups = (data && data.available && data.heavy) || [];
  $('heavy-heading').hidden = !groups.length;
  for (const group of groups) {
    const item = document.createElement('li'), name = document.createElement('span'), size = document.createElement('strong');
    name.className = 'names'; name.textContent = group.names.join(', '); name.title = group.names.join('\n');
    // With windows of more than one profile open, which one the tab is in.
    if (data.profiles > 1 && group.profile) {
      const profile = document.createElement('small'); profile.className = 'profile'; profile.textContent = group.profile;
      if (group.profile === 'Global') profile.title = 'The profile Steed starts with';
      name.prepend(profile, ' ');
      name.title = group.profile + ': ' + name.title;
    }
    // Being unloaded (the site saves its state first): its figure is about to go.
    size.textContent = group.unloading ? 'Unloading…' : group.mb + ' MB';
    item.append(name, size);
    if (group.unload) {
      const button = document.createElement('button');
      button.textContent = 'Unload'; button.setAttribute('aria-label', 'Unload ' + group.names.join(', '));
      button.onclick = () => command('unload', {pid: group.pid});
      item.append(button);
    } else item.append(document.createElement('span'));
    target.append(item);
  }
}
function label(option, value) {
  const choice = option.choices.find(c => JSON.stringify(c.value) === JSON.stringify(value));
  return choice ? choice.label : String(value);
}
function options() {
  if (editing) return;
  const target = $('options'); target.replaceChildren();
  for (const option of state.options) {
    // One line each, the setting and its choice; what it does opens on click.
    const row = document.createElement('div'), text = document.createElement('details'), heading = document.createElement('summary');
    const help = document.createElement('p'), presets = document.createElement('p'), select = document.createElement('select');
    row.className = 'option'; text.className = 'about'; heading.id = 'label-' + option.key; heading.textContent = option.label; help.textContent = option.help;
    const key = 'option-' + option.key;
    text.open = opened.has(key);
    text.addEventListener('toggle', () => { if (text.open) opened.add(key); else opened.delete(key); });
    select.setAttribute('aria-labelledby', heading.id);
    presets.className = 'presets';
    presets.textContent = option.presets
      ? state.modes.map(m => m.label + ': ' + label(option, option.presets[m.id])).join(' · ')
      : 'The modes above leave this as you set it.';
    select.id = 'opt-' + option.key;
    option.choices.forEach((choice, index) => {
      const item = document.createElement('option'); item.value = String(index); item.textContent = choice.label;
      if (JSON.stringify(choice.value) === JSON.stringify(option.value)) item.selected = true;
      select.append(item);
    });
    select.addEventListener('focus', () => { editing = true; });
    select.addEventListener('blur', () => { editing = false; });
    select.addEventListener('change', () => { editing = false; command('set', {key: option.key, value: option.choices[Number(select.value)].value}); });
    text.append(heading, help, presets); row.append(text, select);
    // A group's one plain line, above its first setting.
    if (option.intro) {
      const intro = document.createElement('p'); intro.className = 'option-intro'; intro.append(...withGlobal(option.intro));
      target.append(intro);
    }
    target.append(row);
  }
}
function modes() {
  const target = $('modes'); target.replaceChildren();
  for (const mode of state.modes) {
    const button = document.createElement('button'), about = document.createElement('small');
    // Each mode says what it does to background tabs before you choose it.
    about.textContent = mode.about;
    button.append(mode.label, about); button.setAttribute('role', 'radio');
    button.setAttribute('aria-checked', String(state.mode === mode.id));
    button.onclick = () => command('mode', {mode: mode.id});
    target.append(button);
  }
  $('custom').hidden = state.mode !== 'custom';
}
window.steedUI = {render(next) {
  state = next;
  if (context !== next.context) { context = next.context; sequence = 0; }
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  for (const key of ['error', 'notice']) { $(key).textContent = next[key]; $(key).hidden = !next[key]; }
  if (next.ack >= sequence) busy = false;
  const pressure = next.pressure;
  $('pressure').hidden = !pressure.low;
  $('pressure').textContent = pressure.saver_active
    ? `This computer is low on memory (${pressure.available}% available). Steed is using Memory saver until it recovers; your settings are unchanged.`
    : `This computer is low on memory (${pressure.available}% available). Automatic Memory saver is off.`;
  $('schedule').textContent = next.schedule || '';
  modes(); usage(next.usage); heavy(next.usage); options();
  $('free').disabled = busy;
  return true;
}};
$('free').onclick = () => command('free');
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
