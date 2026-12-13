# Configuration

Settings, `config.json` keys and where Steed keeps its data. [Documentation index](README.md).

## Configuration

Configuration is stored in `~/.custom_browser/config.json`. You can edit this file directly or use the browser's settings interface.

### Settings workspace

**☰ → Settings…** (Ctrl+,; also in Tools) opens `steed:settings` in a browser tab, with **General**, **Profile**,
**Tabs**, **View**, **Privacy & security** and **Agents** sections. Browser preferences apply
across profiles, including when settings is opened from private browsing.
Home/search and website compatibility are in General; new-tab address and session
restore are in Tabs; the everyday appearance choices (dark appearance, where
the tabs go, animations) are in View, with links to Style and Layout for the
rest. Privacy & security
gathers cookies (third-party blocking, the cookie list, sharing Global's
sign-ins, cookie banners), tracking (removing tracking from addresses, resisting
fingerprinting, ad blocking) and security (HTTPS first, dangerous sites, secure
DNS), with links to website permissions, passwords and clearing browsing data;
its old name, `cookies`, still opens it. Cookie sharing keeps its
existing profile/isolation rules.

**Search settings**, above the sections, finds settings by their words (and a
few they go by, such as "dark mode" or "adblock") in every section at once:
matching settings show in their sections and work there, a card of many
switches shows just the matching ones, and the pages under All pages are found too
(Sync, Export settings, Import settings, Sessions and Session history among them).
Enter, or a section's name in the results, opens that section at the match.
Each setting says what it does in one plain line; the details (what is sent
where, the exceptions) open from the quiet **ⓘ** at the end of the line, and
show whole while you search. Agent features says "Sidebar, Ask agent, @ questions
and errands." and asks before it goes off (**Turn off agent features?**), in
one line, what stops and what pauses. Agents links open the existing conversation or
connection setup; opening them does not grant browser access.

