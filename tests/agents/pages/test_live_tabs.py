"""Actual-page handoff, normal scripts and immediate, irreversible Take Back."""

import json
import unittest
import unittest.mock

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRect, Qt, QUrl
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWebEngineCore import QWebEngineSettings

from agents.tasks import test_task_profiles as fixtures
from browser.agents.gateway.agent_tools import json_value
from browser.agents.pages.page_inspector import PageInspectionError
from browser.agents.tasks.task_client import TaskClient
from browser.agents.tasks.task_policy import TaskPermissionError, TaskScope
from browser.window.browser_window import BrowserWindow

HTML = """<html><title>Live fixture</title><body>
<h1>Current live document</h1><input id="field" aria-label="Message" value="PRIVATE_VALUE">
<input type="checkbox" aria-label="Confirm"><form id="login"><input type="password" value="PASSWORD_VALUE"></form>
<button type="button" id="action" onclick="window.clicked++; document.title='Clicked'; fetch('/background', {method:'POST',body:'live'})">Run action</button>
<form action="/submitted" method="post" onsubmit="event.preventDefault(); window.sent++; document.title='Submitted'">
<button id="send">Send</button></form>
<div role="button" aria-label="Custom">Custom</div><canvas></canvas><img alt="Picture">
<div id="shadow"></div>
<script>window.ticks=0; window.clicked=0; window.sent=0;
setInterval(()=>window.ticks++, 20);
document.querySelector('#shadow').attachShadow({mode:'open'}).innerHTML='<p>Shadow content</p>';
</script></body></html>"""


# httpbin.org/forms/post, the form the ai reviewer had Claude Code fill.
PIZZA = """<html><title>Pizza order</title><body>
<form action="/order" method="post" onsubmit="event.preventDefault(); window.sent++">
<p><label>Customer name: <input name="custname"></label></p>
<p><label>Telephone: <input type="tel" name="custtel"></label></p>
<p><label>E-mail address: <input type="email" name="custemail"></label></p>
<fieldset><legend>Pizza Size</legend>
<p><label><input type="radio" name="size" value="small"> Small</label></p>
<p><label><input type="radio" name="size" value="medium"> Medium</label></p>
<p><label><input type="radio" name="size" value="large"> Large</label></p>
</fieldset><fieldset><legend>Pizza Toppings</legend>
<p><label><input type="checkbox" name="topping" value="bacon"> Bacon</label></p>
<p><label><input type="checkbox" name="topping" value="cheese"> Extra Cheese</label></p>
<p><label><input type="checkbox" name="topping" value="onion"> Onion</label></p>
<p><label><input type="checkbox" name="topping" value="mushroom"> Mushroom</label></p>
</fieldset>
<p><label>Preferred delivery time: <input type="time" name="delivery"></label></p>
<p><label>Delivery instructions: <textarea name="comments"></textarea></label></p>
<p><button>Submit order</button></p></form>
<script>window.sent = 0;</script></body></html>"""
VALUES = (
    "JSON.stringify([...document.forms[0].elements].filter(e => e.name)"
    ".map(e => ['radio', 'checkbox'].includes(e.type) ? e.checked : e.value))"
)


class LiveTabsTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskProfileTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskProfileTests.tearDownClass.__func__)
    setUp = fixtures.TaskProfileTests.setUp
    tearDown = fixtures.TaskProfileTests.tearDown
    wait_for = fixtures.TaskProfileTests.wait_for
    command = fixtures.TaskProfileTests.command

    def window(self, profile="work"):
        window = BrowserWindow()
        self.windows.append(window)
        window._switch_to_profile(profile)
        window.show()
        self.page_fixtures["/live"] = HTML.encode()
        view = window.tabs[window.current_tab_index]
        loaded = []
        view.loadFinished.connect(loaded.append)
        view.setUrl(QUrl(self.origin + "/live"))
        self.wait_for(lambda: loaded and view.title() == "Live fixture")
        view.original_policy = view.focusPolicy()
        return window, view

    def task(self):
        return self.command(
            "task.create", objective="Collaborate on the live page"
        ).task_id

    def share(self, window, task=None):
        task = task or self.task()
        grant = window.delegate_tabs(task)
        if grant.status == "requested":
            self.service.approve_grant(task, grant.grant_id)
        session = self.service.backend.live_session(
            window.tabs[window.current_tab_index]
        )
        self.assertIsNotNone(session)
        return task, grant, session

    def value(self, page, expression):
        values = []
        page.runJavaScript(expression, values.append)
        self.wait_for(lambda: bool(values))
        return values[0]

    def inspect(self, task, session):
        return self.command("page.inspect", task_id=task, session_id=session)

    def act(self, task, session, snapshot, target, operation="activate", **extra):
        return self.command(
            "page.act",
            task_id=task,
            session_id=session,
            snapshot_id=snapshot.snapshot_id,
            target_id=target.target_id,
            operation=operation,
            **extra,
        )

    def pizza(self):
        """The pizza form in a shared tab: (window, view, task, its client,
        session, call)."""
        window, view = self.window()
        self.page_fixtures["/pizza"] = PIZZA.encode()
        view.setUrl(QUrl(self.origin + "/pizza"))
        self.wait_for(
            lambda: view.title() == "Pizza order" and not view.page().isLoading()
        )
        task, _, session = self.share(window)
        client = self.service.client(task)

        def call(name, **arguments):
            future = client.submit(name, **arguments)
            self.wait_for(future.done)
            return future.result()

        return view, session, call

    @staticmethod
    def targets(snapshot):
        """Label -> target id, from page.inspect's compact lines."""
        import re

        lines = snapshot["frames"][0]["targets"].splitlines()
        return {
            match[2]: match[1]
            for match in (re.match(r'\[(\w+)\] \w+ "([^"]*)"', line) for line in lines)
            if match
        }

    def order(self, ids, labels):
        """The reviewer's order: name, phone, email, medium, cheese and
        mushroom, 19:00, ring the bell."""
        texts = {
            "Customer name:": "Test Person",
            "Telephone:": "555-0100",
            "E-mail address:": "test@example.com",
            "Preferred delivery time:": "19:00",
            "Delivery instructions:": "ring the bell",
        }
        return [
            {"target_id": ids[label], "operation": "enter", "text": texts[label]}
            if label in texts
            else {"target_id": ids[label], "operation": "activate"}
            for label in labels
        ]

    def test_a_form_is_filled_in_one_call_and_never_sent(self):
        # Claude Code filled the 8 fields of httpbin's pizza form with 17
        # calls (each act made its snapshot stale, so it inspected again),
        # 558k tokens for one form.
        view, session, call = self.pizza()
        snapshot = call("page.inspect", session_id=session)
        ids = self.targets(snapshot)
        fields = self.order(
            ids,
            (
                "Customer name:",
                "Telephone:",
                "E-mail address:",
                "Medium",
                "Extra Cheese",
                "Mushroom",
                "Preferred delivery time:",
                "Delivery instructions:",
            ),
        )
        result = call(
            "page.fill",
            session_id=session,
            snapshot_id=snapshot["snapshot_id"],
            fields=fields,
        )
        self.assertEqual(result["filled"], 8)
        self.assertEqual(result["not_filled"], [])
        self.assertFalse(result["sent"])
        self.assertTrue(all(f["status"] == "applied" for f in result["fields"]))
        self.assertEqual(
            json.loads(self.value(view.page(), VALUES)),
            [
                "Test Person",
                "555-0100",
                "test@example.com",
                False,
                True,
                False,
                False,
                True,
                False,
                True,
                "19:00",
                "ring the bell",
            ],
        )
        self.assertEqual(self.value(view.page(), "window.sent"), 0)
        # Each field is journalled as page.act's are.
        finished = [
            e
            for e in self.service.store.recent_events(self.service._sessions[session])
            if e.kind == "page.action_finished"
        ]
        self.assertEqual(len(finished), 8)

    def test_filling_a_form_takes_two_calls_instead_of_two_per_field(self):
        # What the agent gets back, the old way (act, then inspect again,
        # per field) and with page.fill (inspect, fill).
        view, session, call = self.pizza()
        snapshot = call("page.inspect", session_id=session)
        inspected = len(json.dumps(json_value(snapshot)))
        ids = self.targets(snapshot)
        first, *rest = self.order(
            ids, ("Customer name:", "Telephone:", "E-mail address:", "Medium")
        )
        acted = call(
            "page.act",
            session_id=session,
            snapshot_id=snapshot["snapshot_id"],
            operation=first["operation"],
            target_id=first["target_id"],
            text=first["text"],
        )
        acted = len(json.dumps(json_value(acted)))
        with self.assertRaises(PageInspectionError):  # Why it took 17 calls.
            call(
                "page.act",
                session_id=session,
                snapshot_id=snapshot["snapshot_id"],
                **rest[0],
            )
        snapshot = call("page.inspect", session_id=session)
        ids = self.targets(snapshot)
        fields = self.order(
            ids,
            (
                "Telephone:",
                "E-mail address:",
                "Medium",
                "Extra Cheese",
                "Mushroom",
                "Preferred delivery time:",
                "Delivery instructions:",
            ),
        )
        filled = call(
            "page.fill",
            session_id=session,
            snapshot_id=snapshot["snapshot_id"],
            fields=fields,
        )
        self.assertEqual(filled["filled"], 7)
        filled = len(json.dumps(json_value(filled)))
        count = 8
        old_calls, old_bytes = 1 + 2 * count, inspected * (count + 1) + acted * count
        new_calls, new_bytes = 2, inspected + filled
        self.assertLess(new_calls * 8, old_calls)
        self.assertLess(new_bytes * 3, old_bytes)

    def test_one_fill_ticks_a_sites_own_switch_and_sends_where_the_person_lets_it(
        self,
    ):
        # Round 15: fill several fields, choose options, tick boxes and send
        # in one call, each still checked as page.act and page.submit check
        # it: in a tab handed over without Send forms the person presses.
        switch = (
            "const p = document.createElement('p'); p.innerHTML = '<span "
            'role="switch" tabindex="0" aria-checked="false" aria-label='
            '"Contactless delivery">Contactless</span>\'; document.forms[0]'
            ".insertBefore(p, document.forms[0].lastElementChild); p.firstChild"
            ".addEventListener('click', e => e.target.setAttribute('aria-checked',"
            " 'true')); true"
        )
        labels = ("Customer name:", "Large", "Mushroom")
        for send_forms in (True, False):
            with self.subTest(send_forms=send_forms):
                window, view = self.window()
                self.page_fixtures["/pizza"] = PIZZA.encode()
                view.setUrl(QUrl(self.origin + "/pizza"))
                self.wait_for(
                    lambda view=view: (
                        view.title() == "Pizza order" and not view.page().isLoading()
                    )
                )
                self.value(view.page(), switch)
                task = self.task()
                grant = window.delegate_tabs(task, send_forms=send_forms)
                if grant.status == "requested":
                    self.service.approve_grant(task, grant.grant_id)
                session = self.service.backend.live_session(view)
                client = self.service.client(task)

                def call(name, client=client, **arguments):
                    future = client.submit(name, **arguments)
                    self.wait_for(future.done)
                    return future.result()

                snapshot = call("page.inspect", session_id=session)
                ids = self.targets(snapshot)
                fields = self.order(ids, labels)
                toggle = {
                    "target_id": ids["Contactless delivery"],
                    "operation": "activate",
                }
                result = call(
                    "page.fill",
                    session_id=session,
                    snapshot_id=snapshot["snapshot_id"],
                    fields=[*fields, toggle] if send_forms else fields,
                    submit=ids["Submit order"],
                )
                self.assertEqual(result["filled"], 4 if send_forms else 3)
                values = json.loads(self.value(view.page(), VALUES))
                self.assertEqual(
                    (values[0], values[5], values[9]), ("Test Person", True, True)
                )
                if send_forms:
                    self.assertTrue(result["sent"])
                    self.assertEqual(result["submit"]["status"], "dispatched")
                    self.assertEqual(
                        self.value(
                            view.page(),
                            "document.querySelector('[role=switch]')"
                            ".getAttribute('aria-checked')",
                        ),
                        "true",
                    )
                    self.assertEqual(self.value(view.page(), "window.sent"), 1)
                    continue
                # The person presses it: nothing sent, and the answer says how
                # to hand it to them, with the button as it is now.
                self.assertFalse(result["sent"])
                self.assertEqual(
                    (result["submit"]["status"], result["submit"]["error"]),
                    ("refused", "action_out_of_scope"),
                )
                self.assertIn("browser.ask_person", result["next"])
                self.assertEqual(self.value(view.page(), "window.sent"), 0)
                button = self.service.backend.inspector.described(
                    session,
                    result["submit"]["snapshot_id"],
                    result["submit"]["target_id"],
                )
                self.assertEqual(button.label, "Submit order")
                fresh = call("page.inspect", session_id=session)
                # A site's own switch is a click, as a button is: theirs too.
                ticked = call(
                    "page.fill",
                    session_id=session,
                    snapshot_id=fresh["snapshot_id"],
                    fields=[
                        {
                            "target_id": self.targets(fresh)["Contactless delivery"],
                            "operation": "activate",
                        }
                    ],
                )
                self.assertEqual(ticked["filled"], 0)
                self.assertEqual(ticked["fields"][0]["error"], "action_out_of_scope")

    def test_fill_presses_no_buttons_and_stops_where_the_page_changed(self):
        view, session, call = self.pizza()
        snapshot = call("page.inspect", session_id=session)
        ids = self.targets(snapshot)
        for wrong in (
            {"target_id": ids["Submit order"], "operation": "activate"},
            {"target_id": ids["Medium"], "operation": "enter", "text": "x"},
        ):
            with self.assertRaises(PageInspectionError) as refused:
                call(
                    "page.fill",
                    session_id=session,
                    snapshot_id=snapshot["snapshot_id"],
                    fields=[
                        {
                            "target_id": ids["Customer name:"],
                            "operation": "enter",
                            "text": "A",
                        },
                        wrong,
                    ],
                )
            self.assertEqual(refused.exception.code, "control_unsupported")
        self.assertEqual(json.loads(self.value(view.page(), VALUES))[0], "")
        # The page drops a field once the first is filled: the fill stops
        # there and says which were left, rather than typing somewhere else.
        self.value(
            view.page(),
            "document.forms[0].custname.addEventListener('input', () => "
            "document.forms[0].custtel.closest('p').remove()); true",
        )
        result = call(
            "page.fill",
            session_id=session,
            snapshot_id=snapshot["snapshot_id"],
            fields=self.order(ids, ("Customer name:", "Telephone:", "E-mail address:")),
        )
        self.assertEqual(result["filled"], 1)
        self.assertEqual(
            result["not_filled"], [ids["Telephone:"], ids["E-mail address:"]]
        )
        self.assertEqual(result["fields"][1]["error"], "stale_snapshot")
        self.assertEqual(self.value(view.page(), "window.sent"), 0)

    def test_buttons_near_a_filled_password_or_card_are_left_to_you(self):
        window, view = self.window()
        self.value(
            view.page(),
            """const box = document.createElement('div');
            box.innerHTML = '<input id="pw" type="password">' +
                '<div role="button" aria-label="Sign in" onclick="window.sent++">Go</div>';
            document.body.append(box); true;""",
        )
        task, _, session = self.share(window)

        def press():
            snapshot = self.inspect(task, session)
            target = next(
                t for f in snapshot.frames for t in f.targets if t.label == "Sign in"
            )
            self.act(task, session, snapshot, target)

        press()  # Empty: an ordinary button.
        self.wait_for(lambda: self.value(view.page(), "window.sent") == 1)
        # A reveal toggle that made it plain text does not change what it is.
        self.value(
            view.page(),
            "pw.value = 'typed by you'; pw.setAttribute('type', 'text'); "
            "pw.setAttribute('type', 'password'); true",
        )
        with self.assertRaises(PageInspectionError) as raised:
            press()
        self.assertEqual(raised.exception.code, "sensitive_form_unsupported")
        self.assertEqual(self.value(view.page(), "window.sent"), 1)

    def test_live_changed_form_help_and_errors_require_fresh_target_references(self):
        window, view = self.window()
        self.value(
            view.page(),
            """document.querySelector('#field').setAttribute('aria-describedby','hint');
            document.querySelector('#field').setAttribute('aria-invalid','true');
            document.querySelector('#field').setAttribute('aria-errormessage','error');
            const help = document.createElement('div'); help.id='help';
            help.innerHTML='<p id="hint">Original help</p><p id="error">Original error</p>';
            document.body.append(help); true;""",
        )
        task, _, session = self.share(window)
        for mutation in (
            "document.querySelector('#hint').textContent='New help'",
            "document.querySelector('#error').textContent='New error'",
            "document.querySelector('#help').hidden=true",
        ):
            snapshot = self.inspect(task, session)
            field = next(t for t in snapshot.frames[0].targets if t.label == "Message")
            self.value(view.page(), mutation + "; true")
            with self.assertRaises(PageInspectionError) as error:
                self.command(
                    "page.target",
                    task_id=task,
                    session_id=session,
                    snapshot_id=snapshot.snapshot_id,
                    target_id=field.target_id,
                )
            self.assertEqual(error.exception.code, "stale_snapshot")
        fresh = self.inspect(task, session)
        field = next(t for t in fresh.frames[0].targets if t.label == "Message")
        self.assertEqual(field.description, "")
        self.assertEqual(field.error_message, "")
        self.assertEqual(
            self.value(view.page(), "document.querySelector('#field').value"),
            "PRIVATE_VALUE",
        )

    def test_live_oversized_referenced_help_reports_unavailable_target_context(self):
        window, view = self.window()
        self.value(
            view.page(),
            """document.querySelector('#action').setAttribute('aria-describedby','help');
            const help = document.createElement('p'); help.id='help';
            help.textContent='a'.repeat(66000); document.body.append(help); true;""",
        )
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        self.assertEqual(target.operations, ())
        self.assertIn("live_target_context_limit", target.constraints)
        self.assertIn("live_target_context_limit", snapshot.limitations)
        with self.assertRaises(PageInspectionError):
            self.act(task, session, snapshot, target)
        self.assertEqual(self.value(view.page(), "window.clicked"), 0)

    def test_live_unrelated_changes_preserve_targets_with_form_metadata(self):
        window, view = self.window()
        self.value(
            view.page(),
            """document.querySelector('#action').setAttribute('aria-describedby','help');
            const help = document.createElement('p'); help.id='help'; help.textContent='Action help';
            document.body.append(help); true;""",
        )
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        self.assertEqual(target.description, "Action help")
        self.value(
            view.page(),
            "document.querySelector('h1').textContent='Unrelated clock'; true",
        )
        result = self.act(task, session, snapshot, target)
        self.assertEqual(result.status, "dispatched")
        self.wait_for(lambda: self.value(view.page(), "window.clicked") == 1)

    def test_give_tab_control_asks_in_a_titled_steed_dialog(self):
        from PyQt6.QtWidgets import QDialog

        from browser.agents.access.tab_control import TabControlDialog
        from browser.surfaces.html_dialog import HtmlSettingsDialog

        window, view = self.window()
        task = self.task()
        window.agent_sidebar_action.trigger()
        sidebar = window.agent_sidebar
        sidebar._task_id = task
        sidebar._state = dict(sidebar.state, can_delegate=True, agent_name="Codex")
        dialog = sidebar.delegate_tabs()
        self.assertIsInstance(dialog, TabControlDialog)
        # Not chosen before: the safe choice comes first and is chosen.
        self.assertIsNone(window.config.get("agent_tab_buttons"))
        self.assertEqual(dialog.sending.itemData(0), "ask")
        self.assertEqual(dialog.sending.currentData(), "ask")
        self.assertIn(
            "You press buttons and send forms yourself", dialog.summary.text()
        )
        self.assertIsInstance(dialog, HtmlSettingsDialog)  # Steed's own look.
        self.assertIsNotNone(dialog.presentation_host())
        self.assertEqual(dialog.windowTitle(), "Let Codex use your tabs?")
        self.assertEqual(dialog.which.itemText(0), "This tab: Live fixture")
        # Plain words first; the exact permission is a click away.
        summary = dialog.summary.text()
        self.assertIn("Codex can see and read this page", summary)
        self.assertIn("127.0.0.1", summary)
        for jargon in ("Profile:", "handlers", "hidden", "private network"):
            self.assertNotIn(jargon, summary)
        self.assertFalse(dialog.details.isVisibleTo(dialog))
        dialog.more.click()
        self.assertTrue(dialog.details.isVisibleTo(dialog))
        self.assertIn("Where: your work profile", dialog.details.text())
        # Giving control here is the approval: no second screen.
        dialog.give_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(
            [g.status for g in self.service.store.grants(task)], ["approved"]
        )
        self.assertIsNotNone(self.service.backend.live_session(view))
        self.app.processEvents()
        self.assertIsNone(self.registry.task_approvals.dialog)

    def test_give_tab_control_on_new_tab_offers_your_last_website_tab(self):
        # The everyday reviewer, on New Tab: "follow links on newtab", then
        # Give control failed with "Provide an exact origin without
        # credentials or a path".
        from PyQt6.QtWidgets import QDialog

        from browser.agents.access.tab_control import TabControlDialog

        window, view = self.window()
        task = self.task()
        blank = window._new_tab(return_tab=True)
        window._switch_tab(window.tabs.index(blank))
        self.assertIsNot(window.tabs[window.current_tab_index], view)
        dialog = TabControlDialog(window, task, "Codex")
        self.assertEqual(
            dialog.which.itemText(0), "Your last website tab: Live fixture"
        )
        self.assertNotIn("newtab", dialog.summary.text())
        self.assertIn("127.0.0.1", dialog.summary.text())
        dialog.give_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertIsNotNone(self.service.backend.live_session(view))
        self.assertIsNone(self.service.backend.live_session(blank))

    def test_give_tab_control_with_no_website_open_says_open_one_first(self):
        from browser.agents.access.tab_control import TabControlDialog

        window = BrowserWindow()
        self.windows.append(window)
        window._switch_to_profile("work")
        window.show()
        task = self.task()
        dialog = TabControlDialog(window, task, "Codex")
        self.assertIn("Open a website first", dialog.summary.text())
        self.assertNotIn("newtab", dialog.summary.text())
        self.assertFalse(dialog.give_button.isEnabled())
        # Nothing to choose: the sentence and Close, no empty choices.
        for widget in (dialog.which, dialog.sending, dialog.give_button):
            self.assertFalse(widget.isVisibleTo(dialog))
        self.assertEqual(dialog.cancel_button.text(), "Close")
        self.assertEqual(self.service.store.grants(task), [])

    def test_tab_control_never_shows_a_developers_message(self):
        from browser.agents.access.tab_control import TabControlDialog

        window, view = self.window()
        dialog = TabControlDialog(window, self.task(), "Codex")
        for message in (
            "Provide an exact origin without credentials or a path",
            "Resolve this task's pending permission request first",
            "Live delegation requires a browser window",
        ):
            dialog.failed(ValueError(message))
            text = dialog.error.text()
            for jargon in ("origin", "task", "delegat", "credentials"):
                self.assertNotIn(jargon, text.lower())
            self.assertTrue(text)

    def open_give_control(self, window, task):
        window.agent_sidebar_action.trigger()
        sidebar = window.agent_sidebar
        sidebar._task_id = task
        sidebar._state = dict(sidebar.state, can_delegate=True, agent_name="Codex")
        return sidebar.delegate_tabs()

    def ask_to_read(self, task):
        """The agent's own question, as Claude Code asked to open bestbuy.ca."""
        return self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "private",
                "allow_private_network": True,
                "actions": ["read", "navigate"],
            },
        )

    def test_an_agents_question_waits_while_give_tab_control_is_open(self):
        # The everyday reviewer: Claude Code's "open www.bestbuy.ca?" was
        # drawn into the Give control box, both sets of buttons showing.
        window, view = self.window()
        task = self.task()
        mine = self.open_give_control(window, task)
        queue = self.registry.task_approvals
        self.ask_to_read(task)
        for _ in range(5):
            self.app.processEvents()
        self.assertIsNone(queue.dialog)
        self.assertTrue(mine.isVisible())
        mine.cancel_button.click()
        self.wait_for(lambda: queue.dialog is not None and queue.dialog.isVisible())
        self.assertIn("Let", queue.dialog.windowTitle())

    def test_give_tab_control_puts_an_open_question_aside_until_it_closes(self):
        window, view = self.window()
        task = self.task()
        queue = self.registry.task_approvals
        self.ask_to_read(task)
        self.wait_for(lambda: queue.dialog is not None and queue.dialog.isVisible())
        asked = queue.dialog
        mine = self.open_give_control(window, task)
        self.assertTrue(mine.isVisible())
        self.assertFalse(asked.isVisible())
        mine.cancel_button.click()
        self.wait_for(asked.isVisible)
        self.assertIs(queue.dialog, asked)

    def test_always_ask_keeps_every_button_and_form_yours(self):
        from browser.agents.access import access_levels
        from browser.agents.access.tab_control import TabControlDialog

        window, view = self.window()
        window.config.set("agent_tab_buttons", "send")
        access_levels.set_agent_mode(window.config, "ask")
        dialog = TabControlDialog(window, self.task(), "Codex")
        self.assertEqual(
            [dialog.sending.itemData(i) for i in range(dialog.sending.count())],
            ["ask"],
        )
        self.assertIn("Always ask", dialog.sending_label.text())
        self.assertIn(
            "You press buttons and send forms yourself", dialog.summary.text()
        )
        access_levels.set_agent_mode(window.config, "public")
        dialog = TabControlDialog(window, self.task(), "Codex")
        self.assertEqual(dialog.sending.currentData(), "send")

    def test_you_can_keep_pressing_buttons_and_sending_forms_for_yourself(self):
        from browser.agents.access.tab_control import TabControlDialog

        window, view = self.window()
        task = self.task()
        dialog = TabControlDialog(window, task, "Codex")
        self.assertEqual(dialog.sending.currentData(), "ask")
        self.assertIn(
            "You press buttons and send forms yourself", dialog.summary.text()
        )
        self.assertNotIn("Send forms", dialog.details.text())
        dialog.give_button.click()
        self.assertEqual(window.config.get("agent_tab_buttons"), "ask")
        session = self.service.backend.live_session(view)
        (grant,) = self.service.store.grants(task)
        self.assertNotIn("submit", grant.scope["actions"])
        self.assertNotIn("computer", grant.scope["actions"])
        self.assertIn("edit", grant.scope["actions"])
        # The menu, the sentence and the banner say it in the same words
        # (round 8: "Ask me to press…" above "you press any button…").
        self.assertEqual(
            dialog.sending.currentText(), "You press buttons and send forms yourself"
        )
        self.assertIn(
            "You press buttons and send forms yourself", window.live_label.text()
        )
        self.assertNotIn("Ask me", dialog.sending.currentText())
        (tab,) = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertFalse(tab["may_press_buttons"])
        # It fills in the form…
        snapshot = self.inspect(task, session)
        field = next(t for t in snapshot.frames[0].targets if t.label == "Message")
        self.act(task, session, snapshot, field, operation="enter", text="Hello")
        self.wait_for(
            lambda: (
                self.value(view.page(), "document.querySelector('#field').value")
                == "Hello"
            )
        )
        # …but pressing a button or sending the form is left to you.
        snapshot = self.inspect(task, session)
        for label in ("Run action", "Send"):
            target = next(t for t in snapshot.frames[0].targets if t.label == label)
            with self.assertRaises(TaskPermissionError) as refused:
                self.act(task, session, snapshot, target)
            self.assertEqual(refused.exception.code, "action_out_of_scope")
        self.assertEqual(self.value(view.page(), "window.clicked + window.sent"), 0)
        # It can hand the button to you instead.
        receipt = self.command(
            "browser.ask_person",
            task_id=task,
            session_id=session,
            request_id="send-it",
            reason="confirm",
            message="Check the order and press Send",
            snapshot_id=snapshot.snapshot_id,
            target_id=target.target_id,
        )
        self.assertEqual(receipt["state"], "waiting_for_person")
        # The next dialog offers your choice first, whichever it was.
        self.assertEqual(
            TabControlDialog(window, task, "Codex").sending.currentData(), "ask"
        )
        window.config.set("agent_tab_buttons", "send")
        self.assertEqual(
            TabControlDialog(window, task, "Codex").sending.currentData(), "send"
        )

    def test_a_tab_you_handed_over_is_read_without_asking_again(self):
        # Right after Give tab control on the pizza form (buttons and forms:
        # ask me), Claude Code read the tab and Steed asked "Let Claude Code
        # read this page?" again.
        window, view = self.window()
        self.page_fixtures["/pizza"] = PIZZA.encode()
        view.setUrl(QUrl(self.origin + "/pizza"))
        self.wait_for(
            lambda: view.title() == "Pizza order" and not view.page().isLoading()
        )
        task = self.task()
        grant = window.delegate_tabs(task, send_forms=False)
        self.service.approve_grant(task, grant.grant_id)
        client = self.service.client(task)

        def call(name, **arguments):
            future = client.submit(name, **arguments)
            self.wait_for(future.done)
            return future.result()

        first = call("browser.read_tab", request_id="r1")
        self.assertNotEqual(first["state"], "awaiting_approval")
        self.assertEqual(self.service.tab_reading.pending(task), [])
        self.wait_for(
            lambda: (
                call("browser.read_tab_status", request_id="r1")["state"] == "answered"
            )
        )
        text = call("browser.read_tab_status", request_id="r1")["text"]
        self.assertIn("Customer name", text)
        # A tab you didn't hand over still asks.
        other = window._new_tab(url=self.origin + "/live", return_tab=True)
        self.wait_for(
            lambda: other.title() == "Live fixture" and not other.page().isLoading()
        )
        self.assertIs(window.tabs[window.current_tab_index], other)
        second = call("browser.read_tab", request_id="r2")
        self.assertEqual(second["state"], "awaiting_approval")

    def test_the_banner_names_the_agent_not_a_task_id(self):
        window, _ = self.window()
        task, _, _ = self.share(window)
        text = window.live_label.text()
        self.assertEqual(
            text,
            "An agent is using this tab for “Collaborate on the live page”. "
            "You can keep browsing.",
        )
        self.assertNotIn(task[:8], text)
        # A chat from the sidebar is named by its agent.
        self.registry.agent_providers.agent_names[task] = "Codex"
        window._refresh_live_control()
        self.assertTrue(
            window.live_label.text().startswith("Codex is using this tab."),
        )

    def test_the_details_are_a_few_short_lines_without_counts(self):
        # Round 9 (ai): Show details was a dense block of eleven lines with
        # an oddly exact "102 actions". A few short lines, the time limit
        # the only number.
        from browser.agents.access.tab_control import details

        window, view = self.window()
        for send in (False, True):
            with self.subTest(send_forms=send):
                text = details("work", [view], send)
                lines = text.splitlines()
                self.assertLessEqual(len(lines), 7)
                self.assertNotRegex(text, r"\d+ actions")
                self.assertNotIn("•", text)
                self.assertIn("after 10 minutes", text)
                self.assertIn("press Take back tab at its top", text)
                self.assertIn("Where: your work profile", text)
                for line in lines:
                    self.assertLessEqual(len(line.split()), 30, line)
        self.assertIn(
            "can't press buttons or send forms", details("work", [view], False)
        )
        self.assertIn("press buttons, send forms", details("work", [view], True))

    def test_handing_a_tab_over_never_moves_the_page(self):
        # Round 9 (everyday): the banner pushed the page down when a tab was
        # handed over, so the page jumped under the pointer. Over the top of
        # the page it covered a site's header (Wikipedia's Donate: walk,
        # round 10). A small pill over the foot of the page, in the middle,
        # with Take Back, as Claude in Chrome shows it.
        from browser.window.browser_window import LIVE_BAR_WIDTH

        window, view = self.window()
        area = window.tab_container

        def where():
            self.app.processEvents()
            return (
                QRect(view.mapTo(window, QPoint(0, 0)), view.size()),
                QRect(area.mapTo(window, QPoint(0, 0)), area.size()),
            )

        before = where()
        self.share(window)
        self.assertTrue(window.live_bar.isVisible())
        self.assertEqual(where(), before)
        page = before[1]
        bar = window.live_bar.geometry()
        self.assertTrue(page.contains(bar), (page, bar))
        self.assertLess(page.bottom() - bar.bottom(), 20)
        self.assertGreater(bar.top() - page.top(), page.height() // 2)
        self.assertLessEqual(abs(bar.center().x() - page.center().x()), 2)
        self.assertGreaterEqual(bar.height(), window.take_back_button.height())
        self.assertLessEqual(bar.width(), LIVE_BAR_WIDTH)
        # A note from Steed shows above it, not over Take Back.
        window.status_bar.hide()
        window.status_bar.showMessage("Saved.", 3000)
        note = window.status_overlay.label.geometry()
        self.assertLessEqual(note.bottom(), bar.top())
        # Round 10 (ai): "Take Back" alone read as jargon; it says what comes
        # back, and its tip what happens to the agent.
        self.assertEqual(window.take_back_button.text(), "Take back tab")
        self.assertEqual(
            window.take_back_button.toolTip(),
            "Your tab comes back to you and the agent stops using it. The chat "
            "goes on.",
        )
        # A sidebar opening narrows the pages: the banner follows.
        window.resize(window.width() - 200, window.height())
        self.wait_for(
            lambda: (
                abs(
                    window.live_bar.geometry().center().x()
                    - QRect(area.mapTo(window, QPoint(0, 0)), area.size()).center().x()
                )
                <= 2
            )
        )
        window.take_back_button.click()
        self.assertFalse(window.live_bar.isVisible())
        self.assertEqual(where()[0].topLeft(), before[0].topLeft())

    def test_the_palette_gives_and_takes_back_the_tab_in_front(self):
        # Walk r10a: ">give tab" in the command palette found nothing.
        from browser.agents.chat.agent_sidebar import AgentSidebar
        from browser.menus.command_palette import menu_commands

        window, view = self.window()

        def commands():
            return {
                text: action for _, text, action in menu_commands(window._layout_menus)
            }

        found = commands()
        self.assertIn("Give tab control…", found)
        self.assertNotIn("Take back tab", found)  # Nothing to take back yet.
        chat = self.task()
        with (
            unittest.mock.patch.object(AgentSidebar, "start_chat") as start,
            unittest.mock.patch.object(AgentSidebar, "delegate_tabs") as give,
        ):
            # A new chat, still connecting.
            start.side_effect = lambda *_: (
                window.agent_sidebar.select_task(chat) or chat
            )
            found["Give tab control…"].trigger()
            self.assertIsNotNone(window.agent_sidebar)  # Shown, with a chat.
            start.assert_called_once()
            give.assert_not_called()
            # Connected: it asks which tabs to give (walk r11a: nothing came).
            self.service.external_connection(chat, True)
            self.wait_for(lambda: give.called)
        give.assert_called_once()
        task, _, session = self.share(window)
        self.assertEqual(self.service.backend.live_session(view), session)
        take_back = commands()["Take back tab"]
        take_back.trigger()
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertNotIn("Take back tab", commands())

    def test_the_banner_says_when_the_agent_is_done_and_when_it_works_again(self):
        # Round 8 (ai): the banner stayed after the reply without saying why.
        # Control stays until Take Back; the banner says the agent is done.
        window, _ = self.window()
        task, _, _ = self.share(window)
        providers = self.registry.agent_providers
        providers.agent_names[task] = "Claude Code"
        state = {"state": "thinking", "queued": 0, "agent": "Claude Code"}
        with unittest.mock.patch.object(
            providers, "activity", lambda task_id: dict(state)
        ):
            window._refresh_live_control()
            self.assertTrue(
                window.live_label.text().startswith("Claude Code is using this tab")
            )
            state["state"] = "ready"
            providers.replied.emit(task)
            self.assertEqual(
                window.live_label.text(),
                "Claude Code is done · Take back tab, or ask it something else",
            )
            self.assertTrue(window.live_bar.isVisible())  # Still its tab.
            # Asked something else: it works again, and says so.
            state["state"] = "thinking"
            providers.changed.emit()
            self.assertTrue(
                window.live_label.text().startswith("Claude Code is using this tab")
            )
            state["state"] = "ready"
            providers.changed.emit()
            self.assertTrue(
                window.live_label.text().startswith("Claude Code is using this tab")
            )

    def test_the_agents_next_message_says_which_tabs_it_was_handed(self):
        # Round 8 (everyday): after Give tab control on the Guardian, the next
        # message carried no word of it; the agent opened a private window.
        from collections import deque
        from types import SimpleNamespace

        window, view = self.window()
        task, _, _ = self.share(window)
        providers = self.registry.agent_providers
        sent = []
        providers.chats[task] = {
            "driver": SimpleNamespace(send=lambda _id, text: sent.append(text)),
            "queue": deque(),
            "seen": set(),
            "current": None,
            "ready": True,
            "requests": {},
            "activity": "ready",
            "agent": "Claude Code",
            "agent_key": "claude",
        }

        def ask(text):
            message = self.service.messages.post_user(task, text)
            providers.chats[task]["current"] = None
            providers._send(task, message)
            return sent[-1]

        try:
            first = ask("Open the Science section on this site")
            self.assertTrue(first.startswith("[Steed: the person handed you control"))
            self.assertIn(f"Live fixture — {view.url().toString()}", first)
            self.assertIn("browser.tabs", first)
            self.assertIn("You may press buttons and send forms.", first)
            self.assertTrue(first.endswith("\n\nOpen the Science section on this site"))
            # Told once: the next message goes as typed.
            self.assertEqual(ask("And the top story?"), "And the top story?")
            # Taken back: it hears that too, once.
            window._take_back_tab(view)
            self.assertTrue(
                ask("Thanks").startswith("[Steed: the person took back the tabs")
            )
            self.assertEqual(ask("Bye"), "Bye")
            # Handed again keeping buttons for yourself: it's told to ask you.
            grant = window.delegate_tabs(task, send_forms=False)
            if grant.status == "requested":
                self.service.approve_grant(task, grant.grant_id)
            self.assertIn("browser.ask_person", ask("Fill it in"))
        finally:
            providers.chats.pop(task, None)

    def test_a_page_the_agent_opened_in_its_tab_reads_by_its_address(self):
        # Round 9 walk: the agent opened Horse_gait in the tab it was handed,
        # then browser.read_tab with that address was refused (page_not_shared).
        from browser.agents.tasks.agent_errors import AgentRequestError

        window, view = self.window()
        task, _, session = self.share(window)
        client = self.service.client(task)

        def call(name, **arguments):
            future = client.submit(name, **arguments)
            self.wait_for(future.done)
            return future.result()

        self.page_fixtures["/gait"] = (
            b"<meta charset=utf-8><title>Horse gait</title><p>A tolt is smooth.</p>"
        )
        gait = self.origin + "/gait"
        call("session.navigate", session_id=session, url=gait)
        self.wait_for(
            lambda: view.title() == "Horse gait" and not view.page().isLoading()
        )
        call("browser.read_tab", request_id="r1", url=gait)
        self.wait_for(
            lambda: (
                call("browser.read_tab_status", request_id="r1")["state"] == "answered"
            )
        )
        answer = call("browser.read_tab_status", request_id="r1")
        self.assertIn("A tolt is smooth.", answer["text"])
        self.assertEqual(self.service.tab_reading.pending(task), [])
        # A page it neither holds nor was sent is still not its to read.
        with self.assertRaises(AgentRequestError) as refused:
            call("browser.read_tab", request_id="r2", url=self.origin + "/elsewhere")
        self.assertEqual(refused.exception.code, "page_not_shared")

    def private_window(self, task, path="/private"):
        """A private window of the agent's own beside the tab it holds, on a
        local page (approved by hand: a private-network site asks).
        (grant_id, session_id)."""
        self.page_fixtures[path] = (
            b"<html><title>Private fixture</title><body>Read me</body></html>"
        )
        record = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "private",
                "allow_private_network": True,
                "actions": ["navigate", "inspect", "read", "attach", "live"],
            },
        )
        if record.status == "requested":
            self.service.approve_grant(task, record.grant_id)
        session = self.command(
            "session.open", task_id=task, profile="private"
        ).session_id
        self.command(
            "session.navigate", task_id=task, session_id=session, url=self.origin + path
        )
        self.wait_for(lambda: self.service.backend.inspect(session).load_success)
        return record.grant_id, session

    def title(self, task, session):
        return self.command("session.inspect", task_id=task, session_id=session).title

    def test_a_private_window_beside_your_tab_keeps_the_tab(self):
        # Round 8 (everyday): with the Guardian handed over, a private window
        # for theguardian.com ended the tab's access without a word. Rounds
        # 10-13: one popup asked instead, saying "The agent stops using your
        # tab". A chat now holds both, each with its own scope and limits.
        from PyQt6.QtWidgets import QLabel

        from browser.agents.access import access_levels
        from browser.agents.approvals.task_approval import TaskApprovalDialog

        self.assertEqual(
            access_levels.agent_mode(self.service.profiles.config), "public"
        )
        window, view = self.window()
        task, grant, tab = self.share(window)
        scope = {
            "origins": ["https://www.theguardian.com"],
            "profile": "private",
            "actions": ["navigate", "inspect", "read", "attach", "live"],
        }
        asked = self.command("grant.request", task_id=task, scope=scope)
        # Read public sites reads it without a popup; the tab stays the agent's.
        self.assertEqual(asked.status, "approved")
        self.assertEqual(self.service.backend.live_session(view), tab)
        self.assertEqual(self.service.live_tabs.granted(task), grant.grant_id)
        self.assertTrue(window.live_bar.isVisible())
        self.assertEqual(
            {g.grant_id: g.status for g in self.service.store.grants(task)},
            {grant.grant_id: "approved", asked.grant_id: "approved"},
        )
        # Where it does ask (Always ask), nothing says the tab comes back.
        dialog = TaskApprovalDialog(self.service, self.service.store.get(task), asked)
        try:
            said = " ".join(label.text() for label in dialog.findChildren(QLabel))
            self.assertNotIn("stops using", said)
        finally:
            dialog.deleteLater()
        # Both work, each under its own grant and its own limits.
        _, private = self.private_window(task)
        tabs = self.service._grants.slot(task, "tabs")[1]
        own = self.service._grants.slot(task, "private")[1]
        counted = own.operations
        self.assertEqual(self.title(task, tab), "Live fixture")
        self.assertEqual(own.operations, counted)
        self.assertEqual(self.title(task, private), "Private fixture")
        self.assertEqual(own.operations, counted + 1)
        self.assertGreater(tabs.operations, 0)
        self.assertEqual(self.service.backend.live_session(view), tab)
        # The agent is told it keeps the tabs with a private window beside.
        self.assertIn(
            "you keep the tabs", self.service.live_tabs.handover_note(task, set())
        )

    def test_other_signed_in_access_sits_beside_your_tab(self):
        # Rounds 12-14: access in your own profile took the place of the tabs
        # you handed over ("The agent stops using your tab"). Now it is a
        # grant of its own, beside them.
        from PyQt6.QtWidgets import QLabel

        from browser.agents.approvals.task_approval import TaskApprovalDialog

        window, view = self.window()
        task, grant, tab = self.share(window)
        scope = {
            "origins": ["https://example.org"],
            "profile": "existing:work",
            "actions": ["navigate", "inspect", "read", "attach"],
        }
        asked = self.command("grant.request", task_id=task, scope=scope)
        self.assertEqual(asked.status, "requested")
        self.assertEqual(asked.kind, "profile")
        dialog = TaskApprovalDialog(self.service, self.service.store.get(task), asked)
        try:
            said = " ".join(label.text() for label in dialog.findChildren(QLabel))
            self.assertNotIn("stops using", said)
        finally:
            dialog.deleteLater()
        self.service.approve_grant(task, asked.grant_id)
        self.assertEqual(self.service.backend.live_session(view), tab)
        self.assertEqual(
            {g.grant_id: (g.kind, g.status) for g in self.service.store.grants(task)},
            {
                grant.grant_id: ("tabs", "approved"),
                asked.grant_id: ("profile", "approved"),
            },
        )
        self.assertEqual(self.title(task, tab), "Live fixture")

    def test_each_of_a_chats_grants_is_revoked_on_its_own(self):
        window, view = self.window()
        task, grant, tab = self.share(window)
        private_id, private = self.private_window(task)
        # Revoking its private window closes that page; the tab stays the
        # agent's and the chat goes on.
        self.service.revoke_grant(task, private_id)
        self.assertNotIn(private, self.service._sessions)
        self.assertEqual(self.service.backend.live_session(view), tab)
        self.assertEqual(self.title(task, tab), "Live fixture")
        self.assertEqual(self.service.store.get(task).status, "running")
        # Revoking the tab's gives the tab back; the private window goes on.
        private_id, private = self.private_window(task, "/private-again")
        self.service.revoke_grant(task, grant.grant_id)
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertFalse(window.live_bar.isVisible())
        self.assertEqual(self.title(task, private), "Private fixture")
        self.assertEqual(self.service.store.get(task).status, "running")
        self.assertEqual(
            self.service.store.grant(task, grant.grant_id).status, "revoked"
        )
        # With nothing left, revoking cancels the task, as it always did.
        self.service.revoke_grant(task, private_id)
        self.assertEqual(self.service.store.get(task).status, "cancelled")

    def test_approvals_lists_both_grants_each_with_its_own_revoke(self):
        from browser.agents.approvals.task_dialog import TaskDialog

        window, view = self.window()
        task, grant, tab = self.share(window)
        private_id, private = self.private_window(task)
        dialog = TaskDialog(self.service)
        try:
            rows = {
                dialog.table.item(row, 2).text().split(" · ")[0]: row
                for row in range(dialog.table.rowCount())
                if dialog._rows[row][0].task_id == task
            }
            self.assertEqual(
                set(rows),
                {
                    "May use your tabs on 127.0.0.1",
                    "May read 127.0.0.1 in a private window",
                },
            )
            dialog.table.selectRow(rows["May read 127.0.0.1 in a private window"])
            self.assertEqual(dialog.selection()[1].grant_id, private_id)
            self.assertIn("Profile: private", dialog.details.toPlainText())
            dialog.perform("revoke")
            self.assertNotIn(private, self.service._sessions)
            self.assertEqual(self.service.backend.live_session(view), tab)
            dialog.refresh()
            (row,) = [
                row
                for row in range(dialog.table.rowCount())
                if dialog._rows[row][0].task_id == task
            ]
            self.assertEqual(dialog._rows[row][1].grant_id, grant.grant_id)
            self.assertTrue(
                dialog.table.item(row, 2)
                .text()
                .startswith("May use your tabs on 127.0.0.1 · ")
            )
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_take_back_expiry_and_pause_all_leave_the_private_window(self):
        window, view = self.window()
        task, _, _ = self.share(window)
        private_id, private = self.private_window(task)
        # Take back tab ends the tab's part only.
        window._take_back_tab(view)
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertEqual(self.title(task, private), "Private fixture")
        # The tab's time running out ends its grant alone.
        _, grant, _ = self.share(window, task)
        self.service._grants.slot(task, "tabs")[1].deadline = 0
        self.service._expire_grants()
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertEqual(
            self.service.store.grant(task, grant.grant_id).status, "expired"
        )
        self.assertEqual(self.service.store.grant(task, private_id).status, "approved")
        self.assertEqual(self.title(task, private), "Private fixture")
        # Pause All gives every tab back; the private window waits, and
        # works again once agents carry on.
        self.share(window, task)
        self.service.set_agents_paused(True)
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertIn(private, self.service._sessions)
        self.service.set_agents_paused(False)
        self.assertEqual(self.title(task, private), "Private fixture")

    def test_reading_sites_beside_your_tab_piles_up_no_refusals(self):
        # Rounds 12-13: holding your tab, an agent's private-window request
        # waited for a popup; asking for the next site meanwhile was refused
        # (grant_request_pending), and three refusals of one call in a reply
        # stop it (the runaway guard). Beside the tab, each is answered.
        import json

        from PyQt6.QtNetwork import QLocalSocket

        from browser.agents.gateway.agent_gateway import AgentGateway
        from browser.agents.providers.agent_providers import PASSING_REFUSALS

        window, _ = self.window()
        task, _, _ = self.share(window)
        gateway = AgentGateway(self.service, self.directory.name)
        socket = QLocalSocket()
        try:
            socket.connectToServer(gateway.socket_path)
            self.wait_for(
                lambda: socket.state() == QLocalSocket.LocalSocketState.ConnectedState
            )
            binding = gateway.bind_task(task)
            socket.write(
                json.dumps({"token": gateway.token, "task_binding": binding}).encode()
                + b"\n"
            )
            self.wait_for(socket.canReadLine)
            self.assertEqual(json.loads(bytes(socket.readLine())), {"connected": True})
            answered = []
            self.service.call_answered.connect(lambda *call: answered.append(call))
            sites = ("rei.com", "gearjunkie.com", "outdoorgearlab.com", "rei.ca")
            for number, site in enumerate(sites, 1):
                socket.write(
                    json.dumps(
                        {
                            "id": number,
                            "tool": "steed_grant_request",
                            "arguments": {
                                "scope": {
                                    "origins": ["https://" + site],
                                    "profile": "private",
                                    "actions": ["navigate", "inspect", "read", "live"],
                                }
                            },
                        }
                    ).encode()
                    + b"\n"
                )
                self.wait_for(socket.canReadLine)
                reply = json.loads(bytes(socket.readLine()))
                self.assertEqual(reply["result"]["status"], "approved", site)
            self.wait_for(lambda: len(answered) == len(sites))
            self.assertEqual(
                [code for _, _, code in answered if code not in PASSING_REFUSALS],
                ["", "", "", ""],
            )
        finally:
            socket.abort()
            gateway.close()

    def test_a_tab_handed_over_comes_with_steeds_first_look(self):
        # Asked by r15-pagetools: the agent's next message and browser.tabs
        # carry page.inspect's first-look summary of each tab handed over, so
        # it may skip its own first page.inspect.
        window, view = self.window()
        task, _, session = self.share(window)
        tabs = self.service._grants.slot(task, "tabs")[1]
        spent = tabs.operations
        self.wait_for(lambda: self.service.live_tabs.summary_of(view))
        summary = self.service.live_tabs.summary_of(view)
        self.assertIn("characters of text", summary)
        self.assertIn("button", summary)
        note = self.service.live_tabs.handover_note(task, set())
        self.assertIn(
            "— " + view.url().toString() + "\n  " + summary.splitlines()[0], note
        )
        (entry,) = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(entry["summary"], summary)
        # Steed's look costs the agent's grant nothing.
        self.assertEqual(tabs.operations, spent + 1)  # browser.tabs, not the look.
        # Once the page has changed since, there is no summary to give.
        self.service.backend.inspector.invalidate(session)
        self.assertEqual(self.service.live_tabs.summary_of(view), "")
        (entry,) = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertNotIn("summary", entry)

    def test_steeds_first_look_never_takes_the_place_of_the_agents_own(self):
        # A look of Steed's after the agent's would make the agent's targets
        # stale (it tried again while the agent's look had replaced its own).
        import time

        from browser.agents.pages.live_tabs import FIRST_LOOK_RETRY_MS, FIRST_LOOK_TRIES

        window, view = self.window()
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        until = time.monotonic() + FIRST_LOOK_RETRY_MS * FIRST_LOOK_TRIES / 1000 + 0.5
        self.wait_for(lambda: time.monotonic() > until)
        self.assertEqual(
            self.service.backend.latest_snapshot(session), snapshot.snapshot_id
        )
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        self.assertEqual(self.act(task, session, snapshot, target).status, "dispatched")

    def test_the_chat_says_why_a_tab_you_handed_over_is_yours_again(self):
        # Round 8 (everyday): the banner vanished without a word.
        from browser.agents.chat.conversation_health import latest_failure

        def said(task):
            card = latest_failure(self.service.store, task)
            return card and (card["title"], card["guidance"], card["action"])

        window, view = self.window()
        task, _, _ = self.share(window)
        self.assertIsNone(said(task))
        self.service._grants[task][1].deadline = 0
        self.service._expire_grants()
        self.assertEqual(
            said(task),
            (
                "The agent no longer has your tab",
                "Its time with your tab ran out. Give tab control… hands it "
                "over again.",
                None,  # Nothing to check: Dismiss only.
            ),
        )
        task, _, _ = self.share(window)
        window._take_back_tab(view)
        self.assertEqual(said(task)[0], "Your tab is yours again")
        task, _, _ = self.share(window)
        self.service.set_agents_paused(True)
        self.service.set_agents_paused(False)
        self.assertIn("Agents are paused", said(task)[1])
        task, _, _ = self.share(window)
        window._close_tab(window.tabs.index(view))
        self.wait_for(lambda: said(task) is not None)
        self.assertEqual(said(task)[1], "The tab was closed.")

    def test_approval_preserves_original_page_state_and_normal_scripts(self):
        window, view = self.window()
        page, profile, parent = view.page(), view.page().profile(), view.parent()
        self.value(
            page, "document.querySelector('#field').value='EDITED_BY_USER'; true"
        )
        task = self.task()
        grant = window.delegate_tabs(task)
        self.assertIsNone(self.service.backend.live_session(view))
        with self.assertRaises(TaskPermissionError):
            self.command("browser.tabs", task_id=task)
        self.service.approve_grant(task, grant.grant_id)
        session = self.service.backend.live_session(view)
        self.assertIs(view.page(), page)
        self.assertIs(page.profile(), profile)
        self.assertIs(view.parent(), parent)
        self.assertEqual(
            self.value(page, "document.querySelector('#field').value"), "EDITED_BY_USER"
        )
        self.assertTrue(
            page.settings().testAttribute(
                QWebEngineSettings.WebAttribute.JavascriptEnabled
            )
        )
        before = self.value(page, "window.ticks")
        self.wait_for(lambda: self.value(page, "window.ticks") > before)
        self.assertTrue(window.live_bar.isVisible())
        snapshot = self.inspect(task, session)
        self.assertEqual(self.service.backend.inspect(session).mode, "live")
        self.assertIn("normal_website_scripts_and_network", snapshot.limitations)
        self.assertNotIn("document_scripts_disabled", snapshot.limitations)
        self.assertNotIn("EDITED_BY_USER", repr(snapshot))
        self.assertNotIn("PASSWORD_VALUE", repr(snapshot))
        self.assertIn("open_shadow_root_present", snapshot.limitations)
        self.assertIn("canvas_present", snapshot.limitations)
        self.assertIn("visual_content_present", snapshot.limitations)
        # Live custom widgets are actionable through verified pointer clicks.
        self.assertNotIn("custom_controls_present", snapshot.limitations)
        custom = next(t for t in snapshot.frames[0].targets if t.label == "Custom")
        self.assertEqual(custom.operations, ("activate",))
        self.assertIn("pointer_activation", custom.constraints)

    def test_native_button_activation_runs_website_handler_and_background_post(self):
        window, view = self.window()
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        result = self.act(task, session, snapshot, target)
        self.assertEqual(result.status, "dispatched")
        self.assertEqual(result.input_semantics, "chromium_keyboard")
        self.wait_for(lambda: self.value(view.page(), "window.clicked") == 1)
        self.wait_for(
            lambda: any(path == "POST /background" for path, _ in self.requests)
        )
        self.assertTrue(
            view.page()
            .settings()
            .testAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled)
        )
        self.assertIsNotNone(view.page().devToolsPage())
        window.take_back_button.click()
        self.assertIsNone(view.page().devToolsPage())
        self.assertEqual(view.title(), "Clicked")

    def test_custom_widgets_are_clicked_only_where_visibly_unobscured(self):
        window, view = self.window()
        self.value(
            view.page(),
            """
            const add = html => { const d = document.createElement('div');
              d.innerHTML = html; document.body.append(d.firstElementChild); };
            window.tabClicks = 0; window.coverClicks = 0;
            add('<div role="tab" aria-label="Billing" style="display:inline-block;padding:8px">Billing</div>');
            document.querySelector('[aria-label=Billing]').addEventListener('click',
              () => { window.tabClicks++; document.title = 'Billing tab'; });
            add('<div style="position:relative;height:40px"><div role="switch" aria-label="Alerts" style="padding:8px">Alerts</div>' +
                '<div id="cover" style="position:absolute;inset:0;background:#fff8"></div></div>');
            document.querySelector('#cover').addEventListener('click', () => window.coverClicks++);
            true;
            """,
        )
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        targets = {t.label: t for t in snapshot.frames[0].targets}
        result = self.act(task, session, snapshot, targets["Billing"])
        self.assertEqual(result.status, "dispatched")
        self.assertEqual(result.input_semantics, "chromium_pointer")
        self.wait_for(lambda: self.value(view.page(), "window.tabClicks") == 1)
        snapshot = self.inspect(task, session)
        targets = {t.label: t for t in snapshot.frames[0].targets}
        with self.assertRaises(PageInspectionError) as error:
            self.act(task, session, snapshot, targets["Alerts"])
        self.assertEqual(error.exception.code, "target_obscured")
        self.assertEqual(self.value(view.page(), "window.coverClicks"), 0)

    def test_scroll_then_settled_wait_reads_lazily_loaded_content(self):
        window, view = self.window()
        self.value(
            view.page(),
            """
            document.body.innerHTML = '<ul id="feed"></ul>';
            const feed = document.getElementById('feed');
            const add = (from, count) => { for (let i = from; i < from + count; i++) {
              const li = document.createElement('li'); li.textContent = 'Story ' + i;
              li.style.height = '60px'; feed.append(li); } };
            add(0, 30); let loading = false;
            addEventListener('scroll', () => {
              if (loading || innerHeight + scrollY < document.body.scrollHeight - 100) return;
              loading = true;
              setTimeout(() => { add(feed.children.length, 20); loading = false; }, 600);
            });
            true;
            """,
        )
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        frame = snapshot.frames[0]
        self.assertIn("more_content_below", snapshot.limitations)
        self.assertGreater(frame.scroll.height, frame.scroll.viewport_height)
        self.assertNotIn("Story 35", frame.text)
        self.command(
            "page.scroll",
            task_id=task,
            session_id=session,
            snapshot_id=snapshot.snapshot_id,
            frame_id=frame.frame_id,
            dx=0,
            dy=10000,
        )
        waited = self.command(
            "page.wait",
            task_id=task,
            session_id=session,
            condition="settled",
            timeout_ms=5000,
        )
        self.assertEqual(waited.status, "matched")
        after = self.inspect(task, session)
        self.assertIn("Story 35", after.frames[0].text)
        self.assertGreater(after.frames[0].scroll.y, 0)

    def test_live_buttons_inside_shadow_roots_can_be_activated(self):
        window, view = self.window()
        self.value(
            view.page(),
            """
            const root = document.querySelector('#shadow').shadowRoot;
            root.innerHTML = '<button id="save">Save draft</button>';
            window.saved = 0;
            root.querySelector('#save').addEventListener('click', () => window.saved++);
            true;
            """,
        )
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Save draft")
        self.assertEqual(target.operations, ("activate",))
        result = self.act(task, session, snapshot, target)
        self.assertEqual(result.status, "dispatched")
        self.wait_for(lambda: self.value(view.page(), "window.saved") == 1)

    def test_live_shadow_labels_and_host_changes_revalidate_target_references(self):
        window, view = self.window()
        self.value(
            view.page(),
            """
            const root = document.querySelector('#shadow').shadowRoot;
            root.innerHTML='<span id="name">Live component action</span><button aria-labelledby="name">Icon</button>';
            true;
        """,
        )
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        button = next(
            t for t in snapshot.frames[0].targets if t.label == "Live component action"
        )
        self.assertEqual(button.operations, ("activate",))
        self.assertIn("shadow_control", button.constraints)
        self.value(
            view.page(),
            "document.querySelector('#shadow').shadowRoot.querySelector('#name').textContent='Changed action'; true",
        )
        with self.assertRaises(PageInspectionError):
            self.command(
                "page.target",
                task_id=task,
                session_id=session,
                snapshot_id=snapshot.snapshot_id,
                target_id=button.target_id,
            )
        snapshot = self.inspect(task, session)
        button = next(
            t for t in snapshot.frames[0].targets if t.label == "Changed action"
        )
        self.value(view.page(), "document.querySelector('#shadow').hidden=true; true")
        with self.assertRaises(PageInspectionError):
            self.command(
                "page.target",
                task_id=task,
                session_id=session,
                snapshot_id=snapshot.snapshot_id,
                target_id=button.target_id,
            )
        self.assertNotIn("Changed action", repr(self.inspect(task, session)))

    def test_live_form_submit_runs_handlers_without_claiming_site_success(self):
        window, view = self.window()
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Send")
        result = self.command(
            "page.submit",
            task_id=task,
            session_id=session,
            snapshot_id=snapshot.snapshot_id,
            target_id=target.target_id,
        )
        self.assertEqual(result.status, "dispatched")
        self.assertEqual(result.site_effects, "unknown")
        self.assertFalse(result.request_authorized)
        self.assertEqual(self.value(view.page(), "window.sent"), 1)

    def test_take_back_removes_access_and_cannot_be_re_adopted(self):
        window, view = self.window()
        task, _, session = self.share(window)
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual([tab["tab_id"] for tab in tabs], [view.agent_tab_id])
        adopted = self.command("session.adopt", task_id=task, tab_id=view.agent_tab_id)
        self.assertEqual(adopted.session_id, session)
        policy = view.original_policy
        self.assertEqual(view.focusPolicy(), Qt.FocusPolicy.NoFocus)
        window.take_back_button.click()
        self.assertEqual(view.focusPolicy(), policy)
        self.assertFalse(window.live_bar.isVisible())
        self.assertFalse(sip.isdeleted(view.page()))
        self.assertEqual(self.command("browser.tabs", task_id=task)["tabs"], [])
        with self.assertRaises(TaskPermissionError):
            self.command("session.adopt", task_id=task, tab_id=view.agent_tab_id)
        with self.assertRaises(TaskPermissionError):
            self.inspect(task, session)
        self.assertEqual(self.service.store.get(task).status, "running")

    def test_take_back_after_a_denied_request_still_returns_the_tab(self):
        # The ai reviewer's run: Claude Code had the pizza form, asked to
        # press Submit order, was refused; Take Back, clicked twice, left the
        # banner up (only Stop chat removed it).
        window, view = self.window()
        task, _, session = self.share(window)
        self.command("session.adopt", task_id=task, tab_id=view.agent_tab_id)
        request = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "existing:work",
                "allow_private_network": True,
                "actions": sorted(
                    {"live", "read", "inspect", "navigate", "edit", "submit"}
                ),
            },
        )
        self.assertEqual(request.status, "requested")
        self.service.deny_grant(task, request.grant_id)
        # Refusing more leaves what you gave: the tab is still the agent's.
        self.assertIsNotNone(self.service.backend.live_session(view))
        self.assertEqual(
            [t["tab_id"] for t in self.command("browser.tabs", task_id=task)["tabs"]],
            [view.agent_tab_id],
        )
        self.assertTrue(window.live_bar.isVisible())
        window.take_back_button.click()
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertFalse(window.live_bar.isVisible())
        self.assertEqual(view.focusPolicy(), view.original_policy)
        with self.assertRaises(TaskPermissionError):
            self.inspect(task, session)

    def test_take_back_closes_a_session_whose_offer_went(self):
        # Whatever took the offer away, Take Back still ends the session.
        window, view = self.window()
        task, _, session = self.share(window)
        self.service.live_tabs.offers.clear()
        self.assertTrue(window.live_bar.isVisible())
        window.take_back_button.click()
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertFalse(window.live_bar.isVisible())
        self.assertEqual(view.focusPolicy(), view.original_policy)
        self.assertEqual(self.service.store.get(task).status, "running")

    def test_pausing_agents_takes_back_every_tab_and_the_pill_resumes(self):
        # Pause All Agents (the Agents menu, Ctrl+Alt+P and the palette's
        # ">pause" all trigger this action) is a kill switch: tabs come back.
        window, view = self.window()
        task, _, session = self.share(window)
        self.assertTrue(window.live_bar.isVisible())
        window.pause_agents_action.trigger()
        self.assertTrue(self.service.agents_paused)
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertFalse(window.live_bar.isVisible())
        self.assertEqual(view.focusPolicy(), view.original_policy)
        # The pill beside the menu says what is paused, and resumes.
        pill = window.address_bar.paused_btn
        self.assertTrue(pill.isVisibleTo(window))
        self.assertIn("Resume", pill.text())
        for words in ("chats", "tasks", "automations", "tab control"):
            self.assertIn(words, pill.toolTip())
        self.assertNotIn("paused", window.address_bar.menu_btn.text())
        pill.click()
        self.assertFalse(self.service.agents_paused)
        self.assertFalse(pill.isVisibleTo(window))
        self.assertFalse(window.pause_agents_action.isChecked())
        self.assertEqual(window.pause_agents_action.shortcut().toString(), "Ctrl+Alt+P")

    def test_user_input_is_shielded_until_take_back(self):
        window, view = self.window()
        task, _, session = self.share(window)
        shield = self.service.backend._sessions[session].shield
        event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"
        )
        self.assertTrue(shield.eventFilter(view, event))
        window._take_back_current_tab()
        self.assertTrue(sip.isdeleted(shield))
        self.assertEqual(view.focusPolicy(), view.original_policy)

    def test_take_back_cancels_pending_input_before_dispatch(self):
        window, view = self.window()
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        future = self.service.broker.submit(
            "page.act",
            task_id=task,
            session_id=session,
            snapshot_id=snapshot.snapshot_id,
            target_id=target.target_id,
            operation="activate",
        )
        self.wait_for(
            lambda: self.service.backend._sessions[session].pending_action is not None
        )
        window._take_back_current_tab()
        self.wait_for(future.done)
        with self.assertRaises(PageInspectionError):
            future.result()
        self.assertEqual(self.value(view.page(), "window.clicked"), 0)
        self.assertIsNone(view.page().devToolsPage())

    def test_take_back_while_loading_does_not_stop_user_page(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.command(
            "session.navigate",
            task_id=task,
            session_id=session,
            url=self.origin + "/slow",
        )
        window._take_back_current_tab()
        self.wait_for(lambda: view.title() == "Task fixture")
        self.wait_for(lambda: not view.page().isLoading())

    def test_watch_uses_original_window_without_reparenting_the_view(self):
        window, view = self.window()
        task, _, session = self.share(window)
        parent = view.parent()
        result = self.command("session.watch", task_id=task, session_id=session)
        self.assertEqual(result["mode"], "live")
        self.assertIs(view.parent(), parent)
        self.assertNotIn(session, self.service._watchers)

    def test_close_session_and_task_cancel_return_tabs_without_destruction(self):
        for cancel in (False, True):
            window, view = self.window()
            task, _, session = self.share(window)
            page = view.page()
            if cancel:
                self.service.cancel_task(task)
            else:
                self.command("session.close", task_id=task, session_id=session)
            self.assertIs(view.page(), page)
            self.assertFalse(sip.isdeleted(page))
            self.assertIsNone(self.service.backend.live_session(view))
            self.assertNotIn(view.agent_tab_id, self.service.live_tabs.offers)
            self.assertFalse(window.live_bar.isVisible())

    def test_unshared_tabs_cross_task_and_incognito_are_not_exposed(self):
        window, view = self.window()
        other_window, other_view = self.window()
        task, _, _ = self.share(window)
        other = self.task()
        with self.assertRaises(TaskPermissionError):
            self.command("session.adopt", task_id=other, tab_id=view.agent_tab_id)
        with self.assertRaises(TaskPermissionError):
            self.command("session.adopt", task_id=task, tab_id=other_view.agent_tab_id)
        self.assertEqual(len(self.command("browser.tabs", task_id=task)["tabs"]), 1)
        other_window._switch_to_profile("search")
        with self.assertRaises(ValueError):
            other_window.delegate_tabs(other)
        # Agent-created private live sessions are allowed; they confer no
        # access to the user's shared off-the-record search profile.
        scope = TaskScope.parse({"origins": [], "actions": ["live"]})
        self.assertEqual(scope.profile, "private")

    def test_expiry_and_profile_switch_restore_control(self):
        window, view = self.window()
        task, _, session = self.share(window)
        self.service._grants[task][1].deadline = 0
        self.service._expire_grants()
        self.assertIsNone(self.service.backend.live_session(view))
        self.assertFalse(sip.isdeleted(view.page()))
        self.assertEqual(view.focusPolicy(), view.original_policy)
        task, _, session = self.share(window)
        window._switch_to_profile("default")
        self.assertNotIn(session, self.service._sessions)
        self.assertNotIn(view.agent_tab_id, self.service.live_tabs.offers)

    def test_whole_profile_selection_shares_current_tabs_across_windows_only(self):
        first, first_view = self.window()
        second, second_view = self.window()
        second_view.tab_id = first_view.tab_id  # Same saved state in two windows.
        third, third_view = self.window("default")
        task = self.task()
        grant = first.delegate_tabs(task, whole_profile=True)
        self.service.approve_grant(task, grant.grant_id)
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(
            {tab["tab_id"] for tab in tabs},
            {first_view.agent_tab_id, second_view.agent_tab_id},
        )
        self.assertTrue(first.live_bar.isVisible())
        self.assertTrue(second.live_bar.isVisible())
        self.assertFalse(third.live_bar.isVisible())
        first._new_tab(url=self.origin + "/live")
        self.assertEqual(len(self.command("browser.tabs", task_id=task)["tabs"]), 2)
        self.assertIsNone(self.service.backend.live_session(third_view))
        second.close()
        self.assertEqual(len(self.command("browser.tabs", task_id=task)["tabs"]), 1)

    def test_all_website_tabs_are_offered_and_you_untick_the_ones_you_keep(self):
        # Round 8: "All website tabs in this profile (up to 10)" gave the
        # first ten of eleven. Now every one is listed with a tick.
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QDialog

        from browser.agents.access.tab_control import TabControlDialog

        window, _ = self.window()
        for _ in range(11):
            window._new_tab(url=self.origin + "/live")
        self.wait_for(
            lambda: (
                all(tab.url().scheme() == "http" for tab in window.tabs)
                and len(window.tabs) == 12
            )
        )
        task = self.task()
        dialog = TabControlDialog(window, task, "Codex")
        self.assertTrue(dialog.tab_list.isHidden())
        dialog.which.setCurrentIndex(1)
        self.assertEqual(
            dialog.which.currentText(), "All 12 website tabs in this profile"
        )
        self.assertFalse(dialog.tab_list.isHidden())
        self.assertEqual(dialog.tab_list.count(), 12)
        self.assertIn("these 12 pages", dialog.summary.text())
        # The one you keep to yourself: unticked, it isn't handed over.
        kept = dialog.all_tabs[3]
        dialog.tab_list.item(3).setCheckState(Qt.CheckState.Unchecked)
        self.assertIn("these 11 pages", dialog.summary.text())
        dialog.give_button.click()
        self.assertEqual(dialog.error.text(), "")
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        tabs = self.command("browser.tabs", task_id=task)["tabs"]
        self.assertEqual(len(tabs), 11)
        self.assertNotIn(kept.agent_tab_id, {tab["tab_id"] for tab in tabs})
        self.assertTrue(all(tab["session_id"] for tab in tabs))
        self.assertIsNone(self.service.backend.live_session(kept))

    def test_more_tabs_than_the_safety_cap_says_so_in_plain_words(self):
        from PyQt6.QtCore import Qt

        from browser.agents.access.tab_control import TabControlDialog
        from browser.agents.tasks.task_policy import MAX_SHARED_TABS

        window, _ = self.window()
        with unittest.mock.patch(
            "browser.agents.access.tab_control.MAX_SHARED_TABS", 2
        ):
            for _ in range(2):
                window._new_tab(url=self.origin + "/live")
            dialog = TabControlDialog(window, self.task(), "Codex")
        dialog.which.setCurrentIndex(1)
        self.assertIn("up to 2 tabs at once", dialog.tabs_note.text())
        # The two used most recently are ticked, the third isn't.
        states = [
            dialog.tab_list.item(i).checkState() for i in range(dialog.tab_list.count())
        ]
        self.assertEqual(states.count(Qt.CheckState.Checked), 2)
        self.assertGreater(MAX_SHARED_TABS, 10)

    def test_frozen_unloaded_and_not_yet_loaded_tabs_can_be_shared_and_read(self):
        from browser import webengine

        window, front = self.window()
        frozen = window._new_tab(url=self.origin + "/live", return_tab=True)
        unloaded = window._new_tab(url=self.origin + "/live", return_tab=True)
        waiting = window._new_tab(
            url=self.origin + "/live", return_tab=True, defer=True
        )
        window._switch_tab(window.tabs.index(front))
        self.wait_for(
            lambda: (
                frozen.title() == "Live fixture" and unloaded.title() == "Live fixture"
            )
        )
        webengine.set_tab_state(frozen.page(), webengine.FROZEN)
        webengine.set_tab_state(unloaded.page(), webengine.UNLOADED)
        self.wait_for(
            lambda: webengine.tab_state(unloaded.page()) == webengine.UNLOADED
        )
        self.assertIsNotNone(waiting.pending_url)
        task = self.task()
        grant = window.delegate_tabs(task, whole_profile=True)
        if grant.status == "requested":
            self.service.approve_grant(task, grant.grant_id)
        tabs = {
            t["tab_id"]: t for t in self.command("browser.tabs", task_id=task)["tabs"]
        }
        for view in (frozen, unloaded, waiting):
            self.assertIn(view.agent_tab_id, tabs)
            self.assertTrue(tabs[view.agent_tab_id]["session_id"])
            # Woken to be used: it runs again, and its page can be read.
            self.assertIsNone(view.pending_url)
            self.wait_for(
                lambda v=view: (
                    webengine.tab_state(v.page()) == webengine.ACTIVE
                    and v.title() == "Live fixture"
                    and not v.page().isLoading()
                )
            )
            snapshot = self.inspect(task, tabs[view.agent_tab_id]["session_id"])
            self.assertIn("Current live document", json.dumps(json_value(snapshot)))

    def test_user_navigation_returns_control_before_address_change(self):
        window, view = self.window()
        task, _, session = self.share(window)
        window._navigate_to_url(self.origin + "/next")
        self.assertNotIn(session, self.service._sessions)
        self.assertFalse(window.live_bar.isVisible())
        self.wait_for(lambda: not view.page().isLoading())

    def test_replacement_requires_fresh_review_and_old_rules_do_not_grant_live(self):
        window, view = self.window()
        task = self.task()
        record = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "profile": "existing:work",
                "allow_private_network": True,
                "actions": ["read", "inspect", "navigate", "attach"],
            },
        )
        self.service.approve_grant(task, record.grant_id, remember="profile")
        page_session = self.command(
            "session.open", task_id=task, profile="existing:work"
        )
        request = window.delegate_tabs(task)
        self.assertEqual(request.status, "requested")
        # The page it opened in your profile stays: your tabs are a grant of
        # their own, beside it.
        self.assertIn(page_session.session_id, self.service._sessions)
        self.assertIsNone(self.service.backend.live_session(view))
        self.service.deny_grant(task, request.grant_id)
        self.assertFalse(window.live_bar.isVisible())
        self.assertFalse(sip.isdeleted(view.page()))

    def test_live_target_ignores_unrelated_updates_but_rejects_changed_controls(self):
        window, view = self.window()
        task, _, session = self.share(window)
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        self.value(
            view.page(), "document.querySelector('h1').textContent='Live clock'; true"
        )
        result = self.act(task, session, snapshot, target)
        self.assertEqual(result.status, "dispatched")
        snapshot = self.inspect(task, session)
        target = next(t for t in snapshot.frames[0].targets if t.label == "Run action")
        self.value(
            view.page(),
            "document.querySelector('#action').textContent='Changed action'; true",
        )
        with self.assertRaises(PageInspectionError):
            self.act(task, session, snapshot, target)
        self.assertEqual(self.value(view.page(), "window.clicked"), 1)

    def test_navigation_outside_scope_returns_tab_and_hides_destination(self):
        window, view = self.window()
        task, _, session = self.share(window)
        url = self.origin.replace("127.0.0.1", "localhost") + "/outside"
        self.value(view.page(), "location.href=" + repr(url))
        self.wait_for(lambda: session not in self.service._sessions)
        self.assertFalse(window.live_bar.isVisible())
        self.assertNotIn(view.agent_tab_id, self.service.live_tabs.offers)
        with self.assertRaises(TaskPermissionError):
            self.command("session.inspect", task_id=task, session_id=session)
        self.assertNotIn(url, repr(self.service.store.events(task)))
        self.wait_for(lambda: not view.page().isLoading())
        self.assertFalse(sip.isdeleted(view.page()))

    def test_pending_tab_offer_cannot_be_stolen_and_deny_releases_selection(self):
        window, view = self.window()
        task = self.task()
        grant = window.delegate_tabs(task)
        other = self.task()
        with self.assertRaises(ValueError):
            window.delegate_tabs(other)
        self.service.deny_grant(task, grant.grant_id)
        self.assertNotIn(view.agent_tab_id, self.service.live_tabs.offers)
        other_grant = window.delegate_tabs(other)
        self.assertEqual(other_grant.status, "requested")

    def test_live_scope_without_trusted_tab_selection_exposes_no_tabs(self):
        window, view = self.window()
        task = self.task()
        grant = self.command(
            "grant.request",
            task_id=task,
            scope={
                "origins": [self.origin],
                "actions": ["live", "read", "inspect"],
                "profile": "existing:work",
                "allow_private_network": True,
            },
        )
        self.service.approve_grant(task, grant.grant_id)
        self.assertEqual(self.command("browser.tabs", task_id=task)["tabs"], [])
        with self.assertRaises(TaskPermissionError):
            self.command("session.adopt", task_id=task, tab_id=view.agent_tab_id)

    def test_task_client_cannot_request_trusted_handoff_or_approval(self):
        client = TaskClient(self.task(), self.service.broker)
        future = client.submit("live_tabs.request", views=[])
        self.wait_for(future.done)
        with self.assertRaises(TaskPermissionError):
            future.result()
