"""Access levels for agents and custom start pages, with presets and prompts."""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from agents.tasks import test_task_profiles as fixtures
from browser.agents.access import access_levels
from browser.agents.tasks.agent_errors import AgentRequestError
from browser.window.browser_window import BrowserWindow


class Weather(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"forecast": "sunny", "cookie": self.headers.get("Cookie")})
        kind = "application/json"
        if self.path.startswith("/site"):
            body, kind = "<title>site</title>A website", "text/html"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class Config(dict):
    def set(self, key, value):
        self[key] = value


class AgentDecisionTests(unittest.TestCase):
    def test_presets_and_custom_policies_decide_requests(self):
        config = Config()
        decide = access_levels.agent_decision
        self.assertEqual(access_levels.preset_of(config, "agents"), "ask")
        self.assertEqual(decide(config, ["read"], named_profile=False), "ask")
        access_levels.apply_preset(config, "agents", "everything")
        self.assertEqual(
            decide(config, ["read", "submit"], named_profile=True), "approve"
        )
        access_levels.set_policy(config, "agents", "interact", "never")
        self.assertEqual(access_levels.preset_of(config, "agents"), "custom")
        self.assertEqual(decide(config, ["read"], named_profile=False), "approve")
        self.assertEqual(decide(config, ["read", "edit"], named_profile=False), "deny")
        access_levels.set_policy(config, "agents", "interact", "ask")
        self.assertEqual(decide(config, ["read", "edit"], named_profile=False), "ask")
        access_levels.apply_preset(config, "agents", "nothing")
        self.assertEqual(decide(config, ["read"], named_profile=False), "deny")
        self.assertEqual(
            access_levels.blocked_capabilities(config, ["read"], named_profile=True),
            ["Read and browse pages", "Your signed-in profiles"],
        )
        for bad in (("agents", "browse", "maybe"), ("agents", "teleport", "ask")):
            with self.assertRaises(ValueError):
                access_levels.set_policy(config, *bad)
        config["agent_access"] = {"browse": "sometimes"}
        self.assertEqual(access_levels.values(config, "agents")["browse"], "ask")
        # Local pages start isolated.
        self.assertEqual(access_levels.preset_of(Config(), "pages"), "nothing")


class AgentGrantTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskProfileTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskProfileTests.tearDownClass.__func__)
    setUp = fixtures.TaskProfileTests.setUp
    wait_for = fixtures.TaskProfileTests.wait_for
    command = fixtures.TaskProfileTests.command
    request = fixtures.TaskProfileTests.request

    def tearDown(self):
        access_levels.apply_preset(self.registry.config, "agents", "ask")
        self.set_mode("public")
        self.registry.config.set(access_levels.SITES_KEY, None)
        fixtures.TaskProfileTests.tearDown(self)

    def set_mode(self, mode):
        """As Settings does (YOLO's confirmation is the window's)."""
        access_levels.set_agent_mode(self.registry.config, mode)
        self.service.set_auto_approval(mode == "yolo")

    def ask_for(self, actions, **changes):
        task = self.command("task.create", objective="Access settings")
        changes.setdefault("origins", ["https://example.com"])
        changes.setdefault("allow_private_network", True)  # DNS, as usual.
        return task.task_id, self.request(task.task_id, actions=actions, **changes)

    def test_always_covers_public_sites_and_downloads_only(self):
        access_levels.apply_preset(self.registry.config, "agents", "everything")
        downloads = Path.home() / "Downloads"
        for changes in (
            {"origins": [self.origin], "allow_private_network": True},
            {"origins": ["https://router.lan"]},
            {"origins": ["http://localhost:8080"], "allow_private_network": True},
            {
                "actions": ["read", "navigate", "download"],
                "download_destinations": [str(Path.home() / ".config" / "x.desktop")],
            },
        ):
            changes.setdefault("actions", ["read", "navigate"])
            _, grant = self.ask_for(**changes)
            self.assertEqual(grant.status, "requested", changes)
        _, grant = self.ask_for(
            ["read", "navigate", "download"],
            download_destinations=[str(downloads / "report.pdf")],
        )
        self.assertEqual(grant.status, "approved")

    def test_never_refuses_and_everything_approves_without_asking(self):
        access_levels.apply_preset(self.registry.config, "agents", "nothing")
        with self.assertRaises(AgentRequestError) as refused:
            self.ask_for(["read", "navigate"])
        self.assertEqual(refused.exception.code, "access_blocked")
        self.assertIn("Read and browse pages", refused.exception.public_message)
        access_levels.apply_preset(self.registry.config, "agents", "everything")
        task, grant = self.ask_for(["read", "navigate"])
        self.assertEqual(grant.status, "approved")
        events = [e.kind for e in self.service.store.events(task)]
        self.assertIn("permission.auto_approved", events)
        access_levels.apply_preset(self.registry.config, "agents", "ask")
        self.set_mode("ask")
        _, grant = self.ask_for(["read", "navigate"])
        self.assertEqual(grant.status, "requested")

    def test_reading_public_sites_in_a_private_window_does_not_ask(self):
        # The user's call (round 7's reviews): for convenience, reading
        # public websites in a private window, without your sign-ins, needs
        # no popup by default; the rest still asks, and a setting brings the
        # popup back.
        self.assertEqual(access_levels.agent_mode(self.registry.config), "public")
        task, grant = self.ask_for(["read", "navigate", "inspect", "live"])
        self.assertEqual(grant.status, "approved")
        modes = [
            e.payload.get("mode")
            for e in self.service.store.events(task)
            if e.kind == "permission.auto_approved"
        ]
        self.assertEqual(modes, ["public"])
        downloads = str(Path.home() / "Downloads" / "report.pdf")
        for actions, changes in (
            (["read", "navigate"], {"profile": "existing:work"}),  # Signed in.
            (["read", "navigate", "live", "submit"], {}),  # Sends forms.
            (["read", "navigate", "live", "edit"], {}),  # Types into pages.
            (["read", "navigate", "visual"], {}),  # Screenshots.
            (["read", "navigate"], {"origins": [self.origin]}),  # This computer.
            (["read", "navigate"], {"origins": ["https://router.lan"]}),
            (
                ["read", "navigate", "download"],
                {"download_destinations": [downloads]},
            ),
        ):
            _, grant = self.ask_for(actions, **changes)
            self.assertEqual(grant.status, "requested", (actions, changes))
        # Always ask brings the popup back.
        self.set_mode("ask")
        _, grant = self.ask_for(["read", "navigate"])
        self.assertEqual(grant.status, "requested")
        with self.assertRaises(ValueError):
            access_levels.set_agent_mode(self.registry.config, "sometimes")
        # Never still refuses, whatever this says.
        self.set_mode("public")
        access_levels.set_policy(self.registry.config, "agents", "browse", "never")
        with self.assertRaises(AgentRequestError):
            self.ask_for(["read", "navigate"])

    def test_round_eights_ask_every_time_is_always_ask(self):
        self.registry.config.set(access_levels.LEGACY_KEY, "ask")
        self.registry.config.set(access_levels.MODE_KEY, None)
        self.assertEqual(access_levels.agent_mode(self.registry.config), "ask")
        self.registry.config.set(access_levels.LEGACY_KEY, None)
        self.assertEqual(access_levels.agent_mode(self.registry.config), "public")

    def test_the_four_modes_decide_what_asks(self):
        self.registry.config.set(access_levels.SITES_KEY, [])  # No site rules.
        downloads = str(Path.home() / "Downloads" / "report.pdf")
        public_read = (["read", "navigate", "live"], {})
        signed_in_read = (["read", "navigate"], {"profile": "existing:work"})
        presses = (["read", "navigate", "live", "submit"], {})
        signed_in_presses = (
            ["read", "navigate", "live", "submit"],
            {"profile": "existing:work"},
        )
        download = (
            ["read", "navigate", "download"],
            {"download_destinations": [downloads]},
        )
        expected = (
            # Always ask: a popup before every site.
            ("ask", public_read, "requested"),
            ("ask", signed_in_read, "requested"),
            # Read public sites (the default): public reading only.
            ("public", public_read, "approved"),
            ("public", signed_in_read, "requested"),
            ("public", presses, "requested"),
            # Read everything: reading anywhere, your signed-in profiles too;
            # buttons, forms and downloads still ask.
            ("read", public_read, "approved"),
            ("read", signed_in_read, "approved"),
            ("read", presses, "requested"),
            ("read", download, "requested"),
            # YOLO: nothing asks.
            ("yolo", public_read, "approved"),
            ("yolo", signed_in_read, "approved"),
            ("yolo", presses, "approved"),
            ("yolo", signed_in_presses, "approved"),
            ("yolo", download, "approved"),
        )
        for mode, (actions, changes), status in expected:
            self.set_mode(mode)
            _, grant = self.ask_for(actions, **dict(changes))
            self.assertEqual(grant.status, status, (mode, actions, changes))
        # Always ask goes before the capabilities' Always…
        access_levels.apply_preset(self.registry.config, "agents", "everything")
        self.set_mode("ask")
        _, grant = self.ask_for(["read", "navigate"])
        self.assertEqual(grant.status, "requested")
        # …and a capability set to Never stays off, even in YOLO.
        access_levels.set_policy(self.registry.config, "agents", "interact", "never")
        self.set_mode("yolo")
        with self.assertRaises(AgentRequestError) as refused:
            self.ask_for(["read", "navigate", "submit"])
        self.assertEqual(refused.exception.code, "access_blocked")

    def test_a_sites_own_rule_goes_before_each_mode(self):
        config = self.registry.config
        config.set(access_levels.SITES_KEY, [])
        for mode in ("ask", "public", "read", "yolo"):
            self.set_mode(mode)
            access_levels.set_site_rule(config, "https://www.example.com/", "allow")
            _, grant = self.ask_for(["read", "navigate", "live"])
            self.assertEqual(grant.status, "approved", mode)  # Even Always ask.
            access_levels.set_site_rule(config, "example.com", "ask")
            _, grant = self.ask_for(["read", "navigate", "live"])
            self.assertEqual(grant.status, "requested", mode)  # Even YOLO.
            for item in self.service.store.list_tasks():
                for pending in self.service.store.grants(item.task_id):
                    if pending.status == "requested":
                        self.service.deny_grant(item.task_id, pending.grant_id)
            access_levels.set_site_rule(config, "example.com", "never")
            with self.assertRaises(AgentRequestError) as refused:
                self.ask_for(["read", "navigate", "live"])
            self.assertEqual(refused.exception.code, "site_never", mode)
        # Subdomains follow their site; your exact site goes before a word.
        self.assertEqual(access_levels.site_rule(config, "news.example.com"), "never")
        access_levels.set_site_rule(config, "*example*", "allow")
        self.assertEqual(access_levels.site_rule(config, "news.example.com"), "never")
        self.assertEqual(access_levels.site_rule(config, "example.org"), "allow")
        access_levels.remove_site(config, "example.com")
        self.assertEqual(access_levels.site_rule(config, "news.example.com"), "allow")
        for bad in ("", "example", "https://", "*a b*"):
            with self.assertRaises(ValueError):
                access_levels.set_site_rule(config, bad, "ask")

    def test_the_starter_list_asks_under_read_everything_and_yolo(self):
        config = self.registry.config
        starters = [r["site"] for r in access_levels.site_rules(config) if r["starter"]]
        for word in ("*bank*", "*paypal*", "*health*", "mail.google.com"):
            self.assertIn(word, starters)
        for mode in ("read", "yolo"):
            self.set_mode(mode)
            task, grant = self.ask_for(
                ["read", "navigate", "live"], origins=["https://www.mybank.com"]
            )
            self.assertEqual(grant.status, "requested", mode)
            # Nor does the popup queue approve it in YOLO.
            for _ in range(5):
                self.app.processEvents()
            self.assertEqual(
                self.service.store.grant(task, grant.grant_id).status, "requested"
            )
            self.service.deny_grant(task, grant.grant_id)
        # Removed (YOLO's confirmation offers it), the site follows the mode.
        access_levels.clear_starters(config)
        self.assertEqual(access_levels.site_rules(config), [])
        _, grant = self.ask_for(
            ["read", "navigate", "live"], origins=["https://www.mybank.com"]
        )
        self.assertEqual(grant.status, "approved")

    def test_deny_for_this_chat_refuses_everything_it_asks_until_a_new_chat(self):
        self.set_mode("ask")
        task, grant = self.ask_for(["read", "navigate"])
        other, _ = self.ask_for(["read", "navigate"])
        self.service.deny_chat(task)
        with self.assertRaises(AgentRequestError) as refused:
            self.request(
                task, actions=["read", "navigate"], origins=["https://a.example"]
            )
        self.assertEqual(refused.exception.code, "denied_for_chat")
        # Its request already waiting is answered No without a popup.
        for _ in range(10):
            self.app.processEvents()
        self.assertEqual(
            self.service.store.grant(task, grant.grant_id).status, "denied"
        )
        # Even what wouldn't ask: reading public sites.
        self.set_mode("public")
        with self.assertRaises(AgentRequestError):
            self.request(
                task, actions=["read", "navigate"], origins=["https://b.example"]
            )
        # Another chat is asked as usual.
        self.assertIsNot(other, task)
        _, grant = self.ask_for(["read", "navigate"])
        self.assertEqual(grant.status, "approved")

    def test_one_never_capability_blocks_only_requests_that_need_it(self):
        access_levels.apply_preset(self.registry.config, "agents", "everything")
        access_levels.set_policy(self.registry.config, "agents", "files", "never")
        _, grant = self.ask_for(["read", "navigate"])
        self.assertEqual(grant.status, "approved")
        with self.assertRaises(AgentRequestError):
            self.ask_for(["read", "navigate", "download"])


