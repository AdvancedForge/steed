# Agents in Steed

Steed works with any assistant: a model it runs itself (local or with your own
API key), Codex, Claude Code, any ACP agent, or any MCP client. Each gets the
same tools and asks you the same way. This page covers the agent sidebar, those
chats, and local MCP access. [Documentation index](README.md).

## Every assistant in one place

**Agent features, on or off.** Settings → Agents → **Agent features** is one
switch for all of them. Off, Steed is a plain browser: the Agents menu,
Tabs → Organize and compare tabs with agent, Ask agent ▸ (with its errands
and Watch this page) and Help me write in the page menu, New Tab's errands and its
☰ menu's Agents, "@" questions in the address bar (an "@…" there is an
ordinary search) and the agent sidebar (Ctrl+Shift+A) are hidden, also from
the command palette. Nothing is deleted. Watches and automations that use an
agent (a watch that judges what changed or acts on it, an automation with an
Ask, Chat, Skill or Decide step) pause with it. Turning it off in Settings asks
first: **Turn off agent features?** says in one line what goes away and how
many watches and automations pause, with **Keep them on** (or Escape) and
**Turn off**; when some would keep running without an agent (a watch that
only says a page changed, an automation that reads, notifies or saves), the
same question names them and offers **Also pause the N that don't use an
agent**. Turned off elsewhere (the command palette, steed:config), Steed says
how many and offers **Also pause these** or **Keep them running**. Turning agent features on again resumes what it
paused, never one you had paused yourself. Finer
choices stay where they were: New Tab's errands alone (Customize New Tab),
the menus' order (Layout).

The **Agents** menu (also ☰ → Agents) keeps the everyday items: the Agent
sidebar, Ask about this page, Watches, Automations, Agent activity, Pause all
agents, the tour (What can my assistant do?) and **Agent settings…**, which
opens Settings → Agents. Everything else is listed there (**More for your
agents**: Skills, Agent dashboards, Website chats, Add an assistant, App
connections and Agent files; and the permissions and connection setup cards;
Website chats opens a page of its own in Settings, with a card for each
chatbot's website and for the current tab, sharing instructions and the
chatbot relay, and **‹ Agents** back),
and the command palette still finds each item under *Agents › Agent settings*
(Agents in a tab, Agent permissions, Approvals, Enable local agent
access…), with its shortcut. Pointing at an item
says what it does.

**How much agents ask first** (Settings → Agents, and at the top of
**Agent permissions**) is one choice of four:

- **Always ask**: asks you before every site, tab, button and form (your
  capabilities' Always, saved approvals and app account access don't skip it).
- **Read public sites** (the default): reading public websites in an agent's
  own window, without your sign-ins, doesn't ask; your own tabs and signed-in
  profiles, pressing buttons, sending forms, signing in and downloads ask.
- **Read everything**: reading doesn't ask, your own open tabs and signed-in
  profiles included (an agent asking for your tabs gets them to read and fill
  in; you press buttons and send forms yourself); pressing buttons, sending
  forms, signing in and downloads ask.
- **YOLO**: nothing asks: agents may use your tabs, press buttons, send forms,
  sign in and download. Choosing it asks once, in plain words, what it means
  and that your site rules still apply, and offers to remove the starter list
  with it. The banner over a tab an agent uses, with **Take back tab**, stays, Pause all
  agents stops everything, and your saved passwords are never handed over
  (Steed types them in itself). It stays on after a restart; the status bar
  and the ☰ button say so.

A site can have its own rule, which goes before the mode: **Ask every time**
(asks even in YOLO), **Don't ask** (trusted: no popup even in Always ask),
**Never** (agents can't open, read or be handed it, in any mode) or **Follow
the mode**. Whatever an agent asks (a site, your tab, reading your page, a
proposal, signing in), its question waits in the agent sidebar by default,
off your page: Steed notifies you once ("Codex needs your approval", with the
question; with agent notifications off, a note in the corner of the window you
used last), and its chat says **Approval requested**, with **Review 1
approval** above it. So do a coding agent's own requests and questions
(Claude Code's or Codex's: run a command, change files, answer a question):
"Codex needs your input", and **Answer the agent** above its chat. The note
goes once the question is answered, wherever you answer it. The question
opens when you choose: click the notification (its chat comes up in the
sidebar), click **Review** (or **Answer the agent**) above the chat, or open
its chat; it opens once, in whichever window you open it. Asked while you are in that chat (the sidebar or the chats' tab), it
opens at once. Settings → Agents → **When an agent asks for approval** →
**Open beside your page at once** opens every question as soon as it is asked
instead. Either way it shows beside the page you are on, never modal and never
dimming your window. Opened by itself, it doesn't take the window or the
keyboard from what you are doing, so typing never goes into it and Enter never
answers it; click it to answer. Opened from its notification or **Review**, or
while you type in the agent's chat, it takes the keyboard at once. Closed
with Escape, it waits in **Approvals** (and behind **Review**), saying nothing
more. A starter list asks about banking, payments, health, email,
password and account sites (sites with *bank*, *paypal*, *health*, *login*,
*account*… in their name, the words history's topics and describe-it search
already leave out, and mail.google.com, outlook, proton.me, 1password.com and
the like) until you remove it. Manage the list in Agent permissions (add a
site, change or remove one, **Remove the starter list**), from the site icon
beside the address (**Agents on this site**), or in a popup: **Always on this
site** and **Never on this site** answer and set the rule. A popup's **Deny
everything from this chat** declines what that chat asks for now and from then
on, without popups, until you start a new chat: its agent's own web searches,
page fetches and commands included. Incognito tabs are never
handed to agents, in any mode. Turning agent features off, Pause all agents
and a capability set to Never stay the ways to keep agents out entirely.

Three places say what agents may do, and Settings → Agents lists them (a
search for "permissions" there finds them beside the website ones):
**Agent permissions** (`steed:access`) holds the
mode and the site list above and sets, for each thing agents can do, never,
ask you (the mode decides) or always; **Agents' own web search** there is on
by default: Codex and Claude Code search the web and read pages with their own
tools, outside Steed and without your sign-ins, and Claude Code's searches
follow the mode and site rules as reading public sites does; Off starts their
chats without those tools (Codex with `web_search = "disabled"`, Claude Code
with `--disallowedTools WebSearch WebFetch`), so lookups go through Steed); **Approvals** lists the
approvals you gave each chat or task while it ran, with its steps and
receipts, and takes them back; **Enable local agent access** lets agent
programs outside Steed (in an editor or terminal) connect for this run, still
under those permissions (while it is on, the same item reads **Turn off local
agent access**).

The agent sidebar's picker lists every assistant you have set up, grouped by
where it runs: **On this computer**, **With your API key**, **Coding agents**
(Codex and Claude Code when installed, ACP agents) and **Chatbot websites**.
The last entry, **Add an assistant…** (also in the Agents menu and on the
sidebar's start screen), opens one gallery for adding any of them. It notices
Ollama or LM Studio already running and Codex or Claude Code already
installed, so there is often nothing to type. **Not sure? Help me choose**
asks what you already have (a ChatGPT or Claude subscription, a free chat
account, an API key, nothing at all, or claude.ai or ChatGPT on the web) and
suggests one in plain words, with **Set it up**.

**What can it do?** (on Welcome's assistant step, and Agents → **What can my
assistant do?**) is a short page of the five things worth knowing: asking
about any page, handing it errands, how it asks you first and hands pages
over, watching pages, and seeing what it did. Steed's pages can be opened at a
place in them (`steed:welcome#tour`).

A **chatbot website** (ChatGPT, Claude, Gemini or any chat site) opens in the
sidebar's place, signed in as you, beside the agent chat. It reaches Steed's
tools only through what you hand it: **Share instructions…** or the reviewed
**Use as agent…** relay, or a pairing link if it supports connectors.

**Attaching tabs.** Type `@` in a message to list this window's open web tabs;
pick one (or up to five) and it goes with the message as its title, address
and text, sharing the room an 8 KiB message has (shown as chips you can remove
before sending). A long message leaves less room: a page with none left goes as
its title and address, and pages whose lines do not fit stay behind; your own
words are never cut. Only what you attach is shared.

**Long pages.** A page cut short to fit says so, to the agent and to you: its
chip reads **read the first 3%** (the characters on hover: round 14's design
review found "part sent: 7,012 of 214,503 characters" read as plumbing), with
**Send all** beside it, which sends a message of yours asking the agent to
read all of the page (Steed's page reader, up to 40,000 characters a part,
without asking again) and answer again; and the agent is told
to read on before answering when the question needs more of the page (a
comparison, something further down), what is further down (a page with
headings lists the sections after the part sent, each with where it starts
and its size, in up to 500 bytes of the room its text had: about 7,000 of its
characters still go) and how (`browser.read_tab` with an offset, or `find`
with a few words, and the page's address; a page you sent in the chat, or one showing
in a tab you handed to it, such as a page it opened there itself, is read by
its address without asking again). Every agent Steed runs, and outside ones through Steed's MCP
server, is told the same: answer about a page from the text it read, and
what the page doesn't cover (what a word means, how two things differ) from
general knowledge, saying plainly that part isn't from the page.
`browser.read_tab` (the page in front, with your OK; a tab you handed to the
chat with **Give tab control** is read without asking again, while pressing
buttons and sending forms there keep their own rule) gives at most 40,000
characters at a time (most articles in one read), says which part it is and
how long the page is, and reads on from an offset without asking again; the
chat shows a line for each page read, saying in words how far down the page it
has got: **Codex read the start of “Horse – Wikipedia” (a small part)**,
**Codex read more of “Horse – Wikipedia” (about half so far)**,
**Codex read the rest of “Horse gait”** (parts of one page read one after
another share a line: **Codex read “Horse gait” (the whole page)**). The task's records keep only how
much was read, never the words or the address. Pages an agent reads where you
don't see them, in its own window (Read public sites lets it without
asking), get a line too, from the moment it starts while its reply is under
way (**Codex is opening its own window…**, then **Codex is reading
hikeseeker.com in its own window…**; round 13 found the line came only
afterwards), and once read: **Codex read rei.com and gearjunkie.com in its
own windows** (reads with nothing said between them share it; pages it opened
in a profile of yours say **in a window with your sign-ins**, and a mix
**in its own windows, some with your sign-ins**), with
**See which pages**, which opens Approvals on the chat's **Steps**: each page
it opened, in order. While the page is still open the line also has **Show
the page** (**Go to its tab** once shown): the agent's page as a tab in your
window, in a group of its own in the agent's colour ("Codex's pages"), live
as it works and read-only to you, with a pill over its foot ("Codex's page ·
its own window, none of your sign-ins") and **Take over**, which hands you
the page (the agent waits, refused with `user_control_active`) until **Give
back to Codex**. It stays the agent's page in its own window: none of
your sign-ins, and nothing of it goes into your history, your saved tabs or
Recently closed; typing an address in its tab opens a tab of yours, and the
tab can't move to another window. Its tab closes when the agent closes the
page, its access ends or the chat ends (closing the tab yourself leaves the
agent its page), and a chat shows at most three at once, the oldest making
room. The agent looking at the page by screenshot (`page.capture`, or its
own `session.watch`) never brings that tab to the front: while the tab is
behind yours, the page draws in its own window, out of your sight, and it is
back in the tab when you go to it. Its request for your help there doesn't
bring the tab forward either: the page is yours in its tab (with the
request on its pill), and a notification says so; clicking it brings the tab. Pages it opens in your signed-in
profile (under a grant of that kind, not the tabs you handed over) show the
same way, among that profile's tabs only (another profile's window refuses
them): "Codex's page · your work profile, with your sign-ins", and when the
page's scripts are off, "· its scripts are off", with no **Take over** (watch
only; a page with scripts off isn't one you can use directly). **Settings → Agents → New chats → The
agent's pages** chooses **Offer them in the chat** (the default: nothing
joins your tabs unless you ask, as in Chrome and Firefox, where work done
out of sight adds no tabs), **Show them as tabs as it works** (each page in
its own window joins the group behind the tab you are on) or **Don't offer them**;
**Its pages at once** chooses one, three or five (config `agent_pages_most`,
any number from 1 to 10 in steed:config). Agents are told those windows are
out of sight, so when you ask for tabs they say they read the pages there.

What an agent writes on its way to an answer, before another of its tool
calls ("I've opened the article and I'm reading it now"), shows as a quiet
line in italics, not as a reply; its answer, after its last tool call, is the
reply. Steed's guide asks agents to write only for you (no tool names, plans
or notes to themselves). Claude Code's notes are told apart this way. Codex
says itself which of its text is a note on its way ("commentary") and which
is the answer; where it doesn't (older models), its notes are told apart as
Claude Code's are. An ACP agent's text that another of its tool calls
follows is a note in the same way, and so is text a model Steed runs itself
sends with its tool calls. Every assistant's notes are told apart.

**The page you are on.** Above the message box, a dashed chip offers the web
page you are on in this window (the one you came from, with the chats in a
tab): **+ Attach this page: …** (not attached until you click it). It follows
you at once: switch tabs, or follow a link, and it names the page you are on
now. Click it
and the page goes with your message like an `@` tab, shown as **Attached: …**
with its × to take it off, so a question about "the site I have open" needs
no address; × on the offer leaves it out of this chat. A message that asks
about "this page" (or this tab, article, site, listing…) while the page is
offered takes it along as that click would: your words say which page, so the
agent gets it without asking to read your tab (round 11: "Summarise this
page" went without it, then "Let Claude Code read this page?" asked). A chat that has had a page is not offered it again, until you are
on another page. **Settings → Agents → New chats → The page you're on** chooses: **Offer
to add it** (the default), **Add it to my message** (a chip already there,
which you can remove), or **Don't offer it** (`agent_page_offer` in
`~/.custom_browser/config.json`: `offer`, `attach` or `off`). Steed's own
pages are never offered, nor anything in incognito.

**Three things to ask.** A new chat offers three suggestions drawn from the
page you're on, under "About <the page's title>": an article's **Summarise
this page**, **What's the main point?**, **Explain it simply**; a shop's
**Find the price**, **Summarise the reviews**, **Is this a good deal?**; a
search's **Which result is best?**; a video's, a PDF's or a code project's
own; with no web page, **Summarise my open tabs** and the like. Clicking one
asks it, with the page attached (round 14's design review: the empty chat was
a wall of tips on how to ask, not what). One quiet line under them says the
other ways in: type `@` to add a tab (in the message box, or in the address
bar to ask about the page you're on), or select words on a page and
right-click for **Ask agent ▸**. Under it, **What else agents do for you**
(folded to one line, and in the empty sidebar too) says in a few words what
the other places are for: **Watches** (Steed checks a page and tells you when
it changes), **Automations** (a skill or question on a schedule, or when
something happens), **Agent activity** (what your agents did and used, day by
day) and New Tab's **Errands** (one-click starts: watch a price, sum up your
tabs, fill a form). The Agents menu's tooltips use the same words
(`AGENT_PLACES` in `browser/menus/menu_layout.py`). The lists go once the chat has a
message.
The question, a line on where your other chat went (when one keeps going),
and the list sit in one left-aligned column above the message box, so a
longer question never runs into the list.

**Skills.** Things you ask your assistant often, kept to run in one go:
**Agents → Skills** lists them (each is also in the command palette), and
typing `/` at the start of a message in the agent chat lists them to pick.
A skill is a name, what to ask, and what it looks at (the page you are on, or
nothing), so "Summarize this page" sends the ask with this page's title,
address and text (form fields are never included). A skill can also carry
saved steps (as routines do, or taken from one) that Steed replays itself,
with no model, before asking; what they read goes along, and if one breaks the
assistant is told where. **Manage skills…** adds, edits and removes them;
**Write it for me** turns a one-line description into the ask with your
assistant. Steed starts you with a few (Summarize this page, Explain simply,
Draft a reply, Compare options), all editable. Kept in `skills.json`; not in
incognito.

## Cloud agents and chatbots with connectors

**Add an assistant → Cloud agents and chatbots with connectors** makes a
private pairing link that lets claude.ai, ChatGPT or a cloud agent use Steed's
tools. Paste it where the assistant adds connectors (claude.ai: Settings →
Connectors → Add custom connector; ChatGPT: Settings → Apps & Connectors →
Create, in developer mode, with no authentication), or give it to a cloud
agent as a remote MCP server. Which plans allow custom connectors is up to
each company.

How it works: Steed starts the bridge end of its MCP server on a local port
(`agent_mcp.py --transport bridge`) and a tunnel that connects out and gives a
public https address: **Tailscale Funnel** (Funnel must be on for this
computer), a **Cloudflare quick tunnel** (needs `cloudflared`), or **an
address you set up yourself** that forwards to the port Steed shows. Nothing
listens on your network. Connector settings cannot add headers, so the link
carries a long random secret in its path; anyone with the link can ask, so
keep it to yourself.

Everything that comes through the link is treated as a cloud agent: Steed asks
you about every request it makes (permissions, sign-in, reading, tab
control), whatever your access settings, saved approvals or auto-approval say,
and the task's journal says it came from a cloud agent. Pause all agents holds
it like any other. The link ends after eight hours, when you press **Stop
link**, when agent access is turned off, or when Steed closes; while one is
open the sidebar says so.

## Any model, nothing else to install

Open the agent sidebar, then **Add an assistant** under Start a chat (or
**Add an assistant…** in the agent list by the message box). Pick a service, then a model, and add it:

- **On this computer**: Ollama (`http://localhost:11434/v1`), LM Studio or a
  llama.cpp server. No key needed. **Find models** lists what you have pulled.
- **A hosted service** with your own API key: OpenAI, Anthropic, Google Gemini,
  OpenRouter, or any other OpenAI-compatible address (it must use https).

The key goes to the desktop keyring (install `requirements/apps.txt`), never to
`config.json`. Settings keep only where to find it: `keyring`, `none`, or
`env:NAME` for a key in an environment variable. A model you add becomes the
agent for new chats until you pick another.

