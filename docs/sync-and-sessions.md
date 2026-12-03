# Sync, sessions and moving settings

Keeping your things across computers and across days: one file with a
profile's settings, named sessions of your windows, and sync between your
computers through a folder you choose. [Documentation index](README.md).

## Export and import settings

**Tools → Import and sync → Export settings…** (also in the command palette)
writes one file with this profile's settings, to keep or to bring to another
computer. Tick the groups that go in it (all are ticked):

- **Settings**: every setting in Settings and `steed:config` that is changed
  by name, and your search keywords.
- **Style**: this profile's colours, fonts, page CSS and theme, and the
  layout's spacing, browser text size, agent sidebar and tab strip.
- **Shortcuts and menus**: the keyboard shortcuts you changed, the toolbar's
  buttons and order, the menu order and action panels.
- **Bookmarks**, with their folders.
- **Site permissions**: what each site may use (camera, location…; those set
  for every profile too) and per-site settings (zoom, JavaScript, pop-ups…).
- **Extensions list**: the Chrome Web Store extensions to install again, and
  whether each is on. Extensions added from a folder or file stay here.
- **Watches and automations** of this profile.

Never in the file: passwords, passkeys, addresses and cards (**Passwords →
Export** makes its own file, a plain-text CSV after a warning, as in Chrome and
Firefox; Steed has no encrypted password export), history, cookies, keys and
tokens (a setting whose name looks like one is left out), what agents may do
(their access, sites and the commands Steed runs for them: a file must never
grant an agent anything or name a program to run) and Steed's own records
(window size, tips seen).

**Import settings…** reads such a file and checks all of it before anything
changes: a damaged, cut-off or altered file, or one with a value Steed would not
accept, is refused whole and nothing changes. A setting a newer Steed has and
this one doesn't is left out and named. Then it lists, under each group, every
change the file would make against what this profile has now ("Home page:
steed:newtab → https://…", "Add bookmark “Trip” in Travel", "Allow camera for
https://meet.example") and applies only what you tick. All are ticked except
the settings for how agents work (cost limits, chat effort…), which you tick
yourself. An import adds and changes; it never removes a bookmark, a shortcut
or a site's choice. Watches and automations arrive paused (they can run your
agent); an automation started by a watch comes in to be run by hand, since
watches are this computer's. Extensions install from the Chrome Web Store.
Incognito windows neither export nor import. The file is JSON
(`"kind": "steed-settings"`), so you can read it, or keep it in your own
backups.

## Named sessions

**Tabs → More tab tools → Save session…** names what you have open and keeps
it: **Save this window**, or **Save all N windows** of this profile when it has
more than one. **Sessions…** (beside it) lists your sessions by name with how many windows and
tabs each has and when it was saved, and shows the tabs of the one you pick.
The tab menu (right-click a tab → **More**) has **Save window as session…** and
**Sessions…**; the command palette finds both.

- **Open** opens the session in new windows, one per saved window.
- **Open here** puts the session's first window in place of this window's
  tabs (its other windows open beside). The tabs you had are recorded in
  **Session history** first, and Ctrl+Shift+T reopens them one by one.
- **Update** makes the session hold what is open now (this window, or every
  window if you saved all of them).
- **Rename…** and **Delete**.

Tabs load as you select them, pinned tabs, groups and their colours come back,
and opening a session twice gives two sets of tabs (a group already open gets a
second one beside it, "Trip 2"). A session stays until you delete it, unlike
Session history, which Steed records by itself and trims. Each profile keeps
its own sessions, in Steed's session format, in
`<profile>/named_sessions.json`; incognito keeps none.