Settings has no Save button: as in Chrome and Firefox, each change is saved
and applied to every window as you make it — a switch or a choice at once, a
typed address or name when you leave its field or press Enter. A short check,
"✓ Saved", shows beside the setting's name for 1.5 s once it is saved, the
same in every section (there is no bar at the foot of the page any more). What
a bigger action did (a profile created, renamed or deleted; Steed made the
default browser) shows in a quiet toast at the foot of the page, and an error
stays at the top of the section until the next change. Each setting also
says which profiles it applies to, in a small badge after its name: **Every
profile**, or **This profile only** (View's Colours and Accent colour).
### Where each setting lives

Each setting has one home: Settings for the everyday switches, Style for
looks, New Tab's panel for New Tab's own background. Where a setting also
shows somewhere else, that place is an exact mirror (the same name, choices
and words, changing the same saved value) or a link to its home:

| Setting | Home | Also shown (mirror or link) |
|---|---|---|
| Dark appearance | Settings → View | Style → Colours (the same switch, "Also in Settings → View"); the command palette |
| Tab position (Top, Bottom, Left side, Right side) | Settings → View | Style → Tabs & toolbar; View → Tabs on the side |
| Density (Compact, Comfortable, Airy) | Settings → View | Style → Tabs & toolbar; Style → Personality sets it |
| Bookmarks bar | Settings → View | View → Bookmarks bar |
| Animations and effects | Settings → View | Style → Light and page links to it |
| Contrast (Follow the desktop, More, Standard) | Settings → View | steed:config (`contrast`); see [Accessibility](accessibility.md) |
| Text size (Follow the desktop, 90% to 200%) | Settings → View | steed:config (`text_size`), your own CSS (`--text-scale`); see [Accessibility](accessibility.md) |
| Browser colours (From the background, Neutral greys) | Style → Colours | Settings → View; New Tab's panel |
| Accent colour | Style → Colours | Settings → View; Style → Each browser colour (advanced) |
| Liquid glass | Style → Browser bars | New Tab's panel; Welcome |
| New Tab's background (photo, colour, your image) | New Tab's panel | Welcome; Settings → All pages → Start pages |

Settings → View and Style take their words for these from one place
(`browser/look/page_style.py`: `BROWSER_COLOURS`, `ACCENTS`;
`browser/look/tab_appearance.py`: `VALUE_LABELS`), and a test checks that both
show the same names and choices.

Closing Settings while typing keeps what was saved before. Dark appearance
changes every window and Steed's pages at once.
**Dark websites** (Settings → View) shows websites dark even when they have no
dark look of their own (Chromium's automatic dark mode).
What another window saves shows in this one, except in a field you are typing
in; leaving that field saves what you typed (the last choice wins).

Interface reload preserves the controller-held preference draft and clears pending
profile reviews. It does not save preferences or repeat profile operations.

### Internal pages and shared styling

The browser's management tools now open HTML tabs rather than separate Qt
management windows. The desktop menus keep their usual click/shortcut behavior;
their commands open the corresponding page. New Tab's anchored HTML editors are
still available. These pages share `steed:style`, search/find, zoom, reload and
session restore:

| Address | Tools |
| --- | --- |
| `steed:cookies` | Filter, inspect and delete cookies; existing deletion protection applies |
| `steed:downloads` | Search downloads, progress, pause/resume/cancel, open/reveal/copy path |
| `steed:bookmarks` | Search and organize bookmarks, import/export, open links |
| `steed:history` | Search recent page names/addresses, open/copy a link, clear history |
| `steed:library` | Enabled folders, imports, files, versions and recovery |
| `steed:connections` | Accounts, connector recipes and reusable access settings |
| `steed:services` | Browse packaged connectors and open an exact recipe review |
| `steed:tasks` | Agent tasks, requests, grants, results, packages and reviews |
| `steed:panels` | Profile dashboards, linked-source refresh, reviewed forms and agent instructions |
| `steed:passwords` | Built-in password manager: search, edit, import and export logins |
| `steed:layout` | Opens Style at its Layout section (the address bar's buttons, menus, sidebar, quick-action panels and saved layouts) |
| `steed:newtab-settings` | Built-in start-page sections and custom New Tab/Welcome HTML |
| `steed:tab-groups` | Create, rename, reorder, collapse and remove groups |
| `steed:permissions` | Saved website permissions and their scope |
| `steed:agent-setup` | External-client setup and explicit local-access toggle |
| `steed:adblock` | Filter-list updates, blocking preference and exceptions |

Each page also opens by the name its tab and Settings → All pages show,
lowercase with dashes for spaces: `steed:approvals` opens `steed:tasks`,
`steed:files` the file library, `steed:start-pages` the start pages,
`steed:agent-permissions` `steed:access` (`ALIASES` in
`browser/newtab/start_pages.py`). The address bar then shows the page's own
address. A page of your own can't take one of these names (one made before
keeps its name, but the Steed page opens at it).

The navigation rail groups browsing, customization and agent tools. Below 780 CSS
pixels, a **Browser page** dropdown replaces the rail to keep content usable.
Tabbed editors support Left/Right arrows and Home/End, skip unavailable sections,
and preserve focus on the selected tab. These selectors can be customized through
`steed:style`: `#workspace-nav`, `#workspace-picker` and `.compact-page` (HTML
sidebar controls). Opening an
existing page selects its tab. Headers distinguish profile-local data from
browser-wide management. History uses the existing most-recent-first collection;
opening internal pages does not add them to history. Bookmark Enter/double-click
opens a website while retaining the manager. Passwords binds to the selected
website tab and returns to it after successful filling. Library and persistent
start-page customization require a regular profile; private cookies/history and
bookmarks retain their existing session-only behavior.

Results are paged in groups of up to 500 rows, in addition to any existing
backend paging. Changing the results page clears selection; stale row targets
cannot act on replacement records. Repeated identical cookie snapshots preserve
rows and selection; changed cookie data clears selection before replacing rows.
Hidden tabs pause presentation polling and
refresh when shown. Source operations, such as an already-started file import,
retain their own lifecycle. Closing/navigating away cancels a layout preview;
Save keeps the existing conflict/merge rules. Reload retries a page whose backend
could not initialize, without repeating previous approvals or writes.

Browser confirmation dialogs, short text/choice prompts, website/media permission
requests, agent questions, connector/package/layout/page reviews and sharing
previews also use maintained HTML. The existing controllers still validate and
execute decisions. Secret field values are omitted from published state. Image
previews are bounded raster data; linked-review updates cover stale content before
rendering replacement state. Live task pages keep their separate website engine
below HTML controls, without receiving the management bridge. Website-chat paste
hides the presenter first, and closing the preview clears its private draft.

A dialog whose page fails to load, crashes or never comes says what failed in
plain words ("“Close a chat?” couldn't open: its page didn't load.", or
"…stopped: its page crashed" once it had shown) with **Try again** and
**Close**; a page still loading after three seconds shows **Close** beside
"Loading…" (which itself shows only once a page has taken 0.4 s; until then
the dialog shows its colour, or a menu its glass). Escape closes such a dialog at any time, and so does its window's
close (Alt+F4 where no window manager takes it), so a modal dialog never holds
the browser.

OS file/directory pickers remain native. Startup failures and the emergency
**Ctrl+Alt+Shift+R** appearance reset retain a native recovery path so broken CSS
or an unavailable HTML engine cannot prevent recovery. Browser menus and browser
chrome still use Qt; this milestone changes the management/dialog presentation,
not the engine or permission architecture.

Type `steed:newtab`, `steed:welcome`, `steed:settings`, `steed:agents` or
`steed:style` in the address bar. Settings, Agents and Style are maintained HTML
workspaces with isolated, off-the-record engines; their addresses are preserved
in saved tabs. Website pages and authored New Tab HTML never receive their native
bridge. Settings and Style support normal find, zoom and reload controls.

Open **View → Page style** or **Settings → View → Page style**. Under its
title is one line, "How Steed looks and where its parts go. Every change
applies at once.", and beside it **Apply to: This profile only | Every
profile** (pointing at it names the profile: "This profile only: Global, the
one Steed comes with."). It starts at This profile only each time the page
opens; Every profile saves what you change as the style every profile shares,
and new ones get. Each setting's badge says which profiles it applies to, in
Settings' words: Light or dark, Tabs & toolbar and Layout are always every
profile's; Browser colours (from the background or neutral greys) always this
profile's; the rest follows Apply to. Beside the page (at its top in a narrow
window), a **mini window** stays in view as you scroll and shows the page card
as you set it: its corners, the space around it, its shadow and its light, and
the glass bars. Every slider shows its value at the end of its track.

1. Choose a base theme and edit individual **Theme colours** for backgrounds,
   cards, text, borders, hover states, accents and feedback. **Restore base palette
   colours** removes colour overrides. Optionally edit root CSS (up to 16,000 characters).
   All Steed pages start with `browser/web/root.css` and inherit this profile's overrides:
   New Tab, Welcome, Settings, Style, the management pages (History, Bookmarks…),
   the agent sidebar, and the tab strip, menus and command palette, which are
   pages too. The window's native parts (toolbar, address field) are not, and
   neither are websites: the Style page says so, and its **User scripts &
   styles** link is where a style for a website goes (as Stylus does).
   Useful tokens include `--bg`, `--surface`, `--ink`, `--muted` and `--accent`.
   A plain `:root { --accent: … }` wins in both light and dark: Steed's dark palette
   and the colours it takes from the browser or photo are written no more
   specifically than `:root`, and your CSS comes last (on New Tab, after the
   photo's colours too); `:root[data-theme="dark"]` rules change only the dark
   palette. A Theme colour your CSS sets shows the colour in effect, marked
   "Set by your CSS", since the CSS wins over the swatch. Custom page HTML may add
   its own CSS after the inherited stylesheet. Styles cannot enable external
   requests or grant browser/data permissions.
2. Show or hide the **top menu bar** and **bottom status bar**. The address bar's
   **☰** button always starts with New tab, New window, New incognito window
   (or New private profile window, whichever Ctrl+Shift+N opens),
   Browsing history, Downloads, Manage bookmarks and Settings, then all six
   browser menus. **Ctrl+Shift+M** toggles the
   top menu. Unsafe agent auto-approval remains marked on ☰ when enabled.
3. Enable the loading indicator below the address bar, choose its colour and
   height (a slider, 1–10 px), and optionally show a percentage. The default is a 3 px bar using
   Qt WebEngine's loading estimate. The percentage option uses an 18 px row for
   legibility. Progress follows the selected website tab and clears on completion,
   stop or failure; it is hidden for maintained workspaces and fullscreen video.
4. Everything on the page saves as you change it, for the profiles Apply to
   says: **Tabs & toolbar** (tab position, style and size, density and
   browser text) and **Layout** (below) always apply to every window and
   profile, and light or dark is Settings → View's Dark appearance. A short
   check, "✓ Saved", shows beside the setting's name for 1.5 s (pointing at
   it says what was saved, such as "Saved for this profile."), as Settings
   does; there is no bar at the foot of the page. Only your own CSS waits:
   **Save CSS** and **Undo CSS changes** are in its card, which says **Your
   CSS isn't saved yet** until you save, and "✓ Saved" beside them after. An
   error stays at the top of the page while you scroll. **Put back Steed's
   defaults**, at the end, puts back Steed's own choices for everything but
   your CSS at once, and a toast offers **Undo**. Synchronization replaces
   other appearance overrides in one atomic configuration write and updates
   open windows. It copies styling/bar preferences, not HTML, images,
   bookmarks, account data or toolbar layouts. Incognito edits last for this
   session and cannot sync outward.
5. **Layout** (once a page of its own; `steed:layout` and Tools → Layout
   settings… now open Style there): show, hide and reorder the address bar's
   buttons by dragging a row's handle (or ↑ and ↓ on it, Home and End too) (the ☰ button and the address field move but never
   hide), reorder the menus, put the agent sidebar left or right and set its
   width, add up to two **Quick-action panels**, and keep **Saved layouts** (save
   what is saved now under a name, use one at once, delete one, import or export
   one as a file). Only what you change is saved over another window's changes;
   a change to the same setting there stops with a message.

Unsaved style fields stay in the form after an error. Conflicting saves from a
second window stop with an explanation; **Undo changes** puts back what is
saved. Reloading the interface discards unsaved style fields and does not
repeat a save. **Steed's defaults** fills Steed's own choices, Tabs &amp; toolbar and
Layout included, without saving them. If custom CSS
makes a page unusable, open **☰ → View → Appearance → Reset page style** or press
**Ctrl+Alt+Shift+R** to recover with a native confirmation. The confirmation uses
native styling so custom colors cannot hide it. Existing authored HTML and
background images are preserved.

New Tab's image section is now a fixed, centered **cover background** behind the
content, with a tint to keep text readable. Choose it under **Customize New Tab →
Background image**. The optional **Browser menu** dropdown stays visible even in
minimal mode; `steed:style` can hide it independently. Click or pause over the
summary to open it; its six category links open HTML dropdowns beside the selected
link. Submenus and settings editors also open after a long hover. Ordinary commands
such as Close tab run only on click. Editors use the shared root styling and appear
beside their trigger, clamped to the screen. **Open in Settings** at the bottom
opens the corresponding section in a full `steed:settings` tab. The desktop top
menu and address-bar menu retain their native behavior. Custom HTML remains isolated from these native
actions; agents can continue to propose/edit authored pages through existing
reviewed start-page tools. Home and New Tab addresses remain independently editable.

The toolbar's **☰** button starts at the left edge. Open **Style → Layout** (or
**Tools → Customize → Layout settings…**) to move it, the navigation buttons, Passwords, zoom
or the address field. The menu button and address field cannot be hidden. Layout
also controls menu order, sidebar side/width and supported quick-action panels;
it does not provide unrestricted dragging of every browser control. Existing saved
layouts gain the menu button on the left while retaining their other relative
positions; new portable declarations publish its `menu` ID. Layout changes are
shared across windows; profile-scoped colors remain separate.

