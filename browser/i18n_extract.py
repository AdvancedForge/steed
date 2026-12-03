"""Collect Steed's marked text into its translation template, and keep each
language's catalog in step with it.

    .venv/bin/python -m browser.i18n_extract            # write browser/locale/steed.pot
    .venv/bin/python -m browser.i18n_extract --update   # and add new texts to each .po
    .venv/bin/python -m browser.i18n_extract --check    # exit 1 if steed.pot is stale

Marked text: tr(), trn(), N_(), tr_html() and tr_attr() in Python (browser/,
ui/, services/),
data-i18n elements and data-i18n-attrs attributes in Steed's pages
(ui/web/*.html, ui/assets/*.html), steedT() and steedT.n() in their scripts.
Each entry says which files use it (no line numbers, so moving code never
changes the template).
"""

import argparse
import ast
import sys
from pathlib import Path

from browser import i18n

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ("browser", "ui", "services")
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
    pages = sorted((root / "ui" / "web").glob("*.html")) + sorted(
        (root / "ui" / "assets").glob("*.html")
    )
    for path in pages:
        source = path.read_text(encoding="utf-8")
        for context, text in i18n.marked_texts(source):
            add(context, text, None, path.relative_to(root).as_posix())
    for path in sorted((root / "ui" / "web").glob("*.js")):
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


def catalog(entries, existing, headers):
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
        "# Steed's words in this language. New texts come from\n"
        "# .venv/bin/python -m browser.i18n_extract --update; an empty msgstr\n"
        "# shows in English.\n"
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="update each .po too")
    parser.add_argument("--check", action="store_true", help="exit 1 if stale")
    options = parser.parse_args(argv)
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
