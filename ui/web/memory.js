const $ = id => document.getElementById(id);
let state = null, bridge = null, sequence = 0, context = null, busy = false, editing = false;
function command(action, extra = {}) {
  if (!bridge || !state || busy) return;
  busy = true;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, ...extra}));
}
function stat(value, label) {
  const box = document.createElement('div'), strong = document.createElement('strong'), span = document.createElement('span');
  box.className = 'stat'; strong.textContent = value; span.textContent = label; box.append(strong, span); return box;
}
function usage(data) {
  const target = $('usage'); target.replaceChildren();
  if (!data || !data.available) { target.append(stat('—', 'Memory figures are only shown on Linux')); return; }
  const part = name => (data.parts || {})[name] || {count: 0, mb: 0};
  const count = (n, one, many) => n + ' ' + (n === 1 ? one : many);
  const tabs = data.tabs, helpers = data.inspectors;
  const pages = part('pages'), engine = part('engine'), programs = part('programs'), background = part('background');
  // The parts add up to the total: each process counts its share of what
  // processes share (PSS), not all of it.
  target.append(stat(data.total_mb + ' MB', 'Steed in total, with what it started'),
    // Qt WebEngine draws every page in Steed's own process (no GPU process).
    stat(part('steed').mb + ' MB', 'Steed itself: the app, its browser core and drawing pages'),
    stat(pages.mb + ' MB', 'Web pages and Steed\'s own pages, in ' + count(pages.count, 'process', 'processes')));
  // Page processes with no page: a site's service worker keeps its process,
  // and what its tab used, for up to a minute after the tab has gone.
  if (background.count) target.append(stat(background.mb + ' MB', 'Sites\' and extensions\' background work, without a tab, in ' + count(background.count, 'process', 'processes') + ': a site\'s ends within a minute of its last tab'));
  if (engine.count) target.append(stat(engine.mb + ' MB', 'Browser helpers, in ' + count(engine.count, 'process', 'processes')));
  if (programs.count) target.append(stat(programs.mb + ' MB', (data.programs || []).join(', ') + ': ' + count(programs.count, 'program', 'programs') + ' Steed started'));
  target.append(
    stat(count(tabs.active, 'tab', 'tabs') + ' running', tabs.frozen + ' frozen and ' + tabs.unloaded + ' unloaded to save memory'),
    // Sign-in sharing, and what its hidden helpers (cookie_snapshot) do now:
    // with sharing off they only read cookies for the cookie list.
    sharingStat(state.sharing || {}, helpers),
    stat(state.pressure.available === null ? '—' : state.pressure.available + '%', 'Of this computer\'s memory free'));
}
function sharingStat(sharing, helpers) {
  const count = (n, one, many) => n + ' ' + (n === 1 ? one : many);
  const resting = helpers.total - helpers.awake;
  const work = helpers.total ? count(helpers.total, 'helper', 'helpers') + ' (' + (helpers.awake ? helpers.awake + ' working' : '') + (helpers.awake && resting ? ', ' : '') + (resting ? resting + ' resting' : '') + ')' : '';
  let label;
  if (sharing.on) label = 'Copying Global\'s sign-ins (cookies, not passwords) to your other profiles' + (work ? ': ' + work : '');
  else if (!sharing.mode_off && !sharing.profiles) label = 'On, but there is no other profile to copy Global\'s sign-ins to';
  else label = 'Off: each profile keeps its own sign-ins' + (work ? '. ' + work + (helpers.total === 1 ? ' reads' : ' read') + ' stored cookies for the cookie list' : '');
  return stat(sharing.on ? 'On' : 'Off', 'Sign-in sharing · ' + label);
}
// The tabs using the most memory, heaviest first, each with Unload.
function heavy(data) {
  const target = $('heavy'); target.replaceChildren();
  const groups = (data && data.available && data.heavy) || [];
  $('heavy-heading').hidden = !groups.length;
  for (const group of groups) {
    const item = document.createElement('li'), name = document.createElement('span'), size = document.createElement('strong');
    name.className = 'names'; name.textContent = group.names.join(', '); name.title = group.names.join('\n');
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
    const row = document.createElement('div'), text = document.createElement('div'), heading = document.createElement('label');
    const help = document.createElement('p'), presets = document.createElement('p'), select = document.createElement('select');
    row.className = 'option'; heading.htmlFor = 'opt-' + option.key; heading.textContent = option.label; help.textContent = option.help;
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
    text.append(heading, help, presets); row.append(text, select); target.append(row);
  }
}
function modes() {
  const target = $('modes'); target.replaceChildren();
  for (const mode of state.modes) {
    const button = document.createElement('button');
    button.textContent = mode.label; button.setAttribute('role', 'radio');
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