Steed runs the conversation itself and gives the model its own MCP tools,
bound to the chat's task, so the model asks for permissions, gets approvals
and leaves receipts exactly like any other agent. It gets no files, terminal or
network of its own. **Browsing tools** (the default) offers the tools for
reading and acting on pages, permissions, watches, routines, settings, sign-in
and customization; **All of Steed's tools** adds files, apps, workers and
panels for larger models. Tick **It can look at screenshots** for models that
take images. A turn stops after 40 steps; older tool results are shortened as
a chat grows.

## Staying in charge

These hold for every agent and model, whatever its permissions, and even with
unsafe auto-approval on:

- **Pause all agents** (Agents menu, `Ctrl+Alt+P`, or **Pause all agents** in
  the sidebar) holds every agent at once. While paused, agents can only read
  their conversation and check their task; anything else returns
  `agents_paused` and does nothing. Routines that come due wait and run after
  you resume. The menu button shows **⏸ Agents paused**, and each active task's
  journal records the pause.
- **Passwords and payment cards are yours alone.** Card fields
  (`autocomplete="cc-…"`, or named or labelled like a card number or security
  code) are treated like passwords: agents see them as `sensitive_field` with
  no actions, cannot type into them (screenshot typing included), cannot
  submit a form that has one, and cannot press a button, by any means, while
  a filled one shares its form (or, outside forms, the page). A site that
  charges a saved card with a single button is not caught by this, so keep
  submit permission for sites you trust.
- **Always means public sites.** An "Always" access setting approves
  requests for public websites and files in Downloads only; your network,
  this computer and other files always ask.
