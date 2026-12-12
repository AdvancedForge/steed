"""Pages an agent works on in the person's own tabs, for tests of live tabs."""

from PyQt6.QtCore import QUrl

from agents.tasks.task_profile_support import TaskProfileFixture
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


class LiveTabsFixture:
    """TaskProfileFixture with browser windows, and a task that shares one of
    their tabs."""

    setUpClass = classmethod(TaskProfileFixture.setUpClass.__func__)
    tearDownClass = classmethod(TaskProfileFixture.tearDownClass.__func__)
    setUp = TaskProfileFixture.setUp
    tearDown = TaskProfileFixture.tearDown
    wait_for = TaskProfileFixture.wait_for
    command = TaskProfileFixture.command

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
