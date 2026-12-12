# Containers

Tabs of one profile that keep their own sign-ins, like Firefox's
Multi-Account Containers. A tab in the **Work** container and one in
**Personal** can be signed in to two accounts on one site side by side, in
one window. Containers share the profile's bookmarks, history, settings,
passwords, site settings and website permissions; what each keeps apart is
its cookies, its site storage (local storage, IndexedDB, service workers) and
its cache.

Containers are a profile's: each profile has its own list, and incognito
windows and the private profile have none (they keep nothing past Steed
anyway, and stay apart from every container). For sign-ins that should not share bookmarks and history either,
use another profile.

## Using them

- **A new tab in a container**: **Tabs → Containers** lists them (click
  one), or press **`Ctrl+.`** (Firefox's containers add-on uses the same
  key) for **New tab in container…**: a menu at the tab strip, each
  container with a dot of its colour (as in every container menu); type a
  container's first letter and Enter, or click it. The command palette finds
  them too (`Tabs › Containers › Work`), and **Keyboard shortcuts…** can give
  any of them a key of your own.
- **The tab menu**: right-click a tab, **Containers ▸ New tab in container**
  for a new tab beside it, or **Reopen in container** to open its page in
  another container (or in none) in its place, as Firefox's *Reopen in
  Container* does.
- **A link**: right-click it, **Open link in container ▸**. It opens beside
  the page, which stays in front, as **Open link in new tab** does.
- Links, pop-ups and sign-in windows a container's page opens stay in its
  container, as in Firefox; so do **Duplicate**, **Duplicate with history**,
  a reopened closed tab, a tab moved to another window, a saved group and a
  workspace's tabs.
- **What shows**: a tab in a container wears its colour along its foot (side
  tabs: along their edge), its hover card says "In the Work container", and
  screen readers hear it. While it is in front, the address bar names the
  container after the address, with a dot of its colour; click the name to
  reopen the tab elsewhere, to always open its site there, or to manage
  containers. The lower-memory (native) tab strip shows the container's
  colour as the tab's text colour, and its name in the tooltip.

## Making and managing them

A profile starts with Firefox's four, **Personal** (blue), **Work**
(orange), **Banking** (green) and **Shopping** (pink); none of them costs
anything until a tab uses it. **Tabs → Containers → New container…** asks
for a name and a colour: Firefox's nine (blue, turquoise, green, yellow,
orange, red, pink, purple, grey) or **your own colour** as `#rrggbb` (typing
one chooses it; picking from the list after that wins). The new
container opens a tab at once. **Manage containers…** lists them, to
**rename or recolour**, **forget its sites** (its *always open* rules) or
**delete** one. Deleting asks first, closes its open tabs (a window left
with none keeps a New Tab), and moves its cookies and site data aside, as a
deleted profile's are (to `~/.custom_browser/deleted_profiles/`); you are
signed out of the sites you used in it. What the engine still writes there a
moment later on its own threads (its cache's index) is moved aside too, over
the next few seconds.

## Always open a site in a container

The site menu (the icon at the start of the address) has **Always open in
container ▸**, beside **Always open in profile**: choose one, or **No rule**.
The container name in the address bar has **Always open example.com in
Work** for the tab in front. A rule for a site covers its subdomains (one for
`example.com` covers `mail.example.com`). Opening the site from another
container or from none (a typed address, a link, a bookmark) opens it in a
tab of its container beside, as Firefox does; a tab that showed nothing yet
(New Tab, a blank tab) closes, and the status bar says where the site went.
Redirects, form posts, Back and Reload stay where they are. Rules are the
profile's, in its `containers.json`.

## Sessions

A tab's container is saved with the session (`"container"` in each tab of
`tabs.json`, by the container's id), so it comes back after a restart or a
crash, in every window the session restores. Session history, reopened
windows, saved groups and workspaces keep it the same way; anything else that
saves tabs in the session's format (a tab's `TabState`) carries it too. A
tab whose container was deleted since comes back in none.

## What works in a container

