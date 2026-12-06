// Steed's stand-ins for Chrome extension APIs that Qt WebEngine lacks.
//
// Steed adds this file to each extension it installs and runs it first in the
// extension's background service worker, its pages and its content scripts,
// so an extension that touches a missing API does not stop there.
//
// - tabs: Qt's chrome.tabs is nearly empty. Each content script keeps a port
//   to the background, which keeps the list of tabs from them: query, get,
//   sendMessage (delivered to the content script's runtime.onMessage), update
//   and the tab events work for pages the extension runs in. Extension pages
//   (popups) ask the background. Before a popup opens or the button is
//   clicked, Steed tells the background which tab the window shows, so an
//   extension with no content script there still finds the active tab.
// - permissions: answered from the extension's own manifest.
// - notifications: the web Notification API.
// - menus, scripting, side panel, badges: succeed without effect.
// - bookmarks, history, sessions: Steed's own, for extensions asking for them
//   (extension_data.py).
// - search: Steed searches with the profile's search engine, for extensions
//   asking for it.
// - webNavigation: the top frame's events from Steed, the frames' from the
//   content scripts there; getAllFrames lists each tab's top frame and the
//   frames the content scripts run in (each placed by the frame above it:
//   see contentBridge).
// - offscreen: Qt WebEngine's own offscreen documents end the whole browser
//   (6.11), so Steed opens the document itself, as a hidden page of the
//   extension. Pages' calls are made by the background.
// - declarativeNetRequest dynamic and session rules: Qt's never finish (or
//   end the browser), so Steed keeps and applies them (extension_rules.py).
// - i18n.getMessage in the background: Qt's ends the worker; answered from
//   the extension's messages (steed-messages.js, written when installing).
//   In pages Qt's answers "" for every message; ours answers then.
// Existing APIs are never replaced.
(() => {
  const chrome = globalThis.chrome;
  if (!chrome || !chrome.runtime || !chrome.runtime.id || globalThis.__steedShim) return;
  globalThis.__steedShim = true;
  const worker =
    typeof ServiceWorkerGlobalScope !== "undefined" && globalThis instanceof ServiceWorkerGlobalScope;
  const page = !worker && location.protocol === "chrome-extension:";
  const content = !worker && !page;
  const PORT = "steed-tab";
  const BRIDGE = "steed-bridge";
  // How long a frame's first messages wait to learn its tab.
  const FRAME_WAIT_MS = 5000;
  const manifest = chrome.runtime.getManifest ? chrome.runtime.getManifest() : {};

  const event = () => {
    const listeners = new Set();
    return {
      addListener: (f) => listeners.add(f),
      removeListener: (f) => listeners.delete(f),
      hasListener: (f) => listeners.has(f),
      hasListeners: () => listeners.size > 0,
      dispatch: (...args) => listeners.forEach((f) => f(...args)),
    };
  };
  // Chrome APIs take a callback or return a promise.
  const answer = (value, callback) => {
    if (typeof callback === "function") {
      setTimeout(() => callback(value), 0);
      return undefined;
    }
    return Promise.resolve(value);
  };
  const last = (args) => (typeof args[args.length - 1] === "function" ? args[args.length - 1] : null);
  const quiet = (value) => (...args) => answer(value, last(args));
  // A call with a trailing callback, or returning a promise, like Chrome.
  const settle = (args, run) => {
    const callback = last(args);
    if (callback) args = args.slice(0, -1);
    const result = Promise.resolve().then(() => run(args));
    if (callback) {
      result.then(callback, () => callback(undefined));
      return undefined;
    }
    return result;
  };

  // chrome.i18n.getMessage from the extension's messages, as Chrome reads them:
  // $name$ placeholders, $1-$9 substitutions, $$ for a dollar sign.
  const getMessage = (name, substitutions) => {
    const key = String(name ?? "");
    const ui = (chrome.i18n && chrome.i18n.getUILanguage ? chrome.i18n.getUILanguage() : "en").replace("-", "_");
    const predefined = {
      "@@extension_id": chrome.runtime.id, "@@ui_locale": ui, "@@bidi_dir": "ltr",
      "@@bidi_reversed_dir": "rtl", "@@bidi_start_edge": "left", "@@bidi_end_edge": "right",
    };
    if (Object.hasOwn(predefined, key)) return predefined[key];
    const entry = (globalThis.__steedMessages || {})[key.toLowerCase()];
    if (!entry || typeof entry.message !== "string") return "";
    const values = substitutions === undefined || substitutions === null
      ? [] : (Array.isArray(substitutions) ? substitutions : [substitutions]).map(String);
    const numbered = (text) => text.replace(/\$(\d)/g, (_, digit) => values[Number(digit) - 1] ?? "");
    const placeholders = Object.fromEntries(
      Object.entries(entry.placeholders || {}).map(([k, v]) => [k.toLowerCase(), String((v && v.content) ?? "")]),
    );
    return entry.message
      .split("$$")
      .map((part) => numbered(part.replace(/\$([A-Za-z0-9_@]+)\$/g, (whole, n) =>
        Object.hasOwn(placeholders, n.toLowerCase()) ? numbered(placeholders[n.toLowerCase()]) : whole)))
      .join("$");
  };

  const stubs = new Set();
  const add = (name, api) => {
    if (!chrome[name]) {
      chrome[name] = api;
      stubs.add(name);
    }
  };
  // Give a stand-in (never a real API) working members.
  const own = (name, members) => {
    if (stubs.has(name)) Object.assign(chrome[name], members);
  };
  // Replace a member Qt has but cannot carry out here.
  const replace = (target, name, value) => {
    try {
      Object.defineProperty(target, name, { value, configurable: true, writable: true });
    } catch (error) {
      // Not replaceable in this engine.
    }
  };
  // Fill in members missing from an API Qt has only in part.
  const fill = (name, members) => {
    if (!chrome[name]) chrome[name] = {};
    for (const [key, value] of Object.entries(members)) {
      if (chrome[name][key] === undefined) {
        try {
          chrome[name][key] = value;
        } catch (error) {
          // Read-only in this engine: leave it.
        }
      }
    }
  };
  // Show the extension's listeners its own messages and ports only, as Chrome
  // would pass them: change returns the arguments to pass, or null to hide.
  const screen = (event, change) => {
    if (!event || !event.addListener) return;
    const wrapped = new Map();
    const add = event.addListener.bind(event);
    const remove = event.removeListener.bind(event);
    const has = event.hasListener.bind(event);
    try {
      event.addListener = (listener) => {
        const filter = (...args) => {
          const passed = change(args);
          return passed ? listener(...passed) : undefined;
        };
        wrapped.set(listener, filter);
        add(filter);
      };
      event.removeListener = (listener) => remove(wrapped.get(listener) || listener);
      event.hasListener = (listener) => has(wrapped.get(listener) || listener);
    } catch (error) {
      // Not replaceable here: Steed's messages stay visible, and harmless.
    }
    return wrapped;
  };
  // Hand a message to runtime.onMessage listeners, like Chrome: the first
  // answer wins; returning true or a promise means it comes later.
  // reply(response, handled): handled is false when nothing was listening,
  // so another receiver's answer can still win.
  const deliverTo = (listeners, message, sender, reply) => {
    listeners = [...listeners];
    let answered = false;
    let waiting = false;
    const respond = (response) => {
      if (!answered) {
        answered = true;
        reply(response, listeners.length > 0);
      }
    };
    for (const listener of listeners) {
      try {
        const result = listener(message, sender, respond);
        if (result === true) waiting = true;
        else if (result && typeof result.then === "function") {
          waiting = true;
          result.then(respond, () => respond(undefined));
        }
      } catch (error) {
        console.error(error);
      }
    }
    if (!waiting) respond(undefined);
  };
  const ours = (message) => message && typeof message === "object" && message.__steed;
  const TAG = "\u0000steed:";
  // A content script's messages and ports carry its tab and frame (Qt leaves
  // sender.tab and sender.frameId out).
  // frameTab: the tab a frame was placed in (see contentBridge), if known.
  const unwrapMessage = (tabOf, frameTab = () => 0) => ([message, sender, respond]) => {
    if (!ours(message)) return [message, sender, respond];
    if (message.__steed !== "envelope") return null;
    const id = message.tab || (message.frame ? frameTab(message.frame) : 0);
    const tab = id ? tabOf(id, sender) : undefined;
    return [message.message, { ...sender, tab, frameId: message.frame }, respond];
  };
  const ports = new WeakMap();
  const unwrapPort = (tabOf, frameTab = () => 0) => ([port]) => {
    if (port.name === PORT || port.name === BRIDGE) return null;
    const at = port.name.indexOf(TAG);
    if (at < 0) return [port];
    if (!ports.has(port)) {
      const [tabId, frame] = port.name.slice(at + TAG.length).split(":").map(Number);
      const name = port.name.slice(0, at);
      const sender = { ...port.sender, frameId: frame };
      // A frame's port can come before the frame is placed: its tab is
      // looked up when asked for.
      let tab;
      Object.defineProperty(sender, "tab", {
        enumerable: true,
        get: () => {
          const id = tabId || (frame ? frameTab(frame) : 0);
          if (tab === undefined && id) tab = tabOf(id, port.sender);
          return tab;
        },
      });
      ports.set(
        port,
        new Proxy(port, {
          get: (target, key) => {
            if (key === "name") return name;
            if (key === "sender") return sender;
            const value = Reflect.get(target, key);
            return typeof value === "function" ? value.bind(target) : value;
          },
        }),
      );
    }
    return [ports.get(port)];
  };

  syncStorage();
  if (content) {
    contentBridge();
    return;
  }

  // Qt WebEngine has chrome.storage.sync but every call fails ("not
  // available in this instance"). Keep "sync" data in local storage under a
  // prefix instead, shown to the extension as sync. (Steed's own sync between
  // computers does not carry it.)
  function syncStorage() {
    const storage = chrome.storage;
    if (!storage || !storage.local || !storage.onChanged) return;
    const local = storage.local;
    const prefix = "__steedSync:";
    const names = (keys) =>
      keys == null ? null : typeof keys === "string" ? [keys] : Array.isArray(keys) ? keys : Object.keys(keys);
    const localGet = local.get.bind(local);
    const unprefixed = (items, keep) => {
      const result = {};
      for (const [key, value] of Object.entries(items || {})) {
        if (key.startsWith(prefix) === keep) result[keep ? key.slice(prefix.length) : key] = value;
      }
      return result;
    };
    const onChanged = event();
    const area = {
      QUOTA_BYTES: 102400,
      QUOTA_BYTES_PER_ITEM: 8192,
      MAX_ITEMS: 512,
      MAX_WRITE_OPERATIONS_PER_HOUR: 1800,
      MAX_WRITE_OPERATIONS_PER_MINUTE: 120,
      get: (...args) =>
        settle(args, async ([keys]) => {
          const wanted = names(keys);
          const found = unprefixed(await localGet(wanted && wanted.map((key) => prefix + key)), true);
          const defaults = keys && typeof keys === "object" && !Array.isArray(keys) ? keys : {};
          return { ...defaults, ...found };
        }),
      set: (...args) =>
        settle(args, ([items]) =>
          local.set(Object.fromEntries(Object.entries(items || {}).map(([k, v]) => [prefix + k, v]))),
        ),
      remove: (...args) => settle(args, ([keys]) => local.remove(names(keys).map((key) => prefix + key))),
      clear: (...args) =>
        settle(args, async () => {
          const all = await localGet(null);
          await local.remove(Object.keys(all).filter((key) => key.startsWith(prefix)));
        }),
      getBytesInUse: quiet(0),
      setAccessLevel: quiet(undefined),
      onChanged,
    };
    try {
      Object.defineProperty(storage, "sync", { value: area, configurable: true, writable: true });
    } catch (error) {
      return;
    }
    // Local reads and change events leave the "sync" keys out.
    try {
      local.get = (...args) =>
        settle(args, async ([keys]) => (keys == null ? unprefixed(await localGet(null), false) : localGet(keys)));
    } catch (error) {
      // Read-only: the prefixed keys show in local.get(null).
    }
    const split = (changes) => [unprefixed(changes, true), unprefixed(changes, false)];
    storage.onChanged.addListener((changes, areaName) => {
      if (areaName !== "local") return;
      const [synced] = split(changes);
      if (Object.keys(synced).length) onChanged.dispatch(synced);
    });
    screenStorage(storage.onChanged, split);
  }

  function screenStorage(changed, split) {
    const wrapped = new Map();
    const add = changed.addListener.bind(changed);
    const remove = changed.removeListener.bind(changed);
    try {
      changed.addListener = (listener) => {
        const filter = (changes, areaName) => {
          if (areaName !== "local") return listener(changes, areaName);
          const [synced, rest] = split(changes);
          if (Object.keys(synced).length) listener(synced, "sync");
          if (Object.keys(rest).length) listener(rest, "local");
        };
        wrapped.set(listener, filter);
        add(filter);
      };
      changed.removeListener = (listener) => remove(wrapped.get(listener) || listener);
    } catch (error) {
      // Not replaceable: listeners see the prefixed keys as local.
    }
  }

  function contentBridge() {
    const top = window.top === window;
    const id = Math.floor(Math.random() * 2 ** 30) + 1;
    const frame = top ? 0 : id;
    // The top frame names its tab. A frame cannot learn its tab from the
    // engine: it tells the background a secret of its own and posts it to the
    // frame above it, whose script (this extension's) passes it on with its
    // own tab, so the background knows where the frame is ("placed"). Its
    // first messages wait for that, so they carry sender.tab as in Chrome.
    let tabId = top ? id : 0;
    let parentFrame = top ? -1 : null;
    // Placed once already: a background started again hears no navigation
    // events for this document a second time.
    let told = false;
    const nonce = top ? "" : Array.from(crypto.getRandomValues(new Uint32Array(4)), (n) => n.toString(16)).join("");
    let settled = top;
    let markPlaced = () => {};
    const placed = top
      ? Promise.resolve()
      : new Promise((resolve) => {
          markPlaced = resolve;
          setTimeout(resolve, FRAME_WAIT_MS);
        });
    placed.then(() => {
      settled = true;
    });
    const sendMessage = chrome.runtime.sendMessage.bind(chrome.runtime);
    const connectTo = chrome.runtime.connect.bind(chrome.runtime);
    try {
      chrome.runtime.sendMessage = (...args) => {
        const at = typeof args[0] === "string" && /^[a-p]{32}$/.test(args[0]) && args.length > 1 ? 1 : 0;
        const message = args[at];
        const send = () => {
          args[at] = { __steed: "envelope", tab: tabId, frame, message };
          return sendMessage(...args);
        };
        if (settled) return send();
        if (typeof args[args.length - 1] === "function") {
          placed.then(send).catch(() => {});
          return undefined;
        }
        return placed.then(send);
      };
      chrome.runtime.connect = (...args) => {
        const at = typeof args[0] === "string" ? 1 : 0;
        const info = { ...(args[at] || {}) };
        info.name = `${info.name || ""}${TAG}${tabId}:${frame}`;
        args[at] = info;
        return connectTo(...args);
      };
    } catch (error) {
      // Read-only here: sender.tab stays missing.
    }
    if (chrome.dom === undefined) {
      chrome.dom = { openOrClosedShadowRoot: (element) => element.openOrClosedShadowRoot?.() ?? element.shadowRoot };
    }
    // Chrome gives content scripts chrome.extension too; Qt does not (Vimium
    // reads inIncognitoContext there). Extensions never run in incognito.
    if (chrome.extension === undefined) {
      chrome.extension = { inIncognitoContext: false, getURL: (path) => chrome.runtime.getURL(path) };
    }
    const listeners = new Set();
    const listen = chrome.runtime.onMessage.addListener.bind(chrome.runtime.onMessage);
    const unlisten = chrome.runtime.onMessage.removeListener.bind(chrome.runtime.onMessage);
    try {
      chrome.runtime.onMessage.addListener = (listener) => {
        listeners.add(listener);
        listen(listener);
      };
      chrome.runtime.onMessage.removeListener = (listener) => {
        listeners.delete(listener);
        unlisten(listener);
      };
    } catch (error) {
      return;
    }
    const info = () => ({
      id,
      url: location.href,
      title: document.title,
      visible: document.visibilityState === "visible",
      focused: document.hasFocus(),
      status: document.readyState === "complete" ? "complete" : "loading",
      // The same in every script world of this document: Steed matches its
      // tab by it.
      started: performance.timeOrigin,
    });
    let port = null;
    const send = (message) => {
      try {
        port && port.postMessage(message);
      } catch (error) {
        port = null;
      }
    };
    const deliver = (message, reply) => deliverTo(listeners, message, { id: chrome.runtime.id }, reply);
    // A frame below this one says who it is: pass it on, but only when it
    // really is one of this page's frames (the page cannot pose as one).
    const KEY = `__steedFrame:${chrome.runtime.id}`;
    const below = (source, deep) => {
      const queue = [window];
      for (let seen = 0; queue.length && seen < 500; seen++) {
        const at = queue.shift();
        try {
          for (let i = 0; i < at.frames.length; i++) {
            if (at.frames[i] === source) return true;
            if (deep) queue.push(at.frames[i]);
          }
        } catch (error) {
          // A frame gone meanwhile.
        }
      }
      return false;
    };
    window.addEventListener("message", (event) => {
      const data = event.data;
      const secret = data && typeof data === "object" ? data[KEY] : undefined;
      if (typeof secret !== "string" || !event.source || event.source === window) return;
      const direct = below(event.source, false);
      if (direct || (top && data.deep === true && below(event.source, true))) {
        send({ type: "child", nonce: secret, direct });
      }
    });
    // Told again a few times: the frame above may start its scripts later.
    const announce = () => {
      let delay = 0;
      const post = () => {
        if (tabId) return;
        try {
          window.parent.postMessage({ [KEY]: nonce }, "*");
          if (window.parent !== window.top) window.top.postMessage({ [KEY]: nonce, deep: true }, "*");
        } catch (error) {
          // Detached meanwhile.
        }
        delay = delay ? delay * 2 : 50;
        if (delay <= 4000) setTimeout(post, delay);
      };
      post();
    };
    const connect = () => {
      try {
        port = connectTo({ name: PORT });
      } catch (error) {
        return; // The extension was switched off or removed.
      }
      port.onMessage.addListener((message) => {
        if (message.type === "message") {
          deliver(message.message, (response, handled) =>
            send({ type: "response", ask: message.ask, response, handled }),
          );
        } else if (message.type === "placed" && !top) {
          tabId = message.tab;
          parentFrame = message.parent;
          told = true;
          markPlaced();
        } else if (message.type === "navigate" && top) {
          location.href = message.url;
        } else if (message.type === "reload" && top) {
          location.reload();
        }
      });
      // The background stops when idle; connect again when it does.
      port.onDisconnect.addListener(() => {
        port = null;
        setTimeout(connect, 1000);
      });
      if (top) {
        send({ type: "hello", tab: info() });
      } else {
        // Once placed, a frame says where it is itself (a new background
        // knows no frames).
        send({
          type: "frame",
          frame: { id, nonce, url: location.href },
          tab: tabId,
          parent: parentFrame,
          state: document.readyState,
          told,
        });
        announce();
      }
    };
    connect();
    if (!top) {
      // How far this frame's document has come, for webNavigation's
      // onDOMContentLoaded and onCompleted (only the top frame stands for
      // its tab).
      document.addEventListener("readystatechange", () => send({ type: "frameState", state: document.readyState }));
      return;
    }
    let last = "";
    const update = () => {
      const tab = info();
      const now = JSON.stringify(tab);
      if (now !== last) {
        last = now;
        send({ type: "update", tab });
      }
    };
    for (const name of ["focus", "blur", "load", "pageshow"]) window.addEventListener(name, update);
    document.addEventListener("visibilitychange", update);
    document.addEventListener("readystatechange", update);
    // Titles and in-page address changes (single-page sites) have no event.
    setInterval(update, 1000);
  }

  const strings = (value) => (Array.isArray(value) ? value.filter((x) => typeof x === "string") : []);
  const asked = strings(manifest.permissions);
  // Whether the manifest asks for a permission (in the background, where
  // "asked" is also its count of questions to Steed).
  const wants = (permission) => asked.includes(permission);
  const granted = {
    permissions: asked.filter((p) => !p.includes("://") && p !== "<all_urls>"),
    origins: [...strings(manifest.host_permissions), ...asked.filter((p) => p.includes("://") || p === "<all_urls>")],
  };
  const hostOf = (pattern) => (pattern === "<all_urls>" ? "*" : (pattern.split("://")[1] || "").split("/")[0]);
  const covers = (have, want) => {
    const host = hostOf(have);
    const wanted = hostOf(want);
    if (host === "*") return true;
    if (host.startsWith("*.")) return wanted === host.slice(2) || wanted.endsWith(host.slice(1));
    return host === wanted;
  };
  const holds = (query = {}) =>
    strings(query.permissions).every((p) => granted.permissions.includes(p)) &&
    strings(query.origins).every((o) => granted.origins.some((g) => covers(g, o)));
  add("permissions", {
    getAll: (callback) => answer({ permissions: [...granted.permissions], origins: [...granted.origins] }, callback),
    contains: (query, callback) => answer(holds(query), callback),
    // Steed grants only what the manifest asks for, at install.
    request: (query, callback) => answer(holds(query), callback),
    remove: (query, callback) => answer(false, callback),
    onAdded: event(),
    onRemoved: event(),
  });

  const menus = {
    create: (properties, callback) => {
      if (typeof callback === "function") setTimeout(callback, 0);
      return (properties && properties.id) || 1;
    },
    update: quiet(undefined),
    remove: quiet(undefined),
    removeAll: quiet(undefined),
    onClicked: event(),
    onShown: event(),
    onHidden: event(),
    ContextType: { ALL: "all", PAGE: "page", SELECTION: "selection", LINK: "link", IMAGE: "image", ACTION: "action" },
  };
  add("contextMenus", menus);

  add("notifications", {
    create: (...args) => {
      const callback = last(args);
      const id = typeof args[0] === "string" ? args[0] : `steed-${Date.now()}`;
      const options = (typeof args[0] === "string" ? args[1] : args[0]) || {};
      const title = options.title || manifest.name || "";
      const body = { body: options.message || "", icon: options.iconUrl, tag: id };
      try {
        if (globalThis.registration && globalThis.registration.showNotification) {
          globalThis.registration.showNotification(title, body);
        } else if (globalThis.Notification) {
          new Notification(title, body);
        }
      } catch (error) {
        // Notifications not allowed: like Chrome with them switched off.
      }
      return answer(id, callback);
    },
    update: quiet(false),
    clear: quiet(true),
    getAll: quiet({}),
    getPermissionLevel: quiet("granted"),
    onClicked: event(),
    onClosed: event(),
    onButtonClicked: event(),
  });

  const unavailable = (name) => (...args) => {
    const error = new Error(`chrome.${name} is not available in Steed`);
    const callback = last(args);
    if (callback) {
      setTimeout(() => callback(undefined), 0);
      return undefined;
    }
    return Promise.reject(error);
  };
  add("scripting", {
    executeScript: unavailable("scripting.executeScript"),
    insertCSS: unavailable("scripting.insertCSS"),
    removeCSS: quiet(undefined),
    registerContentScripts: quiet(undefined),
    unregisterContentScripts: quiet(undefined),
    updateContentScripts: quiet(undefined),
    getRegisteredContentScripts: quiet([]),
    ExecutionWorld: { ISOLATED: "ISOLATED", MAIN: "MAIN" },
  });
  add("userScripts", {
    register: quiet(undefined),
    unregister: quiet(undefined),
    update: quiet(undefined),
    getScripts: quiet([]),
    configureWorld: quiet(undefined),
  });
  add("webNavigation", {
    getFrame: quiet(null),
    getAllFrames: quiet([]),
    onBeforeNavigate: event(),
    onCommitted: event(),
    onDOMContentLoaded: event(),
    onCompleted: event(),
    onErrorOccurred: event(),
    onHistoryStateUpdated: event(),
    onReferenceFragmentUpdated: event(),
    onCreatedNavigationTarget: event(),
    onTabReplaced: event(),
  });
  // Bookmarks, history and recently closed tabs and windows: Steed's own
  // (extension_data.py), for an extension asking for them in its manifest;
  // as in Chrome, others have none of these. The background asks Steed, and
  // pages ask the background; events come from Steed to the background, which
  // passes them on to the extension's pages.
  const DATA = {
    bookmarks: {
      methods: ["get", "getChildren", "getRecent", "getSubTree", "getTree", "search", "create", "update", "move",
        "remove", "removeTree"],
      events: ["onCreated", "onRemoved", "onChanged", "onMoved", "onChildrenReordered", "onImportBegan",
        "onImportEnded"],
      constants: { MAX_WRITE_OPERATIONS_PER_HOUR: 1000000, MAX_SUSTAINED_WRITE_OPERATIONS_PER_MINUTE: 1000000 },
    },
    history: {
      methods: ["search", "getVisits", "addUrl", "deleteUrl", "deleteRange", "deleteAll"],
      events: ["onVisited", "onVisitRemoved"],
      constants: {},
    },
    sessions: {
      methods: ["getRecentlyClosed", "getDevices", "restore"],
      events: ["onChanged"],
      constants: { MAX_SESSION_RESULTS: 25 },
    },
  };
  const dataEvents = {};
  for (const [api, about] of Object.entries(DATA)) {
    if (!asked.includes(api)) continue;
    dataEvents[api] = Object.fromEntries(about.events.map((name) => [name, event()]));
    add(api, { ...about.constants, ...dataEvents[api] });
  }
  const dataApis = (call) => {
    for (const [api, about] of Object.entries(DATA)) {
      if (dataEvents[api]) own(api, Object.fromEntries(about.methods.map((method) => [method, call(api, method)])));
    }
  };
  const dataEvent = (message) => dataEvents[message.api]?.[message.name]?.dispatch(...(message.args || []));
  // Searching with the profile's search engine: Steed opens the results.
  // As in Chrome, only an extension asking for it has chrome.search.
  if (wants("search")) add("search", { query: unavailable("search.query") });
  add("sidePanel", {
    setOptions: quiet(undefined),
    getOptions: quiet({}),
    setPanelBehavior: quiet(undefined),
    getPanelBehavior: quiet({ openPanelOnActionClick: false }),
    open: unavailable("sidePanel.open"),
  });
  add("action", {
    setBadgeText: quiet(undefined),
    getBadgeText: quiet(""),
    setBadgeBackgroundColor: quiet(undefined),
    getBadgeBackgroundColor: quiet([0, 0, 0, 0]),
    setBadgeTextColor: quiet(undefined),
    setIcon: quiet(undefined),
    setTitle: quiet(undefined),
    getTitle: quiet(manifest.name || ""),
    setPopup: quiet(undefined),
    getPopup: quiet(""),
    enable: quiet(undefined),
    disable: quiet(undefined),
    isEnabled: quiet(true),
    getUserSettings: quiet({ isOnToolbar: true }),
    onClicked: event(),
  });
  add("commands", {
    getAll: quiet(
      Object.entries(manifest.commands || {}).map(([name, command]) => ({
        name,
        description: (command && command.description) || "",
        shortcut: (command && command.suggested_key && (command.suggested_key.linux || command.suggested_key.default)) || "",
      })),
    ),
    onCommand: event(),
  });
  add("fontSettings", { getFontList: quiet([]), getFont: quiet({ fontId: "" }) });
  add("extension", {
    getURL: (path) => chrome.runtime.getURL(path),
    isAllowedFileSchemeAccess: quiet(false),
    isAllowedIncognitoAccess: quiet(false),
    inIncognitoContext: false,
    getViews: () => [],
    getBackgroundPage: () => null,
  });

  // -- tabs, kept by the background from the content scripts' ports
  const tabEvents = {};
  for (const name of [
    "onCreated", "onUpdated", "onActivated", "onRemoved", "onReplaced", "onMoved",
    "onHighlighted", "onAttached", "onDetached", "onZoomChange",
  ]) {
    tabEvents[name] = event();
  }
  const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const matchUrl = (pattern, url) => {
    if (pattern === "<all_urls>") return /^(https?|wss?|ftp|file):/.test(url);
    const parts = /^(\*|https?|wss?|ftp|file):\/\/([^/]*)(\/.*)$/.exec(pattern);
    if (!parts) return false;
    const scheme = parts[1] === "*" ? "(https?|wss?)" : parts[1];
    const host =
      parts[2] === "*" ? "[^/]*" : parts[2].startsWith("*.") ? "([^/]*\\.)?" + escape(parts[2].slice(2)) : escape(parts[2]);
    const path = escape(parts[3]).replace(/\\\*/g, ".*");
    return new RegExp(`^${scheme}://${host}(:[0-9]+)?${path}$`).test(url);
  };
  const tabMembers = (api) => ({
    TAB_ID_NONE: -1,
    query: (...args) => api("query", args),
    get: (...args) => api("get", args),
    sendMessage: (...args) => api("sendMessage", args),
    update: (...args) => api("update", args),
    reload: (...args) => api("reload", args),
    getCurrent: quiet(undefined),
    remove: (...args) => api("remove", args),
    discard: quiet(undefined),
    getZoom: quiet(1),
    setZoom: quiet(undefined),
    captureVisibleTab: unavailable("tabs.captureVisibleTab"),
    ...tabEvents,
  });
  let windowCreate = null;
  if (worker) {
    const tabs = new Map(); // id -> { port, tab }
    // Frames below the top one, by their own ids: { port, tabId (once
    // placed), parent (frame id; 0 the top frame, -1 not known), url, nonce }.
    const frames = new Map();
    // Frames vouched for by the frame above them (or the top one), waiting
    // for the frame's own hello or for the frame above to be placed.
    const claims = [];
    const frameTab = (frame) => frames.get(frame)?.tabId || 0;
    // webNavigation's events for the frames the content scripts run in, once
    // each frame is placed (its tab known), in Chrome's order. A frame's
    // document is seen once it exists, so onBeforeNavigate comes with
    // onCommitted. The top frame's come from Steed (see fromSteed).
    const navigating = wants("webNavigation");
    const STAGES = ["onBeforeNavigate", "onCommitted", "onDOMContentLoaded", "onCompleted"];
    const reached = (state) => (state === "complete" ? 4 : state === "interactive" ? 3 : 2);
    const frameEvents = (frameId) => {
      const known = frames.get(frameId);
      if (!navigating || !known || !known.tabId) return;
      if (!known.direct && !known.late) {
        // Placed by the top frame alone: the frame right above it may still
        // say it is its own, and so name its parent. Wait a little for that.
        known.waiting ??= setTimeout(() => {
          known.late = true;
          frameEvents(frameId);
        }, 1500);
        return;
      }
      const upTo = reached(known.state);
      while (known.sent < upTo) {
        const name = STAGES[known.sent++];
        const details = {
          tabId: known.tabId,
          frameId,
          parentFrameId: Math.max(known.parent, 0),
          url: known.url,
          processId: -1,
          timeStamp: Date.now(),
          frameType: "sub_frame",
          documentLifecycle: "active",
        };
        if (name === "onCommitted") Object.assign(details, { transitionType: "auto_subframe", transitionQualifiers: [] });
        chrome.webNavigation?.[name]?.dispatch(details);
      }
    };
    const placeFrames = () => {
      let more = true;
      while (more) {
        more = false;
        for (let i = claims.length - 1; i >= 0; i--) {
          const claim = claims[i];
          if (Date.now() - claim.at > 30000) {
            claims.splice(i, 1);
            continue;
          }
          const found = [...frames.entries()].find(([, known]) => known.nonce === claim.nonce);
          const tabId = claim.byFrame ? frameTab(claim.byFrame) : claim.byTab;
          if (!found || !tabId) continue;
          claims.splice(i, 1);
          const [childId, child] = found;
          if (child.tabId && child.tabId !== tabId) continue; // The first one stands.
          const fresh = !child.tabId;
          child.tabId = tabId;
          if (claim.direct) {
            child.parent = claim.byFrame || 0;
            child.direct = true;
          } else if (child.parent < 0) child.parent = 0;
          try {
            child.port.postMessage({ type: "placed", tab: tabId, parent: child.parent });
          } catch (error) {
            // The frame went away meanwhile.
          }
          if (fresh || claim.direct) frameEvents(childId);
          more = more || fresh;
        }
      }
    };
    let focused = null;
    let asks = 0;
    const answers = new Map();
    const tabOf = (id) => {
      const known = tabs.get(id);
      if (!known) return undefined;
      const tab = known.tab;
      return {
        id,
        index: [...tabs.keys()].indexOf(id),
        windowId: 1,
        url: tab.url,
        title: tab.title,
        status: tab.status,
        active: id === focused,
        highlighted: id === focused,
        selected: id === focused,
        pinned: false,
        audible: false,
        discarded: false,
        autoDiscardable: true,
        incognito: false,
        groupId: -1,
        mutedInfo: { muted: false },
      };
    };
    const query = (q = {}) =>
      [...tabs.keys()].map(tabOf).filter(
        (tab) =>
          (q.active === undefined || tab.active === q.active) &&
          (q.highlighted === undefined || tab.highlighted === q.highlighted) &&
          (q.status === undefined || tab.status === q.status) &&
          (q.title === undefined || tab.title === q.title) &&
          (q.url === undefined || [].concat(q.url).some((p) => matchUrl(p, tab.url))) &&
          (q.windowId === undefined || q.windowId === 1 || q.windowId === -2) &&
          !q.pinned &&
          !q.audible,
      );
    const control = (id, message) => {
      try {
        tabs.get(id)?.port?.postMessage(message);
      } catch (error) {
        // The tab went away meanwhile.
      }
    };
    // The tab a window shows, as Steed tells it (before the extension's popup
    // or button acts on "the active tab"): an extension with no content
    // script there knows of no tab at all otherwise, and uBlock Origin Lite's
    // popup stayed empty. Kept without a port, and only the latest one.
    const showing = (info) => {
      if (!info || typeof info.url !== "string") return;
      let id = null;
      for (const [other, known] of tabs) {
        const same = info.started ? known.tab.started === info.started : known.tab.url === info.url;
        if (same && id === null) id = other;
        else if (!known.port) tabs.delete(other);
      }
      if (id === null) {
        id = Math.floor(Math.random() * 2 ** 30) + 1;
        tabs.set(id, { port: null, tab: { ...info, id } });
      } else if (!tabs.get(id).port) {
        tabs.get(id).tab = { ...info, id };
      }
      focused = id;
      listTabs();
    };
    const methods = {
      query: ([q]) => query(q),
      get: ([id]) => {
        const tab = tabOf(id);
        if (!tab) throw new Error(`No tab with id: ${id}.`);
        return tab;
      },
      // To the tab's content script and, through Steed, to scripts injected
      // there: the first answer from a listener wins, as in Chrome.
      // Without a frameId, to every frame of the tab, as in Chrome.
      sendMessage: ([id, message, options]) =>
        new Promise((resolve, reject) => {
          const wanted = options && typeof options === "object" ? options.frameId : undefined;
          const every = wanted === undefined || wanted === null;
          const ports = [];
          if ((every || wanted === 0) && tabs.get(id)?.port) ports.push(tabs.get(id).port);
          for (const [frameId, known] of frames) {
            if (known.tabId === id && (every || frameId === wanted)) ports.push(known.port);
          }
          const worlds = Boolean(bridge) && (every || wanted === 0);
          const known = ports.length > 0;
          const nowhere = () => new Error("Could not establish connection. Receiving end does not exist.");
          let left = ports.length + (worlds ? 1 : 0);
          if (!left) {
            reject(nowhere());
            return;
          }
          const ask = ++asks;
          let heard = false;
          answers.set(ask, (response, handled) => {
            if (!answers.has(ask)) return;
            heard = heard || handled;
            if (handled) {
              answers.delete(ask);
              resolve(response);
            } else if (--left === 0) {
              answers.delete(ask);
              heard || known ? resolve(undefined) : reject(nowhere());
            }
          });
          for (const port of ports) {
            try {
              port.postMessage({ type: "message", ask, message });
            } catch (error) {
              answers.get(ask)?.(undefined, false);
            }
          }
          if (worlds) toSteed({ type: "toWorld", ask, tabId: id, message });
        }),
      update: ([id, props]) => {
        if (typeof id === "object") [id, props] = [focused, id];
        if (props && props.url) control(id, { type: "navigate", url: props.url });
        if (props && props.active && bridge) toSteed({ type: "activateTab", tabId: id });
        return tabOf(id);
      },
      // Steed closes the tabs (through the bridge page).
      remove: ([ids]) => (bridge ? askSteed({ type: "closeTabs", ids: [].concat(ids) }) : undefined),
      reload: ([id]) => {
        control(id ?? focused, { type: "reload" });
      },
    };
    fill("tabs", {
      ...tabMembers((method, args) => settle(args, methods[method])),
      // Steed opens it in a tab of the profile's window.
      create: (...args) =>
        settle(args, async ([props = {}]) => {
          const active = props.active !== false;
          if (bridge) await askSteed({ type: "openTab", url: props.url || "", active });
          else globalThis.clients?.openWindow?.(props.url || "about:blank").catch(() => {});
          return { id: -1, url: props.url, pendingUrl: props.url, active, windowId: 1 };
        }),
    });
    // Given to chrome.windows once that stand-in exists (below).
    windowCreate = (...args) =>
      settle(args, async ([props = {}]) => {
        const urls = [].concat(props.url || []);
        if (bridge) await askSteed({ type: "openWindow", urls });
        return { id: 2, focused: true, type: "normal", tabs: [] };
      });
    const options = (manifest.options_ui && manifest.options_ui.page) || manifest.options_page;
    // Qt's own fails ("Could not create an options page"): Steed opens a tab.
    replace(chrome.runtime, "openOptionsPage", (...args) =>
      settle(args, async () => {
        if (!options) throw new Error("This extension has no options page.");
        await askSteed({ type: "openTab", url: chrome.runtime.getURL(options), active: true });
      }),
    );
    // Errors and console.error from the background, for Manage Extensions.
    const report = (message, source, line) =>
      toSteed({ type: "error", message: String(message).slice(0, 2000), source: String(source || ""), line: line || 0 });
    globalThis.addEventListener?.("error", (event) => report(event.message, event.filename, event.lineno));
    globalThis.addEventListener?.("unhandledrejection", (event) =>
      report("Uncaught (in promise) " + (event.reason && (event.reason.stack || event.reason.message) || event.reason), "", 0),
    );
    const logError = console.error.bind(console);
    console.error = (...args) => {
      logError(...args);
      report(args.map((a) => (a && a.stack) || (typeof a === "object" ? JSON.stringify(a) : String(a))).join(" "), "console", 0);
    };
    chrome.runtime.onConnect.addListener((port) => {
      if (port.name !== PORT) return;
      let id = null; // The tab a top frame stands for,
      let frameId = null; // or the frame below it this is.
      port.onMessage.addListener((message) => {
        if (message.type === "response") {
          answers.get(message.ask)?.(message.response, message.handled !== false);
          return;
        }
        if (message.type === "frame") {
          const about = message.frame || {};
          if (!Number.isInteger(about.id) || about.id <= 0) return;
          frameId = about.id;
          const state = String(message.state || "loading");
          frames.set(frameId, {
            port,
            tabId: Number.isInteger(message.tab) ? message.tab : 0,
            parent: Number.isInteger(message.parent) ? message.parent : -1,
            url: String(about.url || ""),
            nonce: String(about.nonce || ""),
            state,
            // Told before, to a background since stopped: no events again.
            sent: message.told ? reached(state) : 0,
            direct: Boolean(message.told),
          });
          frameEvents(frameId);
          placeFrames();
          return;
        }
        if (message.type === "frameState") {
          const known = frames.get(frameId);
          if (known && known.port === port) {
            known.state = String(message.state || "");
            frameEvents(frameId);
          }
          return;
        }
        if (message.type === "child") {
          claims.push({ nonce: String(message.nonce || ""), direct: Boolean(message.direct), byFrame: frameId, byTab: id, at: Date.now() });
          if (claims.length > 500) claims.shift();
          placeFrames();
          return;
        }
        if (frameId !== null) return; // Only top frames stand for tabs.
        const tab = message.tab;
        const before = tabs.get(tab.id)?.tab;
        id = tab.id;
        for (const [other, known] of tabs) {
          // The same document as one Steed told about: this one stands for it.
          if (!known.port && known.tab.started === tab.started) {
            tabs.delete(other);
            if (focused === other) focused = id;
          }
        }
        tabs.set(id, { port, tab });
        if (!before) tabEvents.onCreated.dispatch(tabOf(id));
        if (tab.visible && (tab.focused || focused === null) && focused !== id) {
          const previousTabId = focused ?? undefined;
          focused = id;
          tabEvents.onActivated.dispatch({ tabId: id, windowId: 1, previousTabId });
        }
        const changes = {};
        for (const key of ["url", "status", "title"]) {
          if (!before || before[key] !== tab[key]) changes[key] = tab[key];
        }
        if (Object.keys(changes).length) tabEvents.onUpdated.dispatch(id, changes, tabOf(id));
        listTabs();
      });
      port.onDisconnect.addListener(() => {
        if (frameId !== null && frames.get(frameId)?.port === port) frames.delete(frameId);
        if (id === null || tabs.get(id)?.port !== port) return;
        tabs.delete(id);
        if (focused === id) focused = null;
        tabEvents.onRemoved.dispatch(id, { windowId: 1, isWindowClosing: false });
        listTabs();
      });
    });
    // -- Steed itself, through the extension's bridge page (steed-bridge.html):
    // menus, badges, injected scripts and shortcuts.
    let bridge = null;
    const outbox = [];
    const toSteed = (message) => {
      if (bridge) {
        try {
          bridge.postMessage(message);
          return;
        } catch (error) {
          bridge = null;
        }
      }
      outbox.push(message);
      if (outbox.length > 1000) outbox.shift();
    };
    let listing = false;
    function listTabs() {
      if (listing) return;
      listing = true;
      setTimeout(() => {
        listing = false;
        toSteed({ type: "tabs", tabs: [...tabs.values()].map(({ tab }) => tab) });
      }, 50);
    }
    let asked = 0;
    const waiting = new Map();
    const askSteed = (message) =>
      new Promise((resolve, reject) => {
        const ask = ++asked;
        waiting.set(ask, { resolve, reject });
        toSteed({ ...message, ask });
      });
    const tabFor = (id) => (id ? tabOf(id) || { id, windowId: 1 } : undefined);

    // Offscreen documents, opened by Steed (see extension_bridge).
    if (chrome.offscreen) {
      const steedOffscreen = {
        createDocument: (...args) =>
          settle(args, ([params = {}]) =>
            askSteed({ type: "offscreen", op: "create", url: String(params.url || ""), reasons: params.reasons || [] }),
          ),
        closeDocument: (...args) => settle(args, () => askSteed({ type: "offscreen", op: "close" })),
        hasDocument: (...args) => settle(args, () => askSteed({ type: "offscreen", op: "has" }).then(Boolean)),
      };
      for (const [name, value] of Object.entries(steedOffscreen)) replace(chrome.offscreen, name, value);
    }
    // Network rules, kept and applied by Steed.
    if (chrome.declarativeNetRequest) {
      const rules = chrome.declarativeNetRequest;
      for (const scope of ["Dynamic", "Session"]) {
        const key = scope.toLowerCase();
        replace(rules, `update${scope}Rules`, (...args) =>
          settle(args, ([options = {}]) =>
            askSteed({ type: "rules", op: "update", scope: key, options: JSON.parse(JSON.stringify(options)) }),
          ),
        );
        replace(rules, `get${scope}Rules`, (...args) =>
          settle(args, ([filter]) => askSteed({ type: "rules", op: "get", scope: key, filter: filter || null })),
        );
      }
      // Packaged rulesets: which are on, and rules switched off in them.
      const sets = { getEnabledRulesets: "enabled", updateEnabledRulesets: "updateEnabled",
        updateStaticRules: "updateStatic", getDisabledRuleIds: "disabled" };
      for (const [method, op] of Object.entries(sets)) {
        replace(rules, method, (...args) =>
          settle(args, ([options]) =>
            askSteed({ type: "rules", scope: "static", op, options: options ? JSON.parse(JSON.stringify(options)) : null }),
          ),
        );
      }
    }
    if (chrome.i18n) replace(chrome.i18n, "getMessage", getMessage);
    dataApis((api, method) => (...args) =>
      settle(args, (rest) => askSteed({ type: "data", api, method, args: JSON.parse(JSON.stringify(rest)) })),
    );
    const nativeContexts = chrome.runtime.getContexts ? chrome.runtime.getContexts.bind(chrome.runtime) : null;
    replace(chrome.runtime, "getContexts", (...args) =>
      settle(args, async ([filter = {}]) => {
        const found = nativeContexts
          ? ((await nativeContexts(filter)) || []).filter((c) => c.contextType !== "OFFSCREEN_DOCUMENT")
          : [];
        const types = filter.contextTypes;
        if (!types || types.includes("OFFSCREEN_DOCUMENT")) {
          const url = await askSteed({ type: "offscreen", op: "has" });
          if (url && (!filter.documentUrls || filter.documentUrls.includes(url))) {
            found.push({
              contextType: "OFFSCREEN_DOCUMENT", contextId: "steed-offscreen", documentUrl: url,
              documentOrigin: location.origin, tabId: -1, windowId: -1, frameId: -1, incognito: false,
            });
          }
        }
        return found;
      }),
    );

    const onclicks = new Map();
    let menuIds = 0;
    const plain = (props = {}) => {
      const { onclick, ...rest } = props;
      return JSON.parse(JSON.stringify(rest));
    };
    own("contextMenus", {
      create: (props = {}, callback) => {
        const id = props.id ?? `steed-${++menuIds}`;
        if (typeof props.onclick === "function") onclicks.set(id, props.onclick);
        toSteed({ type: "menu", op: "create", id, props: plain(props) });
        if (typeof callback === "function") setTimeout(callback, 0);
        return id;
      },
      update: (id, props = {}, callback) => {
        if (typeof props.onclick === "function") onclicks.set(id, props.onclick);
        toSteed({ type: "menu", op: "update", id, props: plain(props) });
        return answer(undefined, callback);
      },
      remove: (id, callback) => {
        onclicks.delete(id);
        toSteed({ type: "menu", op: "remove", id });
        return answer(undefined, callback);
      },
      removeAll: (callback) => {
        onclicks.clear();
        toSteed({ type: "menu", op: "removeAll" });
        return answer(undefined, callback);
      },
    });

    const badges = new Map(); // tab id, or "*" for every tab -> {text, color, title}
    const badgeOf = (tabId) => ({ ...(badges.get("*") || {}), ...(badges.get(tabId) || {}) });
    const setBadge = (details = {}, field, value, callback) => {
      const key = details.tabId ?? "*";
      badges.set(key, { ...(badges.get(key) || {}), [field]: value });
      toSteed({ type: "badge", tabId: details.tabId ?? null, field, value });
      return answer(undefined, callback);
    };
    const color = (value) =>
      Array.isArray(value)
        ? `rgba(${value[0]}, ${value[1]}, ${value[2]}, ${(value[3] ?? 255) / 255})`
        : String(value || "");
    own("action", {
      setBadgeText: (details = {}, callback) => setBadge(details, "text", String(details.text ?? ""), callback),
      getBadgeText: (details = {}, callback) => answer(badgeOf(details.tabId).text ?? "", callback),
      setBadgeBackgroundColor: (details = {}, callback) =>
        setBadge(details, "color", color(details.color), callback),
      getBadgeBackgroundColor: (details = {}, callback) => answer(badgeOf(details.tabId).color ?? "", callback),
      setTitle: (details = {}, callback) => setBadge(details, "title", String(details.title ?? ""), callback),
      getTitle: (details = {}, callback) =>
        answer(badgeOf(details.tabId).title ?? manifest.name ?? "", callback),
    });

    // Frames below the top one are found by their address (Steed's frames
    // and the stand-ins' ids meet there).
    const injection = (spec = {}) => {
      const target = spec.target || {};
      const func = spec.func || spec.function;
      return {
        tabId: target.tabId,
        allFrames: Boolean(target.allFrames),
        frames: Array.isArray(target.frameIds)
          ? target.frameIds.map((id) => ({ id, url: id === 0 ? "" : frames.get(id)?.url }))
          : null,
        world: spec.world === "MAIN" ? "MAIN" : "ISOLATED",
        func: typeof func === "function" ? func.toString() : spec.funcSource || null,
        args: spec.args || [],
        files: spec.files || [],
        css: spec.css || null,
      };
    };
    // Each result's frame: the top one, or the one at that address.
    const labelled = (tabId, results) => {
      if (!Array.isArray(results)) return results;
      const taken = new Set();
      return results.map(({ frameId, url, result }) => {
        if (frameId === 0) return { frameId: 0, result };
        const found = [...frames.entries()].find(
          ([id, known]) => known.tabId === tabId && known.url === url && !taken.has(id),
        );
        if (found) taken.add(found[0]);
        return { frameId: found ? found[0] : -1, result };
      });
    };
    own("scripting", {
      executeScript: (...args) =>
        settle(args, ([spec = {}]) =>
          askSteed({ type: "execute", ...injection(spec) }).then((results) =>
            labelled((spec.target || {}).tabId, results),
          ),
        ),
      insertCSS: (...args) => settle(args, ([spec]) => askSteed({ type: "css", op: "insert", ...injection(spec) })),
      removeCSS: (...args) => settle(args, ([spec]) => askSteed({ type: "css", op: "remove", ...injection(spec) })),
      registerContentScripts: (...args) =>
        settle(args, ([scripts]) => askSteed({ type: "register", op: "add", scripts: scripts || [] })),
      updateContentScripts: (...args) =>
        settle(args, ([scripts]) => askSteed({ type: "register", op: "update", scripts: scripts || [] })),
      unregisterContentScripts: (...args) =>
        settle(args, ([filter]) => askSteed({ type: "register", op: "remove", ids: filter && filter.ids })),
      getRegisteredContentScripts: (...args) =>
        settle(args, ([filter]) => askSteed({ type: "register", op: "list", ids: filter && filter.ids })),
    });
    // A tab's frames, as far as the stand-ins know: its top frame and the
    // frames the extension's content scripts run in (all_frames). Vimium's
    // link hints ask for the frames to put hints in.
    const topFrame = (tabId) => {
      const known = tabs.get(tabId);
      return known
        ? { frameId: 0, parentFrameId: -1, url: known.tab.url, errorOccurred: false, processId: -1,
            frameType: "outermost_frame", documentLifecycle: "active" }
        : null;
    };
    const subFrames = (tabId) =>
      [...frames.entries()]
        .filter(([, known]) => known.tabId === tabId)
        .map(([frameId, known]) => ({
          frameId, parentFrameId: Math.max(known.parent, 0), url: known.url, errorOccurred: false,
          processId: -1, frameType: "sub_frame", documentLifecycle: "active",
        }));
    if (wants("search")) {
      own("search", {
        query: (...args) =>
          settle(args, ([info = {}]) =>
            askSteed({ type: "search", text: info.text, disposition: info.disposition, tabId: info.tabId }),
          ),
      });
    }
    own("webNavigation", {
      getAllFrames: (...args) =>
        settle(args, ([details = {}]) => {
          const found = topFrame(details.tabId);
          return found ? [found, ...subFrames(details.tabId)] : [];
        }),
      getFrame: (...args) =>
        settle(args, ([details = {}]) =>
          (details.frameId ?? 0) === 0
            ? topFrame(details.tabId)
            : subFrames(details.tabId).find((found) => found.frameId === details.frameId) || null,
        ),
    });

    const fromSteed = (message) => {
      if (message.type === "answer") {
        const asking = waiting.get(message.ask);
        waiting.delete(message.ask);
        if (asking) message.error ? asking.reject(new Error(message.error)) : asking.resolve(message.value);
      } else if (message.type === "menuClicked") {
        const tab = tabFor(message.tabId);
        onclicks.get(message.info.menuItemId)?.(message.info, tab);
        chrome.contextMenus.onClicked.dispatch(message.info, tab);
      } else if (message.type === "showing") {
        showing(message.tab);
      } else if (message.type === "command") {
        chrome.commands.onCommand.dispatch(message.name, tabFor(message.tabId ?? focused));
      } else if (message.type === "navigation") {
        chrome.webNavigation?.[message.event]?.dispatch(message.details);
      } else if (message.type === "event") {
        dataEvent(message);
        // The extension's pages (a popup, a tab of its own) hear it too.
        chrome.runtime
          .sendMessage({ __steed: "event", api: message.api, name: message.name, args: message.args || [] })
          .catch(() => {});
      } else if (message.type === "actionClicked") {
        chrome.action.onClicked.dispatch(tabFor(message.tabId ?? focused));
      } else if (message.type === "worldReply") {
        answers.get(message.ask)?.(message.response, Boolean(message.handled));
      } else if (message.type === "worldMessage") {
        // From a script Steed injected for this extension (see extension_bridge).
        const tab = tabFor(message.tabId);
        const sender = { id: chrome.runtime.id, url: message.url, origin: message.origin, tab, frameId: 0 };
        deliverTo([...(messageListeners ? messageListeners.keys() : [])], message.message, sender, (value) =>
          toSteed({ type: "worldAnswer", steedAsk: message.steedAsk, value }),
        );
      } else if (message.type === "worldCall") {
        const area = chrome.storage && chrome.storage[message.area];
        const method = area && ["get", "set", "remove", "clear", "getBytesInUse"].includes(message.method)
          ? area[message.method]
          : null;
        Promise.resolve()
          .then(() => {
            if (!method) throw new Error(`chrome.storage.${message.area}.${message.method} is not available`);
            return method.apply(area, message.args || []);
          })
          .then(
            (value) => toSteed({ type: "worldAnswer", steedAsk: message.steedAsk, value }),
            (error) => toSteed({ type: "worldAnswer", steedAsk: message.steedAsk, error: String(error && error.message) }),
          );
      }
    };
    chrome.runtime.onConnect.addListener((port) => {
      if (port.name !== BRIDGE) return;
      bridge = port;
      port.onMessage.addListener(fromSteed);
      port.onDisconnect.addListener(() => {
        if (bridge === port) bridge = null;
      });
      for (const message of outbox.splice(0)) port.postMessage(message);
      listTabs();
    });
    // Pages' calls of these, made here.
    const callable = {
      contextMenus: true, action: true, scripting: true, runtime: true, offscreen: true, declarativeNetRequest: true,
      bookmarks: true, history: true, sessions: true, search: true,
    };
    const runtimeCalls = new Set(["openOptionsPage", "getContexts"]);

    // Popups and other extension pages ask here.
    chrome.runtime.onMessage.addListener((message, sender, respond) => {
      if (ours(message) && message.__steed === "error") {
        report(message.message, message.source, message.line);
        return;
      }
      if (ours(message) && message.__steed === "call" && callable[message.ns]) {
        if (message.ns === "runtime" && !runtimeCalls.has(message.method)) return;
        const method = chrome[message.ns]?.[message.method];
        if (typeof method !== "function") return;
        Promise.resolve()
          .then(() => method(...(message.args || [])))
          .then(
            (ok) => respond({ ok }),
            (error) => respond({ error: String(error && error.message) }),
          );
        return true;
      }
      if (!ours(message) || message.__steed !== "tabs" || !methods[message.method]) return;
      Promise.resolve()
        .then(() => methods[message.method](message.args || []))
        .then(
          (ok) => respond({ ok }),
          (error) => respond({ error: String(error && error.message) }),
        );
      return true;
    });
    // A tab not (yet) in the list: what the sender says about it.
    const senderTab = (id, sender) =>
      tabOf(id) || { id, index: -1, windowId: 1, url: sender && sender.url, active: false, incognito: false };
    screen(chrome.runtime.onConnect, unwrapPort(senderTab, frameTab));
    const messageListeners = screen(chrome.runtime.onMessage, unwrapMessage(senderTab, frameTab));
  } else if (page) {
    // Qt's chrome.i18n.getMessage answers "" in extension pages, so a popup
    // showed "_" for its labels: the extension's own messages answer then.
    if (chrome.i18n && typeof chrome.i18n.getMessage === "function") {
      const native = chrome.i18n.getMessage.bind(chrome.i18n);
      replace(chrome.i18n, "getMessage", (name, substitutions) => {
        let found = "";
        try {
          found = native(name, substitutions);
        } catch (error) {
          // Qt's failed: ours answers.
        }
        return found || getMessage(name, substitutions);
      });
    }
    const ask = (method, args) =>
      settle(args, (rest) =>
        chrome.runtime.sendMessage({ __steed: "tabs", method, args: rest }).then((reply) => {
          if (!reply) throw new Error("Steed's tab list is not available.");
          if (reply.error) throw new Error(reply.error);
          return reply.ok;
        }),
      );
    fill("tabs", {
      ...tabMembers(ask),
      create: (...args) =>
        settle(args, ([props = {}]) => {
          window.open(props.url || "about:blank", "_blank");
          return { id: -1, url: props.url, active: true, windowId: 1 };
        }),
    });
    // Menus, badges and scripting are kept by the background: ask it.
    const call = (ns, method) => (...args) =>
      settle(args, (rest) =>
        chrome.runtime.sendMessage({ __steed: "call", ns, method, args: rest }).then((reply) => {
          if (!reply) throw new Error("The extension's background is not running.");
          if (reply.error) throw new Error(reply.error);
          return reply.ok;
        }),
      );
    const calls = (ns, names) => Object.fromEntries(names.map((name) => [name, call(ns, name)]));
    own("contextMenus", {
      ...calls("contextMenus", ["update", "remove", "removeAll"]),
      create: (props = {}, callback) => {
        const { onclick, ...rest } = props;
        const id = rest.id ?? `steed-page-${Math.random().toString(36).slice(2)}`;
        call("contextMenus", "create")({ ...rest, id }).then(() => callback && callback(), () => {});
        return id;
      },
    });
    own("action", calls("action", [
      "setBadgeText", "getBadgeText", "setBadgeBackgroundColor", "getBadgeBackgroundColor", "setTitle", "getTitle",
    ]));
    const scripting = calls("scripting", [
      "insertCSS", "removeCSS", "registerContentScripts", "updateContentScripts",
      "unregisterContentScripts", "getRegisteredContentScripts",
    ]);
    // Functions cannot travel in a message: send their source.
    scripting.executeScript = (spec = {}, ...rest) => {
      const { func, function: legacy, ...others } = spec;
      const source = func || legacy;
      return call("scripting", "executeScript")(
        { ...others, funcSource: typeof source === "function" ? source.toString() : undefined },
        ...rest,
      );
    };
    own("scripting", scripting);
    replace(chrome.runtime, "openOptionsPage", call("runtime", "openOptionsPage"));
    replace(chrome.runtime, "getContexts", call("runtime", "getContexts"));
    dataApis(call);
    own("search", calls("search", ["query"]));
    chrome.runtime.onMessage.addListener((message) => {
      if (ours(message) && message.__steed === "event") dataEvent(message);
    });
    if (chrome.declarativeNetRequest) {
      for (const name of [
        "updateDynamicRules", "getDynamicRules", "updateSessionRules", "getSessionRules",
        "getEnabledRulesets", "updateEnabledRulesets", "updateStaticRules", "getDisabledRuleIds",
      ]) {
        replace(chrome.declarativeNetRequest, name, call("declarativeNetRequest", name));
      }
    }
    if (chrome.offscreen) {
      for (const name of ["createDocument", "closeDocument", "hasDocument"]) {
        replace(chrome.offscreen, name, call("offscreen", name));
      }
    }
    const reportPage = (message, source, line) => {
      try {
        chrome.runtime.sendMessage({ __steed: "error", message: String(message).slice(0, 2000), source, line }).catch(() => {});
      } catch (error) {
        // The extension went away.
      }
    };
    window.addEventListener("error", (event) => reportPage(event.message, event.filename, event.lineno));
    window.addEventListener("unhandledrejection", (event) =>
      reportPage("Uncaught (in promise) " + (event.reason && (event.reason.message || event.reason)), location.href, 0),
    );
    const pageTab = (id, sender) => ({ id, windowId: 1, url: sender && sender.url, incognito: false });
    screen(chrome.runtime.onConnect, unwrapPort(pageTab));
    screen(chrome.runtime.onMessage, unwrapMessage(pageTab));
  }
  add("windows", {
    WINDOW_ID_CURRENT: -2,
    WINDOW_ID_NONE: -1,
    get: quiet({ id: 1, focused: true, type: "normal" }),
    getCurrent: quiet({ id: 1, focused: true, type: "normal" }),
    getLastFocused: quiet({ id: 1, focused: true, type: "normal" }),
    getAll: quiet([{ id: 1, focused: true, type: "normal" }]),
    create: unavailable("windows.create"),
    update: quiet(undefined),
    remove: quiet(undefined),
    onCreated: event(),
    onRemoved: event(),
    onFocusChanged: event(),
    onBoundsChanged: event(),
  });
  if (windowCreate) own("windows", { create: windowCreate });
})();