**CSS reference for users and agents** in `steed:style` lists supported tokens
and maintained selectors. Start with `--bg` (background), `--surface` (cards/menus),
`--ink` (text), `--muted`, `--border`, `--soft`, `--accent` and `--accent-hover`.
Feedback uses `--green`/`--green-soft`, `--warning`/`--warning-bg` and
`--error`/`--error-bg`. New Tab aliases `--card` to `--surface` and `--hover` to
`--soft`; `--shadow` controls shadows. Base theme colors apply first, then legacy
accent, explicit color overrides and finally custom CSS. Colours set at `:root`
apply to both themes; give each theme its own under `:root[data-theme="light"]`
and `:root[data-theme="dark"]`. For example:

```css
:root[data-theme="light"] { --bg: #eef5f8; --ink: #12303d; --muted: #4a6573; }
:root[data-theme="dark"] { --bg: #0f1d24; --ink: #e3f1f6; --muted: #9db8c4; }
.search { border-radius: 24px; }
```

Agents use `steed_start_page_capabilities` for the reference, then
`steed_start_page_propose` for a theme declaration:

```json
{"version":1,"name":"Ocean palette","page":"style","mode":"theme","style":{"colors":{"bg":"#18202b","surface":"#243044","ink":"#f1f5fb"},"css":".search { border-radius: 24px; }"}}
```

