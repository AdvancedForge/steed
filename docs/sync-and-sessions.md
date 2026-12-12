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
Incognito and private profile windows neither export nor import. The file is JSON
(`"kind": "steed-settings"`), so you can read it, or keep it in your own
backups.

## Named sessions

**Tabs → More tab tools → Save session…** names what you have open and keeps
it: **Save this window**, or **Save all N windows** of this profile when it has
more than one. **Sessions…** (beside it) lists your sessions by name with how many windows and
tabs each has and when it was saved, and shows the tabs of the one you pick.
The tab menu (right-click a tab → **More**) has **Save window as session…** and
**Sessions…**; the command palette finds both.

- **Open** opens the session in new windows, one per saved window. Sessions
  closes, and the windows it opened come in front of the one you were in.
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
`<profile>/named_sessions.json`; incognito and the private profile keep none.

## Sync between computers

**Tools → Import and sync → Sync…** keeps your computers in step through a
folder you choose that reaches all of them: one kept in step by Syncthing,
Nextcloud or Dropbox, or a USB stick. Nothing goes to a Steed server, and
nothing syncs until you choose a folder. Profiles sync with the profile of the
same name on each computer (Global with Global); incognito and the private
profile never sync. Steed
syncs when it starts, every five minutes, soon after bookmarks or passwords
change, and with **Sync now**.

**What syncs** is yours to tick, each on its own: **Bookmarks**, **Saved tab
groups**, the **Reading list** (with its offline articles), **Search
keywords** and **Extensions from the Chrome Web Store** (ticked from the
start, as they synced before there was a choice), and **Settings**, **Style**,
**Open tabs** and **History**, which wait for your tick. An unticked kind neither leaves this
computer nor arrives here; ticking it again later merges as a first sync does
(below).

**Settings** sync one by one: each setting Settings changes by name. Those that
belong to one computer stay on it: where downloads go, files on this computer
(your own cookie-banner and link rules), Memory & performance, dictation and
the system voice for Read aloud, and the service that indexes pages. A value
this Steed would not accept (from a newer version, say) is left as it is here.
**Style** syncs each profile's colours, fonts, CSS and theme, part by part, so
an accent changed on one computer and CSS on another both stay. The layout
(toolbar, sidebar width, density) stays with each computer's screen.

**Open tabs**: each computer that ticks it writes the web pages its windows
have open (addresses and titles; never incognito, Steed's own pages or files
on that computer) at each sync, and **Bookmarks and history → Tabs from other
devices** lists the other computers' tabs, each computer under its name with
the time of its list ("laptop · as of 14:30"), to open here; one with more
than 25 tabs offers **Open all in a new window**. These are not merged: each
computer only says what it has open, and its list stays until its next sync.
Like bookmarks, the addresses lie readable in the sync folder, so tick it only
for a folder you trust. Unticked, this computer's tabs leave the folder at the
next sync and the list stays empty. **History** syncs sealed, as passwords
do (below).

Each computer writes only its own file, `steed-sync/device-<id>.json`, and
reads the others'. Every item carries the time it last changed, and deletions
leave a dated marker, so the newest change to each item wins and deletions
reach every computer. On a computer's first sync, items another computer
already has count as older, so an old copy never undoes newer changes. Deletion
markers are kept for 90 days; a computer away longer than that can bring a
deleted item back.

**Nothing goes silently.** A deletion never beats a change it didn't see, as in
Chrome's and Firefox's sync: a bookmark (or any item) changed on one computer
while another deleted it is kept, and an item this computer has when it first
syncs is kept even if another computer deleted it earlier (it returns there
too). Two computers changing the same item between syncs keep the later
change. Each of these is a **conflict**, and Sync… lists it under the status in
a line ("“Trip” was deleted on laptop but changed here: kept."; for passwords
only "A login…", never the site). Items another computer deleted, which go
here too, are listed as well ("“Recipes” was deleted on laptop, so it went
here too"), and a removed bookmark has **Put back**, which brings it back on
every computer. The list keeps the last 50 until you **Clear list**; with the
time of the last sync and the computers it reached ("Last synced today 14:30
with laptop"), it is kept in `sync_state.json` beside `config.json`, so it
is still there after a restart.

**Passwords** sync once you set a **sync passphrase** (the same on every
computer; the first sets it and later ones are checked against it). Each
profile's logins, passkeys, addresses and cards are sealed in the folder with a
key stretched from it (Argon2id, then XSalsa20-Poly1305, as the vault uses), so
the folder holds no readable password or site; the key is kept in the system
keyring, or for the session without one. A profile's passwords sync while its
vault is unlocked. Logins match by site and username. **Stop syncing
passwords** forgets the key on this computer.

**History** syncs once you tick it and give the sync passphrase: it is sealed
with the same key as passwords (Argon2id, then XSalsa20-Poly1305), so the
folder (and Dropbox or Nextcloud behind it) holds no readable address or
title. **Seal history only** under the passphrase uses it for history and
leaves passwords as they are; until there is one, Sync… says history waits
for it. Each profile sends the pages it visited in **the last 30 days** (the
choice beside it: the last week, 30 or 90 days, or the last year; any number
of days from 1 to 365 as `sync_history_days` in steed:config), at most
5,000 a profile, each with the time of its last visit and its title then:
each computer's file is read whole, so it stays small. Pages merge by
address and by when things happened, so there are no conflicts to list: the
latest visit on any computer counts (with its title), a page deleted on one
computer after its last visit goes from the others too (clearing history
deletes each page it sent), and a page visited somewhere after it was
deleted elsewhere stays, and comes back. A deletion counts from when you
made it, even when this computer syncs later (its folder out of reach, or
Steed closed meanwhile): while history syncs, each page you delete is noted
with that time in `sync_history_deleted.json` beside `config.json` until
the next sync carries it, sealed, to the others (with the folder in reach,
a sync starts a few seconds after you delete). The note never holds the
address or title: only a keyed hash of the address (HMAC-SHA256 with a
random salt of that file's own, so another computer's hash of the same page
differs), which sync matches against the pages it sent before. The file goes
once empty, and nothing is noted (and any note goes) while history doesn't
sync or no folder is set. A page that only grows too old to
send is never deleted elsewhere. What pages said (the text kept for Find a
page I saw, and the agents' search over pages you read) stays on each
computer. Unticking History stops sending it; with passwords not syncing
either, the key is forgotten on this computer.
