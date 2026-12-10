const $ = id => document.getElementById(id);
// How a reply's state reads (a cut-off turn keeps its partial reply).
const MESSAGE_STATES = {streaming: "reply arriving", interrupted: "cut off before finishing"};
// The chat list shows this many recent chats; the rest wait behind "More".
const RECENT_CHATS = 5;
let bridge = null, state = null, context = null, draftVersion = 0, messagesKey = null, pendingSend = null;
// null follows the default: details open until the first message or while something needs a look.
let activityOpen = null, showAllChats = false, chatsOpen = false;
// The cost line's details: shown once you click it, and folded away again
// by a click anywhere else, Escape, sending or another chat (round 10: left
// open, they and a notice took half the chat).
let usageOpen = false;
// A notice with nothing to do ("Your tab is yours again") goes by itself
// once it has been in view this long.
let quietNoticeMs = 20000;
let quietSequence = null, quietTimer = null;
// After New chat, typing goes to the new chat's message box.
let focusComposer = false;
// Another agent for the chat starts a new chat with it: what you typed comes
// along, even what you typed while it started (carry: that agent, then the
// text, until the new chat has it).
let carryTo = null, carryText = null, switchesCancelled = 0;
const composer = $("composer");

function command(action, values = {}) {
  if (!bridge || !state) return;
  bridge.dispatch(JSON.stringify({generation: STEED_GENERATION, context, action, ...values}));
}

// A chat still connecting takes a message too: it shows as sending, and
// goes once the chat is connected (round 10: typed straight away, lost).
const connecting = next => next?.connection?.state === "connecting" && !next.ended;
// A chat whose agent stopped while unused takes a message too: it starts the
// agent again (round 11: idle agents held 526 MB with no chat open).
const resting = next => !!(next?.rested && next.ended);
// A message about "this page" while the page you are on is offered: it goes
// along, as if you had clicked the offer (round 11: "Summarise this page"
// with "Attach this page" showing, and Steed then asked whether the agent
// may read it). Your words are your say, as the click is; × on the offer, or
// "Don't offer it", leaves it out.
const THIS_PAGE = /\b(?:this|the current|current) (?:page|tab|article|site|website|post|story|listing|product|recipe|video|thread|form|document|doc)\b/i;
function takeOfferedPage() {
  const page = state?.current_page;
  if (!page || $("page-offer").hidden || attached.length >= 5 || !THIS_PAGE.test(composer.value)) return;
  if (!attached.some(tab => tab.id === page.id)) attached.push({id: page.id, title: page.title, host: page.host});
}
function send() {
  if (!(state?.active || connecting(state) || resting(state)) || composer.disabled || pendingSend || !composer.value.trim()) return;
  takeOfferedPage();
  pendingSend = {context, version: ++draftVersion, text: composer.value,
    pages: attached.map(tab => tab.title), users: userMessages(state)};
  toEnd();  // You see what you sent, and the reply to it.
  $("send").disabled = true;
  const values = {value: composer.value, version: draftVersion};
  if (attached.length) values.attach = attached.map(tab => tab.id);
  command("send", values);
  setUsageOpen(false);
  attached = []; renderAttached();
  // What you sent leaves the box at once (a page sent with it may take a
  // moment to read); anything you type now is your next message. If it
  // isn't sent, it comes back (render, from send_result).
  composer.value = ""; fitComposer();
  command("draft", {value: "", version: ++draftVersion});
  renderSending(state);
}

// What you send shows in the chat at once, with "Sending…" and the busy bar,
// until the chat has it (a page sent with it may take a moment to read).
let sendingNode = null;
const userMessages = next => (next?.messages || []).filter(m => m.role === "user").length;
function renderSending(next) {
  // A message Steed holds for a chat still starting (its agent stopped while
  // unused, and your message starts it again) shows as sending too.
  const held = !pendingSend && next?.held ? {text: next.held, pages: [], users: userMessages(next)} : null;
  const sending = pendingSend || held;
  const waiting = sending && userMessages(next) <= sending.users;
  if (!waiting) { sendingNode?.remove(); sendingNode = null; return; }
  if (!sendingNode) {
    sendingNode = document.createElement("article");
    sendingNode.className = "message user sending";
    const heading = document.createElement("div");
    heading.className = "message-heading";
    heading.append(document.createElement("span"), document.createElement("span"));
    heading.firstChild.textContent = "You";
    heading.lastChild.className = "message-state";
    heading.lastChild.textContent = "Sending…";
    const body = document.createElement("div");
    body.className = "message-body";
    userBody(body, sending.text.trim());
    for (const title of sending.pages) {
      const chip = document.createElement("details");
      chip.className = "attachment";
      const summary = document.createElement("summary");
      summary.textContent = `${title} (reading the page…)`;
      chip.append(summary); body.append(chip);
    }
    sendingNode.append(heading, body);
  }
  $("messages").append(sendingNode);
  visible("intro", false); visible("empty-chat", false);
  text("activity-title", "Sending…");
  visible("progress", true);
  $("activity-dot").classList.add("working");
  toEnd();
}

// @ in the message lists your open tabs; a picked tab goes with the message
// (its title, address and text), shown as a chip you can remove.
let attached = [], mentionIndex = 0;
function mentionQuery() {
  const before = composer.value.slice(0, composer.selectionStart);
  const match = before.match(/(^|\s)@([^\s@]*)$/);
  return match ? match[2].toLowerCase() : null;
}
// / at the start of the message lists your skills; picking one runs it on
// the page you are on.
function skillQuery() {
  const match = composer.value.match(/^\/([^\n]*)$/);
  return match ? match[1].trim().toLowerCase() : null;
}
function mentionChoices() {
  const skill = skillQuery();
  if (skill !== null && state) {
    return (state.skills || []).filter(s => s.name.toLowerCase().includes(skill))
      .slice(0, 8).map(s => ({id: s.id, title: s.name, host: s.steps ? "skill · with saved steps" : "skill", skill: true}));
  }
  const query = mentionQuery();
  if (query === null || !state) return [];
  return (state.mention_tabs || []).filter(tab => !attached.some(a => a.id === tab.id) &&
    (tab.title.toLowerCase().includes(query) || tab.host.toLowerCase().includes(query))).slice(0, 8);
}
function renderMentions() {
  const choices = mentionChoices();
  mentionIndex = Math.min(mentionIndex, Math.max(0, choices.length - 1));
  $("mentions").replaceChildren(...choices.map((tab, index) => {
    const item = document.createElement("li");
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", index === mentionIndex);
    const title = document.createElement("strong"), host = document.createElement("span");
    title.textContent = tab.title; host.textContent = tab.host;
    item.append(title, host);
    item.addEventListener("mousedown", event => { event.preventDefault(); pickMention(tab); });
    return item;
  }));
  visible("mentions", choices.length > 0);
}
function pickMention(tab) {
  if (tab.skill) {
    composer.value = "";
    visible("mentions", false);
    command("draft", {value: "", version: ++draftVersion});
    command("skill", {value: tab.id});
    return;
  }
  const start = composer.selectionStart, before = composer.value.slice(0, start);
  const cut = before.replace(/@[^\s@]*$/, "");
  composer.value = cut + composer.value.slice(start);
  composer.selectionStart = composer.selectionEnd = cut.length;
  if (attached.length < 5) attached.push(tab);
  renderAttached(); renderMentions();
  command("draft", {value: composer.value, version: ++draftVersion});
}
// The page you are on: offered by the message box (+ adds it, like an @),
// or added for you to remove (Settings → Agents → New chats), once per page a chat has
// not had. × leaves it out of this chat.
const declined = new Set(), added = new Set();
function renderOffer() {
  const page = state && state.current_page;
  const key = page ? `${state.task_id} ${page.address}` : "";
  const open = !!(page && state.usable && (!state.ended || resting(state)) && !composer.disabled && state.page_offer !== "off"
    && !page.sent && !declined.has(key) && !attached.some(tab => tab.id === page.id)
    && !(state.attached_pages || []).includes(page.id));
  if (open && state.page_offer === "attach" && !added.has(key)) {
    added.add(key);
    if (attached.length < 5) attached.push({id: page.id, title: page.title, host: page.host});
    renderAttached();
    return;
  }
  const offered = open && state.page_offer === "offer";
  visible("page-offer", offered);
  renderChipsRow();
  text("offer-title", offered ? page.title : "");
  $("offer-page").title = offered ? `Not attached yet. Click to send this page with your message: ${page.title} (${page.host})` : "";
}
// The tokens' row in the message box shows only with a token in it.
function renderChipsRow() {
  $("composer-chips").hidden = $("attached").hidden && $("page-offer").hidden && $("carried").hidden;
}
function renderAttached() {
  // Pages Steed attached for you (Ask Agent About Selection or This Page).
  const kept = (state?.attached_pages || []).filter(id => !attached.some(tab => tab.id === id))
    .map(id => ({id, steed: true, title: ((state.mention_tabs || []).find(tab => tab.id === id) || {}).title || "This page"}));
  // A tab's chip names the page it shows now (it may have moved on since).
  const titled = tab => ({...tab, title: ((state?.mention_tabs || []).find(t => t.id === tab.id) || tab).title});
  // Words you selected (Ask Agent About Selection): a chip, not text in the
  // box; they go before your question when you send.
  const quote = state?.quote;
  const quoteChip = quote ? (() => {
    const chip = document.createElement("span");
    chip.className = "tab-chip quote";
    const shown = quote.words.length > 60 ? quote.words.slice(0, 59).trimEnd() + "…" : quote.words;
    // A token in the message box: the words, in quotes (what it is, for a
    // screen reader and on hover).
    const label = document.createElement("span");
    label.className = "chip-label";
    const what = document.createElement("span");
    what.className = "sr-only"; what.textContent = "Quote: ";
    label.append(what, `“${shown}”`);
    chip.append(label);
    chip.title = quote.full;
    const remove = document.createElement("button");
    remove.type = "button"; remove.textContent = "×";
    remove.setAttribute("aria-label", "Leave out the words you selected");
    remove.addEventListener("click", () => command("drop_quote"));
    chip.append(remove);
    return chip;
  })() : null;
  $("attached").replaceChildren(...(quoteChip ? [quoteChip] : []), ...[...kept, ...attached].map(titled).map(tab => {
    const chip = document.createElement("span");
    chip.className = "tab-chip";
    // Plainly attached: it goes with your message (× takes it off). A page's
    // token: its icon and title (what it is, for a screen reader and on hover).
    const label = document.createElement("span");
    label.className = "chip-label";
    const what = document.createElement("span");
    what.className = "sr-only"; what.textContent = "Attached: ";
    label.append(what, tab.title);
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("viewBox", "0 0 16 16"); icon.setAttribute("aria-hidden", "true"); icon.classList.add("chip-icon");
    const sheet = document.createElementNS("http://www.w3.org/2000/svg", "path");
    sheet.setAttribute("d", "M4 1.5h5l3 3v10H4zM9 1.5v3h3M6 8h4M6 11h4");
    icon.append(sheet);
    chip.append(icon, label);
    chip.title = `Attached: ${tab.title} goes with your message`;
    const remove = document.createElement("button");
    remove.type = "button"; remove.textContent = "×";
    remove.setAttribute("aria-label", "Remove " + tab.title);
    remove.addEventListener("click", () => {
      if (tab.steed) { command("drop_attached", {value: tab.id}); return; }
      attached = attached.filter(a => a.id !== tab.id);
      // The page you are on, taken off: not offered again in this chat.
      if (state?.current_page?.id === tab.id) declined.add(`${state.task_id} ${state.current_page.address}`);
      renderAttached();
    });
    chip.append(remove);
    return chip;
  }));
  $("attached").hidden = !attached.length && !kept.length && !quoteChip;
  renderOffer();
  renderChipsRow();
}

