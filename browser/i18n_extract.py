"""Collect Steed's marked text into its translation template, and keep each
language's catalog in step with it.

    .venv/bin/python -m browser.i18n_extract            # write browser/locale/steed.pot
    .venv/bin/python -m browser.i18n_extract --update   # and add new texts to each .po
    .venv/bin/python -m browser.i18n_extract --check    # exit 1 if steed.pot is stale
    .venv/bin/python -m browser.i18n_extract --yours de # start or update your de.po
    .venv/bin/python -m browser.i18n_extract --stats de # how complete it is

A language of your own needs no change to Steed's code: --yours writes
<data folder>/locale/<language>.po (~/.custom_browser/locale/de.po; another
data folder with --data-dir) with every text Steed shows, ready for any PO
editor, or brings one you have up to date with Steed's texts, keeping your
translations. Settings → Language lists it at once.

Marked text: tr(), trn(), N_(), tr_html() and tr_attr() in Python (browser/,
ui/, services/),
data-i18n elements and data-i18n-attrs attributes in Steed's pages
(browser/web/*.html, browser/assets/*.html), steedT() and steedT.n() in their scripts.
Each entry says which files use it (no line numbers, so moving code never
changes the template).
"""

import argparse
import ast
import sys
from pathlib import Path

from browser import i18n, paths

ROOT = paths.ROOT
PYTHON = paths.PACKAGES
# Steed's pages and their scripts, from ROOT (collect() takes another root).
WEB = paths.WEB.relative_to(paths.ROOT)
ASSETS = paths.ASSETS.relative_to(paths.ROOT)
FUNCTIONS = {"tr": 1, "N_": 1, "trn": 2, "tr_html": 1, "tr_attr": 1}