| | In a container | Why |
|---|---|---|
| Bookmarks, history, settings, Style | The profile's | Containers sort sign-ins, not your things |
| Passwords and passkeys | The profile's vault: offered and saved as in the profile's own tabs | One vault per profile, as before |
| Site settings (zoom, JavaScript, pop-ups, third-party cookies) | The profile's | A site's settings are yours, not an account's |
| Website permissions (camera, location, notifications…) | The profile's | As Firefox keeps them across containers |
| Ad blocker, cookie-banner answers, fingerprint guard, secure DNS | On, as everywhere | Steed-wide settings |
| User scripts and styles | The profile's, in its containers' tabs too | Your customizations of a site |
| Downloads | In the profile's list | |
| Extensions | **Not in containers**, unless you choose **Run extensions in container tabs too**: then each container in use runs its own copy (see below) | Firefox runs one copy across its containers; Qt WebEngine keeps an extension, its background and its data per engine profile, and each container is one |
| Global cookie sharing | Not in containers | The point of a container is its own sign-ins |
| Agents | Agents act with the profile's own sign-ins, never a container's: a tab in a container is not offered for **Give tab control** (Steed says how to reopen it outside the container), and agents' own pages open in the profile's own storage. Asking your agent about the page in front still reads it, as you asked. | Containers often hold banking or a second account; handing one over should be a choice you make by reopening the tab |
| Clear browsing data, clear on exit | Clears the containers that keep anything too: their cache, and cookies and site data (of the sites visited in the time range; all of them for all time). On exit, their cookies and cache (their other site data waits for the next clear: no hidden pages run while Steed closes) | Clearing a profile should leave nothing signed in behind |
| Clear data for this site | Clears the site in the profile's own tabs and in every container that keeps anything (its cookies, wherever they were set from, and its stored data); the question says "in your containers too" when there are any | As Firefox clears a site in every container: signing out of a site signs you out of it everywhere |
| Forget site when tabs close | Each container on its own: when the site's last tab in a container closes, its cookies (wherever they were set from) and data in that container are cleared, while its tabs elsewhere keep theirs. A closing window clears the cookies the site set while Steed was open at once; the rest waits for its next tab there to close | As the profile's own tabs do; a container is a sign-in of its own |

## Extensions in containers

Off by default. **Manage containers…** has **Run extensions in container
tabs too** (`container_extensions` in steed:config). With it on, each
container in use gets its own copy of every extension switched on in its
profile, and of every one the profile brings in from your other profiles
([Extensions](using-steed.md#extensions)), loaded from the installed copy
(nothing is copied to the container's folder):

- **Its own settings and sign-ins**, kept in the container. A password
  manager is signed in to separately: its toolbar button, from a tab in that
  container, opens that container's copy.
- **Its own background in memory** for each container in use, as each
  profile's copy has.
- **What works**: content scripts, the extension's background,
  `chrome.storage` and the engine's own APIs (alarms, declarativeNetRequest's
  lists, i18n, runtime, tabs, webRequest). Steed's stand-ins that go through
  the profile's hidden bridge pages (page menus, badges, scripting, offscreen
  documents, notifications, bookmarks, history, opening tabs, rules an
  extension adds as you use it) answer the profile's own copy only.
- The setting, and an extension switched on, off, added, updated or removed
  in the profile, reach containers in use at once; a tab already open runs a
  newly loaded copy's scripts when it loads again. A container's first tab
  waits for its copies to load (3 seconds at most) before it loads its page,
  showing the address meanwhile, so their content scripts run there too; a
  container with no extensions to load doesn't wait, nor does a page of
  Steed's own (no extension reaches those).

The crash risk: Qt WebEngine 6.11 crashes when an engine profile goes while
an extension's background is still starting (the Bitwarden crash of November
2026, reproduced then with Bitwarden's package; a small test extension
doesn't trigger it). Steed watches a container's copies until their
backgrounds are active, as it does the profile's own: closing Steed waits for
them ("Finishing setting up…", close again to quit now), and a container
isn't let go of (deleted, or its profile deleted or renamed) while one is
still starting. A copy is let go of before the profile's extension is
removed or installed again, since its files go.

## Memory

Each container is an engine profile of its own (`<profile>/containers/<id>/`
holds its storage and cache). It is made the first time a tab uses it,
including a restored tab that has not loaded yet, and kept until Steed quits
or you delete the container. Measured with Qt WebEngine 6.11 offscreen and a
small local page (proportional set size of Steed and its helper processes):

| | Added |
|---|---|
| An engine profile with no page (five of them) | nothing measurable (−1 MB, within noise) |
| A second tab of a site in the same profile | 15–17 MB |
| A container's first tab of that site | 18–26 MB |

So a container costs about what any new tab costs, almost all of it the tab's
own page process, which goes when the tab closes; containers nobody uses cost
nothing.

## Where it is kept

- `<profile>/containers.json`: the list (`id`, `name`, `color`: one of
  Firefox's colour names or `#rrggbb`) and `sites` (`{"example.com": id}`).
  Before you change anything, a profile has no file and shows the four
  defaults.
- `<profile>/containers/<id>/storage` and `cache`: each container's cookies,
  site storage and cache.
- Code: `browser/profiles/containers.py` (the list and the engine profiles, on the
  profile registry), `browser/extensions/container_extensions.py` (extensions in
  containers), `browser/profiles/container_tabs.py` (marks, menus, the site rule,
  clearing), `browser/profiles/containers_dialog.py` (the boxes).