PAGE = """<title>Dashboard</title><script>
window.results = {};
for (const name of ['tabs', 'bookmarks', 'history']) {
  fetch('steed://newtab/api/' + name).then(r => r.json())
    .then(data => { window.results[name] = data; })
    .catch(e => { window.results[name] = 'failed: ' + e; });
}
fetch('steed://newtab/api/fetch?url=' + encodeURIComponent(WEATHER)).then(r => r.json())
  .then(data => { window.results.web = data; })
  .catch(e => { window.results.web = 'failed: ' + e; });
</script>"""


class StartPageApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Weather)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.weather = f"http://127.0.0.1:{cls.server.server_port}/forecast"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home_patch = patch(
            "pathlib.Path.home", return_value=Path(self.directory.name)
        )
        self.home_patch.start()
        self.window = BrowserWindow()
        self.window.show()
        self.registry = self.window.profile_manager.registry
        self.profile = self.window.profile_manager.current_profile_name
        pages = self.registry.start_pages
        pages.add_bookmark(self.profile, "https://example.org/", "Example")
        pages.configure(
            self.profile,
            pages.state(self.profile)["settings"],
            PAGE.replace("WEATHER", json.dumps(self.weather)),
        )

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def results(self, tab):
        out = []
        tab.page().runJavaScript("JSON.stringify(window.results || {})", out.append)
        self.wait(lambda: bool(out))
        return json.loads(out[0])

    def open_dashboard(self):
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: tab.title() == "Dashboard")
        self.wait(lambda: len(self.results(tab)) == 4)
        return self.results(tab)

    def test_isolated_by_default(self):
        results = self.open_dashboard()
        for name in ("tabs", "bookmarks", "history", "web"):
            self.assertEqual(results[name]["error"], "denied")

    def test_everything_serves_browser_data_and_cookieless_web_fetches(self):
        access_levels.apply_preset(self.registry.config, "pages", "everything")
        results = self.open_dashboard()
        self.assertIn(
            {"title": "Example", "url": "https://example.org/"}, results["bookmarks"]
        )
        self.assertTrue(any("newtab" in t["url"] for t in results["tabs"]))
        self.assertIsInstance(results["history"], list)
        self.assertEqual(results["web"], {"forecast": "sunny", "cookie": None})

    def test_ask_prompts_once_per_capability_and_remembers_the_session(self):
        from PyQt6.QtWidgets import QMessageBox

        access_levels.apply_preset(self.registry.config, "pages", "ask")
        asked = []

        def answer(box):
            asked.append(box.text())
            label = "Allow this session" if "web" in box.text() else "Don't allow"
            button = next(b for b in box.buttons() if b.text() == label)
            button.click()

        with patch.object(QMessageBox, "show", lambda box: answer(box)):
            results = self.open_dashboard()
        self.assertEqual(len(asked), 4)
        self.assertEqual(results["web"]["forecast"], "sunny")
        self.assertEqual(results["tabs"]["error"], "denied")
        # The session decision is remembered: no new questions.
        with patch.object(QMessageBox, "show", lambda box: self.fail("asked again")):
            results = self.open_dashboard()
        self.assertEqual(results["web"]["forecast"], "sunny")

    def test_only_the_start_page_itself_can_call_the_api(self):
        access_levels.apply_preset(self.registry.config, "pages", "everything")
        site = self.weather.replace("/forecast", "/site")
        tab = self.window._new_tab(url=site, return_tab=True)
        self.wait(lambda: tab.title() == "site")
        tab.page().runJavaScript(
            "fetch('steed://newtab/api/bookmarks').then(r => r.text())"
            ".then(t => window.leak = 'got ' + t).catch(e => window.leak = 'blocked')"
        )
        seen = []

        def leaked():
            tab.page().runJavaScript("window.leak || ''", seen.append)
            return bool(seen and seen[-1])

        self.wait(leaked)
        self.assertEqual(seen[-1], "blocked")
        self.assertNotEqual(QUrl(self.weather).scheme(), "steed")