def _python(path):
    """[(context, text, plural)] marked in a Python file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        return []
    found = []
    calls = sorted(
        (node for node in ast.walk(tree) if isinstance(node, ast.Call)),
        key=lambda node: (node.lineno, node.col_offset),
    )
    for node in calls:
        name = (
            node.func.id
            if isinstance(node.func, ast.Name)
            else node.func.attr
            if isinstance(node.func, ast.Attribute)
            else ""
        )
        if name not in FUNCTIONS or len(node.args) < FUNCTIONS[name]:
            continue
        texts = node.args[: FUNCTIONS[name]]
        if not all(
            isinstance(t, ast.Constant) and isinstance(t.value, str) for t in texts
        ):
            continue
        context = next(
            (
                k.value.value
                for k in node.keywords
                if k.arg == "context"
                and isinstance(k.value, ast.Constant)
                and isinstance(k.value.value, str)
            ),
            None,
        )
        if name in ("tr", "tr_html", "tr_attr") and len(node.args) > 1:
            second = node.args[1]
            if isinstance(second, ast.Constant) and isinstance(second.value, str):
                context = second.value
        plural = texts[1].value if name == "trn" else None
        found.append((context, texts[0].value, plural))
    return found


def collect(root=ROOT):
    """{(context, text): {"plural": str or None, "files": [file, …]}} for
    everything marked, in the order first found."""
    entries = {}

    def add(context, text, plural, where):
        if not text:
            return
        entry = entries.setdefault((context, text), {"plural": None, "files": []})
        entry["plural"] = entry["plural"] or plural
        if where not in entry["files"]:
            entry["files"].append(where)

    for folder in PYTHON:
        for path in sorted((root / folder).rglob("*.py")):
            if "data" in path.relative_to(root).parts:
                continue
            for context, text, plural in _python(path):
                add(context, text, plural, path.relative_to(root).as_posix())
    pages = sorted((root / WEB).glob("*.html")) + sorted((root / ASSETS).glob("*.html"))
    for path in pages:
        source = path.read_text(encoding="utf-8")
        for context, text in i18n.marked_texts(source):
            add(context, text, None, path.relative_to(root).as_posix())
    for path in sorted((root / WEB).glob("*.js")):
        source = path.read_text(encoding="utf-8")
        for text, plural in i18n.script_texts(source):
            add(None, text, plural, path.relative_to(root).as_posix())
    return entries


def _quoted(text):
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


HEADER = (
    'msgid ""\n'
    'msgstr ""\n'
    '"Project-Id-Version: Steed\\n"\n'
    '"MIME-Version: 1.0\\n"\n'
    '"Content-Type: text/plain; charset=UTF-8\\n"\n'
    '"Content-Transfer-Encoding: 8bit\\n"\n'
)


def template(entries):
    """The .pot file for entries."""
    parts = [
        "# Steed's words, in English, for translators.\n"
        "# Made by: .venv/bin/python -m browser.i18n_extract (don't edit by hand).\n"
        + HEADER
    ]
    for (context, text), entry in entries.items():
        lines = [f"#: {' '.join(entry['files'])}"]
        if "{" in text:
            lines.append("#, python-brace-format")
        if context:
            lines.append(f"msgctxt {_quoted(context)}")
        lines.append(f"msgid {_quoted(text)}")
        if entry["plural"]:
            lines.append(f"msgid_plural {_quoted(entry['plural'])}")
            lines += ['msgstr[0] ""', 'msgstr[1] ""']
        else:
            lines.append('msgstr ""')
        parts.append("\n".join(lines) + "\n")
    return "\n".join(parts)


# How each language counts (gettext's Plural-Forms), for a catalog started
# with --yours; any other starts with English's, to set in the PO editor.
PLURAL_FORMS = {
    "ar": "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : "
    "n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);",
    "cs": "nplurals=3; plural=(n==1 ? 0 : n>=2 && n<=4 ? 1 : 2);",
    "sk": "nplurals=3; plural=(n==1 ? 0 : n>=2 && n<=4 ? 1 : 2);",
    "fr": "nplurals=2; plural=(n > 1);",
    "pt-BR": "nplurals=2; plural=(n > 1);",
    "pl": "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && "
    "(n%100<10 || n%100>=20) ? 1 : 2);",
    "ru": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 "
    "&& (n%100<10 || n%100>=20) ? 1 : 2);",
    "uk": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 "
    "&& (n%100<10 || n%100>=20) ? 1 : 2);",
    "ro": "nplurals=3; plural=(n==1 ? 0 : (n==0 || (n%100 > 0 && n%100 < 20)) "
    "? 1 : 2);",
    **dict.fromkeys(("ja", "ko", "zh", "vi", "id", "th"), "nplurals=1; plural=0;"),
}
ENGLISH_PLURALS = "nplurals=2; plural=(n != 1);"
STEEDS_NOTE = (
    "# Steed's words in this language. New texts come from\n"
    "# .venv/bin/python -m browser.i18n_extract --update; an empty msgstr\n"
    "# shows in English.\n"
)


def _key(context, text):
    return f"{context}{i18n.CONTEXT}{text}" if context else text


def catalog(entries, existing, headers, note=STEEDS_NOTE):
    """A language's .po file for entries, keeping its translations (those
    of texts no longer marked are dropped)."""
    plural_forms = headers.get("plural-forms", "nplurals=2; plural=(n != 1);")
    count = 2
    for part in plural_forms.split(";"):
        name, _, value = part.partition("=")
        if name.strip() == "nplurals" and value.strip().isdigit():
            count = int(value.strip())
    language = headers.get("language", "")
    parts = [
        note
        + HEADER
        + f'"Language: {language}\\n"\n'
        + f'"Plural-Forms: {plural_forms}\\n"\n'
    ]
    for (context, text), entry in entries.items():
        key = f"{context}{i18n.CONTEXT}{text}" if context else text
        found = existing.get(key)
        lines = [f"#: {' '.join(entry['files'])}"]
        if context:
            lines.append(f"msgctxt {_quoted(context)}")
        lines.append(f"msgid {_quoted(text)}")
        if entry["plural"]:
            lines.append(f"msgid_plural {_quoted(entry['plural'])}")
            forms = found if isinstance(found, list) else []
            for index in range(count):
                form = forms[index] if index < len(forms) else ""
                lines.append(f"msgstr[{index}] {_quoted(form)}")
        else:
            lines.append(f"msgstr {_quoted(found if isinstance(found, str) else '')}")
        parts.append("\n".join(lines) + "\n")
    return "\n".join(parts)


def _obsolete(existing, entries):
    """Your translations of texts Steed no longer shows, as commented-out
    entries (#~) a PO editor offers again when a text is reworded."""
    current = {_key(context, text) for context, text in entries}
    lines = []
    for key, value in existing.items():
        if key in current or not isinstance(value, str):
            continue
        context, _, text = key.rpartition(i18n.CONTEXT)
        lines.append(
            (f"#~ msgctxt {_quoted(context)}\n" if context else "")
            + f"#~ msgid {_quoted(text)}\n#~ msgstr {_quoted(value)}\n"
        )
    return "\n".join(lines)


def yours(language, folder, entries=None):
    """Start your own catalog for language in folder, or bring the one there
    up to date with Steed's texts (your translations kept, those of texts
    Steed no longer shows kept as #~ entries): (path, translated, total)."""
    code = i18n._code(language)
    if not code or code in i18n.PSEUDO or code == i18n.ENGLISH:
        raise ValueError(f"{language!r} is not a language code such as de or pt-BR.")
    entries = collect() if entries is None else entries
    folder = Path(folder)
    path = folder / (code.replace("-", "_") + ".po")
    existing, headers = {}, {}
    if path.exists():
        existing, headers = i18n.parse_po(path.read_text(encoding="utf-8"))
    headers.setdefault("language", code.replace("-", "_"))
    headers.setdefault(
        "plural-forms",
        PLURAL_FORMS.get(code)
        or PLURAL_FORMS.get(code.split("-")[0])
        or ENGLISH_PLURALS,
    )
    note = (
        "# Your words for Steed in this language. Translate in any PO editor\n"
        "# (Poedit, Lokalize, Gtranslator…); an empty msgstr shows in English.\n"
        f"# New texts: .venv/bin/python -m browser.i18n_extract --yours {code}\n"
    )
    text = catalog(entries, existing, headers, note)
    old = _obsolete(existing, entries)
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" + old if old else ""), encoding="utf-8")
    done = sum(1 for context, text in entries if _key(context, text) in existing)
    return path, done, len(entries)


def stats(language, folder, entries=None):
    """How complete a language is, as Steed would show it (Steed's catalog
    and yours in folder, as loaded): {"language", "total", "translated",
    "yours", "skipped", "catalogs", "files": [(file, translated, total)]},
    files with the most left to translate first."""
    code = i18n._code(language)
    if not code or code in i18n.PSEUDO or code == i18n.ENGLISH:
        raise ValueError(f"{language!r} is not a language code such as de or pt-BR.")
    entries = collect() if entries is None else entries
    shown = i18n.load(code, folder).entries
    codes = dict.fromkeys((code.split("-")[0], code))
    catalogs, yours_found, written = [], set(), set()
    steeds, mine = i18n._files(i18n.LOCALE_DIR), i18n._files(folder)
    for where in (steeds, mine):
        for each in codes:
            path = where.get(each)
            if path is None:
                continue
            catalogs.append(path)
            found = set(i18n.parse_po(path.read_text(encoding="utf-8"))[0])
            written |= found
            if where is mine:
                yours_found |= found
    keys = [_key(context, text) for context, text in entries]
    per_file = {}
    for key, entry in zip(keys, entries.values(), strict=True):
        done, total = per_file.get(entry["files"][0], (0, 0))
        per_file[entry["files"][0]] = (done + (key in shown), total + 1)
    return {
        "language": code,
        "total": len(keys),
        "translated": sum(key in shown for key in keys),
        "yours": sum(key in shown and key in yours_found for key in keys),
        # Written, but left out as it loses or adds a {placeholder}.
        "skipped": sum(key in written and key not in shown for key in keys),
        "catalogs": catalogs,
        "files": sorted(
            ((name, done, total) for name, (done, total) in per_file.items()),
            key=lambda item: (item[1] - item[2], item[0]),
        ),
    }


def _report(found):
    """--stats in words."""
    total, done = found["total"], found["translated"]
    lines = [
        f"{found['language']}: {done} of {total} texts translated "
        f"({done * 100 // max(total, 1)}%), {found['yours']} of them by your "
        "catalog." + (" The rest shows in English." if done < total else "")
    ]
    if found["skipped"]:
        lines.append(
            f"{found['skipped']} translated but skipped: each drops or adds a "
            "{placeholder}."
        )
    lines += [f"  from {path}" for path in found["catalogs"]] or ["  (no catalog yet)"]
    left = [item for item in found["files"] if item[1] < item[2]][:15]
    if left:
        lines.append("Most left to translate:")
        lines += [f"  {name}: {done} of {total}" for name, done, total in left]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="update each .po too")
    parser.add_argument("--check", action="store_true", help="exit 1 if stale")
    parser.add_argument(
        "--yours",
        metavar="LANGUAGE",
        help="start or update your own catalog for a language (de, pt-BR)",
    )
    parser.add_argument(
        "--stats",
        metavar="LANGUAGE",
        help="how complete a language is (Steed's catalog and yours)",
    )
    parser.add_argument(
        "--data-dir",
        metavar="FOLDER",
        help="Steed's data folder, as Steed's own --data-dir (~/.custom_browser)",
    )
    options = parser.parse_args(argv)
    folder = (
        Path(options.data_dir).expanduser() / "locale"
        if options.data_dir
        else i18n.user_folder()
    )
    if options.stats:
        try:
            print(_report(stats(options.stats, folder)))
        except (ValueError, OSError) as error:
            print(error)
            return 2
        return 0
    if options.yours:
        try:
            path, done, total = yours(options.yours, folder)
        except (ValueError, OSError) as error:
            print(error)
            return 2
        print(
            f"Wrote {path}: {done} of {total} texts translated. Translate it in "
            "any PO editor; Settings → Language lists it, and Steed shows it "
            "from its next start."
        )
        return 0
    entries = collect()
    written = template(entries)
    current = (
        i18n.TEMPLATE.read_text(encoding="utf-8") if i18n.TEMPLATE.exists() else ""
    )
    if options.check:
        if current != written:
            print(
                "browser/locale/steed.pot is out of date: run "
                ".venv/bin/python -m browser.i18n_extract --update"
            )
            return 1
        print(f"steed.pot is up to date: {len(entries)} texts.")
        return 0
    i18n.TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    i18n.TEMPLATE.write_text(written, encoding="utf-8")
    print(f"Wrote {i18n.TEMPLATE.relative_to(ROOT)}: {len(entries)} texts.")
    if options.update:
        for path in sorted(i18n.LOCALE_DIR.glob("*.po")):
            existing, headers = i18n.parse_po(path.read_text(encoding="utf-8"))
            path.write_text(catalog(entries, existing, headers), encoding="utf-8")
            done = sum(
                1
                for (context, text) in entries
                if (f"{context}{i18n.CONTEXT}{text}" if context else text) in existing
            )
            print(
                f"Updated {path.relative_to(ROOT)}: {done}/{len(entries)} translated."
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
