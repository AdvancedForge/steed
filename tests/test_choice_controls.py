"""Steed's choice controls (controls.js): every <select> on Steed's pages is
a segmented control or a glass list, keyboard and screen-reader ready, with
the same ids, values and change events the pages and their tests use."""

import json
import unittest

import test_html_settings as fixtures


class ChoiceControlTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.HtmlSettingsTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.HtmlSettingsTests.tearDownClass.__func__)
    setUp = fixtures.HtmlSettingsTests.setUp
    tearDown = fixtures.HtmlSettingsTests.tearDown
    wait_for = fixtures.HtmlSettingsTests.wait_for
    value = fixtures.HtmlSettingsTests.value
    loaded = fixtures.HtmlSettingsTests.loaded

    def control(self, dialog, key):
        return f"document.querySelector('[data-for={key}]')"

    def key(self, dialog, element, key):
        self.value(
            dialog,
            f"{element}.dispatchEvent(new KeyboardEvent('keydown',"
            f" {{key: {json.dumps(key)}, bubbles: true}})); true",
        )

    def test_no_native_select_shows_on_a_steed_page(self):
        # Bright OS-blue square lists inside the dark glass look (design
        # reviews): every select is Steed's own control.
        window, dialog = self.loaded(section="view")
        counts = self.value(
            dialog,
            "(() => { const all = [...document.querySelectorAll('select')];"
            " return [all.length, all.filter(s => s.classList.contains('steed-enhanced')).length,"
            " all.filter(s => getComputedStyle(s).opacity !== '0' || s.offsetWidth > 1"
            " || s.tabIndex !== -1 || s.getAttribute('aria-hidden') !== 'true').length]; })()",
        )
        self.assertGreater(counts[0], 10)
        self.assertEqual(counts[1], counts[0])
        self.assertEqual(counts[2], 0)  # Out of sight, of Tab and of screen readers.
        # No page keeps the desktop's own, the agent panel included (round 14).
        from ui.html_surface import NATIVE_SELECT_PAGES

        self.assertEqual(NATIVE_SELECT_PAGES, frozenset())

    def test_a_segmented_control_chooses_with_a_click_and_the_arrows(self):
        window, dialog = self.loaded(section="general")
        group = self.control(dialog, "notifications_where")
        self.wait_for(lambda: self.value(dialog, f"!!{group}"))
        self.assertEqual(
            self.value(dialog, f"{group}.getAttribute('role')"), "radiogroup"
        )
        # Named by its label, for a screen reader.
        self.assertTrue(
            self.value(
                dialog,
                f"{group}.getAttribute('aria-labelledby').split(' ').every(id =>"
                " document.getElementById(id)?.tagName === 'LABEL')",
            )
        )
        radios = f"[...{group}.querySelectorAll('[role=radio]')]"
        self.assertEqual(
            self.value(dialog, f"{radios}.map(r => r.textContent)"),
            ["On my desktop", "Only inside Steed", "None"],
        )
        self.value(
            dialog, f"{radios}.find(r => r.textContent === 'None').click(); true"
        )
        self.wait_for(
            lambda: dialog.state["preferences"]["notifications_where"] == "off"
        )
        self.assertEqual(
            self.value(dialog, f"{radios}.map(r => r.getAttribute('aria-checked'))"),
            ["false", "false", "true"],
        )
        # ← moves the choice, as with radio buttons.
        checked = f"{group}.querySelector('[aria-checked=true]')"
        self.key(dialog, checked, "ArrowLeft")
        self.wait_for(
            lambda: dialog.state["preferences"]["notifications_where"] == "steed"
        )
        self.assertEqual(
            self.value(dialog, "document.activeElement.textContent"),
            "Only inside Steed",
        )

    def test_a_list_opens_as_glass_and_answers_the_keyboard(self):
        window, dialog = self.loaded(section="view")
        button = self.control(dialog, "devtools_side")
        self.wait_for(lambda: self.value(dialog, f"!!{button}"))
        self.assertEqual(
            self.value(dialog, f"{button}.getAttribute('role')"), "combobox"
        )
        self.assertEqual(
            self.value(dialog, f"{button}.getAttribute('aria-haspopup')"), "listbox"
        )
        self.assertEqual(
            self.value(dialog, f"{button}.textContent"), "Docked to the right"
        )
        self.value(
            dialog,
            f"{button}.scrollIntoView({{block: 'center'}}); {button}.focus(); true",
        )
        self.key(dialog, button, "ArrowDown")
        listbox = "document.querySelector('.steed-list')"
        self.wait_for(lambda: self.value(dialog, f"!!{listbox}"))
        self.assertEqual(
            self.value(dialog, f"{button}.getAttribute('aria-expanded')"), "true"
        )
        self.assertEqual(
            self.value(dialog, f"{listbox}.getAttribute('role')"), "listbox"
        )
        # Glass, on the tokens: 14 corners, 10-corner rows, the accent's soft
        # highlight (never the desktop's blue).
        style = "getComputedStyle({}).{}"
        self.assertEqual(
            self.value(dialog, style.format(listbox, "borderTopLeftRadius")), "14px"
        )
        active = f"{listbox}.querySelector('.active')"
        self.assertEqual(
            self.value(dialog, style.format(active, "borderTopLeftRadius")), "10px"
        )
        soft = self.value(
            dialog,
            "(() => { const p = document.createElement('i');"
            " p.style.background = 'var(--accent-soft)'; document.body.append(p);"
            " const c = getComputedStyle(p).backgroundColor; p.remove(); return c; })()",
        )
        self.assertEqual(
            self.value(dialog, style.format(active, "backgroundColor")), soft
        )
        self.assertEqual(
            self.value(dialog, f"{active}.id"),
            self.value(dialog, f"{button}.getAttribute('aria-activedescendant')"),
        )
        # Type-ahead, then Enter chooses: the setting saves as from a select.
        self.key(dialog, button, "i")
        self.wait_for(
            lambda: (
                self.value(dialog, f"{listbox}?.querySelector('.active')?.textContent")
                == "In a separate window"
            )
        )
        self.key(dialog, button, "Enter")
        self.wait_for(lambda: dialog.state["preferences"]["devtools_side"] == "window")
        self.assertEqual(
            self.value(dialog, "document.getElementById('devtools_side').value"),
            "window",
        )
        self.assertEqual(
            self.value(dialog, f"{button}.getAttribute('aria-expanded')"), "false"
        )
        # Escape closes the list and nothing else (not the page, no change).
        self.key(dialog, button, "ArrowDown")
        self.wait_for(
            lambda: self.value(
                dialog, "!!document.querySelector('.steed-list:not(.leaving)')"
            )
        )
        self.key(dialog, button, "ArrowUp")
        self.value(
            dialog,
            "window.escaped = false; document.addEventListener('keydown',"
            " e => { if (e.key === 'Escape') window.escaped = true; }); true",
        )
        self.key(dialog, button, "Escape")
        self.wait_for(
            lambda: (
                self.value(dialog, f"{button}.getAttribute('aria-expanded')") == "false"
            )
        )
        self.assertEqual(dialog.state["preferences"]["devtools_side"], "window")
        # The page's own Escape (a dialog's Close) never saw it.
        self.assertFalse(self.value(dialog, "window.escaped"))

    def test_the_control_follows_what_the_page_sets(self):
        window, dialog = self.loaded(section="view")
        button = self.control(dialog, "devtools_side")
        self.wait_for(lambda: self.value(dialog, f"!!{button}"))
        self.value(
            dialog, "document.getElementById('devtools_side').value = 'bottom'; true"
        )
        self.assertEqual(
            self.value(dialog, f"{button}.textContent"), "Docked to the bottom"
        )
        # New options (a list the page fills later) show too.
        self.value(
            dialog,
            "(s => { s.replaceChildren(new Option('One', 'a'), new Option('Two', 'b'));"
            " s.value = 'b'; })(document.getElementById('devtools_side')); true",
        )
        self.wait_for(
            lambda: (
                self.value(
                    dialog,
                    f"[...{self.control(dialog, 'devtools_side')}.querySelectorAll('[role=radio]')]"
                    ".map(r => r.textContent + ':' + r.getAttribute('aria-checked')).join()",
                )
                == "One:false,Two:true"
            )
        )


if __name__ == "__main__":
    unittest.main()