function visible(id, show) { $(id).hidden = !show; }
function text(id, value) { $(id).textContent = value || ""; }

// Agents write Markdown. It is drawn with DOM nodes and textContent only,
// never parsed as HTML. A link to a web address (written as one, or a bare
// address) says where it goes when pointed at, and opens in a new tab beside
// yours (Steed checks the address); any other link is shown, not followed.
function linkNode(label, address) {
  const web = /^https?:\/\/[^\s]+$/i.test(address);
  const node = document.createElement(web ? "a" : "span");
  node.className = "link";
  node.textContent = label;
  node.title = address;
  if (web) { node.href = address; node.rel = "noopener noreferrer"; node.dataset.address = address; }
  return node;
}
function inline(parent, source) {
  const pattern = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)|(\[[^\]\n]+\]\([^)\s]+\))|(https?:\/\/[^\s<>]*[^\s<>.,;:!?'")\]])/g;
  let last = 0;
  for (const match of source.matchAll(pattern)) {
    if (match.index > last) parent.append(source.slice(last, match.index));
    const token = match[0];
    let node;
    if (match[1]) { node = document.createElement("code"); node.textContent = token.slice(1, -1); }
    else if (match[2]) { node = document.createElement("strong"); inline(node, token.slice(2, -2)); }
    else if (match[3]) { node = document.createElement("em"); inline(node, token.slice(1, -1)); }
    else if (match[4]) {
      const split = token.indexOf("](");
      node = linkNode(token.slice(1, split), token.slice(split + 2, -1));
    } else node = linkNode(token, token);
    parent.append(node);
    last = match.index + token.length;
  }
  if (last < source.length) parent.append(source.slice(last));
}

const indentOf = line => line.match(/^[ \t]*/)[0].replace(/\t/g, "    ").length;

function markdown(body, source) {
  body.replaceChildren();
  const lines = source.split("\n");
  // Open lists, outermost first: {list, indent, item}. A blank line leaves
  // them open, so items set apart and what is indented under an item stay in
  // one list, numbered on; a numbered list starts at its own first number.
  let paragraph = [], lists = [], blank = false;
  const flush = () => {
    if (paragraph.length) {
      const p = document.createElement("p");
      paragraph.forEach((line, index) => { if (index) p.append(document.createElement("br")); inline(p, line); });
      body.append(p);
      paragraph = [];
    }
  };
  // The item a line indented this far belongs under, if any.
  const under = indent => [...lists].reverse().find(level => indent > level.indent) || null;
  // Where a block goes: inside the item it is indented under, else the body
  // (which closes the lists).
  const place = indent => {
    flush();
    const owner = under(indent);
    if (owner) { lists = lists.slice(0, lists.indexOf(owner) + 1); return owner.item; }
    lists = [];
    return body;
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const indent = indentOf(line);
    const fence = line.match(/^\s*```/);
    if (fence) {
      const target = place(indent);
      const code = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i].slice(Math.min(indent, indentOf(lines[i]))));
      const pre = document.createElement("pre");
      pre.textContent = code.join("\n");
      target.append(pre);
      blank = false;
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(line)) {
      const target = place(indent);
      const rows = [];
      for (; i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i]); i++) rows.push(lines[i]);
      i--;
      const cells = row => row.trim().slice(1, -1).split("|").map(cell => cell.trim());
      const table = document.createElement("table");
      rows.forEach((row, index) => {
        if (/^[\s|:-]+$/.test(row)) return;  // The header's divider line.
        const tr = document.createElement("tr");
        for (const cell of cells(row)) {
          const td = document.createElement(index === 0 && rows.length > 1 && /^[\s|:-]+$/.test(rows[1]) ? "th" : "td");
          inline(td, cell);
          tr.append(td);
        }
        table.append(tr);
      });
      const wrap = document.createElement("div");
      wrap.className = "table";
      wrap.append(table);
      target.append(wrap);
      blank = false;
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    const bullet = line.match(/^\s*([-*+]|(\d{1,9})[.)])\s+(.*)$/);
    const quoted = line.match(/^\s*>\s?(.*)$/);
    if (quoted) {
      // A quote (often from the page): a quote block, its lines together;
      // under a list item when indented under one.
      const target = place(indent);
      const block = document.createElement("blockquote");
      const said = [quoted[1]];
      for (i++; i < lines.length && /^\s*>/.test(lines[i]); i++) said.push(lines[i].replace(/^\s*>\s?/, ""));
      i--;
      said.forEach((part, index) => { if (index) block.append(document.createElement("br")); inline(block, part); });
      target.append(block);
      blank = false;
      continue;
    }
    if (heading) {
      const h = document.createElement("h" + Math.min(6, heading[1].length + 2));
      inline(h, heading[2]);
      place(0).append(h);
    } else if (bullet) {
      flush();
      const kind = bullet[2] === undefined ? "UL" : "OL";
      while (lists.length && lists[lists.length - 1].indent > indent) lists.pop();
      let level = lists[lists.length - 1];
      // At an item's own depth: the next item, unless the kind of list changes.
      if (level && indent - level.indent < 2 && level.list.tagName !== kind) { lists.pop(); level = null; }
      if (!level || indent - level.indent >= 2) {
        // A new list, inside the item it is indented under (or on its own).
        const list = document.createElement(kind);
        if (kind === "OL" && Number(bullet[2]) !== 1) list.start = Number(bullet[2]);
        (lists.length ? lists[lists.length - 1].item : body).append(list);
        level = {list, indent, item: null};
        lists.push(level);
      }
      level.item = document.createElement("li");
      inline(level.item, bullet[3]);
      level.list.append(level.item);
    } else if (!line.trim()) {
      flush();
      blank = true;
      continue;
    } else if (lists.length && (indent > lists[0].indent || !blank)) {
      // Text indented under an item, or straight after it, belongs to it:
      // after a blank line as a paragraph of its own.
      const owner = under(indent) || lists[lists.length - 1];
      lists = lists.slice(0, lists.indexOf(owner) + 1);
      if (blank) {
        const p = document.createElement("p");
        inline(p, line.trim());
        owner.item.append(p);
      } else {
        const last = owner.item.lastChild?.nodeName === "P" ? owner.item.lastChild : owner.item;
        last.append(document.createElement("br"));
        inline(last, line.trim());
      }
    } else {
      lists = [];
      paragraph.push(line);
    }
    blank = false;
  }
  flush();
}

// What you sent with a message (a page, a skill's reading, an automation's
// text) shows as a one-line chip you can open, not a wall of page text.
const ATTACHMENT = /\n*\[(Attached tab|This page|Read by the skill's steps|From the automation|Earlier conversation)(?::\s*([^\]\n]*))?\]\n/g;
// What you typed: words you quoted from a page ("> …", under Steed's "From
// “Horse” (page attached):") show as a quote block with where it is from,
// not as "> evidence" (round 14, design).
const QUOTE_FROM = /^(?:From|About|On the page) “([^”\n]*)”(?: \([^)\n]*\))?:?$/;
function typedBody(body, typed) {
  const lines = typed.split("\n");
  let words = [];
  const flush = () => {
    const said = words.join("\n").trim();
    words = [];
    if (!said) return;
    const node = document.createElement("div");
    node.className = "typed"; node.textContent = said; body.append(node);
  };
  for (let i = 0; i < lines.length; i++) {
    const from = lines[i].match(QUOTE_FROM);
    if (!from && !lines[i].startsWith(">")) { words.push(lines[i]); continue; }
    const quoted = [];
    let j = from ? i + 1 : i;
    for (; j < lines.length && lines[j].startsWith(">"); j++) quoted.push(lines[j].replace(/^>\s?/, ""));
    if (!quoted.length) { words.push(lines[i]); continue; }
    flush();
    const block = document.createElement("blockquote");
    block.className = "quoted";
    block.textContent = quoted.join("\n");
    if (from && from[1]) {
      const cite = document.createElement("cite");
      cite.textContent = from[1];
      block.append(cite);
    }
    body.append(block);
    i = j - 1;
  }
  flush();
}
function userBody(body, text) {
  body.replaceChildren();
  const marks = [...text.matchAll(ATTACHMENT)];
  const typed = (marks.length ? text.slice(0, marks[0].index) : text).trim();
  if (typed) typedBody(body, typed);
  marks.forEach((mark, index) => {
    const end = index + 1 < marks.length ? marks[index + 1].index : text.length;
    const sent = text.slice(mark.index + mark[0].length, end).trim();
    // The address comes last ("title — address"); a title may have a dash.
    const about = mark[2] || "", dash = about.lastIndexOf(" — ");
    const [title, address] = dash < 0 ? [about, ""] : [about.slice(0, dash), about.slice(dash + 3)];
    const chip = document.createElement("details");
    chip.className = "attachment";
    // A page Steed couldn't read says so, open, with why and what to do
    // (browser/reading/page_text.py UNREAD and NO_TEXT), not only to the agent.
    const unread = sent.startsWith("(Steed couldn't read this page");
    if (unread) { chip.open = true; chip.classList.add("unread"); }
    // Only part of a long page fitted (browser/reading/page_text.py trimmed): how much.
    const part = sent.match(/\(Only part of this page was sent: its first ([\d,]+) of ([\d,]+) characters/);
    if (part) chip.classList.add("part");
    const summary = document.createElement("summary");
    // Only part of a long page fitted: how much, as a share ("the first 8%"),
    // with the characters on hover (round 14, design: "part sent: 7,692 of
    // 99,873 characters" read as plumbing), and Send all beside it.
    const share = part ? Math.max(1, Math.round(100 * Number(part[1].replace(/,/g, "")) / Number(part[2].replace(/,/g, "")))) : 0;
    summary.textContent = mark[1] === "From the automation" ? "From the automation"
      : mark[1] === "Earlier conversation" ? `Earlier conversation ${about}`.trim()
      : part ? `${title || "A page"} · read the first ${share}%`
      : `${title || "A page"} (${unread ? "couldn't be read" : mark[1] === "Read by the skill's steps" ? "read by the skill" : "page attached"})`;
    summary.title = part ? `Its first ${part[1]} of ${part[2]} characters went with your message${address ? ` (${address})` : ""}.` : address || "";
    const shown = document.createElement("div");
    shown.className = "attachment-text"; shown.textContent = sent;
    chip.append(summary, shown); body.append(chip);
    if (part && /^https?:\/\//.test(address)) {
      // Send all: the agent reads the rest of the page (Steed's page reader,
      // up to 40,000 characters a part) and answers again.
      const more = document.createElement("button");
      more.type = "button"; more.className = "link-button send-all";
      more.dataset.action = "send_all"; more.dataset.address = address; more.dataset.title = title || "";
      more.textContent = "Send all";
      more.title = `Have the agent read all of “${title || address}”, not only its start, and answer again (it uses more tokens)`;
      body.append(more);
    }
  });
}

function messageNode(log, previous, message, agentName) {
  let node = previous.get(message.id);
  if (!node) {
    node = document.createElement("article");
    node.dataset.id = message.id;
    const heading = document.createElement("div");
    heading.className = "message-heading";
    heading.append(document.createElement("span"), document.createElement("span"));
    heading.lastChild.className = "message-state";
    const body = document.createElement("div");
    body.className = "message-body";
    node.append(heading, body);
    if (message.role !== "user") {
      // Under a reply: Copy (its words, and as shown: a table pastes as
      // one), Retry (the latest only), Highlight on page (when it quotes the
      // page) and Save as note (round 14, design: Copy was the only one).
      const tools = document.createElement("div");
      tools.className = "message-tools";
      const action = (name, words, title) => {
        const button = document.createElement("button");
        button.type = "button"; button.className = `copy-reply reply-${name}`; button.textContent = words;
        button.title = title; button.dataset.tool = name;
        return button;
      };
      tools.append(action("copy", "Copy", "Copy this reply"),
        action("retry", "Retry", "Ask it again: a message of yours asks for a fresh answer"),
        action("show", "Highlight on page", "Light up the words it quotes, on the page"),
        action("note", "Save as note", "Keep this reply in your file library's Notes folder"));
      node.append(tools);
    }
  }
  previous.delete(message.id);
  const user = message.role === "user";
  if (message.role === "note" || message.role === "progress") {
    // Steed's own note (the agent read a page), or the agent's words on its
    // way to an answer (between its tool calls): a line, not a message.
    node.className = "message note" + (message.role === "progress" ? " step" : "");
    node.querySelector(".message-tools")?.remove();
    node.firstChild.hidden = true;
    const line = node.querySelector(".message-body");
    line.textContent = message.text;
    if (message.watch) {
      // Its page, still open in a private window: a tab you watch, in its
      // group, read-only until you take over (round 15).
      const link = document.createElement("button");
      link.type = "button"; link.className = "link-button note-link";
      link.dataset.action = "watch_page"; link.dataset.session = message.watch;
      link.textContent = message.watching ? "Go to its tab" : "Show the page";
      link.title = message.watching ? "The tab showing its page"
        : "Watch its page in a tab, live as it works; take over with a click";
      line.append(" ", link);
    }
    if (message.steps) {
      // Pages read where you don't see them (a private window): which ones,
      // in order, are in Approvals → Steps.
      const link = document.createElement("button");
      link.type = "button"; link.className = "link-button note-link";
      link.dataset.action = "steps"; link.textContent = "See which pages";
      link.title = "Approvals → Steps: each page it opened, in order";
      line.append(" ", link);
    }
    if (message.new_chat) {
      // A long chat's one-time note: a new chat is a click away.
      const link = document.createElement("button");
      link.type = "button"; link.className = "link-button note-link";
      link.dataset.action = "new_chat"; link.textContent = "New chat";
      link.title = "Start a new chat, which reads only what you send it";
      line.append(" ", link);
    }
    log.append(node);
    return;
  }
  node.className = "message " + (user ? "user" : "agent") + (message.earlier ? " earlier" : "");
  node.firstChild.firstChild.textContent = user ? "You" : agentName;
  // Read by the agent: a small tick on your message, not a line of grey
  // text over it (round 14, design); other states ("Waiting to be read",
  // "Not read by agent") still say so in words.
  const read = user && message.delivery === "Read by agent";
  node.firstChild.lastChild.textContent = read ? "" : user ? message.delivery || "" : message.state === "complete" ? "" : (MESSAGE_STATES[message.state] || message.state);
  node.classList.toggle("read", read);
  node.firstChild.hidden = user && !node.firstChild.lastChild.textContent;
  // Agent messages and service diagnostics are data, never HTML or commands.
  const body = node.querySelector(".message-body");
  if (node.dataset.text !== message.text) {
    node.dataset.text = message.text;
    if (user) userBody(body, message.text);
    else markdown(body, message.text);
  }
  if (user) {
    let tick = node.querySelector(".read-tick");
    if (read && !tick) {
      tick = document.createElement("span");
      tick.className = "read-tick";
      tick.setAttribute("role", "img");
      tick.setAttribute("aria-label", "Read by agent");
      tick.title = `Read by ${agentName}`;
      tick.textContent = "✓✓";
      body.append(tick);
    } else if (!read && tick) tick.remove();
  }
  if (!user) {
    const tools = node.querySelector(".message-tools");
    // Retry under the latest reply only, while the chat can take a message.
    tools.querySelector(".reply-retry").hidden = !(message.id === latestReply && state?.active && !state?.replying);
    // Highlight on page: when it quotes a page this chat has, word for word.
    node.pageQuotes = message.page_quotes || [];
    tools.querySelector(".reply-show").hidden = !node.pageQuotes.length;
    markQuotes(node);
    tools.querySelector(".reply-note").hidden = !!message.earlier;
  }
  // A reply still arriving is copied once it is whole.
  node.classList.toggle("streaming", message.state === "streaming");
  log.append(node);
}

// Highlight on page (round 14, both design reviews: answers that link back to
// the passage, which glows on the page): the words a reply quotes from a page
// this chat has (Steed matched them word for word) are marked in it; pointed
// at (on the page you're on) or clicked, the page scrolls to them and they
// glow in the agent's colour. Highlight on page goes through them in turn.
let hovered = null, hoverTimer = null;
const plainWords = text => text.replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, " ").trim().toLowerCase();
function markQuotes(node) {
  const body = node.querySelector(".message-body");
  const key = JSON.stringify(node.pageQuotes);
  if (body.dataset.marked === key + node.dataset.text) return;
  body.dataset.marked = key + node.dataset.text;
  node.pageQuotes.forEach((quote, index) => {
    const wanted = plainWords(quote.text);
    const block = [...body.querySelectorAll("blockquote")].find(b => plainWords(b.textContent).includes(wanted));
    if (block) { block.classList.add("on-page"); block.dataset.quote = index; block.title = "Show this on the page"; return; }
    // Words in quotation marks: the text itself, marked where it is.
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    for (let text; (text = walker.nextNode());) {
      const at = text.nodeValue.indexOf(quote.text);
      if (at < 0 || text.parentElement.closest(".on-page")) continue;
      const range = document.createRange();
      range.setStart(text, at); range.setEnd(text, at + quote.text.length);
      const mark = document.createElement("span");
      mark.className = "on-page"; mark.dataset.quote = index; mark.title = "Show this on the page";
      range.surroundContents(mark);
      break;
    }
  });
}
function lightUp(mark) {
  const said = mark.closest(".message")?.pageQuotes?.[Number(mark.dataset.quote)];
  if (said) command("highlight", {value: said.text, address: said.address});
}
function showOnPage(node) {
  const quotes = node.pageQuotes || [];
  if (!quotes.length) return;
  const index = Number(node.dataset.shown || -1) + 1;
  node.dataset.shown = index % quotes.length;
  const said = quotes[index % quotes.length];
  command("highlight", {value: said.text, address: said.address});
}

// Copy a reply: its words as the agent wrote them, and as shown (so a table
// pastes as a table). Steed puts them on the clipboard; the button says so.
const COPY_HTML = 40000;
function copyMessage(node) {
  if (!node || !node.isConnected || node.classList.contains("streaming")) return;
  const html = node.querySelector(".message-body").innerHTML;
  command("copy", {value: node.dataset.id, html: html.length <= COPY_HTML ? html : ""});
  const button = node.querySelector(".copy-reply");
  if (button) {
    button.textContent = "Copied";
    clearTimeout(button.reset);
    button.reset = setTimeout(() => { button.textContent = "Copy"; }, 1500);
  }
}
// Right-click on a reply offers Copy reply (HtmlSurface asks for these).
let contextMessage = null;
document.addEventListener("contextmenu", event => {
  contextMessage = event.target.closest ? event.target.closest(".message.agent") : null;
});

// A new chat starts with three things to ask, drawn from the page you are
// on (round 14, design: a wall of tips said how to ask, not what): a shop
// page's price, a search's best result, an article's main point. Clicking one
// asks it, with the page.
const SUGGESTIONS = {
  shop: ["Find the price", "Summarise the reviews", "Is this a good deal?"],
  search: ["Which result is best?", "Summarise the top results", "What do these results agree on?"],
  video: ["What's this video about?", "Summarise this page", "What do the comments say?"],
  pdf: ["Summarise this PDF", "What's the main point?", "Find the key numbers"],
  code: ["What does this project do?", "How do I install it?", "Summarise the README"],
  page: ["Summarise this page", "What's the main point?", "Explain it simply"],
  none: ["Summarise my open tabs", "Compare two of my tabs", "What can you do in Steed?"],
};
function pageKind(page) {
  if (!page) return "none";
  const host = (page.host || "").toLowerCase(), address = (page.address || "").toLowerCase(), title = (page.title || "").toLowerCase();
  let path = "";
  try { path = new URL(page.address).pathname.toLowerCase(); } catch (_) { path = ""; }
  if (/\.pdf$/.test(path)) return "pdf";
  if (/(^|\.)(google|bing|duckduckgo|startpage|kagi|ecosia|search\.brave)\./.test(host) || /[?&](q|query|search_query)=/.test(address) || /\/search\b/.test(path)) return "search";
  if (/(^|\.)(youtube\.com|youtu\.be|vimeo\.com|twitch\.tv)$/.test(host)) return "video";
  if (/(^|\.)(github\.com|gitlab\.com|codeberg\.org|bitbucket\.org)$/.test(host)) return "code";
  if (/(^|\.)(amazon|ebay|etsy|walmart|bestbuy|target|aliexpress|ikea)\./.test(host) || /\/(dp|product|products|item|itm|p)\//.test(path) || /(shop|store)/.test(host)
      || /(buy|price|£|\$|€|add to (cart|basket))/.test(title)) return "shop";
  return "page";
}
function renderSuggestions(next, shown) {
  const page = next.current_page;
  const kind = pageKind(page);
  const key = JSON.stringify([shown, kind, page?.id, page?.title]);
  visible("suggestions", shown);
  if ($("suggestions").dataset.key === key) return;
  $("suggestions").dataset.key = key;
  text("suggestions-about", page ? `About ${page.title || page.host}` : "Try");
  $("suggestions-about").title = page ? `${page.title} (${page.host}): each goes with this page` : "";
  $("suggestion-list").replaceChildren(...SUGGESTIONS[kind].map(question => {
    const chip = document.createElement("button");
    chip.type = "button"; chip.className = "suggestion"; chip.textContent = question;
    chip.dataset.question = question;
    chip.title = page ? `Ask “${question}” about ${page.title || page.host}` : `Ask “${question}”`;
    return chip;
  }));
}
function renderHandshake(next, shown) {
  visible("handshake", shown);
  if (!shown) return;
  const name = next.handshake, ready = !!next.active;
  text("handshake-initial", name.trim().charAt(0).toUpperCase());
  $("handshake").classList.toggle("connected", ready);
  text("handshake-text", ready ? `${name} is connected to Steed. Try this first:` : `Connecting ${name} to Steed…`);
  visible("handshake-ask", ready && !!next.can_draft);
}
$("handshake-ask").addEventListener("click", () => {
  if (composer.disabled) return;
  composer.value = $("handshake-ask").textContent;
  command("draft", {value: composer.value, version: ++draftVersion});
  send();
});
$("suggestion-list").addEventListener("click", event => {
  const chip = event.target.closest?.(".suggestion");
  if (!chip || composer.disabled) return;
  const page = state?.current_page;
  // Asked about the page you are on: it goes along, as a click on
  // Attach this page does.
  if (page && pageKind(page) !== "none" && attached.length < 5 && !attached.some(tab => tab.id === page.id)
      && !(state.attached_pages || []).includes(page.id) && !page.sent) {
    attached.push({id: page.id, title: page.title, host: page.host});
  }
  composer.value = chip.dataset.question;
  command("draft", {value: composer.value, version: ++draftVersion});
  send();
});

// The chat follows new replies while you are at (or near) its end. Scrolled
// up to read (the wheel, the keys, the scroll bar, a finger), it stays where
// you are and "New reply ↓" says one came, while there is unseen text below.
// The chat moved by anything else (the panel reflowing as a notice or the
// message box changes size) keeps following.
let followEnd = true, repliesKey = null, scrolledAt = -Infinity;
const nearEnd = log => log.scrollTop + log.clientHeight >= log.scrollHeight - 48;
const SCROLL_KEYS = new Set(["PageUp", "PageDown", "ArrowUp", "ArrowDown", "Home", "End", " "]);
const scrolling = () => { scrolledAt = performance.now(); };
for (const kind of ["wheel", "touchmove", "pointerdown"]) $("messages").addEventListener(kind, scrolling, {passive: true});
document.addEventListener("keydown", event => {
  if (SCROLL_KEYS.has(event.key) && !event.target.closest?.("textarea, input, select")) scrolling();
});
function toEnd() {
  followEnd = true;
  $("messages").scrollTop = $("messages").scrollHeight;
  visible("new-reply", false);
}

let latestReply = null;
function renderMessages(next, reset) {
  const earlier = (next.earlier || []).map(m => ({...m, earlier: true}));
  const key = JSON.stringify([earlier, next.messages, next.agent_name, next.active, next.replying]);
  latestReply = [...next.messages].reverse().find(m => m.role === "agent")?.id || null;
  if (key === messagesKey) return;
  messagesKey = key;
  const log = $("messages");
  const replies = JSON.stringify(next.messages.filter(m => m.role === "agent").map(m => [m.id, m.text.length]));
  const replied = !reset && repliesKey !== null && replies !== repliesKey;
  repliesKey = replies;
  if (reset) followEnd = true;
  const previous = new Map([...log.children].filter(n => n.dataset.id).map(node => [node.dataset.id, node]));
  const divider = log.querySelector(".continued") || Object.assign(document.createElement("div"), {className: "continued"});
  const name = next.agent_name || "Agent";
  for (const message of earlier) messageNode(log, previous, message, name);
  if (earlier.length) { divider.textContent = "Continued after the chat closed"; log.append(divider); } else divider.remove();
  for (const message of next.messages) messageNode(log, previous, message, name);
  for (const node of previous.values()) node.remove();
  if (followEnd) toEnd();
  else if (replied && !nearEnd(log)) visible("new-reply", true);
}

function when(stamp) {
  const time = Date.parse(stamp);
  if (Number.isNaN(time)) return "";
  const minutes = Math.max(0, (Date.now() - time) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${Math.floor(minutes)} min ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} h ago`;
  if (minutes < 10080) return `${Math.floor(minutes / 1440)} d ago`;
  return new Date(time).toLocaleDateString(undefined, {month: "short", day: "numeric"});
}

const STATUS_WORDS = {cancelled: "stopped", interrupted: "closed", failed: "error", completed: "ended"};

function renderChats(next) {
  const chats = next.tasks || [];
  const selected = chats.findIndex(chat => chat.id === next.task_id);
  // The open chat stays listed even when it is older than the recent few.
  const shown = showAllChats ? chats : chats.filter((chat, index) => index < RECENT_CHATS || index === selected);
  const list = $("tasks");
  list.replaceChildren(...shown.map(chat => {
    const item = document.createElement("li");
    item.className = "chat-row" + (chat.id === next.task_id ? " current" : "") + (chat.live ? " live" : "");
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", String(chat.id === next.task_id));
    item.tabIndex = 0;
    item.dataset.id = chat.id;
    const title = document.createElement("span");
    title.className = "chat-title";
    title.textContent = chat.title || chat.label;
    const meta = document.createElement("span");
    meta.className = "chat-meta";
    // The green dot in words: open (connected, using nothing until you
    // send a message) or working (its agent is replying now).
    const live = chat.live ? (chat.working ? "working" : "open") : "";
    item.classList.toggle("working", !!(chat.live && chat.working));
    meta.textContent = [chat.agent, when(chat.when), live || STATUS_WORDS[chat.status] || chat.status].filter(Boolean).join(", ");
    const who = chat.agent || "The agent";
    item.title = !chat.live ? ""
      : chat.working ? `Working: ${who} is replying in this chat now.`
      : `Open: ${who} is connected and waiting for your next message. It uses nothing until you send one.`;
    item.append(title, meta);
    return item;
  }));
  const hidden = chats.length - shown.length;
  visible("more-chats", chats.length > RECENT_CHATS);
  text("more-chats", showAllChats ? "Show fewer" : `${hidden} more`);
}

// An option shows its whole name on hover too, however narrow the list.
function option(label, value) {
  const item = new Option(label, value);
  item.title = label;
  return item;
}
// A model: its name in the box, and in the open list (Steed's glass list,
// controls.js) what it is for under it, where Steed knows ("Haiku" over
// "fastest, uses the least"); the whole of both on hover.
function modelOption(label, value, hint, name) {
  const shown = name || label;
  const item = option(shown, value);
  item.title = hint ? `${label} · ${hint}` : label;
  const detail = [shown !== label ? label : "", hint || ""].filter(Boolean).join(" · ");
  if (detail) item.dataset.detail = detail;
  return item;
}

// Assistants grouped by where they run, then a way to add another.
function agentOptions(agents) {
  const groups = new Map();
  for (const entry of agents) {
    if (!groups.has(entry.where)) groups.set(entry.where, []);
    groups.get(entry.where).push(entry);
  }
  const nodes = [];
  for (const [where, list] of groups) {
    const group = document.createElement("optgroup");
    group.label = where;
    group.append(...list.map(entry => option(entry.name, entry.id)));
    nodes.push(group);
  }
  nodes.push(option("Add an assistant…", "__add"));
  return nodes;
}

// A list cut short still says, on hover, what is chosen in full (a model
// with what it is for).
function showChosen(id, prefix = "") {
  const chosen = $(id).selectedOptions[0];
  $(id).title = chosen ? prefix + (chosen.title || chosen.textContent) : "";
}

function renderAgents(next) {
  const agents = next.agents || [];
  const known = JSON.stringify(agents.map(a => [a.id, a.name, a.where]));
  for (const id of ["welcome-agent", "chat-agent"]) {
    if ($(id).dataset.known !== known) {
      $(id).replaceChildren(...agentOptions(agents));
      $(id).dataset.known = known;
    }
  }
  const current = agents.find(a => a.id === next.new_agent) || agents[0];
  $("welcome-agent").dataset.current = current ? current.id : "";
  // + is a new chat, with the agent new chats use; the others keep going.
  $("new-chat").title = current ? `Start a new chat with ${current.name}. Your other chats keep going.` : "Add an assistant";
  $("new-chat").setAttribute("aria-label", current ? `New chat with ${current.name}` : "Add an assistant");
  // By the message box: the open chat's agent; choosing another starts a
  // new chat with it.
  const mine = agents.find(a => a.id === next.chat_agent);
  visible("chat-agent", !!mine);
  if (mine) {
    $("chat-agent").value = $("chat-agent").dataset.current = mine.id;
    showChosen("chat-agent", "This chat's agent: ");
    $("chat-agent").title += ". Choose another to start a new chat with it.";
  }
  // Beside it, the chat's model: another one serves its next replies.
  const models = next.chat_models || [], hints = next.chat_model_hints || {};
  const names = next.chat_model_names || {};
  visible("chat-model", models.length > 1);
  if (models.length > 1) {
    const key = JSON.stringify([models, hints, names]);
    if ($("chat-model").dataset.key !== key) {
      $("chat-model").replaceChildren(...models.map(([value, label]) => modelOption(label, value, hints[value], names[value])));
      $("chat-model").dataset.key = key;
    }
    $("chat-model").value = next.chat_model || "";
    showChosen("chat-model", "This chat's model: ");
    // Its whole name when pointed at ("Claude Code's default"), not "Default".
    const whole = models.find(([value]) => value === (next.chat_model || ""));
    if (whole) $("chat-model").title = "This chat's model: " + whole[1];
    $("chat-model").title += ". Choose another for its next replies.";
    // Shown while the chat starts (the box keeps its shape), chosen once ready.
    $("chat-model").disabled = !next.chat_model_ready;
  }
  // No assistant yet: the button adds one rather than starting a chat that
  // cannot run.
  $("welcome-start").textContent = current ? "Start" : "Add an assistant";
  $("welcome-start").dataset.action = current ? "new_chat" : "add_assistant";
  $("welcome-agent").hidden = !current;
  visible("continue-session", agents.some(a => a.id === "claude"));
  // Chats are off (private browsing, or unavailable): nothing offers to
  // start one, so no agent, model or other way in shows either.
  visible("more-ways", next.available);
  if (!current) { for (const id of ["welcome-model-row", "welcome-model-hint"]) visible(id, false); return; }
  $("welcome-agent").value = current.id;
  showChosen("welcome-agent", "Agent: ");
  const modelsKey = current.id + JSON.stringify([current.models, current.hints || {}]);
  // The model a new chat starts with, under Start (Settings → Agents has
  // the same choice).
  for (const id of ["welcome-model"]) {
    if ($(id).dataset.key !== modelsKey) {
      $(id).replaceChildren(...current.models.map(([value, label]) => modelOption(label, value, (current.hints || {})[value])));
      // The name in the closed box, what each is for in the open list
      // (round 10: "GPT-6.1 Terra (default) · Efficient mod…" cut short).
      $(id).dataset.key = modelsKey;
    }
    $(id).value = next.new_model || "";
    showChosen(id, "Model: ");
    // What the chosen model is for, in plain words, under it: seen without
    // opening the list (round 12, ai: "GPT-6.1 Terra (default)", Astra and
    // Fable said nothing of which is fast, cheap or careful).
    const said = (current.hints || {})[next.new_model || ""] || "";
    text(`${id}-hint`, said ? said[0].toUpperCase() + said.slice(1) + "." : "");
    visible(`${id}-hint`, !!said && current.models.length > 1 && next.available);
  }
  visible("welcome-model-row", next.available && current.models.length > 1);
}

window.steedUI = {focus() {
  // A draft put here for you to finish: type on from its end (the chat
  // list, if you left it open, folds away so it does not cover the chat).
  if (composer.disabled || $("compose").hidden) return false;
  setChatsOpen(false);
  composer.focus();
  composer.setSelectionRange(composer.value.length, composer.value.length);
  return true;
}, render(next) {
  const switched = context !== next.context;
  state = next;
  if (switched) { context = next.context; draftVersion = next.draft_version; messagesKey = null; activityOpen = null; usageOpen = false; }
  // Another chat shown (you picked it, or Steed opened it for you: Extract
  // This, a notification): the chat list folds away rather than covering it.
  if (switched) { setChatsOpen(false); $("chat-more").open = false; }
  const answered = !switched && pendingSend && next.send_result.context === context && next.send_result.version >= pendingSend.version;
  // The chat went away before it was sent: it can't go now either.
  const dropped = !switched && pendingSend && !answered && !next.active && !connecting(next) && !resting(next);
  if ((answered && !next.send_result.sent) || dropped) {
    // Not sent: your message goes back in the box, before anything typed since.
    const typed = composer.value.trim();
    composer.value = pendingSend.text + (typed ? "\n\n" + typed : "");
    command("draft", {value: composer.value, version: ++draftVersion});
  }
  if (switched || (!next.active && !connecting(next) && !resting(next)) || answered) pendingSend = null;
  document.documentElement.dataset.theme = next.dark ? "dark" : "light";
  visible("unsafe", next.yolo);
  visible("paused", next.paused);
  visible("bridge-on", next.bridge);
  visible("hide-sidebar", !!next.docked);
  $("hide-sidebar").title = next.close_key ? `Close (${next.close_key})` : "Close";
  visible("welcome", !next.usable);
  // In incognito and the private profile agents are off: no "Start a chat".
  visible("welcome-title", !next.private);
  visible("welcome-off", !!next.private);
  visible("welcome-start-row", next.available && next.has_provider);
  text("welcome-copy", next.private ? "Agent chats are off in private browsing. Switch to a regular profile to chat." : next.available ? "Ask for anything. It keeps working while you browse." : "Agent chats are unavailable. Open Connection setup from the Agents menu to check your connection.");
  visible("welcome-note", !next.private);
  text("welcome-note", next.yolo ? "YOLO: agents don't ask first (sites set to ask still do). Change it in Settings → Agents." : `Only what you send is shared. Asking first: ${next.mode || "Read public sites"} (Settings → Agents).`);
  visible("new-chat", next.available && next.has_provider);
  visible("task-picker", next.available && next.tasks.length > 0);
  visible("chats-toggle", next.available && next.tasks.length > 0);
  // The chats stand in a column of their own only in a wide tab with chats
  // to list (agents.css): in the sidebar, however wide, they fold behind
  // "Chats" (dragged to 795 px, its × wrapped under an empty column).
  $("workspace").classList.toggle("docked", !!next.docked);
  $("workspace").classList.toggle("listing", !!(next.available && next.tasks.length > 0));
  fitHead();
  renderChats(next);
  renderAgents(next);
  visible("activity", next.usable);
  text("activity-title", next.activity.title);
  text("activity-hint", next.activity.hint);
  text("running-model", next.activity.model);
  // What the agent reported using so far (growing as it replies): one short
  // line, with the rest (cache reads, whose account, Steed charges nothing,
  // asking before an amount) a click away.
  const used = next.usage_parts || {};
  const tokens = used.tokens || next.usage;
  // A reply under way adds its cost when it ends: "+ …" until then.
  const more = used.pending ? " + …" : "";
  // Who pays, on the line itself when the agent said (round 10: "This
  // chat: about $0.35" made every question feel like it cost money). On a
  // plan (ChatGPT, Claude) a question has no price of its own: the line
  // says whose plan the tokens count toward, and what they would cost at
  // API prices is in the details (Steed never estimates a cost).
  const plan = !!used.plan;
  // What it comes out of, with the plan's name when the agent said it ("on
  // your Claude Max plan"); "plan not reported" when it didn't say (Steed
  // doesn't guess).
  const whose = next.billed ? ` on ${next.billed}` : " (plan not reported)";
  const priced = used.cost && !plan ? `about ${used.cost}${used.partial ? " (where reported)" : ""}${more} · ` : "";
  text("usage-text", next.usage ? `This chat: ${priced}${tokens}${whose}` : "");
  // Round 11: tokens mean nothing to most people (136k for one compare,
  // 40k for a two-sentence summary). Beside them, in plain words, what
  // makes them grow (Steed doesn't know a plan's share, so it says no more).
  // The ring by the message box fills toward the size where Steed suggests
  // a new chat (round 14, design: the token line over the chat read as
  // plumbing); the words are in what it opens.
  const scale = next.usage_scale || 250000;
  const share = Math.max(0, Math.min(1, (next.usage_tokens || 0) / scale));
  $("usage-arc").style.strokeDasharray = `${Math.max(share * 100, next.usage ? 2 : 0).toFixed(1)} 100`;
  $("usage-fill").style.width = `${(share * 100).toFixed(1)}%`;
  $("usage-wrap").dataset.level = share >= 1 ? "past" : share >= 0.8 ? "near" : "";
  const scaleWords = scale >= 1000000 ? `${+(scale / 1000000).toFixed(1)}M tokens` : `${Math.round(scale / 1000)}k tokens`;
  text("usage-plain", next.usage ? `Long pages and long chats use more. At ${scaleWords} Steed suggests a new chat, which starts small.` : "");
  visible("usage-wrap", !!next.usage);
  text("usage-what", next.usage ? `Tokens measure the text ${next.agent_name || "the agent"} reads and writes: your messages, pages you attach, its own instructions and the chat so far, read again with each message.` : "");
  // "In this chat": a new chat starts from nothing, so its line can be lower
  // than the last one's; cache reads say why many tokens can cost little.
  const cached = used.cached ? `${tokens} (${used.cached}). ` : "";
  const who = next.billed ? `, on ${next.billed}` : "";
  const atApi = used.cost ? `About ${used.cost} at API prices${used.partial ? " (where reported)" : ""}${used.pending ? " before the reply under way (its cost comes when it ends)" : ""}${who}` : `${tokens} so far${who}`;
  const limits = plan ? `${used.cost ? "it counts" : "they count"} toward its usage limits, with no price per question${used.cost ? "" : ` (${next.agent_name || "the agent"} reports tokens, not dollars, and Steed doesn't estimate one)`}`
    : "billed to it as you go";
  const unsaid = `Plan not reported: ${next.agent_name || "the agent"} didn't say which plan or account it uses (a plan's limits, or your bill if you pay as you go)`;
  text("usage-detail", next.usage ? (next.billed ? `${cached}${atApi}: ${limits}. Steed charges nothing.` : `${cached}${atApi}. ${unsaid}. Steed charges nothing.`) : "");
  if (!next.usage) usageOpen = false;
  $("usage").setAttribute("aria-expanded", String(usageOpen));
  visible("usage-more", !!next.usage && usageOpen);
  $("usage-wrap").classList.toggle("pinned", usageOpen);
  // Ask me before this chat passes an amount: in the cost line's menu, where
  // the cost is (round 11: a link tucked inside the details), for an agent
  // that reports a cost. Don't ask is the default.
  visible("usage-ask", !!used.cost);
  $("usage").title = next.usage ? `What ${next.agent_name || "the agent"} reported this chat used so far. ${next.billed ? `It comes out of ${next.billed} (${plan ? "its usage limits" : "billed as you go"})` : "It comes out of a plan or account it didn't report"}, not from Steed, which doesn't estimate it. Click for more.` : "";
  // A reply with no sign of life for a while: said plainly, with Retry and
  // Stop (round 11: "Codex is thinking…" for 40+ seconds, nothing else).
  visible("quiet", !!next.quiet);
  text("quiet-title", next.quiet ? next.quiet.title : "");
  text("quiet-text", next.quiet ? next.quiet.text : "");
  // Past the amount you chose: the chat waits for your word.
  visible("cost-held", !!next.cost_held);
  text("cost-held-title", next.cost_held ? `This chat has used ${next.cost_held.spent}` : "");
  text("cost-held-text", next.cost_held ? `That's past the ${next.cost_held.limit} you chose to be asked at. Your next message waits until you say.` : "");
  // What a new chat starts with (its agent, model, tools, the page you're on,
  // when an unused agent stops) is chosen in Settings → Agents → New chats:
  // the sidebar is for the conversation (round 14, design: its "Settings and
  // tools" read like a debug console).
  const asks = JSON.stringify(next.cost_asks || []);
  for (const id of ["usage-cost-ask"]) {
    if ($(id).dataset.known !== asks) {
      $(id).replaceChildren(...(next.cost_asks || []).map(([value, label]) => option(label, value)));
      $(id).dataset.known = asks;
    }
    $(id).value = String(next.cost_ask || 0);
  }
  // A closed chat already says so in its title; a chat connected as usual
  // says so by its green dot (and on hover), so its card is one line (round
  // 12, ai: the sidebar was busy). Anything else (connecting, paused, check
  // sign-in, waiting to reconnect) shows.
  text("connection", next.ended ? "" : next.connection.label); $("connection").dataset.tone = next.connection.tone;
  const usual = next.connection.state === "connected" && next.connection.tone === "success";
  visible("connection", !next.ended && !!next.connection.label && !usual);
  $("activity-dot").title = next.ended ? "" : next.connection.label || "";
  text("delivery", next.delivery);
  renderActivityDetails();
  visible("progress", next.activity.busy);
  // All well and waiting for you: a dot and a quiet line, not a card.
  $("activity").classList.toggle("calm", !next.activity.busy && !next.ended && usual && !next.quiet && !next.signin);
  $("activity-dot").classList.toggle("working", next.activity.busy);
  $("activity-dot").dataset.connection = next.connection.state;
  visible("error", !!next.error); text("error", next.error);
  // Something the agent ran into that Steed can see (its tools failing).
  visible("agent-note", !!next.note); text("agent-note-text", next.note);
  visible("tool-failure", !!next.failure);
  // Your tab coming back is news, not a problem: one quiet line.
  const quiet = next.failure?.code === "tab_returned";
  $("tool-failure").classList.toggle("quiet", quiet);
  visible("failure-close", quiet);
  $("tool-failure").title = quiet ? `${next.failure.title}. ${next.failure.guidance}` : "";
  if ((quiet ? next.failure.sequence : null) !== quietSequence) {
    quietSequence = quiet ? next.failure.sequence : null;
    armQuietNotice();
  }
  text("failure-title", next.failure ? next.failure.title : "");
  // No internal names on hover ("Tab control (tab_returned)", round 18, ai):
  // the operation and its code are in Receipts, for whoever looks closer.
  $("failure-title").title = "";
  text("failure-guidance", next.failure?.guidance);
  // A refusal with nothing to check has only Dismiss.
  visible("failure-details", !!next.failure?.action);
  $("failure-details").dataset.action = next.failure?.action || "receipts";
  $("failure-details").textContent = next.failure?.action === "permissions" ? "See approvals" : "See what it did";
  visible("attention", next.usable && (next.pending > 0 || next.requests > 0));
  visible("pending", next.usable && next.pending > 0); text("pending", `Review ${next.pending} approval${next.pending === 1 ? "" : "s"}`);
  visible("agent-requests", next.usable && next.requests > 0); text("agent-requests", `Answer the agent (${next.requests})`);
  visible("conversation", next.usable);
  // A closed chat offers what can happen next instead of a dead composer;
  // one whose agent stopped while unused keeps its message box.
  visible("compose", next.usable && (!next.ended || resting(next)));
  visible("ended", next.usable && next.ended && !resting(next));
  visible("continue-chat", next.can_continue);
  // The agent was not signed in: another one set up here is a click away.
  visible("switch-to", !!next.switch_to);
  text("switch-to", next.switch_to ? `Use ${next.switch_to.name} instead` : "");
  $("ended-new").classList.toggle("primary", !next.can_continue);
  renderMessages(next, switched);
  // A new chat: its question, where the chat you left went, and the ways to
  // ask (and how a page goes along), one under the other.
  const fresh = next.messages.length === 0 && !(next.earlier || []).length;
  visible("intro", fresh);
  // Started from Welcome: the agent and Steed meet, then one question to
  // start with (design review), instead of the usual three.
  const greeting = fresh && !next.ended && !!next.handshake;
  renderHandshake(next, greeting);
  visible("empty-chat", fresh && !greeting);
  visible("ways", fresh && !next.ended && !greeting);
  renderSuggestions(next, fresh && !next.ended && !!next.can_draft && !greeting);
  // And what else agents do for you, and where, in a few words each (the
  // Agents menu's tooltips say the same).
  // Folded to one line, so a new chat isn't a wall of words; the empty
  // sidebar has the same.
  const also = JSON.stringify(next.also || []);
  for (const id of ["also", "welcome-also"]) {
    if ($(id).dataset.known === also) continue;
    $(id).replaceChildren(...(next.also || []).map(([name, words]) => {
      const item = document.createElement("li"), title = document.createElement("strong");
      title.textContent = name + ":";
      item.append(title, " " + words + ".");
      return item;
    }));
    $(id).dataset.known = also;
  }
  visible("also-box", fresh && !next.ended && !!(next.also || []).length);
  visible("welcome-also-box", next.available && !!(next.also || []).length);
  // A chat that was paused to make room for this one says so, by name, in
  // plain words: no question first (round 12, ai: "Close a chat?" over
  // another dialog), and not "rests" (round 13, ai: unclear).
  const aside = next.set_aside ? `Paused “${next.set_aside}” to start this one; it picks up where it left off when you go back to it.` : "";
  const others = next.others_live ? `${next.others_live === 1 ? "Your other chat keeps" : "Your other chats keep"} going in the chat list.` : "";
  text("others-note", [aside, others].filter(Boolean).join(" "));
  // Why one was paused, for whoever asks: Steed keeps two agents running.
  $("others-note").title = aside ? "Steed keeps two agents running at once, to save memory; the one you used longest ago pauses for a new chat." : "";
  visible("others-note", !!(aside || others));
  if (next.error && !switched) carryTo = null;  // No new chat came of it.
  // You cancelled switching agent: nothing to carry.
  if (next.switches_cancelled !== switchesCancelled) { switchesCancelled = next.switches_cancelled; carryTo = null; }
  // A conversation carried over from another agent goes with your next message.
  visible("carried", !!next.carried && !next.ended);
  renderChipsRow();
  text("carried-text", next.carried ? `Earlier conversation with ${next.carried}` : "");
  $("carried").title = next.carried ? `What was said with ${next.carried} goes with your message, so ${next.agent_name || "the agent"} can carry on.` : "";
  if (switched && carryTo) {
    // The new chat with the agent you chose: your text comes along.
    if (next.chat_agent === carryTo && composer.value.trim()) carryText = composer.value;
    carryTo = null;
  }
  if (next.draft === carryText) carryText = null;
  if (carryText !== null && carryText.startsWith(next.draft)) {
    // It has what you typed before the switch, not since: keep it all.
    draftVersion = Math.max(draftVersion, next.draft_version);
    command("draft", {value: carryText, version: ++draftVersion});
  } else if (switched || next.draft_version >= draftVersion) {
    carryText = null;
    if (composer.value !== next.draft) composer.value = next.draft;
    draftVersion = next.draft_version;
  }
  composer.disabled = !next.can_draft;
  if (next.error) focusComposer = false;  // No new chat came of it.
  if (focusComposer && next.usable && !next.ended && !composer.disabled) { focusComposer = false; composer.focus(); }
  // Plain words, whether or not the agent is connected yet: what you type
  // waits in the box until it is.
  // "@ adds a tab" is said here rather than on a line of its own under the
  // box (round 12, ai: the sidebar was busy).
  composer.placeholder = next.quote ? "Ask about the words you selected…" : `Message ${next.agent_name || "your agent"}… (@ adds a tab)`;
  fitComposer();
  renderSend();
  renderAttached();
  // Give tab control… and Stop chat in the ⋯ by the message box, not a row
  // of their own under it (round 12, ai: the sidebar was busy).
  // The chat's ⋯: tab control, what it did, where it shows, Clear and Stop,
  // and Settings… (Settings → Agents); the one place for these, beside the
  // chat they are about.
  visible("cancel", next.can_cancel); visible("delegate", next.can_delegate);
  visible("chat-more", next.usable);
  if ($("chat-more").hidden) $("chat-more").open = false;
  visible("open-tab", !!next.docked); visible("show-sidebar", !next.docked);
  for (const id of ["permissions", "files", "receipts", "clear"]) $(id).disabled = !next.usable;
  // What agents have used so far: under the chat list (per assistant when
  // pointed at; Agent Activity has the rest).
  const spent = next.spent || {};
  // Per assistant, each in what it reported (dollars, or tokens on a plan):
  // "Today: Claude Code $0.34 · Codex 117k tokens on your ChatGPT plan".
  text("spent", spent.line || "");
  $("spent").title = spent.detail || "";
  visible("spent", !!spent.line);
  renderSending(next);
  // Whatever above changed size, the end of the chat stays in view.
  if (followEnd && next.usable) toEnd();
  return true;
}};

// While a reply is under way and nothing new is typed, Send is Stop: it
// stops the reply and keeps the chat (round 13, ai: no obvious way to stop a
// running answer; Stop chat in the ⋯ ends the whole chat). Something typed
// is sent as usual: it waits its turn.
const stopping = () => !!(state?.replying && !composer.value.trim() && !pendingSend);
function renderSend() {
  const stop = stopping();
  $("send").classList.toggle("stop", stop);
  $("send").disabled = !stop && (!(state?.active || connecting(state) || resting(state)) || !!pendingSend);
  $("send").classList.toggle("ready", !stop && !!composer.value.trim() && !$("send").disabled);
  $("send").setAttribute("aria-label", stop ? "Stop the reply" : "Send");
  $("send").title = stop ? `Stop ${state?.agent_name || "the agent"}'s reply (the chat stays)` : "Send (Enter)";
}

function fitComposer() {
  composer.style.height = "auto";
  composer.style.height = Math.min(composer.scrollHeight, 220) + "px";
}

function renderActivityDetails() {
  const details = [next => next.activity.model, next => next.activity.hint, next => next.delivery].some(f => f(state));
  // A closed chat's bar below already says what can happen next, but how to
  // sign in stays in view.
  // Folded while all is well (the model shows by the message box); open
  // when something needs you: signing in, a connection in trouble.
  const open = details && (activityOpen ?? (state.signin || (!state.ended && state.connection.tone === "warning")));
  visible("activity-details", open);
  $("activity-toggle").setAttribute("aria-expanded", String(open));
  $("activity-toggle").disabled = !details;
}

function setUsageOpen(open) {
  usageOpen = open;
  $("usage").setAttribute("aria-expanded", String(open));
  visible("usage-more", open && !!state?.usage);
  $("usage-wrap").classList.toggle("pinned", open);
}

// The quiet notice goes once it has been in view a while (a hidden panel
// waits until it shows again).
function armQuietNotice() {
  clearTimeout(quietTimer);
  const shown = quietSequence;
  if (shown === null || document.hidden) return;
  quietTimer = setTimeout(() => {
    if (state?.failure?.sequence === shown && state.failure.code === "tab_returned") command("dismiss_failure");
  }, quietNoticeMs);
}
document.addEventListener("visibilitychange", armQuietNotice);

// The header stays one row at any width and in any language: when its
// words don't fit, New chat says it with its + alone (its name stays for
// screen readers and on hover).
function fitHead() {
  const head = document.querySelector("#rail .rail-head");
  if (!head) return;
  head.classList.remove("tight");
  const shown = [...head.children].filter(e => !e.hidden && e.offsetWidth > 0);
  const wrapped = shown.some(a => shown.some(b => a.offsetTop >= b.offsetTop + b.offsetHeight));
  head.classList.toggle("tight", wrapped);
}
let headWidth = 0;
new ResizeObserver(entries => {
  const width = Math.round(entries[0].contentRect.width);
  // After this frame: fitting changes the header's height, which a
  // ResizeObserver must not see in the same frame.
  if (width !== headWidth) { headWidth = width; requestAnimationFrame(fitHead); }
}).observe(document.querySelector("#rail .rail-head"));

function setChatsOpen(open) {
  chatsOpen = open;
  $("workspace").classList.toggle("chats-open", open);
  $("chats-toggle").setAttribute("aria-expanded", String(open));
}

function choose(row) {
  if (!row) return;
  carryTo = carryText = null;
  command("select", {value: row.dataset.id});
  setChatsOpen(false);
}

$("messages").addEventListener("scroll", () => {
  const log = $("messages");
  if (nearEnd(log)) {
    followEnd = true;
    visible("new-reply", false);
  } else if (performance.now() - scrolledAt < 1500) {
    followEnd = false;  // You scrolled away to read.
  } else if (followEnd && state?.usable) {
    toEnd();  // Moved by the page, not by you: the end stays in view.
  }
});
// A taller composer or header must not hide the newest lines.
new ResizeObserver(() => { if (followEnd && state?.usable) toEnd(); }).observe($("messages"));
// Fitted while the panel had no width yet (text wraps a letter a line), the
// message box would stay at its tallest: it fits again whenever the width changes.
addEventListener("resize", () => { if (!$("compose").hidden) fitComposer(); });
$("new-reply").addEventListener("click", toEnd);
$("messages").addEventListener("click", event => {
  const button = event.target.closest(".copy-reply");
  const node = button?.closest(".message");
  if (button?.dataset.tool === "retry") command("retry_last");
  else if (button?.dataset.tool === "note" && node) {
    command("save_note", {value: node.dataset.id});
    button.textContent = "Saved to Notes";
    clearTimeout(button.reset);
    button.reset = setTimeout(() => { button.textContent = "Save as note"; }, 2000);
  } else if (button?.dataset.tool === "show" && node) showOnPage(node);
  else if (button) copyMessage(node);
  const quote = event.target.closest?.(".on-page");
  if (quote && !button) lightUp(quote);
  openLink(event);
});
// A quote from the page you are on lights up there as you point at it.
$("messages").addEventListener("pointerover", event => {
  const quote = event.target.closest?.(".on-page");
  if (!quote || quote === hovered) return;
  hovered = quote;
  clearTimeout(hoverTimer);
  hoverTimer = setTimeout(() => {
    const said = quote.closest(".message")?.pageQuotes?.[Number(quote.dataset.quote)];
    if (hovered === quote && said && state?.current_page?.address === said.address) lightUp(quote);
  }, 350);
});
// Leaving a quote you pointed at (with none pointed at there is nothing to
// leave: round 18's "Cannot read properties of null (reading 'contains')").
$("messages").addEventListener("pointerout", event => {
  if (hovered && event.target.closest?.(".on-page") === hovered && !hovered.contains(event.relatedTarget)) hovered = null;
});
// A link in a reply, clicked (or middle-clicked): a new tab beside yours.
function openLink(event) {
  const link = event.target.closest?.("a.link");
  if (!link) return;
  event.preventDefault();
  if (event.button === 0 || event.button === 1) command("open_link", {value: link.dataset.address || ""});
}
$("messages").addEventListener("auxclick", openLink);
window.steedUI.contextItems = () =>
  contextMessage && contextMessage.isConnected && !contextMessage.classList.contains("streaming") ? ["Copy reply"] : [];
window.steedUI.contextAction = index => { if (index === 0) copyMessage(contextMessage); };
$("activity-toggle").addEventListener("click", () => {
  if (!state) return;
  activityOpen = $("activity-toggle").getAttribute("aria-expanded") !== "true";
  renderActivityDetails();
});
composer.addEventListener("input", () => { carryText = null; fitComposer(); renderSend(); renderMentions(); command("draft", {value: composer.value, version: ++draftVersion}); });
composer.addEventListener("keydown", event => {
  const choices = $("mentions").hidden ? [] : mentionChoices();
  if (choices.length && ["ArrowDown", "ArrowUp"].includes(event.key)) {
    event.preventDefault();
    mentionIndex = (mentionIndex + (event.key === "ArrowDown" ? 1 : choices.length - 1)) % choices.length;
    renderMentions(); return;
  }
  if (choices.length && (event.key === "Enter" || event.key === "Tab")) { event.preventDefault(); pickMention(choices[mentionIndex]); return; }
  if (choices.length && event.key === "Escape") { event.preventDefault(); visible("mentions", false); return; }
  // Enter sends, a draft Steed put in for you (Ask Agent To ▸ Extract) as
  // much as what you typed; Shift+Enter adds a line (Ctrl+Enter also sends).
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); send(); }
});
composer.addEventListener("blur", () => visible("mentions", false));
$("tasks").addEventListener("click", event => choose(event.target.closest(".chat-row")));
$("tasks").addEventListener("keydown", event => {
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(event.target.closest(".chat-row")); }
});
$("more-chats").addEventListener("click", () => { showAllChats = !showAllChats; if (state) renderChats(state); });
$("chats-toggle").addEventListener("click", () => setChatsOpen(!chatsOpen));
// The chat list drops down over the chat: Escape, or a click anywhere else,
// closes it, as a dropdown closes (the keyboard goes back to its button).
document.addEventListener("keydown", event => {
  if (!chatsOpen || event.key !== "Escape" || event.defaultPrevented) return;
  event.preventDefault();
  setChatsOpen(false);
  $("chats-toggle").focus();
});
document.addEventListener("pointerdown", event => {
  if (chatsOpen && !event.target.closest?.("#rail-body, #chats-toggle")) setChatsOpen(false);
});
// The ⋯ by the message box closes once one of its items is chosen, on
// Escape, and on a click anywhere else.
$("chat-more").addEventListener("click", event => {
  if (event.target.closest?.(".chat-more-menu button")) $("chat-more").open = false;
});
document.addEventListener("pointerdown", event => {
  if ($("chat-more").open && !event.target.closest?.("#chat-more")) $("chat-more").open = false;
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape" || !$("chat-more").open || event.defaultPrevented) return;
  event.preventDefault();
  $("chat-more").open = false;
  $("chat-more").querySelector("summary").focus();
});
// A model chosen, typing goes on in the message box, not in the list.
$("chat-model").addEventListener("change", () => { command("chat_model", {value: $("chat-model").value}); if (!composer.disabled) composer.focus(); });
for (const id of ["usage-cost-ask"]) $(id).addEventListener("change", () => {
  const value = $(id).value;
  // Other amount… asks for yours; until then the list shows the one chosen.
  if (value === "__other") $(id).value = String(state?.cost_ask || 0);
  command("cost_ask", {value});
});
// Settings → Agents → Spending, where both amounts are (the one a chat may
// reach before Steed asks, and a day's alert).
$("ask-cost").addEventListener("click", () => command("spending"));
$("usage").addEventListener("click", () => setUsageOpen(!usageOpen));
// Like the chat list, the details fold away with a click anywhere else or
// Escape (the keyboard goes back to the line).
document.addEventListener("pointerdown", event => {
  // (The spending list opens over the page, outside it: choosing there keeps it.)
  if (usageOpen && !event.target.closest?.("#usage-wrap, .steed-list")) setUsageOpen(false);
});
document.addEventListener("keydown", event => {
  if (!usageOpen || event.key !== "Escape" || event.defaultPrevented) return;
  event.preventDefault();
  setUsageOpen(false);
  $("usage").focus();
});
$("offer-page").addEventListener("click", () => {
  const page = state?.current_page;
  if (!page || attached.length >= 5) return;
  attached.push({id: page.id, title: page.title, host: page.host});
  renderAttached();
  composer.focus();
});
$("drop-carried").addEventListener("click", () => command("drop_carry"));
// A margin note dragged here from the page is kept in the chat, as its Keep
// in chat keeps it (design reviews, 2026-12-02): the drag carries only a pass
// Steed checks, never the answer.
const NOTE_TYPE = "application/x-steed-note";
const noteDragged = event => [...(event.dataTransfer?.types || [])].includes(NOTE_TYPE);
document.addEventListener("dragover", event => {
  if (!noteDragged(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
  document.body.classList.add("note-over");
});
document.addEventListener("dragleave", event => { if (!event.relatedTarget) document.body.classList.remove("note-over"); });
document.addEventListener("drop", event => {
  document.body.classList.remove("note-over");
  if (!noteDragged(event)) return;
  event.preventDefault();
  const pass = event.dataTransfer.getData(NOTE_TYPE);
  if (/^[0-9a-f]{24}$/.test(pass)) command("keep_note", {value: pass});
});
$("decline-page").addEventListener("click", () => {
  if (state?.current_page) declined.add(`${state.task_id} ${state.current_page.address}`);
  renderOffer();
});
// You came to the panel to type: the page you are on now (another tab, or a
// page that changed meanwhile) is the one offered.
document.documentElement.addEventListener("pointerenter", () => command("page_check"));
composer.addEventListener("focus", () => command("page_check"));
$("welcome-model").addEventListener("change", () => command("model", {value: $("welcome-model").value}));
for (const id of ["welcome-agent", "chat-agent"]) $(id).addEventListener("change", () => {
  if ($(id).value === "__add") {
    $(id).value = $(id).dataset.current || "";
    command("add_assistant");
  } else {
    if (id === "chat-agent") carryTo = $(id).value;
    command(id === "chat-agent" ? "switch_agent" : "agent", {value: $(id).value});
  }
});
// A click anywhere in the message box, not on its lists or Send, types in it.
document.querySelector(".composer-box").addEventListener("click", event => {
  if (event.target.closest("select, button, textarea") || composer.disabled) return;
  composer.focus();
  composer.setSelectionRange(composer.value.length, composer.value.length);
});
document.addEventListener("click", event => {
  const button = event.target.closest("button[data-action]");
  if (!button || button.disabled) return;
  if (button.dataset.action === "send") {
    if (stopping()) command("stop_reply");
    else send();
  } else if (button.dataset.action === "watch_page") {
    command("watch_page", {value: button.dataset.session || ""});
  } else if (button.dataset.action === "send_all") {
    command("send_all", {value: button.dataset.address || "", title: button.dataset.title || ""});
  } else {
    if (button.dataset.action === "new_chat") { setChatsOpen(false); focusComposer = true; carryTo = carryText = null; }
    command(button.dataset.action);
  }
});
// The relative times in the chat list stay current.
setInterval(() => { if (state) renderChats(state); }, 60000);
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.interface; bridge.ready(STEED_GENERATION); });
