# Using Steed

Everyday browsing: the welcome tour, New Tab and bookmarks, tabs, profiles, passwords, cookies, downloads and the rest. [Documentation index](README.md).

## Welcome, New Tab and bookmarks

Fresh installations start in **Global**, with no automatically created Default
profile. Existing Default data remains an ordinary profile you can rename or
archive through Profile; it is not deleted. Older Default startup selections
become Global, while other explicitly selected profiles are preserved.

`steed:welcome` is a short tour in four steps, shown as four dots at the top
(the current one longer, in the accent; each a link back), one large choice
a screen with a one-sentence intro, sliding sideways from one screen to the
next (back slides the other way; an answer leaves the screen where it is):
how Steed looks (a personality first: **Steed's own**, **Calm**, **Bold**,
**Minimal** or **Rich**, each card drawn in its own look, beside a small live
browser in the page's colours whose tabs take turns; a choice applies at
once, so the page, Steed's other pages and the bars take it on as you pick,
and Style → Personality has every part of it one by one; then New Tab's
photo or colour background, marked **Chosen**, and a **Liquid glass**
switch, beside the same preview), four quick questions,
one a screen, bringing
your bookmarks, history and passwords from another browser (or from a
bookmarks file you exported: **Import a bookmarks file…**), and bringing an
assistant, or not: Steed works fully without one (**What asks first?** opens
what it asks before doing). A coding agent already on this computer is a
card of its own, **Connect Codex** or **Connect Claude Code**: it starts a
chat with it in the sidebar at once and ends Welcome (New Tab in its place);
that chat opens on a short handshake, the agent's mark and Steed's joined by
a line that runs while it connects, then one question to start with (**What
can you do in Steed?**). Five more cards (on this computer, with your API
key, a coding agent, a chatbot website, a cloud agent) open each setup
directly, and **Set up later** starts browsing without one. **A coding
agent** picks Codex or Claude Code for the sidebar's chats, whichever is
installed (asking which when both are); **Use another agent…** there adds any
other agent by its name and the command that starts it. Every
step can be skipped: **I'll explore myself**, beside the dots on every
screen, starts browsing with Steed's defaults; *Your things* ends with **Start
browsing**, so the agent step is a choice after it (**Next: an assistant
(optional)**); and Settings → All pages → Welcome takes it again. A
step's own buttons (Next, Start browsing) stay at the foot of the window
when the step is longer than it, so none is below the fold.

The questions are optional, each on its own screen ("Question 2 of 4") with
its answers as cards: a line picture, the answer, and what it sets in a few
words. Each answer sets a few defaults at once and says all of them under
the cards (all can be changed later):