`style` is a nonempty patch; omitted fields keep their existing values. `colors`
replaces the explicit color map and uses token names without `--`, with six-digit
hex colors. Capabilities disclose defaults/reference only, not the current CSS.
The user reviews exact source and chooses the display profile; only the review's
visible checkbox can synchronize all profiles. Agents cannot choose their own
approval. Existing profile/data grants do not approve style changes. Stale previews,
reused request IDs with changed bytes, and private/recreated profiles retain the
existing proposal protections. Theme proposals grant no browser or data access.

People switch between light and dark, so a proposed theme is checked in both
(`browser/look/theme_check.py`): CSS that colours one theme only, text that
can't be read at 4.5:1 in either theme (a dark `bg` with Steed's light-theme
`ink`, a dark `chrome.toolbar` without its `ink`), backgrounds that go
together and don't match, and a `theme` that pins a profile to light or dark.
The agent's answer lists them as `notes`, each with the names to add, and the
review shows them under **Check before applying**. Steed never fills in the
missing colours itself, and the notes never block: the person decides.
`start_page.capabilities` gives Steed's own palettes for both themes
(`style_guide.palettes`) and the rule (`style_guide.light_and_dark`); its
example sets each colour for its theme.

The HTML editor host adapts the existing controllers; their validation,
persistence, cancellation and permission reviews remain authoritative. It renders
only enumerated controls through an isolated, offline HtmlSurface. No bridge is
installed in ordinary websites or authored start pages. Decisions still use the
existing trusted confirmation handlers. OS file choosers remain native; result
tables provide Previous/Next controls when more than 500 records are available.

