"""steed:config, Steed's about:config: every setting in config.json by name,
searchable and editable with a type check, with defaults and Reset; secrets
never shown; Steed's own records read-only and apart; about:config typed in
the address bar opens it."""

import ast
import json
import unittest
from unittest.mock import patch

import repo
from surfaces.html_menus_support import HtmlMenuFixture

from browser.settings import config_settings

ROOT = repo.ROOT


def _strings(node):
    """The strings a literal tuple, list or set holds, or None."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and all(
        isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts
    ):
        return [e.value for e in node.elts]
    return None


class _Module:
    """One module's config reads: each config.get/set/update key, resolved
    through constants, loops over literal lists and dicts built in place."""

    def __init__(self, name, tree, modules):
        self.name, self.tree, self.modules = name, tree, modules
        self.parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self.imported = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    self.imported[alias.asname or alias.name] = (
                        node.module,
                        alias.name,
                    )

    def constant(self, name, module=None):
        module = module or self.name
        tree = self.modules.get(module)
        if tree is None:
            return None
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == name
            ):
                return node.value
        return None

    def value_of(self, name, at):
        """What a bare name stands for at a place: a module constant (here
        or imported), or a dict built in the enclosing function."""
        scope = self.function(at)
        if scope is not None:
            for node in ast.walk(scope):
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id == name
                ):
                    return node.value, scope
        if name in self.imported:
            module, original = self.imported[name]
            return self.constant(original, module), None
        return self.constant(name), None

    def function(self, node):
        while node is not None and not isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            node = self.parents.get(node)
        return node

    def keys_of(self, node, at, scope=None):
        """The string keys a dict (or a name for one) has, else None."""
        if isinstance(node, ast.Name):
            node, scope = self.value_of(node.id, at)
        if isinstance(node, ast.Dict):
            keys = [self.text(k, at) for k in node.keys]
            if None in keys:
                return None
            name = self._assigned_name(node)
            if scope is not None and name:
                for sub in ast.walk(scope):
                    if (
                        isinstance(sub, ast.Assign)
                        and isinstance(sub.targets[0], ast.Subscript)
                        and isinstance(sub.targets[0].value, ast.Name)
                        and sub.targets[0].value.id == name
                    ):
                        extra = self.text(sub.targets[0].slice, at)
                        if extra is None:
                            return None
                        keys.append(extra)
            return keys
        return None

    def _assigned_name(self, node):
        parent = self.parents.get(node)
        if isinstance(parent, ast.Assign) and isinstance(parent.targets[0], ast.Name):
            return parent.targets[0].id
        return None

    def text(self, node, at):
        """A key written as a string, or as a name for one."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            value, _ = self.value_of(node.id, at)
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                return value.value
        return None

    def loop_keys(self, name, at):
        """The keys a loop variable takes: over a literal list, or over a
        dict's keys or items."""
        node = at
        while node is not None:
            loops = []
            if isinstance(node, (ast.For, ast.comprehension)):
                loops = [node]
            elif isinstance(
                node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
            ):
                loops = node.generators
            for loop in loops:
                target, source = loop.target, loop.iter
                first = target.elts[0] if isinstance(target, ast.Tuple) else target
                if not (isinstance(first, ast.Name) and first.id == name):
                    continue
                if _strings(source) is not None:
                    return _strings(source)
                if isinstance(source, ast.Call) and isinstance(
                    source.func, ast.Attribute
                ):
                    if source.func.attr in ("items", "keys"):
                        return self.keys_of(source.func.value, at)
                return self.keys_of(source, at)
            node = self.parents.get(node)
        return None

    def reads(self):
        """(key, None) for each resolved read, (None, where) otherwise."""
        for node in ast.walk(self.tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("get", "set", "update")
                and node.args
            ):
                continue
            owner = ast.unparse(node.func.value)
            if owner != "config" and not owner.endswith(".config"):
                continue
            function = self.function(node)
            where = f"{self.name}:{function.name if function else '<module>'}"
            argument = node.args[0]
            if node.func.attr == "update":
                keys = self.keys_of(argument, node)
            elif isinstance(argument, ast.Name) and self.text(argument, node) is None:
                keys = self.loop_keys(argument.id, node)
            else:
                key = self.text(argument, node)
                keys = [key] if key is not None else None
            if keys is None:
                yield None, where
            else:
                for key in keys:
                    yield key, where


