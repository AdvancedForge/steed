"""Vaults per profile and the page scripts that capture and fill logins.

All page code runs in Qt's ApplicationWorld, isolated from page scripts. The
site a login belongs to always comes from the engine (the frame's URL), never
from anything a page reports.
"""

import json
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import QMimeData, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication

from browser import webengine
from browser.incognito import is_private
from browser.passwords.password_vault import (
    KeyStore,
    PasswordVault,
    VaultError,
    origin_of,
)

WORLD = webengine.STEED_WORLD
# Unused vaults are locked (and their logins dropped from memory) after this.
IDLE_LOCK_SECONDS = 30 * 60
# Copied passwords and codes are cleared from the clipboard after this.
CLIPBOARD_SECONDS = 30


def copy_secret(text):
    """Copy a password or code, hidden from clipboard managers, then clear it."""
    data = QMimeData()
    data.setText(text)
    # KDE Klipper and similar managers skip entries carrying this hint.
    data.setData("x-kde-passwordManagerHint", b"secret")
    clipboard = QGuiApplication.clipboard()
    clipboard.setMimeData(data)

    def clear():
        if clipboard.text() == text:
            clipboard.clear()

    QTimer.singleShot(CLIPBOARD_SECONDS * 1000, clear)


# Remembers the login a form is about to submit; values stay in the isolated
# world until Steed collects them.
CAPTURE_SCRIPT = """
(() => {
    if (window.__steedLoginWatch) return;
    window.__steedLoginWatch = true;
    // Inputs in the page and inside web components' (open) shadow roots,
    // where some sign-in forms live; bounded on very large pages.
    const deepInputs = root => {
        const found = [], pending = [root];
        let seen = 0;
        while (pending.length && seen < 20000) {
            const node = pending.shift();
            node.querySelectorAll('input').forEach(el => found.push(el));
            for (const el of node.querySelectorAll('*')) {
                if (++seen >= 20000) break;
                if (el.shadowRoot) pending.push(el.shadowRoot);
            }
        }
        return found;
    };
    // The element really acted on, inside a shadow root if there is one.
    const actual = e => (e.composedPath && e.composedPath()[0]) || e.target;
    const visible = el => el instanceof HTMLInputElement && !el.disabled &&
        el.getClientRects().length > 0;
    const record = root => {
        const scope = root && root.querySelectorAll ? root : document;
        const inputs = deepInputs(scope).filter(visible);
        const passwords = inputs.filter(el => el.type === 'password' && el.value);
        if (!passwords.length) return;
        const fresh = passwords.filter(el => (el.autocomplete || '').includes('new-password'));
        const field = fresh[0] ||
            passwords.find(el => (el.autocomplete || '').includes('current-password')) ||
            passwords[passwords.length - 1];
        const text = inputs.filter(el => ['text', 'email', 'tel', ''].includes(el.type) && el.value);
        const user = text.find(el => (el.autocomplete || '').includes('username')) ||
            text.find(el => el.type === 'email') ||
            text.find(el => /user|mail|login|name|account/i.test(el.name + ' ' + el.id)) ||
            text[0];
        window.__steedLoginCapture = {
            username: user ? user.value.slice(0, 4096) : '',
            password: field.value.slice(0, 4096),
            fresh: fresh.length > 0,
        };
    };
    // Only the user's own actions count: pages can fire synthetic events.
    // A submit event is trusted even when a script clicked the button, so it
    // also needs the user's own recent input.
    document.addEventListener('submit', e => {
        if (e.isTrusted && navigator.userActivation && navigator.userActivation.isActive)
            record(actual(e));
    }, true);
    document.addEventListener('click', e => {
        if (!e.isTrusted) return;
        const target = actual(e);
        const button = target.closest &&
            target.closest('button, input[type=submit], input[type=button], [role=button]');
        if (button) record(button.form || document);
    }, true);
    document.addEventListener('keydown', e => {
        const target = actual(e);
        if (e.isTrusted && e.key === 'Enter' && target instanceof HTMLInputElement)
            record(target.form || document);
    }, true);
})();
"""


def _script(body, **arguments):
    """A script with its arguments as one JSON object, run only on expected.

    Arguments are never spliced into code, and the isolated world's own
    location (not page-controlled) must still be the site the engine reported
    when Steed chose what to fill.
    """
    return (
        "(() => { const ARGS = "
        + json.dumps(arguments)
        + "; if (location.origin !== ARGS.expected) return null;"
        + body
        + "})()"
    )


