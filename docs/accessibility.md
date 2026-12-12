# Accessibility

How Steed works for someone on the keyboard alone, with a screen reader
(Orca), or who needs more contrast, less motion or larger text: what works,
how to use it, how it is checked, and what is left.

Steed's own interface is two kinds of thing. The toolbar, the address bar
and the window around them are Qt widgets; almost everything else is one of
Steed's HTML pages drawn by the engine: the tab strip, the agent sidebar,
New Tab, Welcome, Settings, Style, steed:config, the management pages
(History, Bookmarks, Downloads…), menus, dialogs, the command palette and
the tab map. Websites are the websites' own.

## Keyboard

- **Moving around the window.** `F6` moves the keyboard to the next part of
  the window: the address bar, the page, the agent sidebar (when it is open)
  and the tab strip, then round again; `Shift+F6` goes back. In the tab
  strip the keyboard lands on the tab you are on, ringed in the accent. `Ctrl+L` goes to the
  address bar, `Ctrl+K` searches, `Ctrl+Shift+A` searches your tabs.
- **In the tab strip.** The arrow keys move along the tabs, `Enter` opens
  one (the keyboard stays in the strip), `Delete` closes it and
  `Shift+F10` opens its menu.
- **On Steed's pages.** `Tab` and `Shift+Tab` reach every control in
  reading order, and the focus always shows (a 2 px ring in the accent, 3 px
  with more contrast). Choices that sit side by side (a segmented control) and
  lists of tabs, rows and sections move with the arrow keys; `Home` and
  `End` jump. A glass list opens with `↓`, `Enter` or `Space`, letters
  jump to a choice, `Escape` closes it without choosing. Lists of rows
  (History, Bookmarks, Downloads) move with `↑` `↓`; `Enter` opens a row
  and the menu key or `Shift+F10` gives its menu.
- **The agent sidebar's width.** Its grip, on the edge beside the page, is
  between the page and the sidebar in the Tab order: Tab past the page's
  last control reaches it and Tab again goes into the sidebar; Shift+Tab
  from the sidebar's first control comes back to it, and on to the page.
  ← and → move the edge (Shift: further), Home and End give the narrowest
  and the widest; screen readers call it "Agent sidebar width".
- **Escape** closes what it opened: menus, glass lists, dialogs, the command
  palette, the tab map and New Tab's customize panel.
- **Menus.** The ☰ button opens the browser menu; the arrow keys move, letters
  jump, `→` opens a sub-menu, `Enter` runs a command and `Escape` closes.
- **What has no key of its own.** The site button, the star and Reader view
  inside the address bar take a click; from the keyboard use View → Keyboard
  navigation → *This site's settings…* (the site button's menu), `Ctrl+D`
  (bookmark) and the Reader view command. Every command in the menus can take
  a key of your own (Settings → All pages → Keyboard shortcuts), and the
  command palette (`Ctrl+Shift+P`) finds them all.