def config_reads():
    """Every config.json key the code reads or writes, and the places that
    name keys only at run time (module:function)."""
    paths = repo.python_files()
    paths.append(ROOT / "main.py")
    modules = {}
    for path in paths:
        name = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        if name == "browser.config":
            continue  # Config itself.
        modules[name] = ast.parse(path.read_text(encoding="utf-8"), str(path))
    keys, dynamic = {}, set()
    for name, tree in modules.items():
        for key, where in _Module(name, tree, modules).reads():
            if key is None:
                dynamic.add(where)
            else:
                keys.setdefault(key, set()).add(where)
    return keys, dynamic


# Places that name config keys only at run time, and where their keys come
# from: each of those keys needs a row too.
def _dynamic():
    from browser.agents.access import access_levels
    from browser.agents.providers import agent_activity
    from browser.engine import memory_modes
    from browser.newtab import welcome_questions
    from browser.passwords import passwords_page
    from browser.settings.settings_dialog import DEFAULTS

    every = list(config_settings.BY_KEY)
    return {
        "browser.agents.access.access_levels:apply_preset": [
            k for k, *_ in access_levels.AREAS.values()
        ],
        "browser.agents.access.access_levels:set_policy": [
            k for k, *_ in access_levels.AREAS.values()
        ],
        "browser.agents.access.access_levels:values": [
            k for k, *_ in access_levels.AREAS.values()
        ],
        "browser.engine.memory_modes:_stored_mode": list(memory_modes.OPTIMIZATIONS),
        "browser.engine.memory_modes:apply_mode": list(memory_modes.OPTIMIZATIONS),
        "browser.engine.memory_modes:set_value": list(memory_modes.OPTIMIZATIONS),
        "browser.agents.providers.agent_activity:set_spending": list(
            agent_activity.SPENDING_KEYS.values()
        ),
        # Its callers name the section: agent_models, agent_model_extra…
        "browser.agents.providers.agent_models:_section": [
            "agent_models",
            "agent_model_extra",
            "agent_model_lists",
        ],
        "browser.newtab.welcome_questions:apply": [
            key
            for answers in welcome_questions.EFFECTS.values()
            for settings, *_ in answers.values()
            for key in settings
        ],
        "browser.passwords.password_assistant:_enabled": list(passwords_page.SETTINGS),
        "browser.passwords.passwords_page:_run": list(passwords_page.SETTINGS),
        "browser.settings.settings_dialog:apply": [*DEFAULTS, "page_style"],
        # The settings' own description, and its users.
        "browser.settings.config_settings:apply": every,
        "browser.settings.config_settings:current": every,
        "browser.settings.config_settings:modified": every,
        "browser.settings.config_settings:records": every,
        "browser.agents.proposals.settings_proposals:_apply": every,
        "browser.agents.proposals.settings_proposals:capabilities": every,
        "browser.agents.proposals.settings_proposals:changes": every,
    }


