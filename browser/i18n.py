"""Steed's words in your language.

Steed's own text is written in English where it is used and marked for
translation: tr("New tab") in Python (N_() marks text kept in a table and
translated where it is shown), data-i18n on an element of Steed's pages
(translated before the page is shown) and steedT('…') in their scripts. A
language's catalog, a gettext .po file, gives each English text its
translation: Steed's own in browser/locale/<language>.po, and yours in
<data folder>/locale/<language>.po (a new language, or your own words for
some of Steed's). Whatever a catalog doesn't translate stays in English.

The language is Settings → General → Language: your desktop's (the default)
or one you choose; it takes effect when Steed starts. Numbers and dates go
through the locale (QLocale), plurals through the catalog's Plural-Forms,
and a right-to-left language mirrors the window (Qt) and Steed's pages
(dir="rtl"). Websites' languages (Accept-Language) and the spell-check
dictionary are separate settings and never follow this one.

docs/translation.md says how to add a language or a string.
"""

import gettext
import html
import json
import logging
import re
from pathlib import Path

LOCALE_DIR = Path(__file__).resolve().parent / "locale"
TEMPLATE = LOCALE_DIR / "steed.pot"
# config.json's "language": your desktop's language, or a language code.
SETTING = "language"
SYSTEM = "system"
ENGLISH = "en"
# Made-up languages for checking Steed itself, as Chrome's en-XA and ar-XB:
# every marked text longer and accented (text that grows, as German does,
# and anything left unmarked shows plain), or right to left.
PSEUDO_LONG = "en-XA"
PSEUDO_RTL = "ar-XB"
PSEUDO = (PSEUDO_LONG, PSEUDO_RTL)
# What each language is called in the Language list, in itself.
NAMES = {
    ENGLISH: "English",
    "fr-CA": "Français (Canada)",
    "fr": "Français",
    PSEUDO_LONG: "Pseudo: longer words (for testing)",
    PSEUDO_RTL: "Pseudo: right to left (for testing)",
}
# Languages written right to left.
RIGHT_TO_LEFT = frozenset({"ar", "fa", "he", "ur", "yi", "ps", "sd", "ug", "dv"})
CODE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
# A {name} in a text, filled in where it is used (fill()).
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
CONTEXT = "\x04"  # Between a context and its text, as gettext keeps them.

log = logging.getLogger(__name__)


def N_(text):
    """Marks text for translation where it is written (a table's entry); it
    is translated with tr() where it is shown."""
    return text


def fill(text, **values):
    """text with each {name} replaced by its value; a {name} without one,
    and any other brace, stays as it is (a translation can never break it)."""
    return PLACEHOLDER.sub(
        lambda found: (
            str(values[found.group(1)]) if found.group(1) in values else found.group(0)
        ),
        text,
    )


def normalized(text):
    """Text as a catalog keys it: runs of spaces and line breaks as one
    space, none at either end (as an HTML page's text reads)."""
    return " ".join(text.split())


# ----- Catalogs -------------------------------------------------------------