| Question | Answer | Sets |
|---|---|---|
| How often do you use AI? | Every day | Agents menu first (in the menu bar and the ☰ menu), New Tab errands, agent notifications |
| | Now and then | Agents menu in its place, New Tab errands, agent notifications |
| | Rarely | No New Tab errands (your top sites stay), no agent notifications |
| | Never: a plain browser | Agent features off (Settings → Agents → Agent features): no Agents menu, agent sidebar, errands or agent notifications; Welcome's last step then says how to bring them back instead of offering assistants |
| More features, or lighter on memory? | Everything on | Memory: Performance, every effect, tab previews |
| | Balanced | Memory: Balanced, every effect, tab previews |
| | Light on memory | Memory: Memory saver, fewer effects, no tab previews |
| How should Steed tell you things? | On my desktop / Only inside Steed / Only when it needs me / Not at all | [Notifications](#notifications) |
| Block ads and trackers? | Block most | Ad blocking on, and EasyList, EasyPrivacy and uBlock Origin's lists downloaded at once |
| | Only the main networks | Ad blocking on with Steed's starter list (the default) |
| | Don't block | Ad blocking off |

Blocking is on from the start either way; the answers say so, and that video
ads a site plays from its own servers (YouTube's) still show. Tools → Ad
blocking takes rules of your own as well.

The answers are kept in `config.json` as `welcome_answers`. After that,
Steed teaches as you go: the first time you reach the address bar, a website,
a New Tab or the agent sidebar, a small tip says one useful thing, once
("Got it", or it fades after a while; never twice, never over the tour). The
agent sidebar's tip sits on the page beside the panel, by its message box,
never over the chat. When so many tabs are open along the top that their
titles are cut to a word or so (about ten in a 1280-pixel window), a bar
above the page (which makes room for it, so it covers nothing) offers **Put
tabs on the side**, where titles fit, or groups (right-click a tab); **Not
now** leaves the tabs as they are, and it is not offered again.

Steed starts calm: New Tab has one button in its corner, **Customize** (Steed's
menus are the toolbar's ☰, the same on every page); Customize shows the
background as three pictures (photo, colour,
your image) and what goes with the one chosen, with the rest under *More
options*; the agent sidebar shows one way to start (others under *Other ways
to start*); Settings shows each explanation as one quiet line, the rest
behind a quiet **ⓘ** at the end of the line (a click: pointing at a setting
never changes the page, so nothing moves under the pointer); rarely used
fields wait behind a grey **More options** disclosure. **Settings → All pages** lists every
Steed page as a site map: the six you open most from Settings first (**Most
used**: History, Bookmarks, Downloads, Passwords, Style and Ad blocking until
you have opened some), then every page grouped (browsing, import and sync,
privacy and security, look, agents, more), each with an icon in its group's
colour, a click away. Import and sync holds Import, Sync, Export settings and
Import settings, and Browsing holds Sessions and Session history, so searching
Settings for "sync", "export" or "sessions" finds them.
`steed:newtab` is both the initial Home and New Tab address. Change them separately
in **Tools → Settings**; Home uses the first setting, while Ctrl+T uses the
second. Saved sessions continue to restore normally. The earlier double-colon
spellings are accepted as aliases; the address bar shows one colon. On New Tab
itself the address bar is empty, ready to type in, as in Chrome and Firefox.
Other browsers' settings addresses (`about:preferences`, `chrome://settings`)
open Steed's Settings with its search box ready (in the Settings tab when
there is one); every setting can be found there by its words. `about:config`
opens `steed:config`, every setting Steed keeps by its name, for advanced use
(see [Configuration](configuration.md)). A typed `data:` or `view-source:` address opens as typed, spaces and
all, as in Chrome (never searched, nor sent ahead as suggestions).

Open **Tools → Customize → Customize New Tab**, or click Customize on a built-in page:

- Check and drag sections to choose their presence and order: search, local
  background image, bookmarks, recently closed tabs, recent visits and news.
  Minimal page hides the heading/header/footer, allowing just a search bar.
- Choose a local image; Steed resizes and copies it, so moving the original file
  does not break the page. Input is bounded to 8 MB/32 megapixels and the saved
  PNG to 2 MB.
- News is optional. Enable News and save an RSS/Atom address to fetch it when
  the page opens. Feeds receive no browser cookies or stored authentication;
  redirects are not followed. Requests time out after ten seconds, responses
  are limited to 2 MB/20 entries, and the in-memory cache lasts ten minutes.
  Refresh retries explicitly. Removing News or its address stops future reads.
  Feed updates change only the news card, preserving search drafts and scroll.
- The **Custom HTML** tab edits either New Tab or Welcome. Check Replace to
  use your source, or import a UTF-8 HTML file; uncheck to restore the built-in
  page. Both pages save together. The copied source is limited to 256 KB.
  Inline CSS/JavaScript and embedded data/blob images work. External resources
  cannot be loaded directly; ordinary links and HTTP(S) search-form navigation
  still work. Tools → Customize → Customize New Tab remains available even when your
  replacement has no Customize link.
- For dashboards, a custom page can ask Steed for data with `fetch()`:
  `steed://newtab/api/fetch?url=<encoded https address>` (web data, no cookies,
  2 MB, 15 s), `/api/tabs`, `/api/history` (latest 200) and `/api/bookmarks`
  (on the Welcome page use `steed://welcome/api/…`). Each follows **Agents →
  Agent permissions** (`steed:access`) → Local pages: Never (default),
  Ask (a question the first time each session; "Always allow" saves it) or
  Always. Refused requests answer `{"error": "denied"}`. Only the start page
  itself can call these addresses; websites cannot.

### Panel apps (`steed:apps`)

Small apps of your own — notes, a feed reader, a tracker, a dashboard — shown in
the **App panel** beside the page (**View → Appearance → App panel**). Each is one HTML page
with its own CSS and JavaScript (up to 256 KB), kept per profile (up to 12).

- **steed:apps** (or **Manage…** in the panel): **New app** starts from an
  example with a clock, notes and your open tabs; edit the HTML, **Save** or
  **Save and open**; **Import HTML…** adds a file; **Delete** removes an app's
  HTML (data it stored stays in the profile's site data).
- Each app runs at its own `steed://app-<id>/` address, so apps keep separate
  local storage. They cannot load web resources directly; like custom New Tab
  pages they ask Steed with `fetch("steed://" + location.host + "/api/fetch?url=…")`
  (no cookies), `/api/tabs`, `/api/history` and `/api/bookmarks`, under the
  Local pages access settings below. An Ask answer applies to that app only.
- Links and pop-ups an app opens go to normal tabs; the panel itself stays on
  its app. Websites cannot load or call app addresses. Panel apps are off in
  incognito, and the panel follows the window's profile.

### Agent permissions (`steed:access`)

One place to choose how much agents and your own pages may do, from the top:

- **How much agents ask first** (also in Settings → Agents): **Always ask**,
  **Read public sites** (the default: reading public websites in an agent's
  own window, without your sign-ins, doesn't ask; your own tabs, buttons, forms,
  sign-ins and downloads ask), **Read everything** (reading doesn't ask, your
  open tabs too) or **YOLO** (nothing asks; confirmed once in plain words).
  See [agents](agents.md) for what each covers.
- **Sites with their own rule**: Ask every time, Don't ask, Never or Follow
  the mode, before the mode. Add a site, change or remove one; the starter
  list (banking, payments, health, email and password sites, which ask every
  time) is folded under one line, with **Remove the starter list**. The site
  icon's **Agents on this site** and a popup's **Always on this site** /
  **Never on this site** change the same list.
- **What each kind of thing may do** (Agents, default Ask): presets —
  **Nothing**, **Ask** and **Everything** — over capabilities, each Never, Ask
  or Always (changing one shows the area as Custom): read and browse pages;
  type, click and submit; screenshots and mouse/keyboard; files and downloads;
  run generated code; connected apps; your signed-in profiles. A request
  needing any Never capability is refused with the reason, in every mode; Ask
  follows the mode; one needing only Always capabilities is approved without a
  prompt (public sites and Downloads only), except in Always ask. Settings apply
  to new requests.
- **Local pages** (default Nothing): web data, open tabs, history and bookmarks
  for your custom New Tab and Welcome pages and panel apps, as above.

Ctrl+D, or the star at the end of the address bar, saves an HTTP(S) page at
once, as Chrome's and Firefox's star does: the star fills, swelling a little
and settling back (200 ms; it just fills with Motion: Minimal), and a small
glass popover under it (**Bookmark added**, 280 px, as tall as what it
holds, with the card padding all round) has its name and
**Folder (optional)** to change (Enter in either saves, as in Firefox),
**Done**, and **Remove** to take it away again; Escape keeps it. The star is
filled on pages you have bookmarked
(click it for the same popover, **Edit bookmark**), also when the site sent you on from the bookmarked address
(a bookmark of theguardian.com that lands on /international). A page Steed
can't keep as it is opens the full editor, with its address. **Bookmarks and history →
Manage bookmarks** shows your folders on the left, as in Chrome (All
bookmarks, each folder with a folder inside another under it, then Other
bookmarks (those in no folder),
each with how many bookmarks it holds) and the chosen folder's bookmarks
beside them, each with its site's icon and its address under its name (a
chevron opens or closes a folder); it searches names/addresses/folders,
moves a bookmark into a folder when you drag it onto one (or with its
right-click **Move to folder**), and edits names,
addresses and folder labels while preserving bookmark IDs. Type a new folder name
when saving/editing; an empty folder means Other bookmarks. Changes from another window
refresh the manager. New Tab shows the first 24 bookmarks with **Manage all**.

**Bookmarks bar.** It shows your
bookmarks under the toolbar in every window, in the order you keep them; a
folder is one button that opens its bookmarks, and what does not fit goes
under **»**. As in Chrome, a click opens a bookmark in the current tab, a
middle-click or `Ctrl`+click in a new tab behind it at the end of the strip
(with `Shift` too, in front), and `Shift`+click in a new window: on the bar,
in its folders' menus and in the bookmark manager (where a single click
selects, so `Shift`+`Enter` or `Shift`+double-click opens a new window, and
right-click offers Open in new tab and Open in new window). When it shows is
yours to choose, as in Firefox: View → **Bookmarks bar** (or a right-click on
the bar) offers **Always show bookmarks bar** (`Ctrl+Shift+B` turns it on
and off), **Show bookmarks bar on New Tab only** and **Never show bookmarks
bar**, and every window follows, incognito ones too. Until you choose, it
shows on New Tab pages only (as in Chrome and Firefox), so you can find it;
empty, it says "Press Ctrl+D to bookmark a page" (its tooltip says how to
show it on every page) and offers **Import bookmarks…**. An import that
brings bookmarks in (from another browser, a bookmarks file or the manager's
Import…) shows it on every page, until you have chosen yourself: a choice
you made stays, whatever is imported.
Incognito and private profile windows show the bookmarks of the profile they
were opened from, to open there, and a bookmark you add there (Ctrl+D or the
star) is saved to that profile ("Saved to Global's bookmarks"), as Firefox
keeps bookmarks made in private windows; neither keeps any of its own.
Press **Ctrl+Shift+O** to open the manager directly.
Type in its search field and press **Enter** to open the first matching bookmark;
the folder chosen on the left applies. If nothing matches, the manager stays open.
To choose a different match, focus the results list, select it with the arrow
keys, and press **Enter** (keypad Enter also works) to open the selected bookmark.
Select a bookmark and click **Open**, or double-click it: as in other
browsers, the Bookmarks tab goes to it (right-click → **Open in new tab** keeps
the list; in the Bookmarks window it opens a new tab). History's pages open the
same way. Use **Edit…** to change its details. If the profile has
changed while the manager was open, reopen the manager before opening a link.

**Import…** opens the importer Settings → General → Import from another browser
opens: bookmarks (and history) from another browser on this computer, or a
bookmarks file. A bookmarks HTML file merges a UTF-8 browser export (up to 8 MiB and 10,000
entries per profile). Existing links keep their names/folders; duplicate and invalid
links are counted. Only HTTP(S) addresses without embedded credentials are accepted.
HTML is parsed as inert data; scripts and external entities are never executed or
fetched. Nested imported folders become readable labels such as `Work / Research`.
Folders contain assigned bookmarks; empty-folder trees are not retained. Malformed,
oversized, over-capacity or failed writes preserve the existing collection.
**Export HTML…** writes all bookmarks in the current profile to a portable Netscape
HTML file, including escaped names and folder labels; search filters do not limit
that export. Saving uses atomic replacement. Stale dialogs cannot write into a
renamed/deleted/recreated profile; reopen the manager after a profile change.

Bookmarks, sections, images and HTML belong to each profile
in `start_page.json`; incognito keeps them only in memory. Recently closed tabs
are bounded to 50 and shared by windows on that profile for the current browser
run. Reopening a listed tab preserves its group, saved identity and Back and
Forward pages. Internal pages do not enter browsing history.

**External agents and website chats:** Share source with an agent previews a
`steed_page_source` message and lets you choose one connected task before Send.
It grants no file, profile or account access. Source exceeding the conversation's
8 KB limit can be exported to an enabled shared folder. Copy HTML supports
website chats such as ChatGPT, Claude and Gemini.

MCP exposes `steed_start_page_capabilities`, `steed_start_page_propose` and
`steed_start_page_status`. Agents can propose built-in section settings or a
self-contained HTML replacement for either page, without existing-data access.
The strict version-1 declaration is limited to 32 KB UTF-8. A native review shows
the exact source and lets the user choose a normal display profile. Decline is
the default. Every edit requires Apply; request IDs pin exact bytes and identical
retries return the original receipt. Changed pages/profile identities invalidate
a preview. Applied pages survive task completion; pending proposals are cancelled
or interrupted rather than replayed. Deferred reviews remain in **Approvals
→ Page suggestions**. Database schema 21 migrates existing journals in place.

Agents can also propose a **user script** (CSS and JavaScript for listed sites,
as on `steed:userscripts`) or a **panel app** (one HTML page for the App panel,
as on `steed:apps`) with `steed_customization_capabilities`,
`steed_customization_propose` and `steed_customization_status`. The declaration
is strict version-1 JSON (`kind` `user_script` or `panel_app`, only that kind's
fields, at most 320 KB) and is checked with the same rules as those pages. A
native review shows the exact code without running it, says plainly what it
could do (a script runs with each listed page's permissions; `*` is called out
as every website), lets you choose a normal profile, and defaults to Decline.
**Add** creates a new entry there; proposals never read, replace or remove your
existing scripts or apps and grant no browser data, files or network access.
Receipts, retries, task cancellation and automatic mode work as for page
proposals.

Agents can also propose **changes to Steed's settings** with
`steed_settings_capabilities`, `steed_settings_propose` and
`steed_settings_status`: preferences, keyboard shortcuts, search keywords,
your own ad-blocking rules and sites, and per-site settings (zoom, JavaScript,
autoplay, pop-ups), in one document with a one-line summary. A popup lists
every change as **now → after**, asks which profile per-site settings belong
to, and changes nothing until you press **Apply**. The same document can set
the **memory mode** (`memory_mode`: Memory saver, Balanced or Performance, as
steed:memory chooses it) and **layout values**: `layout` names only what
changes (`{"tabs": {"vertical_width": 200}}`), and the rest of your layout
(spacing, toolbar, sidebar) stays as it is. It can also set **Style's own values**
(`style`: the page card's light, corners, space and shadow, the typeface,
liquid glass, the browser bars, the loading bar, the accent, Browser colours
and the personality), again naming only what changes
(`{"lumen": {"card_radius": 18}, "glass": true}`) for a profile you choose in
the popup; your own CSS and theme colours keep their own proposal. On the Style
page itself, **Describe a look** asks your agent for such a change in your own
words and applies it at once, kept to the look, with one Undo
([Describe a look](design-system.md#describe-a-look)). How Steed treats agents cannot be
proposed; a change that weakens security or privacy is marked in the popup.
Capabilities lists what can be proposed with the values now (the preferences,
the memory mode, the layout as `layout.now`) and every menu command's
shortcut, so a proposal can be precise.

Ask an agent for a page or an automation ("make me a dashboard of my price
watches", "every Friday, check these three shops and tell me what changed")
and it can propose one with `steed_creation_capabilities`,
`steed_custom_page_propose`, `steed_automation_propose` and
`steed_creation_status`. The popup shows a page's whole HTML and JavaScript,
or an automation's trigger and every step in order, and saves nothing until
you press **Add**; it goes to the profile of the window you review it in.
Proposals are checked exactly like what you make yourself (reserved names,
web addresses only, known steps), at most three wait per task, and they grant
no access: what a page's scripts may do still follows Access → Local pages.

Agents can **suggest a watch** when you ask for one in a chat ("tell me when
tickets go on sale") with `steed_watch_capabilities`, `steed_watch_propose`
(`url`, optional `title`, `instruction`, `every` of `15m`/`hourly`/`6h`/
`daily`, and `then`) and `steed_watch_status`. Only `http(s)` pages are
accepted. A review popup shows the page and lets you change what to tell you
about, how often and the Then… action, pick the profile whose sign-ins it uses,
and choose **Add watch**, **Decline** or **Later**. Only you can let a Then…
action start without asking (automatic mode adds watches that ask first).
Nothing is watched before you add it, and a proposal reads nothing from the
browser. Pending suggestions are in **Approvals → Page suggestions**.

Steed registers a host-based local URL scheme before application startup, following
the [Qt URL-scheme documentation](https://doc.qt.io/qt-6/qwebengineurlscheme.html).
Canonical engine URLs use `steed://newtab/` and `steed://welcome/` for reload and
session restore; the user-facing spelling remains `steed:newtab`/`steed:welcome`.
There is no general-purpose HTML app capability bridge in this milestone.

## Usage

### Keyboard shortcuts

- `Ctrl+T`: New tab
- `Ctrl+N`: New window (of the current profile); `Ctrl+Shift+N`: incognito
  window, or the private profile's when Settings → Privacy uses it (with both:
  `Ctrl+Alt+Shift+N`); see [Incognito and the private profile](#incognito-and-the-private-profile)
- `Ctrl+P`: Print the page (a page's own Print button opens the same dialog)
- `F11`: Full screen. A video (or any page) in full screen shows alone, over
  the whole screen without the bars or side panels; `Esc` or `F11` leaves it
- `Ctrl+U`: The page's source, in a new tab
- `Ctrl+;`: Follow a link with the keyboard (small letters appear on the
  corner of everything you can click, never on top of each other; type one);
  `Ctrl+Shift+;` opens the chosen link in a new tab
- `Ctrl+Shift+U`: Read the selection or the article aloud (again: stop)
- `Ctrl+Shift+F`: Search what you've read

Every shortcut can be changed: **Tools → Customize → Keyboard shortcuts…** (also Settings →
General → Keyboard shortcuts, and Settings → All pages; searching Settings for
"shortcut", "keys" or "hotkey" finds it) lists every
command with its shortcut; **Change…** (press the new keys), **No shortcut**,
**Steed's own** and **Reset all**; a search that finds nothing says "No
matches". The key box is in Steed's colours, and keys another command already
has are named under it as you press them ("Ctrl+T is already the shortcut for
“New tab”. Saving moves it here…"): **Move it here** takes them, Cancel keeps
both as they were, all in the one dialog. A shortcut holds Ctrl, Alt or Meta
(an F-key works alone): a letter alone is not recorded and the box says so;
Enter saves the keys pressed and Escape cancels, neither becoming the
shortcut. Changes apply to every
window and are kept in `config.json` (`shortcuts`, by each command's id, such
as `command_palette`, listed in `browser/menus/commands.py`, so a shortcut stays with its
command when the menus are reworded or shown in another language; something of
yours in a menu, such as an extension's item, is kept by its name. A shortcut
saved under a command's name, as Steed kept them before December 2026, in any
case, keeps working and is saved again under its id). With Shift held, a shortcut also runs
when its key arrives as the shifted character (`Ctrl+Shift+\` as
Ctrl+Shift+| from a program sending keys, `Ctrl+Shift+1` as Ctrl+Shift+!),
in the window and with a menu open. Tooltips that name a
shortcut, and Reader view's × (Exit reader), show the one the command has now.
- `Ctrl+W`: Close current tab; closing a window's last tab closes the window (and
  quits Steed if it was the last one, keeping its tabs for next start)
- `Alt+Left` / `Alt+Right`, or the mouse's back/forward side buttons: Back / Forward
- `Ctrl+Shift+T`: Restore the most recently closed tab for this profile, with
  its Back and Forward pages; one of Steed's pages comes back where it was
  (Settings at its section, Style at Layout if it was there, a page shown in
  the Settings tab with Back to Settings); or, as in Chrome, the window that
  closed (or switched to another profile) after it. A New Tab closed as it
  opened (nothing typed, nowhere gone) isn't kept, as in Chrome and Firefox
- `Ctrl+Shift+N`: New incognito window (with **Private browsing** set to the
  private profile alone, New private profile window); with both offered,
  `Ctrl+Alt+Shift+N` is New private profile window. See
  [Incognito and the private profile](#incognito-and-the-private-profile)
- `Ctrl+Alt+N`: Make a new profile and open it in a separate window
- `Ctrl+Shift+0`: Switch to incognito and back (with the private profile alone,
  Switch to private profile and back; with both, that one is
  `Ctrl+Alt+Shift+0`)
- `Ctrl+Shift+1` … `Ctrl+Shift+9`: Switch to the Nth profile
- `Ctrl+J`: Downloads
- `Ctrl+D`: Bookmark the current page
- `Ctrl+Shift+O`: Manage bookmarks
- `Ctrl+R` or `F5`: Reload the current tab
- `Ctrl+K` or `Ctrl+E`: Web search, as in Chrome and Firefox: the address
  bar empties and says "Search" with your engine's name; what you type there is
  searched, even when it looks like an address (Enter goes, Escape or leaving
  the box puts the page's address back)
- `Ctrl+L`: Focus and select the address bar; once the page you enter there
  starts showing, the keyboard moves to it (Space and the arrow keys scroll
  it), unless you pressed a key in the address bar meanwhile
- `F6` / `Shift+F6`: Move the keyboard to the next (previous) part of the
  window: the address bar, the page, the agent sidebar when it is open, and
  the tab strip (on the tab you are on; the arrow keys move along it), as in
  Chrome. View → Keyboard navigation also has *This site's settings…*, the
  site button's menu (permissions, cookies, ad blocking here) without a mouse
- `Ctrl+F`: Open find in page and select the current query
- `Enter`, `F3`, or `Ctrl+G`: Next match (`Enter` while the find input is focused)
- `Shift+Enter`, `Shift+F3`, or `Ctrl+Shift+G`: Previous match
- `Escape`: Close an open find bar
- `Ctrl++` or `Ctrl+=`: Zoom in
- `Ctrl+-`: Zoom out (with the keyboard in the tab strip: the [tab map](#tab-map))
- `Ctrl+Shift+\`: The [tab map](#tab-map): every tab at once, in clusters
- `Ctrl+0`: Reset zoom to 100%
- `Ctrl+Shift+L`: Fill the current site's saved login
- `Ctrl+Shift+Space`: Dictate — tap to start and again to finish, or hold while
  talking; `Escape` cancels ([Dictation](#dictation))
- `Ctrl+,`: Settings
- `Ctrl+Shift+W`: Close the window
- `Ctrl+Q`: Quit Steed (every window comes back at the next start)

### Menu Options

The menu bar has six categories, in this order:

- **Tools:** at most about seven items to a group, each group one kind:
  Print and Settings; Passwords, Fill login, Downloads, Ad blocking, Website
  permissions, User scripts & styles and Clear browsing data; Extensions and
  Dictation; then **Customize ▸** (Customize New Tab, Layout settings,
  Keyboard shortcuts, Search keywords), **Import and sync ▸** (Import from
  another browser, Sync, Bitwarden), Help and Quit (Close window is
  under Tabs). Opened from the ☰ menu it leaves out what the ☰ menu shows
  itself (Print, Settings, Downloads, Quit), and every panel is as tall as its
  rows, moved up to fit on the screen rather than scrolling.
- **Profile:** Create, switch, manage, rename or delete profiles, open private
  browsing and use Quick switch shortcuts. **Manage profiles…** shows them all
  in Settings → Profile. **Open profile in new window** opens any profile in a
  window of its own while this one keeps its profile, and **New profile in new
  window…** (`Ctrl+Alt+N`) makes a profile and opens it there. Hovering each
  says which it does.
- **Tabs:** New tab, Reopen closed tab, Close tab and Reload. New tab (`Ctrl+T`
  or **+**) opens at the end of the strip with the cursor in the (empty) address bar;
  links you open in new tabs go next to their page. Steed's own pages (History,
  Bookmarks, Downloads, Passwords…) open with the cursor in their search box,
  and switching or closing tabs from the keyboard leaves it in the page shown.
  One already open is shown again rather than opened twice, and one opened
  from a New Tab takes that tab's place (Back returns to it), as in Chrome.
  Leave a Steed page for a website in its tab (a bookmark, a typed address, a
  link) and Back from the website returns to that page, as it was (Settings
  at its section, with its own Back to Settings); Forward returns to a Steed
  page you left with Back. The empty page Steed draws its pages over never
  shows in Back or Forward, and a Steed page opened in a tab of its own has
  Back off, as Chrome's settings in a new tab. Settings keeps its one tab: with
  Settings open in another tab, Back passes over the place it had here.
  A page opened from Settings (Settings → All pages, a section's button, a
  search result there, or a page already shown in the Settings tab) shows in
  the Settings tab in its place, as Chrome's settings pages do, History,
  Bookmarks and Downloads included: Back (or the page's × or Escape) returns
  to Settings where you left it, and Forward comes back. History, Bookmarks,
  Downloads, Files, Agent activity, Watches, Tab groups and Data panels shown
  there have **Open in new tab** at the top: the page moves to a tab of its
  own beside Settings, and the Settings tab goes back to Settings. Middle-click or Ctrl+click a page in
  Settings to open it in a new tab instead, Settings staying in front, as
  Chrome's settings links do. Opened on its own (a menu, a shortcut such as
  Ctrl+H, the command palette, New Tab or Welcome), a page gets a tab of its
  own, even with Settings open; typed into the address bar, it shows in the
  tab you typed in. Such a page has **‹ Settings** above its title, its way
  back in: Settings opens at the section with the page's card (Privacy &
  security for Ad blocking, View for Style…, All pages for the rest), in the
  Settings tab if there is one, or else in the page's own tab (Back returns
  to the page). History, Downloads and Bookmarks are places of their own, as
  in Chrome, not settings: they have no ‹ Settings on their own (only shown
  in the Settings tab, opened from there). A page in a tab has no × of its
  own: its tab's × closes it, and Escape leaves a page shown in place. Settings' **All pages** holds every Steed page, and
  `steed:everything` typed in the address bar opens it there; `steed:extensions` (or `chrome://extensions`, `about:addons`)
  opens Manage extensions, and a `steed:` address that is no page shows
  Steed's own note, in its light or dark colours, with a button to Settings →
  All pages (not Chromium's white "This site can't be reached"). Settings itself always goes back to its one tab. Agents
  keeps a tab of its own either way.
- **Bookmarks and history:** Bookmark this page, Manage bookmarks, Browsing
  history (with when you visited each page and its address, a long one
  shortened to a line or two; right-click a page to open, copy or remove it), Find a page I saw and Clear browsing history. History also
  lists the pages a single-page site shows without loading a new one (a
  YouTube search, then a video), each once, under the title it gives itself.
  Loads you didn't make aren't visits: a sleeping tab loaded again for your
  agent to read (Summarise Tabs, Compare Tabs, a tab attached to a chat) leaves
  History as it was, and an agent's own private browsing never enters it.
  **Tabs → Tab groups** assigns/removes the current tab's group, collapses/expands
  that group, and opens Manage tab groups. **Add tab to new group…** (a tab's
  right-click) makes a group in one small box at the tab: its name (left
  empty, "Group") and its colour (**Automatic**, which matches Steed's
  colours, the first group taking the accent, one of nine, or **your own
  colour** typed as `#rrggbb` below the list). A group's chip
  wears the strip's colours with the group's as a tint, an edge and a dot;
  folded away, it shows how many tabs it holds, an arrow, and its tabs as a
  stack behind it. As in Chrome, a click on the chip folds the group away,
  every tab of it (folding the tab in front shows the next tab after the
  group, else the one before, or a new tab when there is no other), and
  another click opens it; choosing one of its tabs another way (tab search,
  `Ctrl`+1…) opens it too. When more tabs are open than fit and the row (or
  the side list) scrolls, a group's chip stays at its edge while the group's
  tabs pass under it, and goes with its last tab. Stuck there it keeps only
  what is left of its own place, shrinking (its name ending in "…") down to
  its colour dot in a narrow pill (down the side, a sliver of its colour),
  with its whole name in its tooltip, so it hides as little as it can; it
  never reaches past its group's last tab and is never drawn cut off. The row
  moves only as you scroll it, except that the tab you are on, wholly in
  sight, stays so when the row changes around it (a group made before it, a
  tab opened or closed). Right-click a tab for New tab to the
  right, Reload, Duplicate, Pin/Unpin, Mute, Copy link address, Add to new
  group / Add to group (once there are groups) / Remove from
  group, Move tab to window, Close, Close other tabs, Close tabs to the right and
  Reopen closed tab (with tabs on the side, New tab below and Close tabs
  below); **More** holds the rest (Keep this tab loaded, which sits
  beside Mute instead while background tabs freeze or unload within the hour,
  as in Memory saver; Save to reading list, Duplicate with history, Copy clean link, Send to your phone, Send
  tab to profile, Show beside current tab). Duplicate tab, Pin tab, Mute tab
  and Move tab to new window do the same for the current tab from **Tabs → More
  tab tools**, so they are in the command palette (">pin") and Keyboard
  shortcuts, where each can take a key. A page's right-click menu starts with
  the usual items, as in Chrome: Back, Forward, Reload, Save page as…, Print…
  and Select all on a page; Copy and Search for “…” over a selection (no Copy
  without one, as in Chrome); Open link in new tab, new window or incognito
  window (a new tab in the incognito window already open, else a new one),
  Save link as… and Copy link address over a link; Save, Copy and Copy address over an image.
  Your agent's items come together under one **Ask agent ▸** after them (Help
  me write stays first in a text field), and View page source and Inspect
  last.
  Tab, group and page right-click menus use Steed's own menu style.
  Links middle-clicked (or `Ctrl`+clicked) on a page open in background tabs
  after its tab, each after the one opened before it, so they line up in the
  order you clicked them, as in Chrome; choosing another tab starts afresh.
  Middle-click closes the tab it was pressed on (the strip doesn't move while
  the button is down), and after closing tabs with the mouse the others keep
  their width until the pointer leaves the strip, so the next close button is
  under it; the same holds for a tab closed any other way (Ctrl+W, a menu)
  while the pointer is on the strip. Double-clicking empty strip space opens a tab, tabs
  drag to reorder, and the strip is keyboard navigable (arrow keys, Enter,
  Delete, Shift+F10). Clicking a tab gives its page the keyboard; choosing one
  with Enter keeps the keyboard in the strip. With more tabs than fit, tabs shrink evenly, keeping
  as much of their titles as there is room for, down to an icon and several
  letters (96 px; 84 px with compact density; the current tab keeps its
  title), and only then the row scrolls (mouse wheel, or
  the arrows at either end); the ⌄ tab search button at the end, always there
  as in Chrome, lists every tab to search and pick from (as `Ctrl+Shift+E` does). As in Chrome, every tab wide enough shows its close button
  all the time, so a click meant to pick a tab never lands on a × that
  appeared under the pointer (Style → Layout → Close buttons offers On hover
  and active tab, Active tab only and Never instead); background tabs
  narrower than about 120 px show none, even under the pointer (a click
  there selects the tab; middle-click or Ctrl+W closes it); the current tab
  keeps its ×. **View → Tabs on the side** shows them as a
  vertical list; there a group's name stands over its tabs as you typed it
  (a long one ends in an ellipsis, as along the top; the whole of it is in
  its tooltip), its tabs sit indented on a tint of its colour, and a gap after its last tab
  shows where it ends. Pinned tabs show only their site icon, stay together at
  the start of the strip (a row at the top of side tabs), never join a group,
  and are saved with the session; new tabs never open inside the pinned block.
  **Windows:** each window's tabs are saved separately, and reopening Steed
  (or switching back to a profile) restores every window with the tab you were
  on selected; tabs that load only when selected show their site's icon
  meanwhile. A window opened from another (incognito, a profile's own window,
  a tab moved to a new window) opens at that window's size, maximized if it
  is. A second window of a profile that is already open starts
  with a new tab instead of copying the session. Closing one window while another
  of the same profile stays open forgets that window's tabs (they remain in
  Reopen closed tab only when closed individually); quitting keeps all windows.
  Move a tab with **Move tab to new window** or **Move tab to window**, by
  dragging it onto another window's tab strip, or by dropping it outside every
  window to tear it off: its new window opens where you let go, with the tab
  under the pointer (as in Chrome) and the whole window on that screen, or
  maximized if the window it came from is. Tabs move only between windows of the same profile and
  a window's last tab stays. The page itself moves, keeping its back/forward
  history, scroll position, form input and running scripts. Steed's own pages,
  tabs shared with an agent, and tabs with Developer tools open instead reopen
  their address in the new window. A drag between windows is accepted
  only with a one-time token issued by the source strip.
- **Toolbar look:** the toolbar, menu bar and status bar share the tab strip's
  colours in light and dark mode. Buttons use Steed's own line icons, the address
  field is a rounded field with an accent focus ring, and an icon at its left
  shows whether the page is encrypted (lock), not encrypted (open lock, orange),
  a Steed page, or a search. Typing shows up to ten suggestions: first the
  action for what you typed (“Search DuckDuckGo for …”, using your search
  engine's name, or “Go to …” for an address), then up to three open tabs of
  this profile in any window (“Switch to tab” jumps to it instead of opening it
  again), up to four bookmarks, and history, and after your own pages the search
  engine's suggestions (when they are on). A site filled in as you type leads
  the list. Every typed word must appear in the title or address, and each
  address appears once. Your own pages are found locally. The toolbar stays a native text field, so typing, input methods and
  undo work like any other field.
- **Command palette and tab keys:** Ctrl+Shift+P (or ☰ → Command palette…) opens a palette that runs any
  menu command or jumps to any open tab of this profile, in any window, by
  typing part of its name (`>` shows only commands, `%` only tabs, as
  Firefox's address bar does). A prefix becomes a chip before the box (Tabs,
  Commands and settings, History, Bookmarks, Ask your agent): its × or
  Backspace at the start of the box removes it, and another prefix typed there
  replaces it ("%" then ">theme" searches commands for "theme"). The footer's
  key caps (> commands, % tabs, # history, * bookmarks, @ agent) set one with a
  click. Each row shows what it is as a 16 px icon; a setting that is on or off
  has its switch, which changes it in place (the palette stays open). When
  nothing matches, the middle of the palette says so and offers **Search the
  web for "…"** (Enter does it too), in a new tab.
  `>config` or `about:config` finds Every Setting by Name (`steed:config`), which is in no menu. `@` asks your agent, as in the address bar:
  "@question" offers one row per assistant, "@codex question" asks Codex, and
  Enter sends it with the current page when that is a web page (the rows say
  "with this page" only then: on New Tab or Steed's own pages the question goes
  as typed, and "@" alone opens the chat to type in; with agent features off,
  or in incognito, it says so). A question that names another open tab, by
  its site ("Using my RTINGS tab…", "what does the BBC say") or as "my
  headphones tab" by words of its title, sends that tab instead (up to three),
  and the row says so before you send ("with your rtings.com tab"); the page
  in front goes too when the question names it as well or says "this" or
  "here" ("is this cheaper than on Amazon?").
  The address bar's "@" does the same (`named_tabs` in `browser/reading/page_text.py`). A name
  that is or starts with what you typed comes first, then names with a word
  starting with it, then names containing it; initials work too ("nt" finds
  New Tab), but letters scattered through a word don't (">pin" doesn't list
  Print…). Commands are also found by what they do: "theme", "dark" or "css"
  find Page style…, "vertical" Tabs on the side, "task manager" Memory &
  performance… (`KEYWORDS` in `browser/menus/command_palette.py`). Settings' own
  settings are there too, by name and by the words Settings' search knows
  ("theme" and "dark" find Dark appearance, "vertical tabs" Tabs): choosing
  one opens Settings at it, lit up and focused (Space switches a switch);
  `>` lists them with the commands. It also finds this profile's bookmarks and history (newest first, up
  to 1,200 pages, skipping pages already open) and opens them in a new tab:
  `#` shows only history, `*` only bookmarks, and typing without a prefix ranks
  open tabs, then bookmarks, then history and commands. With nothing typed it
  lists tabs only. Ctrl+Shift+E opens it on tabs (the Tabs chip, the box
  ready to type) and Ctrl+Shift+Y on history
  (View → Keyboard navigation → Search history…). Ctrl+Tab / Ctrl+Shift+Tab and
  Ctrl+PgDn / Ctrl+PgUp move to the next or previous tab, Ctrl+1–8 open that tab
  and Ctrl+9 the last one; tabs hidden in a collapsed group are skipped.
- **View:** Go to address bar, Find in page, Find next, Find previous, Zoom in,
  Zoom out and Reset zoom. While you edit the address bar, the page changing its
  URL no longer replaces your text or its undo/redo history (Ctrl+Z, Ctrl+Shift+Z
  or Ctrl+Y); Escape restores the page's address.
  **View → Advanced → Developer tools** opens Chromium's DevTools for the current tab, like
  Chrome: F12 or Ctrl+Shift+I toggles them, Ctrl+Shift+J opens the Console,
  Ctrl+Shift+C starts the element picker, and **Inspect** in a page's right-click
  menu selects that element. Each tab keeps its own panel; dock it to the right,
  to the bottom or into a separate window (remembered, and also set in
  `steed:settings` → View). DevTools settings use a
  private, unsaved profile, one per profile of yours (each incognito window's
  its own). New Tab and Welcome are pages in the tab (yours, with their custom
  HTML) and are inspected as websites are; Steed's pages drawn over the tab
  (Settings, History, Downloads, the agents panel…) can't be: on one, F12 says
  so in the status bar ("This Steed page can't be inspected…"), and DevTools
  open on a tab that one of them then takes over (History opened from New Tab)
  close with the same note, and don't come back when the tab goes back to a
  website. A tab whose DevTools connection is held by an agent task cannot
  open DevTools until the task releases it, and a tab with DevTools open
  cannot be delegated to an agent.
- **Cookies:** Clear browsing history, View cookies, Clear all cookies and Use
  global cookies for this site. Clearing history affects the current profile's
  visits and address suggestions; it does not clear cookies.
- **Agents:** Approvals, App connections, Agent file library, Enable Local
  Agent access, Agent connection setup, Agent sidebar, Agents in a tab and Website
  chats. Connecting an account, enabling files and approving task actions remain
  separate controls.

Existing keyboard shortcuts continue to work regardless of the menu location.

Dark mode is available in **Tools → Settings**.

### Website permissions

When a site asks to use something, a small bubble opens under the address bar
("bestbuy.ca wants to · Know your location"), as in other browsers:

- **Block:** refuse, and remember it for this exact site and capability in this
  profile, so the site is not asked about again.
- **Allow this time:** approve this request without saving a choice. Access can
  last for the requesting page's lifetime; it does not end immediately after
  approval.
- **Always allow:** remember the approval for this exact site and capability in
  this profile. Profile identity survives renaming; recreating a deleted profile
  does not inherit its choices.

Notifications offer **Block** and **Allow** (both remembered), since allowing
them once means nothing. A site you allowed notifies you as Steed does
([Notifications](#notifications)). Closing the bubble (its ×) refuses this time only.
**Details** says how to change a choice and that it is for the website only.
Approvals made earlier for every regular profile still apply.

The bubble never blocks the window or takes the keyboard: you can keep typing
in the page, the address bar or the agent panel and answer when you like; the
site waits meanwhile. It belongs to its tab: switching to another tab hides it
until you come back, and it is hidden while you use another window. If its tab
loads another page, reloads or closes (or the window closes) before you answer,
it goes and the site is refused this time, with nothing saved. One bubble shows
at a time: a tab's further questions wait their turn, and a question the site
asks again while one is open is answered with it.

In private browsing, Block and Always allow last for the shared Search
profile's lifetime and disappear when Steed closes. Private browsing never
inherits regular choices. Screen sharing still requires choosing a screen or
window each time.

Use **Website permissions** (from the icon beside the address, or **Tools →
Website permissions**) to forget a choice, allowed or blocked, and make future
requests ask again. Forgetting does not promise to terminate an existing
capture; close the tab using your camera, microphone or screen to stop it.
Website approvals never authorize agents: task pages continue to deny engine
permissions.

Regular choices live in owner-only `~/.custom_browser/site_permissions.json`.
On supported Qt versions Steed uses `AskEveryTime` so native persisted choices
cannot bypass these controls; older native approvals will prompt again. Read or
write failures deny access rather than granting an unsaved remembered permission.

### User scripts and styles (`steed:userscripts`)

**Tools → User scripts & styles…** or `steed:userscripts` keeps your own CSS
and JavaScript for chosen sites in this profile (`<profile>/user_scripts.json`,
up to 50 entries). Each has a name, its sites (one per line or comma separated,
such as `example.org`; a site includes its subdomains, `*.example.org` means
the same, and `*` means every site), CSS, JavaScript, when the script runs (as
the page starts, when it is ready, or after it has loaded) and an on/off
switch. They also run in frames from the listed sites.

**Commands.** Set a script to run **When I choose it** and it becomes a
command of your own instead: it never runs by itself, and appears in **View →
Your commands** and the command palette, where choosing it runs it on the
current page (only if that page is one of its sites). Like any menu command it
can take a keyboard shortcut. Use one for something you do often: copy a page
as Markdown, tidy a cluttered site, fill a form the same way every time.

Styles are added from Steed's own script world as soon as the document exists,
so pages do not flash unstyled. Scripts run in the page's world, like
userscripts, so they can use the site's own code; an error is reported in the
page's console (`Steed user script <name>`) without stopping the page. Scripts
have the page's permissions and none of Steed's data. Changes apply to pages
loaded or reloaded afterwards. Incognito windows run none.

### The new tab page

By default a new tab shows **Steed**, a search box (it says *Search or enter a
web address*) and your most visited sites over a photo that changes every six
hours (the name, search box and errands sit at the same height in every
window, as in Chrome; more top sites only add rows below them): free Unsplash photos from Lorem Picsum, with the
photographer credited at the bottom left. When Picsum does not answer (it was
down for hours in November 2026), Steed asks Wikimedia Commons for one of its
featured landscape photos instead, credited with the photographer and its
licence, and goes there first for the next half hour. If neither answers,
*New photo now* shows one of your last 12 photos (kept in
`~/.custom_browser/newtab/recent/`) and says so. A new photo (and the colours
taken from it) changes open New Tabs in place, cross-fading; they are never
reloaded for it, so what you typed or opened stays. Steed reloads its own
pages only when their layout or settings change, once per burst of changes,
never a tab still loading (it waits) or one that began loading after the
change, and at most four times in ten seconds per tab; a New Tab or Welcome
out of sight (another tab is shown) reloads only when you go to it; if that limit is ever
reached it stops and writes what asked to `~/.custom_browser/reload_loops.log`.
Closing a tab reloads nothing unless a page lists recently closed tabs. Steed keeps the current photo in
`~/.custom_browser/newtab/` and fetches the next in the background, so a new
tab never waits. The first is fetched as soon as you choose Photo (on Welcome
or in Customize); until it arrives, or offline, the page shows the dusk colours
of Welcome's Photo tile under light text, never Colour's pale wash. While a
New Tab's photo (or your own image) is still being drawn, the page shows the
picture's own colour, not a grey page.
Picsum is only contacted while a profile uses the photo background.
**Customize**, the pencil at the top right (it says its name as you point at
it), is New Tab's one button: it opens a panel on the page itself, and a click
elsewhere on the page or Escape closes it, as a popup closes. Steed's menus are
the toolbar's ☰, the same on every page (New Tab had a ☰ of its own, a second
copy of them). The panel opens beside the page and the
page makes room for it, so it never covers the search box or the chips you
are tuning (in a narrow window it rises from the bottom and the page moves
up). Each choice in it is one segmented control (the arrows move along it).
In the panel you can choose:

- **Background**: a photo, a plain colour (swatches, or the theme's gradient),
  or your own image.
- **Photos from**: *Online* (Unsplash photos via Lorem Picsum), *Yours*
  (**Add photos…** copies them, resized, into `~/.custom_browser/newtab/mine/`),
  *Folder…* (choose one; read in place, so new photos in it join in)
  or *Saved* (**♡ Save** keeps the one shown). Your own photos
  are shown in a shuffled round, each once before any repeat. **Not this one**
  skips an online photo for good.
- **Photo**: in colour or black & white.
- **New photo every**: tab, hour, 6 hours or day, or **New photo** now.
- **Browser colours**: *From the background* (the default) tints the tab
  strip, toolbar and highlights with the photo's (or your image's) main
  colour, in light and dark mode; *Neutral greys* keeps Steed's usual ones
  (the same choice, in the same words, as Settings → View and Style).
  Custom colours set in Style always win.
- **Layout**: Simple (above) or Classic: the same page (the name, the
  search box, the background and its colours, the Customize button) with your
  sections under the search box as cards, in your order: bookmarks, recently
  closed, recent visits, news. Classic's name is smaller and higher and its
  sites one row, so the cards fit a 1280×800 window; each card shows as many
  rows as the window has room for (six there, every one on a tall screen).
  The Bookmarks card's **+** adds a bookmark and its **⋯** opens them all;
  News's **↻** fetches it again (each named when you point at it). A Background image section makes your image
  the background; a minimal Classic page leaves out the name. Once you have
  more than one profile, both layouts say which one the window uses
  (**Profile: Work**, top left; its tooltip says what that means).
- **Suggestions** (shown): three one-click errands for your assistant under
  the search box, as glass chips with an icon each that read on any photo. **Watch a price** asks which page has the price (one of your
  tabs, the last one you used first, or an address pasted in the **Or paste a
  web address** box under them, always there; an address typed there is the
  page, and choosing a tab instead clears it), then opens the
  same Watch with agent dialog as the page menu, for what to tell you about
  and how often. The tab in front stays where it is: the dialog names the
  page it watches. A pasted address that doesn't open (a page the site no
  longer has) is said in the dialog, with the address to fix.
  **Fill a form for me** asks which page has the form
  (only tabs with at least two visible boxes to write your details in are
  offered: a search box, a shop's quantity and "buy once or subscribe"
  choices, a menu's hidden checkboxes and a PDF don't count; with none, it
  asks for the page's address)
  and for your details (your name, email, what you want), then sends both to
  your assistant, which fills the form in without sending it and asks, in one
  message, for anything left out (Steed keeps no details of yours for it); Ask
  agent ▸ **Fill a form on this page** asks the same way; **Summarise my tabs** opens
  the Compare dialog with your web tabs ticked (up to six; untick any you'd
  rather keep) and sends a request to summarise each to a new chat, with the
  tabs attached (shown as chips under your request). The tabs share the room
  one message has: a short page goes whole, a long one is trimmed to its
  share and says how much of it went (its chip too), and the agent can read
  on. Not in incognito.

- **Above the search box**: *Steed* (the name, as always), *Clock* (the
  time, with AM and PM if your desktop's clock shows them, kept on time),
  *Greeting* (Good morning, afternoon or evening) or *Words*: your own, one
  line of up to 40 characters, typed in the panel (none leaves the space
  empty). `hero` and `hero_text` in the New Tab settings.

- **Top sites** (on; Welcome's AI question leaves them on whatever you
  answer): your most visited sites under the search box, from your history,
  up to eight; until you have visited some, six ghost tiles stand where they
  will appear, a gentle shimmer passing over them (still with less motion). A site
  counts every visit to any of its pages, and its editions are one site
  (en.wikipedia.org and m.wikipedia.org count for wikipedia.org); its tile
  opens the front page of the edition you visit most and is named as people
  know it (the site's own spelling in its titles, "DuckDuckGo", or its front
  page's short title, "Hacker News", on up to two lines; a part of a larger
  site goes by the name its titles end with, "Chrome Web Store", not "Google");
  a tile shows the site's icon once a tab of the site has shown it (kept in
  the profile's `site_icons.json`, forgotten with the site's history; not in
  incognito), its first letter until then, on a colour of its own taken from
  the site's name (the same each time);
  the × on a tile leaves that site out (its history stays), and its pin
  (beside it on hover) keeps the site there: pinned sites come first, in the
  order you pinned them, whatever your history says, show their pin all the
  time, and stay without visits (up to eight, `pinned_sites` in the New Tab
  settings); the pin again unpins one, and its × removes it. Not in incognito.
  **All New Tab settings…** has the same switch.
- **Hint in the search box** (shown): *Search or enter a web address* in the
  box until you type; *Hidden* leaves it empty over the picture. The box is
  nearly solid and frosted (smoked glass with Liquid glass), so the hint
  reads at 4.5:1 or more over any photo, white or black. Incognito's
  box always says it, and under it one line, *Nothing from this window is
  saved.*, with **What's kept?** opening the rest (no history, cookies and
  site data gone with the last incognito window, downloads stay, no
  extensions, whose bookmarks). **All New Tab settings…** has the same switch.
- **Show settings button**: *Shown*, Customize in the corner, or *Hidden*,
  a bare corner: ☰ → Tools → **Customize New Tab…** opens the same panel in
  place (on New Tab it always does; elsewhere it opens All New Tab
  settings). **All New Tab settings…** has the same switch.

**All New Tab settings…**, at the foot of More options, opens the full page
with the classic sections, a feed, a custom colour and your own HTML.

### Your own steed: pages

**View → Your pages…** (the `steed:pages` tab) makes pages of your own, opened like Steed's as
`steed:<name>` in any tab: a dashboard of your watches and routines, a
launcher for your skills, a board of links, a small tool. Start from a
template (a dashboard, a skills launcher, a board of what changed on pages you watch, your bookmarks as tiles, or a blank page), write the HTML and
JavaScript yourself, or describe it and press **Write it for me** to have your
assistant draft it. Type its address to open it, or set it as your New Tab in
Settings (New tab page: `steed:dashboard`). Names are lowercase letters,
digits and dashes; Steed's own page names stay Steed's.

A page's scripts reach Steed with `fetch("/api/…")`, each capability allowed in
**Agent permissions → Local pages** (never by default, ask, or always). While a
capability is still at its default, a page of yours that asks for it shows a
bar above it: **Allow** gives that one page that capability (kept with the
page, never in a pack), **Not now** leaves it for this session. Your pages
lists what each page may do; **Take back access** clears it. Once you set a
capability in Access yourself, that setting is the answer:

| Endpoint | What it gives or does | Capability |
| --- | --- | --- |
| `fetch?url=…` | a web address, without cookies | Load data from the web |
| `tabs`, `history`, `bookmarks` | titles and addresses | See tabs, history, bookmarks |
| `watches`, `routines`, `skills` | what you watch (and what changed), your routines, your skills | See your watches, routines and skills |
| `run-skill?id=…`, `run-routine?id=…`, `open?url=…`, `notify?title=…&text=…` | run one of yours, open a web page, notify you | Run your skills and routines, open tabs and notify you |

Refusals come back as JSON with `"status": 403`. Pages keep their own
`localStorage`. They run under a strict content policy: their own inline
scripts and styles, images from the web, no other scripts. Kept in the
profile's start-page data; not in incognito.

### Packs: sharing pages, skills and automations

**View → Packs…** (the `steed:packs` tab) puts any of your pages, skills and automations in one
`.steedpack` file, to keep or give someone. A pack holds exactly what each
item is (a page's HTML, a skill's ask and saved steps, an automation's trigger
and steps, with their web addresses and text) and nothing else: no logins,
history, settings or run records. Items whose saved steps type text are marked
so you can check that text before sharing. An automation started by one of
your watches goes in as run-by-hand, since watches are yours.

**Add a pack…** reads a pack with the same checks as anything you make
(items that fail are listed and left out), shows every item in full, and adds
only what you leave ticked. Automations arrive paused; resume them in Agents →
Automations. A page or skill whose name you already use comes in renamed
(`board-2`, `Price check (2)`), an identical skill is skipped, and automation
steps that run a renamed skill follow it.

### Workspaces

**Tabs → Workspaces** keeps what you are working on (Work, Trip, Taxes) apart
inside one profile: switching puts this window's web tabs away under the
current workspace and opens the other one's, each loading when you first look
at it. A profile still holds your sign-ins, cookies and history; workspaces
only sort tabs. **Switch workspace…** (`Ctrl+Alt+W`) lets you type to find
one among many, or type a new name to make it; the window title shows the
workspace when it is not Main, and once you have more than one, its name sits
before the address field (click it for the Workspaces menu). Deleting a
workspace moves its open tabs to Main. Kept in the profile's
`workspaces.json`; not in incognito.

**Keep this tab in every workspace** leaves a tab (your mail, your music) open
whichever workspace you switch to. **Agents in this workspace** sets what
agents may do in it: **As my settings say**, **Ask me about everything**
(every request from a chat started there waits for you, whatever your access
settings, saved approvals or auto-approval say) or **Not allowed** (no chats
start there and no tabs are handed to an agent).

### Help me write

Right-click a text field → **Help me write…**: Steed shows what goes to your
assistant (the field's text, or the part you selected, and the page's title),
you pick a goal (Polish, Shorter, Longer, Friendlier, More formal, Fix
spelling) or say what you want, and you see the result, which you can edit,
before **Insert** puts it in the field. Nothing is submitted, and password and
card fields are never offered. It uses the assistant you chose (a model you
added, else Claude Code or Codex).

### Your week in topics

**Tabs → More tab tools → Group my recent history into topics…** sends the titles and sites of
the past week's pages (never page text; no banking, health or sign-in sites;
nothing from incognito) to your assistant, which groups them into topics such
as "Planning a trip to Lisbon". Reopen a topic's pages, or ask your agent to
help you pick up where you left off. Nothing is kept; run it whenever you like.

**Find a page I saw…** (in the Bookmarks and history menu, and **Ask your agent
to find a page…** on the History page, or **Ask your search service to find a
page…** when an embeddings service finds pages) finds a page from a description, such as "that heat pump
article last week". Your assistant gets the titles, sites and dates of the
past month's pages under the same rules (no page text, no banking, health or
sign-in sites, nothing from incognito) and picks up to five matches; open the
one you meant. Nothing is kept. With **Remember what I read** on, the
description's words (without fillers such as "that article last week") are
also looked up in the text of pages you read, on this computer; those
matches show at once and nothing more is sent. The window says whether
**Remember what I read** is on and has its switch (the same as Settings →
General's), so you can turn it on there.

**Find with** in the same window chooses how: one of your assistants by name
(Claude Code, Codex, a model you added; your sidebar agent is marked), as
above, or **Your embeddings service**, which searches by meaning without an
assistant. The one chosen when it opens is the one Steed's quick jobs use
(your sidebar agent, unless Settings → Agents → Quick jobs picks another);
picking another here makes it the one for quick jobs.
Give the address of any service that answers OpenAI's `/v1/embeddings`
request (Ollama at `http://localhost:11434/v1`, LM Studio, llama.cpp's server
or LocalAI on this computer, or a hosted one over https) and a model, such as
`nomic-embed-text` or `bge-small`; a hosted service's key goes in the desktop
keyring. Steed sends your description and each page's title and site (with
the start of its text when Remember what I read is on, under the same
site rules) and ranks the pages itself. Each page is embedded once; the
vectors stay in `embeddings.sqlite` in Steed's data folder. In a test on 487
real pages, a small model (bge-small) put the page someone described first
93% of the time, against 80% for keyword search.

### Split view and sites in a profile

**View → Split view with next tab**, or **Show beside current tab** in a tab's
right-click menu, puts a tab beside the current one. The two stay paired
(both are outlined in the tab strip): selecting another tab shows that tab
alone, and selecting either tab of the pair shows both again. They share the width evenly; drag the divider between
them to give one more room, or double-click it to share evenly again. Clicking
into either side makes it the current tab. The × button at the top of the
divider ends the split, as do **Close split view** in either tab's right-click
menu or the View menu, and closing either tab. The tab beside stays running
whatever the memory mode. The site menu's **Always open in profile** sends a
site (and its subdomains) to a profile: following a link to it or typing its address
opens it in that profile's window instead (a new or blank tab that was opened
only for it closes). Incognito windows never send pages elsewhere. Tab search
(Ctrl+K, or `@` for tabs) also lists recently closed tabs; choosing one
reopens it where it was.

### Site information

The icon at the start of the address bar opens the site's menu: whether the
connection is secure, **Certificate…** (who it was issued to and by, when it
expires and its SHA-256 fingerprint, fetched again from the site), how the
page is protected, as Firefox's shield says it: **Block ads and trackers
here**, a switch for this site (off, nothing is blocked on the site's pages,
what they load from other hosts included, and the page loads again; the site
joins the sites to leave alone on the Ad blocking page), then "12 ads and
trackers blocked", counted since the page loaded ("Ad blocking is off for
this site" while it is off), and "Fingerprinting protection on" while Resist
fingerprinting is on), this
site's JavaScript, autoplay, pop-ups and text enlarging, **Allow third-party
cookies**, its zoom, **Always open in profile**, **Forget site when tabs
close**, **Clear data for this site…** and **Website permissions…**.

### Privacy on every page

Settings → Privacy & security (cookies, tracking, ad blocking and security
in one place, with links to website permissions, passwords and clearing
browsing data):

- **Remove tracking from addresses** (on): before a page loads, parameters that
  only follow you across sites (utm_…, fbclid, gclid and others, as Copy clean
  link removes) are dropped from its address; the rest of it stays exactly as
  the site wrote it, and an address with nothing to remove is left alone
  (Google's "unusual traffic" check, for one, failed to load when Steed
  rewrote its address). A page a site redirects to is cleaned too: Steed
  loads the cleaned address afresh, except after a form is sent, when the
  redirect is followed as it is. **Tracking rules** picks how:
  Steed's short list (the default and the most cautious: the same few
  parameters on every site), **ClearURLs** (the ClearURLs project's rules,
  bundled with Steed under the LGPL-3.0: hundreds of site rules such as
  Amazon's `/ref=…` and YouTube's `si=`, and tracking redirects like
  `google.com/url?q=…` go straight to where they lead; sites a rule would break
  are its exceptions), or **your own rules file** in the same format. **Also
  remove these parameters** adds names of your own to any of them. The same
  rules clean Copy clean link and Send to your phone. In a test of 24 shared
  links from big sites, ClearURLs removed 55 of 70 trackers and Steed's list
  10, and neither removed a parameter the page needed. History also leaves out
  a bot check's one-time tokens, whatever this setting: Reddit's JavaScript
  challenge sends you on to `/?solution=…&js_challenge=1&jsc_token=…` and
  Cloudflare's adds `__cf_chl_…`; the page loads with them (the site needs
  them once) and History records its address without them.
- **Cookie banners** (Reject): Steed answers sites' "accept cookies?"
  banners for you. **Reject** declines everything optional, **Accept** agrees,
  **Leave them for me to answer** does nothing. **On your agents' own pages**
  can differ (the same as yours by default), so an agent's pages can clear
  banners while you answer your own; agents working in your tabs follow your
  choice. Under the card's **More options** (with **On your agents' own
  pages**), **Leave these sites alone** takes site names (and their
  subdomains), and **Your own rules file** adds rules in autoconsent's JSON
  format (a list, or `{"autoconsent": [...]}`) to the built-in ones. It uses
  DuckDuckGo's [autoconsent](https://github.com/duckduckgo/autoconsent)
  (bundled under the MPL-2.0), which knows about 1,600 consent tools and sites
  and recognises unknown banners by their buttons. It runs in a script world
  of its own in each web page's top frame, which the page can't see; banners
  shown only inside an embedded frame are handled when a rule for the page
  covers them. The status bar says when a banner was declined, accepted or
  hidden, once it has gone from view (a banner only hidden, as The
  Guardian's is, is "Hid the cookie banner"); when it can still be seen a
  moment after Steed's answer, it says for a few seconds that the notice may
  still be open and to answer it on the page (once a site, not on each of its
  pages). In a test on 14 news and shopping sites, it declined the banner on
  6 of the 7 that showed one.
- **HTTPS first** (on): http:// pages load over HTTPS. When a site has no
  HTTPS, Steed loads it unencrypted after all (the status bar says so) and
  remembers the site until it quits. Local addresses, IP addresses and
  addresses with a port are left alone.
- **Secure DNS** (off, Settings → Privacy & security): looks up website addresses over
  DNS over HTTPS, with Cloudflare, Google, Quad9, Mullvad or any https://
  server (Other…). **On, with your computer's DNS if it fails** falls back when
  the provider can't be reached; **On only** never does, so sites stop loading
  instead. Its caption says what it does as set ("Off: your network can see
  which sites you look up"). It applies at once to every profile, incognito
  included. (Qt
  WebEngine has the setting, but PyQt6 doesn't expose it, so
  `browser/webengine.py` calls Qt's own function.)
- **Warn about dangerous sites** (on, Settings → Privacy & security): pages on public
  lists of phishing sites (OpenPhish, PhishTank and others) and sites that have
  recently served malware (abuse.ch URLhaus), from the
  [malware-filter](https://gitlab.com/malware-filter) project, are stopped with
  a warning page: **Go back**, or **Visit this site anyway** (until Steed quits).
  Downloads from them are refused. The lists are downloaded whole about twice a
  day into `~/.custom_browser/safe_browsing/`, so checking a page sends nothing
  anywhere. This is not Google Safe Browsing: new phishing sites can take hours
  to be listed.
- **Resist fingerprinting** (off): pictures and sound that pages read back
  (canvas, WebGL pixels, rendered audio and its analysis) get tiny changes, so
  sites cannot recognize this computer by them as easily. The changes are the
  same for a site however often it reads (a page that reads twice can't
  compare), in the page and in the frames and popups it makes (an empty,
  sandboxed frame's drawing functions, which browserleaks.com uses, give the
  same changed picture), differ from site to site, and change each time Steed
  starts, so a fingerprint site still calls the picture unique but sees a new
  one after a restart. Settings says so under the switch: test sites still
  call the canvas unique, since it differs per site and so can't be matched
  across sites. Browserleaks shows a signature no other
  browser has; Cover Your Tracks lists the canvas and audio as "randomized by
  first party domain" (and WebGL where the computer has it) yet still says
  "unique fingerprint", since it calls a browser randomized only when four of
  the values it compares across two sites change (it also compares plugins
  and processor cores). Navigator values (plugins, processor cores, memory, languages) and
  the graphics card's name stay as Chrome reports them: bot checks such as
  Akamai's refuse browsers whose values look made up, such as an empty plugin
  list. Incognito windows get it too. Some sites may misbehave; it applies to
  pages loaded afterwards.

The site menu (the lock, or the icon before the address) opens with a header
block that says how the page is protected, each line with its icon: whether
the connection is secure, how many ads and trackers were blocked on the page
(or why none were), and fingerprinting protection when it is on. Its
switches follow.

The site menu's **Forget this site when its tabs close** deletes the site's
cookies (it and its subdomains) when its last tab in the profile closes or
moves to another site, along with everything else it stores.

### Notifications

Agents replying or needing you, watches, routines, automations and your own
pages can notify you. Settings → General → **Notifications** chooses where:
**On my desktop** (the default), **Only inside Steed** (a note in the
top-right corner of the page area of the window you used last, not counting
incognito ones, beside the agent sidebar rather than over it; it goes after
ten seconds of you using Steed (not while you are in another
app, nor while the pointer is on it), except one that needs you, such as an
approval, which stays until you click it or close it; clicking it opens what
it is about), or **None**. **How often**: **Every time**, **At most one every 15 minutes** or
**At most one an hour** (what comes in between is gathered into one: "3
updates from Steed"), or **Only when something needs me**. Something that
needs you (an approval, a page an agent handed you, a watch or routine that
needs you to sign in, agents past their cost limit) always comes at once. An
agent's approval itself waits in the agent sidebar until you click its
notification (Settings → Agents → **When an agent asks for approval**); its
note inside Steed goes once you answer it.

Websites you allowed to notify you (Website permissions) follow the same
choices: on your desktop, or a note in the window of their profile that shows
the site, with the site's name above its message. Clicking it brings that tab
forward (and the page hears the click, as in Chrome); a site that closes its
notification, or sends a newer one in its place ("3 new messages"), takes the
old one down. An incognito window's sites never notify on your desktop, which
keeps notifications after they show: their notes appear only inside that
incognito window, as they come, and go with it.

### Clearing browsing data

**Tools → Clear browsing data…** (Ctrl+Shift+Delete) clears, for a time range
(last hour, 24 hours, 7 days, 4 weeks or all time) and the current profile:
browsing history, the download list (not the files), cookies and site data,
cached images and files, recently closed tabs and the crash log. Cookies and
site data for a range are those of the sites visited in it (with the cookies
they keep for their whole domain, as for www.example.com's `.example.com`
sign-in cookies); for all time, of every site in history or with cookies. Site data means everything a site
stores: cookies, local and session storage, IndexedDB, cache storage, service
workers and file systems. The cache can only be cleared whole. History and
downloads from before this version have no times, so only "All time" clears
them. **Also clear these whenever this profile closes** clears the chosen
kinds entirely each time the profile's last window closes (Steed waits up to
five seconds for site data).

The site menu's **Clear data for this site…** shows how much a site stores
and clears its cookies and data (it and www., and the addresses you visited
it at), in each of the profile's [containers](containers.md) too, as Firefox
clears a site in every container. **Forget this site when its tabs close** now clears its stored data
too, not only its cookies.

Steed asks Chromium for this through a hidden Developer tools page (Storage
clearDataForOrigin), without visiting the sites. It never sends an address
Chromium could read as something wider: clearing the malformed origin
`https://www.127.0.0.1` was measured to clear another site's storage too.

### Read aloud

**View → Read aloud** (`Ctrl+Shift+U`) reads the selection, or else the page's
article (as reader view finds it), sentence by sentence. A bar at the bottom
shows the sentence being read, with **Pause**, **Slower**, **Faster** (kept
for next time), **Voice** and **Stop**.

**View → Media → Read aloud voice…** (also **Voice** on the bar, and Settings → All pages) chooses who
reads:

- **The desktop's voices** (the default): speech-dispatcher, with any of its
  voices; add more with your system's packages (espeak-ng, RHVoice, a Piper
  module). Nothing leaves the computer.
- **Your speech service**: anything that answers OpenAI's `/v1/audio/speech`
  request, such as Kokoro-FastAPI (`http://localhost:8880/v1`), LocalAI or
  openedai-speech on this computer, or a hosted service over https. Give the
  model and, if you like, a voice (blank lets the service choose); a hosted
  service's key goes in the desktop keyring. The text is sent a sentence or so
  at a time, and the next one is asked for while one plays. Slower and Faster
  become the service's speed. Private windows always use the desktop's voices.

**Listen** plays a sample with what you chose.

### Site apps

**Tabs → Site apps → Install this site as an app…** puts the site in your applications
menu, with its icon, and opens it in its own window: no tab strip or address
bar, just the site. Links to other sites, and windows or tabs it opens, go to
a normal Steed window; the app window is not part of saved sessions. Starting
it from the menu runs `steed --app=<address>` (into the running Steed if there
is one). **Tabs → Site apps → Site apps…** lists them to open or remove (removing takes
the menu entry away). Kept in `site_apps.json`; menu entries are
`steed-app-*.desktop` in `~/.local/share/applications/`.

### Search what you've read

With **Remember what I read** on (Settings → General; off by default), Steed
keeps the text of web pages you finish loading in a full-text index on this
computer (`read_pages.sqlite` beside the profile's history, the newest 5,000
pages). Never kept: incognito pages, pages with a password field (sign-ins),
and sites you list under **Never remember these sites**. **History → Search
what you've read…** (`Ctrl+Shift+F`) finds pages by any words in them, with
where the words are and when you read it; **Open**, or **Ask agent about
these**, which drafts a message to your agent with the pages' text (you send
it). Clearing browsing history (all of it or a time range) clears this too.

Your agent can search it too (`steed_reading_search` and
`steed_reading_status`), as Agents → Agent permissions → **Search what
you've read** allows: **Ask** (the default) shows you the words it wants to
search for, with **Allow**, **Deny** and **Always allow searches**; **Always**
answers at once; **Never** refuses. An answer has the matching pages' titles,
addresses, when you read them, a snippet and up to 3,000 characters of each;
it is kept in memory only, not in the task's records. Nothing is searchable
unless Remember what I read is on, and never in incognito: it searches what you
read in the window you used last, not counting incognito windows.

### Saving pages

**Print…** in the ☰ menu (also under Tools; Ctrl+P) opens the system print dialog (printers, page
range, and Print to File for a PDF); a page's own Print button opens the same
dialog. Steed prints as Chrome and Firefox do on Linux: the engine makes the
page's own PDF, with the paper, margins, orientation and pages you chose. Its
text stays text you can search and copy, and pictures go in as the page had
them, so a long recipe is a few megabytes rather than a picture of every page.
Print to File saves that PDF, by default in Downloads under the page's title
(as Chrome's Save as PDF names it, never over a file already there), and a
note says where it went (click it to show the file in its folder). On a
printer, it goes to the print system
(CUPS's `lp`) with the dialog's other choices: copies and collating,
two-sided, black and white, and what you set under Options and Properties
(pages per sheet, odd or even pages, the printer's own settings); the PDF is
removed once `lp` has it, and a note says it was sent, or what the print
system answered. `print_with` in steed:config chooses another way:
**Pages drawn as pictures** (Qt WebEngine's own way, at 300 dpi: for a printer
that mis-prints PDFs, and what Steed does when the computer has no `lp`) or
**Your own command** (`print_command`, given the PDF: `{file}`, `{printer}`,
`{copies}` and `{title}` are filled in, and the file goes last when there is
no `{file}`). Right-click a selection → **Search … for "…"** searches it with your
search engine in a tab beside the page; **Open link in new window** opens a real
window.

**View → Save page as…** (Ctrl+S) saves the page as one file (`.mhtml`, with
its images and styles, opened again by Steed or Chrome), as HTML with a folder
of its files, or as PDF. Screenshots are under View → Take screenshot.

### When a tab crashes

When a page's process ends unexpectedly (a crash, or the system stopping it,
for example when memory runs out), its tab shows **This tab crashed** with
**Reload** and **Crash log…**. **Tools → Help → Crash log…** lists the last 200
crashes: when, which site (only the host; "incognito" for private windows) and
why, with no page content; **Clear** empties it.

### When a site refuses Steed

Some shops and banks sit behind bot checks (Akamai's, for example) that let in
only the browsers they recognise. Best Buy, for one, answers Steed (and other
Qt WebEngine and Chromium-based browsers it doesn't know) with **Access Denied**
or a reset connection (`ERR_HTTP2_PROTOCOL_ERROR`) whatever Steed sends: the
same pages open in Firefox from the same computer. Reddit sometimes asks to
"Prove your humanity" (a challenge you can complete) and, after a challenge it
didn't accept, answers "You've been blocked by network security". Rather than
leave that bare error, the tab shows **This site refused Steed** with **Open in …** (your
desktop's default browser if it isn't Steed, otherwise another browser
installed here), **Try again** and **Copy address**. A site's ordinary
"Forbidden" page (a page you may not see) is left as the site sent it.

Steed's own errors don't close Steed: an error in one part (a menu, a bar, a
page tool) is printed and kept in `~/.custom_browser/errors.log` (the newest
256 KB, readable only by you, tracebacks without page content), and the rest
keeps working. Without this, PyQt ends the whole program on such an error.
While an agent has a page, the guard that keeps your clicks off it fails
closed: if its check goes wrong, input to that page is blocked, not let
through. The test suite reports such errors too, and fails the run at the end
if there were any.

### Lumen: Steed's look

Steed's look is built on light. The page floats as a rounded card; around
it, behind the tabs and toolbar, is a soft field of light in the browser's
colours. The bars have no backgrounds or borders of their own: the buttons
and a capsule address field rest on the light.

- **The light follows the site.** It takes the colour the site declares
  (its `theme-color`), or else its icon's (on Steed's own pages, your accent
  turned a little), and flows from one colour to the next as you switch
  tabs. With a New Tab photo, everything starts from the photo's colours.
- **Cards.** The page is a card; in split view each side is one (the side
  you are on has a thin rim of the accent's light), and docked panels such as
  the agent sidebar are cards beside it. As in Chrome, they sit below the tab
  strip, toolbar and bookmarks bar, which keep the window's whole width: tabs
  stay readable with the sidebar open, and dialogs open on the page beside it.
- **Menus and buttons.** The browser menus keep related items together, with
  icons for the ones people look for (a tick takes the icon's place on items
  that are on). In dialogs, the main action is filled in the accent; Cancel,
  Later and Decline stay quiet and removals are marked in red.
- **Tab icons.** Steed's own pages have their own icons (New Tab, Welcome,
  Settings, History, Downloads, Passwords…); sites without an icon show a
  quiet globe.
- **Motion that answers you.** The current tab sits in a lit capsule that
  glides to the tab you pick (in dark mode, in every look, it also has a line
  in the accent colour on its outer edge, so it stands out); new tabs grow into place; switching tabs
  cross-fades the pages; toolbar buttons fade a capsule in under the
  pointer; the address field glows in the accent colour while you type;
  menus are frosted, rounded panels that rise into place.
- **Steed's typeface.** Mona Sans (SIL Open Font License, bundled in
  `browser/assets/fonts/`) for everything, with its wide cuts for titles and the
  New Tab's name. Steed adds the folder to its own font setup only; nothing is
  installed on your system.
- **Steed's pages.** Settings, the management pages, Welcome and the New Tab
  share the type, lit cards that catch a soft light under the pointer, round
  buttons and springy switches, titles that settle as you scroll, and one
  entrance as a page opens. A dialog of its own (a prompt, an agent's
  question) arrives as a window and has its words from its first frame.

**Style → Light and page** changes the look itself: the light's strength
and whether it follows sites, the page's corners, the space around it and
its shadow, the typeface (Mona Sans or your desktop's) and how wide titles
are. Your agent can change all of it too, with your review: a style
proposal's `lumen` part (strength, fixed light colours, card, type — see
the style guide agents are given) for what Steed draws itself, and its
`css` for everything drawn in HTML (tabs, menus, Steed's pages), using the
documented selectors and tokens such as `--steed-font`, `--stride` and
`#lit`.

**Settings → View → Animations and effects** sets how much of this runs:
*Full* (everything above), *Balanced* (the same look; colours fade but
nothing cross-fades, so no snapshot is kept), or *Minimal* (flat colours,
no motion, nothing extra in memory). Your desktop's reduce-motion setting
is always followed. With liquid glass the page
card floats over the frosted photo instead of the light, so bars, page edges
and the New Tab are one picture. Compact mode and fullscreen video are edge
to edge.

**Light or dark.** At the top of Style, **Theme** (Light or Dark) applies at
once to every window and Steed's pages. It is the same setting as **Settings →
View → Dark appearance**: change it in either place and the other shows it
(incognito windows are always dark). Beside it, **Colours** says where the
browser's colours come from: **From the New Tab photo** (the default: warm
with a desert, blue with the sea) or **Neutral greys**, the same whatever the
photo, for a plain grey dark. It applies at once to the profile, and is the
same setting as **Settings → View → Colours** and the New Tab's *Browser
colours*. Your own colours and CSS, and the browser colours one by one, are
folded away below it as advanced, and win over both. As in Chrome
(Settings → Appearance, then Customize Chrome), the everyday choices are in
**Settings → View**: dark appearance, the colours, the **Accent colour**
(Automatic, from the photo or theme; Blue, Purple, Teal, Green, Orange, Pink
or Red; or your own from the picker beside it, for this profile, at once: the
browser colour Style lists as *Accent: focus, selection, badges*), the
**Bookmarks bar** (Always, On New Tab only or Never, the same choice as View →
Bookmarks bar), where the tabs go (along the top or bottom, or down the left
or right side),
animations and simpler tabs and menus; **More in Style…** under View's
heading opens Style. Style has the rest of the look (tab style and size, liquid glass,
compact mode, colours, your own CSS), and Layout arranges the address bar's
buttons, the menus and the agent sidebar; the pages link to each other.

**One theme by default.** Everything takes its colours from one place: the
New Tab photo (with *Match the background*), or else the browser colours set
in Style, or else Steed's own. The bars, the light, menus, the New Tab and
Steed's pages (Settings, History, Downloads…) all follow it — *Style → Steed's
pages match the browser's colours* is on for everyone (it replaced the older
"pages take their colours from the photo"). Colours you choose by hand for
pages or the browser still win, and the matching can be turned off. Page
colours you choose, as Theme colours or in your own CSS at `:root` (for
example `:root { --bg: #16181d; --surface: #1f232a; --accent: #5ab0ff; }`),
colour the browser too: the window, the tab strip and the toolbar take
`--bg` and the accent, with light text when the background is dark. Setting
`--accent` alone also sets the accent's hover (`--accent-hover`) and the text
on accent buttons (`--on-accent`) to match, unless your CSS sets those too. A
rule for one page (`.search { --bg: … }`) stays on that page.

Whatever the photo, what is worked out from it stays readable. Light pages
take a pale wash of the photo's colour; dark pages and the dark toolbar take
its hue at a fixed depth, so a bright or pale photo never makes bright cards
under light text or a murky bar. The accent is a clear version of the photo's
hue, moved lighter or darker only as far as needed. In the tests this means
4.5:1 for text, links and help text (WCAG AA) and 3:1 for icons. Text on accent buttons is white or near-black,
whichever reads better (`--on-accent` for your own CSS). An accent you chose
yourself is kept as it is, with readable text on it (`browser/look/contrast.py`,
`page_colors` and `tint_colors` in `browser/look/chrome_style.py`).

### Browser colours

**Style → Browser colours** lists every colour of the browser around pages:
toolbar and current tab, tab strip, text and icons, other tabs' text, address
field, hover, pressed, lines and borders, accent, menus and the tab hover
card. Each shows its automatic value (from the theme, or from the New Tab
photo with *Match the background* on) and can be fixed with a colour picker;
**Automatic** under one returns it. Colours you leave alone keep following
the theme or photo, worked out from your fixed toolbar and accent. **Keep
these colours** fixes them all as they are now, so a new photo no longer
changes the browser; **All automatic** undoes that. The New Tab page uses
your fixed toolbar and accent too. Each swatch is a round dot with its name
beside it; pointing at one says its name and hex ("Accent · #355ed6"). Everything on Style but your own CSS is
saved as you change it, as in Settings, per profile (or for all profiles
with **Apply to: Every profile** at the top); your CSS waits for **Save CSS** (in its card), and says so
beside it until saved. Page colours (backgrounds, cards and text inside Steed's own
pages) are the separate *Theme colours* above them; each swatch shows the
colour the pages wear now (yours, your CSS's, or the photo's). By default Steed's pages
(New Tab, Welcome, Settings, Style and the other built-in pages) take their
colours from the photo too; turn off *Steed pages take their colours from the
New Tab photo* in Style to keep the plain theme. Theme colours you pick and
custom CSS still win. A tab about to show New Tab or another of Steed's pages
(a new window's first tab too) wears the page's background colour until the
page draws, so nothing flashes white in a dark theme; websites start on the
engine's white, as in Chrome, since many expect it.

### Menus

The ☰ menus (toolbar and New Tab) and their sections use the toolbar's
colours, including colours taken from the new tab photo, and are compact:
about Chrome's menu width, as tall as their items (long sections scroll).
The toolbar's ☰ menu itself starts with what people open it for, as in
Chrome and Firefox, each with its key: New tab, New window, New incognito
window; History, Downloads, Bookmarks; a **Zoom − 100% +** row with full
screen (the menu stays open while you zoom; a plain menu shows the three as
a sub-menu); Print…, Find in page…, Save page as…; Command palette…,
Settings…; then its sections, and **Quit Steed** last. It has no title or
footer, so it shows whole without scrolling on a laptop screen; on a shorter
one it stays below the button and its rows scroll. A second click on ☰ closes
it, and so does one click anywhere outside it and its open sub-menus. It has
the keyboard as soon as it opens, as other browsers' menus do: ↑ ↓ (Home,
End) move through it, a letter goes to the next row starting with it, → or
Enter opens a sub-menu at its first row, ← goes back, Enter chooses, and
Escape closes one panel at a time; the window's shortcuts (Ctrl+Shift+P, F11…)
close it and run. With *Simpler tabs and menus* (Settings → View) it is a Qt menu, as tall
as the screen allows, scrolling past it.
A sub-menu (such as Extensions ›) opens as its own panel beside the one it
came from (on its left when there is no room on the right), never over it.
Hovering only opens sub-menus; everything else (Settings, Downloads, …) needs
a click, and a pick closes every panel, the ☰ menu under a sub-menu's
sub-menu too. Steed's pages (Settings, Downloads,
History, Style…) open in their tabs from every menu, as `Ctrl+J` opens
Downloads; dialogs (Keyboard shortcuts, Manage extensions…) open beside the
click. A
section or sub-menu grows to fit its longest label and shortcut.
Rows have no boxes, and the thin scrollbar sits on the left. With Liquid
glass (and Steed's own look) both kinds of menu are rounded and lit, but
solid, so a page behind never shows through their words; Liquid glass stays
see-through on the bars and panels. To have see-through menus anyway, add your
own CSS in Style, for example
`html.glass body { background: color-mix(in srgb, var(--surface) 75%, transparent); }`.

### Compact mode

**View → Appearance → Compact mode** (Ctrl+Shift+K, or Style → Browser bars) gives the page
the whole window: the tab strip (when it is on top) and the toolbar float over
the page instead, shown while the pointer is at the top edge or on them, or
while you type an address (Ctrl+L), and hidden shortly after. The page does
not move when they appear. Side tabs stay beside the page. With Liquid glass
and a New Tab photo the floating bars are frosted over the page itself.

### Scroll bars

Steed's pages, menus and panels share one scroll bar: thin, rounded, in the
page's text colour, inset evenly from both sides, without arrows. Websites
get thin overlay scroll bars that take no space and show while you scroll or
point at them (sites that style their own keep theirs). To have websites use
classic scroll bars, set `"thin_scrollbars": false` in
`~/.custom_browser/config.json` and restart Steed.

### Liquid glass

**View → Appearance → Liquid glass** (also New Tab's Customize panel, or the
Style page's Browser bars section) switches the profile to a glass look: tabs
become frosted pills lit by the accent colour (the current one, along the top,
grows out of the toolbar with curved feet), the toolbar and address field
get a glossy, lit-from-above finish, hover cards turn translucent, and the new
tab's search box, buttons and panel become blurred glass. With a New Tab
photo or image (and *Match the background* on), the picture becomes the
background of the whole window: the menu bar, tab strip and toolbar show its
top as frosted glass and the New Tab page shows the rest, lined up (redone
when the window is resized; kept in `~/.custom_browser/frost/`). The current
tab and the toolbar share one glass tint over it (side tabs, set in Style →
Tabs & toolbar, become a frosted sidebar the same way); its outline runs straight
down its sides into a fine line along the bottom of the tab strip. A toolbar or
tab strip colour fixed in Browser colours turns this off. Glass menu panels
paint the browser behind them (frosted inside their smooth rounded shape),
so they need no see-through windows from the desktop; the top menu bar's
native menus are glossy, square panels. The new tab's search box, buttons and panel are
blurred glass that bends the photo
behind it slightly, with a slow sheen. With *Match the background* on, the
glass takes the photo's colour too. Motion is reduced when the system asks
for it. Off by default; existing style settings are kept when it is added.

### Bars and hover cards

The top menu bar and the bottom status bar are hidden by default; the
toolbar's ☰ button and the new tab's ☰ open the same menus (the toolbar's ☰
starts with New tab, New window, New incognito window (or New private profile
window, or both, as Settings → Privacy offers), History, Downloads,
Bookmarks, a Zoom row, Print, Find, Save page as, Command palette and
Settings, above the menus, and ends with Quit), and View → Show
top menu bar (Ctrl+Shift+M) or Show bottom status bar brings them back. With
the status bar hidden, its messages (not loading progress, nor which tab of how
many is selected; "Declined the cookie banner", "Saved…") show for a few
seconds as a note at the bottom middle of the window, in the toolbar's
colours the other way round, so they stand out in light and dark. Over one of
Steed's own pages, whose messages show at their foot (Memory's Free memory
now), the note shows at the top of the page instead, never over them; those
messages go after ten seconds, or at your next action there. A click
anywhere takes the note away; "Saved to your bookmarks" shows for two
seconds.

Hovering a tab shows one card: its title and site, its state (frozen,
unloaded, kept loaded, pinned) and, with previews on, a snapshot: live for
the tab you are on, and for others as they were last shown (taken when you
leave a tab and when a page finishes loading while shown). With Liquid glass
the card is frosted over what is behind it. The card stays on the screen
(at the strip's right end it moves left), and shows only while the pointer
is really on a tab (not after a tab's menu or a box took it elsewhere). When a new photo changes the
browser's colours, they fade into the new ones instead of jumping. Cards are all one width, as in Chrome; Settings → **Same width for
every tab card** off makes each as wide as its title.

### Search keywords and completing addresses

Type a keyword, a space and your search in the address bar: `w steed browser`
searches Wikipedia, and the suggestion list leads with that search. Built in:
`w` Wikipedia, `gh` GitHub, `yt` YouTube, `r` Reddit, `so` Stack Overflow,
`maps` OpenStreetMap, `ddg` DuckDuckGo, `g` Google, `pypi` PyPI. They are
listed under the search engine in **Settings → General** (search Settings for
"keyword"); **Edit search keywords…** there (also Tools → Search
keywords…) adds your own search with a keyword (a keyword of 1–12 letters or
digits, a name, and an `https://` address with `{q}` where the search text
goes; up to 50), changes one (select it, edit it below, **Save keyword**; a
built-in one you change becomes yours) and removes one, built-in ones too
(**Bring back Steed's keywords** restores those).

A site's search that finds nothing ("No results", "Did you mean", or
Wikipedia's "Showing results for" another search: `w Sony WH-1000XM6` found
no article and listed cars) gets a quiet bar above the page: "Wikipedia found
no match for “…”" with **Search DuckDuckGo** (your search engine), which
searches the web for the same words in that tab. Nothing changes by itself:
`w` still goes straight to an article whose title matches, and the bar goes
with its page (`browser/navigation/keyword_bar.py`). Keywords that search the web themselves
(`g`, `ddg`) never show it.

Typing the start of a site you visit or bookmarked fills in the rest of its
name, selected, so Enter goes there; keep typing to override it or press
Backspace or Delete to drop it. Sites you visit come first, ranked by how many
of your history's pages they have, then by how recently; then your bookmarks. It completes site names only (not paths, and not text with a
space). **Complete addresses as you type** in Settings turns it off.

### Importing from another browser

**Tools → Import and sync → Import from another browser…** (also **Settings → General → Import
from another browser**, and Import in Settings → All pages) lists the Chrome, Chromium, Brave,
Edge, Vivaldi and Firefox profiles on this computer (including Snap and Flatpak
installs, by each browser's own profile names) and imports into the current
profile: **bookmarks** (top folders become labels; existing addresses are
skipped; the 10,000-bookmark limit applies), **history** (the latest 10,000 web
pages) and, from Firefox, **open tabs**, which become a saved group "Open tabs
from Firefox" (Tabs → Saved groups). Chromium keeps open tabs in an
undocumented binary format, so they are not imported. Steed reads copies of the
other browser's files in a temporary folder, so that browser may stay open and
its files never change. Not available in incognito.

**Import a bookmarks file…** (in the same dialog, and on Welcome's "Bring your
things" step) opens the file chooser for a bookmarks file instead: the HTML
export every browser makes, a Chrome-family `Bookmarks` file, or Firefox's
`places.sqlite`. It works whether or not another browser was found here.

### Extensions

Steed runs Chrome extensions (Manifest V3). Each profile has its own
extensions, as each has its own sign-ins: one added in Work is not in Global
unless Global brings it in (below). The question before adding says which
profile it goes in and that your other profiles can bring it in, Manage
extensions says whose extensions it lists (its own, and any it brings in),
and the puzzle menu of a profile with none says so ("No extensions in Global:
each profile has its own"). A new profile
can start with the extensions of the window it is made from, brought in
(listed "from Global", each its own copy following Global; nothing is
installed twice): Settings → Profile → New profile, **Bring in this window's
extensions too** (on unless you switch it off), and **Profile → New profile
in a new window** (Ctrl+Alt+N), which asks nothing and says so. The puzzle
button in the toolbar
(also **Tools → Extensions**) lists the switched-on extensions with their
icons, in Steed's own menu like ☰ (under the button, its right edge on the
button's); choosing one opens its popup under the button, at the size its page
asks for (up to 800 × 600, as in Chrome; Escape or clicking elsewhere closes
it). It also offers **Manage extensions…**, **Browse Chrome
Web Store** and **Add from Chrome Web Store link…**.

**Bring in extensions from your profiles.** Off by default. Manage extensions
has a quiet **Bring in extensions from your profiles…** while another profile
has an extension this one hasn't installed itself (a profile's empty puzzle
menu offers it too, and the private profile's menu and Settings use the same
words; it opens in Manage extensions' place, which comes back when it
closes): your other profiles' extensions, a switch each, so your Global profile's uBlock can run
in Work too (`extensions_from` in steed:config). Each one switched on runs
in this profile as its own copy, loaded from the other profile's installed
one (nothing is copied): with its own settings and data here (a password
manager is signed in to separately) and its own background in memory. A tab
already open runs it once it loads again; the first tab of a window that
starts the profile (its first window this session, or the private profile's)
waits for its copies to load, 3 seconds at most, so they reach its first page
(Steed's own pages, and profiles that bring nothing in, don't wait). It is listed in Manage extensions
and the puzzle menu with a small "from Global" note, its popup and toolbar
button work as the profile's own extensions' do, and **Stop using here**
lets it go (a note says so, and that Bring in brings it back). Steed's own stand-ins (page menu items, badges, scripting,
offscreen documents, notifications, bookmarks, history, recently closed
tabs, opening tabs, network rules) answer it as they do the profile's own:
with this profile's bookmarks and history, in its windows. With **Run
extensions in container tabs too** on, the profile's containers run their
own copy of it as well (with what containers' copies get: no page menu
items, badges or scripting).

It follows its own profile: switched off, updated or removed there, it is
here too at once (removed, the choice goes as well). There, Manage extensions
says where else it runs ("Work and the private profile use it too"), says so
again when it is switched off, and Remove's question (Remove always asks,
Cancel first) says it goes from them too. A profile renamed keeps
its choices, both what it brings in and what others bring in from it (they
load again from its new folder); deleted, they go. One installed in this
profile itself wins over a copy of the same extension, which isn't offered:
the same by its id, or else by the name and description it shows (from its
own languages when it names itself "__MSG_…__"; one added from a folder in
two profiles gets an id of its own in each). An extension in two of your
profiles is offered once. A copy's background is watched while it starts, as a newly
installed extension's is: closing Steed waits for it, and neither the
profile it runs in nor the one it is from is deleted or renamed meanwhile
(Qt WebEngine 6.11 crashes when a profile goes then; Settings says the
profile is still in use, try again in a moment).

**Finding and adding.** Browse the Chrome Web Store in a tab: on an
extension's page a bar offers **Add to Steed** (the store's own "Add to
Chrome" button needs Chrome, and the bar says Add to Steed works even when the
store shows "Item currently unavailable" or "Switch to Chrome?", which are
about Chrome; Steed leaves Google's page as it is). Steed downloads the extension from the address
Chrome itself uses, then shows what it is and asks, in one of Steed's own
dialogs: its icon (small and crisp), "Add uBlock Origin Lite?", then first
what it can do in plain words ("Read and change everything on all websites",
"See the addresses and titles of your tabs", "See and reopen your recently
closed tabs"…) and, plainly, what Steed
doesn't give extensions that it asks for (for one asking for downloads: "…
will install and run. Steed doesn't give extensions downloads, so only the
parts of it that need it won't work"),
then what it is, which profile it goes in and its version, with **Add
extension** and Cancel. uBlock Origin Lite, for one, asks for user
scripts: its built-in lists still block, and only its custom filters need
them. Cancel (or a failed download) leaves the bar offering the extension
again. While it installs the status bar says "Adding Vimium…", and "Vimium is
added." once it is in. Once it is added, pages you opened before don't have it
until they load again (as in Chrome): the bar says so and offers **Reload N tabs**, the open
tabs of this profile it runs on (its content scripts' sites, or with none the
sites it may use; not the store's own pages), named in the bar and listed in
the button's tooltip. A tab playing media or holding text you typed is asked
about first (**Reload the other N** leaves those as they are, **Reload all**
reloads them too), as a reload would stop the video or lose the draft. The offer stays on the tab it
was added in until you reload them, close the bar, or that tab closes or
leaves the extension's page; it never comes back (on the store page reopened
with Ctrl+Shift+T, say). One added from a file says the
same in the status bar. You can also paste a store address, or add an
unpacked folder, a `.zip` or a `.crx` file in Manage extensions. Manifest V2
extensions are refused (current Chrome no longer runs them either). The store's
signature on a `.crx` is not checked.

**Just installed.** A newly installed or switched-on extension's background
can take a while to start (the official Bitwarden extension's took about a
minute in testing), and Qt WebEngine 6.11 crashes if its profile closes before
then. Steed checks each such background until it is active; closing the last
window in the meantime shows "Finishing setting up …" and closes when it is
ready (at most two minutes; closing again quits at once).

**Password managers.** Bitwarden's extension (2026.10.2) installs and runs;
filling a login with it has not been checked on a real desktop yet. 1Password's
extension has not been tried (it also needs the 1Password app or account to
pair with). Manage extensions says the same. Without either extension you can
import their exports into Steed's Passwords, or unlock your Bitwarden vault
with Tools → **Bitwarden…** so Steed fills its logins (see Passwords).

**What works.** Qt WebEngine 6.11 runs content scripts, popups and background
service workers, but gives extensions only part of Chrome's APIs (`alarms`,
`declarativeNetRequest`, `i18n`, `management`, `offscreen`, `runtime`,
`storage`, a nearly empty `tabs`, `webRequest`). Steed adds its own stand-ins
(`extension_shim.js`), run first in each extension's background, pages and
content scripts:

- **tabs**: each content script keeps a connection to its background, which
  keeps the list of tabs it runs in, so `tabs.query`, `tabs.get`,
  `tabs.sendMessage` (to the content script's `runtime.onMessage`),
  `tabs.update` (to navigate) and the tab events work for those tabs. Messages
  and ports from content scripts carry `sender.tab` and `sender.frameId`,
  which Qt leaves out. Qt runs content scripts in frames too (`all_frames`,
  and `match_about_blank` for empty and `srcdoc` frames); a frame learns its
  tab from the extension's script in the page above it, which vouches that
  the frame is really one of its own (the page cannot pose as one), so a
  frame's first messages wait for that (at most five seconds).
  `tabs.sendMessage` without a `frameId` reaches every frame of the tab, and
  with one only that frame, as in Chrome. Popups ask the background. Before a popup opens or the
  toolbar button is clicked, Steed tells the background which tab the window
  shows, so an extension with no content script there (uBlock Origin Lite)
  still finds the active tab. Tab ids last one page load.
- **offscreen**: Qt's own offscreen documents end the whole browser (a crash
  in Qt WebEngine 6.11), so Steed opens the document itself as a hidden page
  of the extension: `offscreen.createDocument`, `closeDocument`,
  `hasDocument` and `runtime.getContexts` (for `OFFSCREEN_DOCUMENT`) work as in
  Chrome, one document per extension, from the background or the extension's
  pages. It closes when the extension is switched off or removed.
- **declarativeNetRequest** (content blockers' network rules): Qt WebEngine
  6.11 stores rules but never applies them, `updateDynamicRules` never
  finishes and `updateSessionRules` ends the whole browser. Steed keeps all
  three kinds itself (`extension_rules.py`) and applies them in the profile's
  request filter, ahead of ad blocking: the extension's packaged rulesets (read
  when it is switched on, in the background, filed by domain so tens of
  thousands of rules stay fast — by domain, by a whole word of their pattern and by the sites they apply on; uBlock Origin Lite's 18,951 default rules take about 0.2 ms a request; `updateEnabledRulesets`, `getEnabledRulesets`,
  `updateStaticRules` and `getDisabledRuleIds` work), dynamic rules and session
  rules. Conditions: `urlFilter`
  (`||`, `|`, `^`, `*`) or `regexFilter`; request and initiator domains and
  their exclusions; resource types (all but `main_frame` by default); methods;
  first or third party. Actions: block, allow, allowAllRequests (everything on
  a page whose address matches), upgradeScheme, redirect (url, extensionPath,
  regexSubstitution, transform with query parameters) and setting request
  headers. A site's own redirect that a rule moves loads afresh at the
  address it redirects to, and the rule moves that load (Qt WebEngine fails
  a redirect whose address a filter changes; only after a GET, so no form is
  sent twice). Response headers and appended or removed request headers are
  skipped (a request filter cannot change them). Dynamic rules are kept in
  `steed_rules.json` in the profile's extension folder until the extension
  removes them or is uninstalled (ruleset choices in `steed_rulesets.json`);
  session rules last until Steed quits or the extension is switched off.
- **i18n.getMessage**: in the background Qt's ends the worker, and in the
  extension's pages (its popup, options) it answers "" for every message;
  Steed answers it from the extension's own `_locales` (the default locale,
  then the language, then the exact locale), with placeholders and `$1`–`$9`.
- **Older installs**: when Steed's stand-ins change, extensions installed with
  an older Steed are built again at startup, keeping their id and data.
- **storage.sync**: Qt's fails on every call; Steed keeps it in local storage
  (it does not travel between computers).
- **permissions**: answered from the extension's manifest (no prompts).
- **notifications**: shown through the web Notification API.
- **contextMenus**: items appear in the page's right-click menu (in a
  submenu named after the extension when it has several), for the contexts they
  ask for (page, selection with `%s`, link, image, video, audio, editable) and
  their URL patterns; checkboxes and radio items keep their state; clicks reach
  `contextMenus.onClicked` with the tab. Items are kept across restarts, as
  Chrome keeps them.
- **scripting**: `executeScript` (a function, also async, or files),
  `insertCSS`/`removeCSS` and `registerContentScripts` run in the tab, in a
  script world of the extension's own (or the page's, for `world: "MAIN"`):
  in its top frame, in every frame with `allFrames`, or in the frames named
  by `frameIds`. Steed finds a frame below the top one by its address, so
  each result carries the id the extension's content scripts there have (-1
  where it has none, or two frames show the same address). Registered
  scripts with `allFrames` run in every frame, and with
  `matchOriginAsFallback` in empty frames (`about:blank`, `srcdoc`) and
  `blob:` pages of a site they match too. These worlds have no `chrome.*`
  APIs, unlike Chrome's.
- **action**: badge text, colour and title (for every tab or one) show on the
  extension's pinned button; an extension without a popup gets
  `action.onClicked` when its button or menu entry is clicked.
- **commands**: an extension's suggested shortcuts work in Steed's windows
  (unless Steed already uses the keys), reaching `commands.onCommand`;
  `_execute_action` opens its popup. Pinned buttons also have Alt+Shift+1–9.
- **userScripts, sidePanel, windows**: calls succeed without effect, so an
  extension using them still starts.
- **bookmarks, history, sessions**: for an extension asking for them in its
  manifest (others have none of these, as in Chrome), Steed answers from the
  extension's own profile, never another profile's or incognito's
  (`extension_data.py`), and tells it what changed, in a Steed window, by sync
  or by an extension: `onCreated`, `onRemoved`, `onChanged` and `onMoved`
  for bookmarks (more than 100 changes at once, such as an import, come as
  `onImportBegan` and `onImportEnded`), `onVisited` and `onVisitRemoved`
  for history, `onChanged` for sessions. The extension's background and its
  pages (popup, options, a tab of its own) have them.
  - **bookmarks**: `getTree`, `getChildren`, `getSubTree`, `get`,
    `getRecent`, `search`, `create`, `update`, `move`, `remove` and
    `removeTree`. Steed keeps one list of bookmarks, all on its bookmarks bar,
    so extensions find them under Bookmarks bar; Other bookmarks stays empty,
    and what an extension adds there (Chrome's default place) goes on the bar.
    As Steed keeps them: one bookmark per address (adding an address again
    moves and renames the one there), web addresses only, no dates added, and
    no empty folders (one an extension makes lasts until Steed quits unless
    something is put in it). A folder's id comes from where it is; one renamed
    or moved keeps its id until Steed quits.
  - **history**: `search` (the last day unless asked for more), `getVisits`
    (Steed keeps a page's last visit and how many there were, so it gives
    one), `addUrl`, `deleteUrl`, `deleteRange` and `deleteAll`, as Steed's
    own Clear browsing data does them.
  - **sessions**: `getRecentlyClosed` (the tabs and windows Ctrl+Shift+T
    brings back; their addresses and titles only for an extension with the
    `tabs` permission, as in Chrome), `restore` (in the profile's window) and
    `getDevices` (none: Steed's sync does not share open tabs).
- **search**: for an extension asking for it (others have no
  `chrome.search`, as in Chrome), `search.query` searches for the words with
  the search engine you chose in Settings: in the tab the window shows, the
  tab named by `tabId`, a new tab or a new window (`disposition`).

Scripts Steed injects for an extension (`executeScript` and registered
content scripts, outside `world: "MAIN"`) get a small `chrome` object:
`runtime.id`, `getURL`, `getManifest`, `runtime.sendMessage` to the extension's
background (which sees `sender.tab`, `sender.url` and `frameId` as in Chrome,
though a frame below the top one passes as the top one)
and `chrome.storage` (local, sync, session); `runtime.onMessage` receives
`tabs.sendMessage` in the top frame (along with the extension's content script
there; the first answer from a listener wins). They reach Steed through the page's console with
a token only that script world holds, so the page cannot pose as the
extension.

- **tabs.create, tabs.remove, tabs.update (active), windows.create**: from the
  background they open, close or select tabs and windows in Steed, but only
  web pages and the extension's own pages.
- **runtime.openOptionsPage** and Manage extensions' **Options** open the
  extension's options page in a tab.
- **webNavigation**: before-navigate, committed, DOM-content-loaded,
  completed, history-state and error events for the top frame of Steed's tabs,
  for extensions that ask for the permission; `getAllFrames` and `getFrame`
  give each tab's top frame and the frames the extension's content scripts
  run in, with their parent frames, so Vimium's link hints reach into
  frames. A frame whose page above has none of the extension's scripts is
  listed only when the top page has them. Frames the content scripts run in
  (`all_frames`) also get before-navigate, committed, DOM-content-loaded and
  completed, in Chrome's order, with the ids the frame list and
  `tabs.sendMessage` use and the frame above as parent; before-navigate comes
  as the frame's page starts (Steed learns of a frame from the script
  there), and a frame that loads another page gets a new id. Frames without
  the extension's scripts get none.
- Errors: uncaught errors and `console.error` in the background, and errors in
  its pages, are kept (the latest 50); Manage extensions shows them under
  **Errors…**.

These reach Steed through a hidden page of each extension
(`steed-bridge.html`, added when Steed installs it), which talks to the
extension's background and to Steed. Steed matches the stand-ins' tab ids to
its own tabs by the document's start time (`performance.timeOrigin`, the same
in every script world of a page), so two tabs showing the same page stay
apart; before a page has finished loading it falls back to address and
title.

Tested with real store extensions: Dark Reader darkens pages; uBlock Origin
Lite starts and its popup works (the site, its filtering-mode control and its
tools, in its own words). Qt WebEngine does not apply
`declarativeNetRequest` rules, so Steed applies them itself (above); blocking
with uBlock Origin Lite on a real site still needs a desktop check. A test checks the engine's API list, so it is updated when Qt changes.

**Managing.** Manage extensions shows each extension's icon, version, source
and permissions; **Switch off/on** and **Remove** manage them. **Pin to
toolbar** (here, in the puzzle menu's **Pin to toolbar**, or on the bar of
the store page you added it from, which offers it once it is added) gives an
extension with a popup its own toolbar button; as in Chrome, a new extension
starts under the puzzle button. **Site access…** limits an extension to the sites
you list (and their subdomains), or lets it use every site it asks for; Steed
installs it again with its site access and content scripts narrowed, keeping
its settings and data. Links a popup opens become tabs.

**Updates.** Steed checks the Chrome Web Store for newer versions once a day
(and with **Check for updates**). An update asking for nothing more than the
installed version installs by itself; one asking for more waits, shown in
Manage extensions, until you choose **Update…** and agree. Updates keep the
extension's settings and data.

**How Steed installs.** Each extension keeps its own files in the profile's
`extension-sources/<id>`, and Steed installs a copy built from them with a
fixed id (store extensions keep their store id, from the key in the `.crx`;
others get a key Steed makes), its stand-ins added and any site limit applied.
Qt WebEngine cannot replace an installed extension, so updates and site
changes remove and install again; the fixed id keeps its storage. Each profile has
its own extensions, kept in its storage folder; Qt loads them switched off at
every start, and Steed switches back on the ones you left on
(`extensions.json`). Incognito windows have none, and no puzzle button.

**Sync.** Extensions from the Chrome Web Store sync with your other computers
(Tools → Import and sync → Sync…): each computer downloads and installs the ones another
added, removes the ones another removed and follows switching on and off,
without asking again. A download that fails is tried again at the next sync or
start. Extensions added from a folder or file stay on their computer.

Earlier Steed versions could not enable extensions: Qt WebEngine 6.10/6.11
crashes when a profile's storage folder is set after the profile exists (the
profile's preferences are replaced under Chromium's extension code). Steed now
creates profiles with `QWebEngineProfileBuilder`, folders set first; PyQt 6.11
does not expose the builder's constructor, so `browser/webengine.py` calls Qt's own.

### Sync between computers

**Tools → Import and sync → Sync…** keeps your computers in step through a
folder you choose (Syncthing, Nextcloud, Dropbox, a USB stick), with no Steed
server: see [Sync between computers](sync-and-sessions.md#sync-between-computers).

### Reading list

**View → Save to reading list** (or the tab menu) keeps the page to read later.
When reader view finds an article, its text is kept too (not its images), so
**View → Reading list…** can open it with **Read offline** in reader view even
without a connection or after the page changes; the list marks those
"(offline)". **Open** loads the live page and marks it read; **Mark
read/unread** and **Remove** tidy the list. Unread pages come first, newest
first. Saving a page again refreshes it and marks it unread. Each profile keeps
its own list (up to 500 pages) in `reading_list.json`; incognito keeps none.

In reader view (also when reading offline), select text in a paragraph and
press **Highlight** (it shows in the toolbar once words are selected, as
in Chrome and Firefox); click a highlight to add or change its note
or to remove it. Highlights are kept per article in `reader_notes.json` (incognito: while
reading only). **Export as e-book…** in the Reading list puts every article
kept for offline reading into one EPUB file, a chapter each.

### Screenshots

**View → Take screenshot** saves (as PNG, asking where; Ctrl+Shift+S saves the
full page) or copies either the **visible area** or the **full page**. The full
page is captured by Chromium itself through a hidden Developer tools page, so
the page is neither resized nor scrolled; pages longer than 16,384 pixels are
cut there (the status bar says so). Close Developer tools for the tab first.
Steed pages and other non-web tabs capture their visible area.

**Edit full page… / Edit visible area…** open the screenshot in an editor first:
drag to **Crop**, **Highlight** (a yellow, see-through box) or **Hide** (a solid
black box, for names or numbers you do not want to share); **Undo** steps back,
then **Copy** or **Save…**.

### Translating pages

**View → Translate page** translates the current page; choosing it again shows
the original. With a LibreTranslate-compatible service set in **Settings →
Translation** (for example one you run yourself), Steed collects only the
page's visible text in its own script world (not code, scripts or form fields),
sends that text in batches of up to 50 pieces or 5,000 characters, without
cookies and without the page's address, and writes the translations back in
place. **Translate into** defaults to your system language. With no service
set, Steed offers to open the page in Google Translate's page proxy, which
sends Google the page's address (Google loads it itself, without your
sign-ins). API keys are not supported: they would have to be stored like
passwords.

**A translation service on this computer (optional).** `browser/setup_translation.py`
installs LibreTranslate (open-source, offline translation) in its own Python
environment under `~/src/steed-libretranslate`, with CPU-only packages, and
points Steed's setting at it:

```bash
.venv/bin/python -m browser.setup_translation install --languages en,de,fr
.venv/bin/python -m browser.setup_translation start     # http://127.0.0.1:5000, this computer only
.venv/bin/python -m browser.setup_translation status
.venv/bin/python -m browser.setup_translation stop
.venv/bin/python -m browser.setup_translation uninstall # removes it and clears the setting
```

Each language's model downloads the first time it starts (about 100 MB each);
the packages themselves are a few gigabytes. Start it again after a restart.
The script's steps are tested; a full install has not yet been run on the
development machine.

### Tab quick actions

The tab menu also has **Copy clean link** (the address without tracking
parameters such as `utm_…`, `fbclid`, `gclid`, `mc_eid`; other parameters keep
their order), **Duplicate with history** (a copy whose Back and Forward lead
where the original's do) and **Send tab to profile ▸** (opens the page in
another profile's window, or a new one, or an incognito window, with that
profile's sign-ins, and closes it here unless it is the window's last tab).
**Send to your phone…** (also Tabs → More tab tools) shows the page's address as a
QR code: point your phone's camera at it and the page opens there. Nothing is
sent anywhere, the address leaves out tracking parameters, and very long
addresses (over about 2,300 characters) can't fit in a code. Steed draws the
code itself (`browser/page_tools/qr.py`); the tests check every code size with the zbar
scanner.

### Media controls and Mini player

While a tab plays sound, a media button appears in the address bar (a
`media` toolbar component): a pause icon and the title cut short (about
100 pixels), the whole of it in its tooltip, on a filled chip with room on
both sides so it reads as a control; once paused, a play icon and
**Paused**, and after two minutes paused (or at once when another tab is in
front) the play icon alone, as Chrome's media button, still there to resume
it. Paused, pointing at it brings its title back, and its tooltip names the
title and the site ("Paused: Lofi hip hop radio · youtube.com"). Its menu offers **Pause/Play**,
**Mute tab**, **Go to tab** and **Open mini player**; **View → Media → Play or pause
media** and **View → Media → Mini player** do the same. The title comes from the site's
Media Session information when the page's own title agrees (a video's title
is in its page's), otherwise the tab title: during a YouTube ad the Media
Session title is the ad's, so the button keeps the video page's.

Qt WebEngine turns off the web's picture-in-picture, so the **Mini player**
moves the playing tab into a small window that stays on top and shows only
the video (the page's largest or playing video, enlarged with Steed's own
styles; the rest of the page, such as the site's header, is hidden). It opens
at the video's shape with the video's picture already in it, and you stay on
the tab you were on: its place says the video is playing in the Mini player,
with **Back to tab**. Drag the Mini player anywhere to move it, or its edges
and corners to resize it. Pointing at it shows **Pause/Play**, **Back to tab**
(the tab in its window, still playing) and **✕** (closes it; the video keeps
playing in its tab, as in other browsers). Selecting the tab in the strip,
closing the Mini player or closing the tab brings it back.

Steed also registers as a desktop media player (MPRIS, as
`org.mpris.MediaPlayer2.steed.instance<pid>`), so keyboard media keys and the
desktop's sound menu can play and pause, and show what is playing. It controls
the tab that played sound most recently.

### Reader view

**View → Reader view**, **F9**, or the book in the address bar (beside the
star; it shows when a page reads as an article, by the same check Firefox
uses; while the page is in Reader view it becomes a **Reader** pill in the
accent colour, and a click on the pill leaves) shows the current page's
article as plain, calm text over the tab: site name, title, author, an estimated reading time,
then headings, paragraphs, lists, quotes, code and pictures. A caption goes
under its picture and shows only with it (not while the picture is still on
its way, nor with pictures turned off); one with no picture beside it is left
out. Footnote markers
(a raised link to a note, "[2]", "[citation needed]") are left out so their
numbers never run into the words; the notes themselves stay. The toolbar is
a few small groups, each saying what it does when pointed at: the text size
(**A−**, the size, **A+**; 14–30 px), the colours as four swatches (**Match
theme**, **Light**, **Sepia**, **Dark**), the typeface (**Serif**, a book face,
or **Sans**, Steed's own; your own serif through Style's CSS,
`--steed-serif-font`), the line length (**Narrow**, **Medium** or **Wide**: about
60, 68 or 80 characters; any from 45 to 100 as `reader_width` in
steed:config), and **Pictures**; all are remembered. **Match theme** (the default) takes its colours from the New
Tab photo and sets the text on a frosted card over a soft blur of it, with a
glass toolbar (light or dark with the theme; plain colours without a photo). **F9**, **Esc**, the **×** at the toolbar's end or the
lit book in the address bar returns to the page, as does
following a link in the tab. A link left focused on the page (Find's Escape
focuses the match) loses its focus when reader view opens, so a site's
preview of a focused link (Wikipedia's) doesn't open on the way back.

**Finding a page's article** (Settings → General) picks the extractor:
**Defuddle** (the default; the extractor of Obsidian's web clipper),
**Readability** (Firefox's reader mode) or **Steed's own** small heuristic.
Defuddle and Readability come with Steed (`browser/data`, MIT and Apache-2.0)
and run in Steed's script world; their article becomes the same plain text
blocks, spaced as the page shows them (Defuddle put a space between inline
elements, so Wikipedia's /vɪm/ read "/ v ɪ m /"), and when one finds no
article Steed's own has its turn. On 18 live
pages Steed's own picked the wrong part of 5 (a photo caption on the BBC,
Wikipedia's reference list, a two-line epigraph on an old-style essay site)
where Defuddle found the article. When the article holds less than a third
of the page's prose (Tom's Hardware's buying guides mark their picks hidden
while a sign-up wall decides, and every extractor dropped them), Reader view
shows the page's main content instead (the visible part holding most of its
prose, without menus) and says so under the title. The same choice serves
Read aloud and the reading list. **When an agent reads a page** sends it the
article (as Markdown with headings and lists, link addresses left out so the
text fits; Defuddle reads the page once for both its HTML and its Markdown) or
everything on the page; pages with no article always send everything, and so
do pages whose article holds less than a third of their prose (an extractor
can drop a buying guide's picks as clutter). A page that gives no text, or
doesn't answer in time, goes with a note saying so and what to do (select the
words and Ask agent ▸ About selection), which the chat shows you too. This
covers `@` questions, tabs attached in the chat, skills that use the page,
`browser.read_tab` and Compare Tabs.
A PDF counts too: Chromium's PDF viewer gives page scripts no text, so Steed
fetches the file from inside the tab (with its sign-in, usually from the
cache) and reads its text with Qt's PDF module, the first 400 pages and up to
40 MB.

The article is found by a script in Steed's own script world (the page cannot
see or change it): the element with the most paragraph text wins, with menus,
sidebars, related links, comments and hidden text left out. Only plain text
comes back; the reader page inserts it as text under strict content rules with
no network access, so nothing from the site runs or loads there.

Images the article shows at a useful size (up to 30) are downloaded by Steed
itself, without cookies, then given to the reader page as inline data: at most
2 MB each and 12 MB per article, and only PNG, JPEG, GIF, WebP or AVIF as
recognised from the file's own bytes (never SVG). **Pictures** in the reader's
toolbar turns them off and on; the choice is remembered. Pages with less than about 400 characters of article text say
"Reader view found no article on this page".

### When a page doesn't load

A site that can't be found, refuses or drops the connection, takes too long,
or has a certificate Steed can't trust shows Steed's own page in its tab, in
your light or dark colours, instead of Chromium's: what happened in a few
words ("Can't find example.tset"), one line of help, **Try again**, **Search
for it** and **Ask agent** (opens the agent sidebar with the address and the
error, for you to send; not in incognito or with agent features off). A name
that isn't found offers **Did you mean …** when a site in your history,
bookmarks or a short list of popular sites is a typo or two away, and a
site that may be gone offers **See an archived copy** (the Wayback Machine's
latest). The error's code (ERR_NAME_NOT_RESOLVED…) and the address are under
**Details**. Offline, the page offers only Try again. A certificate Steed
can't trust is refused, as before (there is no "visit anyway"); the page
offers Go back. No toast says "Error loading page": the page and the
address bar's warning sign say it. The address bar keeps what you typed, and
Back, Forward and Reload work as on any page.

### Site settings

Click the lock (or open-lock) icon at the start of the address bar for the
current site's menu. On a page that couldn't load (an unreachable site, a
refused connection) a warning sign takes the lock's place and the address's
`https://` is drawn faintly, so an error page never looks like a secure site:

- **Allow JavaScript**, **Allow autoplay with sound**, **Allow pop-ups and new
  windows** — on by default. Turning one off reloads the page so it applies.
  With autoplay off, media waits for a click; with pop-ups off, Chromium's
  pop-up blocker stops windows a page opens without a click (links you click
  still open).
- **Reset zoom** — zoom (Ctrl+= / Ctrl+- / Ctrl+0) is remembered for each site
  and applies to every tab on it.
- **Allow offers to enlarge small text** — when a page's typical text (the
  median size of its paragraphs, list items and table cells) is under 13 px
  and the site has no zoom of its own, the toolbar offers **Small text: zoom
  to 150%?** (up to 150%, so text is about 15 px; its tooltip says why). Nothing moves until you click it; then the
  site keeps that zoom. Ctrl+0 afterwards stops the offers for the site, as
  does this switch; **Offer to enlarge small text** in Settings turns them off
  everywhere.
- **Clear settings for this site** and **Website permissions…** (camera,
  notifications and the like stay on `steed:permissions`).

`steed:permissions` (Website permissions) also lists every site with its own
settings in the current profile, with **Reset selected site**.

Settings belong to a host (`www.example.org` and `example.org` are separate)
and to a profile, in `<profile>/site_settings.json`; only values you changed
are stored. Incognito keeps them in memory until its session ends. Internal
`steed:` pages and local files have no site settings.

### Find in page and zoom

Press **Ctrl+F**, type a query, and use Enter or the ↑/↓ buttons to move
through matches. Find opens as a small box (about Chrome's size) over the top
right of the page, as in Chrome, so the page stays where it is; when the match
you are on is under it, the box moves to the page's top left, out of its way,
and back once it is not (as Chrome's does). **View → Appearance → Find bar across
the page** makes it a bar across the window above the page instead, as in
Firefox (with worded Previous/Next buttons), for every window. It shows the
current match and total count, or **No matches**. **Aa** (Match case) searches
with exact case. Escape closes it and clears page highlighting. Switching tabs searches the active document;
switching profiles clears the query. Searches refresh after page navigation.

Zoom applies to the active tab, from 25% to 500%. Use the View menu or the
shortcuts above. The percentage beside the address bar resets zoom when clicked.
Each site keeps its zoom (in the profile's `site_settings.json`, so it lasts
across restarts; incognito forgets it); a page with no zoom of its own opens at
100%.

### Language

Settings → General → **Language**: the language of Steed's own menus and pages,
your desktop's by default (the first of your desktop's languages Steed has, or
English), or one you choose; it takes effect the next time Steed starts.
Anything not yet translated shows in English. Websites' languages and the spell
check dictionary are set on their own and never follow it. A language of your
own, or your own words for some of Steed's, is a `.po` file in
`~/.custom_browser/locale/` ([Translation](translation.md)).

### Spell check

Settings → General → **Spell check**: choose a language and Steed downloads
its dictionary once from Chromium's dictionary repository (under 2 MB, into
`~/.custom_browser/dictionaries/`); misspelled words in text fields are then
underlined in every profile, and right-clicking one offers corrections at the
top of the menu. Off by default (no download until you choose). What you type
is checked on this computer only.

### Address Suggestions

Type part of a visited URL or page title in the address bar, choose a suggestion
with the arrow keys, and press Enter. Clicking a suggestion also opens it.
Successful HTTP/HTTPS visits are stored newest first, with up to 10,000 unique
URLs per profile. Ordinary profile history survives restarts and is shared by
windows using that profile. Incognito suggestions stay in memory and do not
include ordinary profile history. Local files and URLs containing embedded
usernames/passwords are excluded. **History** (Ctrl+H) lists them newest first
under a heading for each day (Today, Yesterday, then the date), each page at
its time on a line down the side, with its site's icon (a plain globe when
the site showed none), its title and its site (the whole address on hover).
Pointing at a page shows **Open**, **Copy address** and **Remove** in its
row; nothing appears below the list or moves. Search and right-click (Open,
Open in new tab, Copy address, Remove) work too. **Clear history…** opens its
own step, which asks before anything goes.

**Search engine** (Settings → General): DuckDuckGo (the default), Google,
Bing, Ecosia, Brave Search or Startpage from the list, or **Other…** to type
any search address; Steed adds your search text to its end.

**Search suggestions** (Settings → General, on by default): after your own
tabs, bookmarks and history, the bar shows up to four suggestions from your
search engine (DuckDuckGo,
Google, Bing or Ecosia; other engines get none). Steed sends what you type to
that engine 150 ms after you pause, without cookies or profile identity, and
never sends text that looks like a web address. Incognito windows never send
anything. Answers are cached for repeated text in the session.

Use **History → Clear browsing history…** to clear the current profile's saved
visits and suggestions. Subsequent visits start a new history.

### Passwords

Steed has a built-in password manager. Each regular profile keeps its own logins
in `passwords.vault` (in the profile folder), encrypted with XSalsa20-Poly1305
under a random key stored in your system keyring (GNOME Keyring or KWallet,
through the Secret Service). Without a keyring Steed asks you to create a
master password instead (at least 8 characters, typed twice; it cannot be
recovered), stretched with Argon2id; that vault then asks for it once per
session. A vault unused for 30 minutes is locked and its logins dropped from
memory. Incognito never saves or fills passwords.

Steed asks the keyring for the key in the background. With your keyring
locked, pages go on loading while your desktop shows its unlock prompt; a
login is filled once you unlock it, and **Save** waits for it too (the status
bar says so). If you dismiss the prompt, Steed says plainly that the keyring
is locked, and asks again the next time you save, fill (Ctrl+Shift+L) or
press **Try again** on `steed:passwords`.

- **Saving:** sign in as usual. When you submit the form yourself (clicks and
  key presses made by page scripts do not count) and the page navigates or an
  app-style form disappears, a bar above the page offers **Save** (or
  **Update password** when the site and username are saved with another
  password), **Never for this site** and **Not now**. Typing without submitting
  offers nothing.
- **Filling:** when a page loads, the most recently used login for that exact
  site (scheme, host and port) is filled into its empty, visible sign-in
  fields. Embedded sign-in frames and one-time codes are filled only when you
  ask — `Ctrl+Shift+L`, or the key button beside the address bar — so a page
  that embeds another site cannot get it filled silently; frames always get
  their own site's logins. Forms that would send to another site are never
  filled. The key button (its tooltip says *Passwords: fill, copy or save a
  login for this site*, and its menu is titled *Passwords for* the site) lists
  the site's logins (and embedded frames') to fill
  or copy, copies a current one-time code, and **Generate strong password**
  fills a sign-up or change-password form and copies the password. Copied
  passwords and codes are marked as secret for clipboard managers and cleared
  from the clipboard after 30 seconds.
- **Web components:** sign-in forms built inside web components (open shadow
  roots) are saved and filled like any other.
- **steed:passwords** (Tools → Passwords…): search; show a password (hidden
  again after 30 seconds); copy username, password or code; edit, add and delete
  logins; add a one-time-code secret (`otpauth://` link or base32); the
  never-save list; and the two settings above (offer to save, fill
  automatically).
- **Import:** **Import CSV…** reads exports from KeePassXC (Database → Export →
  CSV), Chrome, Firefox and Bitwarden; matching site+username entries are
  updated. **Export…** writes a Chrome-style CSV in plain text after a warning.

Logins are offered only on HTTPS sites and local development servers. Page
scripts cannot see the capture or fill code, which runs in an isolated world;
the site a login belongs to always comes from the engine, never from the page.

**Security keys (WebAuthn):** sites that sign in or register with a USB
security key (FIDO2/U2F, such as a YubiKey) go through the engine: Steed asks
you to choose an account when the key holds several, to enter (or set, twice)
the key's PIN, and to touch the key, and explains failures with **Try again**.
Until a key is plugged in, a bar says Steed waits for one, with **Cancel**,
and the site's time limit ends the wait. Checked with Chromium's virtual
authenticator, not yet with a real key. Passkeys synced from a phone are not
available in Qt WebEngine on Linux; Steed keeps its own (below). What works
and what doesn't: [Signing in to sites](sign-in.md#passkeys-and-security-keys).

Desktop password managers' auto-type (for example
[KeePassXC Auto-Type](https://keepassxc.org/docs/KeePassXC_UserGuide#_auto_type))
also works: window titles include the active hostname,
so a window association such as `Steed - * - accounts.google.com`
can match the site. The official Bitwarden extension (2026.10.2, checked
November 12, 2026) installs from the Chrome Web Store and runs; see
Extensions for the one engine limit it hit (closing while its background was
still starting), which Steed now works around.

### Your agent signing in for you

When a page your agent is working on asks for a sign-in (for example a watched
page that signed out), the agent can ask Steed to sign in with your saved
login for that site (`steed_signin_request`, then `steed_signin_status`).
Steed fills and submits each step itself (username, password, and the
one-time code when the login has one) and tells the agent only the outcome:
**signed_in**, **still_on_sign_in** (a wrong password, a captcha or a check you
must do), **code_needed_from_person**, **no_saved_login**, **no_sign_in_form**
or **could_not_submit**. The agent never receives the password, the code or
the username, and the task's records keep only the site, the step and the
outcome.

Agents → Agent permissions → **Sign in with your saved passwords** decides:
**Ask** (the default) shows the site and, when you have several logins there,
lets you pick the account, with **Sign in**, **Deny** and **Always allow**;
**Always** signs in at once with the login you used most recently there;
**Never** refuses. One approval covers that site for the task for three
minutes on the same page, so a sign-in in several steps is asked about once.
Steed only fills a login on a form that looks like signing in (a few fields,
one password, nothing about deleting, changing or paying), on its own site,
never into a form that would send it to another site or window, and only in a
live session (sign-in pages run their own scripts) whose task may submit forms
on that site; if a sign-in fails, it empties what it filled. Not in
incognito, and not while your passwords are locked; in a private session it
uses the logins of the window you used last, not counting incognito windows.
A cloud agent's sign-in always asks.

**Bitwarden.** Tools → **Bitwarden…** unlocks your Bitwarden vault for this
run (Steed uses the Bitwarden command line, `bw`; sign in to it once in a
terminal with `bw login`). Its logins for a site then work like Steed's own
saved logins, for agents' sign-ins and for routines, filled by Steed so no
agent sees them. Your master password goes to `bw` in its environment, never on
a command line; the session lives only in Steed's memory until you lock it or
Steed closes, and Steed saves nothing from Bitwarden. Only logins saved for
exactly that site are used.

**Routines that sign themselves in.** Tick **If a page asks me to sign in,
sign in with my saved login** in a routine and, when a page it reads asks for
a password, Steed signs in with your login for that site (Steed's passwords
or an unlocked Bitwarden) under the same rules, then reads the page again.
Without a saved login, or when the sign-in does not go through, you get the
notification to sign in yourself, as before.

### Passkeys

Sites that offer passkeys can keep them in Steed: creating one asks **Create
passkey**, **Use a security key** or **Cancel**, and signing in lists the
accounts Steed has for that site. Passkeys are P-256 keys kept in the
profile's encrypted password vault (the same seal as passwords), answered in
the formats sites check (attestation "none", ES256), and only for HTTPS sites
and localhost; Steed takes the site from the tab, never from the page. A page
script stands in for `navigator.credentials` and passes requests to Steed with
a token the page cannot read; iframes keep the engine's own WebAuthn (security
keys). **Use a security key** passes a request to the engine. steed:passwords
lists passkeys (Delete removes one; the site then needs another way in), and
**Keep passkeys in Steed** switches them off. When a sign-in page asks quietly
for a passkey (WebAuthn "conditional" requests, which Chrome answers from the
username field's autofill), Steed shows a bar, **Sign in to example.com with a
saved passkey?**; **Choose…** lists your accounts, and the bar goes when you
switch tabs, the page moves on or the site cancels. Sites asking what Steed
offers (`getClientCapabilities()`) hear it at once. Passkeys sync with your
other computers along with passwords (Tools → Import and sync → Sync…, with the sync
passphrase), sealed in the sync folder. Not possible here: using a passkey from
a phone by QR code (that needs Bluetooth and Google's relay).

### Addresses and cards

steed:passwords → **Addresses and cards** keeps shipping addresses and payment
cards in the same encrypted vault as your logins. A card's security code is
never saved, and the page itself only ever sees a card's last four digits.
When a page shows address or card fields (card fields may sit in a payment
provider's frame), a bar asks **Fill your address?** or **Fill your card?**;
nothing is filled until you click **Fill**, only empty fields are filled, and
hidden fields are skipped. **Not now** stops the offer on that site until
Steed closes. The key menu in the address bar lists the same entries. After
you submit a checkout form by hand, Steed offers to save the card and then the
address (or to update a saved one). Two settings on the same page turn the
offers off. Agents never fill card fields. Addresses and cards sync with your
other computers along with passwords (sealed with the sync passphrase).

### Password Checkup

steed:passwords → **Check** marks logins whose password is **reused** or
**weak** (short, common, one repeated character, a run of digits or letters),
on this computer. **Check for breaches** also asks Have I Been Pwned's range
search: only the first 5 characters of each password's SHA-1 hash are sent
(padded, so the answer's size gives nothing away), and the matching happens
here. Logins found in breaches show how often; change those passwords. Results
last until the page closes.

### Routines

Routines are automations now (see Automations above): a routine you or an
agent adds is kept as the automation it is: its schedule, a step that reads its
pages (with its saved steps and signing in if allowed), what Steed noticed if
asked, then a chat with its ask, or a note when it changed. **Agents → Automations → Morning
brief…** starts the brief. What follows describes what a routine does.


A routine is something your agent does on a schedule, such as a morning
brief (**Agents → Routines…** opens Automations, where routines are listed
with the rest). A routine has a name, what to ask, when (every day at a time on
the days you choose, or every 1–12 hours), and up to five pages to read first.
At its time Steed reads those pages in the background with the profile's
sign-ins, starts a new conversation in the agent sidebar with your request and
the pages' text (without opening the sidebar or changing the chat you have
open), and shows a notification; the agent's answer raises the usual
"replied" notification. Anything more the agent wants to do in the browser
still asks for your permission. **Run now** in Automations runs one at once.
Steed must be running; a run missed while it was closed happens once at the
next start, if within a day. Kept with your automations
(`automations.json`); never in incognito.

Agents can suggest a routine when you ask for something regular ("every
weekday morning, tell me what's on my calendar"): `steed_routine_capabilities`,
`steed_routine_propose` (name, ask, `daily` at a time on days 0–6 or `hours`
every 1–12 hours, up to five pages) and `steed_routine_status`. A review popup
shows it in the routine editor, where you can change anything, then **Add
routine**, **Decline** or **Later**; nothing runs before you add it. Pending
suggestions are in Approvals → Page suggestions.

**Saved steps: routines that need no model.** A routine can carry up to 20
steps that Steed does itself, in the routine's profile, before reading: open a
page, click something by its label, type into a field, choose an option, wait
for some text, read the page. After an agent has done a task once in a chat,
it can propose the routine with `steps_from_this_chat`: Steed saves exactly the
page actions that worked there (it notes them in memory while the chat lasts,
never in the journal), and you see every step in the review before adding it.
Each run replays them without asking a model; if a step no longer works (the
site changed), the run goes to your agent as usual, saying which step stopped
and why, so it can finish the job and propose new steps. Saved steps never type
into password or card fields and never press a button beside a filled one.

**Morning brief…** in Routines makes a brief that is ready to go: weekdays
at 08:00, asking for what needs your attention today, then anything else
worth knowing, ending with a line of what was read. Add the pages it should
read (your calendar, your inbox); with **Add what Steed noticed** on, Steed
also adds the watched pages that changed since the last run.

**Each run → Just tell me when it changes** needs no assistant at all: Steed
reads the pages (after any saved steps) and notifies you only when what it read
differs from the last run.

### Automations

**Agents → Automations → Manage automations…** (the `steed:automations` tab) makes your own workflows. A
routine asks your agent on a schedule; an automation is the general form,
and many need no AI at all.

**What starts it:** you (Agents → Automations, the command palette, or a button
on one of your pages), a schedule (every day at a time, or every few hours;
one you add, or an agent's you accept, first runs at its next time, not at
once, and Automations says *Not yet* until it has run), a watched page
changing (with what changed), Steed starting, or:

- **a download finishing**, optionally only files named like `.pdf` (its name,
  where it was saved and where it came from become `{last}`);
- **visiting a site** such as `shop.example` or its subdomains (the page's title
  and address; at most once every ten minutes, never in incognito);
- **a keyboard shortcut** with Ctrl, Alt or Meta, such as `Ctrl+Alt+K`;
- **a page's right-click menu**: *Ask agent ▸ Run automation* lists these, and
  the page's title, address and text become `{last}`.

**Its steps, in order**, each able to use what the step before found by
writing `{last}`:

| Step | What it does |
| --- | --- |
| Read a page | the page's text, read in the background with your sign-ins |
| Read pages, signing in | a routine's reading: saved steps, then pages, signing in with your saved login if a page asks; a page that still asks you to sign in is left out, and a notification says so (clicking it opens the page) |
| Add what Steed noticed | the watched pages that changed since the last run |
| Fetch a web address | the response, without cookies |
| Ask your assistant | a one-off answer from the assistant you chose, with no tools |
| Start a chat | a new agent chat with the text, which may act with your approvals; it starts out of your way (the sidebar doesn't open, the chat you have open stays, nothing takes the keyboard) and its answer notifies you; with no agent set up, or no room for another chat without asking which to close, a notification says so |
| Run a skill | one of your skills, with the text |
| Notify me | a desktop notification: a short result whole; of a longer one, its first lines and how many more, and clicking it shows it all (the run in History) |
| Open a page | a new tab, behind the one you are on |
| Go on only if it contains | stops unless the text so far contains something |
| Go on only if it changed | stops unless the text differs from the last run's |
| Go on only if my assistant says yes | asks your assistant a yes-or-no question about the text; stops on anything but yes |
| Save it to my file library | the text as a file in the library's *Automations* folder (`{date}` and `{time}` in the name; never overwrites; the folder is not shared with agents unless you share it) |
| Wait | 1 to 60 minutes before the next step |

For example: every morning, read the bank's rates page, go on only if it
changed, ask your assistant for the change in one line, notify me. **Examples…**
starts from a ready one: a morning brief, a price check, summarizing the page
you right-click into your files, a weekday reading digest, a download
notification, or a reminder when you open a site. It opens in the editor to
change (an address, the days) before you save. A schedule is one list beside
the time, so it says when once: **Every day at**, **Weekdays at**, **Weekends
at** (or the days it was given) and the time, or **Every 2 hours** and so
on. **Write it
for me** turns a description into an automation for you to check step by step
before saving. Adding a step is a box of its own: open for the first step,
folded behind **+ Add a step** once there are steps, so the steps you have are
never mistaken for an empty one. Runs happen one at a time; Automations shows when each last ran
and how it ended. **History…** shows its last 20 runs, newest first: what
the run gave, whole and as written (three headlines read as three lines), then
what started it, each step with a short part of the text it had and gave, and
the step that stopped it, so you can see why it did (or didn't) act. History
is kept on this computer only (`automation_runs.json`), goes when you remove
the automation, never goes into a pack, and **Clear history** empties it. Pause all agents stops steps that need an assistant. Your own
pages can list automations and run them (`/api/automations`,
`/api/run-automation?id=…`). Kept in `automations.json`; never in incognito.

### Watches

Ask Steed to keep an eye on a page for you. Right-click a page — or select the
part you care about first (a price, a status, a list of replies) — and choose
**Ask agent ▸ Watch this…** (**Watch this page…** with nothing selected). Say what matters in your own words ("tell me when
it's under $50", "when grades are posted"; empty means any change) and how
often to look (15 minutes to daily). The example in the box fits what you
watch: where there is a price, the page's own currency, a little under the
first price it shows ("under £51" on a page at £51.77); for words (a sentence
you selected, a page without a price), a change in them ("when a number or
date in it changes").

Steed reads the page in the background on that schedule, by itself (not in
your tab, which can go elsewhere or close, even when an agent with tab control
moves it), in the same profile, so your sign-ins apply, while Steed is open,
and while it's closed too if you choose (below); the Watch dialog, the
Watches page and the note after saving say which plainly ("Steed looks at the
page itself, with your sign-ins, and only while Steed is open"). It compares the text (only the selected part, if you
chose one — clocks and ads elsewhere on the page don't count). When it
changed and you said what matters, it asks the assistant for quick jobs (see below) with just the before and after
text, run once from its command line with no browser access, whether this is
what you asked about. If it is, or if you asked for any change (or no agent
is installed), a desktop notification says what happened; clicking it opens
the page. Saving a watch says so in a note at the top right of the window
(click it to see your watches). **Watches** (Agents → Watches…, or
`steed:watches`) lists them: what you asked about, what the page shows now
(**Now**: for "below £45", the first amount in pounds on the page, such as
£51.77, or "No £ price seen"; for a part you selected, the start of its text;
for a watch of the whole page's text, "The whole page"), how often, whether
each is on or paused, when Steed last looked and what it found ("No change",
what changed, "Couldn't read the page"; a change that isn't what you asked
about says what it was, such as the price before and now). A long finding is
cut at a word, with the whole of it on hover and under the list once the
watch is chosen (Agent activity's lines do the same). Under the list,
the chosen watch's earlier looks (up to nine before the last, which the list
shows): when, what each found and the value then. **Look now** looks straight
away, even at a paused watch, and says it is looking and then when it looked
(what it found is in the list, said once); **Edit…** changes what
to tell you about, how often and what happens then; **Pause**/**Resume** and
**Remove** do what they say. A page that
cannot be read five times in a row is paused. When a watched page starts
asking you to sign in (it sends Steed to a sign-in address, or shows a
password field it did not have before), Steed does not count that as a change:
one notification says to sign in again (clicking it opens the page), the
Watches page shows "Sign in again", and watching picks up from the last text
seen once the page is readable again. Incognito pages are never
watched. Watches live in `~/.custom_browser/watches.json` (with the last text
seen, to compare with).

**Keep checking while Steed is closed.** After your first watch Steed asks
whether to keep checking while it's closed (**Keep checking** or **Only while
Steed is open**); the Watches page (also Settings → All pages → Watches) has
the same choice under the list: **Only while Steed is open** (the default),
**Also while it's closed, with a timer on this computer**, or **Also while
it's closed, from my own scheduler**. The timer is a systemd user timer,
`steed-watches.timer` with `steed-watches.service` in
`~/.config/systemd/user/` (another data folder gets one of its own), which
runs while you're logged in. Every 15 minutes it runs `steed --check-watches`
(with Steed's own PATH, so it finds the agents Steed finds), which does nothing while Steed is
open, nor when no watch is due (it reads only `watches.json` then, in a
moment); otherwise it looks at the watches that are due as Steed does, each on
its own schedule and in its own profile with that profile's sign-ins, ad
blocking and your scripts (never incognito), tells you on your desktop (as
Settings → General → Notifications says; *Only inside Steed* waits for
Steed), and quits. Your extensions stay off in these checks (Qt WebEngine
loads them switched off, and only Steed switches them on): Steed's own ad
blocking, cookie-banner answers and your scripts already apply, while an
extension would have to finish starting its background before every check
could quit (a minute for some without a GPU; cut short, Qt WebEngine 6.11
crashes), and would act for you with no window to show what it does. A page
that reads differently with one of your extensions can be watched by the
part you select, or changed with a user script, which does run. A page a
check reads never shows you a website notification (its profile drops them,
as agents' own pages do). A timer, rather than a program left running as Chrome's
background apps are: nothing stays in memory between checks, a check missed
while the computer slept runs when it wakes, and it goes cleanly. Steed and a
check never run at once: they share the data folder's lock, so the check
does nothing while Steed is open, and Steed starting stops a check under way
(within seconds) and looks at that watch again itself. A watch that asks
your agent about a change uses your plan's usage or tokens each time it's
checked, whether Steed is open or not; the question and the Watches page say
so. With Pause all agents on when Steed closed, or agent features off, a
check tells a change as it is and asks no agent; a paused watch is never
checked. Clicking a check's notification opens Steed at the watch's page (a
Steed already open opens it in a tab): the check quits as soon as it has
looked, and a small program (`browser.watches.watch_notice`, Qt's D-Bus without a
web engine) shows what it found and waits for a click, until each
notification is clicked or closed, for at most 30 minutes; under the timer it
runs in a scope of its own (`systemd-run --user --scope`), as the timer's
service ends with the check. Where the desktop's notifications can't be
clicked (its notification service has no "actions"), they say what to do in
Steed instead and nothing waits. `STEED_WATCH_OPEN` names another command to
open a watch's page with (the address added at its end). A watch's
**Then…** waits for Steed, and so do automations that wait for a watch: the
notification says so ("Click to open it in Steed, which then offers to have
your agent start on: …", or "Open Steed to have your agent start on: …"
where it can't be clicked). When
Steed opens, a note in its window says what changed while it was closed
(click it for your watches), each Then… is offered as a notification (or
started, with *Start without asking me first*), those automations run, and
the Watches page marks those looks "(Steed was closed)". **Only while Steed is open** removes the timer (`systemctl --user
disable --now`, both files deleted); **From my own scheduler** adds nothing
and shows the command to run from cron or a unit of your own (without
systemd, that is the choice offered: the timer is greyed out, and the line
under the choice says why, such as no systemd session running for you). When the checkout moves, Steed points
the timer at its new place as it starts. A check's last run is kept in
`watch_check.json`.

**Then…** (optional) says what your agent should do when the watch fires:
"summarise what changed", "compare it with similar offers", "draft a reply for
me to check". By
default the notification says what happened and what will be done, and
clicking it starts the agent; tick **Start without asking me first** to have it
start at once (the notification then says it is on it; the switch is there,
greyed, until Then has words, so typing never moves the form). Either way the agent
gets a new message in the sidebar — which watch fired, what changed, and what
you asked for — and still asks your permission before it reads or acts on a
site, as in any conversation. Started at once, it starts out of your way: the
sidebar doesn't open, its tab doesn't come forward and Steed's window isn't
raised; clicking the notification (asked first) brings its chat up. The Watches page shows each watch's action.

### Tab map

**Tabs → Tab groups → Tab map** (`Ctrl+Shift+\`, Safari's key for its tab overview; the
command palette finds it as "constellation" or "overview" too) zooms out over
the window to every tab at once, each a card with its icon, what the tab is
about and its site, gathered into clusters: pinned tabs, your tab groups, then
tabs whose titles share words (a trip's guide, hotel and flights become
"Lisbon"), tabs of one site ("YouTube"), and **Other tabs**. **By topic** or
**By site** in its bar chooses how tabs in no group gather (kept as
`tab_map_arrange`). **Suggest groups** asks your agent (the assistant for
quick jobs) to name groups instead: it gets only the titles and addresses of
the web pages in no group, and nothing changes until you keep a group. Zooming
out on the tab strip opens the map too: Ctrl+wheel down or a pinch over the
strip, or `Ctrl+-` while the keyboard is in the strip.

Clusters Steed or your agent suggest are outlined; tab groups are solid.
**Make group** (or dragging the cluster by its name onto **New group**) makes a
suggestion a tab group of all its tabs. Drag a card onto a group to put it in,
onto a suggestion to make that suggestion a group with it, onto **New group**
for a group of its own (named for the cluster it came from), or onto **Other
tabs** to take it out of its group; a whole cluster moves the same way. From
the keyboard: arrows move between cards, `Enter` goes to the tab, `Delete`
closes it, `Space` picks a card up (`Shift+Space`: its whole cluster), arrows
choose where it goes and `Space` drops it (`Escape` puts it back); typing
finds a tab. Click a card to go to its tab, or its × to close it; `Esc`, the ×
in the corner or a click between clusters closes the map. With the plain
interface (Settings → View → Simpler tabs and menus) the command searches
your tabs instead.

### Organize and compare tabs with your agent

**Tabs → Organize tabs with agent…** sends your agent the window's web pages
(only their titles and addresses, numbered) and shows every tab with the
group it proposes, **No group** for the ones it left out (the plan names
them: they stay as they are), and any duplicates. Change it first if you like:
choose a tab and **Put the chosen tab in** another group (or none), or rename
or remove a group. Nothing changes until you choose **Apply**: the tabs join
named tab groups (pinned tabs stay put), and duplicates are closed if
**Close duplicates** stays ticked. It uses the assistant for quick jobs, like
watches.

**Quick jobs** (Write it for me, Help me write, history topics, Find a page
you saw, organizing tabs, watches, and automations' ask and decide steps)
each send one question to an assistant: your agent in the sidebar (the agent
for new chats, the one Welcome set up) with the model chosen for it. Steed
doesn't ask a second time. **Settings → Agents → Quick jobs use** picks
another (a model you added, Codex, Claude Code), or goes back to **Your
sidebar agent**. **They think** chooses how hard: **As each agent is set** (the
default), or **Briefly (low effort, costs less)**, medium or high
(`quick_job_effort`: Claude Code's `--effort`, Codex's `model_reasoning_effort`);
lower effort costs less, since thinking is billed as output, and may answer
less well. It gets only the question, with no browser access, and none
of the agent's own tools, skills, MCP servers or memory either: Claude Code
runs with `--tools ""`, `--strict-mcp-config` and `--disable-slash-commands`
(a request went from 22,176 tokens to 3,315 on a computer with Claude's apps,
plugins and skills; "Reply with just: ok" now costs about 3,500), Codex with
`--json` and launch overrides that leave out its skills list, shell, apps and
plugins (55,785 characters a request to 42,597; about 10,900 tokens for the
same question). Your own config files are never changed.

**A model on this computer** can answer quick jobs instead. When Settings
opens, Steed looks for Ollama (port 11434), LM Studio (1234), llama.cpp's
server (8080) and vLLM (8000) on 127.0.0.1 and lists their chat models in
**Quick jobs use** as "On this computer: qwen3:4b (Ollama)"; **Look again**
looks once more after you start one. Steed never downloads or starts a model:
you start the server with a model you have. **Your own endpoint…** takes any
OpenAI-compatible address and model: on this computer or your network
(http), or elsewhere over https (a hosted model with a key is added in
**Add an assistant** instead). Under the choice Steed says where the answers
come from: "Answered on this computer: nothing leaves it." A model of yours
is asked at temperature 0 for the job's JSON shape (servers that can't shape
answers are asked plainly), and gets a smaller question: Find a page you saw
sends the 60 pages most like your words (not 400), Group into topics the
newest 80, Organize tabs 60 tabs by site and path, a watch's check 1,500
characters of the page before and now; small models often read only 4,096
tokens. **When its answer doesn't fit** (not the job's shape, no answer, or
too slow), your sidebar agent answers instead and the job says so ("qwen3:4b
on this computer gave an answer Steed couldn't use, so Claude Code answers
instead."); choose **Say so, and ask no one else** to keep everything on this
computer (`quick_job_fallback`). What it used reads "qwen3:4b used 1.2k
tokens on this computer." Find a page you saw's **Find with** lists the same
models.

What a quick job used shows where it ran: Find a page you saw and Organize
tabs say it under their status ("Claude Code used 4,043 tokens on your Claude
Max plan ($0.01 at API prices)."), and Agent activity's rows for watches and
automations add up their looks' and runs' ("28k tokens on your ChatGPT Plus
plan"). Claude Code says which kind of account it runs on with each job; the
plan's name, and Codex's kind of account, are as the agent last said them in
a chat; "(plan not reported)" when it hasn't said.

**Tabs → Compare tabs with agent…** (or right-click → **Ask agent ▸ Compare
with other tabs…**) lists the window's web pages with the current tab (and the
split-view tab) ticked; tick two to six. The agent sidebar's message box then
reads "Compare these tabs: ", ready for your question ("which one fits a small
kitchen?"), with the tabs attached as chips (× leaves one out). Their visible
text goes with your message when you send it, sharing the room one message
has, and only the agent sees it: the box and the chat show the chips, not the
pages' text. A chat about another page is left to itself and a new one starts,
as for Ask agent. Only the tabs you tick are shared, and nothing is sent until
you send it.

### Dictation

Speak instead of typing, anywhere in Steed. Press `Ctrl+Shift+Space` (or
**Tools → Dictation → Dictate**) and talk; press it again to finish, or hold
it while you talk and let go. A pill at the bottom of the window shows the
microphone level and, on this computer, the words as they are recognized;
`Escape` cancels. The text goes where the cursor was:

- a field on a page (text boxes, search boxes, rich editors such as mail and
  documents, fields inside web components and same-site frames) — inserted at
  the cursor with a space where needed, through the page's own editing so undo
  and the site's input handling work;
- Steed's own fields: the address bar, find bar, and the agent sidebar's
  message box;
- anywhere else (or a password field, which is never filled): it is copied and
  Steed says to paste it with `Ctrl+V`.

Say "new line" or "new paragraph" for breaks (single-line fields get a space).

**Dictation settings** (same menu) chooses how speech becomes text:

- **On this computer** (default) — private, offline. Choose a model; it is
  downloaded once from the [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)
  releases into `~/.custom_browser/dictation-models/`:

  | Model | Size | Good for |
  | --- | --- | --- |
  | Moonshine base (default) | 111 MB | English, fast and accurate |
  | Moonshine tiny | 30 MB | English on slower computers |
  | Whisper base | 208 MB | ~100 languages (set a language code or leave blank) |
  | Parakeet 0.6B v3 | 487 MB | Best accuracy, 25 European languages |

  This needs the speech engine package once:
  `.venv/bin/python -m pip install -r requirements/dictation.txt`.
  The model runs in a separate process (`browser/dictation/dictation_worker.py`) so the browser
  never stutters; on an i3-1315U, Moonshine base writes down a 4-second
  sentence in about 0.2 s.
- **An online service** — anything that accepts OpenAI's
  `/v1/audio/transcriptions` request: OpenAI (`gpt-4o-mini-transcribe`,
  `whisper-1`), Groq (`https://api.groq.com/openai/v1/audio/transcriptions`,
  `whisper-large-v3-turbo`), or your own server (Speaches, LocalAI,
  whisper.cpp's server; plain `http://` is allowed only for `localhost`). The
  API key is kept in the desktop keyring (Secret Service), never in Steed's
  files. Private (search-profile) windows always dictate on this computer.
- **Off**.

**Test microphone** records four seconds and shows what was heard. Audio is
only held in memory while you speak and while it is transcribed; nothing is
saved. Steed uses the system's default microphone (choose it in the desktop's
sound settings).

**Websites' voice buttons.** Sites that use the browser's speech recognition
(`SpeechRecognition` / `webkitSpeechRecognition` — voice search, voice notes,
language apps) work in Steed and use the same engine as your dictation. Qt
WebEngine has none of its own (starting it used to end the tab), so Steed's
script answers instead:

- The first time, the site asks for the **microphone** like any other site
  request; the answer can be remembered in Website permissions.
- The pill shows "‹site› is listening…" with the words as they come; `Escape`
  stops it. Leaving or closing the page ends it.
- Sites get the standard events and results: interim results when they ask,
  one phrase ending after a pause, or a final result per phrase in continuous
  mode until they stop. The page's language goes to an online service.
- Extensions' pages work too: in a tab, in their toolbar popup, or in an
  offscreen document (how extensions listen from the background); the
  microphone question names the extension.
- Only the top page of an `https://` site (or `localhost`) is answered; frames
  inside a page and plain `http://` sites get the standard
  "service-not-allowed" error, as do sites when dictation is off or not set up
  (Steed says what to set up). While you dictate with `Ctrl+Shift+Space`,
  sites get "audio-capture".

Extension pages (popups, options and background pages) don't get this yet.

## Profiles and stored data

- Ordinary profiles have separate cookies, tabs, and web storage; application preferences are shared
- Profiles are stored in `~/.custom_browser/profiles/{profile_name}/`
- The `global` profile is stored in `~/.custom_browser/global_profile/`; its cookies form a one-way shared baseline while separate profile logins remain local
- Windows share application-owned engine profiles; a second browser process cannot open the same storage directory
- Incognito windows and the private profile keep nothing past Steed: each
  incognito window forgets everything when it closes, the private profile when
  Steed quits (see [Incognito and the private profile](#incognito-and-the-private-profile))
- Easy profile switching without losing current session
- Within one profile, [containers](containers.md) keep their own cookies and
  site data (two accounts on one site side by side) while sharing the
  profile's bookmarks, history, settings and passwords

### Creating and Switching Profiles

1. Go to **Profile → New profile** to open the HTML settings/profile workspace.
2. Enter a name under **New profile** and choose **Create and open in a new
   window** (or press Enter in the name, as in a dialog). The new profile opens in a window of its own; the window you were
   in keeps its tabs, and the new window says so at its top right (click the
   note to bring your other window forward). **Create and switch this
   window** shows the new profile in this window instead; its tabs are kept
   for when you switch back (see 3). **Start with this window's look** (on unless you turn it
   off) gives it the style of the window you made it from (its colours, your
   CSS, glass, New Tab's background and whether the browser takes the photo's
   colours); off, it starts with Steed's. Either way, change it later in Style.
   **Add this window's extensions too** (shown when this window's profile has
   any, and on unless you turn it off) adds the same extensions to the new
   profile, on or off, pinned and limited to sites as here; their settings and
   sign-ins stay in this profile, since each profile has its own extensions.
   **New profile in new window** (`Ctrl+Alt+N`) starts it alike, with the
   extensions, in a new window that says so, and its status bar names them.
   **Profile → New profile…** opens this form. Tabs, layout and spacing are the
   same in every profile already.

   Steed's colours follow the New Tab photo, which changes now and then (the
   first one arrives a moment after the first New Tab), so a window can take on
   a new tint; **Style → Colours** (or Settings → View) chooses neutral greys
   instead.
3. Use **Switch** or **New window** beside a profile, or the existing quick-switch
   shortcuts. Reopening a profile menu action reuses this window's workspace.
   Switching this window keeps the tabs it leaves: they stay in that
   profile's session for this window, and switching back brings them back
   with their Back and Forward, even while another window shows that
   profile (a status line says how many were kept and the keys that switch
   back). Their Back and Forward are kept in memory only, as Reopen Closed
   Tab keeps them, so tabs that come back after Steed restarts start
   without them; incognito's tabs are never kept. Until then they are never
   dropped: Steed quitting keeps them, and they come back as a window of
   their own the next time that profile opens its session. Switching to a
   profile another window already shows starts this window with a new tab,
   and a note at the top right says that profile's tabs are in the other
   window (click it to bring that window forward).

With more than one profile, the toolbar shows the window's profile (its letter
and name) at the right; clicking it opens the Profile menu (it has the
keyboard: the arrow keys move, Escape closes it, and a window shortcut such as
Ctrl+Shift+1 closes it and runs, as in the ☰ menu and the menu bar's menus), and hovering it says
what profiles are (each keeps its own sign-ins, history and tabs; Global is the
profile Steed comes with, whichever profile it starts with), as Settings →
Profile, its Global row, Style's first line and New Tab's "Profile: Global" do,
in the same words. Each setting in Settings and Style has a small badge saying
**Every profile** or **This profile only** (View's Colours and Accent colour). In **Open profile in new
window** the window's own is marked "(this window's profile)". Style → Layout
can hide it.

Rename and Delete show a review with the exact profile and proposed change.
**Delete** (the same in Settings → Profile and the Profile menu's **Delete
profile…**) takes the profile out of your profiles but keeps its data: its
complete directory moves to `deleted_profiles` in Steed's data folder, so it
can be recovered, and the review and the menu say so. Built-in profiles
cannot be renamed or deleted; profiles in use by windows or agents must be
released first. The startup profile can be renamed, and Steed then starts in
it by its new name; to delete it, choose another startup profile first (its
row in Settings says so). A renamed profile keeps what names it: the startup
profile, sites that always open in it, its quick-switch key, its window at
the next start, its closed tabs and the tabs a window kept for switching back
to it. A new profile given a deleted or renamed profile's old name starts
empty.
These actions, like every change in Settings, happen immediately.

### Incognito and the private profile

**Settings → Privacy & security → Incognito and the private profile →
Private browsing** chooses what Steed offers (`incognito_mode` in
`config.json`; steed:config lists it), and the line under it says what the
chosen one does:

- **Incognito: start fresh every time** (the default): incognito windows.
- **One private profile until Steed quits**: the private profile.
- **Both: incognito and the private profile**: both, each under its own name
  and keys.

The words never change with the choice: *incognito* always starts empty, and
*the private profile* always lasts until Steed quits.

**An incognito window** starts empty every time, as a new window in Chrome's
or Firefox's private mode does, but on its own: it doesn't share cookies, site
storage, history, closed tabs, site settings, website permissions or
downloads with any other incognito window. Tabs and windows opened from it
(a tab moved to a window of its own, Ctrl+N in it, a link opened in a new
window) share it. Its cookies, site storage and cache are kept in memory only,
and once its last window is closed or switched away, and its last download has
ended, Steed forgets them; closing it doesn't hold up your other windows
while the engine lets go of it. Incognito windows run no extensions (Qt
WebEngine runs none off the record). **Open link in incognito window** (a
link's right-click menu) opens a new tab in the incognito window you used
last, or a new incognito window when none is open, as in Chrome. Sites can
still recognize you by your network address.

**The private profile** is one profile all its windows share, kept until Steed
quits: closing its windows forgets nothing, so a site you signed in to is
still signed in in its next window. Nothing of it reaches your data folder:
its folder is in memory (`$XDG_RUNTIME_DIR`, else a temporary folder only you
can open), its cookies, cache and permissions are kept in memory only, and
the folder goes when Steed quits; one a crash left behind is removed the next
time Steed starts. **Profile → Forget private profile** (and **Forget private
profile now** in Settings → Privacy) closes its windows, after asking
(**Forget** or **Cancel**), and forgets it at once; its next window starts
empty, and it says so once: in Settings when you used its button, else in the
window you used it from, or, from a private window (which closes), in a window
that remains. With no private profile yet the button
is greyed and its tooltip says why. Unlike incognito it can run
extensions: the ones you choose to bring into it from your profiles
(**Private profile: Bring in extensions from your profiles…** under Private
browsing in Settings → Privacy, shown when the private profile is offered, and
in its puzzle menu and Manage extensions; nothing can be installed in it). Each runs there as its own copy with its own settings and
data, kept in its folder in memory with everything else of it, and follows
its own profile as an extension brought into one of yours does (see
[Extensions](#extensions)); its puzzle button shows once one is in. Steed's
stand-ins answer them as in your profiles, but for bookmarks: its windows
show another profile's, which stay out of their reach. Forgetting the private
profile, or quitting, waits for a copy still starting. Like
incognito it has no agents, sync, saved sessions or history on disk, isn't
one of your profiles (Settings → Profile lists it apart, and it can't be
renamed, deleted or made the startup profile), and no profile of yours can
take its name.

| | Fresh incognito | Private profile |
| --- | --- | --- |
| New window | **New incognito window** (`Ctrl+Shift+N`) | **New private profile window** (`Ctrl+Shift+N`, or `Ctrl+Alt+Shift+N` with both) |
| This window | **Switch to incognito and back** (`Ctrl+Shift+0`) | **Switch to private profile and back** (`Ctrl+Shift+0`, or `Ctrl+Alt+Shift+0` with both) |
| A link | **Open link in incognito window** | **Open link in private profile window** |
| Forgotten | when its windows close | when Steed quits, or Forget private profile |

The menus, the command palette, Keyboard shortcuts…, the profile button's
**Open profile in new window** and a tab's **Send tab to profile** offer only
what Settings offers; the ☰ menu lists the one `Ctrl+Shift+N` opens (with
both, New private profile window is under Profile, with its keys, so the menu
fits an 800-pixel window). Each command keeps one name in every window, and
the palette finds either kind by "incognito" or "private". Your own keys for
either (Keyboard shortcuts…) are kept when you change the choice. **Switch to
incognito and back** in an incognito window (**Switch to private profile and
back** in the private profile's) takes it back to the profile it was using,
and the note when you switch names that key; the menu leaves out Rename and
Delete profile…, which never apply to them (Manage profiles… still has them).
Agents are off in both: their tips wait for one of your windows, the agent
sidebar says "No agent chats here" (its × still closes it), and the command
palette offers no "@" there (typed, it says agents are off in incognito, or in
the private profile). Steed's own pages name the window's kind in their corner:
**Incognito** or **Private profile**.

Both look like no other window: dark whatever your profiles' style, with one
light whatever the site, and a badge at the right of the toolbar that names
it (the window's title says so too, and its New Tabs wear the badge's icon in
the tab strip). Incognito is plum, with a mask: **Incognito**. The private
profile is deep teal, with a person and a padlock: **Private profile**.
Its New Tab has its own colour instead of your profiles' photo and says what
it keeps: "Nothing from this window is saved" in incognito, "This private
profile lasts until Steed quits" in the private profile. Neither uses your
profiles' history or sign-ins, so neither shows the profile button.
Bookmarks are the exception, as in Chrome: the bookmarks bar shows those of
the profile you opened it from, and Ctrl+D saves there. Its New Tab says so,
and the badge's tooltip (and the bookmarks bar's) names that profile. A style
you save in Style there replaces its colours until Steed quits, in that kind
alone.

**Profile → Quick switch** lists existing profiles immediately at startup,
with a check beside the one this window shows. The numbered shortcuts work
before the menu is opened. Profiles are listed in the order they were made
(profiles from before keep the alphabetical order they had), so a new profile
takes the next number and never moves another's shortcut; a renamed profile
keeps its own.

## Tabs and groups

**Tabs on the side.** View → Appearance → **Tabs on the side** puts tabs in a
list on the left (Style → Tabs also offers the right, and the width can be
dragged); a one-time tip offers it once the tabs along the top get narrow.
Dragged narrower than 120 px, side tabs snap to a 56 px rail of site icons
(each tab's name in its hover card, a group a short bar of its colour), kept
as the width (`vertical_width` 56); dragged out again they are the narrowest
tabs with titles (160 px). Moving tabs between the top and the side draws them
plainly in their new place until the strip has drawn them there, so the
sidebar is never empty for that moment.
The tabs' tip and dictation's are bars above the page that cover nothing
(neither the tabs, the address bar nor the page), and stay until you answer
them or go to another tab.
The magnifier at the end of the tab strip (**Search tabs**, Ctrl+Shift+E;
in side tabs a search pill with its words and key at the foot, with **New
tab** on its own row above it once there are more tabs than fit) lists every
tab, with a search; its tooltip also names the whole command palette's key
(tabs and commands, Ctrl+Shift+P). The current tab has one look: raised
(its own fill, or the lit capsule behind it), never an accent glow; a
group's tabs carry only a 3 px rail of its colour, under its name (12 px,
semibold, after a chevron that turns as it folds). Groups show as a heading over their tabs; click it to collapse the
group to its first tab with a count, and again to open it. A group stays one
run of tabs: a web page opened beside a grouped tab joins its group (as in
Chrome), while Steed's own pages (History, Bookmarks, Settings…) and tabs
opened next to a collapsed group open after the group, outside it. As in
Chrome, a tab dragged between two tabs of a group, dropped on one of its tabs
(a group of one too; before its first tab is before the group), or dropped on
the group's name, joins the group, and one dragged out of its group's tabs leaves it.

**Mouse gestures** (off; Settings → General). Hold the right button over a
page and draw: ← Back, → Forward, ↓ New tab, ↓→ Close tab, ↑↓ Reload. A plain
right-click still opens the page menu, when you let go of the button (Steed
holds the press back until it knows you aren't drawing). They are off by
default because some sites use right dragging themselves.

**Tab previews.** Hovering a background tab for half a second shows a small
snapshot of it (taken when you last left it; about 15 KB in memory, never
saved), with its title and site, in both the HTML and native tab strips. Tabs
not shown since Steed started show only their title and site. **Tab previews
on hover** in Settings turns them off.

**After a restart.** With **Restore tabs on startup** on (the default), Steed
reopens every window that was open when it closed, for every profile, as Chrome
does: each with its tabs, tab groups, pinned tabs and the tab it was on, at its
size and place (maximized if it was; on Wayland the desktop chooses where a
window goes). That holds whether you quit, logged out, or Steed crashed or was
stopped: the windows, their tabs and which profiles are open are saved as they
change. A window you closed while another stayed open does not come back
(**Tabs → Reopen closed window** does that), nor do incognito windows and site
apps. The startup profile (Settings → General) is the one Steed opens when no
profile had a window open, and whenever restoring is off.

**Session history.** Every 10 minutes Steed records this profile's open windows
and tabs (only when they changed; also once when Steed quits), keeping the last
48, and records each window you close while another of the profile stays open,
keeping the last 20. **Tabs → More tab tools → Session history…** lists them with a preview of
their tabs; **Open** brings an entry back in new windows (tabs load when
selected, and tab groups the entry used return with their colours), **Delete**
removes it. **Tabs → Reopen closed window** brings back the last closed window.
**Tabs → Recently closed windows** lists this profile's windows that are shown
nowhere, newest first, each with its first tab and how many more: those closed
while another window stayed open, those whose window switched to another
profile ("switched to Work"; their tabs stay in this profile's session), and
those from the last session not reopened yet; choosing one opens it in a new
window. Reopened closed windows leave the list; sessions stay. Stored in
`<profile>/session_history.json`; incognito keeps none.

**Named sessions** are windows you save under a name and open again when you
like (**Tabs → More tab tools → Save session…** and **Sessions…**): see
[Named sessions](sync-and-sessions.md#named-sessions).

Right-click a group's label for **Colour** (blue, red, yellow, green, teal,
purple, pink, orange, grey, each with its dot; Automatic, which takes the next
unused colour; or **Your own colour…**, any `#rrggbb`, as a container takes
one; the choice is kept with the group, a saved group and a closed window). A
colour of your own is drawn a little lighter or darker, keeping its hue, where
it would not stand out from the tab strip (3:1 for the group's dot and edge,
4.5:1 where the lower-memory tab strip colours the tabs' text with it). The
same menu has **Save and close group**, which keeps the group's name, colour and web pages in `<profile>/saved_groups.json` (up to
50 groups of 200 pages, newest first) and closes its tabs; if they were the
window's only tabs, a new tab keeps the window open. **Tabs → Saved groups**
lists them: **Open** reopens one as a group again (named "Name 2" if the name
is taken; its tabs load when first selected, and it leaves the list), and
**Delete** removes it. **Tabs → More tab tools → Save all tabs as group…** saves the window's web
pages as a group the same way without closing them. Saved groups also appear in
the command palette (with bookmarks under `*`); choosing one reopens it.
Incognito windows do not save groups.

- Multiple tabs with tab bar interface
- Tabs are saved before closing
- Tabs are restored when reopening a profile. Only the tab you see loads at
  startup; each other one loads when you first select it (**Restored tabs** on
  `steed:memory`; Performance mode loads all at once)
- Tab state includes URL, title, scroll position (restored after the page
  loads, with a second try half a second later for pages that build their
  content late) and stable tab/group identities. Typed form text and the
  back/forward list are not written to disk
- `Ctrl+Shift+T` restores recently closed tabs for the current profile (up to 50, not saved across restart); as in Chrome, when a window closed (or switched to another profile) after the last closed tab, it brings back that window instead

## Cookies and global sharing

- View all cookies for current profile (**Settings → Privacy & security → See cookies**,
  or Settings → All pages → Cookies)
- Delete selected cookies, selected sites, or all cookies through the viewer/menu
- Filter cookies by domain or name
- Incognito and the private profile keep their cookies in memory only
- **Settings → Privacy & security → Block third-party cookies** refuses cookies that other
  sites (ads, trackers, embedded content) set or read inside a page, in every
  profile; the site you are on keeps its own. On for a new install; Steed
  from before keeps the choice it had (off unless you turned it on). A few
  sign-ins and embeds rely on them: the site menu's **Allow third-party cookies**
  lets the content inside that site's pages (and its
  subdomains', www. aside) keep its cookies, in this profile; the page reloads,
  and the item is checked while it is on. Other sites stay blocked. When a
  sign-in frame asks for its cookies after you click in it (the Storage
  Access API), a note offers to turn this on for the page's site. Qt
  WebEngine's cookie filter can't tell partitioned (CHIPS) cookies apart, so
  the block refuses those too, which Chrome's own setting lets through
- **Use your Global profile's sign-ins in your other profiles** copies the
  Global profile's cookies (Global is the profile Steed comes with, as its
  tooltip says) into your other profiles when you switch to one (or all the time), and **Also
  when Steed starts** does it as Steed opens a profile too. A new install starts
  with **Never: each profile keeps its own sign-ins**; Steed from before keeps
  the choice it had (sharing when you switch, and when Steed starts). With
  Never, only a site you choose from the cookie list (**Use global cookies for
  this site…**) gets Global's cookies

Existing profiles are migrated conservatively: pre-existing cookies remain local rather than being overwritten by the global profile. **History → Use global cookies for this site…** explicitly resets the current site's baseline, after confirmation. Local changes/deletions prevent automatic reinheritance. Cookie sharing does not copy local storage or guarantee a complete signed-in session.

## Downloads and ad blocking

Open **Tools → Downloads** (`Ctrl+J`) for progress, cancellation, supported pause/resume, file opening, and history. Incognito downloads are excluded from disk history.

Files that run programs when opened (`.AppImage`, `.sh`, `.deb`, `.rpm`, `.run`,
`.desktop`, `.jar`, `.exe` and others) are saved only after you choose **Save**
in a warning; downloads from sites on the dangerous-site lists are refused.

While anything downloads, the downloads button in the address bar shows
overall progress as a ring filling round its icon, as in Chrome (its tooltip
says how far, "42% done"; a quarter ring while sizes are unknown). A click on
it opens a small popover under it, as Chrome's: the five latest downloads,
each with how far it has got (a thin bar while it runs), **Pause** and
**Cancel** for a running one, a click to open a finished one and **Show in
folder** beside it, and **All downloads** (`Ctrl+J`) for the page. The
button shows a tick for a few seconds after the last one finishes,
then settles to the downloads icon alone for an hour, and the status bar
names the file. It keeps one size throughout, so the toolbar never moves
under the pointer. The button is a toolbar component (`downloads`) that a layout can
move or hide.

Chromium already retries a dropped connection a few times on its own. A
download that still fails, is cancelled, or was cut off when Steed closed can be
tried again with **Retry**: Steed downloads it again from its original address
into the same file, without asking where to save (Qt cannot continue a failed
download where it stopped, so it starts over). Retry starts from an open web tab
of that profile, or from a hidden blank page of it.

Local pages (`steed:` pages such as New Tab, and `file://` pages) may not reach
the web, so a local HTML file cannot read online content. The engine counts a
download a local page starts as reaching the web and refuses it, which made a
download link in a local file do nothing and Save link as fail on New Tab. Steed
now opens a link clicked on a local page the way a typed address opens (ordinary
links behave as before; downloads work), and starts Save Link/Image/Media As
from those pages itself. Local pages' own scripts still cannot fetch from the
web. **Show in folder** selects the file in the
file manager (the `org.freedesktop.FileManager1` desktop interface used by
Nautilus, Nemo, Dolphin, Thunar and Caja) and otherwise opens its folder.

Each download shows the desktop's icon for its kind of file. The newest one is
chosen when the page opens, so what it can do (**Open**, **Show in folder**…)
is there at once; double-click a finished file to open it, or right-click a
download for its actions. The Problem column appears only when a download
failed with a reason.

Downloads go straight to your system's Downloads directory (`~/Downloads` if
the desktop does not publish one), using the suggested filename without any
supplied directory components; a taken name gets a number (`manual (2).pdf`),
so nothing is overwritten. Turn on Settings → General → **Ask where to save
each download** to choose the place and name for each one instead.

Search filenames, profiles or destination paths in the Downloads search field;
matching ignores case and treats punctuation literally. Clear the search to show
all records. Progress updates retain the selected download; filtering it out
chooses the first download still shown. Select a row and use **Copy path** to copy
its full destination path,
including when the file is still downloading or is no longer available.

Open **Tools → Ad blocking** (its sections are cards: Blocking, Sites to leave alone, Annoyances, What it can't block, Your own lists and rules; each change saves as you make it and says "✓ Saved" in its section for a moment, sites to leave alone once you stop typing, and only your own lists and rules wait for **Save lists and rules**, as your CSS does in Style, so a half-typed address is never downloaded) to download EasyList and EasyPrivacy (**Download EasyList and EasyPrivacy** while only the starter list is in use), toggle filtering, list **sites to leave alone** (nothing is blocked on their pages, what they load from other hosts included; the site menu's **Block ads and trackers here** adds or removes one), keep **Also block video ads, such as YouTube's** on (on by default, `adblock_ublock`: uBlock Origin's own lists, its filters, quick fixes and unbreak from `https://ublockorigin.github.io/uAssets/filters/`, downloaded with EasyList and EasyPrivacy as they are meant to be used; they carry the scriptlets that take out video ads a site plays from its own servers, YouTube's included, and the checks sites make for ad blockers, and Steed trusts them, and only them, with the scriptlets that change what a site's pages get back from its servers, as uBlock Origin trusts its own lists; their `!#if` lines are read as for Chromium on a desktop; off, their rules go at once and nothing is downloaded), turn on the **annoyances list** (off by default: Fanboy's Annoyance List from easylist.to, `https://easylist.to/easylist/fanboy-annoyance.txt`, which hides what EasyList leaves alone: a site's own pop-ups and promotions, newsletter boxes, cookie notices, which it includes from the EasyList Cookie List, and social buttons), and, under **Your own lists and rules** (open from the start once you have some), give the https addresses of **other lists** to download with them (up to five, in `adblock_lists`), or write **your own rules**, one per line in the same syntax as the lists: `||ads.example.com^` blocks a site's requests, `example.com##.cookie-banner` hides an element there, and `@@||example.com^` lets a site through (up to 1,000 rules, kept in `adblock_rules` in `config.json`). Your rules are compiled with the lists and survive list updates. Blocking is on from the start, with a short starter list of ad and tracker networks that ships with the browser; download the full lists for broader coverage. Once downloaded, the lists update by themselves: Steed looks a minute and a half after it starts and every three hours after, and downloads them again when they are older than **Keep the lists up to date** says (*Every 4 days, as the lists ask*, the default and EasyList's own "Expires: 4 days"; *Every day*; *Every week*; or *Only when I press Update now*; `adblock_update_days`, 4, 1, 7 or 0). The page says when they were last updated ("EasyList and EasyPrivacy, updated today. They update by themselves every 4 days.") and **Update now** downloads them at once; with blocking off nothing is downloaded. The page says whether blocking is on and what it uses, and shows how many requests were blocked since Steed started and the sites most of them came from; pages without ads or trackers on the lists have nothing to block, and new lists block on pages you open or reload after the download, while what they hide goes from pages already open at once (an offer a site has already drawn from a script or frame the list blocks, such as BBC's "Subscribe now" bar, stays until the page loads again). Turning the annoyances list or a list of your own on downloads it with EasyList and EasyPrivacy at once; turning one off removes its rules at once, downloading nothing. Rule compilation runs off the GUI thread, and a failed update keeps the last working rules: when EasyList or EasyPrivacy can't be downloaded nothing changes, and when an optional list can't be, the others update and it keeps its last copy (the page says which). Network blocking applies immediately, while cosmetic (CSS) hiding is applied once most of a page is there (before its last images and ad scripts finish), again when it has loaded, and once more a few seconds later for ads and pop-ups the page adds afterwards — reload pages after changing exceptions. Same-origin frames, including nested frames and `srcdoc`, receive their own CSS rules; each pass covers up to 32 documents and eight frame levels. Cross-origin frames cannot be inspected. A rule that sends a request to a stand-in (`$redirect=` and `$redirect-rule=`, by uBlock Origin's names: `noop.js`, `1x1.gif`, `noop-0.1s.mp3`, `google-ima.js` and the like) gets Steed's own instead of a blocked request: an empty script, page or text, a see-through image, a silent sound, or a do-nothing version of a common ad or analytics library (Google's video ads, AdSense, Publisher Tag, Analytics and Tag Manager, Amazon's bids and the like), so a page that waits for one carries on; a name Steed has no stand-in for is blocked, and a page can't load a stand-in by itself. A list's scriptlets (`example.com##+js(set-constant, ads.enabled, false)`: small scripts that switch off what blocking addresses can't, such as an ad a site serves itself or a check for ad blockers) run in that site's pages and frames before the page's own scripts, in the page's own world, by uBlock Origin's names and arguments; Steed writes its own versions of the common ones (`set-constant`, `abort-on-property-read` and `-write`, `abort-current-script`, `abort-on-stack-trace`, `json-prune` and its fetch and XMLHttpRequest forms, `no-fetch-if`, `no-xhr-if`, `no-setTimeout-if`, `no-setInterval-if`, `adjust-setTimeout` and `-setInterval`, `addEventListener-defuser`, `no-window-open-if`, `noeval`, `noeval-if`, `nowebrtc`, `remove-attr`, `remove-class`, `remove-node-text` (with uBlock Origin's `includes`, `excludes` and `sedCount`), `set-cookie`, `set-local-storage-item`, `set-session-storage-item`, `cookie-remover`, `nobab`, `nofab`, `popads-dummy`, with their short names, and the edit ones uBlock Origin's lists now use for YouTube: `json-edit` with its fetch and XMLHttpRequest forms, `edit-inbound-object` and `edit-outbound-object`, which read uBlock Origin's JSONPath queries, older and `v2:` alike, and only take out unless the list is trusted, when their `trusted-` forms may also set, add to or rewrite what they find), and leaves out a rule naming one it hasn't, a rule for every site, and the ones that change what a site's pages get back from its servers (`trusted-…`, `replace-node-text`) unless the list is one Steed trusts. `#@#+js(…)` turns one off on a site, `#@#+js()` all of them. Nothing runs on sites left alone, nor in frames of their pages; turning blocking off, a new list or a change to the sites left alone takes effect on pages you open or reload. A site's scriptlets are made ready when its page or frame starts loading, for the latest 64 sites. EasyList, EasyPrivacy and the annoyances list have next to none; uBlock Origin's lists have thousands. Whether YouTube's ads stay away is checked by hand, not by the tests (YouTube changes often, and its fixes reach uBlock Origin's quick fixes within hours, so **Every day** or **Update now** keeps up best): with the full lists downloaded and video ads on, a YouTube video in a fresh profile starts with no ad before it, and the page's `ytInitialPlayerResponse.adPlacements` reads `undefined` in its developer tools. Unsupported filters are not presented as full uBlock compatibility: the page says plainly, in one line, that it blocks YouTube's video ads only with uBlock Origin's lists on, and only while they keep up with YouTube, and **More about what it blocks** adds that without them ads a site plays from its own servers still show, and so can a site's own pop-ups and offers and the space it keeps empty for an ad (the annoyances list hides many such pop-ups; a rule of your own hides one). Each of the page's notes is one line.