class DescriptionTests(unittest.TestCase):
    def test_where_a_setting_is_in_settings_needs_no_widgets(self):
        # Read from settings.html (pure parsing): config_settings takes it
        # from browser/settings/settings_index.py, not from the quick palette,
        # a widgets module (the phase 3 layers note's cheap candidate).
        def imported(path):
            tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
            return {
                name
                for node in ast.walk(tree)
                for name in (
                    [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else [alias.name for alias in node.names]
                    if isinstance(node, ast.Import)
                    else []
                )
            }

        self.assertNotIn(
            "browser.menus.command_palette",
            imported("browser/settings/config_settings.py"),
        )
        index = imported("browser/settings/settings_index.py")
        self.assertFalse([name for name in index if name.startswith("PyQt6")])
        section, element, name, _ = config_settings.settings_place(
            config_settings.BY_KEY["incognito_mode"]
        )
        self.assertEqual((element, name), ("incognito_mode", "Private browsing"))

    def test_every_config_key_the_code_reads_has_a_row(self):
        # A setting added to the code without a row on steed:config would be
        # invisible there and to agents: name it in browser/settings/config_settings.
        keys, dynamic = config_reads()
        known = _dynamic()
        missing = sorted(key for key in keys if key not in config_settings.BY_KEY)
        self.assertEqual(
            missing, [], "Describe these in browser/settings/config_settings.py"
        )
        unexplained = sorted(dynamic - set(known))
        self.assertEqual(
            unexplained,
            [],
            "These read config keys named at run time: say where their keys "
            "come from in _dynamic() and describe them.",
        )
        for where in sorted(dynamic):
            for key in known[where]:
                self.assertIn(key, config_settings.BY_KEY, where)
        # Nothing is described that the code no longer reads (the settings'
        # own description, and what lists it, read every key it names).
        own = (
            "browser.settings.config_settings:",
            "browser.agents.proposals.settings_proposals:",
        )
        read = set(keys) | {
            key
            for where in dynamic
            if not where.startswith(own)
            for key in known[where]
        }
        unused = sorted(set(config_settings.BY_KEY) - read)
        self.assertEqual(unused, [])

    def test_the_scan_finds_a_new_setting_without_a_row(self):
        # The check above is only as good as the scan: a new read, written
        # as Steed's code writes them, is found.
        source = (
            "NEW = 'brand_new_setting'\n"
            "def f(self, config):\n"
            "    self.config.get(NEW, 3)\n"
            "    config.update({'another_new': 1})\n"
            "    for name in ('third_new',):\n"
            "        config.set(name, 2)\n"
            "    values = {'fourth_new': 1}\n"
            "    values['fifth_new'] = 2\n"
            "    config.update(values)\n"
            "def g(config, key):\n"
            "    config.get(key)\n"
        )
        tree = ast.parse(source)
        found = list(_Module("ui.example", tree, {"ui.example": tree}).reads())
        self.assertEqual(
            sorted(key for key, _ in found if key),
            [
                "another_new",
                "brand_new_setting",
                "fifth_new",
                "fourth_new",
                "third_new",
            ],
        )
        self.assertIn((None, "ui.example:g"), found)

    def test_defaults_are_the_codes_own(self):
        from browser.config import NEW_INSTALL
        from browser.engine import memory_modes
        from browser.settings.settings_dialog import DEFAULTS

        for key, value in DEFAULTS.items():
            with self.subTest(key=key):
                self.assertEqual(
                    config_settings.BY_KEY[key].default, NEW_INSTALL.get(key, value)
                )
        balanced = {
            **memory_modes.OWN_DEFAULTS,
            **memory_modes.preset(memory_modes.DEFAULT_MODE),
        }
        for key, value in balanced.items():
            self.assertEqual(config_settings.BY_KEY[key].default, value, key)
        for setting in config_settings.SETTINGS:
            with self.subTest(key=setting.key):
                self.assertIn(setting.kind, config_settings.KINDS)
                self.assertTrue(setting.about.endswith((".", ")")), setting.about)
                self.assertLess(len(setting.about), 110)
                if setting.editable and setting.default is not None:
                    # Its own default passes its own check.
                    config_settings.clean(setting.key, config_settings.default(setting))

    def test_a_wrong_value_is_refused_with_a_plain_reason(self):
        clean = config_settings.clean
        self.assertIs(clean("dark_pages", True), True)
        self.assertEqual(clean("tab_freeze_minutes", 2), 2)
        self.assertEqual(clean("reader_font_size", 22), 22)
        self.assertEqual(clean("read_aloud_rate", 0.5), 0.5)
        self.assertEqual(
            clean("adblock_exceptions", [" example.com", "", "example.com"]),
            ["example.com"],
        )
        self.assertEqual(clean("user_agent_override", "  Mozilla/5.0  "), "Mozilla/5.0")
        for key, value, reason in (
            ("dark_pages", 1, "dark_pages is on or off: true or false."),
            ("dark_pages", "true", "dark_pages is on or off: true or false."),
            ("tab_freeze_minutes", 3, "tab_freeze_minutes is one of: 2, 10, 0."),
            ("tab_freeze_minutes", "2", "tab_freeze_minutes is one of: 2, 10, 0."),
            (
                "reader_font_size",
                99,
                "reader_font_size is a whole number from 14 to 30.",
            ),
            (
                "reader_font_size",
                19.5,
                "reader_font_size is a whole number from 14 to 30.",
            ),
            ("read_aloud_rate", 2, "read_aloud_rate is a number from -1 to 1."),
            ("user_agent_override", "a\nb", "user_agent_override is text on one line"),
            (
                "adblock_exceptions",
                "example.com",
                "adblock_exceptions is a list of text",
            ),
            ("adblock_exceptions", ["not a site"], "“not a site” is not a site"),
            (
                "clear_on_exit",
                ["history", "everything"],
                "“everything” is not one of clear_on_exit's items",
            ),
            (
                "home_page",
                "javascript:alert(1)",
                "Use an http(s) address or a Steed page",
            ),
            (
                "window_width",
                900,
                "window_width is Steed's own record; it isn't changed by hand.",
            ),
            ("agent_mode", "yolo", "agent_mode is changed in Settings → Agents"),
            ("shortcuts", {}, "shortcuts is changed in Keyboard shortcuts, not here."),
            ("no_such_setting", 1, "no_such_setting is not one of Steed's settings."),
        ):
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError) as caught:
                    clean(key, value)
                self.assertIn(reason, str(caught.exception))

    def test_secrets_are_never_described(self):
        for key in (
            "service_token",
            "api_key",
            "sync_passphrase",
            "openai_key",
            "password",
        ):
            self.assertTrue(config_settings.secret(key), key)
            self.assertIsNone(config_settings.described(key))
        for setting in (*config_settings.SETTINGS, *config_settings.RECORDS):
            self.assertFalse(config_settings.secret(setting.key), setting.key)
        # A value with a field that looks like one shows it hidden.
        self.assertEqual(
            config_settings._safe([{"name": "Mine", "api_key": "synthetic"}]),
            [{"name": "Mine", "api_key": "(hidden)"}],
        )


