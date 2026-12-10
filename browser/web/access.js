const $ = id => document.getElementById(id);
let state = null, bridge = null, sequence = 0, context = null, busy = false, editing = false;
function command(action, extra = {}) {
  if (!bridge || !state || busy) return;
  busy = true;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, sequence: ++sequence, action, ...extra}));
}
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function area(data) {
  const section = element('section'); section.setAttribute('aria-labelledby', 'area-' + data.id);
  const heading = element('h2', '', data.title); heading.id = 'area-' + data.id;
  const axis = element('div', 'axis'); axis.setAttribute('role', 'radiogroup'); axis.setAttribute('aria-label', data.title + ' preset');
  for (const preset of state.presets) {
    const button = element('button', '', preset.label);
    button.setAttribute('role', 'radio'); button.setAttribute('aria-checked', String(data.preset === preset.id));
    button.onclick = () => command('preset', {area: data.id, preset: preset.id});
    axis.append(button);
  }
  const ends = element('p', 'axis-ends'); ends.append(element('span', '', 'Most private'), element('span', '', 'Fewest prompts'));
  const custom = element('p', 'hint', 'Custom: these settings differ from every preset.'); custom.hidden = data.preset !== 'custom';
  section.append(heading, element('p', 'area-text', data.text), axis, ends, custom);
  // Agents: whether Codex and Claude Code search the web themselves.
  for (const key of ['own_search']) {
    const choice = data[key];
    if (!choice) continue;
    const row = element('div', 'option'), text = element('div'), label = element('label', '', choice.label), select = element('select');
    label.htmlFor = 'choice-' + key; select.id = label.htmlFor;
    for (const item of choice.choices) {
      const option = element('option', '', item.label); option.value = item.id;
      option.selected = item.id === choice.value; select.append(option);
    }
    select.addEventListener('focus', () => { editing = true; });
    select.addEventListener('blur', () => { editing = false; });
    select.addEventListener('change', () => { editing = false; command(key, {value: select.value}); });
    text.append(label, element('p', '', choice.help)); row.append(text, select); section.append(row);
  }
  for (const capability of data.capabilities) {
    const row = element('div', 'option'), text = element('div'), label = element('label', '', capability.label), select = element('select');
    label.htmlFor = 'cap-' + data.id + '-' + capability.id; select.id = label.htmlFor;
    for (const policy of state.policies) {
      const option = element('option', '', policy.label); option.value = policy.id;
      option.selected = policy.id === capability.policy; select.append(option);
    }
    select.addEventListener('focus', () => { editing = true; });
    select.addEventListener('blur', () => { editing = false; });
    select.addEventListener('change', () => { editing = false; command('set', {area: data.id, capability: capability.id, policy: select.value}); });
    text.append(label, element('p', '', capability.help)); row.append(text, select); section.append(row);
  }
  return section;
}
function modes() {
  const group = $('modes');
  group.replaceChildren(...state.modes.map(mode => {
    const button = element('button', '', mode.label);
    button.type = 'button';
    button.setAttribute('role', 'radio'); button.setAttribute('aria-checked', String(state.mode === mode.id));
    button.title = mode.help;
    button.onclick = () => command('mode', {value: mode.id});
    return button;
  }));
  const chosen = state.modes.find(mode => mode.id === state.mode);
  $('mode-help').textContent = chosen ? chosen.help : '';
}
function ruleSelect(value) {
  const select = element('select');
  for (const rule of state.site_rules) {
    const option = element('option', '', rule.label); option.value = rule.id;
    option.selected = rule.id === value; select.append(option);
  }
  select.addEventListener('focus', () => { editing = true; });
  select.addEventListener('blur', () => { editing = false; });
  return select;
}
function siteRow(entry) {
  const row = element('div', 'option site-row'), text = element('div');
  const label = element('label', '', entry.site.startsWith('*') ? 'Sites with “' + entry.site.replaceAll('*', '') + '” in their name' : entry.site);
  if (entry.starter) label.append(element('span', 'starter', 'starter list'));
  const select = ruleSelect(entry.rule);
  select.setAttribute('aria-label', 'Rule for ' + entry.site);
  select.addEventListener('change', () => { editing = false; command('site_rule', {site: entry.site, rule: select.value}); });
  const remove = element('button', '', 'Remove'); remove.type = 'button';
  remove.setAttribute('aria-label', 'Remove ' + entry.site);
  remove.onclick = () => command('site_remove', {site: entry.site});
  const actions = element('div', 'site-actions'); actions.append(select, remove);
  text.append(label); row.append(text, actions);
  return row;
}
// Your own sites first; the starter list folded away under one line.
let startersOpen = false;
function sites() {
  const own = state.sites.filter(entry => !entry.starter), starters = state.sites.filter(entry => entry.starter);
  const parts = own.map(siteRow);
  if (starters.length) {
    const fold = element('details', 'starters'), summary = element('summary', '', `Starter list: ${starters.length} sites that ask every time (banking, payments, health, email, passwords)`);
    fold.open = startersOpen;
    fold.addEventListener('toggle', () => { startersOpen = fold.open; });
    fold.append(summary, ...starters.map(siteRow));
    parts.push(fold);
  }
  $('sites').replaceChildren(...parts);
  $('clear-starters').hidden = !starters.length;
  if (!$('new-rule').options.length) {
    for (const rule of state.site_rules) $('new-rule').append(new Option(rule.label, rule.id));
    $('new-rule').value = 'ask';
  }
}
$('add-site').onclick = () => {
  const site = $('new-site').value.trim();
  if (!site) return;
  command('site_rule', {site, rule: $('new-rule').value || 'ask'});
  $('new-site').value = '';
};
$('new-site').addEventListener('keydown', event => { if (event.key === 'Enter') $('add-site').click(); });
$('clear-starters').onclick = () => command('clear_starters');
window.steedUI = {render(next) {
  state = next;
  if (context !== next.context) { context = next.context; sequence = 0; }
  document.documentElement.dataset.theme = next.dark ? 'dark' : 'light';
  for (const key of ['error', 'notice']) { $(key).textContent = next[key]; $(key).hidden = !next[key]; }
  $('yolo').hidden = !next.yolo;
  if (next.ack >= sequence) busy = false;
  modes();
  if (!editing) { sites(); $('areas').replaceChildren(...next.areas.map(area)); }
  return true;
}};
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
