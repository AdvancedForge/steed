"""A local HTTPS API server with a throwaway certificate; synthetic data only."""

import socket
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from browser.agents.connectors.recipe_http import RecipeHttp


class RecipeHttpFixture:
    """A throwaway certificate, a local HTTPS server using it, and RecipeHttp
    for its requests."""

    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        cls.cert, cls.key = root / "cert.pem", root / "key.pem"
        subprocess.run(
            [
                "/usr/bin/openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(cls.key),
                "-out",
                str(cls.cert),
                "-days",
                "1",
                "-subj",
                "/CN=api.fixture.example",
                "-addext",
                "subjectAltName=DNS:api.fixture.example,DNS:auth.fixture.example",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def setUp(self):
        self.calls = []
        self.status = 200
        self.body = b'{"text":"SYNTHETIC_DATA"}'
        self.responses = {}
        self.encoding = None
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                owner.forms.append(self.rfile.read(int(self.headers["Content-Length"])))
                self.do_GET()

            def do_GET(self):
                response = owner.responses.get(self.path, owner.body)
                owner.calls.append((self.path, dict(self.headers)))
                self.send_response(owner.status)
                if owner.status == 302:
                    self.send_header("Location", "https://foreign.example/steal")
                if owner.encoding:
                    self.send_header("Content-Encoding", owner.encoding)
                self.send_header("Content-Length", str(len(response)))
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                try:
                    self.wfile.write(response)
                except (OSError, ssl.SSLError):
                    pass

            def log_message(self, *args):
                pass

        self.forms = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.http = RecipeHttp("https://api.fixture.example")
        self.resolved = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("9.9.9.9", 443),
            )
        ]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(
        self,
        *,
        trusted=True,
        method="GET",
        url="https://api.fixture.example/note",
        headers=None,
        body=None,
    ):
        original_socket = socket.socket
        owner = self

        class FixtureSocket(original_socket):
            def connect(self, address):
                owner.assertEqual(address, ("9.9.9.9", 443))
                return super().connect(("127.0.0.1", owner.server.server_port))

        context = (
            ssl.create_default_context(cafile=str(self.cert))
            if trusted
            else ssl.create_default_context()
        )
        with (
            patch(
                "browser.agents.connectors.recipe_http.socket.getaddrinfo",
                return_value=self.resolved,
            ) as resolve,
            patch("browser.agents.connectors.recipe_http.socket.socket", FixtureSocket),
            patch(
                "browser.agents.connectors.recipe_http.ssl.create_default_context",
                return_value=context,
            ),
        ):
            result = self.http.request(
                method,
                url,
                headers=headers or {"Authorization": "Bearer SYNTHETIC_TOKEN"},
                body=body,
            )
            self.assertEqual(resolve.call_count, 1)
            return result