- `Ctrl+;` labels the links of a website with letters to follow them from
  the keyboard ([Usage](using-steed.md#usage)).

## Screen readers (Orca)

Steed's Qt widgets and its pages reach screen readers through the desktop's
accessibility bus (AT-SPI): Qt's own bridge, and the engine's accessibility
tree under it, which Qt turns on when a screen reader is running.

1. Start Orca (GNOME: `Super+Alt+S`; elsewhere `orca` from a terminal or
   your desktop's accessibility settings) before or after Steed.
2. If Orca reads the toolbar but not the pages, start Steed with
   `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 ./steed`: some desktops don't announce
   that a screen reader is running, and Qt then leaves its bridge off.
3. `Ctrl+L` reads the address bar ("Address and search bar"); `F6` moves to
   the page, the agent sidebar and the tabs. On a page, Orca's browse mode
   (`Orca+A` switches between browse and focus mode) reads headings (`H`),
   form fields (`F`) and buttons (`B`).

Every control on Steed's pages has a role and a name: native buttons, links
and fields, or ARIA where a control is Steed's own (the segmented controls
are radio groups named by their label, the glass lists combo boxes with a
listbox, the tab strip a tablist of tabs, menus a menu of menu items named by
their title). Lists of rows (History, Downloads, Bookmarks, Cookies and the
other management lists) are grids named by their page (Bookmarks' folders a
treegrid whose rows say their depth and whether they are open), so a screen
reader says which row is chosen as the arrows move; where Ctrl+click
chooses several, how many is said ("3 selected"). Icon buttons carry a name ("Close the agent sidebar", "Search
tabs", "Move Search bar up"). What changes on its own is announced: a
setting's "Saved" tick and the toasts at the foot of a page are status
messages, agent replies arrive in a log (`role="log"`, announced politely as
they come), the agent's activity and delivery lines are status lines, and
errors are alerts. The toolbar's buttons are named (Back, Reload, Passwords,
Browser menu…), with their tooltips as descriptions.

## Contrast, motion and text size

- **Text contrast.** Every text on Steed's pages reads at 4.5:1 or more (3:1
  for large text) in light and dark; the audit below measures each page's
  text against what is actually behind it. The empty address bar's hint
  ("Enter URL or search…") does too, in the toolbar's quiet colour, still
  lighter than what you type.
- **More contrast.** Settings → View → Contrast: *Follow the desktop* (the
  default: on while your desktop's high contrast is on, as Qt reads it;
  turned while Steed runs, it follows at the latest when you come back to
  Steed's window), *More* or *Standard*. More makes quiet text and lines near full
  strength (lines at 3:1 against the page), glass solid and the focus ring
  3 px on every Steed page, menu, dialog, New Tab and Welcome, and in the
  window's own bars: the toolbar's quiet text and the empty address field's
  hint at 7:1, the address field solid with its edge always shown (3:1)
  and a 3 px ring when it has the keyboard, and the tab strip's resting
  titles (7:1), quiet text and lines (disabled buttons keep their quiet
  colour). It sits above
  your own colours on purpose. The engine never tells Steed's pages about
  high contrast on Linux (`prefers-contrast` and `forced-colors` stay off,
  even with Chromium's `--force-high-contrast`), so Steed passes the
  desktop's setting on itself. Pages also follow `prefers-contrast: more`,
  and keep the focus ring and chosen items in the system's Highlight under
  `forced-colors`, where an engine reports them.
- **Less motion.** Settings → View → Animations and effects: *Minimal* is
  flat colours and short fades, nothing moving. Steed also follows your
  desktop's own setting (GNOME's and Cinnamon's animations off, KDE's
  animation speed at instant), read from the desktop's settings portal, as
  the engine doesn't pass it on.
- **Zoom.** `Ctrl++`, `Ctrl+-` and `Ctrl+0` zoom Steed's pages in tabs
  as they zoom websites. Every page in a tab (Settings and its sections,
  Style, steed:config, Memory, the management pages, New Tab, Welcome)
  reflows at 300% on a small window, about 320 CSS pixels wide: nothing
  scrolls sideways or is cut off, except a wide table, which scrolls in its
  own box. Settings puts its sections in a row above the page there, and on
  a short window a page's pinned header, steed:config's search bar and
  Style's preview scroll away with the page instead of covering half of it.
- **Text size.** Settings → View → Text size, as Chrome's Settings →
  Appearance → Font size: *Follow the desktop* (the default) or 90% to 200%
  of Steed's own size (13 px body text). It sizes the words on Steed's pages
  in tabs (Settings, Style, the management pages, New Tab, Welcome…), the
  agent sidebar, menus, the command palette, the tab map and dialogs.
  Following the desktop, 100% is the usual 10-point desktop text: GNOME's 11
  points is 110%, and the list says what the desktop's comes to now. Qt
  folds a desktop's text scaling (GNOME's Large text, Cinnamon's text
  scaling) into the whole window's scale, so pages already follow that part;
  a change to the desktop's font (its typeface or size) applies at once, to
  Steed's pages and its own Qt parts as far as they follow it (Style's
  typeface and a size you choose stay). Layouts hold at 200%: rows,
  cards and the palette's choices wrap rather than run off. The tab strip
  follows it too: its titles grow, and its rows grow with them from the
  height Style → Tab size gives (along the top or at the side). Websites
  keep their own text size (zoom them with `Ctrl++`). A size you choose
  (not *Follow the desktop*) reaches the window's own Qt parts too: the
  address bar, the bookmarks bar, tips, the notes at the foot of the page,
  tooltips and Qt's dialogs (150% is 15 points), and the toolbar's buttons
  and icons and the tab strip's icons, + and close buttons grow with it
  (the strip's rows too); following the desktop, they keep the desktop's
  font and their own size, but a tab's close button and speaker, being
  text, grow with the desktop's text, their hover ring too. The command
  palette widens with the text so its hint still fits. (The small icons
  inside the address field, the site button and the star, keep Qt's size.)
- **Your own CSS.** Style → Your own CSS reaches every Steed page: any token
  can be set there (`:root { --text-scale: 1.4; }` for text at 140%, or one
  size alone: `:root { --text-xs: 14px; }`, your own colours, a thicker
  `--focus-ring`).

## How it is checked

`tests/window/test_accessibility.py` runs `tests/fixtures/accessibility_audit.js`
on every Steed page in light and dark (Settings' sections, Style,
steed:config, Memory and the other own pages, every management page, New
Tab, Welcome, the tab strip, the agent sidebar, the tab map, the command
palette, the menu and six dialogs). It fails on a control without an
accessible name, a role a person operates that can't take the keyboard,
something that takes the keyboard inside `aria-hidden`, a positive
`tabindex`, `aria-selected` where screen readers never announce it (a plain
table's row), an ARIA reference to a missing id, a page without a language,
and text under 4.5:1 (3:1 large). It walks the main pages with `Tab`:
each stop must show the focus and none may hold it. The window's Qt controls
must have names, F6 must go round the window, More contrast and the
desktop's less motion must reach the pages. A gap found and not fixed yet is
listed in its `KNOWN`, so a new page or control that misses any of these
fails the test. `tests/fixtures/reflow_audit.js` checks every page in a tab
at 300% on a 320-pixel-wide page: it fails on a page or a page's own
scrolling box that scrolls sideways, anything past the window or cut off by
its box (words ending in an ellipsis and wide tables excepted), and a pinned
part covering more than 40% of the window.

```bash
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu" \
  .venv/bin/python -m unittest discover -s tests -p test_accessibility.py
```

## What is left

- **No session with Orca yet.** The audit computes names and roles the way
  browsers do, but the AT-SPI tree itself (what Orca receives) has not been
  read: this machine has no virtual X server (Xvfb), Xephyr would open a
  window on the desktop, and Qt's offscreen and VNC platforms don't register
  with AT-SPI (checked: no application appears on a private accessibility
  bus). A manual pass with Orca on a real desktop is the next step.
- **Zoom outside tabs.** The agent sidebar, dialogs, menus and the tab strip
  don't zoom with `Ctrl++`.
- **The address bar's own buttons** (site, star, Reader view) are named for
  screen readers but are not in the `Tab` order (keyboard routes above).
- **Forced colours** can't be seen in this engine on Linux, so those rules are
  untested.
- **Focus after Escape** on New Tab's customize panel goes back to the page,
  not to the Customize button.