def take_script(expected, force):
    """Hand over a captured login once its form is gone (or on navigation)."""
    return _script(
        """
    // Inputs in the page and inside web components' (open) shadow roots,
    // where some sign-in forms live; bounded on very large pages.
    const deepInputs = root => {
        const found = [], pending = [root];
        let seen = 0;
        while (pending.length && seen < 20000) {
            const node = pending.shift();
            node.querySelectorAll('input').forEach(el => found.push(el));
            for (const el of node.querySelectorAll('*')) {
                if (++seen >= 20000) break;
                if (el.shadowRoot) pending.push(el.shadowRoot);
            }
        }
        return found;
    };
    // The element really acted on, inside a shadow root if there is one.
    const actual = e => (e.composedPath && e.composedPath()[0]) || e.target;
    const capture = window.__steedLoginCapture;
    if (!capture) return null;
    const present = deepInputs(document).filter(el => el.type === 'password')
        .some(el => el.value === capture.password && el.getClientRects().length > 0);
    if (present && !ARGS.force) return {pending: true};
    window.__steedLoginCapture = null;
    return {username: capture.username, password: capture.password, fresh: capture.fresh};
""",
        expected=expected,
        force=bool(force),
    )


_FIELDS = """
    // Genuinely visible: not transparent, tiny or placed off the page.
    const visible = el => {
        if (!(el instanceof HTMLInputElement) || el.disabled || el.readOnly) return false;
        const box = el.getBoundingClientRect(), style = getComputedStyle(el);
        return box.width >= 8 && box.height >= 8 && style.visibility !== 'hidden' &&
            Number(style.opacity) > 0.1 && box.right > 0 && box.bottom > 0 &&
            box.left < document.documentElement.scrollWidth &&
            box.top < document.documentElement.scrollHeight;
    };
    // Inputs in the page and inside web components' (open) shadow roots,
    // where some sign-in forms live; bounded on very large pages.
    const deepInputs = root => {
        const found = [], pending = [root];
        let seen = 0;
        while (pending.length && seen < 20000) {
            const node = pending.shift();
            node.querySelectorAll('input').forEach(el => found.push(el));
            for (const el of node.querySelectorAll('*')) {
                if (++seen >= 20000) break;
                if (el.shadowRoot) pending.push(el.shadowRoot);
            }
        }
        return found;
    };
    // The element really acted on, inside a shadow root if there is one.
    const actual = e => (e.composedPath && e.composedPath()[0]) || e.target;
    const inputs = deepInputs(document).filter(visible);
    const set = (el, value) => {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        el.focus();
        setter.call(el, value);
        el.dispatchEvent(new Event('input', {bubbles: true}));
        el.dispatchEvent(new Event('change', {bubbles: true}));
    };
    // Where a form really sends, read with the browser's own getters (a
    // field named "action" or "target" cannot stand in for them) and with
    // the submit button's formaction/formtarget, as requestSubmit uses them.
    const formGet = (form, name) =>
        Object.getOwnPropertyDescriptor(HTMLFormElement.prototype, name).get.call(form);
    const destination = (form, button) => {
        const own = (attr, prop, fallback) =>
            button && button.hasAttribute(attr) ? button[prop] : fallback;
        const action = own('formaction', 'formAction', formGet(form, 'action')) || location.href;
        const target = own('formtarget', 'formTarget',
            formGet(form, 'target') || document.querySelector('base[target]')?.target || '');
        return {url: new URL(action, location.href), target};
    };
    const staysHere = (form, button) => {
        const where = destination(form, button);
        return where.url.origin === location.origin && ['', '_self'].includes(where.target);
    };
    // A form that would send its fields to another site, or another window,
    // is never filled.
    const sameSite = el => !el.form || staysHere(el.form);
    // Payment card fields: never Steed's (or an agent's) to fill or send.
    const CARD = /(card.?(number|num|no)|cc.?(num|number)|\\bcvv|\\bcvc|\\bcsc\\b|security.?code|expir)/i;
    const card = el => (el.getAttribute('autocomplete') || '').toLowerCase().split(/\\s+/)
        .some(t => t.startsWith('cc-')) || CARD.test([el.name, el.id, el.placeholder,
            el.getAttribute('aria-label')].join(' '));
    // Steed signs in only on a form that looks like signing in: no card or
    // new-password fields, at most one password and a few fields in all.
    // A change-email, delete-account or checkout form asks for more.
    const signinLike = field => {
        const scope = field.form ? [...formGet(field.form, 'elements')] :
            deepInputs(field.getRootNode());
        const shown = scope.filter(el => !el.disabled && el.type !== 'hidden' &&
            ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) &&
            !['submit', 'button', 'reset', 'image', 'checkbox', 'radio'].includes(el.type) &&
            el.getClientRects().length);
        // What the form says it does: never deleting, changing or paying.
        const holder = field.form || field.closest('section, main, [role=dialog], div') ||
            document.body;
        const headings = [...document.querySelectorAll('h1, h2, h3, legend, [role=heading]')]
            .slice(0, 20).map(el => el.innerText || '').join(' ');
        const words = [holder.innerText || '', headings, document.title,
            decodeURIComponent(location.pathname)].join(' ').slice(0, 4000);
        if (/\\b(delete|remove|deactivate|close (your |my |this )?account|change (your |my )?(e-?mail|password|phone|number|address|username)|transfer|pay|payment|purchase|buy|place (your )?order|checkout|unsubscribe)\\b/i
                .test(words)) return false;
        return !shown.some(card) &&
            !shown.some(el => (el.autocomplete || '').includes('new-password')) &&
            shown.filter(el => el.type === 'password').length <= 1 &&
            !shown.some(el => el.tagName !== 'INPUT') && shown.length <= 3;
    };
"""