Appearance lives in the shared `config.json` under `page_style`, with per-profile
overrides keyed by the stable profile identity. Renaming a profile preserves its
style; creating another profile with an archived name does not inherit its
override. A complete backup retains this configuration and the profile identity.

### Every setting by name (`steed:config`)

`steed:config` is Steed's `about:config`, for advanced use: every setting Steed
keeps in `config.json`, by its name, in one searchable list (Settings is the
normal place to change them). Each row has the setting's value, its default,
its type (on/off, a number with its range, a choice, text, a list, or a
structured value changed on its own page), a line on what it does, and a link
to its switch in Settings or to the page that changes it. A setting that
differs from its default is in bold and marked modified; **Show modified only**
lists just those, and **Reset** puts one back to its default. A value is
changed in place: a switch or a choice at once, a number or text when you leave
the field or press Enter, a list one item per line. It is checked as Settings
checks it (a value that doesn't fit is refused, with the reason on its row) and
applied as Settings applies a change; a setting that takes effect only after a
restart says so.

Not listed: keys, tokens and passwords (Steed keeps them in the desktop's
keyring and each profile's password vault, never in `config.json`; an entry
that looks like one is left out all the same), entries this version of Steed
doesn't use, and per-profile settings, which live on their own pages (Style,
Start pages, Website permissions; the page links to them). Steed's own records
(the window's size, tips seen, Welcome's answers, the previous layout…) are
under a folded **Steed's own records**, read-only.

