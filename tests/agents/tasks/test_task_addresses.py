"""Agents' task pages check the address a site's name resolves to (DNS
rebinding): a public name that resolves to this computer or your network is
refused unless you allowed that address."""

import os
import time
import unittest
from concurrent.futures import Future
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent

from agents.tasks import test_task_services as fixtures

# The engine resolves these names to the local fixture server, as a public
# name pointing at (or rebinding to) this computer would. Set before the
# engine starts (Qt splits these switches as a command line: double quotes
# keep the rules one switch); other names resolve as usual.
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
    os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    + ' "--host-resolver-rules=MAP rebind.example 127.0.0.1,'
    ' MAP public.example 127.0.0.1"'
)

PUBLIC = "93.184.215.14"


class TaskAddressTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.TaskServiceTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.TaskServiceTests.tearDownClass.__func__)
    wait_for = fixtures.TaskServiceTests.wait_for
    command = fixtures.TaskServiceTests.command

    def setUp(self):
        import tempfile

        from qt_test_support import keep_directory

        from browser.agents.tasks.task_service import TaskService

        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.service = TaskService(Path(self.directory.name) / "tasks.sqlite")
        # What Steed's own lookups answer: rebind.example is this computer;
        # public.example a public address (the engine still reaches the
        # fixture server for it, through the rules above).
        self.answers = {"rebind.example": ("127.0.0.1",), "public.example": (PUBLIC,)}
        self.looked_up = []
        self.now = 1000.0
        backend = self.service.backend
        if hasattr(backend, "addresses"):
            from browser.agents.tasks.host_addresses import HostAddresses

            backend.addresses = HostAddresses(self.resolve, clock=lambda: self.now)
        self.requests.clear()

    def tearDown(self):
        self.service.close()
        sip.delete(self.service)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def resolve(self, host):
        self.looked_up.append(host)
        return self.answers.get(host, ())

    def port(self):
        return self.server.server_port

    def session(self, *origins):
        task = self.command("task.create", objective="Read a named site")
        requested = self.command(
            "grant.request", task_id=task.task_id, scope={"origins": list(origins)}
        )
        self.service.approve_grant(task.task_id, requested.grant_id)
        opened = self.command("session.open", task_id=task.task_id)
        return task.task_id, opened.session_id

    def visit(self, session_id, url):
        result = self.service.backend.navigate(session_id, url)
        if isinstance(result, Future):
            self.wait_for(result.done)
            result.result()
        backend = self.service.backend
        self.wait_for(lambda: not backend._session(session_id).loading)
        time.sleep(0.2)
        self.app.processEvents()
        return backend.inspect(session_id)

    def denied(self, task_id):
        return [
            event.payload.get("reason")
            for event in self.service.store.events(task_id)
            if event.kind == "permission.denied"
        ]

    def test_a_public_name_resolving_to_this_computer_is_refused(self):
        origin = f"http://rebind.example:{self.port()}"
        task_id, session_id = self.session(origin)
        snapshot = self.visit(session_id, origin + "/rebind-page")
        self.assertNotEqual(snapshot.title, "Task fixture")
        self.assertNotIn("/rebind-page", [path for path, _ in self.requests])
        self.wait_for(lambda: "private_address_out_of_scope" in self.denied(task_id))

    def test_a_name_resolving_to_a_public_address_loads(self):
        origin = f"http://public.example:{self.port()}"
        _, session_id = self.session(origin)
        snapshot = self.visit(session_id, origin + "/public-page")
        self.assertEqual(snapshot.title, "Task fixture")
        self.assertIn("public.example", self.looked_up)

    def test_an_address_you_allowed_may_be_reached_by_name(self):
        origin = f"http://rebind.example:{self.port()}"
        _, session_id = self.session(origin, f"http://127.0.0.1:{self.port()}")
        snapshot = self.visit(session_id, origin + "/allowed-page")
        self.assertEqual(snapshot.title, "Task fixture")

    def test_names_you_list_may_reach_your_network(self):
        self.service.backend.browser_config = {"agent_local_names": [".example"]}
        origin = f"http://rebind.example:{self.port()}"
        _, session_id = self.session(origin)
        snapshot = self.visit(session_id, origin + "/listed-page")
        self.assertEqual(snapshot.title, "Task fixture")

    def test_a_name_that_rebinds_to_this_computer_later_is_refused(self):
        origin = f"http://public.example:{self.port()}"
        task_id, session_id = self.session(origin)
        self.assertEqual(
            self.visit(session_id, origin + "/first").title, "Task fixture"
        )
        # The site's name now answers with this computer's address; Steed's
        # answer from before is too old to go by.
        self.answers["public.example"] = ("127.0.0.1",)
        self.now += 61
        self.visit(session_id, origin + "/second")
        self.assertNotIn("/second", [path for path, _ in self.requests])
        self.wait_for(lambda: "private_address_out_of_scope" in self.denied(task_id))

    def test_a_link_followed_after_a_while_waits_for_the_check(self):
        origin = f"http://public.example:{self.port()}"
        task_id, session_id = self.session(origin)
        self.visit(session_id, origin + "/first")
        asked = self.looked_up.count("public.example")
        self.now += 61
        # As a link the agent follows: the page goes there itself.
        page = self.service.backend._session(session_id).page
        from PyQt6.QtCore import QUrl

        page.setUrl(QUrl(origin + "/followed"))
        self.wait_for(lambda: "/followed" in [path for path, _ in self.requests])
        self.assertGreater(self.looked_up.count("public.example"), asked)
        self.assertNotIn("address_unchecked", self.denied(task_id))

    def test_which_names_are_checked_and_why_they_are_refused(self):
        from browser.agents.tasks.task_policy import (
            TaskScope,
            address_checked,
            address_reason,
        )

        for host in ("example.com", "rebind.example", "xn--bcher-kva.example"):
            self.assertTrue(address_checked(host), host)
        for host in ("127.0.0.1", "[::1]", "localhost", "printer.local", "nas"):
            self.assertFalse(address_checked(host), host)
        self.assertFalse(address_checked("wiki.corp.example", [".corp.example"]))
        self.assertFalse(address_checked("corp.example", ["*.corp.example"]))
        self.assertTrue(address_checked("corp.example.org", [".corp.example"]))
        scope = TaskScope.parse({"origins": ["https://example.com"]})
        self.assertEqual(address_reason("example.com", (PUBLIC,), scope), "")
        for addresses in (
            ("127.0.0.1",),
            ("192.168.1.5",),
            (PUBLIC, "10.0.0.2"),
            ("::1",),
            ("::ffff:127.0.0.1",),
            ("fe80::1",),
            ("169.254.169.254",),
            ("0.0.0.0",),
        ):
            self.assertEqual(
                address_reason("example.com", addresses, scope),
                "private_address_out_of_scope",
                addresses,
            )
        self.assertEqual(address_reason("example.com", (), scope), "address_unresolved")
        allowed = TaskScope.parse(
            {
                "origins": ["https://example.com", "http://192.168.1.5:8080"],
                "allow_private_network": True,
            }
        )
        self.assertEqual(address_reason("example.com", ("192.168.1.5",), allowed), "")
        self.assertEqual(
            address_reason("example.com", ("192.168.1.6",), allowed),
            "private_address_out_of_scope",
        )

    def test_turning_the_check_off_goes_by_names_only(self):
        self.service.backend.browser_config = {"agent_address_check": "off"}
        origin = f"http://rebind.example:{self.port()}"
        _, session_id = self.session(origin)
        snapshot = self.visit(session_id, origin + "/unchecked-page")
        self.assertEqual(snapshot.title, "Task fixture")
        self.assertEqual(self.looked_up, [])


if __name__ == "__main__":
    unittest.main()