def fill_script(expected, username, password, *, only_empty=True):
    """Fill a sign-in form; returns whether anything was filled."""
    return _script(
        _FIELDS
        + """
    const passwords = inputs.filter(el => el.type === 'password' && sameSite(el) &&
        !(el.autocomplete || '').includes('new-password'));
    const password = passwords.find(el => (el.autocomplete || '').includes('current-password')) ||
        passwords[0];
    const scope = password && password.form ? inputs.filter(el => el.form === password.form) : inputs;
    const code = el => (el.autocomplete || '').includes('one-time-code') ||
        /otp|totp|2fa|mfa|one.?time|verification|auth.?code/i.test(
            el.name + ' ' + el.id + ' ' + (el.placeholder || ''));
    const text = scope.filter(el => ['text', 'email', 'tel', ''].includes(el.type) &&
        !code(el) && sameSite(el));
    const explicit = text.find(el => (el.autocomplete || '').includes('username')) ||
        text.find(el => el.type === 'email');
    // Without a password field (a username-first step) only a field marked as
    // the username or email is filled.
    const user = explicit || (password ? (
        text.find(el => /user|mail|login|name|account/i.test(el.name + ' ' + el.id)) ||
        (text.length === 1 ? text[0] : null)) : null);
    let filled = false;
    if (user && ARGS.username && (!ARGS.onlyEmpty || !user.value)) { set(user, ARGS.username); filled = true; }
    if (password && (!ARGS.onlyEmpty || !password.value)) { set(password, ARGS.password); filled = true; }
    return {filled, hasPassword: !!password, hasUser: !!user};
""",
        expected=expected,
        username=username,
        password=password,
        onlyEmpty=bool(only_empty),
    )


def code_script(expected, code):
    """Fill a one-time-code field that is still empty."""
    return _script(
        _FIELDS
        + """
    const field = inputs.find(el => (el.autocomplete || '').includes('one-time-code')) ||
        inputs.find(el => ['text', 'tel', 'number', ''].includes(el.type) &&
            /otp|totp|2fa|mfa|one.?time|verification|auth.?code/i.test(
                el.name + ' ' + el.id + ' ' + (el.placeholder || '') + ' ' +
                (el.getAttribute('aria-label') || '')));
    if (!field || field.value || card(field) || !sameSite(field)) return {filled: false};
    set(field, ARGS.code);
    return {filled: true};
""",
        expected=expected,
        code=code,
    )