It is the last entry of Settings → All pages ("Every setting by name").
`browser/settings/config_settings.py` describes each setting once, for this page and
for agents; a test fails when the code reads a `config.json` key it doesn't
describe, so a new setting gets its row.

### Configuration Options

- `default_profile`: Default profile to use on startup (renaming that profile
  carries it to the new name)
- `home_page`: URL to load for home button
- `new_tab_page`: URL for new tabs, independent of the Home button
- `search_engine`: URL prefix such as `https://www.duckduckgo.com/?q=` (search text is appended)
- `dark_mode`: Steed's light or dark, for every window and profile: Settings →
  View → Dark appearance and Style's Theme are both this one setting
- `page_style`: Shared stylesheet and profile-specific bar/loading overrides
  (a profile's `theme` of `light` or `dark`, from before Style's Theme became
  `dark_mode`, is used until light or dark is next chosen);
  configure these through `steed:style` rather than editing identity keys manually
- `profile_order`: The order of Profile → Quick switch (Ctrl+Shift+1, 2…): the
  order profiles were made in, so a new profile takes the next key
- `extensions_from`: The extensions each profile uses from your other profiles
  (Manage extensions → **Bring in extensions from your profiles…**), as
  `{profile: [{"profile": the one it is from, "id": its extension id}]}`;
  empty by default, so each profile has only its own. Each runs as its own
  copy with its own settings and data; see
  [Extensions](using-steed.md#extensions). The private profile's are under
  `":private"` (Settings → Privacy → Private profile: Bring in extensions
  from your profiles…); incognito windows never run any
- `restore_tabs_on_startup`: Restore tabs when opening a profile, and at a start
  reopen every profile's windows as they were (with their tabs, size and place)
- `window_width`: Default window width (a restored window keeps its own)
- `window_height`: Default window height
- `user_agent_override`: Replacement user agent; empty restores the engine default.
  The default is the engine's own Chrome user agent without the `QtWebEngine/…`
  token, so its Chrome version matches the client-hint headers the engine also
  sends. Agents' own task pages send the same as your tabs. Settings warns when
  an override claims a different Chrome version: sites that compare the two
  (such as Discord and Google) may keep signing you out.
- `agent_address_check`: `refuse` (the default) or `off`. With `refuse`, an
  agent's page refuses a public site name that resolves to this computer or your
  network, unless the agent's grant lists that address itself (DNS rebinding);
  `off` goes by site names only.
- `agent_local_names`: Site names agents' pages may reach on your network, such
  as `intranet.example.com`, or `.corp.example` for every name under it.
- `language`: The language Steed's menus and pages are shown in: `"system"`
  (the default) follows your desktop's languages, the first Steed has (else
  English); or a language code such as `"fr-CA"`, or `"en-XA"` / `"ar-XB"`,
  made-up languages for checking layouts and right to left (set here or in
  steed:config). Settings → General → Language lists Steed's languages and
  yours; it takes effect the next time Steed starts. Separate from `page_languages` and `spellcheck_language`. See
  [Translation](translation.md).
- `page_languages`: The languages sites are asked for, in order, such as
  `"fr-CA, en"`; empty (the default) uses your desktop's languages. Steed sends
  them the way Chrome does (`fr-CA,fr;q=0.9,en;q=0.8`), without the scripts Qt
  adds to desktop languages (`en-Latn-CA`) unless one matters (`sr-Latn-RS`
  with no `sr-RS`). The engine on its own
  sends no `Accept-Language`, so sites fell back to their default language and
  some bot checks took Steed for a script.