def _unquote(line):
    """The string in a .po line's quotes, its escapes read."""
    body = line[line.index('"') + 1 : line.rindex('"')]
    return re.sub(
        r"\\(.)",
        lambda found: {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(
            found.group(1), found.group(1)
        ),
        body,
    )


def parse_po(text):
    """A .po file's entries and headers: ({key: translation, or [plural
    forms]}, {header: value}). key is the English text (its context and
    CONTEXT before it); fuzzy and untranslated entries are left out."""
    entries, headers = {}, {}
    entry, field, fuzzy = {}, None, False

    def finish():
        nonlocal entry, field, fuzzy
        if "msgid" in entry and not fuzzy:
            key = entry["msgid"]
            if "msgctxt" in entry:
                key = entry["msgctxt"] + CONTEXT + key
            if key == "":
                for line in entry.get("msgstr", "").splitlines():
                    name, _, value = line.partition(":")
                    if value:
                        headers[name.strip().lower()] = value.strip()
            elif "msgid_plural" in entry:
                forms = []
                while f"msgstr[{len(forms)}]" in entry:
                    forms.append(entry[f"msgstr[{len(forms)}]"])
                if forms and all(forms):
                    entries[key] = forms
            elif entry.get("msgstr"):
                entries[key] = entry["msgstr"]
        entry, field, fuzzy = {}, None, False

    def started():
        return any(name.startswith("msgstr") for name in entry)

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            finish()
            continue
        if line.startswith("#"):
            if started():
                finish()
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            continue
        if line.startswith('"') and field is not None:
            entry[field] += _unquote(line)
            continue
        found = re.match(r"(msgctxt|msgid_plural|msgid|msgstr(?:\[\d\])?)\s", line)
        if not found:
            continue
        name = found.group(1)
        if name in ("msgctxt", "msgid") and started():
            keep = fuzzy if name == "msgid" and "msgctxt" not in entry else False
            finish()
            fuzzy = keep
        field = name
        entry[field] = _unquote(line)
    finish()
    return entries, headers


def _plural_rule(headers):
    """The catalog's plural rule (n -> which form), from its Plural-Forms."""
    found = re.search(r"plural\s*=\s*([^;]+)", headers.get("plural-forms", ""))
    if found:
        try:
            return gettext.c2py(found.group(1).strip())
        except (ValueError, SyntaxError, RecursionError):
            log.warning("A catalog's Plural-Forms could not be read.")
    return lambda n: int(n != 1)


def _same_placeholders(english, translated):
    return set(PLACEHOLDER.findall(english)) == set(PLACEHOLDER.findall(translated))


class Catalog:
    """One language's translations, and how its plurals and direction go."""

    def __init__(self, language=ENGLISH, entries=None, plural=None):
        self.language = language
        self.entries = entries or {}
        self.plural = plural or (lambda n: int(n != 1))
        base = language.split("-")[0].lower()
        self.direction = (
            "rtl" if language == PSEUDO_RTL or base in RIGHT_TO_LEFT else "ltr"
        )

    def text(self, text, context=None):
        key = f"{context}{CONTEXT}{text}" if context else text
        found = self.entries.get(key)
        if isinstance(found, str):
            return found
        return _pseudo(self.language, text)

    def plural_text(self, singular, plural, n, context=None):
        key = f"{context}{CONTEXT}{singular}" if context else singular
        found = self.entries.get(key)
        if isinstance(found, list):
            try:
                index = int(self.plural(abs(int(n))))
            except (TypeError, ValueError, ZeroDivisionError):
                index = 0
            if 0 <= index < len(found):
                return found[index]
        return _pseudo(self.language, singular if n == 1 else plural)

    def plural_table(self):
        """The form for 0-199 (and n % 100 + 100 above that): every gettext
        plural rule reads n's last two digits and small numbers, so this is
        the rule whole, for Steed's pages (no script there may evaluate
        one)."""
        table = []
        for n in range(200):
            try:
                table.append(int(self.plural(n)))
            except (TypeError, ValueError, ZeroDivisionError):
                table.append(0)
        return table


ACCENTED = dict(
    zip(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "åƀçđéƒĝĥîĵķļɱñöþǫŕšţûṽŵẋýžÅƁÇĐÉƑĜĤÎĴĶĻṀÑÖÞǪŔŠŢÛṼŴẊÝŽ",
        strict=True,
    )
)
FILLER = "one two three four five six seven eight nine ten".split()


def _pseudo(language, text):
    """text in a made-up language: accented and a third longer between
    brackets (en-XA), or mirrored right to left (ar-XB); else as it is."""
    if language == PSEUDO_LONG and text.strip():
        parts = PLACEHOLDER.split(text)
        # Placeholders' names (odd parts) stay as written.
        accented = "".join(
            "{" + part + "}"
            if index % 2
            else "".join(ACCENTED.get(char, char) for char in part)
            for index, part in enumerate(parts)
        )
        words = max(1, len(text.split()) // 3)
        return "[" + accented + " " + " ".join(FILLER[:words]) + "]"
    if language == PSEUDO_RTL and text.strip():
        return "‮" + text + "‬"  # Right-to-left override.
    return text


def _code(language):
    """ "fr-CA" for "fr_CA" or "FR-ca", or "" for anything that isn't one."""
    if not isinstance(language, str):
        return ""
    language = language.replace("_", "-").split(".")[0].split("@")[0].strip()
    if not CODE.fullmatch(language):
        return ""
    parts = language.split("-")
    return "-".join(
        [parts[0].lower()]
        + [
            part.upper() if len(part) == 2 else part.title() if len(part) == 4 else part
            for part in parts[1:]
        ]
    )


def _files(folder):
    """{language code: .po file} in a folder."""
    if folder is None or not Path(folder).is_dir():
        return {}
    return {
        _code(path.stem): path
        for path in sorted(Path(folder).glob("*.po"))
        if _code(path.stem)
    }


def user_folder(config=None):
    """Where your own catalogs go: <data folder>/locale."""
    if config is None:
        from browser.config import Config

        config = Config()
    return Path(config.config_dir) / "locale"


def available(folder=None):
    """[(code, name)] for every language Steed can be shown in: English,
    Steed's own catalogs and yours (folder), and the made-up ones."""
    codes = {ENGLISH, *_files(LOCALE_DIR), *_files(folder)}
    return [
        (code, NAMES.get(code) or _native_name(code))
        for code in sorted(codes, key=lambda c: (c != ENGLISH, c))
    ] + [(code, NAMES[code]) for code in PSEUDO]


def _native_name(code):
    """A language's own name (QLocale), else its code."""
    try:
        from PyQt6.QtCore import QLocale

        locale = QLocale(code.replace("-", "_"))
        name = locale.nativeLanguageName()
        if name and locale.language() != QLocale.Language.C:
            territory = locale.nativeTerritoryName() if "-" in code else ""
            name = name[:1].upper() + name[1:]
            return f"{name} ({territory})" if territory else name
    except (ImportError, AttributeError):
        pass
    return code


def best(wanted, codes):
    """The language of codes (have catalogs) closest to wanted: itself, its
    base language, or another region of it (French from Canada for French
    from France rather than English); "" for none."""
    wanted = _code(wanted)
    if not wanted:
        return ""
    if wanted in codes:
        return wanted
    base = wanted.split("-")[0]
    if base in codes:
        return base
    regional = sorted(code for code in codes if code.split("-")[0] == base)
    return regional[0] if regional else ""


def choose(setting=SYSTEM, folder=None, desktop=None):
    """The language to show Steed in for a setting: your desktop's
    languages in order (desktop: their codes, else QLocale's), the first
    Steed has (else English); or the one chosen, if Steed has it."""
    codes = {code for code, _ in available(folder)}
    if setting in PSEUDO:
        return setting
    if isinstance(setting, str) and setting not in ("", SYSTEM):
        return best(setting, codes) or ENGLISH
    if desktop is None:
        from PyQt6.QtCore import QLocale

        desktop = QLocale.system().uiLanguages()
    for language in desktop:
        if _code(language).split("-")[0] == ENGLISH:
            return ENGLISH
        found = best(language, codes)
        if found:
            return found
    return ENGLISH


def load(language, folder=None):
    """language's catalog: its base language's entries, then its own
    (Steed's, then yours over them); a translation that drops or adds a
    {placeholder} is left out (English shows instead)."""
    entries, headers = {}, {}
    if language not in PSEUDO and language != ENGLISH:
        base = language.split("-")[0]
        steeds, yours = _files(LOCALE_DIR), _files(folder)
        # The base language's, then the region's; yours over Steed's in each.
        for code in dict.fromkeys((base, language)):
            for files in (steeds, yours):
                path = files.get(code)
                if path is None:
                    continue
                try:
                    found, said = parse_po(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeError, ValueError) as error:
                    log.warning("Couldn't read %s: %s", path, error)
                    continue
                entries.update(found)
                headers.update(said)
    kept = {}
    for key, value in entries.items():
        english = key.split(CONTEXT)[-1]
        if isinstance(value, list):
            # A plural's forms may leave out {n} ("one tab") but add none.
            allowed = set(PLACEHOLDER.findall(english)) | {"n"}
            good = all(set(PLACEHOLDER.findall(form)) <= allowed for form in value)
        else:
            good = _same_placeholders(english, value)
        if good:
            kept[key] = value
        else:
            log.warning("A translation of %r changes its {placeholders}.", english)
    return Catalog(language, kept, _plural_rule(headers))


_current = Catalog()


def current():
    """The catalog in use."""
    return _current


def use(language, folder=None):
    """Show Steed in language from now on (what is already shown stays):
    its catalog, and the locale numbers and dates follow."""
    global _current
    _current = load(language, folder)
    try:
        from PyQt6.QtCore import QLocale

        QLocale.setDefault(
            QLocale(ENGLISH if language in PSEUDO else language.replace("-", "_"))
        )
    except ImportError:
        pass
    return _current


def tr(text, context=None):
    """text in the language Steed is shown in (English when its catalog
    has no translation). context tells apart one English text meant two
    ways ("Back" in a tour and in a browser's history)."""
    return _current.text(text, context)


def trn(singular, plural, n, context=None):
    """The form for n of a text with a plural, as the language counts
    ("{n} tab" / "{n} tabs"; in French 0 and 1 are singular). Fill {n}
    with number(n)."""
    return _current.plural_text(singular, plural, n, context)


def tr_html(text, context=None):
    """tr(text) as HTML text, for a page Steed writes in Python (Welcome)."""
    return html.escape(tr(text, context), quote=False)


def tr_attr(text, context=None):
    """tr(text) for a "double-quoted" HTML attribute."""
    return tr_html(text, context).replace('"', "&quot;")


def language():
    """The language Steed is shown in ("en", "fr-CA")."""
    return _current.language


def direction():
    """ "rtl" for a language written right to left, else "ltr"."""
    return _current.direction


def number(value, decimals=None):
    """A number as the language writes it ("1 234,5" in French)."""
    from PyQt6.QtCore import QLocale

    if decimals is None and isinstance(value, int):
        return QLocale().toString(value)
    return QLocale().toString(float(value), "f", 0 if decimals is None else decimals)


def date(value, long=False):
    """A date (and time, for a datetime) as the language writes it."""
    from PyQt6.QtCore import QDate, QDateTime, QLocale

    form = QLocale.FormatType.LongFormat if long else QLocale.FormatType.ShortFormat
    if hasattr(value, "hour"):
        return QLocale().toString(QDateTime(value), form)
    return QLocale().toString(QDate(value.year, value.month, value.day), form)


def install(app, config):
    """At start: Steed in the language chosen in Settings, Qt's own
    dialogs' words too, and the window mirrored for a right-to-left one."""
    folder = user_folder(config)
    chosen = choose(config.get(SETTING, SYSTEM), folder)
    use(chosen, folder)
    from PyQt6.QtCore import QLibraryInfo, Qt, QTranslator

    if chosen not in PSEUDO and chosen != ENGLISH:
        translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        # Qt's own words (OK, Cancel, a file dialog's), not Qt WebEngine's:
        # the page menu finds its items by their English names
        # (browser_window._chrome_menu_items).
        translator = QTranslator(app)
        if translator.load("qtbase_" + chosen.replace("-", "_"), translations):
            app.installTranslator(translator)
    app.setLayoutDirection(
        Qt.LayoutDirection.RightToLeft
        if direction() == "rtl"
        else Qt.LayoutDirection.LeftToRight
    )
    return chosen


# ----- Steed's pages ----------------------------------------------------------

# A marked element with only text in it: <tag … data-i18n…>text</tag>.
MARKED = re.compile(
    r"<(?P<tag>[a-zA-Z][a-zA-Z0-9]*)(?P<attrs>\s[^<>]*?\bdata-i18n(?:=\"(?P<context>"
    r"[^\"]*)\")?(?:\s[^<>]*)?)>(?P<text>[^<]*)</(?P=tag)>"
)
# An element whose attributes are marked: data-i18n-attrs="title placeholder".
MARKED_ATTRS = re.compile(r"<[a-zA-Z][^<>]*\bdata-i18n-attrs=\"([^\"]*)\"[^<>]*>")
# A script's text to translate: steedT('…'), steedT("…") or steedT.n('…', '…', n).
SCRIPT_TEXT = re.compile(
    r"steedT(?:\.n)?\(\s*(?:'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\")"
    r"(?:\s*,\s*(?:'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"))?"
)


