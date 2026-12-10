// Steed's page for a page that couldn't load (browser/navigation/error_page.py): drawn in
// Steed's own script world over the engine's error page. Its buttons tell
// Steed what was chosen; Steed decides where that leads.
((data) => {
  const make = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const send = action => console.info(data.prefix + JSON.stringify({token: data.token, action}));
  const button = (label, action, className) => {
    const element = make('button', className, label);
    element.type = 'button';
    element.dataset.action = action;
    element.addEventListener('click', () => send(action));
    return element;
  };
  // The tab keeps the site's name as its title, as in Chrome.
  const name = document.title;
  const html = document.createElement('html');
  html.lang = data.lang || 'en';
  html.dir = data.dir || 'ltr';
  const words = data.words || {};
  html.dataset.theme = data.dark ? 'dark' : 'light';
  html.dataset.effects = data.effects;
  const head = document.createElement('head');
  const charset = document.createElement('meta');
  charset.setAttribute('charset', 'utf-8');
  head.append(charset, make('style', '', data.style), make('title', '', name));
  const body = make('body', 'steed-error');
  body.dataset.kind = data.kind;
  const main = make('main');
  const glyph = make('div', 'glyph');
  glyph.setAttribute('aria-hidden', 'true');
  glyph.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"'
    + ' stroke-linecap="round" stroke-linejoin="round">' + data.icon + '</svg>';
  main.append(glyph, make('h1', '', data.title), make('p', 'help', data.help));
  if (data.suggestion) {
    // "Did you mean {site}?" in the page's language, the site a button.
    const line = make('p', 'suggestion');
    const [before, after = ''] = (words.suggestion || '{site}').split('{site}');
    line.append(before, button(data.suggestion, 'suggestion', 'link'), after);
    main.append(line);
  }
  const actions = make('div', 'actions');
  data.actions.forEach(([action, label], index) => actions.append(button(label, action, index ? '' : 'primary')));
  main.append(actions);
  const more = make('div', 'more');
  if (data.archive) more.append(button(words.archive, 'archive', 'link'));
  const details = make('details');
  details.append(make('summary', '', words.details), make('p', 'code', data.code), make('p', 'address', data.address));
  more.append(details);
  main.append(more);
  body.append(main);
  html.append(head, body);
  document.replaceChild(html, document.documentElement);
  return true;
})(STEED_ERROR_PAGE)