Regular profiles keep cookies, local storage, IndexedDB, service workers and
cache on disk, separately per profile, and switching profiles does not clear
them. While **Restore tabs on startup** is on, session cookies are kept across
restarts too (as Chrome does when continuing where you left off), so sites that
sign in with session cookies stay signed in; turning it off applies from the
next start.

Before a page goes away — closing its tab or window, switching the window's
profile, or unloading a sleeping tab — Steed lets it run its `beforeunload`,
`pagehide` and `unload` handlers, as a normal browser does when leaving a page.
Some sites save their sign-in there: Discord takes its login token out of local
storage while it is open and writes it back on unload, so without this it was
signed out after each profile switch or unloaded tab. A handler gets at most
1.5 seconds; a site that hangs cannot hold up closing. `steed:` and other
internal pages close at once. **Settings → Let sites save before closing** turns
this off for instant closing, at the cost of such sign-outs.
- `google_login_compatibility`: Account-host User-Agent workaround (enabled by default)
- `incognito_mode`: `fresh` (the default: every incognito window starts
  empty, with an off-the-record profile of its own), `private` (one private
  profile kept in memory until Steed quits, on `Ctrl+Shift+N`) or `both`
  (incognito on `Ctrl+Shift+N`, the private profile on `Ctrl+Alt+Shift+N`)
  (Settings → Privacy & security → Private browsing). See
  [using-steed.md](using-steed.md#incognito-and-the-private-profile)
- `global_cookie_sharing_mode`: `off`, `on_switch` or `all_profiles` (Settings →
  Privacy & security → Use your Global profile's sign-ins in your other profiles). `off` for a new install; a
  `config.json` without the key means `on_switch`, as before
- `global_cookie_sharing_apply_on_startup`: Whether global cookies are reconciled automatically
  (Settings → Privacy & security → Also when Steed starts; off for a new install, on when
  the key is missing)
- `block_third_party_cookies`: Refuse cookies other sites set or read inside a
  page, in every profile (Settings → Privacy & security; on for a new install, off when
  the key is missing). A site allowed from the site menu keeps them:
  `"third_party_cookies": "allow"` in the profile's `site_settings.json`
- `adblock_enabled`: Enable network blocking and cosmetic filtering
- `adblock_ublock`: Also block video ads, such as YouTube's: uBlock Origin's
  own lists come with EasyList and EasyPrivacy, and run the page scripts they
  ask for (on unless `false`)
- `adblock_exceptions`: Sites left alone: nothing is blocked on their pages (or
  their subdomains'), what those pages load from other hosts included

The same directory also holds browser-managed state, which is not configuration:
`downloads.json`, `filter_lists.json`, `global_cookie_deletions.json`, `site_permissions.json`, `retired_profiles.json`,
`open_profiles.json` (the profiles with a window open, reopened at the next start), the
`profiles/` and `global_profile/` storage directories, `deleted_profiles/` for
archived profiles, and per-profile `tabs.json` (each open window's tabs and its
size and place), `groups.json`, `history.json`,
`containers.json` and `containers/` ([containers](containers.md)),
`password_manager.json`, and
`cookie_inheritance.json`. The inheritance journal stores hashes, never cookie
values. Internal task services create `tasks.sqlite` on first use to store task
metadata and their event journal.

Existing profiles retain their engine storage/cache locations. Fresh profiles
have a `.steed_profile.json` manifest selecting unique storage/cache subdirectories.
Qt can finish storage writes after a profile is destroyed; the retired-name index
prevents those markerless remnants from appearing as active profiles. Explicitly
recreating a retired name preserves remnants under `deleted_profiles` and uses a
fresh engine directory. Restore or back up the complete profile directory,
including its manifest; copying only an engine subdirectory is insufficient.