_STEP = """
    // Fields that are really there, wherever the page is scrolled: an agent's
    // page is small and in the background, and focusing a field scrolls it.
    const present = el => {
        if (!(el instanceof HTMLInputElement) || el.disabled || el.readOnly ||
            el.type === 'hidden') return false;
        const box = el.getBoundingClientRect(), style = getComputedStyle(el);
        return box.width >= 8 && box.height >= 8 && style.visibility !== 'hidden' &&
            Number(style.opacity) > 0.1;
    };
    const fields = deepInputs(document).filter(present);
    const code = el => (el.autocomplete || '').includes('one-time-code') ||
        /otp|totp|2fa|mfa|one.?time|verification|auth.?code/i.test(
            el.name + ' ' + el.id + ' ' + (el.placeholder || '') + ' ' +
            (el.getAttribute('aria-label') || ''));
    const password = fields.find(el => el.type === 'password' && sameSite(el) &&
        !(el.autocomplete || '').includes('new-password'));
    const codeField = fields.find(el => ['text', 'tel', 'number', ''].includes(el.type) &&
        code(el) && !card(el) && sameSite(el));
    const user = fields.find(el => ['text', 'email', 'tel', ''].includes(el.type) && !code(el) &&
        sameSite(el) && ((el.autocomplete || '').includes('username') || el.type === 'email' ||
        /user|mail|login|account|identifier/i.test(el.name + ' ' + el.id)));
"""


def clear_signin_script(expected):
    """Empty the password and code fields Steed filled, after a sign-in that
    did not go through, so nothing can reveal them later."""
    return _script(
        _FIELDS
        + _STEP
        + """
    const set = (el, value) => {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        setter.call(el, value);
        el.dispatchEvent(new Event('input', {bubbles: true}));
    };
    for (const el of deepInputs(document))
        if (el.type === 'password' || el === codeField) set(el, '');
    return true;
""",
        expected=expected,
    )


def signin_step_script(expected):
    """Which sign-in step the page shows: password, code or username first."""
    return _script(
        _FIELDS
        + _STEP
        + """
    const field = password || codeField || user;
    return {password: !!password, code: !!codeField, user: !!user,
        unsafe: !!field && !signinLike(field)};
""",
        expected=expected,
    )


def signin_form_script(expected):
    """Where the sign-in step's form would go, so Steed can allow exactly
    that submission (agent pages refuse any form Steed did not expect)."""
    return _script(
        _FIELDS
        + _STEP
        + """
    const field = password || codeField || user;
    if (!field || !field.form || !sameSite(field) || !signinLike(field)) return null;
    const form = field.form;
    return {action: destination(form).url.href,
        method: (formGet(form, 'method') || 'get').toUpperCase()};
""",
        expected=expected,
    )


def submit_script(expected):
    """Submit the sign-in step just filled, as pressing its button would.
    Only a form that stays on this site, never one sending elsewhere."""
    return _script(
        _FIELDS
        + _STEP
        + """
    const field = password || codeField || user;
    if (!field || !signinLike(field)) return {submitted: false};
    const form = field.form;
    const label = el => (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
    const pressable = root => [...root.querySelectorAll('button, input[type=submit]')]
        .find(el => !el.disabled && el.type !== 'reset' && el.type !== 'button' ||
            /sign.?in|log.?in|next|continue|verify|submit/i.test(label(el)));
    if (form) {
        if (!sameSite(field)) return {submitted: false};
        const button = pressable(form);
        if (button && button.form === form && button.type === 'submit') {
            if (!staysHere(form, button)) return {submitted: false};
            form.requestSubmit(button);
        }
        else if (button) button.click();
        else form.requestSubmit();
        return {submitted: true};
    }
    const button = pressable(field.getRootNode());
    if (!button) return {submitted: false};
    button.click();
    return {submitted: true};
""",
        expected=expected,
    )


def new_password_script(expected, password):
    """Put a generated password into a sign-up or change-password form."""
    return _script(
        _FIELDS
        + """
    const passwords = inputs.filter(el => el.type === 'password' && sameSite(el));
    let targets = passwords.filter(el => (el.autocomplete || '').includes('new-password') ||
        /new|confirm|repeat|again/i.test(el.name + ' ' + el.id));
    if (!targets.length && passwords.length === 1) targets = passwords;
    for (const el of targets) set(el, ARGS.password);
    return {filled: targets.length};
""",
        expected=expected,
        password=password,
    )


# Every frame of a page, main frame first.
frames = webengine.frames


