const $ = id => document.getElementById(id);
const ACCENTS = {blue: "#3b6fe0", purple: "#8b5cf6", green: "#1b998b", orange: "#e07b1a", pink: "#d6457a", slate: "#5c6f84"};
let bridge = null, state = null, dragged = null, focusedId = null;
// The tab shown as current last time (the row scrolls to it only when that
// changes, never under the pointer otherwise); a middle button held on a tab;
// a drawing that waits for it to come up; widths held after closing by mouse.
let shownActive = null, middleId = null, waiting = null, heldWidths = null;
// The new current tab still growing in, to show whole once grown.
let growing = null;
const showWhole = tab => { if (!dragged) tab.scrollIntoView({block: "nearest", inline: "nearest"}); };
// Lumen: tabs seen in the last render (new ones grow in) and the light that
// slides behind the current tab.
let knownTabs = null, litFrom = null;
// Whether the tabs were last laid out down the side (null: not yet).
let drawnVertical = null;
const lit = Object.assign(document.createElement("div"), {id: "lit"});
lit.setAttribute("aria-hidden", "true");

function command(action, values = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, action, ...values}));
}

// A property of the page's root style changes only when its value does:
// setting one, even to the value it had, restyles the whole strip, and the
// style objects of every render were left as garbage (see keptNodes).
function rootVar(name, value) {
  const style = document.documentElement.style;
  if (value === null || value === undefined || value === "") {
    if (style.getPropertyValue(name)) style.removeProperty(name);
  } else if (style.getPropertyValue(name) !== value) {
    style.setProperty(name, value);
  }
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// 24×24 stroke icons in the toolbar's style (chrome_style.ICONS).
const GLYPHS = {
  newtab: '<path d="M12 3.5l1.9 5.2 5.6 1.8-5.6 1.8L12 17.5l-1.9-5.2-5.6-1.8 5.6-1.8z"/><path d="M18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
  steed: '<path d="M6.5 20V11a5.5 5.5 0 0 1 11 0v9"/><path d="M4.5 20h4M15.5 20h4"/><path d="M9.5 9.5h.01M14.5 9.5h.01M8.8 14h.01M15.2 14h.01"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>',
  history: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
  bookmarks: '<path d="M12 4l2.4 5 5.4.6-4 3.7 1.1 5.4L12 16l-4.9 2.7 1.1-5.4-4-3.7 5.4-.6z"/>',
  downloads: '<path d="M12 4v11M7 10l5 5 5-5"/><path d="M5 19h14"/>',
  passwords: '<circle cx="8" cy="15" r="4"/><path d="M11 12l8-8M16 7l3 3M14 9l2 2"/>',
  cookies: '<path d="M20 12.5A8 8 0 1 1 11.5 4a3 3 0 0 0 4 4 3 3 0 0 0 4.5 4.5z"/><path d="M9 10h.01M8 15h.01M13 14h.01"/>',
  style: '<path d="M4 20c4 0 5-2 5-4a3 3 0 0 1 3-3l7-8-2-2-8 7a3 3 0 0 1-3 3c-2 0-2 3-2 7z"/>',
  agents: '<path d="M5 6h14v9H9l-4 3.5z"/><path d="M9.5 10.5h.01M14.5 10.5h.01"/>',
  library: '<path d="M4 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/>',
  permissions: '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/>',
  apps: '<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/>',
  globe: '<circle cx="12" cy="12" r="8"/><path d="M4 12h16M12 4c2.5 2.5 3.5 5.2 3.5 8s-1 5.5-3.5 8c-2.5-2.5-3.5-5.2-3.5-8s1-5.5 3.5-8z"/>',
};
// Each of Steed's own pages its own icon, so a row of them can be told apart.
Object.assign(GLYPHS, {
  automations: '<path d="M13 3L5 13.5h6L10 21l8-10.5h-6z"/>',
  skills: '<path d="M5 19L15 9M14 4v3M19 9h-3M17.5 5.5l-2 2M10 4.5l.5 1.5M18.5 13l-1.5.5"/>',
  pages: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9h16M10 9v11"/>',
  packs: '<path d="M4 8l8-4 8 4v8l-8 4-8-4z"/><path d="M4 8l8 4 8-4M12 12v8"/>',
  watches: '<path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle cx="12" cy="12" r="2.5"/>',
  layout: '<rect x="4" y="5" width="16" height="14" rx="2"/><path d="M4 9h16M9 9v10"/>',
  tasks: '<path d="M9 7h11M9 12h11M9 17h11"/><path d="M4 7l1 1 2-2M4 12l1 1 2-2M4 17l1 1 2-2"/>',
  activity: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  connections: '<path d="M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1"/><path d="M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1"/>',
  services: '<circle cx="12" cy="12" r="8"/><path d="M12 8v8M8 12h8"/>',
  panels: '<path d="M5 20V10M12 20V4M19 20v-7"/>',
  features: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
  memory: '<path d="M4 16a8 8 0 0 1 16 0"/><path d="M12 16l4-5"/>',
  userscripts: '<path d="M8 8l-4 4 4 4M16 8l4 4-4 4M13.5 6l-3 12"/>',
  adblock: '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M8.5 8.5l7 7"/>',
  "tab-groups": '<path d="M4 9l8-4 8 4-8 4z"/><path d="M4 13l8 4 8-4"/>',
  "agent-setup": '<path d="M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0zM12 16v5"/>',
});
GLYPHS.access = GLYPHS.permissions;
GLYPHS["newtab-settings"] = GLYPHS.style;
GLYPHS.welcome = GLYPHS.steed;
GLYPHS.files = GLYPHS.library;
GLYPHS.access = GLYPHS.permissions;
GLYPHS.panels = GLYPHS.apps;
GLYPHS.watches = '<path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>';
// Incognito's mask (the toolbar badge's), on its New Tabs.
GLYPHS.incognito = '<path d="M3 11h18M6 11l2-6h8l2 6"/><circle cx="7.5" cy="16" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/><path d="M10 16h4"/>';

function glyph(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  // Fixed markup from GLYPHS above, never page text.
  svg.innerHTML = GLYPHS[name] || GLYPHS.globe;
  return svg;
}

// "dark" when the strip is dark: its text colour (the user's own colours
// included) is light.
function stripTone() {
  const ink = state.chrome?.palette?.ink;
  if (!/^#[0-9a-fA-F]{6}$/.test(ink || "")) return state.chrome?.dark ? "dark" : "light";
  const n = parseInt(ink.slice(1), 16);
  return 0.2126 * (n >> 16 & 255) + 0.7152 * (n >> 8 & 255) + 0.0722 * (n & 255) > 128 ? "dark" : "light";
}

function favicon(tab) {
  const holder = element("span", "favicon");
  if (tab.loading) { holder.classList.add("loading"); return holder; }
  if (tab.icon && state.appearance.favicons) {
    const image = element("img");
    image.src = tab.icon; image.alt = "";
    holder.append(image);
    // A black logo on dark tabs (or a white one on light tabs) sits on a
    // backing of the text colour so it stays visible.
    if (tab.icon_tone && tab.icon_tone === stripTone()) holder.classList.add("backed");
  } else if (state.appearance.favicons) {
    // No icon: Steed's pages get their own, other sites a quiet globe.
    const steed = !!tab.page;
    holder.classList.add("glyph", steed ? "steed" : "site");
    const name = steed && state.private && tab.page === "newtab" ? "incognito" : tab.page;
    if (name === "incognito") holder.classList.add("incognito");
    holder.append(glyph(steed ? (GLYPHS[name] ? name : "steed") : "globe"));
  } else {
    holder.hidden = true;
  }
  return holder;
}

function tabNode(tab, siteColor) {
  const node = element("div", "tab");
  node.setAttribute("role", "tab");
  node.setAttribute("aria-selected", tab.active ? "true" : "false");
  node.tabIndex = tab.id === focusedId || (!focusedId && tab.active) ? 0 : -1;
  node.dataset.id = tab.id;
  node.dataset.index = tab.index;
  const rest = {frozen: "Frozen to save resources; resumes when selected", unloaded: "Unloaded to save memory; reloads when selected"}[tab.lifecycle];
  // Steed's own hover card describes the tab; a title would add a second,
  // plain tooltip on top of it. Screen readers still get the description.
  node.setAttribute("aria-description", (tab.site ? `${tab.title}, ${tab.site}` : tab.title) + (tab.container ? `. In the ${tab.container} container` : "") + (rest ? `. ${rest}` : "") + (tab.keep_loaded ? ". Kept loaded" : "") + (tab.split ? ". In split view" : ""));
  // The two tabs of a split view are marked; either shows both.
  if (tab.split) node.classList.add("split", `split-${tab.split}`);
  if (rest) node.classList.add("dormant", tab.lifecycle);
  if (tab.active) node.classList.add("active");
  // Its container's colour along its foot, as in Firefox (browser/containers.py).
  if (tab.container_color) {
    node.classList.add("contained");
    node.dataset.container = tab.container;
    node.style.setProperty("--container", tab.container_color);
    const line = element("span", "container-line");
    line.setAttribute("aria-hidden", "true");
    node.append(line);
  }
  if (tab.pinned) {
    node.classList.add("pinned");
    node.setAttribute("aria-label", `${tab.title || "Pinned tab"} (pinned)`);
    node.append(favicon(tab));
    if (tab.audible || tab.muted) node.classList.add("noisy");
    return node;
  }
  if (tab.group && state.appearance.grouping === "manual") {
    node.classList.add("grouped");
    node.dataset.group = tab.group;
    node.style.setProperty("--group", tab.group_color);
  }
  if (siteColor) node.style.setProperty("--site", siteColor);
  const held = heldWidths?.get(tab.id);
  if (held) Object.assign(node.style, {flex: `0 0 ${held}px`, minWidth: `${held}px`, maxWidth: `${held}px`});
  node.draggable = state.appearance.grouping !== "site" || !vertical();
  node.append(favicon(tab));
  node.append(element("span", "title", tab.title || "New tab"));
  if (tab.audible || tab.muted) {
    const audio = element("button", "audio", tab.muted ? "🔇" : "🔊");
    audio.type = "button"; audio.tabIndex = -1;
    audio.setAttribute("aria-label", tab.muted ? "Unmute tab" : "Mute tab");
    audio.dataset.action = "mute";
    node.append(audio);
  }
  const close = element("button", "close", "×");
  close.type = "button"; close.tabIndex = -1;
  close.setAttribute("aria-label", `Close ${tab.title || "tab"}`);
  close.dataset.action = "close";
  node.append(close);
  return node;
}

// Tab nodes kept between renders, by tab id: a render builds anew only the
// tabs whose look changed. Building every tab again at every change (titles
// and loading states change all the time while pages load) left about 0.4 MB
// of garbage per render that the page freed only at its next full collection:
// 400 renders took the tab strip from 26 MB to 194 MB.
const keptNodes = new Map();
function keptTabNode(tab, siteColor) {
  const look = JSON.stringify([tab, siteColor, tab.id === focusedId, !focusedId,
    heldWidths?.get(tab.id) ?? null, state.appearance, stripTone()]);
  const kept = keptNodes.get(tab.id);
  if (kept && kept.look === look) {
    kept.node.classList.remove("entering");  // Grows in once, when it is new.
    return kept.node;
  }
  const node = tabNode(tab, siteColor);
  keptNodes.set(tab.id, {look, node});
  return node;
}

// Puts parent's children in this order, touching only what differs: a row
// moved or put back builds its layout again, and putting every row back at
// each render (with the layout it then needed) left about 0.3 MB of garbage
// per render.
function placeChildren(parent, wanted) {
  const keep = new Set(wanted);
  for (const child of [...parent.children]) if (!keep.has(child)) child.remove();
  wanted.forEach((node, i) => {
    if (parent.children[i] !== node) parent.insertBefore(node, parent.children[i] || null);
  });
}

// The group chips, the pinned row and the inline + are kept the same way.
const keptChips = new Map();
function keptChip(name, color, members, collapsed) {
  const look = JSON.stringify([name, color, members, collapsed]);
  let chip = keptChips.get(look);
  if (!chip) {
    chip = groupChip(name, color, members, collapsed);
    keptChips.set(look, chip);
  }
  return chip;
}
const pinnedRow = element("div", "pinned-row");
const inlineNew = element("button", "new-tab");
inlineNew.type = "button"; inlineNew.id = "new-inline";
inlineNew.setAttribute("aria-label", "New tab");
// A real button: a + icon, and in side tabs its words (it read as plain text).
function newTabFace(button) {
  const plus = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  plus.setAttribute("viewBox", "0 0 24 24"); plus.setAttribute("aria-hidden", "true");
  plus.setAttribute("class", "plus");
  plus.innerHTML = '<path d="M12 5v14M5 12h14"/>';
  button.replaceChildren(plus, element("span", "label", "New tab"));
}
newTabFace(inlineNew);
newTabFace($("new-end"));

function groupChip(name, color, members, collapsed) {
  const chip = element("button", "group-chip");
  // A 12 px chevron (side tabs), then the name.
  const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  chevron.setAttribute("viewBox", "0 0 24 24"); chevron.setAttribute("aria-hidden", "true");
  chevron.setAttribute("class", "chevron");
  chevron.innerHTML = '<path d="M6 9l6 6 6-6"/>';
  // The name in a block of its own, so a long one ends in an ellipsis (in
  // the flex chip it was cut mid-letter down the side: design walk, round
  // 18); the tooltip has the whole of it.
  chip.append(chevron, element("span", "group-name", name));
  chip.type = "button";
  chip.style.setProperty("--group", color);
  chip.dataset.group = name;
  chip.setAttribute("aria-expanded", collapsed ? "false" : "true");
  const count = `${members} tab${members === 1 ? "" : "s"}`;
  chip.title = `${name} · ${count}: click to ${collapsed ? "show" : "fold"} them`;
  if (collapsed) chip.append(element("span", "group-count", count));
  return chip;
}

function vertical() { return ["left", "right"].includes(state.appearance.position); }

// A group's chip stays at the edge of the scrolled tabs while its tabs pass
// under it, as in Chrome, and goes with the group's last tab (it scrolled
// away with the row, leaving the group's tabs unnamed).
function stickChips() {
  const list = $("tabs");
  if (!state) return;
  const side = vertical();
  const edge = side ? list.scrollTop : list.scrollLeft;
  for (const chip of list.querySelectorAll(".group-chip")) {
    let last = chip;
    for (let node = chip.nextElementSibling; node?.classList.contains("tab")
      && node.dataset.group === chip.dataset.group; node = node.nextElementSibling) last = node;
    const from = side ? chip.offsetTop : chip.offsetLeft;
    const size = side ? chip.offsetHeight : chip.offsetWidth;
    const end = side ? last.offsetTop + last.offsetHeight : last.offsetLeft + last.offsetWidth;
    const shift = Math.max(0, Math.min(edge - from, end - from - size));
    chip.classList.toggle("stuck", shift > 0);
    const moved = shift > 0 ? `translate${side ? "Y" : "X"}(${Math.round(shift)}px)` : "";
    if (chip.style.transform !== moved) chip.style.transform = moved;
  }
}

// A stuck chip covers the tabs passing under it while the row moves; at
// rest it never covers part of one, nor is it cut off itself, nor does it
// hide a tab that starts in sight while its group's first tab still shows
// (everyday walk, round 18: it hid the start of a group's first tab, its icon
// and first letters, and once showed half its name; verification walk: a
// long name's chip, wider than its group's one tab, rested on that tab).
// Once the row stops, it moves to the nearest place where all that holds
// (worked out from the tabs' places, as stickChips places the chips), and
// where the current tab, if it showed whole, still does.
// It only ever finishes a scroll the way it went, never pulling the row
// back against it (second verification walk, round 18: wheel notches of 1
// and 2 beside a group were undone, the strip not moving at all): restWay is
// the way the row last scrolled (+1 on, -1 back), 0 when nothing scrolled
// it since the last rest (a tab opened or closed), when either way will do.
let restTimer = null, restWay = 0, lastScroll = {left: 0, top: 0};
function settleLater() {
  clearTimeout(restTimer);
  restTimer = setTimeout(settle, 180);
}
function scrolled() {
  const list = $("tabs"), axis = vertical() ? "top" : "left";
  const now = {left: list.scrollLeft, top: list.scrollTop};
  if (Math.abs(now[axis] - lastScroll[axis]) >= 1) restWay = Math.sign(now[axis] - lastScroll[axis]);
  lastScroll = now;
  settleLater();
}
function settle() {
  if (!state || dragged || heldWidths || middleId) return;
  const list = $("tabs"), side = vertical();
  if (!list.querySelector(".group-chip.stuck")) { restWay = 0; return; }
  const at = node => side ? node.offsetTop : node.offsetLeft;
  const size = node => side ? node.offsetHeight : node.offsetWidth;
  const row = getComputedStyle(list);
  const gap = parseFloat(side ? row.rowGap : row.columnGap) || 0;
  const tabs = [...list.querySelectorAll(".tab")].map(tab => [at(tab), at(tab) + size(tab)]);
  const groups = [...list.querySelectorAll(".group-chip")].map(chip => {
    const members = [];
    for (let node = chip.nextElementSibling; node?.classList.contains("tab")
      && node.dataset.group === chip.dataset.group; node = node.nextElementSibling) members.push(node);
    const last = members.at(-1) || chip;
    const next = last.nextElementSibling?.classList.contains("tab") ? last.nextElementSibling : null;
    const look = getComputedStyle(chip);
    return {from: at(chip), size: size(chip), end: at(last) + size(last), members, next,
      after: (parseFloat(side ? look.marginBottom : look.marginRight) || 0) + gap};
  });
  // Where a group's chip ends when the row is scrolled to s (s itself when
  // it is in its own place or gone), and whether that place is a rest.
  const chipEnd = (g, s) => {
    const shift = Math.max(0, Math.min(s - g.from, g.end - g.from - g.size));
    return shift > 0 ? g.from + shift + g.size : s;
  };
  const rests = s => groups.every(g => {
    const to = chipEnd(g, s), from = to - g.size;
    if (to <= s + 1) return true;  // In its own place, or gone with its last tab.
    if (from < s - 1) return false;  // Cut off.
    const first = g.members[0];
    const begun = !!first && at(first) + size(first) > s + 1;  // Its first tab shows.
    return tabs.every(([a, b]) => !(a < to - 1 && b > to + 1) && !(begun && a >= s - 1 && a < to - 1));
  });
  const scroll = side ? list.scrollTop : list.scrollLeft;
  const way = restWay;
  restWay = 0;
  if (rests(scroll)) return;
  const view = side ? list.clientHeight : list.clientWidth;
  const most = (side ? list.scrollHeight : list.scrollWidth) - view;
  const places = new Set([0, most]);
  for (const g of groups) {
    places.add(g.from).add(g.end);  // Its chip in its own place; its group gone.
    for (const tab of [...g.members, g.next].filter(Boolean)) {
      const a = at(tab), b = a + size(tab);
      places.add(b - g.size).add(a - g.after - g.size).add(b);  // Under it, after it, gone.
    }
  }
  const active = list.querySelector(".tab.active");
  const shows = s => {
    const a = at(active), b = a + size(active);
    return a >= Math.max(s, ...groups.map(g => chipEnd(g, s))) - 1 && b <= s + view + 1;
  };
  const keep = !!active && shows(scroll);
  const near = [...places].map(Math.round)
    .filter(s => s >= 0 && s <= most && Math.abs(s - scroll) <= view / 2 && (!way || Math.sign(s - scroll) === way)
      && rests(s) && (!keep || shows(s)))
    .sort((x, y) => Math.abs(x - scroll) - Math.abs(y - scroll))[0];
  if (near === undefined) return;
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  list.scrollTo({[side ? "top" : "left"]: near, behavior: smooth ? "smooth" : "auto"});
}

// The glass bottom line opens under the current tab, between its side outlines.
function placeGap() {
  const tab = document.querySelector(".tab.active");
  const box = tab ? tab.getBoundingClientRect() : null;
  rootVar("--gap-from", box ? `${Math.round(box.left + 1)}px` : "0px");
  rootVar("--gap-to", box ? `${Math.round(box.right - 1)}px` : "0px");
}
addEventListener("resize", placeGap);
document.addEventListener("scroll", placeGap, true);

// "New tab (Ctrl+T)": a button's tip names the shortcut its command has now.
function keyed(text, key) {
  return typeof key === "string" && key ? `${text} (${key})` : text;
}

function render(next) {
  const strip = $("strip"), list = $("tabs");
  const keys = next.keys || {};
  $("new-end").title = keyed("New tab", keys.new_tab);
  // "Search tabs": a magnifier, not a chevron (a chevron says "collapse":
  // design review), and the way to the whole palette, which was found only
  // by accident: its tip names it, and side tabs show the words.
  const palette = typeof keys.palette === "string" && keys.palette ? ` · tabs and commands: ${keys.palette}` : "";
  $("all-tabs").title = keyed("Search tabs", keys.search_tabs) + palette;
  $("all-tabs-key").textContent = typeof keys.search_tabs === "string" ? keys.search_tabs : "";
  const scroll = vertical() ? list.scrollTop : list.scrollLeft;
  const look = next.appearance;
  strip.className = ["strip", `pos-${look.position}`, `style-${look.style}`, `size-${look.size}`,
    `close-${look.close_button}`, `overflow-${look.overflow}`, `density-${next.density}`,
    vertical() ? "vertical" : "horizontal"].join(" ");
  rootVar("--row", `${next.row_height}px`);
  const toolbar = /^#[0-9a-fA-F]{6}$/.test(next.chrome?.toolbar || "") ? next.chrome.toolbar : "";
  if (toolbar) rootVar("--toolbar", toolbar);
  else rootVar("--toolbar", null);
  document.documentElement.classList.toggle("native-dark", !!next.chrome?.dark);
  // The toolbar's own colours for text, borders, hovers and the accent.
  const names = {ink: "--ink", muted: "--muted", border: "--border", hover: "--soft", strip: "--strip-bg", tab_ink: "--tab-ink"};
  for (const [key, name] of Object.entries(names)) {
    const value = next.chrome?.palette?.[key];
    if (typeof value === "string" && /^#[0-9a-fA-F]{6}$/.test(value)) rootVar(name, value);
    else rootVar(name, null);
  }
  const glow = /^#[0-9a-fA-F]{6}$/.test(next.chrome?.glow || "") ? next.chrome.glow : "";
  document.documentElement.classList.toggle("glass", !!next.chrome?.glass);
  document.documentElement.classList.toggle("strip-chosen", (next.chrome?.chosen || []).includes("strip"));
  // Frosted glass over the New Tab picture (a JPEG Steed made).
  const frost = /^data:image\/jpeg;base64,[A-Za-z0-9+\/=]+$/.test(next.chrome?.frost || "") ? next.chrome.frost : "";
  document.documentElement.classList.toggle("frost", !!frost);
  if (frost) rootVar("--frost", `url("${frost}")`);
  else rootVar("--frost", null);
  applyLight(next.chrome?.light);
  if (glow) rootVar("--glow", glow);
  else rootVar("--glow", null);
  // A tab accent chosen in Tab appearance wins; otherwise the toolbar's.
  const toolbarAccent = next.chrome?.palette?.accent;
  const accent = ACCENTS[look.accent] || (/^#[0-9a-fA-F]{6}$/.test(toolbarAccent || "") ? toolbarAccent : "");
  if (accent) rootVar("--tab-accent", accent);
  else rootVar("--tab-accent", null);

  const nodes = [];
  const grouping = look.grouping;
  const pinned = next.tabs.filter(tab => tab.pinned);
  const unpinned = next.tabs.filter(tab => !tab.pinned);
  if (pinned.length) {
    const row = pinnedRow;
    placeChildren(row, pinned.map(tab => keptTabNode(tab, null)));
    nodes.push(row);
  }
  if (grouping === "site" && vertical()) {
    const order = [], bySite = new Map();
    for (const tab of unpinned) {
      const site = tab.site || "Other";
      if (!bySite.has(site)) { bySite.set(site, []); order.push(site); }
      bySite.get(site).push(tab);
    }
    for (const site of order) {
      const members = bySite.get(site);
      const color = next.site_colors[site] || "var(--muted)";
      if (order.length > 1) nodes.push(keptChip(site, color, members.length, false));
      for (const tab of members) nodes.push(keptTabNode(tab, color));
    }
  } else {
    let previous = null;
    for (const tab of unpinned) {
      const group = grouping === "manual" ? tab.group : null;
      if (group && group !== previous) {
        const members = next.tabs.filter(t => t.group === group).length;
        nodes.push(keptChip(group, tab.group_color, members, next.collapsed.includes(group)));
      }
      previous = group;
      if (grouping === "manual" && !tab.visible) continue;
      const site = grouping === "site" ? next.site_colors[tab.site] : null;
      nodes.push(keptTabNode(tab, site));
    }
  }
  // The last tab shown of each group: side tabs close the group after it, so
  // the tabs below read as outside it.
  nodes.forEach((node, i) => {
    const next = nodes[i + 1];
    node.classList?.toggle("group-end", node.classList.contains("grouped")
      && !(next?.classList.contains("grouped") && next.dataset.group === node.dataset.group));
  });
  const inline = look.new_tab_button === "after_tabs";
  if (inline) {
    inlineNew.title = keyed("New tab", keys.new_tab);
    nodes.push(inlineNew);
  }
  const lumen = document.documentElement.classList.contains("lumen");
  if (lumen && knownTabs) {
    for (const node of nodes.flatMap(n => n.classList.contains("tab") ? [n] : [...n.querySelectorAll(".tab")])) {
      if (!knownTabs.has(node.dataset.id)) node.classList.add("entering");
    }
  }
  knownTabs = new Set(next.tabs.map(tab => tab.id));
  for (const id of keptNodes.keys()) if (!knownTabs.has(id)) keptNodes.delete(id);
  for (const [look, chip] of keptChips) if (!nodes.includes(chip)) keptChips.delete(look);
  const before = moving() ? positions(list) : null;
  placeChildren(list, lumen ? [...nodes, lit] : nodes);
  if (before) slide(list, before);
  list.setAttribute("aria-orientation", vertical() ? "vertical" : "horizontal");
  $("count").hidden = !look.tab_count;
  $("count").textContent = `${next.tabs.length} tab${next.tabs.length === 1 ? "" : "s"}`;
  if (vertical()) list.scrollTop = scroll; else list.scrollLeft = scroll;
  overflow();
  stickChips();
  settleLater();
  placeGap();
  const active = list.querySelector(".tab.active");
  if (active && !dragged && active.dataset.id !== shownActive) {
    showWhole(active);
    growing = active.classList.contains("entering") ? active.dataset.id : null;
  } else if (active && growing === active.dataset.id && !active.classList.contains("entering")) {
    growing = null;  // Drawn again at its full width before its growth ended.
    showWhole(active);
  }
  shownActive = active ? active.dataset.id : null;
  if (focusedId) list.querySelector(`[data-id="${focusedId}"]`)?.focus();
  if (lumen) placeLit(active);
  reportHeight();
  // Moved between the top and the side: said once painted there, so Steed's
  // stand-in, drawn meanwhile, gives way to the tabs in their new place.
  if (drawnVertical !== vertical()) {
    const side = drawnVertical = vertical();
    requestAnimationFrame(() => requestAnimationFrame(() => command("laid_out", {vertical: side})));
  }
}

// Tabs move into their places, and a closed one shrinks away, rather than
// jumping (design review): FLIP, in the motion tokens' time (--motion-popover
// on --ease-enter; a closing tab --motion-exit on --ease-exit). Less motion,
// a drag or held widths: no movement.
function moving() {
  return document.documentElement.classList.contains("motion") && !dragged
    && !matchMedia("(prefers-reduced-motion: reduce)").matches;
}
function positions(list) {
  const found = new Map();
  for (const node of list.querySelectorAll(".tab")) {
    if (node.isConnected && node.offsetWidth) {
      const look = getComputedStyle(node);
      found.set(node.dataset.id, {node, box: node.getBoundingClientRect(), left: node.offsetLeft, top: node.offsetTop,
        look: {background: look.background, color: look.color, borderRadius: look.borderRadius, padding: look.padding,
          gap: look.gap, boxShadow: look.boxShadow}});
    }
  }
  return found;
}
function motionToken(name, fallback) {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}
function slide(list, before) {
  const time = parseFloat(motionToken("--motion-popover", "190ms")) || 190;
  const easing = motionToken("--ease-enter", "cubic-bezier(.2, .8, .2, 1)");
  const kept = new Set();
  for (const node of list.querySelectorAll(".tab")) {
    const was = before.get(node.dataset.id);
    if (!was || node.classList.contains("entering")) continue;
    kept.add(node.dataset.id);
    const box = node.getBoundingClientRect();
    const dx = was.box.left - box.left, dy = was.box.top - box.top;
    if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
    node.animate([{transform: `translate(${dx}px, ${dy}px)`}, {transform: "none"}], {duration: time, easing});
  }
  // A tab that went: a stand-in where it was, shrinking and fading out.
  for (const [id, was] of before) {
    if (kept.has(id) || was.node.isConnected) continue;
    // (Not a .tab: it is no tab any more, for anything that counts them.)
    const ghost = was.node.cloneNode(true);
    ghost.className = "tab-ghost"; ghost.removeAttribute("role"); ghost.removeAttribute("data-id");
    ghost.setAttribute("aria-hidden", "true");
    Object.assign(ghost.style, was.look, {position: "absolute", left: `${was.left}px`, top: `${was.top}px`,
      width: `${was.box.width}px`, height: `${was.box.height}px`, margin: "0", pointerEvents: "none"});
    list.append(ghost);
    const exit = parseFloat(motionToken("--motion-exit", "160ms")) || 160;
    ghost.animate([{opacity: 1, transform: "scale(1)"}, {opacity: 0, transform: "scale(.92)"}],
      {duration: exit, easing: motionToken("--ease-exit", "cubic-bezier(.4, 0, 1, 1)"), fill: "forwards"})
      .finished.then(() => ghost.remove(), () => ghost.remove());
  }
}

// The window's light field, the same one lumen.py paints around the page:
// glows are [x, y, radius] as shares of the window and #AARRGGBB colours.
function applyLight(light) {
  const root = document.documentElement;
  const valid = light && /^#[0-9a-fA-F]{6}$/.test(light.base) && Array.isArray(light.glows)
    && light.glows.length === 3 && Array.isArray(light.origin) && Array.isArray(light.size);
  root.classList.toggle("lumen", !!valid);
  root.classList.toggle("motion", !!valid && !!light.motion);
  if (!valid) return;
  const [ox, oy] = light.origin.map(Number), [w, h] = light.size.map(Number);
  const reach = Math.max(w, h);
  rootVar("--light-base", light.base);
  light.glows.forEach(([x, y, r, color], i) => {
    const n = i + 1;
    const css = /^#[0-9a-fA-F]{8}$/.test(color) ? `#${color.slice(3)}${color.slice(1, 3)}` : "transparent";
    rootVar(`--x${n}`, `${x * w - ox}px`);
    rootVar(`--y${n}`, `${y * h - oy}px`);
    rootVar(`--r${n}`, `${Math.max(1, r * reach)}px`);
    rootVar(`--light-${n}`, css);
  });
}

// The lit capsule behind the current tab glides from the last one.
function placeLit(active) {
  if (!active || active.classList.contains("pinned") && !active.offsetWidth) { lit.hidden = true; return; }
  lit.hidden = false;
  const box = {left: `${active.offsetLeft}px`, top: `${active.offsetTop}px`,
    width: `${active.offsetWidth}px`, height: `${active.offsetHeight}px`};
  Object.assign(lit.style, box);
  const moved = litFrom && litFrom.id !== active.dataset.id;
  if (moved && document.documentElement.classList.contains("motion")
      && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    lit.animate([litFrom.box, box], {duration: 320, easing: "cubic-bezier(.22, 1, .36, 1)"});
  }
  litFrom = {id: active.dataset.id, box};
}

function reportHeight() {
  if (!state || vertical() || state.appearance.overflow !== "wrap") return;
  // Measure the rows themselves; the strip fills whatever height it is given.
  const strip = getComputedStyle($("strip"));
  const rows = [...$("tabs").children].reduce((end, child) => Math.max(end, child.offsetTop + child.offsetHeight), 0);
  const height = Math.ceil(rows + parseFloat(strip.paddingTop) + parseFloat(strip.paddingBottom));
  if (Math.abs(height - state.content_height) > 1) command("size", {height});
}

// More tabs than fit (each at its narrowest): a + outside the scrolled row,
// and arrows to scroll a horizontal row. The tab search button (Chrome's)
// is always there.
function overflow() {
  if (!state) return;
  const list = $("tabs"), strip = $("strip");
  const over = vertical() ? list.scrollHeight > list.clientHeight + 1 : list.scrollWidth > list.clientWidth + 1;
  strip.classList.toggle("overflowing", over);
  $("all-tabs").hidden = false;
  if (over && state.appearance.new_tab_button === "after_tabs") $("new-end").hidden = false;
  else $("new-end").hidden = state.appearance.new_tab_button !== "end";
  const arrows = over && !vertical() && state.appearance.overflow !== "wrap";
  $("scroll-back").hidden = $("scroll-forward").hidden = !arrows;
  if (arrows) {
    // At the start when the first tab shows whole (glass pads the row).
    const first = list.firstElementChild;
    $("scroll-back").disabled = !first || first.offsetLeft >= list.scrollLeft - 1;
    $("scroll-forward").disabled = list.scrollLeft + list.clientWidth >= list.scrollWidth - 1;
  }
}

function scrollTabs(direction) {
  const list = $("tabs");
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  list.scrollBy({left: direction * Math.max(120, list.clientWidth * 0.6), behavior: smooth ? "smooth" : "auto"});
}
$("scroll-back").addEventListener("click", () => scrollTabs(-1));
$("scroll-forward").addEventListener("click", () => scrollTabs(1));
$("all-tabs").addEventListener("click", () => command("list"));
$("tabs").addEventListener("scroll", overflow);
$("tabs").addEventListener("scroll", stickChips);
$("tabs").addEventListener("scroll", scrolled);
addEventListener("resize", stickChips);
// When the strip gets its size (it is first drawn before it has one, as on
// a restart) and once new tabs have grown in (Lumen): measure again, the lit
// capsule too, which otherwise stayed where it was first measured, between
// two tabs.
function measureAgain() {
  overflow();
  if (document.documentElement.classList.contains("lumen")) {
    litFrom = null;  // Where it should be, without gliding there.
    placeLit($("tabs").querySelector(".tab.active"));
  }
}
addEventListener("resize", measureAgain);
addEventListener("resize", () => $("tabs").querySelector(".tab.active")?.scrollIntoView({block: "nearest", inline: "nearest"}));
$("tabs").addEventListener("animationend", measureAgain);
// A new current tab is first scrolled to while it still grows in from
// nothing (Lumen): once it has its width, it is shown whole again (it ended
// past the row's end, out of sight).
for (const type of ["animationend", "animationcancel"]) {
  $("tabs").addEventListener(type, event => {
    const tab = event.target.closest?.(".tab");
    if (tab && tab.dataset.id === growing) { growing = null; showWhole(tab); }
  });
}

function tabOf(event) { return event.target.closest(".tab"); }

// Hovering a tab for a moment asks Steed for its preview.
let hoverTimer = null, hovered = null;
document.addEventListener("mouseover", event => {
  const tab = event.target.closest ? event.target.closest(".tab") : null;
  if (tab === hovered) return;
  hovered = tab; clearTimeout(hoverTimer);
  if (!tab) { command("unhover"); return; }
  hoverTimer = setTimeout(() => {
    // The strip may have been drawn again meanwhile (a click switches tabs):
    // measure the tab as it is now, never a detached one (it measures 0, 0,
    // which put the card in the corner).
    const now = document.querySelector(`.tab[data-id="${CSS.escape(tab.dataset.id)}"]`);
    if (!now || !now.matches(":hover")) return;
    const box = now.getBoundingClientRect();
    command("hover", {id: now.dataset.id, x: Math.round(box.left), y: Math.round(box.bottom)});
  }, 500);
});
document.addEventListener("mouseleave", () => { hovered = null; clearTimeout(hoverTimer); command("unhover"); });
document.addEventListener("mousedown", () => { hovered = null; clearTimeout(hoverTimer); command("unhover"); });

function menuAt(node, event) {
  const box = node.getBoundingClientRect();
  const x = event && event.clientX !== undefined && event.type !== "keydown" ? event.clientX : box.left;
  const y = event && event.clientY !== undefined && event.type !== "keydown" ? event.clientY : box.bottom;
  return {x: Math.round(x), y: Math.round(y)};
}

document.addEventListener("click", event => {
  if (event.target.closest(".new-tab")) { command("new"); return; }
  const chip = event.target.closest(".group-chip");
  if (chip) {
    if (state.appearance.grouping === "manual") command("toggle_group", {group: chip.dataset.group});
    return;
  }
  const tab = tabOf(event);
  if (!tab) return;
  const action = event.target.closest("[data-action]")?.dataset.action;
  if (action === "close") closeByMouse(tab.dataset.id);
  else if (action === "mute") command("mute", {id: tab.dataset.id});
  // A mouse click (detail counts clicks; 0 from the keyboard) sends the
  // keyboard on to the page; Enter on a focused tab keeps it in the strip.
  else command("select", {id: tab.dataset.id, pointer: event.detail > 0});
});

// Closing tabs with the mouse: the others keep their widths until the
// pointer leaves the strip, so the next tab's close button comes under it
// (as in other browsers) instead of the row shifting.
function closeByMouse(id) {
  holdWidths();
  command("close", {id});
}
function holdWidths() {
  if (vertical() || state.appearance.overflow !== "shrink") return;
  heldWidths = new Map([...document.querySelectorAll(".tab:not(.pinned)")].map(t => [t.dataset.id, t.getBoundingClientRect().width]));
  // Steed lets them go once the pointer is anywhere off the strip (a
  // mouseleave here can go missing).
  command("hold");
}
function letGo() {
  pointerOn = false;
  if (heldWidths) { heldWidths = null; if (state) render(state); }
}
// The pointer is on the strip: a tab closed meanwhile any other way (Ctrl+W,
// a menu) leaves the others their widths too, until the pointer leaves.
let pointerOn = false;
document.addEventListener("mousemove", () => { pointerOn = true; });
// A middle-click closes the tab that was under the pointer when the button
// went down, and the strip is not drawn again (nothing moves) until it comes
// up: a tab loading or a new one arriving meanwhile can't put another tab there.
function drawWaiting() {
  middleId = null;
  if (waiting) { const next = waiting; waiting = null; window.steedUI.render(next); }
}
document.addEventListener("mousedown", event => {
  if (event.button !== 1) return;
  event.preventDefault();
  middleId = tabOf(event)?.dataset.id || null;
  if (middleId) setTimeout(() => { if (middleId) drawWaiting(); }, 3000);
});
document.addEventListener("mouseup", event => {
  if (event.button !== 1) return;
  const id = middleId;
  if (id) closeByMouse(id);
  drawWaiting();
});
document.addEventListener("auxclick", event => { if (event.button === 1) event.preventDefault(); });
// The pointer left the strip: a held middle button no longer counts, and
// held widths let go.
document.addEventListener("mouseleave", () => {
  drawWaiting();
  letGo();
});

document.addEventListener("dblclick", event => {
  if (!event.target.closest(".tab, .group-chip, button")) command("new");
});

document.addEventListener("contextmenu", event => {
  event.preventDefault();
  const tab = tabOf(event);
  const chip = event.target.closest(".group-chip");
  if (tab) command("context", {id: tab.dataset.id, ...menuAt(tab, event)});
  else if (chip && state.appearance.grouping === "manual") command("group_context", {group: chip.dataset.group, ...menuAt(chip, event)});
});

// Zooming out on the strip (Ctrl+wheel down, or a pinch, which arrives as
// one) opens the tab map; the strip itself never zooms.
let pinch = 0, pinchTimer = null;
document.addEventListener("wheel", event => {
  if (!event.ctrlKey) return;
  event.preventDefault();
  event.stopPropagation();
  clearTimeout(pinchTimer);
  pinchTimer = setTimeout(() => { pinch = 0; }, 400);
  pinch = event.deltaY > 0 ? pinch + event.deltaY : 0;
  if (pinch >= 40) { pinch = 0; command("overview"); }
}, {passive: false, capture: true});
document.addEventListener("keydown", event => {
  if (event.ctrlKey && !event.altKey && (event.key === "-" || event.key === "_")) {
    event.preventDefault();
    event.stopPropagation();
    command("overview");
  }
}, true);

$("tabs").addEventListener("wheel", event => {
  if (vertical() || state.appearance.overflow === "wrap") return;
  const list = $("tabs");
  if (list.scrollWidth <= list.clientWidth) return;
  event.preventDefault();
  list.scrollLeft += Math.abs(event.deltaY) > Math.abs(event.deltaX) ? event.deltaY : event.deltaX;
  placeGap();
}, {passive: false});

document.addEventListener("keydown", event => {
  const tab = tabOf(event);
  if (!tab) return;
  const tabs = [...document.querySelectorAll(".tab")];
  const position = tabs.indexOf(tab);
  const back = vertical() ? "ArrowUp" : "ArrowLeft", forward = vertical() ? "ArrowDown" : "ArrowRight";
  let target = null;
  if (event.key === back) target = tabs[Math.max(0, position - 1)];
  else if (event.key === forward) target = tabs[Math.min(tabs.length - 1, position + 1)];
  else if (event.key === "Home") target = tabs[0];
  else if (event.key === "End") target = tabs[tabs.length - 1];
  else if (event.key === "Enter" || event.key === " ") { event.preventDefault(); command("select", {id: tab.dataset.id}); return; }
  else if (event.key === "Delete") { command("close", {id: tab.dataset.id}); return; }
  else if (event.key === "ContextMenu" || (event.key === "F10" && event.shiftKey)) {
    event.preventDefault(); command("context", {id: tab.dataset.id, ...menuAt(tab, event)}); return;
  }
  if (target) {
    event.preventDefault();
    focusedId = target.dataset.id;
    tabs.forEach(t => { t.tabIndex = t === target ? 0 : -1; });
    target.focus();
  }
});
document.addEventListener("focusout", event => { if (!event.relatedTarget?.closest?.(".tab")) focusedId = null; });
// The tab the keyboard is on shows its ring once the keyboard came here by
// the keyboard: F6, or a key in the strip; a click, or the keyboard going
// elsewhere, and it hides (design and ai walks, round 18: none showed).
const keyboardShown = on => document.documentElement.classList.toggle("keyed", on);
document.addEventListener("keydown", () => keyboardShown(true), true);
document.addEventListener("mousedown", () => keyboardShown(false), true);
addEventListener("blur", () => keyboardShown(false));

const TAB_TYPE = "application/x-steed-tab";
const token = () => [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, "0")).join("");
const foreign = event => !dragged && event.dataTransfer.types.includes(TAB_TYPE);

document.addEventListener("dragstart", event => {
  const tab = tabOf(event);
  if (!tab) return;
  dragged = tab.dataset.id;
  // Another window's strip accepts the drop only with this one-time token.
  const ticket = token();
  command("drag_start", {id: dragged, token: ticket});
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData(TAB_TYPE, ticket);
  event.dataTransfer.setData("text/plain", "");
  tab.classList.add("dragging");
});
// A tab dropped on a group's name joins the group, as in Chrome.
const chipOf = event => state && state.appearance.grouping === "manual" ? event.target.closest?.(".group-chip") : null;
const clearDrops = () => document.querySelectorAll(".drop-before, .drop-after, .drop-into").forEach(n => n.classList.remove("drop-before", "drop-after", "drop-into"));
document.addEventListener("dragover", event => {
  const chip = dragged && chipOf(event);
  if (chip) { event.preventDefault(); event.dataTransfer.dropEffect = "move"; clearDrops(); chip.classList.add("drop-into"); return; }
  if (foreign(event) && !tabOf(event)) { event.preventDefault(); event.dataTransfer.dropEffect = "move"; return; }
  const tab = tabOf(event);
  if (!(dragged || foreign(event)) || !tab) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  clearDrops();
  const box = tab.getBoundingClientRect();
  const after = vertical() ? event.clientY > box.top + box.height / 2 : event.clientX > box.left + box.width / 2;
  tab.classList.add(after ? "drop-after" : "drop-before");
});
document.addEventListener("drop", event => {
  const chip = dragged && chipOf(event);
  if (chip) {
    event.preventDefault();
    clearDrops();
    command("group_drop", {id: dragged, group: chip.dataset.group});
    dragged = null;  // Landed: its dragend must not tear it off.
    return;
  }
  const tab = tabOf(event);
  if (foreign(event)) {
    event.preventDefault();
    const ticket = event.dataTransfer.getData(TAB_TYPE);
    let to = state.tabs.length;
    if (tab) to = Number(tab.dataset.index) + (tab.classList.contains("drop-after") ? 1 : 0);
    document.querySelectorAll(".drop-before, .drop-after").forEach(n => n.classList.remove("drop-before", "drop-after"));
    if (/^[0-9a-f]{32}$/.test(ticket)) command("receive", {token: ticket, to});
    return;
  }
  if (!dragged || !tab) return;
  event.preventDefault();
  const from = state.tabs.findIndex(t => t.id === dragged);
  const target = Number(tab.dataset.index);
  const after = tab.classList.contains("drop-after");
  let to = after ? target + 1 : target;
  if (to > from) to -= 1;
  // Dropped on a group's tab (but before its first, which is before the
  // group): it joins the group, as in Chrome. A group of one took no tab
  // dropped on it (everyday review, round 12).
  const into = tab.classList.contains("grouped") && tab.dataset.group !== state.tabs[from]?.group
    && (after || !tab.previousElementSibling?.classList.contains("group-chip")) ? tab.dataset.group : null;
  if (from >= 0 && to !== from) command("move", {id: dragged, to});
  if (from >= 0 && into) command("group_drop", {id: dragged, group: into});
  dragged = null;  // Landed: its dragend must not tear it off.
});
document.addEventListener("dragend", event => {
  // Dropped outside every tab strip: tear the tab off into a new window.
  if (dragged && event.dataTransfer.dropEffect === "none")
    command("detach", {id: dragged});
  dragged = null;
  clearDrops();
  document.querySelectorAll(".dragging").forEach(n => n.classList.remove("dragging"));
});

new ResizeObserver(() => { reportHeight(); overflow(); }).observe($("tabs"));

window.steedUI = {letGo, focus() {
  // F6 on the window: the keyboard to the tab you are on, and the arrows
  // move on from there. Not the tab the arrows reached last time (the one
  // with tabindex 0 until the strip is drawn again): one arrow then seemed
  // to skip a tab (ai walk, round 18). Held as focusedId, so a drawing
  // meanwhile (a title loading) gives it back the keyboard.
  const tabs = [...document.querySelectorAll("#tabs .tab")];
  const here = tabs.find(tab => tab.classList.contains("active")) || tabs[0];
  if (!here) return;
  focusedId = here.dataset.id;
  tabs.forEach(tab => { tab.tabIndex = tab === here ? 0 : -1; });
  keyboardShown(true);
  here.focus();
}, render(next) {
  // The surface can publish before the strip's first state arrives.
  if (!next || !next.appearance || !Array.isArray(next.tabs)) return true;
  if (middleId) { waiting = next; return true; }  // Drawn once the button is up.
  if (pointerOn && !heldWidths && state && next.tabs.length
      && state.tabs.some(tab => !next.tabs.find(other => other.id === tab.id))) holdWidths();
  state = next;
  document.documentElement.dataset.theme = next.dark ? "dark" : "light";
  render(next);
  return true;
}};
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
