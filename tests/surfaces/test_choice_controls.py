"""Steed's choice controls (controls.js): every <select> on Steed's pages is
a segmented control or a glass list, keyboard and screen-reader ready, with
the same ids, values and change events the pages and their tests use."""

import json
import unittest

from settings import test_html_settings as fixtures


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
        from browser.surfaces.html_surface import NATIVE_SELECT_PAGES

        self.assertEqual(NATIVE_SELECT_PAGES, frozenset())

    def test_a_choice_named_by_a_heading_of_its_own_keeps_that_name(self):
        # Memory's nine choices had no name for a screen reader: each select
        # is named by its heading (aria-labelledby), which the control
        # dropped (accessibility audit, round 17).
        window, dialog = self.loaded(section="general")
        self.value(
            dialog,
            "(() => { const box = document.createElement('div');"
            ' box.innerHTML = \'<h3 id="pick-few">Freeze tabs</h3>'
            '<select id="few" aria-labelledby="pick-few"><option>Now</option>'
            '<option>Later</option></select><h3 id="pick-many">Unload after</h3>'
            '<select id="many" aria-labelledby="pick-many">'
            "' + [1, 2, 3, 4, 5, 6].map(n => '<option>' + n + ' hours</option>').join('')"
            " + '</select>'; document.body.append(box); return true; })()",
        )
        group = self.control(dialog, "few")
        button = self.control(dialog, "many")
        self.wait_for(lambda: self.value(dialog, f"!!{group} && !!{button}"))
        self.assertEqual(
            self.value(dialog, f"{group}.getAttribute('role')"), "radiogroup"
        )
        self.assertEqual(
            self.value(dialog, f"{group}.getAttribute('aria-labelledby')"), "pick-few"
        )
        self.assertEqual(
            self.value(dialog, f"{button}.getAttribute('aria-labelledby')"),
            "pick-many",
        )
        # Not the chosen value in place of a name.
        self.assertFalse(self.value(dialog, f"{button}.hasAttribute('aria-label')"))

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

    def test_a_list_reads_over_busy_words_and_opens_down_with_room(self):
        # Round 14's walk: Cookie banners' list opened upward over the card
        # above it with room to spare below, and that card's words read
        # through it (Bold's clearer glass; no blur with software drawing).
        from PyQt6.QtGui import QColor

        window, dialog = self.loaded(section="view")
        button = self.control(dialog, "devtools_side")
        self.wait_for(lambda: self.value(dialog, f"!!{button}"))
        # Bold's glass with no blur (as software drawing shows it), and the
        # busiest page there is under the list: one-pixel black and white
        # stripes. The button sits 170 px above the foot of the page: room
        # for its three rows, short of the 200 it used to want.
        self.value(
            dialog,
            "(() => { const root = document.documentElement.style;"
            " root.setProperty('--glass-fill',"
            " 'color-mix(in srgb, var(--overlay) 89%, transparent)');"
            " root.setProperty('--glass-blur', '0px');"
            " const s = document.createElement('div');"
            " s.style.cssText = 'position: fixed; inset: 0; z-index: 2147482999;"
            " pointer-events: none; background: repeating-linear-gradient(90deg,"
            " #000 0 1px, #fff 1px 2px)'; document.body.append(s);"
            f" const b = {button}; b.style.position = 'fixed';"
            " b.style.zIndex = 2147483000; b.style.left = '40px';"
            " b.style.width = '420px';"
            " b.style.top = '0px'; b.style.top = (innerHeight - 170"
            " - b.getBoundingClientRect().bottom) + 'px'; })(); true",
        )
        self.value(dialog, f"{button}.click(); true")
        listbox = "document.querySelector('.steed-list.shown')"
        self.wait_for(
            lambda: self.value(
                dialog, f"{listbox} && getComputedStyle({listbox}).opacity === '1'"
            )
        )
        box, anchor = self.value(
            dialog,
            f"[{listbox}, {button}].map(e => {{ const r = e.getBoundingClientRect();"
            " return [r.left, r.top, r.right, r.bottom]; })",
        )
        self.assertGreaterEqual(box[1], anchor[3])  # Below the button.
        self.assertEqual(
            self.value(dialog, f"{listbox}.querySelectorAll('[role=option]').length"),
            3,
        )
        # Each row's empty right side: the stripes under it never show.
        rows = self.value(
            dialog,
            f"[...{listbox}.querySelectorAll('[role=option]')].map(r =>"
            " { const b = r.getBoundingClientRect(); return (b.top + b.bottom) / 2; })",
        )
        view = dialog.surface.view
        image = view.grab().toImage()
        scale = image.width() / view.width()
        for y in rows:
            shades = [
                QColor(image.pixel(round(x * scale), round(y * scale))).lightness()
                for x in range(round(box[2]) - 60, round(box[2]) - 16)
            ]
            self.assertLessEqual(max(shades) - min(shades), 10, (y, shades))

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
