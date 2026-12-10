"""What every agent permission prompt shares (browser.agents.approvals.permission_prompt): a
question for a title, Allow (the main button) then Deny (the default, for
Enter), the exact terms behind Show details, and no jargon."""

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton

JARGON = (
    "website handlers",
    "handoff",
    "private network addresses",
    "addresses on your own network",
    "task journal",
    "operations and",
    "hidden site tokens",
)


def check_prompt(test, dialog, *, details_open=False):
    test.assertTrue(dialog.windowTitle().endswith("?"), dialog.windowTitle())
    buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
    allow, deny = buttons.get("Allow"), buttons.get("Deny")
    test.assertIsNotNone(allow, list(buttons))
    test.assertIsNotNone(deny, list(buttons))
    test.assertTrue(allow.property("primary"))
    test.assertTrue(deny.isDefault())
    test.assertFalse(allow.isDefault() or allow.autoDefault())
    (row,) = [r for r in dialog.findChildren(QHBoxLayout) if r.indexOf(allow) >= 0]
    test.assertLess(row.indexOf(allow), row.indexOf(deny))
    toggle = buttons.get("Hide details" if details_open else "Show details")
    test.assertIsNotNone(toggle, list(buttons))
    test.assertEqual(toggle.details_box.isHidden(), not details_open)
    text = " ".join(label.text() for label in dialog.findChildren(QLabel)).lower()
    for words in JARGON:
        test.assertNotIn(words, text)
    return allow, deny