def marked_texts(source):
    """[(context, text)] for the texts an HTML page marks (its elements'
    and their attributes')."""
    found = []
    for match in MARKED.finditer(source):
        text = normalized(html.unescape(match.group("text")))
        if text:
            found.append((match.group("context") or None, text))
    for match in MARKED_ATTRS.finditer(source):
        for name in match.group(1).split():
            value = re.search(rf'\s{re.escape(name)}="([^"]*)"', match.group(0))
            if value and value.group(1).strip():
                found.append((None, normalized(html.unescape(value.group(1)))))
    return found


def script_texts(source):
    """[(text, plural or None)] for the texts a page's script marks."""

    def read(literal):
        return re.sub(
            r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), literal
        )

    found = []
    for match in SCRIPT_TEXT.finditer(source):
        text = read(match.group(1) or match.group(2) or "")
        plural = match.group(3) or match.group(4)
        plural = (
            read(plural)
            if plural is not None and "steedT.n" in match.group(0)
            else None
        )
        if text:
            found.append((text, plural))
    return found


def _inert(text, quote=False):
    """Translated text as HTML text: escaped, and never a {{PLACEHOLDER}}
    the page's assembly would fill in."""
    return html.escape(text, quote=quote).replace("{{", "{&#123;")


def translate_html(source):
    """An HTML page in the language Steed is shown in: each marked element's
    text and marked attribute translated (as text, never markup). Its <html>
    takes html_attributes() where the page is put together."""

    def element(match):
        raw = match.group("text")
        text = normalized(html.unescape(raw))
        if not text:
            return match.group(0)
        translated = tr(text, match.group("context") or None)
        # The space around its words stays ("… others.<span> Brave…</span>").
        lead = " " if raw[:1].isspace() else ""
        trail = " " if raw[-1:].isspace() else ""
        return (
            f"<{match.group('tag')}{match.group('attrs')}>"
            f"{lead}{_inert(translated)}{trail}</{match.group('tag')}>"
        )

    def attributes(match):
        tag = match.group(0)
        for name in match.group(1).split():
            tag = re.sub(
                rf'(\s{re.escape(name)}=")([^"]*)(")',
                lambda found: (
                    found.group(1)
                    + _inert(tr(normalized(html.unescape(found.group(2)))), quote=True)
                    + found.group(3)
                ),
                tag,
                count=1,
            )
        return tag

    if _current.language == ENGLISH:
        return source  # Written in it.
    source = MARKED.sub(element, source)
    return MARKED_ATTRS.sub(attributes, source)


