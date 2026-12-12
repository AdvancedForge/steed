# Signing in to sites

Staying signed in, signing in with another site's account ("Sign in with
Google/GitHub/Microsoft/Apple"), passkeys and security keys: what works in
Steed and what doesn't. [Documentation index](README.md).

Checked with made-up accounts on local sites only (`tests/passwords/test_sign_in.py`:
`rp.localhost` is the site you sign in to, `idp.localhost` the account
provider, two sites to the engine), on Qt WebEngine 6.11.2 (Chromium 140).
Real Google, GitHub, Microsoft and Apple accounts haven't been tried.

## Staying signed in after a restart

A site's "remember me" cookie, its localStorage and its IndexedDB data are
kept in each profile's folder and are there after Steed quits and starts
again, in every stored profile (the test signs in to the same site in two
profiles, each with its own account, and restarts Steed between).

Session cookies (the ones without an end date) are kept too while **Restore
tabs on startup** is on, as Chrome keeps them with "Continue where you left
off": the restored tabs would otherwise be signed out. With it off they end
when Steed quits, and only the remember-me cookie signs you back in (as in
Chrome's other startup choices). Turning the setting on or off takes effect
at the next start.

Incognito keeps nothing: an incognito window doesn't see the sign-ins of your
profiles nor of other incognito windows, and forgets its own when it (and the
windows opened from it) close. The private profile (Settings → Privacy →
Incognito windows) keeps its sign-ins across its windows, in memory only,
until Steed quits or you choose Forget private profile; it never sees your
profiles' sign-ins either. See [using-steed.md](using-steed.md#incognito-and-the-private-profile).

## Signing in with another site's account

- **Pop-ups** work: `window.open` gives the provider's page a
  `window.opener` and its window name, its `postMessage` reaches the page
  that opened it, and when it closes itself (`window.close()`) its tab closes,
  as Chrome closes the pop-up window. Pop-ups open as tabs beside the page that
  opened them; Steed lets pages open them unless you blocked pop-ups for the
  site (site menu), and then still on a click, as Chrome does.
- **Redirects** (the site sends you to the provider and the provider back)
  work as on any other site. Tracking-parameter removal never touches what
  sign-ins carry (`code`, `state`, `scope`…); the ClearURLs rules only drop
  Facebook's `ref=login`.
- **The ad blocker** (EasyList and EasyPrivacy, with or without the
  annoyances list, as of December 2026) blocks none of the sign-in addresses
  checked: Google's Identity Services and OAuth pages, Firebase Auth, Sign in
  with Apple, MSAL and Microsoft's sign-in, GitHub, Facebook Login, Auth0,
  X and LinkedIn's OAuth pages, reCAPTCHA, hCaptcha and Turnstile. It blocks
  LinkedIn's old `platform.linkedin.com/in.js`, which isn't needed to sign in.
- **The provider's frame inside the site's page** (a silent sign-in check,
  Google's one-tap prompt without FedCM, comment widgets) needs the provider's
  cookies there. With **Block third-party cookies** on (a new install's
  choice) the frame has none, and no localStorage (reading it throws
  `SecurityError`), as in Chrome with that setting. The site menu's **Allow
  third-party cookies** gives them back on that site.
- **The Storage Access API** (`document.requestStorageAccess()`, how such a
  frame asks for its cookies): Qt WebEngine has no permission for it and
  refused every request. Steed answers it: a frame that already has its
  cookies (third-party cookies allowed) hears yes, as in Chrome. A frame
  without them is refused; when it asks after you click in it, Steed shows a
  note, "accounts.idp.example asks to use its cookies here", and clicking it
  lets that provider use its cookies on that site for 30 days, and no other
  provider or site (Chrome's way: the pair embedded site × page site, each
  its registrable domain by the public-suffix list built into Qt, so it
  works offline: idp.example's other hosts, on any page of the site, but
  not another site under github.io or co.uk), then loads the page again.
  After 30 days the grant ends, as Chrome's does, and the provider asks
  again. The site menu's **Frames allowed their cookies** lists each one by
  its name with the day it ends, to take it back, and **Reset settings for
  this site** forgets them; Website permissions says until when too;
  **Allow third-party cookies** in the same menu still lets every frame on
  the site keep its cookies. Unlike Chrome's grant, the provider's frames
  have their cookies from the start, without asking again in each page.
  Kept in the profile's `site_settings.json` (`storage_access`: each site
  with when its grant ends; one kept before grants ended ends 30 days after
  that file last changed). A frame asking on its own, without a click (an
  ad, say), just hears no.
- **FedCM** (`navigator.credentials.get({identity})`, which Google's one-tap
  prompts use in Chrome): Qt WebEngine 6.11 has the API but no account
  chooser, so a request fetched the provider's accounts and then failed
  ("NetworkError: Error retrieving a token") as if you had no account. Steed
  turns it off (`--disable-features=FedCm`): sites see no FedCM, as in
  Firefox, and offer their own sign-in (a pop-up or a page). To try it anyway,
  start Steed with `QTWEBENGINE_CHROMIUM_FLAGS="--enable-features=FedCm"`.

## Passkeys and security keys

What Qt WebEngine 6.11 does on Linux by itself:

- **No passkeys of its own**: no platform authenticator
  (`isUserVerifyingPlatformAuthenticatorAvailable()` is false), nothing kept
  in a desktop keyring, and no passkeys from a phone (QR code, which needs
  Bluetooth and Google's relay) or a password manager app.
- **USB security keys** go through the engine (Chromium's FIDO code reading
  `/dev/hidraw`), with Steed's prompts for choosing an account, the PIN and
  touching the key. Checked with Chromium's virtual authenticator (DevTools'
  WebAuthn domain): creating and using a credential works; not yet with a
  real key. NFC and Bluetooth keys aren't reached on Linux.
- **While no key is plugged in it shows nothing** and waits, past the site's
  time limit too (still waiting after 100 seconds of a 3-second limit).
- `PublicKeyCredential.getClientCapabilities()` never answers, and once a
  page has asked, the page's later requests fail at once with
  "NotSupportedError: The user agent does not support public key
  credentials".
- `isConditionalMediationAvailable()` says true.

What Steed adds (`browser/passwords/passkeys.py`, a script in each page's top frame):

- Passkeys kept in Steed's password vault (Passwords → **Keep passkeys in
  Steed**, on by default), offered to sites as a platform authenticator; see
  [Passkeys](using-steed.md#passkeys).
- `getClientCapabilities()` answered at once with what Steed offers: its own
  passkeys and passkey suggestions on sign-in pages (`conditionalGet`); no
  phone (`hybridTransport`), no passkeys made quietly
  (`conditionalCreate`), none of the `signal…` calls.
- A request handed to the engine (**Use a security key**, or passkeys in
  Steed turned off) shows a bar, "Waiting for your security key for
  example.com: plug it in and touch it", with **Cancel**; the site's time
  limit ends the wait, as in Chrome, and the site hears "NotAllowedError" for
  both. The engine's own steps (PIN, touch) take over when it finds a key.

Not possible in Steed: passkeys from a phone or another device, passkeys
in frames of other sites (those requests go to the engine), and passkeys in
the desktop's own store. These need engine work in Qt WebEngine.
