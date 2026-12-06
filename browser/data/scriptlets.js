// Steed's scriptlets: small scripts filter lists ask Steed to run in a site's
// pages, as "example.com##+js(name, arguments…)". The names and arguments are
// uBlock Origin's, so lists written for it work here; the code is Steed's own
// (GPLv3, as the rest of Steed). browser/scriptlets.py picks the blocks a site
// needs and runs them in the page's own world before the page's scripts.
//
// Each block starts with a line "//@helpers", "//@scriptlet" or "//@trusted"
// and the names lists use for it. "//@trusted" ones run only from lists Steed
// trusts: they change what a site's pages get from its servers. A scriptlet
// block defines one function; each argument comes to it as a string.

//@helpers
const steedNative = {
  apply: Reflect.apply,
  defineProperty: Object.defineProperty,
  descriptor: Object.getOwnPropertyDescriptor,
  hasOwn: Function.prototype.call.bind(Object.prototype.hasOwnProperty),
  listen: EventTarget.prototype.addEventListener,
  parse: JSON.parse,
  stringify: JSON.stringify,
  toString: Function.prototype.toString,
};
// '' matches anything; /…/flags is a regular expression; anything else is
// matched as it is written.
function steedPattern(pattern, flags) {
  if (!pattern) return /^/;
  const found = /^\/(.+)\/([dgimsuvy]*)$/.exec(pattern);
  if (found) {
    try {
      return new RegExp(found[1], flags === undefined ? found[2] : flags);
    } catch (error) {
      return /[^\s\S]/;
    }
  }
  return new RegExp(pattern.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), flags);
}
// A pattern to test text with; "!" in front matches what it doesn't.
function steedNeedle(pattern) {
  pattern = String(pattern === undefined ? '' : pattern);
  const not = pattern.startsWith('!');
  let regex = steedPattern(not ? pattern.slice(1) : pattern);
  if (regex.global || regex.sticky) {
    regex = new RegExp(regex.source, regex.flags.replace(/[gy]/g, ''));
  }
  return (text) => regex.test(String(text)) !== not;
}
// What a function (its source) or anything else reads as.
function steedText(value) {
  try {
    return typeof value === 'function'
      ? steedNative.apply(steedNative.toString, value, [])
      : String(value);
  } catch (error) {
    return '';
  }
}
// Arguments after a scriptlet's own, as "name, value" pairs.
function steedOptions(list) {
  const options = {};
  for (let i = 0; i + 1 < list.length; i += 2) options[list[i]] = list[i + 1];
  return options;
}
// Swap a function for one that decides with apply(original, this, args).
function steedWrap(owner, name, apply) {
  let original;
  try {
    original = owner[name];
  } catch (error) {
    return;
  }
  if (typeof original !== 'function') return;
  owner[name] = new Proxy(original, {
    apply: (target, self, args) => apply(target, self, args),
  });
}
// Scriptlets stop a page's script by throwing (steedAbort). The page sees a
// "Script error." as from any script it can't read, and the console is spared
// it: the error is reported before the next microtask.
const steedErrors = { thrown: false, listening: false };
function steedToken() {
  if (!steedErrors.listening) {
    steedErrors.listening = true;
    steedNative.apply(steedNative.listen, window, ['error', (event) => {
      if (!steedErrors.thrown) return;
      steedErrors.thrown = false;
      event.preventDefault();
    }, true]);
  }
  return 'steed' + Math.random().toString(36).slice(2);
}
function steedAbort(token) {
  steedErrors.thrown = true;
  queueMicrotask(() => {
    steedErrors.thrown = false;
  });
  throw new ReferenceError(token);
}
// Follow a chain of properties ("a.b.c") and hand the last one's owner and
// name to leaf(). A link the page hasn't made yet is waited for: once the page
// sets it, the rest of the chain is followed from there.
function steedTrap(owner, chain, leaf) {
  const dot = chain.indexOf('.');
  if (dot === -1) {
    leaf(owner, chain);
    return;
  }
  const name = chain.slice(0, dot);
  const rest = chain.slice(dot + 1);
  let value;
  try {
    value = owner[name];
  } catch (error) {
    return;
  }
  if (value instanceof Object || (typeof value === 'object' && value !== null)) {
    steedTrap(value, rest, leaf);
    return;
  }
  const existing = steedNative.descriptor(owner, name);
  if (existing && !existing.configurable) return;
  // Another scriptlet may be waiting on the same link: both go on.
  const getter = existing && existing.get;
  const setter = existing && existing.set;
  steedNative.defineProperty(owner, name, {
    configurable: true,
    enumerable: true,
    get() {
      return getter ? steedNative.apply(getter, this, []) : value;
    },
    set(next) {
      if (setter) steedNative.apply(setter, this, [next]);
      else value = next;
      if (next instanceof Object) steedTrap(next, rest, leaf);
    },
  });
}
// A value lists may name: set-constant's.
function steedConstant(raw) {
  const noop = function () {};
  const named = {
    undefined: undefined, false: false, true: true, null: null, NaN: NaN,
    "''": '', '""': '', emptyStr: '', noopFunc: noop,
    noopCallbackFunc: function () { return noop; },
    noopThisFunc: function () { return this; },
    trueFunc: function () { return true; },
    falseFunc: function () { return false; },
    throwFunc: function () { throw new TypeError(); },
    emptyArr: [], '[]': [], emptyObj: {}, '{}': {},
    yes: 'yes', no: 'no', on: 'on', off: 'off',
  };
  if (steedNative.hasOwn(named, raw)) return { value: named[raw] };
  if (/^-?\d+$/.test(raw) && Math.abs(parseInt(raw, 10)) <= 0x7fff) {
    return { value: parseInt(raw, 10) };
  }
  if (/^'.*'$/.test(raw)) return { value: raw.slice(1, -1) };
  return null;
}
// The value as set-constant's "as" option asks for it.
function steedAs(value, as) {
  if (as === 'function') return function () { return value; };
  if (as === 'callback') return function () { return function () { return value; }; };
  if (as === 'resolved') return Promise.resolve(value);
  if (as === 'rejected') {
    const rejected = Promise.reject(value);
    rejected.catch(() => {});
    return rejected;
  }
  return value;
}
function steedSetConstant(chain, value, options) {
  value = steedAs(value, options.as);
  steedTrap(window, chain, (owner, name) => {
    const existing = steedNative.descriptor(owner, name);
    if (existing && !existing.configurable) return;
    steedNative.defineProperty(owner, name, {
      configurable: true,
      enumerable: existing ? existing.enumerable : true,
      get: () => value,
      set: () => {},
    });
  });
}
// A request in words: its address, method and the rest fetch() was given.
function steedRequestOf(args) {
  const [resource, init] = args;
  const details = { method: 'GET' };
  const names = ['method', 'mode', 'credentials', 'cache', 'redirect',
    'referrer', 'referrerPolicy', 'integrity', 'keepalive'];
  if (resource instanceof Request) {
    details.url = resource.url;
    for (const name of names) details[name] = resource[name];
  } else {
    details.url = String(resource);
  }
  if (init instanceof Object) {
    for (const name of [...names, 'body']) {
      if (init[name] !== undefined) details[name] = init[name];
    }
  }
  return details;
}
// propsToMatch: "name:pattern" pairs, separated by spaces; a pattern alone is
// for the address. All must match ('' matches every request).
function steedRequestMatcher(props) {
  const needles = [];
  for (const each of String(props || '').split(/\s+/)) {
    if (!each) continue;
    const found = /^([a-zA-Z]+):(.*)$/.exec(each);
    needles.push(found ? [found[1], steedNeedle(found[2])] : ['url', steedNeedle(each)]);
  }
  return (details) => needles.every(([name, matches]) =>
    matches(details[name] === undefined ? '' : String(details[name])));
}
// A new answer with the old one's status, headers and address.
function steedResponse(response, body) {
  const next = new Response(body, {
    status: response.status,
    statusText: response.statusText,
    headers: response.headers,
  });
  for (const name of ['ok', 'redirected', 'type', 'url']) {
    try {
      steedNative.defineProperty(next, name, { value: response[name] });
    } catch (error) {}
  }
  return next;
}
// fetch() answers to requests that match, changed by change(text) (which
// gives null to leave one as it was).
function steedFetchFilter(props, change) {
  const matches = steedRequestMatcher(props);
  steedWrap(window, 'fetch', (target, self, args) => {
    const answer = steedNative.apply(target, self, args);
    let wanted = false;
    try {
      wanted = matches(steedRequestOf(args));
    } catch (error) {}
    if (!wanted) return answer;
    return answer.then((response) => response.clone().text().then((text) => {
      const next = change(text);
      return next === null ? response : steedResponse(response, next);
    }).catch(() => response));
  });
}
// The same for XMLHttpRequest.
function steedXhrFilter(props, change) {
  const matches = steedRequestMatcher(props);
  const Original = window.XMLHttpRequest;
  if (typeof Original !== 'function') return;
  const states = new WeakMap();
  const changed = (request, original, asText) => {
    const state = states.get(request);
    if (!state || request.readyState !== 4) return original;
    if (!('text' in state)) {
      let text = original;
      if (typeof text !== 'string') {
        try {
          text = steedNative.stringify(text);
        } catch (error) {
          text = null;
        }
      }
      state.text = typeof text === 'string' ? change(text) : null;
    }
    if (state.text === null) return original;
    if (!asText && request.responseType === 'json') {
      try {
        return steedNative.parse(state.text);
      } catch (error) {
        return original;
      }
    }
    return state.text;
  };
  window.XMLHttpRequest = class XMLHttpRequest extends Original {
    open(method, url, ...rest) {
      let wanted = false;
      try {
        wanted = matches({ method: String(method), url: String(url) });
      } catch (error) {}
      states.set(this, wanted ? {} : null);
      return super.open(method, url, ...rest);
    }
    get response() {
      const original = super.response;
      const type = this.responseType;
      if (type !== '' && type !== 'text' && type !== 'json') return original;
      return changed(this, original, false);
    }
    get responseText() {
      return changed(this, super.responseText, true);
    }
  };
}
// A request XMLHttpRequest never sends: it answers at once with an empty
// (or the given) text.
function steedXhrPrevent(props, body) {
  const matches = steedRequestMatcher(props);
  const Original = window.XMLHttpRequest;
  if (typeof Original !== 'function') return;
  const prevented = new WeakMap();
  const answer = (request, name, fallback) => {
    const state = prevented.get(request);
    return state && state.done ? state[name] : fallback();
  };
  window.XMLHttpRequest = class XMLHttpRequest extends Original {
    open(method, url, ...rest) {
      let wanted = false;
      try {
        wanted = matches({ method: String(method), url: String(url) });
      } catch (error) {}
      prevented.set(this, wanted ? { done: false, url: String(url) } : null);
      return super.open(method, url, ...rest);
    }
    send(...args) {
      const state = prevented.get(this);
      if (!state) return super.send(...args);
      setTimeout(() => {
        const type = this.responseType;
        Object.assign(state, {
          done: true, readyState: 4, status: 200, statusText: 'OK',
          responseText: body, responseURL: state.url,
          response: type === '' || type === 'text' ? body : null,
        });
        for (const name of ['readystatechange', 'load', 'loadend']) {
          this.dispatchEvent(new Event(name));
        }
      }, 1);
    }
    get readyState() { return answer(this, 'readyState', () => super.readyState); }
    get status() { return answer(this, 'status', () => super.status); }
    get statusText() { return answer(this, 'statusText', () => super.statusText); }
    get response() { return answer(this, 'response', () => super.response); }
    get responseText() { return answer(this, 'responseText', () => super.responseText); }
    get responseURL() { return answer(this, 'responseURL', () => super.responseURL); }
  };
}
// Prune paths: "a.b.c"; "[]" or "*" for every element or key; "[-]" (or
// "{-}") takes out the array elements (or properties) the rest is found in.
function steedPaths(raw) {
  return String(raw || '').split(/\s+/).filter(Boolean).map((path) => path.split('.'));
}
const steedAny = ['[]', '*', '[-]', '{-}'];
function steedFind(node, path, index) {
  if (index === path.length) return true;
  if (node === null || typeof node !== 'object') return false;
  const key = path[index];
  if (steedAny.includes(key)) {
    return Object.keys(node).some((each) => steedFind(node[each], path, index + 1));
  }
  return steedNative.hasOwn(node, key) && steedFind(node[key], path, index + 1);
}
function steedPrune(node, path, index) {
  if (node === null || typeof node !== 'object') return false;
  const key = path[index];
  const last = index === path.length - 1;
  let gone = false;
  if (key === '[-]' || key === '{-}') {
    if (last) return false;
    if (Array.isArray(node)) {
      for (let i = node.length - 1; i >= 0; i--) {
        if (steedFind(node[i], path, index + 1)) {
          node.splice(i, 1);
          gone = true;
        }
      }
    } else {
      for (const each of Object.keys(node)) {
        if (steedFind(node[each], path, index + 1)) gone = delete node[each] || gone;
      }
    }
    return gone;
  }
  if (key === '[]' || key === '*') {
    for (const each of Object.keys(node)) {
      if (last) gone = delete node[each] || gone;
      else gone = steedPrune(node[each], path, index + 1) || gone;
    }
    return gone;
  }
  if (!steedNative.hasOwn(node, key)) return false;
  if (last) return delete node[key];
  return steedPrune(node[key], path, index + 1);
}
// prune(object): takes the paths out when every needle path is there; true
// when something went.
function steedPruner(rawPrune, rawNeedles) {
  const prune = steedPaths(rawPrune);
  const needles = steedPaths(rawNeedles);
  return (object) => {
    if (object === null || typeof object !== 'object' || !prune.length) return false;
    if (!needles.every((path) => steedFind(object, path, 0))) return false;
    let gone = false;
    for (const path of prune) {
      try {
        gone = steedPrune(object, path, 0) || gone;
      } catch (error) {}
    }
    return gone;
  };
}
function steedJsonChange(prune) {
  return (text) => {
    let object;
    try {
      object = steedNative.parse(text);
    } catch (error) {
      return null;
    }
    return prune(object) ? steedNative.stringify(object) : null;
  };
}
// A delay test: '' any, "N" exactly N, "!N" anything but N.
function steedDelay(delay) {
  delay = String(delay || '');
  const not = delay.startsWith('!');
  const wanted = parseInt(not ? delay.slice(1) : delay, 10);
  if (isNaN(wanted)) return () => true;
  return (ms) => ((Number(ms) || 0) === wanted) !== not;
}
function steedNoTimer(name, needle, delay) {
  if (!needle && !delay) return;
  const matches = steedNeedle(needle);
  const delayed = steedDelay(delay);
  steedWrap(window, name, (target, self, args) => {
    if (matches(steedText(args[0])) && delayed(args[1])) {
      args = [function () {}, ...args.slice(1)];
    }
    return steedNative.apply(target, self, args);
  });
}
function steedAdjustTimer(name, needle, delay, boost) {
  const matches = steedNeedle(needle);
  const any = delay === '*';
  const wanted = parseInt(delay, 10) || 1000;
  let ratio = parseFloat(boost);
  if (!isFinite(ratio)) ratio = 0.05;
  ratio = Math.min(50, Math.max(0.001, ratio));
  steedWrap(window, name, (target, self, args) => {
    const ms = Number(args[1]) || 0;
    if ((any || ms === wanted) && matches(steedText(args[0]))) {
      args = [args[0], ms * ratio, ...args.slice(2)];
    }
    return steedNative.apply(target, self, args);
  });
}
// Run fix on what selector finds once the page is parsed ("asap": also at
// once; "complete": once it has loaded instead), and with "stay" whenever the
// page changes after that.
function steedOnElements(selector, behavior, fix, attributes) {
  const run = () => {
    let found = [];
    try {
      found = document.querySelectorAll(selector);
    } catch (error) {
      return;
    }
    for (const element of found) {
      try {
        fix(element);
      } catch (error) {}
    }
  };
  let pending = false;
  const soon = () => {
    if (pending) return;
    pending = true;
    setTimeout(() => {
      pending = false;
      run();
    }, 1);
  };
  const start = () => {
    run();
    if (/\bstay\b/.test(behavior)) {
      new MutationObserver(soon).observe(document, {
        attributes: true, attributeFilter: attributes, childList: true, subtree: true,
      });
    }
  };
  if (/\basap\b/.test(behavior)) run();
  if (/\bcomplete\b/.test(behavior)) {
    if (document.readyState === 'complete') start();
    else window.addEventListener('load', start, { once: true });
  } else if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
}
// Change the text of nodes as the page adds them (scripts before they run).
function steedNodeText(nodeName, change, options) {
  if (!nodeName) return;
  const name = /^\/.+\/[a-z]*$/.test(nodeName)
    ? steedNeedle(nodeName)
    : (text) => text.toLowerCase() === nodeName.toLowerCase();
  // Only nodes whose text has "includes" (or "condition"), and not "excludes".
  const included = options.includes || options.condition;
  const condition = included ? steedNeedle(included) : null;
  const excludes = options.excludes ? steedNeedle(options.excludes) : null;
  let left = parseInt(options.sedCount, 10) || 0;
  const observer = new MutationObserver((records) => {
    for (const record of records) {
      for (const node of record.addedNodes) {
        if (!name(node.nodeName)) continue;
        const text = node.textContent;
        if (!text || (condition && !condition(text)) || (excludes && excludes(text))) continue;
        const next = change(text);
        if (next === text) continue;
        node.textContent = next;
        if (left && --left === 0) {
          observer.disconnect();
          return;
        }
      }
    }
  });
  observer.observe(document, { childList: true, subtree: true });
}
function steedStorage(kind, key, raw) {
  if (!key) return;
  let storage;
  try {
    storage = window[kind];
  } catch (error) {
    return;
  }
  if (!storage) return;
  if (raw === '$remove$') {
    try {
      storage.removeItem(key);
    } catch (error) {}
    return;
  }
  const named = { emptyArr: '[]', emptyObj: '{}', emptyStr: '' };
  const value = steedNative.hasOwn(named, raw) ? named[raw] : raw;
  if (!/^(?:|undefined|null|false|true|yes|no|on|off|\[\]|\{\}|-?\d+)$/.test(value)) return;
  if (/^-?\d+$/.test(value) && Math.abs(parseInt(value, 10)) > 0x7fff) return;
  try {
    if (storage.getItem(key) !== value) storage.setItem(key, value);
  } catch (error) {}
}
// Stand-ins for the scripts sites check ad blockers with (BlockAdBlock,
// FuckAdBlock and the like): they always find none.
function steedNoAdBlockCheck(names) {
  class Check {
    constructor() {
      this._options = {};
    }
    check() { return true; }
    clearEvent() {}
    emitEvent() { return this; }
    on(detected, callback) {
      return detected ? this : this.onNotDetected(callback);
    }
    onDetected() { return this; }
    onNotDetected(callback) {
      if (typeof callback === 'function') setTimeout(callback, 1);
      return this;
    }
    setOption(options) {
      if (options instanceof Object) Object.assign(this._options, options);
      return this;
    }
  }
  for (const name of names) {
    window[name] = Check;
    window[name.charAt(0).toLowerCase() + name.slice(1)] = new Check();
  }
}
// Stop the property's readers and writers that check() refuses.
function steedGuard(chain, check) {
  steedTrap(window, chain, (owner, name) => {
    const existing = steedNative.descriptor(owner, name);
    if (existing && !existing.configurable) return;
    let value = existing && !existing.get ? existing.value : undefined;
    const getter = existing && existing.get;
    const setter = existing && existing.set;
    steedNative.defineProperty(owner, name, {
      configurable: true,
      get() {
        check();
        return getter ? steedNative.apply(getter, this, []) : value;
      },
      set(next) {
        check();
        if (setter) steedNative.apply(setter, this, [next]);
        else value = next;
      },
    });
  });
}
// Text replace: /…/flags as written; anything else everywhere it appears.
function steedReplacer(pattern, replacement) {
  const regex = /^\/.+\/[dgimsuvy]*$/.test(pattern)
    ? steedPattern(pattern)
    : steedPattern(pattern, 'g');
  return (text) => {
    const next = text.replace(regex, replacement);
    return next === text ? null : next;
  };
}