def html_attributes():
    """A page's <html> attributes for the language: lang="fr-CA" dir="ltr"."""
    return f'lang="{html.escape(language())}" dir="{direction()}"'


RUNTIME = Path(__file__).resolve().parents[1] / "ui" / "web" / "i18n.js"


def page_script(source, nonce):
    """The <script> that gives a page's own script its words (steedT): the
    translations of the texts it marks, the plural rule, the language."""
    strings = {}
    for singular, plural in script_texts(source):
        if plural is None:
            translated = tr(singular)
            if translated != singular:
                strings[singular] = translated
        else:
            forms = _current.entries.get(singular)
            if isinstance(forms, list):
                strings[singular] = forms
            elif _current.language in PSEUDO:
                strings[singular] = [tr(singular), tr(plural)]
    data = {
        "lang": _current.language,
        "dir": _current.direction,
        "strings": strings,
        "plurals": _current.plural_table() if _current.language != ENGLISH else None,
    }
    try:
        runtime = RUNTIME.read_text(encoding="utf-8")
    except OSError:
        runtime = "window.steedT = text => text;"
    payload = (
        json.dumps(data, ensure_ascii=True)
        .replace("</", "<\\/")
        # Never a {{placeholder}} the page's assembly fills in.
        .replace("{{", "{\\u007b")
    )
    return f'<script nonce="{nonce}">window.STEED_I18N = {payload};\n{runtime}</script>'
