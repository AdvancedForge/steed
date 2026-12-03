// Steed's words in your language (browser/i18n.py): Steed puts its
// translations for this page's script in window.STEED_I18N before the page's
// own script runs. steedT('Text') is the text in the language Steed is shown
// in (English when there is no translation), with each {name} filled from
// values; steedT.n('{n} tab', '{n} tabs', count) the form for a count, as the
// language counts. Numbers and dates go through the page's language (Intl).
(() => {
  const data = window.STEED_I18N || {};
  const strings = data.strings || {};
  const lang = data.lang || 'en';
  const fill = (text, values) => (values
    ? text.replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g, (all, name) => (name in values ? String(values[name]) : all))
    : text);
  const form = n => {
    const whole = Math.abs(Math.trunc(Number(n) || 0));
    if (!Array.isArray(data.plurals)) return whole === 1 ? 0 : 1;
    return data.plurals[whole < 200 ? whole : whole % 100 + 100] || 0;
  };
  const number = (value, options) => {
    try { return new Intl.NumberFormat(lang, options).format(value); } catch (error) { return String(value); }
  };
  function steedT(text, values) {
    const found = strings[text];
    return fill(typeof found === 'string' ? found : text, values);
  }
  steedT.n = (singular, plural, n, values) => {
    const forms = strings[singular];
    const chosen = Array.isArray(forms) ? forms[form(n)] : null;
    return fill(chosen || (form(n) === 0 && !Array.isArray(data.plurals) ? singular : (Number(n) === 1 ? singular : plural)),
      {n: number(n), ...(values || {})});
  };
  steedT.number = number;
  steedT.date = (value, options) => {
    try { return new Intl.DateTimeFormat(lang, options).format(value); } catch (error) { return String(value); }
  };
  steedT.lang = lang;
  steedT.dir = data.dir || 'ltr';
  window.steedT = steedT;
})();
