# Translation

Steed can be shown in another language. What it shows is marked for
translation (its menus, command palette, Settings, Welcome, New Tab, the
toolbar, the page menu, History, Bookmarks, Downloads, the page that
couldn't load and Settings' dialogs today; What is covered says the rest), and
anyone can add a language without changing Steed's code: see Adding a
language. Keeping a language complete is up to whoever wants it; a text a
catalog lacks shows in English.

Canadian French is Steed's sample language: it proves the mechanism works
(a translated card, plurals, key names, a page's script) and is kept up
best-effort, so a new text may show in English in it for a while.
This page says how it works, how to add a language or a string, what is
marked and what marking the rest would cost.

## Choosing the language

Settings → General → **Language**: your desktop's language (the default: the
first of your desktop's languages Steed has a catalog for, else English), or
one you choose. It takes effect the next time Steed starts (as Chrome's
language does), and Settings says so when you change it. Anything the chosen
catalog doesn't translate shows in English. `config.json` keeps it as
`language` (`"system"` or a code such as `"fr-CA"`).

A language Steed has in one region serves the others: French from France gets
Canadian French rather than English.

Two other settings are separate and never follow this one, as in Chrome and
Firefox:

- **Websites' languages** (`page_languages`, sent as `Accept-Language`):
  your desktop's languages, or the list you set. Steed sets it on every
  profile from `QLocale.system()`, not from the language Steed is shown in.
- **Spell check** (`spellcheck_language`): the dictionary you chose, or
  none.

## How it works

One mechanism for the Qt side and Steed's HTML pages (`browser/i18n.py`):

- **Catalogs** are gettext `.po` files: Steed's own in `browser/locale/`
  (`fr_CA.po`), yours in `~/.custom_browser/locale/` (or the `locale` folder
  of `--data-dir`). Yours are read after Steed's, so a catalog of your own can
  add a language or reword some of Steed's translations. A language's base
  catalog (`fr.po`) is read before its region's (`fr_CA.po`). Fuzzy and empty
  entries are skipped, and a translation that drops or adds a `{placeholder}`
  is refused (English shows instead), so a catalog can never break a page.
  `browser/locale/steed.pot` is the template: every marked English text.
- **Python**: `tr("New tab")` is the text in the language Steed is shown in;
  `N_("…")` marks text kept in a table (translated with `tr()` where it is
  shown); `trn("{n} tab", "{n} tabs", n)` picks the plural form as the
  language counts (French counts 0 and 1 as singular) and `fill(text, n=…)`
  fills its placeholders (safely: a stray brace never raises).
  `tr("Back", context="welcome")` tells apart one English word meant two ways
  (a step back in Welcome, the browser's Back). `tr_html()` and `tr_attr()`
  give the same as HTML text or a quoted attribute, for pages Steed writes in
  Python (Welcome).
- **Steed's HTML pages** (`browser/web/`): an element with `data-i18n` (text only,
  no markup inside; the space around its words stays) has its text
  translated, and `data-i18n-attrs="title placeholder aria-label"` translates
  those attributes (`data-format` and `data-none` too, the words a shortcut
  is said in), before the page is shown (`browser/surfaces/html_surface.py`, so a page
  never shows English first). Words beside markup (a `<code>` example, a
  `<b>` button name) are each in a `<span data-i18n>`. What is never
  translated (a brand, a language in its own words, an example address, a
  User-Agent) is marked `translate="no"`, as HTML has it; Steed's choice
  controls keep it on their copies of a list's names. A page's
  own script gets `steedT('Text', {values})`, `steedT.n(singular, plural,
  count)`, `steedT.number()` and `steedT.date()` (`browser/web/i18n.js`); Steed
  sends it only the translations its script uses, and the plural rule as a
  table (Steed's pages may not evaluate code). Translations are always text,
  never markup.
- **Numbers and dates** go through the locale: `i18n.number()` and
  `i18n.date()` use `QLocale` (`1 234,5` in French), and Steed sets Qt's
  default locale to the language at start; pages use `Intl` with the page's
  `lang`.
- **Right to left**: a right-to-left language (Arabic, Hebrew, Persian, Urdu…)
  mirrors every window (`QApplication.setLayoutDirection`) and gives Steed's
  pages `dir="rtl"`. Their stylesheets (`browser/web/*.css`, New Tab's and
  Welcome's in `browser/newtab/start_pages.py`) say start and end, never left or
  right (`margin-inline-start`, `inset-inline-end`, `text-align: start`), so
  they mirror with it; what logical properties can't say (an inset shadow's
  side, a switch's slide, an animation along the line: a progress bar's
  sweep, Welcome's slides, New Tab's shimmer) turns with `--inline-sign`
  (`root.css`), and arrows along the line (a sub-menu's chevron, Back) face
  the other way.
  Steed's menus put labels on the right and shortcuts on the left, open
  sub-menus (and right-click menus) leftwards, and ← opens a sub-menu.
  A rule that is the same both ways (a centred notice, a tab's two flares)
  keeps `left`/`right` (or its `translate`) with a `/* … both directions */`
  comment; `tests/core/test_translation_guard.py` fails on any other.
- **Key names** are Qt's for the language (`Ctrl+Maj+N` in French), the
  same in menus, the command palette, tooltips and Steed's pages
  (`shortcuts.shown()`: `QKeySequence`'s native text); saved shortcuts stay
  in Qt's portable form (`Ctrl+Shift+N`).
- **Qt's own words** (OK, Cancel, a file dialog's) come from Qt's `qtbase_*.qm`
  translations when one exists for the language. A page's right-click menu
  is Steed's: it names the engine's items itself, in Chrome's words
  (`webengine.MENU_NAMES`, marked), and finds each by what it does
  (`QWebEnginePage.WebAction`), never by its name, so the menu is in the
  language Steed is shown in and keeps its own items (Open link in incognito
  window, Search for…, Ask agent ▸) in place whatever the engine calls its
  items.

### Commands have ids

Menu labels used to be the keys that saved shortcuts, the menu tables
(`browser/menus/menu_layout.py`), icons and the palette's words looked commands up by.
A translated label can't be a key, so every command has a stable id in
`browser/menus/commands.py` (`"command_palette": N_("Command palette…")`). Menus are still
built with their English labels; `commands.assign()` gives each action its id
and then its label in the language Steed is shown in. Saved shortcuts are kept
by id (`{"command_palette": "Ctrl+K"}`); a shortcut saved by label before
(in any case, or under an older name) is found and saved again under its id the
first time Steed starts. Menu orders were already kept by id (`general`,
`tabs`…). Something of yours in a menu (an extension's item, a profile) is kept
by its label, as before; your skills, automations and commands by their own
ids. Agents are told commands by their English labels, whatever language the
menus show.

## Adding a string

1. Mark it where it is written: `tr()` (or `N_()` in a table, `trn()` for a
   count) in Python, `data-i18n` / `data-i18n-attrs` in a page's HTML,
   `steedT()` in its script. A new menu command gets an id and label in
   `browser/menus/commands.py`. Keep the words whole: `tr("Ask {name} about this page")`,
   never pieces glued together, so a language can order them its own way.
2. Run `.venv/bin/python -m browser.i18n_extract --update`: `steed.pot` gets
   it, and each `.po` gets an empty entry for it (English until translated).
3. Translate it in each `.po` you can (or leave it: it shows in English).

`tests/core/test_translation_guard.py` fails when text in a translated surface
isn't marked (Settings, the dialogs, History, Bookmarks, Downloads, Watches,
New Tab, the toolbar and the page menu are also shown in `en-XA`, so what
Steed sends them is checked too; a file listed in its `MARKED_FILES` may
hand Qt no unmarked text), and when `steed.pot` is out of date. Nothing requires a
language to be complete: a text its catalog lacks shows in English.

## Adding a language

No change to Steed's code is needed, and the language can be as complete as
you like: whatever it leaves out shows in English.

1. Start your catalog: `.venv/bin/python -m browser.i18n_extract --yours de`
   (any code: `pt-BR`, `ru`…). It writes `~/.custom_browser/locale/de.po`
   (with `--data-dir FOLDER`, the `locale` folder of that data folder, as
   Steed's own `--data-dir`) with every text Steed shows, empty, and the
   language's `Language` and `Plural-Forms` headers (gettext's; a language
   Steed doesn't know starts with English's two forms, to set in the editor).
   Or copy `browser/locale/steed.pot` there yourself.
2. Translate it in any PO editor (Poedit, Lokalize, Gtranslator, Weblate) and
   save. A translation that drops or adds a `{placeholder}` is skipped (English
   shows instead), so a slip never breaks a page.
3. Choose it in Settings → Language: it is listed at once and shows from the
   next start.
4. See how complete it is: `.venv/bin/python -m browser.i18n_extract --stats
   de` counts the texts Steed would show translated (Steed's catalog and
   yours, as loaded), says which were skipped for a `{placeholder}`, and lists
   the files with the most left to translate.
5. When Steed's texts change, run step 1 again: new texts come in empty, your
   translations stay, and those of texts Steed no longer shows are kept as
   `#~` entries your editor offers when a text was only reworded.

To share it with everyone, put it in `browser/locale/` instead (Steed's
catalogs, which `--update` keeps in step).

**Made-up languages** for checking Steed itself, as Chrome has them:
`en-XA` (every marked text accented and a third longer, in brackets: text
that grows, as German's does, and anything left unmarked shows plain) and
`ar-XB` (right to left). Set `language` to `en-XA` or `ar-XB` in
steed:config (Settings → Language lists them only once chosen, as Chrome keeps
its own out of its settings).

## What is covered

What is marked can be translated; the French column is the sample's state
when this was written.

| Surface | Marked and in French |
| --- | --- |
| Menus (menu bar, ☰ menu, their sub-menus and lists: skills, automations, your commands, extensions, workspaces, saved groups, closed windows, profiles, tabs from other devices), with their tips, and Steed's menu panels' own words (title, Back, Open in Settings, the zoom row) | yes, except tips written in `browser/surfaces/terms.py` |
| A page's right-click menu (the engine's items, Steed's own, Ask agent ▸) | marked; not in French yet |
| Command palette (page and the plain one), its rows' kinds and paths, and Settings' settings (found by their English names too) | yes |
| Settings: every card's rows, descriptions, buttons, badges and notes, its dialogs, and what Steed sends it (choices, notes on local models and spending, what a profile can't do, what saving did) | yes; steed:config (every setting by name) is a developer page and stays English |
| Welcome (every step, the questions and what each answer sets, the tour) | yes |
| New Tab (the search box, Customize and every choice in it, top sites, suggestions, Classic's cards, incognito's note, the clock's greeting) | marked; not in French yet |
| The toolbar: every button's tip and name, the address bar's suggestions and the site button | marked; not in French yet |
| The page that couldn't load (its title, help, buttons, Did you mean, Details) | marked; not in French yet |
| History, Bookmarks, Downloads and Watches (their headings, buttons, empty lists, statuses, right-click menus; dates in the language's words), and every Steed page's title | marked; not in French yet |
| Settings' dialogs: Import, Keyboard shortcuts, Search keywords, and the frame every Steed dialog and page has (`dialog.html`, `dialog.js`) | marked; not in French yet |
| The agent sidebar's, Passwords' and Memory's own pages (their HTML) | marked; their scripts and what Steed sends them are not yet |
| Everything else | not yet: English |

### The rest, and what it would cost

A survey of the code (December 2026), counting user-facing strings (a string
in a Qt text call, a capitalised sentence in Python outside docstrings, a text
node or attribute in a page, a sentence in a page's script):

- Qt widgets and dialogs: about 2,200 strings in Qt text calls, 550 of them
  in the main window (`browser/window/`: status bar, dialogs, the page, tab and
  site menus) and about 680 in the `*_dialog.py` modules.
- Python text shown on pages and in messages: about 5,300 sentences, among
  them steed:config's descriptions in `browser/settings/config_settings.py` (about 200),
  New Tab and Steed's pages in `browser/newtab/start_pages.py` (about 120), the
  agent sidebar and task windows (about 270), error pages (about 20) and
  notifications and toasts (about 10). Many in `browser/agents/` are agent prompts
  and tool descriptions, which stay in English.
- Steed's pages (`browser/web/`): about 830 text nodes and 140 attributes (about
  6,100 words), 490 of them in `settings.html` (done since: about 590 texts,
  4,500 words with its script and what Steed sends it); their scripts about
  400 more sentences (`agents.js` the most).

All told, about 6,000 to 8,000 strings, some 50,000 words. Marking is
mechanical but touches most files: about two weeks of focused work, a
surface at a time, each with its slice of the guard test.

Left after round 19 (December 2026; `steed.pot` has about 1,550 texts):
about 1,670 literal texts handed to Qt in 106 files, plus about 290 sentences
built with f-strings or joins that need rewording as whole sentences:
the main window (`browser/window/`) the most (about 410: status notes, its
dialogs, the tab and site menus), then the agent's task window (`browser/agents/approvals/task_dialog.py`,
125), and the other dialogs (the `*_dialog.py` modules: about 520 more, 66 to reword).
Steed's pages' scripts: `agents.js` (about 90 sentences, some English grammar
built from pieces), `memory.js` (24, the same), `style.js` (18),
`passwords.js` (16) and the rest about 60; their HTML: Style (about 130
texts), Reader (40), the config page (24, English by design), Apps, User
scripts and Access (about 55). The agent sidebar's Python
(`browser/agents/chat/agent_sidebar.py`, about 200) and the Watches page's parts in other
modules (`browser/watches/keep_checking.py`, `background_watches.how_it_looks`, which
agents read too) are the next most seen. Translating is
then about 50,000 words per language, plus review. Right to left: Steed's
pages and menus mirror (above), their animations too; Qt widgets mirror on
their own, except what Steed draws itself. Known traps for later: the closed-windows list's dates
(`strftime`), and English grammar built from pieces in some messages.