class PasswordService(QObject):
    """One vault per regular profile; incognito has none.

    The keyring's key is asked for on a background thread: with the desktop's
    keyring locked, pages go on loading while its unlock prompt waits, and
    saving or filling a login waits for the answer (when_key).
    """

    changed = pyqtSignal(str)
    # The keyring answered; sent from the thread that asked.
    _key_answered = pyqtSignal()

    def __init__(self, config, parent=None, keys=None):
        super().__init__(parent)
        self.config = config
        self.keys = keys or KeyStore()
        self.vaults = {}
        self.used = {}
        self._key_waiters = []
        self._key_answered.connect(self._key_in, Qt.ConnectionType.QueuedConnection)
        self.idle = QTimer(self)
        self.idle.setInterval(60 * 1000)
        self.idle.timeout.connect(self._lock_idle)
        self.idle.start()

    def _lock_idle(self):
        now = time.monotonic()
        for profile, vault in self.vaults.items():
            if vault.unlocked and now - self.used.get(profile, now) > IDLE_LOCK_SECONDS:
                vault.lock()

    def path(self, profile):
        if is_private(profile):
            return None  # Incognito and the private profile keep no passwords.
        if profile == "global":
            return self.config.config_dir / "global_profile" / "passwords.vault"
        return self.config.profiles_dir / profile / "passwords.vault"

    def vault(self, profile, *, unlock=True):
        """The profile's vault, unlocked if it can be without asking; or None."""
        path = self.path(profile)
        if path is None:
            return None
        vault = self.vaults.get(profile)
        if vault is None:
            vault = self.vaults[profile] = PasswordVault(path, self.keys)
        self.used[profile] = time.monotonic()
        if unlock and not vault.unlocked:
            if vault.uses_keyring() and not self._key_ready():
                self.when_key()  # Opens once the keyring answers.
                return vault
            if not vault.needs_master_password():
                try:
                    vault.unlock()
                except VaultError:
                    return vault
        return vault

    # -- the keyring's key

    def _key_ready(self):
        # Key stores that cannot wait (no fetch) answer at once.
        return getattr(self.keys, "ready", True)

    def key_pending(self):
        """True while the keyring is being asked (it may wait to be unlocked)."""
        return bool(getattr(self.keys, "fetching", False))

    def keyring_locked(self, vault):
        """The vault needs the keyring's key and the keyring has not given it."""
        if vault is None or vault.unlocked or not vault.uses_keyring():
            return False
        # Without a key a new vault takes a master password instead.
        return not self._key_ready() or not vault.needs_master_password()

    def when_key(self, callback=None, *, retry=False):
        """Ask the keyring off the Qt thread; callback() runs on the Qt thread
        once it answered (at once when it already has). retry asks again
        after an ask that found it locked."""
        if retry and hasattr(self.keys, "retry"):
            self.keys.retry()
        if self._key_ready():
            if callback is not None:
                callback()
            return
        if callback is not None:
            self._key_waiters.append(callback)
        self.keys.fetch(self._answered)

    def _answered(self, key):
        try:
            self._key_answered.emit()
        except RuntimeError:
            pass  # Steed closed while the keyring was asked.

    def _key_in(self):
        if not self._key_ready():
            return  # Asked again meanwhile; that ask answers too.
        for profile in list(self.vaults):
            vault = self.vault(profile)
            if vault is not None and vault.unlocked:
                self.changed.emit(profile)
        waiters, self._key_waiters = self._key_waiters, []
        for callback in waiters:
            callback()

    def install(self, profile):
        """Watch for submitted logins in every page and frame of a profile."""
        from browser.passwords import form_autofill

        webengine.add_profile_script(
            profile, "steed-password-capture", CAPTURE_SCRIPT, frames=True
        )
        webengine.add_profile_script(
            profile, "steed-form-capture", form_autofill.CAPTURE_SCRIPT, frames=True
        )

    def busy(self, profile):
        """Vault work is synchronous; nothing is ever left running."""
        return False

    def notify(self, profile):
        self.changed.emit(profile)

    def forget(self, profile):
        vault = self.vaults.pop(profile, None)
        if vault is not None:
            vault.lock()

    def close(self):
        for vault in self.vaults.values():
            vault.lock()
        self.vaults.clear()


def login_origin(url):
    """Logins are offered on https sites and local development servers."""
    origin = origin_of(url.toString() if hasattr(url, "toString") else url)
    if origin is None:
        return None
    host = urlsplit(origin).hostname
    if origin.startswith("http://") and host not in ("localhost", "127.0.0.1"):
        return None
    return origin


def old_pairings(config):
    """KeePassXC pairing files left by Steed versions before the vault."""
    found = []
    legacy = config.config_dir / "global_profile" / "password_manager.json"
    if legacy.is_file():
        found.append(legacy)
    if config.profiles_dir.is_dir():
        found.extend(
            path
            for path in sorted(config.profiles_dir.glob("*/password_manager.json"))
            if path.is_file()
        )
    return found
