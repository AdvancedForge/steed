"""A local page server and a task service for tests of the task broker."""

import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.agents.tasks.task_service import TaskService


class TaskServiceFixture:
    """A task service in a temporary folder, and a local server for its pages."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                cls.requests.append((self.path, self.headers.get("Cookie", "")))
                payload = b"<html><title>Task fixture</title><body>Independent page</body></html>"
                payload = getattr(cls, "page_fixtures", {}).get(self.path, payload)
                denied = f"http://localhost:{cls.server.server_port}"
                if self.path in ("/redirect-out", "/redirect-resource"):
                    self.send_response(302)
                    self.send_header("Location", denied + "/forbidden-redirect")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/scope-page":
                    payload = (
                        f'<html><title>Scoped page</title><img src="{denied}/forbidden-image">'
                        f'<iframe src="{denied}/forbidden-frame"></iframe>'
                        '<img src="/redirect-resource">'
                        f'<script>document.title="Script ran"; fetch("{denied}/forbidden-script")</script>'
                        "</html>"
                    ).encode()
                if self.path == "/service-worker.js":
                    payload = (
                        'self.addEventListener("install", e => e.waitUntil(self.skipWaiting()));'
                        'self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));'
                        'self.addEventListener("fetch", e => {'
                        'if (new URL(e.request.url).pathname !== "/worker-controlled") return;'
                        "e.respondWith((async () => {"
                        f'try {{ await fetch("{denied}/forbidden-worker", {{mode:"no-cors"}}); }} catch (_) {{}}'
                        'return new Response("<html><title>Worker guarded</title></html>",'
                        '{headers: {"Content-Type":"text/html"}});})());});'
                    ).encode()
                if self.path == "/slow":
                    time.sleep(0.3)
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "application/javascript"
                    if self.path == "/service-worker.js"
                    else "text/html",
                )
                if self.path != "/download-unknown":
                    self.send_header("Content-Length", str(len(payload)))
                if self.path == "/cookie":
                    self.send_header("Set-Cookie", "task_cookie=fixture; Path=/")
                if self.path.startswith("/download"):
                    self.send_header(
                        "Content-Disposition", 'attachment; filename="task-fixture.bin"'
                    )
                self.end_headers()
                try:
                    if self.path == "/download-slow":
                        for offset in range(0, len(payload), 4096):
                            self.wfile.write(payload[offset : offset + 4096])
                            self.wfile.flush()
                            time.sleep(0.02)
                    else:
                        self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_POST(self):
                cls.requests.append(("POST " + self.path, ""))
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if hasattr(cls, "posted"):
                    cls.posted.append((self.path, body, self.headers.get("Cookie", "")))
                if self.path == "/submitted-slow":
                    time.sleep(0.3)
                status, location, payload = getattr(cls, "post_responses", {}).get(
                    self.path, (204, None, b"")
                )
                self.send_response(status)
                if location is not None:
                    self.send_header("Location", location)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True
        )
        cls.server_thread.start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.service = TaskService(Path(self.directory.name) / "tasks.sqlite")

    def tearDown(self):
        self.service.close()
        sip.delete(self.service)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait_for(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail("Timed out waiting for task fixture")

    def command(self, name, **arguments):
        future = self.service.broker.submit(name, **arguments)
        self.wait_for(future.done)
        return future.result()

    def request(self, task_id, **changes):
        scope = {"origins": [self.origin], "allow_private_network": True}
        scope.update(changes)
        return self.command("grant.request", task_id=task_id, scope=scope)