class ConfigPageTests(unittest.TestCase):
    setUpClass = classmethod(HtmlMenuFixture.setUpClass.__func__)
    tearDownClass = classmethod(HtmlMenuFixture.tearDownClass.__func__)
    setUp = HtmlMenuFixture.setUp
    tearDown = HtmlMenuFixture.tearDown
    wait_for = HtmlMenuFixture.wait_for
    value = HtmlMenuFixture.value
    window = HtmlMenuFixture.window
    ready = HtmlMenuFixture.ready

    def opened(self):
        window = self.window()
        tab = window._new_tab(url="about:blank", return_tab=True)
        window._navigate_to_url("steed:config")
        self.wait_for(lambda: tab.workspace_name == "config")
        page = tab.workspace_controller
        self.ready(page)
        return window, tab, page

    def send(self, page, action, **extra):
        """A command as the page sends it, waited for."""
        sent = self.value(page, f"command({json.dumps(action)}, {json.dumps(extra)})")
        self.wait_for(lambda: page.sequence >= sent)

    def row(self, page, key):
        return next(row for row in page.state()["rows"] if row["key"] == key)

    def shown(self, page):
        """The keys of the rows the page shows now."""
        return self.value(
            page,
            "[...document.querySelectorAll('#rows .setting')].filter(r => !r.hidden)"
            ".map(r => r.dataset.key)",
        )

    def test_every_setting_by_name_edited_in_place_and_reset(self):
        window, tab, page = self.opened()
        self.assertEqual(
            window.tab_bar.tab_text(window.tabs.index(tab)), "Every setting"
        )
        self.assertEqual(window.address_bar.address_input.text(), "steed:config")
        rows = page.state()["rows"]
        # What the test fixture itself set (home page, restoring tabs).
        before = {row["key"] for row in rows if row["modified"]}
        self.assertGreaterEqual(len(rows), 100)
        self.assertEqual(len(self.shown(page)), len(rows))
        freeze = self.row(page, "tab_freeze_minutes")
        self.assertEqual(
            (freeze["value"], freeze["default"], freeze["type"], freeze["modified"]),
            (0, 0, "choice", False),
        )
        self.assertEqual(freeze["link"]["target"], "memory")
        # Its switch in Settings, by name.
        self.assertEqual(
            self.row(page, "dark_pages")["link"]["target"], "view:dark_pages"
        )
        # Changed in place: saved and applied as Settings applies a change
        # (the memory policies follow at once).
        self.send(page, "set", key="tab_freeze_minutes", value=2)
        self.assertEqual(window.config.get("tab_freeze_minutes"), 2)
        self.assertEqual(window._memory["tab_freeze_minutes"], 2)
        self.assertTrue(self.row(page, "tab_freeze_minutes")["modified"])
        self.assertEqual(page.notice, "Saved tab_freeze_minutes.")
        key = "document.querySelector('[data-key=tab_freeze_minutes] .key')"
        self.wait_for(
            lambda: self.value(page, f"getComputedStyle({key}).fontWeight") == "800"
        )
        self.assertFalse(
            self.value(
                page,
                "document.querySelector('[data-key=tab_freeze_minutes] .mark').hidden",
            )
        )
        # A wrong value is refused, with a plain reason on its row.
        self.send(page, "set", key="tab_freeze_minutes", value=3)
        self.assertEqual(window.config.get("tab_freeze_minutes"), 2)
        self.assertEqual(
            page.errors["tab_freeze_minutes"], "tab_freeze_minutes is one of: 2, 10, 0."
        )
        refused = "document.querySelector('[data-key=tab_freeze_minutes] .refused')"
        self.wait_for(
            lambda: (
                self.value(page, f"{refused}.textContent")
                == "tab_freeze_minutes is one of: 2, 10, 0."
            )
        )
        # Typed in the page: a number field, Enter.
        self.value(
            page,
            "(() => { const i = document.querySelector('[data-key=reader_font_size] input');"
            " i.value = '24'; i.dispatchEvent(new Event('change')); return true; })()",
        )
        self.wait_for(lambda: window.config.get("reader_font_size") == 24)
        # Its reason stays on its row until it is changed again.
        self.assertIn("tab_freeze_minutes", page.errors)
        self.send(page, "set", key="tab_freeze_minutes", value=10)
        self.assertNotIn("tab_freeze_minutes", page.errors)
        self.wait_for(lambda: self.value(page, f"{refused}.hidden"))
        # Show modified only: just the two changed.
        self.value(page, "document.getElementById('modified-only').click(); true")
        self.wait_for(
            lambda: (
                set(self.shown(page))
                == before | {"reader_font_size", "tab_freeze_minutes"}
            )
        )
        self.assertIn(
            f"{len(before) + 2} modified",
            self.value(page, "document.getElementById('count').textContent"),
        )
        # Reset: back to the default, no longer modified (and so not shown).
        self.value(
            page,
            "document.querySelector('[data-key=reader_font_size] .reset').click(); true",
        )
        self.wait_for(lambda: window.config.get("reader_font_size") == 19)
        self.wait_for(lambda: set(self.shown(page)) == before | {"tab_freeze_minutes"})
        self.value(page, "document.getElementById('modified-only').click(); true")
        # Search by words in its name or what it does.
        self.value(
            page,
            "(() => { const s = document.getElementById('search'); s.value = 'unload background';"
            " s.dispatchEvent(new Event('input')); return true; })()",
        )
        self.wait_for(lambda: self.shown(page) == ["tab_discard_minutes"])
        # A setting that waits for a restart says so.
        native = self.row(page, "native_interface")
        self.assertIn("restarts", native["restart"])

    def test_secrets_left_out_records_read_only_and_apart(self):
        window, tab, page = self.opened()
        window.config.update(
            {
                "service_token": "synthetic-not-a-secret",
                "an_old_setting": 1,
                "window_width": 900,
            }
        )
        page.publish()
        state = page.state()
        keys = {row["key"] for row in state["rows"]}
        self.assertNotIn("service_token", keys)
        self.assertNotIn("window_width", keys)  # A record, not a setting.
        self.assertEqual(state["left_out"], {"secrets": 1, "unknown": 1})
        self.assertNotIn("synthetic-not-a-secret", json.dumps(state))
        self.wait_for(
            lambda: (
                "left out"
                in self.value(page, "document.getElementById('left-out').textContent")
            )
        )
        self.assertNotIn(
            "synthetic-not-a-secret", self.value(page, "document.body.innerText")
        )
        records = {record["key"]: record for record in state["records"]}
        self.assertEqual(records["window_width"]["value"], 900)
        # Apart, folded, with nothing to edit.
        self.assertFalse(self.value(page, "document.getElementById('records').open"))
        self.assertEqual(
            self.value(
                page,
                "document.querySelectorAll('#records input, #records select, #records textarea').length",
            ),
            0,
        )
        for key in ("service_token", "window_width"):
            self.send(page, "set", key=key, value=1)
        self.assertEqual(window.config.get("service_token"), "synthetic-not-a-secret")
        self.assertEqual(window.config.get("window_width"), 900)
        self.assertEqual(
            page.errors["window_width"],
            "window_width is Steed's own record; it isn't changed by hand.",
        )
        # Structured settings are shown, read-only, with where they change.
        layout = self.row(page, "layout")
        self.assertFalse(layout["editable"])
        self.assertEqual(layout["link"]["target"], "layout")

    def test_a_change_that_cant_be_saved_says_so(self):
        # config.json on a full disk, or an engine that refuses a setting:
        # the page says so and carries on (it raised out of the page).
        window, tab, page = self.opened()
        with patch.object(window.config, "save_config", side_effect=OSError):
            self.send(page, "set", key="tab_freeze_minutes", value=2)
        self.assertIn("could not be completed", page.notice)
        self.assertNotEqual(window.config.get("tab_freeze_minutes"), 2)
        self.send(page, "set", key="tab_freeze_minutes", value=2)
        self.assertEqual(window.config.get("tab_freeze_minutes"), 2)

    def test_open_in_settings_leads_to_its_switch(self):
        window, tab, page = self.opened()
        self.send(page, "open", key="dark_pages")
        dialog = window.settings_dialog
        self.assertIsNotNone(dialog)
        self.assertEqual((dialog._section, dialog._intent), ("view", "find:dark_pages"))
        home = window.tabs[window.current_tab_index]
        self.assertEqual(home.workspace_name, "settings")
        self.assertEqual(tab.workspace_name, "config")  # Still there.

    def test_settings_everything_ends_with_every_setting_by_name(self):
        window = self.window()
        window._open_settings("everything")
        host = window.settings_dialog
        self.wait_for(lambda: host.surface.ready)
        self.wait_for(lambda: self.value(host, "!!state"))
        last = "[...document.querySelectorAll('[data-panel=everything] .directory-item')].at(-1)"
        self.assertEqual(self.value(host, f"{last}.dataset.page"), "config")
        self.assertEqual(
            self.value(host, f"{last}.innerText").split("\n"),
            ["Every setting by name", "For advanced use"],
        )
        self.value(host, f"{last}.click(); true")
        self.wait_for(
            lambda: window.tabs[window.current_tab_index].workspace_name == "config"
        )


if __name__ == "__main__":
    unittest.main()
