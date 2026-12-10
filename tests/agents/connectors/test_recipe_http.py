"""Real HTTPS framing/TLS plus DNS, redirect, size and credential containment."""

import json
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from browser.agents.connectors.app_accounts import AccountError
from browser.agents.connectors.app_oauth import ApiError
from browser.agents.connectors.recipe_http import RecipeHttp


class RecipeHttpTests(unittest.TestCase):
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

    def test_verified_tls_uses_pinned_numeric_address_and_reviewed_host(self):
        self.assertEqual(self.request(), {"text": "SYNTHETIC_DATA"})
        self.assertEqual(self.calls[0][0], "/note")
        self.assertEqual(self.calls[0][1]["Host"], "api.fixture.example")
        self.assertEqual(self.calls[0][1]["Authorization"], "Bearer SYNTHETIC_TOKEN")

    def test_adapter_continuation_reaches_reviewed_https_path_with_cursor_only_body(
        self,
    ):
        from app_connector_support import MemorySecrets

        from browser.agents.connectors.app_accounts import AccountStore
        from browser.agents.connectors.connector_recipes import (
            RECIPE_CONTINUATION_EXAMPLE,
            RecipeStore,
            parse_recipe,
        )
        from browser.agents.connectors.connectors import ConnectorRequest
        from browser.agents.connectors.recipe_connector import (
            RecipeConnector,
            connect_recipe,
        )
        from browser.agents.connectors.recipe_oauth import token_http

        recipe = parse_recipe(json.dumps(RECIPE_CONTINUATION_EXAMPLE).encode())
        self.http = token_http(recipe)
        self.responses = {
            "/me": b'{"id":"u-1","name":"Fixture"}',
            "/notes/search": b'{"ok":true,"items":[{"id":"n1"}],"cursor":"PAGE2","has_more":true}',
            "/notes/search/continue": b'{"ok":true,"items":[],"cursor":"LAST","has_more":false}',
        }
        owner = self

        class Transport:
            def request(self, method, url, *, headers=None, body=None, cancelled=None):
                return owner.request(method=method, url=url, headers=headers, body=body)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = RecipeStore(root / "recipes.json")
            catalog.install(recipe)
            accounts = AccountStore(root / "accounts.json", MemorySecrets())
            transport, cancelled = Transport(), threading.Event()
            account = connect_recipe(
                recipe,
                catalog,
                accounts,
                "SYNTHETIC_TOKEN",
                ["search_notes"],
                cancelled,
                http=transport,
            )
            adapter = RecipeConnector(
                recipe, catalog, account, accounts, http=transport
            )
            request = ConnectorRequest(
                "read-1",
                account.connector,
                "search_notes",
                "read",
                "account",
                None,
                inputs={"query": "budget"},
            )
            result = json.loads(
                adapter.execute(recipe.tools[0], request, cancelled).text
            )
        self.assertEqual(result["notes"], [{"id": "n1"}])
        self.assertEqual(result["_pagination"], {"pages": 2, "more_available": False})
        self.assertEqual(
            [json.loads(b) for b in self.forms],
            [
                {
                    "text": "budget",
                    "limit": 10,
                    "include_archived": False,
                    "cursor": None,
                },
                {"cursor": "PAGE2"},
            ],
        )
        self.assertEqual(
            [path for path, _ in self.calls if path != "/me"],
            ["/notes/search", "/notes/search/continue"],
        )
        for _, headers in self.calls:
            self.assertEqual(headers["Notion-Version"], "2025-09-03")
            self.assertNotIn("Cookie", headers)
            self.assertNotIn("Idempotency-Key", headers)

    def test_untrusted_certificate_cannot_receive_authorization(self):
        with self.assertRaises(ApiError):
            self.request(trusted=False)
        self.assertEqual(self.calls, [])

    def test_only_reviewed_canonical_cursor_queries_are_sent_over_tls(self):
        self.http = RecipeHttp(
            "https://api.fixture.example", query_parameters={"/notes": {"cursor"}}
        )
        url = "https://api.fixture.example/notes?cursor=PAGE_2%2F%2B%3F%3D%26"
        self.assertEqual(self.request(url=url), {"text": "SYNTHETIC_DATA"})
        self.assertEqual(self.calls[0][0], "/notes?cursor=PAGE_2%2F%2B%3F%3D%26")
        for path in (
            "/notes?other=1",
            "/notes?cursor=a&cursor=b",
            "/notes?cursor=",
            "/foreign?cursor=a",
            "/notes?cursor=%2f",
            "/notes?cursor=" + "x" * 513,
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.http.request("GET", "https://api.fixture.example" + path)
        self.assertEqual(len(self.calls), 1)

    def test_token_exchange_is_pinned_to_its_own_reviewed_domain_and_form(self):
        endpoint = "https://auth.fixture.example/token"
        self.http = RecipeHttp("https://api.fixture.example", token_endpoint=endpoint)
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        body = b"grant_type=authorization_code&code=SYNTHETIC_CODE&code_verifier=SYNTHETIC_VERIFIER"
        self.assertEqual(
            self.request(method="POST", url=endpoint, headers=headers, body=body),
            {"text": "SYNTHETIC_DATA"},
        )
        self.assertEqual(self.calls[0][1]["Host"], "auth.fixture.example")
        self.assertNotIn("Authorization", self.calls[0][1])
        self.assertEqual(self.forms, [body])
        for url, sent_headers, sent_body in (
            (endpoint + "?x=1", headers, body),
            ("https://api.fixture.example/token", headers, body),
            (endpoint, {**headers, "Authorization": "Bearer SYNTHETIC_TOKEN"}, body),
            (endpoint, headers, b"x" * 32769),
            (endpoint, headers, b"\xff"),
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.http.request("POST", url, headers=sent_headers, body=sent_body)
        self.status = 302
        with self.assertRaises(ApiError):
            self.request(method="POST", url=endpoint, headers=headers, body=body)
        self.assertEqual(len(self.calls), 2)

    def test_authenticated_redirect_is_not_followed_or_retried(self):
        self.status = 302
        with self.assertRaises(ApiError):
            self.request()
        self.assertEqual(len(self.calls), 1)

    def test_reviewed_json_post_is_pinned_with_exact_body_and_operation_header(self):
        self.http = RecipeHttp(
            "https://api.fixture.example",
            post_rules=[
                ("/notes", "Idempotency-Key"),
                ("/folders/{destination}/notes", ""),
            ],
        )
        headers = {
            "Authorization": "Bearer SYNTHETIC_TOKEN",
            "Content-Type": "application/json",
            "Idempotency-Key": "a" * 32,
        }
        body = b'{"title":"Fixture", "body":"draft\\nwith quotes \\""}'
        self.status = 201
        self.assertEqual(
            self.request(
                method="POST",
                url="https://api.fixture.example/notes",
                headers=headers,
                body=body,
            ),
            {"text": "SYNTHETIC_DATA"},
        )
        self.assertEqual(self.forms, [body])
        self.assertEqual(self.calls[0][1]["Host"], "api.fixture.example")
        self.assertEqual(self.calls[0][1]["Idempotency-Key"], "a" * 32)
        for url, bad_headers, bad_body in (
            ("https://foreign.example/notes", headers, body),
            ("https://api.fixture.example/foreign", headers, body),
            ("https://api.fixture.example/notes?cursor=x", headers, body),
            (
                "https://api.fixture.example/notes",
                {**headers, "Cookie": "private"},
                body,
            ),
            (
                "https://api.fixture.example/notes",
                {**headers, "Idempotency-Key": "x\r\nHost: foreign.example"},
                body,
            ),
            (
                "https://api.fixture.example/notes",
                headers,
                b'{"body": {"nested": "unsupported"}}',
            ),
            ("https://api.fixture.example/notes", headers, b'{"body":"a","body":"b"}'),
            ("https://api.fixture.example/notes", headers, b"x" * 16385),
            (
                "https://api.fixture.example/folders/../notes",
                {k: v for k, v in headers.items() if k != "Idempotency-Key"},
                body,
            ),
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.http.request("POST", url, headers=bad_headers, body=bad_body)
        self.assertEqual(len(self.calls), 1)
        self.request(
            method="POST",
            url="https://api.fixture.example/folders/folder-1/notes",
            headers={k: v for k, v in headers.items() if k != "Idempotency-Key"},
            body=body,
        )
        self.assertEqual(len(self.calls), 2)

    def test_post_error_redirect_accepted_or_empty_reply_never_retries(self):
        self.http = RecipeHttp(
            "https://api.fixture.example", post_rules=[("/notes", "")]
        )
        headers = {
            "Authorization": "Bearer SYNTHETIC_TOKEN",
            "Content-Type": "application/json",
        }
        for status in (202, 204, 302, 401, 500):
            self.status = status
            with self.subTest(status=status), self.assertRaises(ApiError):
                self.request(
                    method="POST",
                    url="https://api.fixture.example/notes",
                    headers=headers,
                    body=b'{"body":"draft"}',
                )
        self.assertEqual(len(self.calls), 5)

    def test_shared_post_paths_can_use_distinct_reviewed_operation_headers(self):
        self.http = RecipeHttp(
            "https://api.fixture.example",
            post_rules=[
                ("/notes", ""),
                ("/notes", "Idempotency-Key"),
                ("/notes", "X-Request-ID"),
            ],
        )
        for header in ("", "Idempotency-Key", "X-Request-ID"):
            headers = {
                "Authorization": "Bearer SYNTHETIC_TOKEN",
                "Content-Type": "application/json",
            }
            if header:
                headers[header] = "a" * 32
            self.request(
                method="POST",
                url="https://api.fixture.example/notes",
                headers=headers,
                body=b'{"body":"draft"}',
            )
        self.assertEqual(len(self.calls), 3)

    def test_empty_read_objects_and_null_identity_are_framed_as_exact_json(self):
        self.http = RecipeHttp("https://api.fixture.example", read_posts=["/users/me"])
        headers = {
            "Authorization": "Bearer SYNTHETIC_TOKEN",
            "Content-Type": "application/json",
        }
        for body in (b"null", b"{}"):
            self.request(
                method="POST",
                url="https://api.fixture.example/users/me",
                headers=headers,
                body=body,
            )
        self.assertEqual(self.forms, [b"null", b"{}"])
        self.assertTrue(all("Idempotency-Key" not in item[1] for item in self.calls))

    def test_reviewed_typed_read_posts_are_pinned_without_an_operation_header(self):
        self.http = RecipeHttp(
            "https://api.fixture.example",
            read_posts=["/notes/search", "/users/me", "/folders/{destination}/notes"],
        )
        headers = {
            "Authorization": "Bearer SYNTHETIC_TOKEN",
            "Content-Type": "application/json",
        }
        body = b'{"text":"budget","limit":10,"cursor":null}'
        self.assertEqual(
            self.request(
                method="POST",
                url="https://api.fixture.example/notes/search",
                headers=headers,
                body=body,
            ),
            {"text": "SYNTHETIC_DATA"},
        )
        self.assertEqual(self.forms, [body])
        self.assertNotIn("Idempotency-Key", self.calls[0][1])
        self.request(
            method="POST",
            url="https://api.fixture.example/users/me",
            headers=headers,
            body=b'{"null":null}',
        )
        self.request(
            method="POST",
            url="https://api.fixture.example/folders/folder-1/notes",
            headers=headers,
            body=body,
        )
        for url, bad_headers, bad_body in (
            (
                "https://api.fixture.example/notes/search",
                {**headers, "Cookie": "p"},
                body,
            ),
            (
                "https://api.fixture.example/notes/search",
                {**headers, "Idempotency-Key": "a" * 32},
                body,
            ),
            ("https://api.fixture.example/notes/search?cursor=x", headers, body),
            ("https://api.fixture.example/unreviewed", headers, body),
            ("https://api.fixture.example/folders/../notes", headers, body),
            (
                "https://api.fixture.example/users/me",
                headers,
                b'{"a":"1","b":"2","c":"3","d":"4","e":"5","f":"6","g":"7","h":"8","i":"9","j":"10","k":"11"}',
            ),
            ("https://api.fixture.example/notes/search", headers, b"x" * 16385),
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.http.request("POST", url, headers=bad_headers, body=bad_body)
        self.assertEqual(len(self.calls), 3)
        self.status = 201
        with self.assertRaises(ApiError):
            self.request(
                method="POST",
                url="https://api.fixture.example/notes/search",
                headers=headers,
                body=body,
            )
        self.assertEqual(len(self.calls), 4)

    def test_private_mixed_mapped_multicast_and_empty_dns_answers_are_denied_before_connect(
        self,
    ):
        for addresses in (
            [],
            ["127.0.0.1"],
            ["10.0.0.1"],
            ["9.9.9.9", "192.168.1.1"],
            ["169.254.169.254"],
            ["224.0.0.1"],
            ["::ffff:9.9.9.9"],
            ["::1"],
            ["fec0::1"],
        ):
            self.resolved = [
                (
                    socket.AF_INET6 if ":" in address else socket.AF_INET,
                    socket.SOCK_STREAM,
                    0,
                    "",
                    (address, 443),
                )
                for address in addresses
            ]
            with self.subTest(addresses=addresses), self.assertRaises(ApiError):
                self.request()
        self.assertEqual(self.calls, [])

    def test_wrong_origin_method_body_query_and_headers_are_rejected(self):
        for method, url, kwargs in (
            ("GET", "https://foreign.example/note", {}),
            ("POST", "https://api.fixture.example/note", {}),
            ("GET", "https://api.fixture.example/note", {"body": b"data"}),
            ("GET", "https://api.fixture.example/note?x=1", {}),
            (
                "GET",
                "https://api.fixture.example/note",
                {"headers": {"Host": "foreign.example"}},
            ),
        ):
            with self.subTest(url=url, method=method), self.assertRaises(ValueError):
                self.http.request(method, url, **kwargs)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(AccountError):
            self.http.request(
                "GET", "https://api.fixture.example/note", cancelled=cancelled
            )
        self.assertEqual(self.calls, [])

    def test_oversized_compressed_duplicate_nonfinite_and_non_json_responses_fail(self):
        for body, encoding in (
            (b"x" * (128 * 1024 + 1), None),
            (b"compressed", "gzip"),
            (b'{"x":1,"x":2}', None),
            (b'{"x":NaN}', None),
            (b"not JSON", None),
        ):
            self.body, self.encoding = body, encoding
            with (
                self.subTest(body=body[:24], encoding=encoding),
                self.assertRaises(ApiError),
            ):
                self.request()