- **Page text aimed at agents is pointed out.** When a page contains text that
  seems to instruct an AI ("ignore your previous instructions…", "note to AI
  agents…"), `page.inspect` adds `suspected_agent_instructions` to its
  limitations and quotes it in its guidance as page content, not the user. The
  journal records it. It is a reminder, not a filter: the text is still there.
- **A routine that meets a sign-in page hands it to you.** Steed notifies you
  (click to open the page) and gives the agent a note in place of the login
  page; sign in and the next run reads it. Watches already did this.

## Tools websites offer (WebMCP)

Chrome is adding WebMCP: a site registers named actions for agents with
`document.modelContext.registerTool({name, description, inputSchema,
annotations, execute})` (search, add to cart, book a table) so an agent can use
them instead of clicking through the page. Qt WebEngine does not have it yet,
so Steed defines `document.modelContext` (and the older
`navigator.modelContext`, with `provideContext`) in every page's own world,
including agents' private live pages. Sites that look for it register their
tools as they would in Chrome.

Any agent reaches them through two tools: `steed_page_tools` lists what a live
page offers (name, description, input schema, and whether the site marked it
read-only or consequential), and `steed_page_call_tool` runs one with
arguments. A tool the site marked read-only (`readOnlyHint`) needs read access
to that page; any other needs the task's submit permission on it, as pressing
a button would. The site's own code runs the tool, as when you use the site;
its result is the site's content, returned marked untrusted, with a warning
when it seems to give instructions to agents. The journal records the tool's
name and site, never its arguments or result. Restricted (scriptless) pages
offer no tools.

## Replaying what an agent did

**Agents → Approvals…** lists your chats and tasks by what they were about
(a chat's title, from its first message, as the chat list shows it), the agent
and when they started ("How long do horses live? · Claude Code · 1 Dec 23:24"),
with their state in plain words (Open, Done, Stopped when Steed closed…) and
what access they have. A chat holding several grants has a row for each, in
plain words with its time left ("May read wikipedia.org in its own window ·
9 min left", "May use your tabs on rei.com · 9 min left", "Asks to fill in
forms on rei.com…"), each with its own details and **Revoke access**; a
request waiting for you comes first. Revoking the last of a task's grants
here still cancels the task.

Each chat also has one compact view of its access, **What it may do…**, in
the chat's ⋯ menu and on the banner over a tab an agent uses: each grant in
one line ("Codex may read wikipedia.org in its own window"), its time left,
the pages it keeps open and the memory their processes use (measured, "about
27 MB"; your own tabs aren't counted), and **Revoke** on each. Revoking there
ends that grant and its pages only, and the chat goes on even with none left
(it can ask again). The sidebar's status lists the same lines.
Below, **Permissions**, **Activity** and **Steps** are always there; the other
sections (Notes and drafts, Files, App connections, Suggested layouts, Panels,
Page suggestions, Programs, Downloads, Receipts, Saved approvals, Follow-up)
show only once the selected task has something in them or may use them, and
**Check Receipts** or **Task files** in the sidebar opens on that section even
while it is empty.

**Agents → Approvals… → Steps** lists every step of the selected task
in plain words and with the site each was on: opened its own window, went to
https://www.rei.com, read the page on www.rei.com, started using your tab on
duckduckgo.com, typed into a field, clicked, sent a form, was refused, signed
in with your saved login. The journal never holds page text,
so the steps say what kind of thing happened, not what the page said. Times in
Steps and Activity are on this computer's clock, as in the chat and Watches
(the journal itself keeps UTC).

Turn on **Keep a picture of each agent step** (Settings → Agents) and Steed
also keeps a picture of the page just after each action, navigation and newly
opened page; choose a step to see it. Pictures are taken only of pages on
screen (a tab you lent the agent, or its page you chose to show); Steed
never renders a hidden page to photograph it, so background work has steps but
no pictures. They are saved as small JPEGs in `task_replays/<task>` under
Steed's settings (readable only by you), at most 300 per task, until you press
**Delete pictures**. Agents cannot change this setting.

## Local agent access (MCP)

### Daily browser access and permission diagnostics

Restart Steed and start a new agent conversation after updating the tool catalogue.
This applies to native Codex and other MCP clients. Steed now exposes 85 tools.

Ordinary DNS names no longer need an extra flag just to request access. Omitting
`allow_private_network` with named origins includes that permission in the review;
the popup still explains that DNS can resolve to private addresses. Explicit
`false` remains enforced, and private literal IP addresses still need explicit
`true`. A public name that resolves to this computer or your network is refused
on an agent's page (`private_address_out_of_scope`), unless the grant lists that
address itself or you list the name in `steed:config` (`agent_local_names`);
`agent_address_check` turns the check off. See
[task services](task-services.md#grant-enforcement-and-persistence). Origins remain exact, without paths, credentials or wildcards. Connector
HTTP/DNS protections are unchanged.

Grant errors report stable codes, maintained explanations and a field when known,
such as `invalid_scope` / `origins` or `invalid_app_scope` /
`connector_permissions`. They never echo arbitrary exceptions, submitted secrets
or storage paths. Exact repeated requests return the existing pending/approved
grant. A chat holds several grants at once, each as narrow as what was asked
and each with its own sites, kind, actions, limits, expiry and revocation
(`browser/agents/access/chat_grants.py`). There are three kinds: **your tabs** (the tabs
you hand over, one grant for them all), **your profile** (pages the agent
opens itself in your signed-in profile) and **private** (its own window,
and the chat's files, apps and code). A request the chat's grants already
allow returns that grant and asks nobody. A request of the same kind for the
exact same sites (and network reach) widens that grant: the popup says "It
adds to what it already may do there", and once approved its pages keep going
under the wider scope with fresh time and budgets (the old record ends as
`widened`). Anything else (other sites, another kind) is a grant of its own
beside the others; nothing replaces a grant or closes its pages any more. A
chat holds at most six grants besides your tabs (each keeps its own pages
open, and pages use memory): a seventh is refused with `grant_limit`, in
plain words, until the person revokes one. A page works under the grant it
was opened with (`session.open` takes a `grant_id`, else the chat's latest
for that profile; with a `url` it goes there at once, under the narrowest
grant that may, and answers as `session.navigate` does, so grant, open and
go take two calls; with `then` too, as `session.navigate` takes it, the
answer also carries the page's first look) and goes only to that grant's sites; an action that names
no page (notes, files, apps) uses the narrowest grant that allows it. Approvals
→ Steps says which: "Opened its own window, under its access to
wikipedia.org", "Used its access to save notes and drafts". A different
pending request must finish before another can be queued. The task database
is at schema 22 (each grant records its kind and the grant it widens).
Migrations only go forward, and Steed first copies an older database aside,
beside it (`tasks.sqlite.schema21.bak`, private to you, kept as it was before
any change); if it can't make the copy it changes nothing and says so. A
database saved by a newer Steed is left alone: agents stay off, and opening
the agent sidebar or local agent access says so in plain words ("Your agent
history was saved by a newer Steed…").

For an isolated, interactive website, a minimal screenshot-control request is:

```json
{
  "scope": {
    "profile": "private",
    "origins": ["https://example.com"],
    "actions": ["computer"]
  }
}
```

Send this to `steed_grant_request`. The call waits up to 50 seconds for the
person's decision and returns it; if they haven't decided yet, it says so and
the agent keeps checking `steed_grant_list` instead of ending its turn. `computer`
includes its required `read`, `visual`, `live`, `navigate`, `inspect` and `attach`
permissions in the same visible review. Open `steed_session_open` with
`profile="private"`, navigate and wait for readiness, then use
`steed_page_capture` (it draws the page out of your sight; no
`steed_session_watch` needed). A live grant makes omitted session mode default to `live`;
explicit `mode="restricted"` retains script-disabled retrieval. Without `live`,
the default remains restricted. New private sessions use separate off-the-record
storage, with normal website JavaScript/background traffic in live mode. They do
not access the user's incognito tabs. In Watch, Take control pauses the agent and
allows direct interaction with a private live page; Return control resumes it.

Every permission an agent asks for looks the same: the question is the
popup's title ("Let Codex read this page?", "Let Claude Code use this tab?",
"Let Claude Code open example.com to read it?", or for a site request that also
fills in or sends forms the most it allows: "Let Claude Code send forms on
example.com?"), then what it is about, one
plain sentence on what the agent may do, **Show details** for the exact terms
(profile, sites, each action, limits and, for a site request, **Allow once**,
**Allow every time** or **Allow every time on this profile**), and **Allow**
then **Deny**. Enter denies. A request with no plain sentence (files, apps,
code) opens with its details shown.

To read the page the person has open ("what is this about?"), call
`steed_browser_read_tab` with a stable `request_id`. One popup names the page and
says the agent gets its text once and can't click, type, navigate or see other
tabs; **Read and browse pages** in Agent permissions decides (Never refuses,
Always answers at once for public websites, Ask shows the popup). The call waits
for the answer and returns the title, address and text, or check
`steed_browser_read_tab_status`. No grant or tab control is created.
Looking for one thing on a long page, the agent passes `find` with a few
words or a phrase and gets only the places that mention them (the phrase where
it appears, else the lines with the most of its words, rare words counting
most), each as `[at N, its section] …text…`: N is the offset to read on from.
A part that stops before the page's end lists `sections_after`: each heading
after it with where it starts and its size, so `offset` and `limit` read just
that section. Round 13's "how long do horses sleep?" read on 40,760
characters of Horse; `find="sleep"` gives about 1,000. A tab
that went to sleep before you allowed it is woken to be read; if it still
gives no text within eight seconds, the state is `unavailable` with a note
saying so, never an endless wait. Skills that use the page read it the same
way.

To act in the user's current tab, call `steed_browser_request_control` with a
stable `request_id` and `selection="current_tab"` (the website tab in front;
with a Steed page such as Memory in front, the website tab used last) or
`profile_tabs` (every website tab of the profile, frozen and unloaded ones
too, which wake when taken over; at most 50, the most recently used). One
popup, "Let Codex use this tab?", names the tabs (several: each with a tick to
untick the ones the person keeps), says in
one plain sentence what the agent may do and offers the same **Buttons and forms**
choice as Give tab control (details on request). Poll
`steed_browser_control_status`; once approved, its answer (and
`steed_browser_request_control`'s, when approved at once) lists the tabs as
`steed_browser_tabs` does, with each one's `session_id` to work in and Steed's
first look at it (asked right after approval, it waits for that look, at most
2 s; round 13:
agents spent a whole request asking `steed_browser_tabs` after every
approval, 14k and 16k tokens, and Steed's own chats no longer check
`steed_browser_context` first, another 14k). The selected profile/sites are pinned;
changed previews become `stale`. **Take back tab** returns tabs immediately. Status becomes
`returned` after all selected tabs are returned, and repeating an old request ID
never retakes them. The sidebar's **Give tab control…** remains available.
Tabs the person already handed to the task count as given. The agent's next
message from the sidebar starts with a line saying so ("[Steed: the person
handed you control of this tab…]", with each tab's title and address and
whether it may press buttons, and for the first three Steed's own first look
at the page, as `page.inspect`'s summary says it: how much text in how many
sections, links, buttons and fields, and each form with the button that
sends it; `steed_browser_tabs` gives each tab's `summary` too, so the agent
may skip its first look; Steed's look costs its grant nothing, and once the
page changes there is no summary until the next look), and with another when
they are taken back, so
it works in those tabs instead of opening its own window. While it holds
them it can still read other sites in its own window, or other
sites in your profile: each is a grant of its own beside the tabs' (round
12/13 had one per chat, so a private read beside held tabs meant giving them
back, in a popup saying "Codex stops using your tab"; that popup is gone).
Each asks or not as anywhere else, and **Take back tab**, the tab's expiry or
revoking the tab's grant end only the tabs' part.
`steed_browser_context` reports them as `controlled_tabs`, and a control request for them is approved at
once with the existing grant, without a second popup. A popup already open when
they were handed over still applies its own **Buttons and forms** choice. A chat
started in one profile's window is never offered another profile's tabs: with
another profile's window in front, the request is refused (`other_profile`) and
the agent asks the person to switch to a window of the chat's profile.

When DOM actions are missing, inspection includes guidance distinguishing a
restricted page from custom/canvas controls. `steed_page_capture` returns an image
and `capture_id`; `steed_page_click` takes that ID plus `x`/`y` pixels measured
from the returned image's top-left corner. `steed_page_type` enters literal text
into the focused website control; `steed_page_key` supports a maintained key enum
including Enter, Tab, Escape, arrows, PageUp/Down and SelectAll. Each image ID is
usable once, expires after 60 seconds and is checked against navigation, scrolling
and viewport geometry. Capture again after each action. These controls operate
inside the website, including visible embedded content, and can submit data or
change accounts. They do not target desktop applications or browser chrome.
Native input uses the [Chromium Input protocol](https://chromedevtools.github.io/devtools-protocol/tot/Input/)
through Steed's existing private frontend; no debug listener or caller scripts are
exposed. A dispatched action is not proof of website success. Inspect its result;
timeouts may leave an uncertain outcome and must never trigger automatic replay.

### Unsafe automatic agent approval (YOLO mode)

YOLO is the fourth mode of **How much agents ask first** (Settings → Agents, or
Agent permissions; the command palette's Approve All Agent Requests turns
it on too), after a plain-words confirmation whose highlighted button, the one
Enter presses, is Cancel; cancelled, the menu goes back to the mode that is
set. It affects every connected agent
and profile and stays chosen after a restart. The status bar, the ☰ button and
the sidebar mark it. Agents cannot enable it through MCP. Choosing another mode
turns it off without another confirmation. Sites set to Ask every time still
ask (the popup queue leaves them for you), as do cloud agents' requests.

While enabled, Steed automatically resolves permission grants, tab takeover,
generated-worker execution, connector recipe installation, account payload
reviews and panel/layout/start-page proposals. Account writes and sends can occur
without payload review. This can be unsafe, especially with untrusted agents or
website instructions. **Take back tab** ends the current handoff, but a new request can
be auto-approved while YOLO remains enabled; turn it off or cancel the task to
prevent that. Existing grants remain explicit and revocable in Approvals.

YOLO changes approval, not supported operations or validation. Account sign-in,
enabled library folders, exact destinations, ownership, sandbox/resource limits
and no-replay rules still apply. Website device permissions keep their separate
profile rules; external agents keep their own host permissions and tools. It never silently selects archived private task
data: an unspecified recovery source picker is declined, so choose historical
material with normal review before enabling the mode. Native file pickers/new
windows remain limited on task-owned pages; external agents retain their own tools
for work outside Steed. The read-only HTML data bridge stays deferred.

The optional `agent_mcp.py` adapter exposes the existing task operations over
stdio or loopback Streamable HTTP using the
[official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).
It connects to the running Steed process; Qt pages and profiles stay in that
process. Local access is off when the browser starts.

1. Install the optional dependencies from the repository root:

   ```bash
   .venv/bin/python -m pip install -r requirements/mcp.txt
   ```

2. Start Steed and select **Agents → Enable local agent access**. This enables
   local connections for the current browser run; it grants no site access.
   It is what publishes `agent-access.json`, the run's shared token: chats in
   Steed's sidebar don't turn it on. Each of them gets a credential of its own,
   handed only to the adapter Steed starts for it; it opens one connection,
   bound to that chat and its grants, within 60 seconds, and ends with the chat.
   So a chat's agent, whose own shell can read your files, finds no token to
   connect outside its chat with unless you turned local agent access on.
3. Configure your MCP client to launch the adapter. **Agent setup → Copy
   settings** gives the exact `mcpServers` entry; with the default data folder
   it is:

   ```json
   {
     "mcpServers": {
       "steed": {
         "command": "/home/you/.custom_browser/steed-mcp",
         "args": ["--discovery", "/home/you/.custom_browser/agent-access.json"]
       }
     }
   }
   ```

   `steed-mcp` is a small launcher Steed rewrites at every start with where
   its Python and `agent_mcp.py` are now, so these settings keep working if you
   move Steed's folder or rebuild its environment.

   The adapter normally reads `~/.custom_browser/agent-access.json`. A custom
   browser data directory can be selected with `--discovery /path/agent-access.json`.
   The browser must already be running and opted in. No terminal is needed for
   the GUI; the MCP client manages the adapter process.
4. Have the client call `steed_task_start` with an objective, then
   `steed_task_capabilities` and `steed_browser_context`. Context reports the
   active browser window's profile, or the last-used window when another app has
   focus. Use its `profile_selector` (for example `existing:work`) to request
   shared access through `steed_grant_request`; otherwise use `private`.
   A scope example is:

   ```json
   {
     "scope": {
       "origins": ["https://example.org"],
       "actions": ["navigate", "inspect", "read"],
       "profile": "existing:work",
       "allow_private_network": true,
       "duration_seconds": 600
     }
   }
   ```

   Hostname network permission is included in the review when its flag is omitted;
   explicit false remains enforced because Qt cannot pin DNS routes. The named
   profile must exist. Use private for a new isolated session.
5. Open the request from its notification (or **Review** above the chat in
   the agent sidebar; with Settings → Agents → **When an agent asks for
   approval** → **Open beside your page at once**, it opens by itself), read
   the nonmodal approval and choose **Allow** or **Deny**. The client
   polls `steed_grant_list` for the decision, then opens a session with the exact
   approved profile. You can keep browsing on that same profile.
6. Revoke/cancel through **Agents → Approvals**, or turn local agent access
   off to cancel outside agents' tasks (the chats in Steed's sidebar keep
   going: they never used it). Revoking one of a chat's grants ends that
   one and its pages only; revoking the last cancels the task. Closing the adapter cancels its unfinished
   task. Use `steed_task_finish` after completing a workflow.
   The same connection can then start another task; it receives a new identity
   and must request fresh permissions. An active task cannot be replaced.

### External-agent conversation sidebar

**Agents → Agent connection setup…**, also available from the sidebar's
**Connect another agent** button (or **Settings → Agents → Connection
setup**), opens a nonmodal setup screen. It enables local
access only when you click **Enable local agent access** (while access is on,
the same button reads **Turn off local agent access**), then offers **Copy
connection settings** and **Copy starter prompt**. The settings use the running
Python interpreter, repository and browser data directory, including paths with
spaces. Add the Steed server entry to your client's existing configuration;
clients without `mcpServers` JSON can use the displayed command and arguments.
Opening the screen or copying settings creates no task, launches no agent and
grants no page/app access. The screen never reads or copies gateway tokens. If
the optional MCP SDK is absent, it shows a one-time installation command; it
does not run the installer. The enable state follows the existing Agents-menu
switch and resets on browser restart. Seven setup regressions plus existing
agent/sidebar checks passed together (53 tests in 13.277 seconds); the final
setup screen was visually inspected and ordinary startup/render/shutdown passed.

Steed uses external agents first. Codex chats run in a dedicated external Codex
CLI process; Steed sends turns through its App Server interface. Other clients
can still use the task mailbox directly. Steed does not store model credentials.

#### Sidebar setup and everyday use

The Agents page has two parts: your chats and the open conversation. In a tab
(or a wide sidebar) the chats sit in a column on the left, like other chat
apps; in a narrow sidebar they fold behind **Chats** at the top (and fold away
again once a chat opens, whether you picked it or Steed opened it for you, as
Extract this does; Escape or a click elsewhere closes it too). The list shows
your five most recent chats, newest first, each with what it was about (the
question its first message asked, shortened, not the page sent with it nor a
dash it starts with; or its saved title), the agent and when it was last used;
the rest are behind **N more**. A green dot marks a chat that is still
connected, said in words beside it: **open** (waiting for your next message,
using nothing until you send one) or **working** (its agent is replying now). A chat nothing was said in is listed as **New chat** while it is
open, and leaves the list once it closes. A chat that was continued is listed once, as the
chat that carries it on. **+ New chat** starts a new chat with the agent for
new chats and opens it; your other chats keep going in the list (the new
chat says so). Steed runs two chats at once; a chat nothing was sent in yet
does not count (one with a message waiting to go once it connects, such as a
routine's, does): **+ New chat** with the same agent and model is that chat,
and a chat with another agent closes it to make room, taking along anything
you had typed in it (one with nothing typed in it closes first, and one you
are typing in, in another window, stays open). With two chats in use, the
one waiting for you that was used longest ago pauses, without a question, when
its conversation was saved: as an unused chat's agent does after a while, it
stops and the chat stays (marked "paused" in the chat list, not "closed"), and
your next message there starts it again where it left off; the new chat says
so ("Paused “Plan a trip” to start this one; it picks up where it left off
when you go back to it."; round 13 found "rests" unclear). Round 12's
question came over Summarise my tabs' own dialog (a dialog over a dialog) and
a chat had to close. Only when no chat waiting could carry on like that (none
saved, or one holds a tab you handed it) does Steed ask, in one short
question and never over another dialog (Summarise my tabs and Compare step
out of sight while the chat starts, and come back saying why when none could),
which chat waiting for you to close, by name
(**Close “Plan a trip”**, the one used longest ago, is the default: Enter), or
**Cancel** (Escape) to start nothing. The closed chat stays in the list, and
**Continue this chat** picks it up later when its conversation was saved. A
chat that is replying, asking you something or typed in another window is
never offered; when both are busy, Steed says to wait or stop one (**Stop
chat**).

Under the message box is the open chat's agent. Choose another there to start
a new chat with it (it also becomes the agent for new chats). Once something
was said in the chat, Steed asks first (**Switch to Codex?**):
**Continue this conversation with Codex** (the default, Enter) carries the
conversation over: what was said (your words and the replies, pages named
rather than repeated, the latest 4 KB) goes with your first message in the new
chat, shown by the message box as **Earlier conversation with Claude Code**
(× leaves it out) and in your message as a chip; when your last question
there has no answer yet (its agent went quiet, or you switch before it
replies), it goes in the new chat's message box instead, with the pages sent
with it attached again (still open in a tab), ready to send with Enter, and
the question says so ("Continuing puts your question Codex hasn't answered in
its message box, to send again"); **Start fresh** starts the
new chat with nothing carried; **Cancel** (Escape) keeps the chat as it was.
While Steed asks, the box shows the agent you picked and the model its new
chat would start with (not yet to change), never the old agent's model.
Your unsent draft comes along, even what you type while it starts (the
keyboard goes to the new chat's message box, and choosing a model there hands
it back too, so typing straight away isn't lost in the list; a message sent
while the chat still connects shows as sending and goes once it is; so does a
question from Ask agent, "@" in the address bar or a routine that starts a new
chat, rather than waiting in the message box under "Connecting to Codex…" as
if nothing had happened, round 13), and the
chat you leave keeps going, or closes if nothing was sent in it (or if Steed
already runs as many chats as it can: the question says it closes to make
room, and one still replying stops and closes, rather than Steed asking you
to close another chat). The message box keeps its
shape while the new chat starts (its model shows, to change once it is
ready), and a click anywhere in the box types in it. Beside it is the chat's model (for Codex, Claude Code and ACP
agents that list theirs; the agent's own default reads as what it runs, such
as **GPT-6.1 Terra (default)**, or **Default** beside the agent's name when it
doesn't say (Claude Code's default, which read "Claude Code'…"; its whole name
shows when pointed at), and the agent, the model and Send keep to one
row, a model name too long for it shortened, whole when pointed at): choose another and the chat's next replies use it,
in the same conversation, and once the agent has taken it the chat carries on
with it after Steed closes (one it refuses is never kept: the last one it
took is); new chats keep the model chosen for them. Claude Code changes it at once (a model
it doesn't know leaves the chat as it was, with a note), Codex from your next
message (its own default only when Steed knows which that is), and an ACP
agent through `session/set_model`. The model the agent reports running shows
in the chat's status card.

With nothing open, the page offers **Start** with the agent to use (Codex,
Claude Code or an ACP agent you added), **Continue a Claude Code session** and
**Connect another agent**. The agent you choose there is the agent for new
chats in every window, and stays chosen when Steed starts again (config
`new_chat_agent`); each agent keeps the model you chose for it. A question
that names another agent ("@codex …") starts a chat with that one and leaves
your choice as it was. The sidebar is for the conversation (round 14's design
reviews found its "Settings and tools" read like a debug console): the open
chat's ⋯ holds Give tab control…, **Approvals and steps**, **Task files**,
**Receipts**, **Open chats in a tab** (or **Show in the sidebar**), **Clear
chat**, **Stop chat** and **Settings…**, which opens **Settings → Agents →
New chats**: the agent and model new chats start with, Claude Code's tools,
Codex's extras, the page you're on and when unused agents stop. Formerly the
sidebar also held connection setup, the file library,
sidebar/tab presentation, the open chat's permissions, files and receipts,
detailed counts and **Clear chat**. Opening it creates no task or permission.
Pending approvals and unanswered agent questions stay visible above the chat.
Private browsing hides these controls and clears regular-profile text and
drafts: the panel says chats are off there and offers no agent, model or other
way to start one. Hiding the sidebar keeps chats running; stopping one is explicit.

**Unused agents stop to free memory.** An agent's runtime (Claude Code or
Codex, with its Steed tools) holds memory while its chat is open, used or not
(round 11: 526 MB with no chat in view). A chat left unused for 10 minutes
(nothing under way, queued, asked or typed, no tab handed over) has its agent
stopped; the chat stays, its card says **Codex stopped to free memory**, "It
wasn't used for a while. Your next message starts it again, where it left
off.", and its message box stays. What you send there starts the agent again,
carrying on its saved conversation (as **Continue this chat** does: the new
chat shows the earlier messages above), and goes once it is connected, shown
as sending meanwhile; a chat nothing was said in starts afresh with the same
agent. A chat whose conversation isn't saved (Settings → Agents turned that
off) keeps its agent. **Settings → Agents → New chats → Stop unused agents** chooses
after 5, 10 (the default), 30 or 60 minutes, or **Never**
(`agent_rest_minutes` in config.json takes any number of minutes, shown as
"(yours)"). Approvals says **Stopped while unused, to free memory**.

**Keep one chat ready** (Settings → Agents → New chats, off by default;
`agent_keep_ready`): a new chat's agent takes 1-3 seconds to connect. With
this on, after a reply finishes Steed starts one chat out of sight, with the
agent and model for new chats, when there is room: fewer than two chats
going, and 2 GB of memory free besides it. The next new chat (Ask agent on
another page, New chat) is that one, already connected, and from then on it
is listed in that window's profile like any chat; until then no list shows it
and nothing is sent in it. One is kept ready at a time. Unused, it stops after
the time **Stop unused agents** says and leaves nothing listed; the next
reply starts another. It holds an idle agent's memory (about 500 MB): the
setting says so, and what the one ready now holds ("One chat is ready,
holding 512 MB of memory.").
The sidebar's own page (an engine process of its own) is freed too a minute
after you hide it, as the command palette's is; shown again it loads at once,
with the chat and your draft as they were (chats keep running meanwhile).
Memory settings that keep the palette loaded (**Preload and keep**) keep it
loaded too.

**Chats and profiles.** A chat belongs to the profile of the window it
started in (recorded with it; a continued chat keeps it). Only that profile's
windows list it, open it or carry it on; a window switched to another
profile shows that profile's chats instead, and a notification about a chat
opens it in one of its profile's windows. What it can reach follows: it reads
a tab (`browser.read_tab`) only in its own profile's window (in front of
another profile's window it is told to ask you to switch), and
`browser.context` reports its own profile, so the access it asks for names
that profile. Outside agents' tasks (MCP clients) belong to no profile and
show in every window. The two-chat limit counts every profile's chats.

Your messages appear in a bubble on the right; the agent's replies are text
with its name above. Replies are drawn as Markdown: paragraphs, headings,
lists, tables, `code` and code blocks, bold and italic. A table keeps its
words whole: one wider than the panel scrolls sideways in its box (drag the
panel's edge to widen it; Layout keeps a width for it). A numbered list keeps
counting across blank lines and what is indented under an item, and one that
resumes after a paragraph starts at its own number. They are built from
plain text nodes, never parsed as HTML, so markup in a reply shows as text. A
link to a web address (a source the agent cites, or a bare address) shows the
address when pointed at and opens in a new tab beside the one you are on; any
other kind of link is shown, not followed. **Copy** under a reply (or **Copy reply** when
you right-click it) puts it on the clipboard twice over: as the agent wrote it
(Markdown, for plain-text places) and as shown, so a table pastes as a table
into a document or spreadsheet. Beside it (round 14, design: Copy was the
only action), the latest reply has **Retry**, which sends a message of yours
asking for a fresh answer (nothing is replayed behind your back), and every
reply has **Save as note**, which keeps it as Markdown in the file library's
**Notes** folder, named after the chat and the time (never overwriting; the
folder is shared with agents only if you share it). **Highlight on page**: words a
reply quotes from a page this chat has (sent with a message, or read with
Steed's page reader) are underlined with dots in the agent's colour when Steed
finds them word for word in the page's text (spacing, case and curly quotes
aside; a quote block, or words in quotation marks, at least 24 characters,
each part of one with "…" in it on its own). Pointed at (on the page you're
on) or clicked, the page scrolls to the passage and it glows in the agent's
colour for a few seconds; **Highlight on page** under the reply goes through its
quotes in turn, switching to the page's tab, or opening it when it is no
longer open. A passage no longer on the page says so. It runs in Steed's own
script world (the page can't see or change it) and leaves nothing behind. Right-click elsewhere offers Copy and Select
all, and in the message box Cut, Copy, Paste and Undo. The message box grows as you type; **Enter**
sends and **Shift+Enter** starts a new line (**Ctrl+Enter** also sends), in a
draft Steed put there for you (Ask agent ▸ Extract this) as in one you
typed. What you send leaves
the box at once and shows in the chat at once, marked **Sending…** with the
busy bar (a page sent with it may take a moment to read: its chip says
**reading the page…**), until the chat has it; what you type meanwhile is your
next message, and a message that isn't sent comes back. The
round Send button lights up once there is something to send. The chat follows
new replies while you are at (or near) its end, whatever else moves it (a
notice, the message box growing); scrolled up to read, it stays where you are
and **New reply ↓**, on a line of its own under the chat while there is unseen
text below, takes you down.

The activity card is one line, its state with a dot (green: connected; the
dot says so when pointed at); click it for the model and details. Connected
and waiting for you, it is a quiet line rather than a card. What the chat used
is a small ring on the message box's row, filling toward the size where Steed
suggests a new chat (250k tokens, or yours); pointed at or clicked, it shows
the tokens and whose plan they count toward, what makes them grow, the cost at
API prices where the agent reported one, and **Ask me before this chat
passes** (round 14's design review: the token line above the chat read as
plumbing). A connection out of the ordinary (connecting, paused,
check sign-in, waiting to reconnect) is said beside the state, and the card
opens while the connection needs attention or the agent needs signing in.
Round 12 (ai) found the sidebar busy: a connection card with a **Connected**
badge and open details on every new chat, chips, the model picker, and a row
of **@ adds a tab**, **Give tab control…** and **Stop chat** under the message
box. That row is gone: **Give tab control…** and **Stop chat** are in the
**⋯** beside Send (with how to send a tab with **@** and use a skill with
**/**), and the empty message box says "Message Codex… (@ adds a tab)". While
a reply is under way and nothing new is typed, Send is **Stop** (a square): it
stops the reply and the chat stays (round 13, ai: no visible way to stop a
running answer), with a quiet line under what it had said, "You stopped
Codex's reply." (round 18: cut off mid-word, it looked finished); typing makes
it Send again, and the message waits its turn.
Replies stream in as the agent writes them (Codex's and Claude Code's text
deltas, drawn about ten times a second). It shows **Sending**,
**Thinking**, **Working**, **Replying**, **Needs your input** or **Ready** for
chats Steed runs, with a thin busy indicator and queued follow-up count. These
are transient runtime states; they do not expose reasoning text or establish
that an external action succeeded. Other MCP clients show **External agent
connected** because Steed cannot observe their execution. While all agents are
paused, a live chat reads **… is paused** with a **Paused** badge.

**Pause all agents** (the Agents menu, Ctrl+Alt+P, or ">pause" in the command
palette) is a kill switch: a reply under way stops (the chat stays, with a
note), messages you send wait in the chat until you resume, agents' requests
to Steed are refused, tabs you handed over come back as with **Take back tab**,
automations don't run (Run now says so; a scheduled one runs after you
resume) and watches report changes without asking an agent. A pill beside the
menu button, **⏸ Agents paused · Resume**, says so and resumes in one click,
as does **Resume agents** in the sidebar.

When a chat is no longer live, the card says why: **Chat closed** (Steed closed
it: it quit, or nothing was sent in it and it made room for another; turning
local agent access off leaves the sidebar's chats alone), **Stopped after an error**,
**Chat ended** or **Chat stopped** (you stopped it). Instead of a message box,
the chat then offers **Continue this chat** (when its conversation was saved,
see below), **Start a new chat** and **Carry on in another chat…**. Nothing
replays a queued message or resumes a turn. When the runtime has reported
anything, the card ends with **Last agent update HH:MM:SS**, a transport fact
only. Messages the agent never read from a stopped chat show as **Not read by
agent**; one it has read gets a small tick at the bubble's corner (its words
on hover), not a line of grey text over it (round 14, design). Words quoted
from a page, in your messages and in replies ("> …"), show as quote blocks.

A reply with no sign of life for 45 seconds (nothing from the agent at all,
not a word of its reply, a step or a tool call, and nothing in the chat's
journal) says so plainly: the card reads **Codex isn't answering**, and a
notice says "Nothing has come from Codex since 02:58:50. It may still be
working, or its service may be stuck." with **Retry** and **Stop**. Retry
stops that reply and sends your message again (the chat stays; a reply that
doesn't stop within 15 seconds closes the chat instead, with why, and
**Continue this chat** carries on where it was saved); Stop ends the reply
and keeps the chat. Nothing shows while it waits for you (a question, an
approval, Pause all agents, the cost you chose to be asked at). Round 11's
Codex chat that never answered had sent its request and got its service's
first response, then nothing at all came back for minutes (its session log
shows no reasoning, text or error); Codex itself only retries a silent
stream after five minutes, so Steed says so sooner.

A reply whose agent is refused the same Steed call three times in a row (no
success of that call between; a page still loading or changed doesn't count)
is stopped, with a line in the chat where it happened: "Codex kept asking for
something Steed can't give (to work on a page without the permission for it),
so Steed stopped its reply. Ask again, or say what to do instead." The chat
stays and your next message starts a new reply. It is a runaway guard, not a
spending limit (the spending question stays **Don't ask** unless you choose an
amount): round 12's Codex chat was refused page.inspect again and again (its
grant lacked `read`) and went from 214k to 970k tokens with no answer.

When the agent is not signed in (Claude Code's "Not logged in · Please run
/login", Codex's expired sign-in, an ACP agent's "authentication required"),
the card says so, **Claude Code isn't signed in**, with how to sign in: run
`claude` in a terminal and follow its steps (or `/login` there), `codex login`
for Codex, or the ACP agent's own command. The agent's raw note is not shown
as its reply, and **Use Codex instead** (or another agent set up here) starts a
chat with that one. Until the agent answers again, a new chat with it reads
**… may not be signed in** with a **Check sign-in** badge rather than ready.

When an agent's call to Steed's own tools fails before it reaches Steed (Claude
Code's tool error, Codex's failed tool call or its Steed tools not starting, an
ACP agent's failed `steed` tool), the chat shows a short note, for example
**Codex couldn't reach Steed's browser tools (failed to spawn code-mode
host)**: nothing was done in the browser. The note keeps to the runtime's
first words, never a schema or payload dump. Calls Steed itself refused are not
noted again; they show as the last tool failure. Nor is the agent's own wrong
call (Claude Code's "Input validation error: 'request_id' is a required
property", with the tool's schema): it reads that and calls again, so the chat
shows nothing for it.

Steed closing a chat, idle or mid-turn, is recorded as **interrupted**, never
as a cancellation you did not ask for; so is a turn cut off by a dropped
connection or protocol failure. The journal keeps why, and Approvals says it:
**Closed for a new chat** (Steed runs two chats at once, and one waiting for you
or never used made room), **Stopped when Steed closed** (quitting, a restart,
or agent access turned off) or **Cut off mid-reply**. `TaskService.interrupt_task` keeps a partial
reply, marked **cut off before finishing**. A chat that failed before any turn
was sent is still recorded as cancelled. Interrupted chats stay available to
**Continue previous work?**, which copies material into a new task with fresh
grants.

The card also shows **Model: …**, using the resolved model and
provider returned by the running App Server thread. A reported model reroute
updates the name and shows the previous model for that turn. **Model for new
chats** (Settings → Agents → New chats → Model) selects it for future chats; changing it does not
change the selected conversation (the model chip by the message box is the open
chat's own). When the runtime reports no valid model (and for other MCP clients), no model is
shown, rather than a guess from the selector.
After a chat ends, its name is marked **last reported** for this browser run;
these transient reports are not restored from old chat history after restart.

The maintained interface lives in `browser/web/agents.html`, `agents.js` and
`theme.css`. There is no frontend installation/build step or localhost server.
`browser/surfaces/html_surface.py` loads those assets into the off-the-record profile all of
Steed's own pages share (`webengine.interface_profile`), with
network/navigation/file access denied and a small QWebChannel command API.
Python validates commands against the current document and selected conversation;
all browser/task authority remains in the existing services. User/agent-editable
start pages and remote websites do not receive this bridge.

If the interface fails to load or its renderer exits, the panel says so in plain
words ("The agents panel couldn't open: its page didn't load.", or "stopped: its
page crashed" once it had shown), and **Try again** restores
the selected conversation and local draft received by the controller (a panel
hidden when its renderer exited does that by itself when next shown). It does not
replay sent messages, start another task, or repeat browser/app actions. Browser
windows retain independent unsent drafts. Private-profile changes immediately
cover the previous view and clear conversation text and drafts before showing the
private state. Light/dark, keyboard, bridge, draft, failure, privacy and sidebar/tab
checks use temporary profiles and synthetic messages in
`tests/agents/providers/test_html_agents.py`.

#### Codex chats from Steed

1. Install a current [Codex CLI](https://developers.openai.com/codex/cli) and sign
   in once with `codex login`. The integration has offline checks with Codex 0.159.2 and 0.160.0 and
   uses its App Server protocol and bundled code runtime. Older runtimes
   may be incompatible; failed setup leaves a cancelled, read-only task.
2. Install Steed's optional adapter dependencies:
   `.venv/bin/python -m pip install -r requirements/mcp.txt`.
3. Open **Agents → Agent sidebar** (`Ctrl+Shift+A`) and choose **Start** with Codex
   (or the **+**).
   This explicitly enables local agent access for this browser run and starts a
   new task. No MCP client configuration or starter prompt is required.
   Before starting a chat, **Start a chat** (and Settings → Agents → New chats) has the model selector:
   your Codex default or any model Codex lists (Steed asks Codex for its models
   about once a day), or **Other model…** to type one. The choice is remembered
   for Codex's next chats and quick helpers, without changing Codex's saved
   configuration (see [Choosing models](#choosing-each-agents-model)). Direct Steed tools were verified
   with GPT-5.4 and code-runtime Steed calls with GPT-6.1 Sol in offline native
   fixtures; your account must still provide the selected model.
4. When the status says **Codex is ready**, type a message and press **Enter** or
   **Send**. Codex starts a turn automatically. Follow-ups queue in order while
   a reply is running, then continue the same live Codex thread and Steed task.

Codex uses its own account/configuration and model selection. Its account
authentication stays with Codex; Steed neither copies credentials nor handles
login/logout. Model requests use that account and its limits/billing. Up to two
Steed-started Codex chats can run together; all browser windows share their task
state while keeping unsent drafts local to each window. Opening the sidebar or
setup screen alone never launches Codex.

Steed preserves Codex's normal tools, configured MCP services, sandbox and
approval policy. It enables the bundled code runtime used by newer models and
adds one task-bound Steed MCP connection. Codex can research, code and use its
own integrations independently of Steed. Its normal capabilities are governed by
Codex's settings; Steed is a communication and browser-tool provider, not an OS
sandbox around the external agent.

**Chats** (Settings → Agents → Chats; `chat_effort` and `chat_replies` in
`config.json`) chooses how hard new Claude Code and Codex chats think and how
long they answer: **As each agent is set** and **As each agent writes them**
until you choose, or **Briefly (low effort, costs less)**, medium or high
(Claude Code's `--effort`, Codex's `model_reasoning_effort`), and **Short (a
few sentences, costs less)** (a line in their instructions, and Codex's
`model_verbosity="low"`). Thinking is billed as output, so less effort and
shorter replies use fewer tokens, and may answer less well: never the default.

**Codex's extras** (Settings → Agents → New chats; `codex_extras` in `config.json`) chooses
what else Codex brings to new chats. Each is described in every request a chat
makes, and a browser chat uses none of them, so **What a browser chat needs
(costs less)**, the default, starts Codex with launch overrides that leave them
out: its skills' list (`-c skills.include_instructions=false`, 5,865 characters
in round 12's sessions), plugins it would suggest installing
(`features.tool_suggest=false`, 1,773), goals that carry on by themselves
(`features.goals=false`, 2,975) and image making, whose pictures a Steed chat
doesn't show (`features.image_generation=false`, 2,548): about 2,700 tokens a
request in all. Its tools for files, commands and the web, your apps and your
MCP servers stay. **All of Codex's** starts it as it is in a terminal. Steed
never changes Codex's own config files. Codex's own instructions (about 21,000
characters) and its subagent tools aren't something a launch override can leave
out. An installed native runtime is a trusted local
program with the same access it normally has outside this browser.

The dedicated task-bound Steed server uses Codex's `approve` tool-admission mode.
The former `auto` setting could reject tools before they reached Steed, including
resource discovery and permission requests. Only this new Steed server entry is
changed; inherited server policies and Codex's sandbox/OS approvals remain native.
Admission does not grant browser, connector, worker or write authority: Steed's
scope checks, enabled-folder decisions, approval popups and payload reviews still
apply. The values are documented in the official OpenAI
[Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference).

Each chat uses a dedicated CLI process and new ephemeral thread. A private,
single-use task capability binds its Steed connection; Steed verifies that task
before enabling Send. Malformed/oversized output, foreign task/turn identities,
startup failure and disconnect stop delivery without automatic replay. Runtime
stderr, account details and message bodies are not added to activity events.

Native Codex questions and command/file/network approval requests appear as
nonmodal popups beside your page: at once while you are in that chat, else
when you click their notification or open the chat (or, with Settings → Agents
→ **When an agent asks for approval** → **Open beside your page at once**, at
once whichever chat is showing). **Answer the agent (N)** above the chat opens
pending requests. **Allow once**, **Allow for this
chat** and **Deny** answer native requests; questions accept an option or text.
These answers do not grant any Steed browser or connector authority. Codex's own
policy determines when it needs approval; Steed does not request an extra prompt
for actions already allowed by that policy. Clearing Steed chat does not erase
Codex's active thread, local files or external effects.

Messages still grant no Steed page, profile, connector or worker access. Codex
requests the same Steed permissions and payload reviews as any other MCP agent;
the chat's **⋯** has **Approvals and steps**, **Task files**, and **Receipts**. Replies
are streamed as plain text, coalesced and split at UTF-8 boundaries within existing
chat limits. No message bodies, account details or runtime stderr enter activity
events. **Clear Chat** removes queued prompts and suppresses the rest of an erased
reply; text already sent cannot be recalled from the external agent.

#### When an agent says discovery was rejected

There is no separate discovery switch for an active Steed connection. Agents can
call `steed_task_capabilities`, `steed_browser_context`, `steed_library_folders`
and `steed_app_list_tools` with `{}` before requesting a grant. Task identity is
bound to the connection; supplying `task_id` is invalid. Empty folder/connector
lists mean nothing is enabled/available. Enable the intended folder in **File
library** or connect the service in **App connections**; discovery itself does
not connect accounts or expose disabled folders. Enabled library folders already
permit file access without repeated task grants.

`steed_browser_tabs` has a different requirement: the person uses **Give tab control…**
(or approves `steed_browser_request_control`) first. Rejection of that call does not disable library,
connector or capability discovery. Other browser/connector access uses
`steed_grant_request` with the exact scope, then `steed_grant_list` to check approval.
Failures report a known tool name and code where available; journal diagnostics
record only command, code and validation/execution stage, never argument values
or exception text. Restart Steed and start a new Codex chat to load changed native
connection settings/instructions. Existing conversations keep their original
runtime configuration.

Hiding the dock keeps the chat running. **Cancel task**, disabling local agent
access, ending the task or closing the last browser window stops the dedicated
child and its adapter. This never controls another Codex instance or its daemon.
Restart/disconnect retains Steed history but does not reconnect, retry turns,
replay queued text or resume external writes. Start a new chat with fresh task
permissions; historical conversation is not automatically sent to it.

#### Choosing each agent's model

**Settings → Agents → New chats → Model** (and the model under **Start a
chat**) chooses the model for each
connected agent's new chats (the chip by the message box changes the open
chat's), and Steed remembers it per agent (`agent_models` in
`config.json`):

- **Codex:** its default, or any model Codex lists (Steed asks Codex's
  app-server `model/list` about once a day, in the background). Its default
  names the model your Codex `config.toml` sets, which is what Codex runs,
  or Codex's own default when it sets none. Each model is listed once (the
  default only as the default) and named one way ("GPT-6.2 Sol", where Codex
  writes "GPT-6.2-Sol" beside "GPT-6.1 Terra"); the chat's model line names
  the running model the same way.
- **Claude Code:** its default, Fable, Opus, Sonnet or Haiku.
- **ACP agents:** its default, or the models the agent reported when you last
  chatted with it; the one you choose is set with `session/set_model` when a
  chat starts (an agent that refuses it, or doesn't answer within a minute,
  keeps its own).
- **Other model…** on any of them takes a model name you type (the agent must
  know it).
- Each model says in a few plain words what it is for, where Steed knows it,
  in the same words for every agent: **the largest: careful and slower, uses
  the most** (Fable, Codex's "most capable" model), **careful and slower, uses
  more** (Opus), **fast, for everyday questions** (Sonnet, Codex's "go-to"
  model), **quick and light** (Codex's "efficient" model), **fast and light,
  uses the least** (Haiku, Codex's "fast and affordable" one), with **older;**
  before them for a previous generation. Codex's are read from what it says
  of each of its models; one that fits none keeps Codex's own words. Each
  model list (by the message box, under **Start a chat**, and in Settings and
  tools) shows them while it is open, and the chosen model's name once
  closed, so it reads whole at the sidebar's width ("GPT-6.1 Terra
  (default)"); under **Start a chat** and in Settings → Agents → New chats the chosen
  one's words show under it ("Quick and light."), without opening the list
  (round 12, ai: the names alone said nothing of which is fast, cheap or
  careful); pointing at the one by the message box shows what it is for.

Models you added yourself (On this computer, With your API key) are one model
each, chosen in Agents → Models. The quick helpers (Help me write, Find a page
I saw, watches) use the same model you chose for their agent.

#### Claude Code chats from Steed

Install [Claude Code](https://docs.claude.com/en/docs/claude-code) and sign in by
running `claude` once. Choose **Claude Code** next to **Start** (or in **Settings
and tools → Agent for new chats**), optionally with Fable, Opus, Sonnet, Haiku
or a model name of your own, then start a chat. Steed runs `claude -p` with the stream-json protocol and adds only
a bound Steed MCP server; your Claude Code settings and permission rules stay
in effect. With the default tools (below) a chat also leaves out your other MCP
servers (`--strict-mcp-config`: their instructions and tools went in every
request, 4,786 tokens on a computer with Claude's apps and a few plugins
connected) and Claude Code's auto memory (`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`:
864 tokens of instructions a request, and each chat has a folder of its own, so
it never recalled a note in another chat). **All** and **Your own list…** keep
both. Your own CLAUDE.md instructions and hooks still load.

**Claude Code's tools** (Settings → Agents → New chats; `claude_code_tools` in
`config.json`) chooses what Claude Code brings to new chats. Each of its tools
is described in every request a turn makes, and one page question can make
several. **What a browser chat needs (costs less)**, the default, keeps its
tools for files and the web (Read, Edit, Write, Glob, Grep, NotebookEdit,
WebSearch, WebFetch, AskUserQuestion, TodoWrite) and its tool search, and
leaves out its skills, subagents, workflows and wake-ups
(`--tools …` and `--disable-slash-commands`): measured against a stand-in API,
the first request of a chat went from about 61,000 characters to about 34,000.
It leaves out Bash too, so a browser chat never asks you to allow a command
line (round 9: Claude Code asked to run jq and python to search a page Steed
had sent it whole); its Read and Grep still read what it saved. Choose **All**
or **Your own list…** with Bash in it to let a chat run commands (each asks,
or **Allow all commands for this chat**).
**All of Claude Code's (skills, subagents, your MCP servers)** runs it as it
is in a terminal. **Your own list…** takes its tool names, separated by commas (add
`Skill` for your skills, `Agent` for subagents); its tool search is always
kept, since without it every Steed tool's description would go in each request.
Steed's page tools (`browser.read_tab` and its status) are marked always
loaded (`anthropic/alwaysLoad`), so a page question calls them in its first
request: round 12's everyday chat spent a whole request (15,338 tokens) on the
tool search only to load `read_tab`. The rest of Steed's tools wait behind the
tool search; the two cost about 700 tokens a request. Steed's connection has the
same name in every chat (`steed_chat`; Codex takes a name of its own only if
your Codex config already has one by that name), so the tools and instructions
at the start of each request are the same from chat to chat and a new chat's
first request reads the prompt cache the last one wrote (round 12: 5,890
tokens read rather than written, when another chat had run within the hour).

What Steed tells its own chats is short for the same reason: the Steed
connection's guide for a chat (`CHAT_INSTRUCTIONS` in `agent_mcp.py`: which
tool is for what, waiting for decisions, asking the person, page text being
data) is about 1,450 characters, against about 7,000 for outside agents (Claude
Code used to cut that one at about 4,100, and Codex adds it to every Steed
tool's description it looks up); Claude Code's and Codex's own instructions
from Steed are about 1,350 and 1,650 (`CHAT_BASICS` in
`browser/agents/providers/agent_provider.py`, with the page rule said once, shortly), and
`browser.read_tab`'s description, in every Claude Code request, about 800. Each tool's description says what it needs.
Codex is also told how its own code calls Steed's tools in that chat
(`tools.mcp__steed_…__steed_browser_read_tab({request_id, url, offset})`):
round 9's Codex spent a whole model call on each page question that read on
just listing its tools to find that name (18,079 of a turn's 59,358 input
tokens; 20,702 of 68,391). Since round 14 it is told the exact arguments of
the dozen tools a browsing chat uses (read_tab, request_control and their
status, tabs, session_adopt, grant_request, session_open, session_navigate,
page_inspect, page_navigate, page_act, page_fill; only the first ones take a
`request_id`): round 13's Codex guessed them, six refused calls in two turns
(three with a `request_id` the tool doesn't take) and one listing of all its
tools, about 110k of the turns' 333k tokens and 25 s, for about 170 tokens a
request. `page_navigate` needs no `snapshot_id`: a link's `target_id` is taken
from the page's latest `page.inspect` (one from an older snapshot is still
refused as stale; round 13's Codex left it out and the refused call cost a
request, 17k tokens and 6.5 s; since round 15 the refusal names the ID and
says it is from an earlier look). Since round 15 it is also told that
`session_navigate` and `page_navigate` take `then` (the page after the
action comes back in the same call) and that `read_tab` takes `find` and
`limit`. It is told to print a tool's answer as
`text(r.content[0].text)`: printing the whole result escaped Steed's answer a
second time (the rest of a PCMag page was 13,220 characters for 6,576 of
answer, carried in every later call of the chat).
`tests/agents/providers/test_agent_prompt_size.py` keeps them within those sizes.

**A wrong call says how to make it.** A call whose arguments don't fit the
tool is answered by Steed's connection itself, in one line that says what was
wrong and how to call it, as Steed's own refusals are (`invalid_arguments`):
"Wrong arguments for steed_page_navigate: url is not one of its arguments. Call
it with {session_id, snapshot_id, target_id} from page.inspect (it follows a
link; to open an address use session.navigate)." Round 12's 970k-token Codex
chat made 7 such calls in 22, each a request re-reading about 40k tokens,
after the MCP library's bare "Input validation error: 'url' was unexpected".

**A page sent again.** Asking about the same page again in a chat (an `@`
question after Ask agent ▸ About this page, or the page attached a second time)
doesn't send its words twice: the agent gets the page's line and a note that it
already has that text (with where to read on, for a page cut short, and how to
read it again if it no longer has it); a page that goes on from what was sent
gets only the rest. The chat shows your message as you sent it. Steed's own tools are pre-allowed in Claude Code
because Steed authorizes each capability itself; starting another task and the
conversation-reply tool are disabled. When Claude Code asks permission for one of
its own tools (for example Bash or a file edit), Steed shows the request: **Allow
once**, **Allow for this chat** (applies Claude Code's suggested session rule),
**Allow all commands for this chat** (for commands: Claude Code's own session
rule for every Bash command, until the chat ends) or **Deny**. Its web search
and page fetch are asked in plain words ("Let Claude Code search the web for
…?", "Let Claude Code read https://…?"), with why Steed asks (they happen
outside your browser) and the reason Claude Code gave. Steed's own request to
open a site says the same way what it is for ("Let Claude Code open
weather.gc.ca to read it?": its own window, no sign-ins, how long), with the
exact terms below. Claude Code's
questions appear as answerable prompts. Replies stream into the sidebar; text
from subagents is not shown as the reply. A failed turn, an exit or an MCP
connection failure stops the chat without retrying.

**Keeping chats so they can continue.** With **Settings → Agents → Keep agent
chats so they can continue after Steed closes** on (the default), each new
Claude Code or Codex chat runs in its own folder,
`~/.custom_browser/agent_chats/<task>`, and the agent saves it in its own
history as usual: Claude Code as a session, Codex as a thread (started without
`ephemeral`). Steed records the session or thread id the agent reports. When the
chat is closed (Steed quit, say), its card offers
**Continue this chat** while the agent still has it saved: Steed runs
`claude --resume <id>`, or asks Codex for `thread/resume`, in that folder, so the
same conversation carries on with its memory, as a new chat that shows the
earlier messages above a **Continued after the chat closed** line. It runs the
model the chat ran (a chat kept before Steed recorded that runs the model you
chose for its agent), and **Continue a Claude Code session** uses the model you
chose for Claude Code, never the agent's own default in its place. Permissions
are asked for again; nothing is replayed. A chat continues once (afterwards it
is the newer chat that continues). Turned off, chats leave no history (Claude
Code runs with `--no-session-persistence`, Codex threads are ephemeral) and end
for good when Steed closes. ACP agents are not kept.

Checked with Claude Code 2.1.312 and a synthetic offline runtime; Codex resuming follows the App Server protocol of Codex CLI 0.166.0, checked with a synthetic runtime.

#### Asking your agent from anywhere

- **Right-click a page** → **Ask agent ▸**: the agent's items, together under
  one entry after the browser's usual ones (as in Chrome: Back, Forward,
  Reload, Save page as…, Print…, Select all; Copy over a selection, Copy link
  address over a link; View page source and Inspect last). It starts with
  **About selection** (with text selected), **About this link** (on a link) or
  **About this page**. The
  sidebar opens on your current conversation when it is about this page (or
  nothing was sent in it yet, or it is an outside agent's), else on a new
  chat (the other keeps going in the chat list; with two chats already in
  use, one waiting for you pauses to make room, and with both busy, the current
  one). A selection becomes a small token inside the empty message box,
  above where you type, **“…”** in the agent's colour (× leaves it out;
  pointing at it shows the whole quote; attached pages are tokens there too,
  with a page icon: round 14's design review found the chips stacked above the
  box took 70 px),
  with the cursor in the box for your question ("Ask about the words you
  selected…"); when you send, the words go first, quoted under the page's
  title (**From “Duterte trial” (page attached):**, shown in the chat as a
  quote block with "From Duterte trial" under it, a long title shortened,
  never the whole address; the quote takes in whole words even when your drag
  stopped inside one, and one over 4,000 characters is shortened at a word
  with a line saying so), then your question. Asking about the page itself
  puts a draft with the page's title in the box, and room for your question
  with the cursor after it. The ready-made requests
  below choose their chat the same way. Asking about a selection or
  the page itself sends the page's text with your message (the message box
  shows it as **Attached: …**, × to leave it out), so the agent can answer
  without asking for the tab. Nothing is sent until you press Send; a message
  that can't be sent leaves your draft as you typed it, and the page goes
  with the next try. One click does it, even with a sub-menu open
  beside it (that click used to close the sub-menu only).
- **Right-click a selection → Ask agent ▸** is about the words: **Explain**,
  **Define** (for a term of up to four words), **Translate into …** (your
  language, the one Translate page uses) and **Find more like this**, then
  **Extract this**, **Run automation ▸** and **Watch this…** (a form or
  Compare with other tabs were beside the point for a selected word: design
  review). Find more like this and Extract this wait in the message box with
  the words quoted.
- **Margin notes.** Explain, Define and Translate answer beside the words: a
  soft note in the page's margin, in the agent's colour, the words underlined
  and a thin line from them to it (below the words, like a popover, where the
  page has no margin). It is asked at once of the assistant quick jobs use
  (Settings → Agents → Quick jobs: your sidebar agent unless you chose
  another, such as a model of your own) with only the words, the paragraph
  they are in and the page's title and address; it answers with text and
  gets no browser access. A click opens a long answer out; **Keep in chat**
  (or dragging the note into the open sidebar, whose drag carries only a pass
  Steed checks, never the answer) puts your question and its answer in a
  chat about the page in the sidebar,
  where they go with your next message (an answer not in yet: the question
  waits in the message box as before); × or another page (not another part
  of the same one) closes it and stops the question. The note lives in
  Steed's own script world, in a closed shadow root: the page's scripts see
  only an empty element, nothing on the page moves, and the note wears the
  page's light or dark. A PDF, words in a frame and Steed's own pages answer
  in the sidebar, as does **Settings → Agents → Explain, Define and Translate
  answer: In the agent sidebar** (`selection_answers`).
- **Right-click a page → Ask agent ▸** also has ready-made requests: **Fill a
  form on this page** (**Fill this form** on a form field: a draft asking the
  agent to fill the form from what it knows about you and ask about the rest,
  without sending it), **Extract
  this** (the selection, or the page's main facts and figures, as a table to
  copy; put in the message box for you to add to and send) and **Compare with other tabs…** (the Compare dialog,
  when another web page is open), then **Run automation ▸** (your automations
  for pages) and **Watch this page…** (**Watch this…** over a selection).
- **Type `@` in the address bar**, then a question (`@summarize this`), and
  press Enter: it goes straight to your agent (the chat open in the sidebar,
  as a follow-up; with the sidebar closed, the last chat only when it is about
  this page or nothing was sent in it yet, else a new chat, as Ask agent ▸
  About this page does; with none, a new chat with the agent for new chats)
  with the page's title, address
  and as much of its text as fits in one message (8 KiB), trimmed with a note
  when the page has more. While a new chat connects, its message box holds
  only your question (the page goes with it once it is connected); the same
  for Summarise my tabs. Typing it is your say-so for the page in front of
  you, so no popup asks; your other tabs go only if you attach them (or the
  agent asks to read one, which asks). Tabs you attach with `@` in a message share that
  room the same way. A sleeping tab is woken to be read (an unloaded one loads
  again); one still loading after eight seconds (a news site waiting on its
  ads) is read as it stands, since its words are there long before it
  finishes; one that gives nothing by then goes with its title and address
  and a note that it couldn't be read, so a message never waits much longer
  than that. As soon as you type `@` the suggestions list your
  assistants ("Ask Codex: “summarize this”", the chat's own agent first,
  else the agent for new chats, the one chosen in setup, even in a new
  profile's window)
  instead of a web search, and nothing you type after `@` is sent to the
  search engine for suggestions. Name one to ask it (`@claude summarize this`,
  `@codex …`: the first word of its name): its chat is used, or a new one
  starts with it. `@codex` alone opens a draft about the page. Once asked
  (typed and entered, or picked from the list), the question goes once and
  the address bar shows the page's address again. In an
  incognito window, where agents are off, what you typed after `@` is
  searched like anything else (the suggestion and a note say agents are off
  there), so your words are never lost.
- **Desktop notifications**: when an agent finishes a reply or needs your
  approval while Steed is not in front (or that conversation is not showing),
  a notification says so; clicking it brings the conversation up in the window
  you used last (not an incognito one, where agents are off). A question that
  waits in the agent sidebar (the default: Settings → Agents → **When an agent
  asks for approval**; Steed's approvals and a coding agent's own requests
  and questions alike) is said once while you aren't in its chat, whatever is
  in front, with the question in plain words; clicking it opens the question
  beside the page as well. A note inside
  Steed is never put up for a chat the sidebar is showing (a dialog of
  Steed's in front of it included); a reply's note goes once you open its
  chat, and a note that it needs you goes once nothing waits for you. Settings →
  General → **Notifications** chooses where (your desktop, only inside Steed,
  or none) and how often (see [Notifications](using-steed.md#notifications));
  `"agent_notifications": false` in `~/.custom_browser/config.json` still turns
  off agents' alone.

Incognito windows have no agents, so none of these appear there.

#### Continuing a Claude Code session

**Continue a Claude Code session** (on the welcome) lists your saved Claude
Code sessions from `~/.claude/projects`: title and short id, what you said
last, folder and last use. Copies of a session share its title, so what you
said last tells them apart; nothing is selected for you, since the newest row
is often a session still open in a terminal. Chats Steed keeps are left out
(they continue from their own card). **Continue here** goes on with the chosen
one in the sidebar, with its history: Steed runs `claude --resume <id>
--fork-session` in the session's own folder, so it continues as a copy and a
session still open in a terminal is left as it is. The copy is saved in Claude
Code's history and, once closed, can itself be continued from its card. Claude
Code's own tools ask you in Steed as in any Claude Code chat, and browser
access still needs Steed's approval.

#### ACP agents

Agents that speak the [Agent Client Protocol](https://agentclientprotocol.com)
can chat in the sidebar too. **Add an assistant…** in the agent list (or
**Use another agent…** after choosing **A coding agent** in Welcome or Add an
assistant, which otherwise just picks Codex or Claude Code) keeps a
list of them: a name and the command that starts the agent in ACP mode (for
example `gemini --experimental-acp`). Each then appears under **Agent for new
chats**. Steed starts the command in a private folder, speaks ACP version 1
over its standard input and output, and gives it Steed's MCP server bound to
the chat's task, so browser access goes through Steed's approvals. Steed offers
the agent no file system or terminal of its own (those requests are refused);
the agent's permission requests appear as approval prompts (Allow once, Allow
for this chat, Deny), waiting in its chat with a notification as Codex's do. An agent that needs signing in must be signed in from a
terminal first. Only add commands you trust: they run as you.

#### Codex connection troubleshooting

Restart Steed after updating this checkout and start a **new** Codex chat. Ended
chats retain history and do not reconnect or automatically replay work.

The adapter supports the current `item/tool/requestUserInput` method as well as
the older question name. It answers the installed CLI's `currentTime/read` with
whole Unix seconds, including before/after a turn and for background threads.
This clock reply grants no Steed access. Notifications from other native Codex
threads are excluded from this chat; malformed or mismatched events within the
owned turn still fail. Unknown optional host RPCs receive a method-not-found
protocol error instead of causing Steed to terminate the connection. This does
not implement or approve the unsupported request.

These contracts were checked against the installed CLI's generated schemas and
[official App Server documentation](https://learn.chatgpt.com/docs/app-server).
Questions and native approvals remain separate from Steed grants. Genuine
connection/protocol failure now identifies only the handling stage/event and
exception class, without request bodies, commands, account details or stderr.
If it persists, report that event name and whether the task was using a tool or
requesting input; check receipts before repeating an uncertain external action.

The user's exact live-account disconnection has not been reproduced. Isolated
native checks and synthetic tool/question/clock/child-event regressions validate
these compatibility fixes; they do not establish that every Codex task works.

Final behavior acceptance: **954 regressions pass in 385.787 seconds**. Final
palette/menu follow-up passes two checks in 1.518 seconds; revised light/dark
working previews were inspected. Startup/local render/shutdown passes on Qt 6.11.2.
Ruff lint/format, dependency, whitespace, eight recipe examples and local document
links pass. Both actual MCP transport workflows passed at the preceding v6
checkpoint; installed Codex 0.159.2 passes isolated direct-tool and code-runtime
follow-ups/tool calls. Live-account failure reproduction remains a separate check.
Logs: `/tmp/steed-codex-activity-full.log`,
`/tmp/steed-codex-activity-final-ui.log`, `/tmp/steed-codex-activity-startup.log`,
`/tmp/steed-codex-activity-native{,-direct}.log`.

#### Personal agents and website coverage

Steed's stdio MCP adapter works with local clients that can launch a process.
Its authenticated HTTP adapter binds to loopback; a cloud agent cannot reach
that address directly. The browser must be running for the HTTP transport;
the stdio adapter may start first and connects on its first call (until then
calls return `browser_unavailable`, meaning nothing was sent).
Connecting a third-party client grants no page access: it starts its own task,
requests an exact profile/site scope and uses the published inspection/action
and conversation tools. **Resuming after a disconnect:** `task.start` returns a
`resume_token`. If the client's connection drops (restart, crash, network), the
task's access ends at once — its pages close, like an expired grant — but the
task, conversation and files are kept for five minutes. A new connection calls
`task.resume` with the token to continue the same task and receives a fresh,
single-use token; it then requests permissions again. Tokens work only in the
same browser run and alongside the normal agent-access credential. Tasks not
resumed in time are cancelled, as are all held tasks when agent access is
turned off; a connection Steed drops itself (a stuck operation) is cancelled
immediately. Steed-started Codex and Claude Code chats are not resumable this
way. The MCP adapter does this itself: it keeps the latest token, and after a
lost connection the agent's next call reconnects, resumes the task and then
runs, with `connection.task_resumed` (or, after a browser restart or more than
five minutes, `task_resumed: false`) added to its result. The call that failed
is never sent again, and calls already queued behind it fail instead of
running on the new connection. While a task waits, its sidebar shows
"Waiting to reconnect until HH:MM". Generic MCP cannot start a new turn in an idle client,
so an agent that is waiting for you calls `conversation.wait`: it blocks for up
to 25 seconds and returns as soon as you send a message (`waited: "message"`),
on timeout (`timed_out`, call again) or when the task ends (`task_ended`). The
agent's own replies do not end a wait, one wait per task runs at a time, and
calls the agent makes during a wait queue behind it. Steed-started Codex and
Claude Code chats get messages as new turns and do not have this tool.

Compatibility research (October 3, 2026):

| Agent | Verified integration route | Remaining work |
| --- | --- | --- |
| Codex | Dedicated native App Server and task-bound local MCP, including newer code runtime | Real-account desktop acceptance |
| Muse | Official [custom connector guidance](https://www.meta.com/help/artificial-intelligence/1687253048996149/) supports service API access | Confirm custom HTTP/MCP authentication and transport in an actual account; do not assume direct local-process support |
| ChatGPT dots | [Dots documentation](https://learn.chatgpt.com/docs/dots) supports enabled plugins and a separately connected local computer | Package and verify a Steed plugin/local bridge or authenticated remote connection; sidebar message delivery is separate |
| Instinct | [Official product page](https://instinct.com/) describes app/device access | No public custom MCP client setup was verified; cannot claim Steed compatibility yet |

The published page actions do **not** capture everything a human sees. Reads are
bounded rendered DOM snapshots with opaque references to supported links,
fields and forms. Bounded open-root text/control-name reads improve component
coverage; controls inside open shadow roots of the main document can be typed
into, selected, checked and activated like other controls (constraint
`shadow_control`), but form submission and file upload through them stay
unavailable. Closed roots and exact slot ordering remain
limited. Snapshot limitations report canvas content, form values/editable text, inaccessible frames,
out-of-scope frame origins and truncation. Images, PDFs, video/audio, visual
layout, custom widgets and unloaded/virtualized content can be missed. Restricted task pages disable website JavaScript and can miss modern app content;
live task sessions and explicitly shared user tabs run normal website scripts. Agents should inspect the
capability report and snapshot limitations rather than claim a complete view.

Existing-profile permission shares cookies/login state with ordinary browsing and
creates a separate restricted task page. **Watch / Take control / Return control**
preserves that task page.

#### Delegate normal live tabs

1. Open the agent sidebar and select a connected task.
2. Click **⋯** beside Send, then **Give tab control…** (or choose **Agents →
   Give tab control…**, also
   in the command palette: it opens the sidebar and starts a chat when none is
   open; while an agent uses the tab in front, **Agents → Take back tab** and
   the palette's "Take back tab" end it as the banner's button does). In "Let
   Codex use your tabs?" choose this tab or
   all open website tabs on this named profile, across its windows: each is
   listed with a tick, the most recently used first, so you can untick any you
   keep to yourself (Steed hands over up to 50 at once and says so when you
   have more; the 50 you used most recently are ticked). Frozen and unloaded
   tabs can be handed over too: they wake when the agent takes them over. Then,
   under **Buttons and forms** either **You press buttons and send forms
   yourself** (chosen until you choose otherwise) or **It may press buttons
   and send forms** (not offered in Always ask, where every button and form
   is yours); your last choice is chosen next time, here
   and when an agent asks for your tabs. The dialog says in one plain sentence what the
   agent may do; **Show details** adds a few short lines: the profile, the
   sites, what it may and can't do, and that it stops at **Take back tab** or after
   10 minutes (no counts of actions).
   Steed's own pages (New Tab, Settings) have no web address to hand over: with
   one in front, the dialog offers **Your last website tab** (the one you had
   in front of you last in this window), and with no website open it says
   "Open a website first". Anything that goes wrong is said in plain words.
3. **Give control** (then **Cancel**) is the approval; no second permission screen follows.
   The chat's earlier access to your tabs is replaced by a fresh scope (its
   pages close); its other grants (its own windows, pages in your profile)
   stay as they are. Resolve any pending permission request first. Giving a tab the task
   already has, with the same choice, changes nothing.

While the agent uses a tab you gave it, you can go on in your other tabs:
nothing it does brings that tab back in front of you. Links and popups it
opens there (its clicks, or the page's own scripts) open as tabs behind the
one you are on, never in front of it or in a window of their own; its
screenshots need the tab on screen, so while you are elsewhere it works from
the page's text or asks you in the chat.

With **You press buttons and send forms yourself** (the same words in the
popup's sentence and the banner over the tab), the agent can read, scroll,
follow links and fill in fields, but not press buttons, send forms or use
screenshot clicks and key presses (`submit` and `computer` are left out of the
grant). Steed cannot hold one particular submission for approval: on a live
page the site's own scripts decide what any button does, so it cannot tell a
harmless button from one that sends something, and withholds them together.
`steed_browser_tabs` reports `may_press_buttons: false` for such tabs; the
agent fills the form in and calls `steed_browser_ask_person` with reason
`confirm` and the button as its target, so you check the form and press it
yourself, then hand the page back. The banner over the tab says so too: a
small pill over the foot of the page, in the middle, with **Take back tab** (its tip: your tab comes back to you and the agent
stops using it; the chat goes on; as Claude in Chrome shows it), so handing a tab over never moves the page under
the pointer nor covers a site's header; Steed's own notes show above it.
4. The agent calls `steed_browser_tabs` to discover only those shared tabs and
   `steed_session_adopt` to obtain/reuse their session IDs. The selected tabs are
   also adopted automatically on approval. It uses the normal inspection/action
   tools on the same page, with the existing login, document state, JavaScript,
   cookies and ordinary background network activity.
5. A bar above the page names the agent using it ("Codex is using this tab").
   Control stays after its reply, until you take it back: once the reply is
   done the bar says so ("Codex is done · Take back tab, or ask it something
   else"), and goes back to "using this tab" when you ask it something else.
   Whenever a tab you handed over becomes yours again, the chat's panel says
   why in a quiet notice with × ("Your tab is yours again · You took it
   back.", one line where there is room, its words wrapped whole in the
   narrow sidebar): you took it back, the agent gave it back,
   the tab was closed or went to a site it wasn't given, its time or actions
   ran out, it was given other access, or agents were paused. Having nothing
   for you to do, it goes by itself once it has been in view 20 seconds (a
   refusal you may act on stays a card until you dismiss it).
   **Take back tab** removes
   that tab's authority immediately, including during pending input or loading.
   The agent cannot re-adopt it without a new explicit handoff. Address-bar
   navigation, Back, Forward and Reload also take the tab back first. Denying
   a later request (to press buttons, say) leaves the tabs you already gave as
   they were, and **Take back tab** still ends them.

New tabs and tabs from other profiles are never included automatically. You can
browse other tabs while the agent works. Direct input into a delegated tab is
shielded; **Take back tab** restores its prior input policy. Closing the tab/window,
changing profile, task cancellation, expiry, access disable and shutdown all
release borrowed pages before ordinary browser cleanup. Task completion does
not close or reload the user's tab. Incognito tabs cannot be delegated.

The `live` action is separate approval for this mode, with clear script/network
wording; remembered restricted-page approvals do not cover it. Ordinary website
scripts can send requests or change account data following interaction. Their
background requests are not filtered or counted against restricted-page network
budgets. Native button activation and form dispatch report `dispatched`, not
confirmed website success; observe the result and never retry uncertain effects.
DOM actions on password/file forms and custom widgets, plus borrowed-tab
upload/download automation, remain limited. Separately approved computer input
can operate visible password/custom controls; use restricted task transfers or explicitly shared files instead.
Normal user download/permission dialogs keep their ordinary browser behavior.

Live targets are revalidated individually against their node, markup, labels,
base URI and ancestor attributes, so unrelated DOM updates do not invalidate
all controls. Replaced or changed controls still require a fresh inspection.
Restricted pages retain their whole-document staleness checks. Control references remain opaque. Separate screenshot-guided computer permission
adds native click/type/key tools; arbitrary caller scripts and selectors remain
unavailable.

#### Website observation coverage

With `visual` and `read` permission, `steed_page_capture` returns the current
viewport as a native MCP image plus metadata. The agent's own page needs
nothing more: when you don't have it in view, the capture draws it in a window
of its own that is never on screen (no tab selected, no window raised, your
keyboard left alone), and a click after its tab went behind yours asks for a
fresh capture (`stale_capture`). A tab of yours behind the one you are using
can't be captured: Steed doesn't bring it forward (`visible_view_required`),
and the agent sees it again once you go back to it. The browser checks the
page's origin and lifetime again before releasing pixels, and **Take back tab** cancels
pending captures. No image bytes are written to the task journal.

Visual approval includes visible field values and embedded content from other
sites, even frames omitted from DOM reads. It is separate from text-read approval;
restricted-page permissions do not silently expand. The sidebar's live delegation
popup explicitly includes visual permission. The bounded JPEG is at most
1280×960 pixels and 256,000 bytes; metadata reports clipping and viewport-only
coverage. The native frontend preserves the original viewport, scroll, scripts
and normal service-worker behavior. It opens no debugging listener. Image pixels are untrusted site content. They confer no input authority without
separate computer/live approval; each computer operation needs a fresh capture ID.

`page.inspect` provides bounded rendered DOM text and native controls, with flags
for truncation, inaccessible/out-of-scope frames, observed open shadow roots,
canvas, images/video/SVG and custom widgets. It distinguishes live website
execution from disabled scripts. Field values and editable text are omitted,
except in fields the same session filled itself: those read back (their text,
the chosen option, checked or unchecked) with the constraint
`entered_value_kept` while they still hold what the agent set, or
`entered_value_changed`, without the value, once the site or the person has
changed them, so an agent can check its own work without seeing yours.
These flags describe coverage gaps, not a guarantee of completeness.

A first look starts with `summary`, a few lines on what the page has before
any of it: how much text in how many sections, how many links, buttons and
fields, and each form with its fields and the button that sends it (`form
POST /order, sent by b14 "Submit order": Customer name:, Telephone:, …`), so
an agent asks for just the part it needs (a tab handed over is read the same
way, so its first look starts with it too).

Agents get it compactly (one line per control) and, for a long page, in parts
of about 20,000 characters at most: the first 6,000 characters of its text
and its first controls, with `more` saying where to read on (`text_offset`,
`target_offset`). `find` with a few words (`find="Horse gait"`) gives only
the controls whose name, link or help has them, searched down the whole page
(past the 200 controls and 32,000 characters a first look reads), and the
text around each place the words appear; `role` keeps one kind of control
(`link`, `button`, `textbox`, or `field` for anything filled in or
ticked). Measured on Wikipedia's Horse article: 59,370 characters in one
answer before (Claude Code saved it to a file and asked to run commands to
search it), about 18,900 now, and 2,800 for `find="Horse gait"`.
`detail=full` still gives every field as JSON, unpaged. `detail=text` gives
only the page's words, by section (each heading on a line of its own, marked
`## Heading`), in parts of 12,000 characters with no controls (they were
54-73% of a compact look), and a part that stops early lists
`sections_after` with where each starts, so `text_offset` reads just the one
needed; with `find`, only the places that mention the words, each as
`[at N, its section]`.

`page.fill` fills a form in one call: every field from one `page.inspect`
(text boxes and dates with `enter`, a native list with `select` and an option
index, checkboxes and radio buttons with `activate`; up to 20). Steed sets
each one as `page.act` would (same edit permission, same checks, each
journalled), reads the page again itself between fields and finds the next one
where the agent saw it; if the page changed so that it can't, it stops and
lists the fields left. A site's own checkboxes and switches (role checkbox,
radio or switch) tick too: that is a click, so it needs the permission a
button does, as in `page.act`. It presses no other button or link, and sends
the form only when given `submit` (the form's button), pressed last once every
field is in, as `page.submit` would press it with its permissions; in a tab
handed over without **Send forms** nothing is sent and the answer says how to
hand it to the person (`browser.ask_person` with the button's current
`snapshot_id` and `target_id`). Before it, filling httpbin's 8-field pizza form took Claude Code 17
model calls (an act, then a fresh inspect, per field: each action ends its
snapshot's references) and 558k tokens; with it the form is one inspect and
one fill.

An action can look at the page it leads to in the same call: `then={}` on
`session.navigate`, `page.navigate`, `page.act`, `page.fill` or
`page.scroll` returns the action's result with `page`, the look
`page.inspect` would give (`then.find`, `then.role` and `then.detail` as it
takes them; `then.wait`: `changed` or `settled` first, for content that
arrives later; `session.navigate` waits for the page to load by itself). Each
step is its own call with its own permission (the look needs read, as
page.inspect does), and nothing new is allowed: a submit is still
`page.submit` and its permission, and in a tab handed over without **Send
forms** the person still presses it. Whatever happens to the look, the
action's result comes back, with `page_not_read` saying why and that the
action must not be done again. Round 13's "click Poetry and tell me the
cheapest book" took Codex 9 model calls (171k tokens, 53 s); a look and a
click with `then` are two.

“Important” depends on the user's task. A layered observer should first extract
text, labels, links, headings and frames deterministically; then use accessibility
semantics and viewport images where DOM coverage is insufficient. A lightweight
model can route the next observation and rank relevant evidence within a budget.
It cannot recover unloaded content or guarantee that nothing was missed. The implemented layers include coverage signals, approved viewport images and
bounded form descriptions/required/invalid/error hints. Complete accessibility
trees and broader frame/widget inspection remain future work. Native frame inspection is available in Qt's
[QWebEngineFrame API](https://doc.qt.io/qt-6.11/qwebengineframe.html), but frame
lifetime and each frame's authority must be checked before exposing its content.

#### Other external clients

1. Complete the local MCP setup above and connect your external agent client.
2. Ask the agent to call `steed_task_start` and keep that connection open. Give
   the task a recognizable objective so you can choose it in Steed.
3. Open **Agents → Agent sidebar**, or press `Ctrl+Shift+A`. Select the connected
   chat from the list (**Chats** in a narrow sidebar). The dock can move between the left and right sides.
   Its inner edge has a grip: drag it, or Tab to it and use ← and →
   (Shift: further; Home for the narrowest, End for the widest), from 300 to
   800 px. The width you leave it at is kept for every window and the next
   start (the layout's sidebar width, which Style → Layout shows too).
4. Type a message and press **Enter** or **Send**. Only the submitted
   text is shared. Unsent drafts remain in that window and are not sent when
   changing tasks or hiding the sidebar. Messages have an 8 KiB UTF-8 limit.
5. Have the agent call `steed_conversation_read`, reply with
   `steed_conversation_reply`, and check for additional messages while working
   or waiting for your input. The sidebar shows pending messages and when the
   agent's read tool has fetched them; this does not prove the agent understood
   or acted on the text.
6. Open the chat's **⋯** for **Approvals and steps**, **Task files**, and **Receipts**,
   which open the selected task's controls in a nonmodal window. The sidebar shows counts for pending
   grant, package, recipe and app reviews, files, drafts and app receipts.
   Website, task, package, recipe and payload approvals retain their existing
   separate controls. Conversation text never approves a request.
7. Hiding or closing the sidebar keeps the task running. **Stop task** ends
   it explicitly. Finish a final reply before calling `steed_task_finish`.
   Adapter disconnects still cancel unfinished tasks; restarting the browser
   retains history and marks active tasks and incomplete replies interrupted.

Suggested instruction for a connected external agent:

> Start a Steed task called “Browser collaboration”. Read its conversation
> mailbox, respond through conversation.reply, and check for follow-up messages
> while working. Request exact permissions for any page, file or app actions.

An ordinary MCP client may only run its agent after a prompt in that client's
own UI. **Send** queues a message for the task; it cannot wake such an idle
client. The agent must participate in the mailbox protocol, ideally by keeping
a `conversation.wait` call open while idle. Automatic turn delivery applies to
Steed-started Codex and Claude Code chats. Reconnect and
conversation replay into another task remain unavailable. Each new task needs
fresh permissions.

#### Chat tabs and website chats

##### Structured chatbot relay

Open **Agents → Website chats → Chatbot relay…**, or **Use as agent…** in
website-chat sidebar controls. This lets a chatbot propose tool requests through
structured messages in **both directions**. It uses the existing task broker,
tool schemas, grant approvals and receipts. It does not give a website native MCP
or a native management bridge. Ordinary website chat and native external-agent
connections remain separate options.

1. Enter the task and choose **Copy/paste JSON manually** or **Enabled chat tab**.
   Tab mode requires explicit consent for a loaded HTTPS tab in this window's
   regular profile. The exact destination/profile/task remain visible. Incognito
   cannot start a persistent relay.
2. **Start relay task** prepares the first outbound JSON: your task, Steed's
   instructions, published tool schemas, exchange ID and queued user messages.
   Review the exact text. **Copy reviewed message** works with any chatbot UI;
   tab mode also offers **Paste reviewed message**. Steed focuses one unambiguous
   visible composer and uses native Paste. It never presses Send. If the composer
   is ambiguous, copy and paste into the intended field yourself.
3. Send in the chatbot. Paste its complete JSON response into Steed, or select
   only that response in the enabled tab and use **Read selected response**.
   Steed does not scrape the conversation or guess the latest assistant message.
4. **Review response** validates the complete batch and displays a canonical
   preview. **Run reviewed requests** dispatches that exact preview. Editing the
   response invalidates the review. Approve requested access through the normal
   Steed popup; a chatbot cannot approve itself. **Approvals / details…**
   selects this task, including its pending approvals and recorded activity.
   If validation fails, **Prepare outbound message** includes structured
   `response_feedback` so the chatbot can correct its response; no requests from
   that rejected batch are dispatched.
5. Inspect **Results**, then **Prepare outbound message**. Review/copy/paste the
   new JSON back to the chatbot and repeat. Subsequent messages carry structured
   results/errors, the next exchange ID and new user messages. Tool schemas are
   omitted by default after the first exchange; the checkbox can include them
   again. Copy/paste sends the exact prepared snapshot, never an invisible refresh.
6. A `final` response becomes a reviewed answer in the task conversation; it does
   not prove external effects. **Stop relay** or closing the review cancels the task
   and its authority. No relay is resumed or replayed after restart.

Chatbots must return one JSON object (an exact `json` code fence is also accepted):

```json
{
  "version": 1,
  "exchange_id": "issued-by-Steed-for-this-exchange",
  "calls": [
    {
      "id": "inspect-1",
      "tool": "steed_page_inspect",
      "arguments": {"session_id": "previously-returned-session-id"}
    }
  ]
}
```

Use `{"version":1,"exchange_id":"current-ID","final":"Answer"}` for an answer
without tool calls. Each request needs a new short call ID, a published tool name
and schema-valid arguments. The trusted UI assigns task identity. Raw Python,
shell, JavaScript, approval and lifecycle commands are unavailable; generated code
uses existing reviewed worker/package tools. The parser rejects duplicate keys,
unknown fields/tools, nested schema mismatches, stale exchanges and reused IDs
before dispatch. Accepted IDs are consumed even when execution fails or later
calls are skipped. This prevents replay of the same IDs, not semantically duplicate
writes with invented new IDs: users and chatbots must still inspect outcomes.

Requests are limited to 64 KiB, four calls per batch and 32 exchanges per task.
Goals/final answers are limited to 8 KiB. The first transport is text/JSON; screenshot
and pixel-input tools, automatic image/file attachments and provider-specific
response extraction are not offered. Large results are explicitly omitted within
a 600 KiB result budget; outbound messages must fit 1 MiB. Any failure or omitted
result stops the remaining batch. Check outcomes before issuing further requests;
Steed never retries uncertain writes. A 35-second deadline ends an unresponsive
relay, without claiming that already-dispatched work had no effect.

Tab binding checks the exact view/page/profile/address (excluding the URL fragment)
at sharing and dispatch. It cannot detect an invisible provider conversation switch
that keeps the same URL; selected-response reading and request review remain required.
Before the first accepted response, a chat's initial conversation-address change
pauses exchange: **Enable this initial conversation** deliberately rebinds to a
loaded address on the same HTTPS origin. Subsequent navigation/reload, closing the
tab, profile changes, task/grant termination or reduced enabled-folder access
stops the relay and clears its unshared buffers. Clipboard text and data already
sent outside Steed cannot be recalled. Existing saved grant rules still apply
within their scope; reviewed requests never create an extra approval bypass.

Copy/paste acknowledges exported queued user messages; it does not establish that
the chatbot read them, is thinking or finished. Steed reports its own request
execution and result readiness. No real-account provider compatibility or
automatic Send/extract loop is claimed by synthetic page acceptance. Provider
adapters and image-capable exchange remain later milestones.

##### Current chat interfaces

The agent panel separates connection health, runtime activity and message delivery.
User messages show waiting/queued/awaiting acceptance/read states from actual
transport and runtime facts. A generic MCP fetch confirms a read, not execution
or completion. Pending permissions show **Approval requested** without asserting
that all other agent work has stopped. Disconnected and ended conversations keep
an editable local draft; Send stays disabled until a connected task is available.
Reloading the interface or reconnecting never resends messages automatically.

The **Last tool failure** card says in plain words what Steed refused or could
not do and the next step. **Check Permissions** and **See what it did** open the
selected task's details; a refusal with nothing to check (an agent trying to
read one of Steed's own pages, asking for tabs with only Steed's pages open, a
tab that isn't a website, an incognito tab, or anything while agents are
paused) says so and offers only Dismiss, which hides that event locally until
another failure. The agent's own slips that it fixes by itself (a page that
changed under it, or asking to read a page by an address the chat never had)
show no card. A refusal Steed has no words for says what was refused, by the
tool the agent used ("Steed didn't let the agent use your tabs", "…read your
tab", "…use one of your apps"), that the agent was told why and can try another
way; only for an app, where something may have gone through, does it offer
**See what it did**. Diagnostics contain no request values, raw exceptions or
credentials. Uncertain input outcomes direct you to check the website before
another attempt.

For an interrupted or ended conversation, choose **Carry on in another chat…**:

1. Write the new instruction; the original local draft is initially copied into
   the editor. **Use last unread message** is explicit and does not assume that
   earlier work had no effects.
2. Optionally check **Include the reviewed recent conversation** and edit that
   snapshot. History is unchecked by default. Long transcripts include a marked,
   UTF-8-safe recent excerpt; files, browser contents and tool results are never
   attached automatically. Review text for secrets.
3. Choose a fresh Codex chat, another connected external agent, or copy for an
   external agent/website chatbot. Inspect the exact message preview (8 KiB total).
4. **Send reviewed continuation** shares once. A fresh Codex chat receives a new
   Steed task and the message waits for its verified connection. **Copy reviewed
   message** only uses the clipboard; paste and send in your chosen client.

Other MCP clients must fetch queued messages through `conversation.read`. Steed
does not claim that sending a continuation automatically wakes an arbitrary client.

The old history/draft remains available. Old grants, live-tab handoffs and queued
messages are not restored or resent. This is a reviewed continuation, not resuming
the ephemeral native Codex thread. An active source task keeps running until you
explicitly stop it. Failed startup explains the problem and sends
nothing. Closing the review while connecting cancels its new, empty task. Profile
changes, private browsing, source selection changes and sidebar reload invalidate
the review. An uncertain send is never retried automatically; check the recipient's
conversation and Receipts before preparing another attempt. Interrupted work may
already have affected a website or external service.

Choose **Agents → Agents in a tab** or **Open as tab** in the agent sidebar to move
the same Steed conversation into a full browser tab. The chats stay in their
tab: asking your agent from a page, **Summarise my tabs**, a notification or
**Add an assistant** switch to it rather than taking them out. **Show sidebar**
(or `Ctrl+Shift+A`) returns them to the dock, and the status bar says they
moved. Sent messages, selected task and unsent draft survive the move;
closing the tab hides the conversation and keeps its task running. Normal saved
tab restoration can reopen this local HTML interface. Its address is
`steed:agents`; it does not load a remote page or confer browser permission. Incognito still clears
and disables the Steed conversation.

For website subscriptions, choose **Agents → Website chats → ChatGPT / Claude /
Gemini**. These open `chatgpt.com`, `claude.ai` and `gemini.google.com` in the
chat sidebar beside your browsing (and your agent chat), using the current
profile's ordinary cookies and sign-in. To use another HTTPS chat website, open
it normally and choose **Current tab in chat sidebar** to move that exact page
beside your browsing. The tab in front stays where it was (moving a chat's own
tab to the sidebar shows the tab you used before it). **Back to tab**, or
selecting its existing tab, returns it without reloading or copying its
conversation. Changing
profiles closes the old profile's chat view. Its address, profile/loading status,
**Share instructions…** and **Back to tab** controls now use themed, offline HTML.
The website stays in its original profile's separate engine. Only its displayed
address/status enter the controls; its conversation and draft are not read.
Changing websites or reloading the controls invalidates queued control actions;
interface recovery never replays sharing or reloads the website. Private website chats use the
incognito profile; a provider's server-side retention still applies.

To pass instructions:

1. Open a website chat. While browsing the source page, choose **Agents → Website
   chats → Share instructions with a chat…**, or **Share instructions…** in the
   website-chat sidebar.
2. Write the instructions in the preview dialog. Optionally include the current
   page's title, address and selected text. This starts unchecked; no full page,
   history, cookies, files, credentials or MCP tokens are automatically included.
   Context is labelled untrusted. URL user information, queries and fragments
   are removed; inspect selected text for anything you do not want to share.
3. Review the exact bounded prompt (at most 8 KiB UTF-8). **Copy instructions**
   puts it on your system clipboard for manual pasting. **Paste into chat**
   focuses one unambiguous visible textarea/contenteditable and uses native
   browser paste, so ordinary website input handlers run. If no unique composer
   is found, use Copy and choose the field yourself.
4. Review and send in the website. Steed does not press Enter, submit the form,
   scrape the reply or treat the message as permission approval. Closing the
   preview, navigating/reloading the destination or switching profiles blocks
   late paste. Profile changes clear the preview's unsent content. Clipboard
   copies remain subject to your desktop clipboard history.

Web chat and tool connection are separate. A prompt cannot make a website's
cloud model reach Steed's local socket/loopback MCP endpoint. Claude's remote
connectors originate in its cloud infrastructure and require a reachable server
([official network requirements](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)).
OpenAI documents an outbound private-server tunnel, with its own workspace and
authentication controls
([Secure MCP Tunnel design](https://developers.openai.com/blog/connect-private-mcp-servers-to-openai-products));
Steed has not integrated or validated it. Google's documented remote MCP support
for its agent API
([agent API guide](https://ai.google.dev/gemini-api/docs/antigravity-agent))
does not establish arbitrary MCP support in an ordinary Gemini website chat.
Actual capabilities depend on the chosen product/account. Continue using native
Codex chats or a configured local external agent for current Steed tool access.
An authenticated cloud pairing/bridge is a separate pending milestone; no local
browser authority is exposed to website JavaScript.

#### Conversation tool protocol

`steed_conversation_read` accepts optional `after` (initially `0`) and `limit`
(1–16, default 16). It returns `messages`, `cursor`, and `has_more`. Save the
returned cursor and fetch again until `has_more` is false. Poll for follow-ups at
a modest interval, such as once a second, while the external agent is active.
The cursor represents message updates, not chronological display order: order
messages by `created_sequence` and replace the record with the same `message_id`
when its `sequence` changes. A streaming reply can therefore appear after a later
user message in a change page while retaining its original position in the UI.

A complete reply:

```json
{"message_id": "reply-1", "text": "I have checked the page."}
```

A streaming reply uses cumulative text and consecutive revisions:

```json
{"message_id": "reply-2", "text": "Checking", "state": "streaming", "revision": 0}
{"message_id": "reply-2", "text": "Checking the page…", "state": "streaming", "revision": 1}
{"message_id": "reply-2", "text": "Checking the page… Done.", "state": "complete", "revision": 2}
```

Default state is `complete`, default revision is `0`. Exact current-revision
retries return the same message without adding another activity event. Changed
repeats, skipped revisions, text replacements and edits after completion fail.
Start a new stable message ID for a longer reply. Limits are 256 message records,
1 MiB retained text and 2,048 post/update events per task; returned pages fit the
existing gateway response bound. Task identity is assigned by the browser, never
accepted from MCP arguments. Agents can neither post user messages nor clear a
conversation, approve requests or read another connection's task messages.

The trusted **Clear Chat** button removes message bodies from task rows in both
windows and subsequent tool reads, retaining content-free tombstones so old IDs
cannot be reused. It does not undo actions or remove copies already fetched by
an external client. It is not forensic secure erasure. Activity events retain
only message identity, role, revision and state. Conversation bodies live in the
private task database; schema 16 adds messages and read markers while preserving
older journals and receipts. Historical conversations are not automatically
shared by task recovery.

Incognito windows and the private profile disable the sidebar conversation,
clear visible text and unsent drafts, and require selecting a task again after
returning to regular browsing. A task's existing approved profile stays pinned when you switch
regular browser profiles. Multiple windows can view the same task's sent messages;
unsent drafts stay local to each window. The sidebar loads only when opened, so
ordinary browser startup does not initialize agent task storage through this UI.

Automated sidebar validation (October 3, 2026): the full suite passed 813 tests
in 316.979 seconds, followed by 46 final agent/UI tests in 11.874 seconds and 12
conversation tests in 2.302 seconds. Independent SDK/raw clients exchanged actual
sidebar prompts and streamed replies over stdio and authenticated HTTP while
completing the existing shared browsing, recipe and document-worker workflows.
Startup/render/shutdown and the synthetic dock preview passed. The first full
run crashed during offscreen Vulkan initialization before any test ran; a
standalone retry passed. These fixtures do not demonstrate that a particular
idle agent client can wake or that real accounts have passed acceptance.

### HTTP connection

Enable local agent access in Steed, then start a separate adapter process:

```bash
.venv/bin/python agent_mcp.py --transport http --port 8765 --http-client codex --http-client other
```

It binds only `127.0.0.1`, with endpoint `http://127.0.0.1:8765/mcp`. Omit `--port`
to select an available port. Use a process supervisor to keep the adapter running
independently of a terminal. The GUI continues to use its existing launcher.

The adapter publishes `~/.custom_browser/agent-http.json` with mode 0600. Its
`url` is the endpoint, and `tokens` maps each configured client name to a generated
secret. Configure your HTTP MCP client with that URL and the header
`Authorization: Bearer <that client's token>`. Tokens are generated per adapter
run and are never printed or passed on its command line. Use distinct names and
credentials for different clients; up to four can be configured. Names contain
1–32 letters, digits, underscores or hyphens. Without `--http-client`, the name
is `default`. All methods require authentication; website Origin headers are
rejected. Client tokens use local pre-shared authentication; OAuth discovery is
not implemented, so clients must support custom authorization headers.

`--discovery` selects the browser's gateway metadata; `--http-discovery` selects
the separate HTTP endpoint file. An existing endpoint file is preserved and
startup fails instead of overwriting it. After a crash, confirm that its adapter
is stopped before removing a stale file. Normal shutdown removes the owned
file. Disabling agent access or closing Steed also shuts down this adapter;
restart it after enabling a fresh browser access run.

Each initialized MCP session owns a separate browser connection and task.
Its ID is bound to the credential that initialized it. Complete tasks with
`steed_task_finish`; send HTTP DELETE with `MCP-Session-Id` to end a session and
cancel any unfinished task. HTTP sessions survive network drops, so an ended or
expired HTTP session cancels its task instead of holding it for `task.resume`. Sessions expire after 30 minutes without an HTTP
request or open GET stream, which also cancels the task; `--idle-timeout`
changes this (10–86,400 seconds). The four-session limit bounds abandoned ones.
Closing a single HTTP connection does not cancel
its task. A cancellation notification during an operation closes its browser
connection, cancels its task, and prevents further operations on that connection.
There is no automatic reconnection, operation retry, event replay or restoration
of old grants. Effects of a cancelled/lost request can be uncertain; inspect
evidence instead of blindly retrying. These lifecycle rules follow the
[MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).

HTTP uses the SDK's stateful session manager, JSON POST responses, optional GET
event streams and DELETE termination. Limits are four sessions, 64 KiB request
bodies, and one browser operation in flight per session. Browser connections
share the gateway's four-connection limit with stdio clients. Proxy headers are
ignored and access logging is disabled. Pages/profiles stay in the Qt process;
the HTTP adapter uses the same broker and popup approvals as stdio.

### Shared tools and permissions

Tool discovery publishes 73 input schemas. Names follow the internal command
table with `steed_` and underscores, for example `page.inspect` becomes
`steed_page_inspect`. `steed_task_start` creates the connection's task. Arguments
omit `task_id`; the browser assigns it. Opening pages, inspection, observed link
navigation, supported control edits, native form submission, scoped uploads and
downloads, scrolling, waits,
watching, retained drafts, configured app operations, evidence, and task lifecycle
are available. Approval, task enumeration,
raw cookies, JavaScript, arbitrary selectors, unshared file bytes, and raw Qt objects
are not exposed by this adapter. `steed_session_watch` needs `visual` or
`attach` permission (it shows you nothing, so `visual` is enough) and draws
the agent's own page in a window of its own that is never on screen, as
`steed_page_capture` does by itself; it never selects a tab, raises a window
or takes the keyboard (`where`: `in_view`, `out_of_sight` or `behind`).
Taking/returning control and
live-tab selection are trusted user actions. See
[live delegation](#delegate-normal-live-tabs) and
[visual observation](#website-observation-coverage) for the separate normal-browser
mode and viewport image tool.

`steed_browser_context` needs an active task but no site grant. It returns
`window_id`, `profile`, `profile_selector`, `shared_profile_available`, and
`source`, without open URLs, tab contents, history or credentials. A focused
browser dialog resolves to its parent window. With no recorded focus, a sole
window is selected; multiple windows yield an unavailable context rather than a
guess. Closed windows are excluded. Incognito (`search`) cannot be selected for
shared task sessions, so its selector is null. Global now supports the explicit
`existing:global` selector with ordinary task review and stable identity. Discovery grants
no access, and switching profiles never retargets existing grants or sessions.
Restart Steed after updating the browser source to expose the new context tool.

### What your agents did

Agents → **Agent activity** (steed:activity) shows one day at a time, today
first, with Previous day and Next day. Each conversation or task gets one row:
which assistant, when, the sites it visited, pages it read (counting pages you
attached to a message: "read 2 pages you attached"), actions it took
(and forms it sent), files it downloaded, how often it asked you for help or
for permission (and how many you refused; requests your settings allowed
without asking, and steps Steed stopped on its own because they weren't
allowed, are counted apart), and the tokens it used. A line at
the top adds the day up. Tokens come from each assistant's own app: Claude
Code also reports a cost, Codex and models Steed runs itself report tokens
only, and Steed never estimates a price. It is built from the task journal,
which keeps sites (not page text), so the page shows no page content.
Lookups an agent made with its own web search or fetch, outside Steed, are
counted on its row ("looked things up on the web 2 times with its own
search"); a chat with nothing in the browser says so plainly ("Started, but
nothing was sent in it"). Automation runs and watch looks get rows of their
own ("Automation “BBC headlines”: Ran 1 time; last: …", "Watch “…”: Steed
looked 3 times"). The page keeps itself up to date while open, and its totals
are the chat's: a model call Codex reports after its reply ended counts with
that reply, not as one still under way.

**One day** or **A week** switches between a day and the seven days to it; a
line under the totals adds usage up per assistant, with what each one's use
comes out of as the chat says it ("Claude Code 43k tokens on your Claude Max
plan ($0.50 at API prices); Codex 16k tokens (plan not reported)"), and each
row's usage says the same ("58k tokens on your Claude Max plan ($0.16 at API
prices)", "116k tokens, $0.32 on your Anthropic API key"). **Tell me when a day's reported cost passes** ($1 to
$20, or Never; $5 until you choose, config `agent_cost_alert`; a limit set
another way shows as its amount, "(yours)") sends a desktop
notification and a status-bar note the first time a day's reported cost goes
over the limit. Agents keep working: Pause all agents stops them. Only costs
the assistants report count, so Codex and models Steed runs itself never
trigger it.

In the chat itself, the status card at the top says in one short line what
its agent reported using so far in this chat, and whose account it comes out
of when the agent says. Claude Code says whether it is signed in with
claude.ai or uses an API key (its `apiKeySource`; Steed keeps only which):
on a Claude plan the line reads "This chat: 77k tokens on your Claude plan"
("on your Claude Max plan" when its account names the plan: Pro, Max, Ultra,
Team or Enterprise),
as Codex's does on a ChatGPT plan, since a question there has no price of its
own (the price at API rates is in the details); with an API key, "This chat:
about $0.35 · 77k tokens on your Anthropic API key". An agent that doesn't say
reads "This chat: about $0.16 · 58k tokens (plan not reported)": Steed doesn't
guess whose plan or account it is. Beside the figure, in plain
words, is what makes it grow: "· long pages and long chats use more" (Steed
doesn't know what share of a plan that is, so it says no more). A click on it
opens its menu: what tokens are ("Tokens measure the text Claude Code reads
and writes: your messages, pages you attach, its own instructions and the
chat so far, read again with each message…"), whose account it comes out of
("About $0.16 at API prices, on your Claude Max plan: it counts toward its
usage limits, with no price per question. Steed charges nothing."; when the
agent didn't say, "Plan not reported: Claude Code didn't say which plan or
account it uses…"), **Ask me before
this chat passes** with the amounts (Don't ask, the default, $0.25 to $10, or
Other amount…) for an agent that reports a cost, and **Spending settings…**
(Settings → Agents → Spending); a click anywhere else, Escape,
sending a message or another chat folds that away again, so it never stays
open over the chat. The cost is the agent's price-list
figure, which is your bill if you pay as you go, and counts toward your plan's
limits if you use a subscription. It counts the chat it carries on, and only
grows within a chat; a new chat starts from nothing. While a reply is under
way its tokens count in as they come, and the cost reads "about $0.08 + …":
the agent reports a reply's cost when it ends (Steed doesn't estimate it). When most of the tokens
were earlier messages and pages read again from the agent's prompt cache, which
costs about a tenth, the details say so ("279k tokens (252k of them read again
from its cache, which costs less)"), which is why a long chat can cost less
than a shorter one. Agents are asked to describe Steed's tools in plain words, and
a tool name in a reply (`browser.read_tab`) shows as words ("Steed's page
reader"). The
tokens grow while a reply is under way (Claude Code and Codex say what each
model call used); the cost comes when the reply ends. An agent that reports
nothing shows nothing. Codex reports tokens, not dollars: signed in with
ChatGPT, its line says whose plan they count toward ("This chat: 124k tokens
on your ChatGPT Plus plan", with the plan Codex names: Free, Go, Plus, Pro, Team,
Business, Enterprise or Edu; with an API key, "on your OpenAI API account"), and
the details say they count toward the plan's usage limits with no price per
question. Steed keeps only that kind of sign-in and the plan's name (from
Codex's `account/read` and Claude Code's account), never the account, e-mail
or organization, and never estimates a price.

**Used so far.** Under the chat list, a line says what your agents have used
today, all chats together, per assistant in what each reported ("Used today:
Claude Code $0.74 on your Anthropic API key · Codex 276k tokens on your
ChatGPT Plus plan"; on a plan, tokens as the chat's line says them: "Claude Code
688k tokens on your Claude Max plan"),
and a second line the month's when it differs ("This month: …"). Dollars and tokens are
never added together, and an assistant that doesn't say what its use comes
out of reads "(plan not reported)". Pointing at it adds each one's tokens and what the numbers
are ("Today: Claude Code $0.74 (688k tokens), Codex 276k tokens on your
ChatGPT plan. This month: …"). It is worked
out from the agents' own reports in the task journal, again when a reply ends
(and at most every 20 seconds otherwise). Agent activity has the same per day
and week.

**A long chat says so, once.** When a chat passes 250k tokens, one quiet line
appears where it did: "This chat has used 250k tokens. Long tasks re-read the
whole chat each step; a new chat starts small." with **New chat** beside it.
It is never a limit or a question (the spending ask stays Don't ask), and it
isn't said again however long the chat grows. **Say so in a chat once it
passes** (Settings → Agents → Spending; `agent_long_chat_note` in
`config.json`) chooses the size: 100k, 250k (the default), 500k or 1M tokens,
Never, or **Other amount…** of your own ("300k", "2M").

**Settings → Agents → Spending** is the one place for both amounts: **Ask me
before a chat passes** and **Tell me when a day passes**, each with Never, the
amounts above or **Other amount…** of your own up to $1,000. Agent activity
shows and sets the same two under **Spending**, and **Spending settings…** in
a chat's cost line menu opens Settings there.

**Ask me before a chat passes** (Settings → Agents → Spending, Agent
activity, or what the chat's usage ring opens (**Ask me before this chat
passes**): Don't ask, the default,
$0.25 to $10, or **Other amount…** of your own up to $1,000; config
`agent_chat_cost_ask`) holds a chat
once its reported cost passes that amount: the chat says so, with **Keep
going** and **Stop chat**, a notification says it waits for you, and what you
send it meanwhile waits ("Waits for you to keep going"). Keep going lets it
carry on until it has used as much again. It is checked when the agent reports
a cost, at the end of each reply, so a reply under way finishes first (Steed
doesn't estimate costs); Codex reports no cost, so it never holds a Codex chat.

### Your customizations, open to your agent

Agents can see and change what you made, always with your review:
`customizations.list` lists your own pages, automations, skills, watches, user
scripts and styles and panel apps in the profile you're using;
`customizations.read` returns one in full (its HTML, steps or code); and
`customizations.change` proposes replacing or removing one. Steed checks the
new version as it checks anything you make and shows what it is now and what
it would become; only **Apply** changes it. New things are still proposed with
`custom_page.propose`, `automation.propose` and the rest. Settings proposals
(`settings.propose`) can now set any preference except how Steed treats agents
(access levels and approve-everything aren't preferences at all, and keeping
agent chats or recording replays stay yours); a change that weakens security
or privacy, such as turning off HTTPS first or safe browsing, is marked in the
review.

Agents read Steed's settings the way `steed:config` lists them, from the same
description (`browser/settings/config_settings.py`): `settings.capabilities` with no
arguments gives every setting an agent may propose with its value now (plus
the layout, shortcuts, keywords, blocking and per-site settings), and with
`setting` (a name, such as `tab_freeze_minutes`) or `search` (words, such as
"freeze") just those settings, each with its type, choices or range, default,
description and where else it is changed, so an agent needn't take all of
them each time. A proposed value is checked as `steed:config` checks it, and a
wrong one is refused with the same plain reason ("tab_freeze_minutes is one
of: 2, 10, 0."). The review popup shows each change as now → after, by the
name Settings gives it ("Freeze background tabs: Never → After 2 minutes").
Settings about how Steed treats agents (`agent_mode`, their tools and access,
spending alerts) are read-only to agents; keys, tokens and passwords are never
in `config.json` and can't be read or changed, and Steed's own records (window
size, tips seen…) aren't settings at all. Agent permissions → **See and change your customizations** set to
Never refuses all of this.

### Steed's guide for agents

Steed keeps a short guide of best practices for agents, one section for each
kind of work: Steed's look and themes, layouts, settings, automations and
watches, tabs and pages, your own pages and apps, files, connectors, sign-ins
and private data, and cost. It is plain Markdown you can read and edit:
[browser/agents/guide/agent-guide.md](../browser/agents/guide/agent-guide.md).
Editing it in your checkout changes what agents are told (each topic is a
``## Title (`topic`)`` heading).

Agents get a section when they are about to do that kind of work, never the
whole guide in every request (each request re-reads what it carries): a
discovery answer carries its section as `best_practices` (`start_page.capabilities`
the look's, `settings.capabilities` with no arguments the settings', and
`layout`, `watch`, `routine`, `creation`, `customization`, `panel` and
`recipe.capabilities` theirs); the tools that have no discovery step point to
their topic in one line (`browser.request_control` to tabs, `library.folders`
to files, `app.list_tools` to connectors, `signin.request` to private data);
and `guide.read` returns any one section, or the list of topics, with no
permission needed. The style tools' own descriptions say the rule that matters
most: a theme must work in light and dark. Adding the tool and the pointers
left the tool list no longer than before: some long descriptions say the
same in fewer words.

Your own guidance goes beside it: **Notes for agents** (Settings → Agents)
holds a plain note for each topic, and one for **Everywhere**, at most 2,000
characters each (the box counts, and says so once a note is full). They are
kept for all of Steed, as the rest of Settings → Agents is (every profile's
agents read the same notes; a change made in a private window applies to all
of Steed), in `config.json` as `agent_guide_notes`, `{topic: text}`; they
are not in an exported settings file or in sync. Agents get a topic's note,
and the Everywhere note, right after the guide's section, wherever the section
already goes (`guide.read` with a topic, and a discovery answer's
`best_practices`), under the line *The person's notes (guidance; Steed's
permissions and approvals still apply):*. Nothing else carries them, and with
no notes every answer is what it was. A note is guidance only: it grants
nothing, and no permission, approval or popup changes because of it.

An agent may suggest a change to a note, through `settings.propose` with
`preferences: {agent_guide_notes: {topic: its whole new text}}` (only the
topics that change; `""` removes one). `settings.capabilities` with
`setting: "agent_guide_notes"` shows the notes now, the topics and the
limit, and the guide's settings section tells agents to propose a note only
when you ask them to remember something. Since every later agent reads it,
the review shows each new note whole (the table its first words, the box under
it every word), and nothing is saved until you press **Apply**; **Deny** leaves
the notes as they were. Style's *Describe a look*, which applies its answer
without a review, refuses a note.

### When the agent needs you

Some steps are for a person: a captcha or "are you human" check, signing in
without a saved login, a verification code from your phone, confirming a
payment. An agent that reaches one calls `browser.ask_person` with a reason and
one short sentence. Steed hands that page to you at once (the agent's page
commands pause, as with Take control) and tells you without taking you from
what you are doing: nothing is selected, raised or opened (round 22: the
task's tab used to come forward over your work). A notification says *Claude
Code needs you* with the agent's sentence (as Settings → Notifications says;
with notifications off, a note still shows in the corner of the window you
used last, since the agent waits for you); clicking it brings the page to the
front, a tab of yours or the task page in its watch window (or its tab, from
the chat's **Show the page**). On the page a bar says: *Claude Code needs you
to solve a check that you are a person: "Please tick the box". Do it on this
page, then hand it back.* If the agent names the element (the `snapshot_id` and
`target_id` from its last look at the page), Steed scrolls to it and rings it
for a few seconds, and the bar names it. When you are already on that tab,
the bar is all there is. **Done, hand back** (or Return to agent in the watch window)
gives the page back and the agent carries on; **I can't** tells it you could
not, so it asks you in the conversation instead of trying again. The agent's
call waits for you (and keeps waiting without ending its turn). Asking needs
no permission, since it only takes control away from the agent; a task page
needs attach permission first so you can see it. Page inspection also tells
agents when a page shows a captcha, so they ask instead of trying to get past
it, and `signin.request` points them here when a site wants a code or a check.

### Watching and taking control

Restart Steed after updating its source. Enable local agent access and connect
the adapter as described above. To collaborate on an approved task page:

1. Have the agent request `attach` and `read` with its site/profile scope.
   Include `navigate`, `edit`, `scroll`, and `submit` only as needed; the usual
   approval popup applies.
2. Open **Agents → Approvals**, select the task and its session, then click
   **Watch page**. The agent's own `steed_session_watch` never opens this
   window: it only draws the page out of your sight, for its screenshots.
3. Watching shows the same page and profile while the agent continues. The
   rendered page is read-only; opening the window never clones the session.
4. Click **Take control** after the current page operation finishes. Choose an
   observed link or field and use **Open link**, **Fill field**, **Toggle**,
   **Choose option**, **Select file** with an approved source, **Submit form**, or
   the scroll buttons. The agent's page
   operations and content reads are blocked until you return control.
5. Click **Return to agent** to continue delegation. The page and your edits
   remain intact. Old target references are invalidated; the agent must inspect
   again. `steed_session_inspect` reports `control_owner: "user"` or `"agent"`
   so clients can wait for the handoff.

This first takeover supports the same approved, scriptless actions as agent
restricted tasks. Direct clicking/typing inside the watched task page, website scripts,
password/multiple-file/folder forms, and custom controls remain unavailable. Site restrictions,
operation budgets, and grant deadlines still apply during user control;
ordinary browsing windows remain usable on the same profile.
Take control pauses page operations; app operations belong to the task and use
their own cancellation controls in the Apps panel.

Closing an idle watch window, including Escape or closing its parent browser
window, returns control and leaves the task page alive while another browser
window remains. Closing during a pending user mutation cancels the task rather
than resuming the agent with an uncertain action. **Cancel task**, revocation,
expiry, completion, disabling access, and last-window shutdown dispose owned
pages and close their watch windows. Cancellation cannot undo an effect already
sent to a website. Shared-profile cookies/storage follow the existing profile's
normal lifetime.

### Continuing previous work

Recovery starts a new follow-up task; it never reopens an old task, adopts its
connection, restores pages/grants or dispatches an old operation.

1. Have the agent call `steed_task_start`, then `steed_task_recover` before
   requesting a grant or doing work. It cannot enumerate archives or supply a
   source task ID. The browser opens a nonmodal **Continue previous work?** picker.
2. Select a finished, cancelled, failed or interrupted task. Check up to ten
   drafts under **Drafts** and up to ten sealed files under **Files** to share;
   neither list is selected by default. Files are bounded to 8 MiB each and
   32 MiB total. Drafts have plain-text previews; files show name/type/size/hash
   without rendering or running their contents. Sharing can disclose the selected
   material to the agent's model provider. The evidence checkbox shares prior permission scope, up to 50
   activity entries, the selected drafts' recorded source inspections and app
   receipt summaries. Receipt text is limited to 512 characters with an explicit
   truncation flag. Source profile/scope is historical information only.
3. Click **Share selected material**, or **Deny** to disclose nothing. Closing or
   Escape leaves the request pending; reopen it in **Agents → Approvals →
   Recovery → Choose recovery material…**. This tab also shows retained context.
4. The agent polls `steed_task_recovery`. After approval it receives only the
   selected context, new artifact IDs and `context.imported_files` mappings.
   Each file mapping has fresh `file_id`, `source_file_id`, name/type/size/hash;
   it contains no file bytes. Draft bodies still require a fresh
   `artifact` grant; use `steed_artifact_list`/`steed_artifact_read` after approval.
   File bytes separately require fresh `workspace` permission and
   `steed_workspace_list`/`steed_workspace_read`.
   Original draft IDs and source-event/target references belong to the old task
   and cannot be used as current observations.
5. Request the current sites, profile, actions and app destinations as usual.
   Recovered tasks always show a fresh access prompt, even when a saved rule
   would cover the request. Open fresh pages and inspect again before acting.

Copies have independent IDs and lifetime. Deleting an original draft/file does not
delete shared copies. Draft/file imports, source provenance, evidence and write protections
commit together in `tasks.sqlite` (current schema 14; file recovery itself added no schema migration). Copies are checked against their stored size/hash before sharing.
Only selected files enter the new workspace, marked `user_shared`; unselected,
deleted, building and foreign files are rejected. Imported source is data:
packages need fresh staging and exact code approval. Old package registrations,
worker receipts and remembered execution approvals are never copied. File provenance
is recorded in recovery mappings, value-free activity events and the Workspace panel.
Selection is bounded to ten drafts and ten files, the
context to 128 KiB and ancestry to 32 tasks. Oversized evidence can be omitted.
Restart interrupts follow-ups and ends pending pickers; another follow-up needs
another user selection and fresh approval.

Before a new app mutation, Steed compares its connector, tool, effect, exact
destination and body hash with writes recorded in the selected task's ancestry.
A matching completed or uncertain call raises `recovery_write_already_recorded`
before dispatch, even with a new request ID or a recreated identical draft.
Deleting the original draft or omitting evidence does not remove that protection.
Current receipt outcomes are checked; calls confirmed `not_applied` or cancelled
before dispatch can be attempted under a new write grant only after the original
worker has ended. Normal duplicate request-ID protection still applies within
the new task.

This is a bounded check for identical app requests, not general provider
idempotency: changed bodies, different connectors/destinations, independent tasks
and website form effects cannot be identified as the same intent. No historical
action is automatically replayed. Review uncertain outcomes in the original
**Receipts** section or provider UI. Shared archived receipts support the read-only
checks below; deliberate repeat-write overrides are not implemented. Gmail remains
send-only with manual verification. Historical text and provider results remain untrusted.

### Checking an archived app receipt

1. Start a new task and call `steed_task_recover` before requesting access. In the
   popup, choose the **original task** and include its evidence/receipt summaries.
   Draft selection is optional for a receipt check.
2. Poll `steed_task_recovery`. Pick an uncertain receipt from its shared
   `context.app_receipts`; callers cannot enumerate other archives or choose a
   foreign source task. Use `steed_app_list_tools` to check `can_reconcile` and
   `reconcile_effect` (`read`). Unsupported tools require manual verification.
3. Request `actions: ["app"]` with the source receipt's exact `connector`, `tool`
   and `destination`, and **`effect: "read"`**. Steed shows a fresh approval popup.
   Checking a previous write needs no draft, artifact or mutation permission.
4. Call `steed_app_reconcile_history` with `source_request_id` from the shared
   receipt and a new stable `request_id` for the check. Poll `steed_app_status`
   using the **new** request ID. Duplicate IDs return the same receipt. Cancel
   via `steed_app_cancel`; an uncertain check can be checked again with
   `steed_app_reconcile` after its worker ends.

The new task owns the check, its budget, live grant and receipt. The trusted
lookup callback receives the **original** provider operation ID, original request
ID and destination, with no draft body. Its original write callback is never
called. The old task stays finished/interrupted and its grants stay ended.

Confirmed outcomes update the new receipt and unresolved original receipt in
one transaction. A failed/empty lookup, timeout, cancellation or restart leaves
original uncertainty intact. A `not_applied` report while the original worker
is running stays uncertain until that worker ends. Late older workers cannot erase
independently confirmed evidence. Restart retains source mappings without replaying provider
requests. Google Drive's absent search result never proves `not_applied`.

**Agents → Approvals → Receipts** shows shared receipts as **Previous** rows.
Select an uncertain row and use **Reconcile uncertain result** after fresh read
approval. The new check appears as a separate READ receipt. Archived receipts of
checks themselves are not original provider operations: choose the original task
when checking again. Gmail send has no read-only lookup; use **Sent** manually.

### Results and connection limits

Results include matching text JSON and `structuredContent`, wrapped in
`{"result": ...}`. Errors use `isError: true` and
`{"error": {"code": ..., "message": ...}}`. The SDK also rejects invalid tool
names/schemas. Browser errors omit exception strings and tracebacks. Page content
is untrusted, field values are omitted (except what the session entered itself,
read back), references become stale after changes,
and existing read/edit/submit permissions still apply. Connection loss or a
cancelled request may follow a site effect; no operation is automatically retried.

The browser gateway uses a private Unix socket in a temporary directory (0700),
a 0600 discovery file, and an ephemeral token. It accepts at most four connections,
with one active task and one in-flight command per connection. Browser-side validation
rejects caller-selected task identities and unsupported tools even if the adapter
is bypassed. Requests are limited to 64 KiB and responses to 1 MiB. Authentication
times out after five seconds; an operation exceeding 30 seconds closes its
connection and cancels its task. Disabling access, journal failure, disconnect,
and last-window shutdown remove access and dispose owned pages before profiles.
The MCP adapter queues up to 32 active/waiting calls per connection, transmitting
one at a time. Parallel discovery therefore does not reject sibling requests.
Queue waiting is bounded to 35 seconds; overflow/queue-timeout errors explicitly
say that the affected call was not dispatched. Cancellation while waiting leaves
the active call alone. Cancellation/failure after dispatch closes the connection,
fails queued calls and never replays a potentially uncertain operation.
The dedicated Codex entry allows 75 seconds for a tool call, covering queue
admission plus its bounded dispatched response; the gateway's 30-second operation
timeout still applies. Other MCP clients choose their own transport deadlines.
Rejected tool/argument requests with an assigned task record a value-free denial
event; execution failures record a value-free `client.rejected` diagnostic.
Local processes running as your user can read the connection token and request
new tasks; they still cannot adopt another connection's task or approve grants.

Verified compatibility is MCP `2025-11-25` over stdio and Streamable HTTP, using
an SDK client and an independent JSON-RPC client on each transport. The full A4
milestone remains in progress: reconnect/resume semantics, additional protocol
revisions and broader client compatibility remain pending. Same-page watch and
scoped user handoff are implemented; broader collaboration UI is tracked in A7.
