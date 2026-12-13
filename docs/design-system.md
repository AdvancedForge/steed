# Steed's design system

One set of design tokens and a few shared components make every Steed
surface look and behave alike: Settings, Style, the management pages, the
agent panel, New Tab, menus, dialogs and popovers. The tokens live in one
file, `browser/web/root.css`, which every Steed page loads first (New Tab,
Welcome and your own pages too); the components build on them.

Your own look still wins. The roles are made from the palette people and
agents already style (`--bg`, `--surface`, `--ink`, `--muted`,
`--border`, `--accent` and the rest, from Style's colours, the New Tab
photo or your own CSS), so changing one of those changes every role built
on it. Any token can also be set directly in Style's CSS, for example
`:root { --radius-card: 6px; --row-menu: 28px; }`.

## Type

| Token | Value | Use |
|---|---|---|
| `--font-ui` | Mona Sans (or the desktop's font: Style → Typeface) | All interface text |
| `--font-title` | Mona Sans SemiExpanded | Page and dialog titles |
| `--font-display` | Mona Sans Expanded | Display only: the New Tab name, the largest titles |
| `--font-serif` | Georgia, Iowan Old Style, Noto Serif | Reader view and long answers |
| `--font-mono` | the desktop's monospace | Code, technical details |
| `--text-scale` | 1 | Settings → View → Text size (or the desktop's): every size below, and each page's own, is times this |
| `--icon-scale` | 1 | A chosen Text size (1 following the desktop): the tab strip's icons and buttons are times this |
| `--text-xs` | 12px | Meta, captions, shortcuts: the smallest text anywhere |
| `--text-sm` | 13px | Body text of the interface |
| `--text-md` | 15px | Emphasis, card titles |
| `--text-lg` | 17px | Sub-sections |
| `--text-xl` | 20px | Sections, dialog titles |
| `--text-2xl` | 30px | Page titles |
| `--text-3xl` | 44px | Display |
| `--weight-text` | 450 | Text |
| `--weight-label` | 600 | Labels, buttons, headings |
| `--weight-display` | 700 | Titles and display |

Times, sizes, counts and zoom use tabular numerals
(`font-variant-numeric: tabular-nums`), so they don't jitter as they change.
Nothing is set below 12 px (a test checks every shared and page stylesheet).
Every font size on Steed's pages is a token above or a size times
`--text-scale` (`calc(14px * var(--text-scale))`), so Text size reaches it
(a test checks that too), the tab strip's included (its rows grow with
it); only display headings that grow with the window (`clamp()`) keep their
own.

## Colour roles

| Token | Built from | Use |
|---|---|---|
| `--canvas` | `--bg` | The page |
| `--raised` | `--surface` | Cards, fields |
| `--overlay` | `--surface` (dark: 6% lighter) | Menus, popovers, dialogs |
| `--line-subtle` | `--border` at 55% | Dividers inside a card |
| `--line-strong` | `--border` | Edges of fields and cards |
| `--text-primary` | `--ink` | What you read |
| `--text-secondary` | between `--ink` and `--muted` | Descriptions, help |
| `--text-tertiary` | `--muted` | Meta, shortcuts, placeholders |
| `--accent-fill` | `--accent` | Primary buttons, switches, selection (text on it: `--on-accent`) |
| `--accent-text` | `--accent`, clamped | Links and accent text |
| `--accent-soft` | `--accent` at 14% | Chosen rows, highlights |
| `--accent-glow` | `--accent` at 24% | Focus glow, the jump-to highlight |
| `--danger`, `--danger-soft` | `--error`, `--error-bg` | Destructive actions, errors |
| `--warning`, `--warning-soft` | `--warning`, `--warning-bg` | Warnings |
| `--success`, `--success-soft` | `--green`, `--green-soft` | Saved, connected |
| `--agent`, `--agent-soft` | a warm violet of its own | What an agent made or is doing |

Every text role (primary, secondary, tertiary and `--accent-text`) reads at
4.5:1 or more on canvas, raised and overlay, in light and dark, and on the
colours taken from any New Tab photo (`browser.look.chrome_style.page_colors` clamps
`--muted` and the photo's accent against all three). Success, warning and
danger text read at 4.5:1 on their own soft backgrounds too (a badge, a
notice), in light and dark; `tests/window/test_accessibility.py` measures the text
on every Steed page. An accent the person
picks is kept as chosen for buttons, with `--on-accent` text that reads on
it; as text it is moved just far enough to read (`--accent-text`, written by
`browser.look.page_style.PageStyle.css`). Never use OS blue: every highlight is
the accent.

More contrast (Settings → View → Contrast: More, or Follow the desktop with
the desktop's high contrast on; Steed's pages get `data-contrast="more"`,
as Qt WebEngine never reports `prefers-contrast`) makes `--muted` 82% ink,
`--border` 55% ink (so lines read 3:1), `--text-secondary` full ink,
glass solid and the focus ring 3 px. It sits above your own colours on
purpose. An engine that reports `prefers-contrast: more` gets the same;
`forced-colors: active` keeps the focus ring and chosen items in the
system's Highlight.

Incognito is a full theme built from the same roles: its own palette
(`INCOGNITO_COLORS` in `browser/look/page_style.py`: a deep plum canvas and
cards, violet lines and a violet accent, every text role 4.5:1 on it) for
Steed's pages in an incognito window, the plum toolbar and violet focus ring
in the chrome (`browser.look.page_style.incognito_style`), and its mask on the
tab strip's New Tabs (the toolbar badge's glyph, `TabStrip.set_private`).
The private profile is a theme of its own built the same way, in deep teal
(`PRIVATE_COLORS`, `PRIVATE_TOOLBAR`), with its own icon (a person with a
padlock: `private` in the menus' and tab strip's glyphs) and badge
(`#PrivateBadge`), so its windows aren't taken for incognito's.

Light and dark reach every surface: Steed's pages, menus, dialogs, the
command palette (the menus' glass panel) and New Tab, whose photo (or a dark
colour) takes dark text in light mode, over a band of soft light behind the
column of words only (60% `--sheen` at its core keeps text 4.5:1 even over
black; it fades out to either side and above the name, so the photo shows
whole around it, and follows the column when the customize panel opens; the
pencil, the profile's name and the photo's credit have a 78% backing of
their own; your CSS can set `--band`, its half-width), and white text over a
dark scrim in dark mode. Steed's own error page, which replaces Chromium's
(`browser/navigation/error_page.py`, `browser/web/error.css`), gets the same tokens from
`root.css` and the profile's colours.

## Shapes

| Token | Value | Use |
|---|---|---|
| `--radius-chip` | 6px | Chips, checkboxes, small tags |
| `--radius-control` | 10px | Inputs, buttons, menu rows, list items |
| `--radius-card` | 14px | Menus, popovers, cards |
| `--radius-sheet` | 20px | Dialogs, sheets, the page card |
| `--radius-full` | 999px | Pills, switches, avatars only |

Focus rings follow the element's own corners plus 2 px: `--focus-ring`
(2 px of `--accent-fill`) at `--focus-offset` (2px).

## Depth and materials

| Token | Value | Use |
|---|---|---|
| `--elevation-1` | 0 1px 2px, 8% | Cards at rest, the current tab |
| `--elevation-2` | 0 8px 24px, 16%, a 1px lit top edge | Menus, popovers |
| `--elevation-3` | 0 24px 64px, 28% | Modal dialogs |
| `--scrim` | black at 40% | Behind a modal dialog |
| `--scrim-blur` | 8px | The scrim's blur |
| `--glass-blur`, `--glass-saturate` | 24px, 1.4 | Glass: chrome, menus, popovers |
| `--glass-fill`, `--glass-edge` | the overlay at 94%, a 10% hairline | Glass chrome, chips, panels; a personality makes it clearer (Bold: 89%) |
| `--popover-fill` | the overlay, solid | A list or toast opened over a page's own words: solid whatever the personality, so they never read through it even where the blur isn't drawn (software drawing, offscreen); your CSS can make it clearer |

Dark mode deepens the three shadows (they are what separates layers there).

## Motion

| Token | Value | Use |
|---|---|---|
| `--motion-micro` | 120ms | Hover, focus, presses |
| `--motion-popover` | 190ms | Menus and popovers opening |
| `--motion-exit` | 160ms | Anything closing |
| `--motion-panel` | 260ms | Panels and sheets |
| `--motion-theme` | 400ms | Light/dark and colour changes cross-fade |
| `--ease-enter` | cubic-bezier(.2, .8, .2, 1) | Entering |
| `--ease-exit` | cubic-bezier(.4, 0, 1, 1) | Leaving |
| `--popover-scale` | .96 | Popovers grow from this, at their anchor |

Tabs slide to their new places when one closes or moves (`--motion-popover`
on `--ease-enter`, FLIP in `tabs.js`), and a closed tab shrinks away where
it was (`--motion-exit` on `--ease-exit`); with less motion nothing moves.

With less motion (the desktop's reduce-motion setting, or Settings → View →
Motion: Minimal) the durations drop to 120 ms and `--popover-scale` to 1:
Qt WebEngine doesn't pass the desktop's setting to pages, so Steed reads it
from the desktop's settings portal (GNOME's and Cinnamon's
`enable-animations`, KDE's `AnimationDurationFactor`; `browser.look.lumen.desktop_reduces_motion`)
and runs at Minimal while it is on;
short fades, nothing moves.

Menus grow from where they were opened (their button, the pointer, the row
of their parent menu: `--origin`, set by `menu.js`) while their window fades
in (`browser.look.lumen.open_window` with `POPOVER_MS` and `enter_curve()`, the same
timing in Qt); dialogs arrive in `PANEL_MS`. The choice lists in Steed's pages
grow in and shrink out (`--motion-exit`, `--ease-exit`). A menu closes at
once: it is a window of its own, which not every desktop can fade (Wayland
can't), and a close that waited would hold up the click that closed it.

## Density

| Token | Compact | Comfortable | Airy |
|---|---|---|---|
| `--row` | 28px | 34px | 42px |
| `--row-menu` | 28px | 32px | 38px |
| `--space` | 8px | 12px | 16px |
| `--space-card` | 12px | 20px | 28px |

One control sets it: Settings → View → Density (and the same choice in
Style → Tabs & toolbar), saved in the layout (`density`: `compact`,
`comfortable` or `airy`, `browser/look/layout_preferences.py`). Every Steed page
gets it as its `data-density` attribute, which picks the column above (the
Settings cards, the management pages' cards, rows and table cells, the
choice controls); menus' rows follow it (`ROWS` in `browser/surfaces/html_menu.py`), and so
do the toolbar's buttons (28, 32 or 36 px, `browser.look.chrome_style.toolbar_stylesheet`),
its spacing (`DENSITY_METRICS` in `browser/navigation/address_bar.py`) and the tab strip's
rows. Changing it reaches every open page at once.

## Components

### Menus

Every menu is one component (`browser/surfaces/html_menu.py`, `browser/web/menu.*`): the ☰
menu and its sub-menus, right-click menus on pages, links, images,
selections and tabs, the site, key, profile and extensions menus, the media
button's menu, the workspace button's, History, Bookmarks and Downloads rows' menus,
and Steed's pages' own Copy / Select all menu. A panel with
`--radius-card` corners and 6 px inside, rows of `--row-menu` (32 px at
Comfortable) with a `--radius-control` highlight in `--accent-soft`,
shortcuts in `--text-tertiary` with tabular numerals, a 12 px chevron icon
for sub-menus, and the zoom row's −, 100% and + as 28 px targets.

Icons go on every row of a panel or on none: a panel shows its icons only
when each of its rows has one (`ICONS` in `browser/menus/menu_layout.py`), so the ☰
menu has an icon on every row and right-click menus have none, as in
Chrome. `browser.surfaces.popups.show_context_menu(menu, widget, point)` shows any
`QMenu` as this component from inside a browser window, and
`browser.surfaces.html_menu.attach(button, menu, window)` opens one under a toolbar
button.

A row can say more (properties on its `QAction`, read by
`HtmlMenu.publish`): `steed_icon` names its line icon; `steed_detail` adds
a second, quieter line (`--text-xs` in `--text-secondary`, the row
`DETAIL` px taller); `steed_progress` (0-1, or -1 when unknown) a thin
`--accent-fill` bar under it; `steed_buttons` (`[(icon, tip, run,
keep_open)]`) its own 28 px icon buttons at the end, which run without
closing the menu when `keep_open`; and `steed_header` shows it as a status
line at full strength (an icon, `steed_tone` `good` or `warn` for its
colour, an optional `steed_count` pill), not as a greyed-out row. The
downloads popover (the toolbar's ↓) is built from these.

Tooltips on Steed's own widgets show after 400 ms
(`browser.look.chrome_style.TOOLTIP_DELAY_MS`, not Qt's 700) in the toolbar's colours.

Still native, on purpose: the plain interface (Settings → View → Simpler
tabs and menus, `browser.surfaces.interface_mode.native()`), where every menu is Qt's;
the top menu bar (Ctrl+Shift+M), a Qt menu bar; and the bookmarks bar's
folders, which open a bookmark in a background tab on a middle-click or
Ctrl+click, which only a Qt menu tells apart. A menu shown while a modal
dialog is open stays Qt's (the dialog would block Steed's).

### Choices

Steed's pages never show the engine's `<select>` (a bright OS-blue list in a
dark glass page). `browser/web/controls.js` and `controls.css`, loaded into
every Steed page, turn each one into:

- a **segmented control** for two to four short choices (each label up to
  24 characters, 56 in all): a `radiogroup` of `radio` buttons; ← → ↑ ↓,
  Home and End choose;
- a **glass list** for more (or longer) choices: a `combobox` button that
  opens a `listbox` popover in `--popover-fill` with `--radius-card` corners
  (below the button when the whole list fits there, as in Chrome and
  Firefox, else on the side with more room),
  rows with a `--radius-control` highlight in `--accent-soft`, a tick on the
  chosen one, a swatch for colour values (`#rrggbb`, or `data-swatch` on an
  option), and labels like "Full: a glow in each site's colour" shown as a
  name over what it does. ↓ ↑ Enter or Space open it; ↓ ↑ Home End Page Up
  and Page Down move; letters jump (type-ahead); Enter or Space choose;
  Escape closes without choosing (and goes no further); Tab leaves. An
  option's `data-detail` is a line under its name in the open list only
  (the agent panel's models: "Haiku" in the box, "fast and light, uses the
  least" under it while choosing).

A page that runs no script (New Tab's customize panel) writes the same
segmented control as links: `<div class="steed-segmented" role="radiogroup"
aria-labelledby="…">` around `<a role="radio" aria-checked="…">` choices,
each a `steed:` action; Steed's own script in the page moves along it with
the arrows.

Both are named by the select's `<label>` (`aria-labelledby`). The select
stays in the page, hidden, as the source of truth: its id, value, options
and events are what the page's code and tests use. Setting `select.value`
(or `selectedIndex`, or an option's `selected`), replacing its options,
or disabling or hiding it shows in the control; a choice in the control
sets the select and fires `input` and `change` as a person's would.
`<select data-control="segmented">` or `"list"` picks one by hand (the
agent panel's agent, model and spending lists are lists, as small pills by
the message box); `<html data-selects="native">` leaves a page's selects
alone (`NATIVE_SELECT_PAGES` in `browser/surfaces/html_surface.py`, empty now);
`window.steedControls.enhance(select)` turns one on by hand.

### Buttons

One button style in Settings and Style (and Steed's full pages): the row's
height (`--row`, the same as a choice list's button, so a button beside a
list lines up), `--text-sm`, `--weight-label`, `--radius-control`
corners. A page's main action alone is filled (`button.primary`).

### Scope

Every setting in Settings and Style says which profiles it applies to, in
a small quiet pill after its name: **Every profile**, or **This profile
only** in the accent's soft tint (the words are `SCOPE_EVERY` and
`SCOPE_THIS` in `browser/newtab/start_pages.py`). `steedControls.scope(name,
kind, words)` (`controls.js`, `.steed-scope` in `controls.css`) puts
one after a name: `kind` is `every`, `this` or `profile` (Style's
settings that follow its scope control). The words are drawn from
`data-words`, so a page's search and a label's own text never count them.
A group of fields (Style's colours, the toolbar's buttons) has one, on its
heading.

### Steed's own words, and pictures for empty pages

Steed's names for its own things (Errands, Packs, Your pages, Panel apps,
Watches, Agent dashboards) each come with a one-line example, kept in one
place (`browser/surfaces/terms.py`) and said where people meet them: the thing's page,
its card in Settings → All pages and its menu's tooltip. While the page
has none of them yet (Packs: always), it shows a small picture of one in
use: `terms.picture(key)` is a label Steed's pages draw from their own fixed
pictures (`PICTURES` in `browser/web/dialog.js`, by name; Panel apps' page has its
own), in the page's colours (`--raised`, `--line-strong`, `--accent-soft`,
`--agent-soft`), with what it shows under it.

### Labels in sentence case

Every label people read is in sentence case, as Chrome writes its menus:
menu items and sub-menus ("Open link in new tab"), the command palette,
dialog titles ("Edit bookmark"), buttons, tooltips and Steed's pages.
Names keep their capitals: Steed, Codex, Claude Code, the Chrome Web Store,
and New Tab and Welcome where they name the pages ("Customize New Tab…";
a new tab's own title reads "New tab"). A message that names a label writes
it as the label reads ("View → Translate page shows the original"). What
people named themselves (profiles, groups, bookmarks, extensions, commands)
is left as they wrote it. `tests/menus/test_sentence_case.py` holds Steed's
windows, pages and docs to this.

Labels are keys too: the menus' tables (`browser/menus/menu_layout.py`), the
palette's words, pages asking for a command's shortcut (`data-keys`) and
the shortcuts you saved (config.json's "shortcuts", by command name) find a
label with `menu_layout.key()`, whatever its case. A shortcut saved under a
label's older Title Case name keeps working and is saved again under the
name the menu shows; a name no command has now (an automation's that is
gone, say) is kept as it is.

### Dialogs

Every dialog of its own (a window: New skill, Tab group, Sessions, Export
settings, Watch with agent) dims the window behind it, and the window waits
until it closes (window-modal, though Steed doesn't wait for its answer):
`browser.surfaces.html_dialog.Scrim` covers the window with a lightly blurred copy of it
under `--scrim` (black at 40%), and casts the dialog's `--elevation-3`
shadow on it; a dialog opened from another casts its shadow on the same
scrim, which dims once. What stays beside the page dims nothing and leaves
the window yours (`HtmlDialog.beside_page`): the bookmark bubble, a website's
question, and an agent's questions and a chat's details (`beside_page` on
their dialog). In a dialog
(`dialog.css`) a label sits 8px above the field it names, and a field has
16px before the next label, tabs or row of buttons; a choice between two
ways of doing one thing is tabs (New skill: Write it / Describe it).

### Lists and empty states

Steed's pages draw a Qt list's rows (`browser/surfaces/html_dialog.py`, `dialog.js`). A
list can ask for more with properties: `row_actions` (up to four labels,
with the list's `row_action(item, index)`) puts each row's actions in the
row, seen as it is pointed at or has the keyboard, so nothing appears below
the list or moves when a row is chosen; `variant` "timeline" draws History's
days with a time spine and no column headings. A list with nothing in it
says so with a glyph (`empty_icon`: downloads, history, bookmarks, files,
skills, permissions, or a plain list), a title (`empty_title`), its line
(`empty`) and, when there is one, its first step as the main button
(`empty_action`, run by the list's `empty_action()`): "Nothing downloaded
yet" with Open Downloads folder. A button's `tone` property says how it
reads when its words would say otherwise ("neutral" for Clear history…,
whose own step asks in red).

### Focus

Every focusable thing shows one ring when the keyboard reaches it:
`--focus-ring` at `--focus-offset`, which follows the element's own corners
(a 10-corner button gets a 12-corner ring). Text fields light their edge in
`--accent-fill` with an `--accent-glow` halo instead. A setting the command
palette jumps to wears the ring on its card (or on its own row, rounded, in
a card of several) with a 1.2 s glow as it arrives.

## Personality

Style → Personality sets the whole look with one move: two sliders, Calm ↔
Bold and Dense ↔ Airy, and four presets that place both (Calm, Bold,
Minimal, Rich). It applies as you move, and one **Undo** puts back
everything as it was before you began. `browser/look/personality.py` holds the
mapping; the middle of both (50, 50, **Steed's own**) changes nothing.

| Axis | What it sets | Where it is saved (and changeable on its own) |
|---|---|---|
| Calm ↔ Bold | the accent's saturation (kept 4.5:1 as text), line strength (`--line-strong`), glass (`--glass-fill`, `--glass-blur`), motion (`--motion-popover`, `--motion-panel`, `--popover-scale`) | the style's `personality` (tokens written by `PageStyle.css`; your CSS comes after and wins) |
| Calm ↔ Bold | the light around the page and its shadow | Style → Page look (`lumen.light`, `lumen.card_shadow`) |
| Dense ↔ Airy | the corners (`--radius-control`, `--radius-card`, `--radius-sheet`) | the style's `personality` |
| Dense ↔ Airy | the page card's corners and the space around it | Style → Page look (`lumen.card_radius`, `lumen.card_margin`) |
| Dense ↔ Airy | Compact, Comfortable or Airy | Settings → View → Density (the layout) |

It follows the page's scope (this profile, or every profile with the box at
the bottom), like the rest of Style. Agents can propose one too:
`{"personality": {"boldness": 80, "airiness": 30}}` in a style patch
(`style_guide()`). Not yet: the browser's own toolbar accent keeps its colour
(only Steed's pages take the personality's accent). Welcome's first screen
offers the four presets and Steed's own as cards, each drawn in its own
tokens (`welcome_look_styles` in `browser/newtab/start_pages.py`), beside a small
browser in the page's; a choice applies through `browser.look.personality.apply`
(Style's own Personality keeps its one undo).

### Describe a look

At the top of Style, **Describe a look** ("calmer and denser", "warmer,
rounder, less glass") asks your agent to restyle Steed. It goes to the agent
quick jobs use (Settings → Agents → Quick jobs: your sidebar agent unless you
chose another, such as a model of your own), with only your words and the
look's values now; it answers with text, as a settings proposal
(`settings.propose`'s document), and gets no browser access. Steed takes only
the look from it: Style's own values (`style`: the personality, the page
card, glass, bars, loading bar, accent and Browser colours), View's Dark
appearance, Dark websites and Animations and effects, and the tabs' style,
size, accent and icons, density and browser text from the layout
(`browser/look/look.py`). Anything else (a privacy setting, shortcuts, your own
CSS) refuses the whole answer, and nothing changes. There is no popup: the
request is your own, on the Style page. Steed makes the changes one after
another, each control lit in the agent's colour as it moves and scrolled into
view, lists what changed (*Page corners 12 px → 6 px*), and one **Undo** puts
every one back. A value already as asked is left alone ("it already looks
like that"); a personality goes first, as its own sliders would, and values
named with it win. The agent is told, in three lines, what Steed's guide for
agents says of the look (`browser/agents/guide/agent-guide.md`): each value
shows in both the light and the dark theme, values that go together change
together, and your Dark appearance stays as it is unless you ask for light or
dark. `browser/look/style_talk.py` holds the flow.