class AccessPageTests(unittest.TestCase):
    setUpClass = classmethod(StartPageApiTests.setUpClass.__func__)
    tearDownClass = classmethod(StartPageApiTests.tearDownClass.__func__)
    setUp = StartPageApiTests.setUp
    tearDown = StartPageApiTests.tearDown
    wait = StartPageApiTests.wait

    def test_page_applies_presets_and_single_capabilities(self):
        tab = self.window._new_tab(url="steed:access", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)

        def send(**command):
            page.command(
                {"context": page.context, "sequence": page.sequence + 1, **command}
            )

        send(action="preset", area="agents", preset="nothing")
        self.assertEqual(
            access_levels.preset_of(self.registry.config, "agents"), "nothing"
        )
        send(action="set", area="pages", capability="web", policy="always")
        self.assertEqual(
            access_levels.values(self.registry.config, "pages")["web"], "always"
        )
        self.assertEqual(
            access_levels.preset_of(self.registry.config, "pages"), "custom"
        )
        send(action="set", area="pages", capability="web", policy="sometimes")
        self.assertIn("Never, Ask or Always", page.error)
        send(action="preset", area="robots", preset="everything")
        self.assertTrue(page.error)
        page.command(
            {
                "context": "forged",
                "sequence": 99,
                "action": "preset",
                "area": "agents",
                "preset": "everything",
            }
        )
        self.assertEqual(
            access_levels.preset_of(self.registry.config, "agents"), "nothing"
        )

    def page(self):
        tab = self.window._new_tab(url="steed:access", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        published = []
        original = page.surface.publish
        page.surface.publish = lambda state, **kw: (
            published.append(state),
            original(state, **kw),
        )
        page.publish()
        return page, published

    def send(self, page, action, **values):
        page.command(
            {
                "context": page.context,
                "sequence": page.sequence + 1,
                "action": action,
                **values,
            }
        )
        for _ in range(5):  # A mode change waits for the command to return.
            self.app.processEvents()

    def test_page_offers_the_four_modes_and_each_sites_rule(self):
        page, published = self.page()
        state = published[-1]
        self.assertEqual(state["mode"], "public")
        self.assertEqual(
            [m["label"] for m in state["modes"]],
            ["Always ask", "Read public sites", "Read everything", "YOLO"],
        )
        self.assertNotIn("public_sites", json.dumps(state))
        # The starter list is there, marked as such.
        starters = [s["site"] for s in state["sites"] if s["starter"]]
        self.assertIn("*bank*", starters)
        self.send(page, "mode", value="read")
        self.assertEqual(access_levels.agent_mode(self.registry.config), "read")
        self.send(page, "site_rule", site="https://www.news.example/x", rule="never")
        self.assertEqual(
            access_levels.site_rule(self.registry.config, "news.example"), "never"
        )
        self.assertEqual(published[-1]["sites"][0]["site"], "news.example")
        self.send(page, "site_rule", site="not a site", rule="ask")
        self.assertIn("example.com", page.error)
        self.send(page, "site_remove", site="news.example")
        self.assertIsNone(access_levels.site_rule(self.registry.config, "news.example"))
        self.send(page, "clear_starters")
        self.assertFalse(any(s["starter"] for s in published[-1]["sites"]))

    def test_the_site_list_shows_your_sites_and_folds_the_starter_list(self):
        page, _ = self.page()

        def run(script):
            out = []
            page.surface.page.runJavaScript(script, out.append)
            self.wait(lambda: bool(out))
            return out[0]

        self.wait(lambda: run("document.querySelectorAll('.site-row').length") > 0)
        # A site you add asks every time unless you choose otherwise.
        self.assertEqual(run("document.getElementById('new-rule').value"), "ask")
        # The starter list's 27 rows fold under one line.
        self.assertEqual(
            run("document.querySelectorAll('#sites > .site-row').length"), 0
        )
        self.assertEqual(
            run(
                "document.querySelectorAll('#sites > details.starters .site-row').length"
            ),
            len(access_levels.STARTER_SITES),
        )
        self.assertFalse(run("document.querySelector('details.starters').open"))
        self.send(page, "site_rule", site="news.example", rule="never")
        self.wait(
            lambda: run("document.querySelectorAll('#sites > .site-row').length") == 1
        )

    def test_yolo_is_confirmed_once_in_plain_words(self):
        page, published = self.page()
        tasks = self.registry.tasks
        with patch.object(self.window, "_confirm_yolo", return_value=None) as asked:
            self.send(page, "mode", value="yolo")
        self.assertTrue(asked.called)  # It asks first…
        self.assertEqual(access_levels.agent_mode(self.registry.config), "public")
        self.assertFalse(tasks.auto_approve_requests)
        with patch.object(self.window, "_confirm_yolo", return_value="on"):
            self.send(page, "mode", value="yolo")
        self.assertEqual(access_levels.agent_mode(self.registry.config), "yolo")
        self.assertTrue(tasks.auto_approve_requests)  # …and is on once you agree.
        self.assertTrue(self.window.auto_approval_action.isChecked())
        self.assertTrue(any(s["starter"] for s in published[-1]["sites"]))
        with patch.object(self.window, "_confirm_yolo") as asked:
            self.send(page, "mode", value="read")  # Leaving it asks nothing.
        self.assertFalse(asked.called)
        self.assertFalse(tasks.auto_approve_requests)
        # "Turn on and remove the starter list".
        with patch.object(self.window, "_confirm_yolo", return_value="clear"):
            self.send(page, "mode", value="yolo")
        self.assertFalse(any(s["starter"] for s in published[-1]["sites"]))
        # The confirmation says what still applies, in plain words.
        self.window.set_agent_mode("public")
        access_levels.set_site_rule(self.registry.config, "bank.example", "ask")
        from browser.surfaces.prompts import MessageBox

        shown = []

        def answer(box):
            shown.append(box.text())
            return 0

        with patch.object(MessageBox, "exec", answer):
            self.assertIsNone(self.window._confirm_yolo())
        self.assertIn("saved passwords are never handed to agents", shown[0])
        self.assertIn("with Take back tab", shown[0])
        self.assertIn("1 sites set to Ask every time still ask", shown[0])

    def test_settings_agents_chooses_the_mode(self):
        from browser.settings.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self.window.config, self.window)
        state = dialog.state["agent_mode"]
        self.assertEqual(state["value"], "public")
        self.assertEqual(
            [label for _, label, _ in state["choices"]],
            ["Always ask", "Read public sites", "Read everything", "YOLO"],
        )
        dialog._on_command(
            {
                "action": "agent_mode",
                "context": dialog._context,
                "sequence": 1,
                "value": "ask",
            }
        )
        for _ in range(5):
            self.app.processEvents()
        self.assertEqual(access_levels.agent_mode(self.window.config), "ask")
        dialog.done(0)

    def test_site_icon_menu_sets_agents_on_this_site(self):
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setUrl(QUrl("https://www.mybank.example/"))
        self.wait(lambda: tab.url().host() == "www.mybank.example")
        with patch.object(self.window, "_show_html_menu"):
            self.window._show_site_menu()
        agents = next(
            a.menu()
            for a in self.window.site_menu.actions()
            if a.text() == "Agents on this site"
        )
        labels = [a.text() for a in agents.actions()]
        self.assertEqual(labels[0], "Follow the mode (Read public sites)")
        # The starter list's "*bank*" decides today.
        checked = next(a for a in agents.actions() if a.isChecked())
        self.assertEqual(checked.text(), "Ask every time · from your list")
        next(a for a in agents.actions() if a.text() == "Never").trigger()
        config = self.window.config
        self.assertEqual(access_levels.site_rule(config, "mybank.example"), "never")
        self.window._set_agent_site_rule("mybank.example", "mode")
        # Its own rule now: the mode decides, whatever "*bank*" says.
        self.assertIsNone(access_levels.site_rule(config, "mybank.example"))
        self.assertEqual(access_levels.site_rule(config, "otherbank.example"), "ask")

    def test_page_turns_the_agents_own_web_search_off(self):
        tab = self.window._new_tab(url="steed:access", return_tab=True)
        page = tab.workspace_controller
        self.wait(lambda: page.surface.ready)
        published = []
        original = page.surface.publish
        page.surface.publish = lambda state, **kw: (
            published.append(state),
            original(state, **kw),
        )
        page.publish()
        agents = next(a for a in published[-1]["areas"] if a["id"] == "agents")
        choice = agents["own_search"]
        self.assertEqual(choice["value"], "on")
        self.assertIn("outside Steed", choice["help"])
        self.assertEqual([c["id"] for c in choice["choices"]], ["on", "off"])
        page.command(
            {
                "context": page.context,
                "sequence": page.sequence + 1,
                "action": "own_search",
                "value": "off",
            }
        )
        self.assertEqual(access_levels.own_web_search(self.registry.config), "off")


if __name__ == "__main__":
    unittest.main()
