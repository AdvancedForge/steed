"""A task session on a local page, for tests that inspect and act on real pages."""

import tempfile
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import keep_directory

from agents.tasks.task_service_support import TaskServiceFixture
from browser.agents.pages.page_inspector import INSPECTION_WORLD
from browser.agents.tasks.task_service import TaskService

FIXTURE = """<!doctype html><html><head><title>Inspection fixture</title></head><body>
<h1>Readable document</h1><p>Useful public text</p>
<p hidden>HIDDEN_SECRET</p><p style="display:none">CSS_SECRET</p>
<script>document.title='Script executed'; SCRIPT_SECRET</script>
<a id="link" href="/next">Next page</a><a href="javascript:alert(1)">Unsupported link</a>
<label for="field">Email address</label><input id="field" value="FORM_SECRET">
<label for="password">Password</label><input id="password" type="password" value="PASSWORD_SECRET">
<form action="/pay" method="post"><label for="card">Card number</label><input id="card" name="cardnumber" autocomplete="cc-number">
<label for="expiry">Card expiry month</label><select id="expiry" autocomplete="cc-exp-month"><option>01</option></select>
<button type="submit">Pay now</button></form>
<textarea aria-label="Message">TEXTAREA_SECRET</textarea>
<div contenteditable>EDITABLE_SECRET</div>
<button id="button" disabled>Disabled button</button><input type="file" aria-label="Upload">
<select aria-label="Choice"><option>OPTION_SECRET</option></select>
<input readonly aria-label="Read only" value="READONLY_SECRET">
<div role="button" aria-label="Custom control">Custom</div><canvas>Canvas fallback</canvas>
<iframe srcdoc="&lt;h2&gt;Child content&lt;/h2&gt;&lt;a href='/child'&gt;Child link&lt;/a&gt;"></iframe>
</body></html>"""


class PageInspectionFixture:
    """A task service with an approved session, on the local page server of
    TaskServiceFixture."""

    setUpClass = classmethod(TaskServiceFixture.setUpClass.__func__)

    tearDownClass = classmethod(TaskServiceFixture.tearDownClass.__func__)

    wait_for = TaskServiceFixture.wait_for

    command = TaskServiceFixture.command

    request = TaskServiceFixture.request

    def setUp(self):
        type(self).page_fixtures = {}
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.service = TaskService(Path(self.directory.name) / "tasks.sqlite")

    def tearDown(self):
        self.service.close()
        sip.delete(self.service)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def session(self, *, read=True, origins=None, actions=None):
        task = self.command("task.create", objective="Inspect synthetic content")
        if actions is None:
            actions = ["navigate", "inspect", "attach"] + (["read"] if read else [])
        grant = self.request(
            task.task_id, actions=actions, origins=origins or [self.origin]
        )
        self.service.approve_grant(task.task_id, grant.grant_id)
        opened = self.command("session.open", task_id=task.task_id)
        page = self.service.backend._sessions[opened.session_id].page
        return task.task_id, grant.grant_id, opened.session_id, page

    def load(self, session_id, page, html=FIXTURE):
        type(self).page_fixtures["/inspection"] = html.encode()
        self.service.backend.navigate(session_id, self.origin + "/inspection")
        self.wait_for(
            lambda: self.service.backend.inspect(session_id).load_success is True
        )

    def inspect(self, task_id, session_id):
        return self.command("page.inspect", task_id=task_id, session_id=session_id)

    def script(self, page, script):
        results = []
        page.runJavaScript(script, INSPECTION_WORLD, results.append)
        self.wait_for(lambda: bool(results))
        self.assertIs(results[0], True)
        return results[0]