// uBlock Origin's JSONPath queries, for the "edit" scriptlets: which
// properties of an object to take out or (trusted) to set. Queries starting
// "v2:" read as RFC 9535 does ("[?@.a]" picks the children that pass);
// older ones filter the nodes reached so far ("[?.a]" keeps those with a).
// Steed reads $, @, .name, ..name, .*, ..*, [n] (negative from the end),
// ['name'], [/regex/], [*], several selectors in a bracket, and filters
// with ==, !=, <, <=, >, >=, ^= (starts), $= (ends), *= (contains) and
// =/regex/ ("!" in front for "not"); sub-queries chained with ";", each with
// a count {x}, {x,}, {,y} or {x,y} (one or more when none) that must hold
// for the query to go on; and these assignments: =JSON, +={…} (adds
// properties) and =repl({"pattern" or "regex", "replacement"}). edit(object)
// is true when it changed something.
function steedJsonPath(raw, trusted) {
  let text = String(raw === undefined ? '' : raw).trim();
  const spec = text.startsWith('v2:');
  if (spec) text = text.slice(3).trim();
  let at = 0;
  const fail = () => {
    throw new SyntaxError('JSONPath');
  };
  const peek = (s) => text.startsWith(s, at);
  const skip = () => {
    while (text[at] === ' ') at++;
  };
  const quoted = () => {
    const quote = text[at++];
    let found = '';
    while (at < text.length && text[at] !== quote) {
      if (text[at] === '\\' && at + 1 < text.length) at++;
      found += text[at++];
    }
    if (text[at++] !== quote) fail();
    return found;
  };
  const regex = () => {
    let end = at + 1;
    while (end < text.length && text[end] !== '/') end += text[end] === '\\' ? 2 : 1;
    if (end >= text.length) fail();
    const flags = /^[dgimsuvy]*/.exec(text.slice(end + 1))[0];
    const found = new RegExp(text.slice(at + 1, end), flags.replace(/[gy]/g, ''));
    at = end + 1 + flags.length;
    return found;
  };
  const name = () => {
    const found = /^[^\s.[\]=!<>^$*+~|&;{}(),'"/]+/.exec(text.slice(at));
    if (!found) fail();
    at += found[0].length;
    return found[0];
  };
  const literal = () => {
    skip();
    if (peek('"') || peek("'")) return quoted();
    const found = /^(?:-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null)/.exec(text.slice(at));
    if (!found) fail();
    at += found[0].length;
    return steedNative.parse(found[0]);
  };
  // A filter: [!][@]path [op value].
  const filter = () => {
    skip();
    const not = peek('!');
    if (not) at++;
    if (peek('@')) at++;
    const path = segments(true);
    skip();
    const op = /^(?:==|!=|<=|>=|\^=|\$=|\*=|=(?=\/)|<|>)/.exec(text.slice(at));
    if (!op) return { not, path };
    at += op[0].length;
    skip();
    const value = op[0] === '=' ? regex() : literal();
    return { not, path, op: op[0], value };
  };
  // What a bracket holds: selectors separated by commas.
  const bracket = () => {
    at++;
    const found = [];
    for (;;) {
      skip();
      if (peek('*')) {
        at++;
        found.push({ every: true });
      } else if (peek('?')) {
        at++;
        found.push({ filter: filter() });
      } else if (peek('"') || peek("'")) {
        found.push({ key: quoted() });
      } else if (peek('/')) {
        found.push({ regex: regex() });
      } else {
        const index = /^-?\d+/.exec(text.slice(at));
        if (!index) fail();
        at += index[0].length;
        found.push({ index: parseInt(index[0], 10) });
      }
      skip();
      if (peek(',')) {
        at++;
        continue;
      }
      if (!peek(']')) fail();
      at++;
      return found;
    }
  };
  const selectors = () => {
    if (peek('[')) return bracket();
    if (peek('*')) {
      at++;
      return [{ every: true }];
    }
    return peek('/') ? [{ regex: regex() }] : [{ key: name() }];
  };
  // Path segments; inside a filter they stop at the comparison.
  function segments(inner) {
    const found = [];
    if (!inner && peek('$')) at++;
    for (;;) {
      if (peek('..')) {
        at += 2;
        found.push({ deep: true, selectors: selectors() });
      } else if (peek('.')) {
        at++;
        found.push({ deep: false, selectors: selectors() });
      } else if (peek('[')) {
        found.push({ deep: false, selectors: bracket() });
      } else if (!inner && !found.length && /^[^\s.[\]=+;{]/.test(text.slice(at))) {
        found.push({ deep: false, selectors: [{ key: name() }] });
      } else {
        return found;
      }
    }
  }
  const isObject = (value) => value !== null && typeof value === 'object';
  const children = (node) => {
    const value = node.value;
    if (!isObject(value)) return [];
    return Object.keys(value).map((key) => ({ owner: value, key, value: value[key] }));
  };
  // The node and every node below it (each object once, 64 levels at most).
  const descend = (node, each) => {
    const seen = new WeakSet();
    const visit = (at, depth) => {
      each(at);
      if (!isObject(at.value) || seen.has(at.value) || depth > 64) return;
      seen.add(at.value);
      for (const child of children(at)) visit(child, depth + 1);
    };
    visit(node, 0);
  };
  const compare = (value, op, wanted) => {
    if (op === '=') return typeof value === 'string' && wanted.test(value);
    if (op === '==') return value === wanted;
    if (op === '!=') return value !== wanted;
    if (op === '^=') return typeof value === 'string' && value.startsWith(wanted);
    if (op === '$=') return typeof value === 'string' && value.endsWith(wanted);
    if (op === '*=') return typeof value === 'string' && value.includes(wanted);
    if (typeof value !== typeof wanted || !['number', 'string'].includes(typeof value)) return false;
    if (op === '<') return value < wanted;
    if (op === '<=') return value <= wanted;
    if (op === '>') return value > wanted;
    return value >= wanted;
  };
  const passes = (node, test) => {
    const found = walk([{ owner: null, key: undefined, value: node.value }], test.path);
    let ok;
    if (!test.op) ok = found.length > 0;
    else if (test.op === '!=' && !found.length) ok = true;
    else ok = found.some((each) => compare(each.value, test.op, test.value));
    return ok !== test.not;
  };
  const select = (node, selector) => {
    if (selector.filter) {
      return (spec ? children(node) : [node]).filter((each) => passes(each, selector.filter));
    }
    if (!isObject(node.value)) return [];
    const value = node.value;
    if (selector.every) return children(node);
    if (selector.regex) return children(node).filter((each) => selector.regex.test(each.key));
    if (selector.index !== undefined) {
      if (!Array.isArray(value)) return [];
      const index = selector.index < 0 ? value.length + selector.index : selector.index;
      return index >= 0 && index < value.length
        ? [{ owner: value, key: String(index), value: value[index] }]
        : [];
    }
    return steedNative.hasOwn(value, selector.key)
      ? [{ owner: value, key: selector.key, value: value[selector.key] }]
      : [];
  };
  function walk(nodes, path) {
    for (const segment of path) {
      const next = [];
      // Each property once.
      const taken = new Map();
      const add = (found) => {
        for (const node of found) {
          const keys = taken.get(node.owner) || new Set();
          taken.set(node.owner, keys);
          if (keys.has(node.key)) continue;
          keys.add(node.key);
          next.push(node);
        }
      };
      const pick = (each) => {
        for (const selector of segment.selectors) add(select(each, selector));
      };
      for (const node of nodes) {
        if (segment.deep) descend(node, pick);
        else pick(node);
      }
      nodes = next;
    }
    return nodes;
  }
  const queries = [];
  let assignment = null;
  try {
    for (;;) {
      const path = segments(false);
      let count = [1, Infinity];
      const range = /^\{(\d*)(,?)(\d*)\}/.exec(text.slice(at));
      if (range) {
        at += range[0].length;
        const low = range[1] ? parseInt(range[1], 10) : 0;
        const high = range[3] ? parseInt(range[3], 10) : range[2] ? Infinity : low;
        count = [low, high];
      }
      queries.push({ path, count });
      skip();
      if (!peek(';')) break;
      at++;
      skip();
    }
    if (peek('+=') || peek('=')) {
      const merge = peek('+=');
      at += merge ? 2 : 1;
      const rest = text.slice(at).trim();
      at = text.length;
      const replace = /^repl\((.*)\)$/s.exec(rest);
      if (replace) {
        const options = steedNative.parse(replace[1]);
        let pattern = options.pattern;
        if (typeof options.regex === 'string') {
          // A backspace is what "\b" became in its JSON: a word boundary.
          const source = options.regex.replace(/\x08/g, '\\b');
          const written = /^\/(.+)\/([dgimsuvy]*)$/.exec(source);
          pattern = written
            ? new RegExp(written[1], written[2])
            : new RegExp(source, options.flags || '');
        }
        if (typeof pattern !== 'string' && !(pattern instanceof RegExp)) fail();
        assignment = { replace: pattern, by: String(options.replacement ?? '') };
      } else if (/^call\(/.test(rest)) {
        fail(); // Not something Steed does.
      } else {
        steedNative.parse(rest);
        assignment = { merge, json: rest };
      }
    }
    if (at !== text.length || !queries[queries.length - 1].path.length) fail();
  } catch (error) {
    return () => false;
  }
  // Only trusted lists may set values; the others only take out.
  if (assignment && !trusted) return () => false;
  return (object) => {
    if (!isObject(object)) return false;
    const root = { owner: null, key: undefined, value: object };
    let found = [];
    for (const [i, query] of queries.entries()) {
      found = walk([root], query.path);
      if (i === queries.length - 1) break;
      if (found.length < query.count[0] || found.length > query.count[1]) return false;
    }
    let changed = false;
    if (!assignment) {
      // Array elements from the last, so the earlier ones keep their place.
      const sorted = found.filter((node) => node.owner).sort((a, b) =>
        Array.isArray(a.owner) && a.owner === b.owner ? Number(b.key) - Number(a.key) : 0);
      for (const node of sorted) {
        if (Array.isArray(node.owner)) node.owner.splice(Number(node.key), 1);
        else delete node.owner[node.key];
        changed = true;
      }
      return changed;
    }
    for (const node of found) {
      if (assignment.replace) {
        if (typeof node.value !== 'string' || !node.owner) continue;
        const next = typeof assignment.replace === 'string'
          ? node.value.split(assignment.replace).join(assignment.by)
          : node.value.replace(assignment.replace, assignment.by);
        if (next !== node.value) {
          node.owner[node.key] = next;
          changed = true;
        }
      } else if (assignment.merge) {
        const more = steedNative.parse(assignment.json);
        if (!isObject(node.value) || !isObject(more) || Array.isArray(node.value)) continue;
        Object.assign(node.value, more);
        changed = true;
      } else if (node.owner) {
        node.owner[node.key] = steedNative.parse(assignment.json);
        changed = true;
      }
    }
    return changed;
  };
}
// The JSON text an edit changed, or null to leave it as it was.
function steedJsonEditText(edit) {
  return (text) => {
    let object;
    try {
      object = steedNative.parse(text);
    } catch (error) {
      return null;
    }
    return edit(object) ? steedNative.stringify(object) : null;
  };
}
// Edit what a function the page calls ("JSON.stringify") is given: the
// argument at position (from 0; negative from the end), before the call.
function steedEditInbound(chain, position, query, trusted) {
  const at = parseInt(position, 10);
  if (!chain || isNaN(at) || !query) return;
  const edit = steedJsonPath(query, trusted);
  steedTrap(window, chain, (owner, name) => {
    steedWrap(owner, name, (target, self, args) => {
      const index = at < 0 ? args.length + at : at;
      try {
        edit(args[index]);
      } catch (error) {}
      return steedNative.apply(target, self, args);
    });
  });
}
// Edit what a function the page calls gives back.
function steedEditOutbound(chain, query, trusted) {
  if (!chain || !query) return;
  const edit = steedJsonPath(query, trusted);
  steedTrap(window, chain, (owner, name) => {
    steedWrap(owner, name, (target, self, args) => {
      const result = steedNative.apply(target, self, args);
      try {
        edit(result);
      } catch (error) {}
      return result;
    });
  });
}
// Edit what JSON.parse makes (of a text matching the "matches" option).
function steedJsonEdit(query, options, trusted) {
  if (!query) return;
  const edit = steedJsonPath(query, trusted);
  const matches = options.matches ? steedNeedle(options.matches) : null;
  steedWrap(JSON, 'parse', (target, self, args) => {
    const result = steedNative.apply(target, self, args);
    if (!matches || matches(args[0])) {
      try {
        edit(result);
      } catch (error) {}
    }
    return result;
  });
}

//@scriptlet set-constant set
function setConstant(chain = '', raw = '', ...more) {
  if (!chain) return;
  const found = steedConstant(raw);
  if (found === null) return;
  steedSetConstant(chain, found.value, steedOptions(more));
}

//@trusted trusted-set-constant trusted-set
function trustedSetConstant(chain = '', raw = '', ...more) {
  if (!chain) return;
  let found = steedConstant(raw);
  if (found === null) {
    try {
      found = { value: steedNative.parse(raw) };
    } catch (error) {
      found = { value: raw };
    }
  }
  steedSetConstant(chain, found.value, steedOptions(more));
}

//@scriptlet abort-on-property-read aopr
function abortOnPropertyRead(chain = '') {
  if (!chain) return;
  const token = steedToken();
  const abort = () => {
    steedAbort(token);
  };
  steedTrap(window, chain, (owner, name) => {
    const existing = steedNative.descriptor(owner, name);
    if (existing && !existing.configurable) return;
    steedNative.defineProperty(owner, name, { configurable: true, get: abort, set() {} });
  });
}

//@scriptlet abort-on-property-write aopw
function abortOnPropertyWrite(chain = '') {
  if (!chain) return;
  const token = steedToken();
  steedTrap(window, chain, (owner, name) => {
    const existing = steedNative.descriptor(owner, name);
    if (existing && !existing.configurable) return;
    steedNative.defineProperty(owner, name, {
      configurable: true,
      get: () => undefined,
      set() {
        steedAbort(token);
      },
    });
  });
}

//@scriptlet abort-on-stack-trace aost
function abortOnStackTrace(chain = '', needle = '') {
  if (!chain) return;
  const token = steedToken();
  const matches = steedNeedle(needle);
  steedGuard(chain, () => {
    if (matches(new Error().stack || '')) steedAbort(token);
  });
}

//@scriptlet abort-current-script acs abort-current-inline-script acis
function abortCurrentScript(chain = '', needle = '', context = '') {
  if (!chain) return;
  const token = steedToken();
  const matches = steedNeedle(needle);
  const fromScript = context ? steedNeedle(context) : null;
  steedGuard(chain, () => {
    const script = document.currentScript;
    if (!(script instanceof HTMLScriptElement)) return;
    const source = script.src || '';
    if (fromScript && !fromScript(source)) return;
    if (matches(source ? source + '\n' + script.text : script.text)) {
      steedAbort(token);
    }
  });
}

//@scriptlet json-prune
function jsonPrune(rawPrune = '', rawNeedles = '', stackNeedle = '') {
  const prune = steedPruner(rawPrune, rawNeedles);
  const stack = stackNeedle ? steedNeedle(stackNeedle) : null;
  steedWrap(JSON, 'parse', (target, self, args) => {
    const result = steedNative.apply(target, self, args);
    if (!stack || stack(new Error().stack || '')) prune(result);
    return result;
  });
  if (typeof Response === 'function') {
    steedWrap(Response.prototype, 'json', (target, self, args) =>
      steedNative.apply(target, self, args).then((result) => {
        prune(result);
        return result;
      }));
  }
}

//@scriptlet json-prune-fetch-response
function jsonPruneFetchResponse(rawPrune = '', rawNeedles = '', ...more) {
  if (!rawPrune) return;
  const prune = steedPruner(rawPrune, rawNeedles);
  steedFetchFilter(steedOptions(more).propsToMatch, steedJsonChange(prune));
}

//@scriptlet json-prune-xhr-response
function jsonPruneXhrResponse(rawPrune = '', rawNeedles = '', ...more) {
  if (!rawPrune) return;
  const prune = steedPruner(rawPrune, rawNeedles);
  steedXhrFilter(steedOptions(more).propsToMatch, steedJsonChange(prune));
}

//@scriptlet json-edit
function jsonEdit(query = '', ...more) {
  steedJsonEdit(query, steedOptions(more), false);
}

//@trusted trusted-json-edit
function trustedJsonEdit(query = '', ...more) {
  steedJsonEdit(query, steedOptions(more), true);
}

//@scriptlet json-edit-fetch-response
function jsonEditFetchResponse(query = '', ...more) {
  if (!query) return;
  const edit = steedJsonPath(query, false);
  steedFetchFilter(steedOptions(more).propsToMatch, steedJsonEditText(edit));
}

//@trusted trusted-json-edit-fetch-response
function trustedJsonEditFetchResponse(query = '', ...more) {
  if (!query) return;
  const edit = steedJsonPath(query, true);
  steedFetchFilter(steedOptions(more).propsToMatch, steedJsonEditText(edit));
}

//@scriptlet json-edit-xhr-response
function jsonEditXhrResponse(query = '', ...more) {
  if (!query) return;
  const edit = steedJsonPath(query, false);
  steedXhrFilter(steedOptions(more).propsToMatch, steedJsonEditText(edit));
}

//@trusted trusted-json-edit-xhr-response
function trustedJsonEditXhrResponse(query = '', ...more) {
  if (!query) return;
  const edit = steedJsonPath(query, true);
  steedXhrFilter(steedOptions(more).propsToMatch, steedJsonEditText(edit));
}

//@scriptlet edit-inbound-object
function editInboundObject(chain = '', position = '', query = '') {
  steedEditInbound(chain, position, query, false);
}

//@trusted trusted-edit-inbound-object
function trustedEditInboundObject(chain = '', position = '', query = '') {
  steedEditInbound(chain, position, query, true);
}

//@scriptlet edit-outbound-object
function editOutboundObject(chain = '', query = '') {
  steedEditOutbound(chain, query, false);
}

//@trusted trusted-edit-outbound-object
function trustedEditOutboundObject(chain = '', query = '') {
  steedEditOutbound(chain, query, true);
}

//@trusted trusted-replace-fetch-response trusted-rpfr
function trustedReplaceFetchResponse(pattern = '', replacement = '', props = '') {
  if (!pattern) return;
  steedFetchFilter(props, steedReplacer(pattern, replacement));
}

//@trusted trusted-replace-xhr-response trusted-rpxr
function trustedReplaceXhrResponse(pattern = '', replacement = '', props = '') {
  if (!pattern) return;
  steedXhrFilter(props, steedReplacer(pattern, replacement));
}

//@scriptlet no-fetch-if prevent-fetch
function noFetchIf(props = '', body = '') {
  if (!props) return;
  const matches = steedRequestMatcher(props);
  const named = { emptyObj: '{}', emptyArr: '[]', emptyStr: '' };
  const text = steedNative.hasOwn(named, body) ? named[body] : '';
  steedWrap(window, 'fetch', (target, self, args) => {
    let details;
    try {
      details = steedRequestOf(args);
    } catch (error) {
      return steedNative.apply(target, self, args);
    }
    if (!matches(details)) return steedNative.apply(target, self, args);
    const response = new Response(text, { status: 200, statusText: 'OK' });
    try {
      steedNative.defineProperty(response, 'url', { value: details.url });
    } catch (error) {}
    return Promise.resolve(response);
  });
}

//@scriptlet no-xhr-if prevent-xhr
function noXhrIf(props = '', body = '') {
  if (!props) return;
  steedXhrPrevent(props, body === 'true' ? '' : body);
}

//@scriptlet no-setTimeout-if nostif prevent-setTimeout setTimeout-defuser
function noSetTimeoutIf(needle = '', delay = '') {
  steedNoTimer('setTimeout', needle, delay);
}

//@scriptlet no-setInterval-if nosiif prevent-setInterval setInterval-defuser
function noSetIntervalIf(needle = '', delay = '') {
  steedNoTimer('setInterval', needle, delay);
}

//@scriptlet adjust-setTimeout nano-setTimeout-booster nano-stb
function adjustSetTimeout(needle = '', delay = '1000', boost = '0.05') {
  steedAdjustTimer('setTimeout', needle, delay, boost);
}

//@scriptlet adjust-setInterval nano-setInterval-booster nano-sib
function adjustSetInterval(needle = '', delay = '1000', boost = '0.05') {
  steedAdjustTimer('setInterval', needle, delay, boost);
}

//@scriptlet addEventListener-defuser aeld prevent-addEventListener
function addEventListenerDefuser(type = '', handler = '') {
  if (!type && !handler) return;
  const typeMatches = steedNeedle(type);
  const handlerMatches = steedNeedle(handler);
  steedWrap(EventTarget.prototype, 'addEventListener', (target, self, args) => {
    const [kind, listener] = args;
    const code = listener instanceof Object && typeof listener.handleEvent === 'function'
      ? steedText(listener.handleEvent)
      : steedText(listener);
    if (typeMatches(String(kind)) && handlerMatches(code)) return undefined;
    return steedNative.apply(target, self, args);
  });
}

//@scriptlet no-window-open-if nowoif prevent-window-open window.open-defuser
function noWindowOpenIf(pattern = '') {
  const matches = steedNeedle(pattern);
  steedWrap(window, 'open', (target, self, args) => {
    if (!matches(args[0] === undefined ? '' : String(args[0]))) {
      return steedNative.apply(target, self, args);
    }
    // A window that never opened, for pages that check they got one.
    const noop = function () {};
    return {
      closed: false, opener: window, blur: noop, focus: noop, postMessage: noop,
      close() { this.closed = true; },
      document: { close: noop, open: noop, write: noop, writeln: noop },
      location: { href: 'about:blank', assign: noop, replace: noop },
    };
  });
}

//@scriptlet noeval
function noEval() {
  steedWrap(window, 'eval', () => undefined);
}

//@scriptlet noeval-if prevent-eval-if
function noEvalIf(needle = '') {
  const matches = steedNeedle(needle);
  steedWrap(window, 'eval', (target, self, args) =>
    (matches(String(args[0])) ? undefined : steedNative.apply(target, self, args)));
}

//@scriptlet nowebrtc
function noWebrtc() {
  const noop = function () {};
  const Fake = function (config) {
    this.config = config;
  };
  Fake.prototype = {
    addIceCandidate: noop, addStream: noop, addTrack: noop, close: noop,
    createAnswer: noop, createDataChannel: noop, createOffer: noop,
    getStats: noop, setLocalDescription: noop, setRemoteDescription: noop,
    toString: () => '[object RTCPeerConnection]',
  };
  for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection']) {
    if (window[name]) window[name] = Fake;
  }
}

//@scriptlet remove-attr ra
function removeAttr(raw = '', selector = '', behavior = '') {
  const names = raw.split(/\s*\|\s*/).filter(Boolean);
  if (!names.length) return;
  selector = selector || names.map((name) => '[' + CSS.escape(name) + ']').join(',');
  steedOnElements(selector, behavior, (element) => {
    for (const name of names) element.removeAttribute(name);
  }, names);
}

//@scriptlet remove-class rc
function removeClass(raw = '', selector = '', behavior = '') {
  const names = raw.split(/\s*\|\s*/).filter(Boolean);
  if (!names.length) return;
  selector = selector || names.map((name) => '.' + CSS.escape(name)).join(',');
  steedOnElements(selector, behavior, (element) => {
    element.classList.remove(...names);
  }, ['class']);
}

//@scriptlet remove-node-text rmnt
function removeNodeText(nodeName = '', pattern = '', ...more) {
  if (!pattern) return;
  const matches = steedNeedle(pattern);
  steedNodeText(nodeName, (text) => (matches(text) ? '' : text), steedOptions(more));
}

//@trusted replace-node-text rpnt trusted-replace-node-text trusted-rpnt
function replaceNodeText(nodeName = '', pattern = '', replacement = '', ...more) {
  if (!pattern) return;
  const replace = steedReplacer(pattern, replacement);
  steedNodeText(nodeName, (text) => replace(text) ?? text, steedOptions(more));
}

//@trusted trusted-prevent-dom-bypass
function trustedPreventDomBypass(method = '', property = '') {
  if (!method || !property) return;
  const path = method.split('.');
  const name = path.pop();
  let owner = window;
  for (const link of path) {
    owner = owner[link];
    if (!(owner instanceof Object)) return;
  }
  // A frame the page adds gets this window's (filtered) one, not a clean copy.
  const steer = (frame) => {
    try {
      const other = frame.contentWindow;
      if (!other || other === window) return;
      const links = property.split('.');
      const last = links.pop();
      let from = window;
      let to = other;
      for (const link of links) {
        from = from[link];
        to = to[link];
      }
      to[last] = from[last];
    } catch (error) {}
  };
  steedWrap(owner, name, (target, self, args) => {
    const result = steedNative.apply(target, self, args);
    try {
      const node = args[0];
      if (node instanceof HTMLIFrameElement) steer(node);
      else if (node instanceof Element || node instanceof DocumentFragment) {
        for (const frame of node.querySelectorAll('iframe')) steer(frame);
      }
    } catch (error) {}
    return result;
  });
}

//@scriptlet set-cookie
function setCookie(name = '', value = '', path = '') {
  if (!name || /[;=\s]/.test(name)) return;
  const known = /^(?:|true|false|yes|y|no|n|ok|on|off|accept|accepted|notaccepted|reject|rejected|allow|allowed|disallow|deny|denied|necessary|required|approved|disapproved|hide|hidden|essential|nonessential|checked|unchecked|forbidden|forever|-1|\d{1,5})$/i;
  if (!known.test(value)) return;
  const pair = encodeURIComponent(name) + '=' + encodeURIComponent(value);
  if (document.cookie.split(/;\s*/).includes(pair)) return;
  let cookie = pair;
  if (path !== 'none') cookie += '; path=' + (path.startsWith('/') ? path : '/');
  document.cookie = cookie;
}

//@scriptlet set-local-storage-item
function setLocalStorageItem(key = '', value = '') {
  steedStorage('localStorage', key, value);
}

//@scriptlet set-session-storage-item
function setSessionStorageItem(key = '', value = '') {
  steedStorage('sessionStorage', key, value);
}

//@scriptlet cookie-remover
function cookieRemover(needle = '') {
  const matches = steedNeedle(needle);
  const remove = () => {
    const parts = location.hostname.split('.');
    const domains = ['', location.hostname];
    for (let i = 1; i < parts.length - 1; i++) domains.push('.' + parts.slice(i).join('.'));
    for (const cookie of document.cookie.split(';')) {
      const name = cookie.split('=')[0].trim();
      if (!name || !matches(name)) continue;
      for (const domain of domains) {
        for (const path of ['/', location.pathname]) {
          document.cookie = name + '=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path='
            + path + (domain ? '; domain=' + domain : '');
        }
      }
    }
  };
  remove();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', remove, { once: true });
  }
  window.addEventListener('beforeunload', remove);
}

//@scriptlet nobab bab-defuser
function noBlockAdBlock() {
  steedNoAdBlockCheck(['BlockAdBlock']);
}

//@scriptlet nofab fuckadblock.js-3.2.0
function noFuckAdBlock() {
  steedNoAdBlockCheck(['FuckAdBlock', 'BlockAdBlock', 'SniffAdBlock']);
}

//@scriptlet popads-dummy popads.net
function popadsDummy() {
  for (const name of ['PopAds', 'popns']) {
    try {
      delete window[name];
      steedNative.defineProperty(window, name, { value: {} });
    } catch (error) {}
  }
}
