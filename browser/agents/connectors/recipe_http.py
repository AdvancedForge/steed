"""Public-address-pinned HTTPS for user-reviewed recipes, with no proxy or redirects."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from browser.agents.connectors.app_accounts import AccountError
from browser.agents.connectors.app_oauth import ApiError
from browser.agents.connectors.connector_recipes import (
    idempotency_header,
    page_cursor,
    query_parameter,
    recipe_endpoint,
    recipe_origin,
    request_path,
    static_request_headers,
)
from browser.agents.connectors.recipe_templates import json_template
from browser.agents.tasks.task_workspace import unique_object


def check_cancelled(cancelled):
    if cancelled is not None and cancelled.is_set():
        raise AccountError("Connection or app operation cancelled")


class RecipeHttp:
    def __init__(
        self,
        origin,
        *,
        token_endpoint="",
        query_parameters=None,
        post_rules=(),
        read_posts=None,
        request_headers=None,
    ):
        self.origin = recipe_origin(origin)
        self.token_endpoint = recipe_endpoint(token_endpoint) if token_endpoint else ""
        self.request_headers = (
            static_request_headers(request_headers)
            if request_headers is not None
            else ()
        )
        # Reviewed read POSTs have bounded bodies and no operation header.
        # The source reviewer must verify the service's actual endpoint semantics.
        self.read_posts = tuple(
            re.compile(
                re.escape(request_path(path, destination=True)).replace(
                    re.escape("{destination}"),
                    r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}",
                )
            )
            for path in read_posts or ()
        )
        self.query_parameters = {
            request_path(path): frozenset(query_parameter(p) for p in parameters)
            for path, parameters in (query_parameters or {}).items()
        }
        rules = []
        for rule in post_rules:
            if len(rule) not in (2, 3) or len(rule) == 3 and type(rule[2]) is not bool:
                raise ValueError("Use a reviewed POST rule")
            path, header = rule[:2]
            rules.append(
                (
                    request_path(path, destination=True),
                    idempotency_header(header) if header else "",
                    rule[2] if len(rule) == 3 else False,
                )
            )
        self.post_rules = tuple(rules)

    def read_rule(self, path):
        """True when this exact reviewed path may receive a typed read body."""
        return any(
            pattern.fullmatch(path) and ".." not in path for pattern in self.read_posts
        )

    def post_rule(self, path, headers, payload):
        for template, header, nested in self.post_rules:
            pattern = re.escape(template).replace(
                re.escape("{destination}"), r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}"
            )
            required = (
                {"Authorization", "Content-Type"}
                | ({header} if header else set())
                | {name for name, _ in self.request_headers}
            )
            if (
                re.fullmatch(pattern, path)
                and ".." not in path
                and set(headers) == required
            ):
                if nested:
                    json_template(payload, bindings=False)
                elif (
                    not isinstance(payload, dict)
                    or not 1 <= len(payload) <= 10
                    or any(
                        not isinstance(v, str) or "\x00" in v for v in payload.values()
                    )
                ):
                    continue
                return header
        raise ValueError("POST path is not in the reviewed recipe")

    def request(self, method, url, *, headers=None, body=None, cancelled=None):
        parts = urlsplit(url)
        token_request = bool(
            self.token_endpoint and method == "POST" and url == self.token_endpoint
        )
        api_post = method == "POST" and not token_request
        read_post = self.read_rule(parts.path)
        target = parts.path
        if parts.query and not token_request:
            if api_post:
                raise ValueError("Recipe POST queries are not supported")
            query = parse_qs(
                parts.query,
                strict_parsing=True,
                max_num_fields=1,
                keep_blank_values=True,
            )
            if len(query) != 1:
                raise ValueError("Use one reviewed pagination query")
            parameter, values = next(iter(query.items()))
            if (
                parameter not in self.query_parameters.get(parts.path, ())
                or len(values) != 1
                or parts.query != urlencode({parameter: page_cursor(values[0])})
            ):
                raise ValueError("Query differs from the reviewed pagination parameter")
            target += "?" + parts.query
        if (
            not token_request
            and (
                (method != "GET" and not api_post)
                or (not api_post and body is not None)
                or url != self.origin + target
            )
            or not parts.path.startswith("/")
            or parts.path.startswith("//")
        ):
            raise ValueError(
                "Recipe request differs from its reviewed origin or method"
            )
        headers = headers or {}
        if not token_request and any(
            headers.get(name) != value for name, value in self.request_headers
        ):
            raise ValueError("Request headers differ from the reviewed recipe")
        if token_request:
            if (
                headers != {"Content-Type": "application/x-www-form-urlencoded"}
                or not isinstance(body, bytes)
                or not 1 <= len(body) <= 32768
                or not body.isascii()
            ):
                raise ValueError("Use a bounded trusted token exchange form")
        elif api_post:
            if not isinstance(body, bytes) or not 1 <= len(body) <= 16384:
                raise ValueError("Use a bounded JSON POST")
            payload = json.loads(body, object_pairs_hook=unique_object)
            header = "" if read_post else self.post_rule(parts.path, headers, payload)
            if read_post:
                # A typed read body is a literal JSON template built by trusted code.
                from browser.agents.connectors.connector_recipes import read_request

                read_request(payload, bindings=False)
            required = (
                {"Authorization", "Content-Type"}
                | ({header} if header else set())
                | {name for name, _ in self.request_headers}
            )
            if (
                set(headers) != required
                or headers.get("Content-Type") != "application/json"
                or not isinstance(headers.get("Authorization"), str)
                or not re.fullmatch(
                    r"Bearer [A-Za-z0-9._~+/-]{8,8192}={0,2}", headers["Authorization"]
                )
                or header
                and (
                    not isinstance(headers[header], str)
                    or not re.fullmatch(r"[a-f0-9]{32}", headers[header])
                )
                or not isinstance(body, bytes)
                or not 1 <= len(body) <= 16384
            ):
                raise ValueError("Use the reviewed JSON POST and trusted operation ID")
        elif set(headers) - (
            {"Authorization", "Accept"} | {name for name, _ in self.request_headers}
        ):
            raise ValueError("Unsupported recipe headers")
        check_cancelled(cancelled)
        deadline = time.monotonic() + 10
        connection, channel, response = None, None, None
        try:
            addresses = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
            if (
                not addresses
                or len(addresses) > 32
                or any(
                    not ipaddress.ip_address(a[4][0]).is_global
                    or ipaddress.ip_address(a[4][0]).is_multicast
                    or ipaddress.ip_address(a[4][0]).is_reserved
                    or ipaddress.ip_address(a[4][0]).is_unspecified
                    or getattr(ipaddress.ip_address(a[4][0]), "is_site_local", False)
                    or getattr(ipaddress.ip_address(a[4][0]), "ipv4_mapped", None)
                    is not None
                    for a in addresses
                )
            ):
                raise ApiError()
            check_cancelled(cancelled)
            if time.monotonic() >= deadline:
                raise ApiError()
            family, kind, protocol, _, address = addresses[0]
            channel = socket.socket(family, kind, protocol)
            channel.settimeout(max(0.01, deadline - time.monotonic()))
            channel.connect(address)  # Numeric validated address: no second DNS lookup.
            context = ssl.create_default_context()
            context.set_alpn_protocols(["http/1.1"])
            channel = context.wrap_socket(channel, server_hostname=parts.hostname)
            connection = http.client.HTTPConnection(parts.hostname, 443)
            connection.sock = channel
            check_cancelled(cancelled)
            if time.monotonic() >= deadline:
                raise ApiError()
            channel.settimeout(max(0.01, deadline - time.monotonic()))
            connection.request(
                method,
                target,
                headers={
                    "Host": parts.hostname,
                    "Accept": "application/json",
                    **headers,
                },
                body=body,
            )
            # HTTPConnection.getresponse() closes its socket immediately for
            # Connection: close / HTTP 1.0. Keep ownership until the bounded body
            # read finishes so its timeout remains adjustable between reads.
            response = http.client.HTTPResponse(channel, method=method)
            response.begin()
            if (
                response.status
                not in ((200,) if read_post else (200, 201) if api_post else (200,))
                or response.getheader("Content-Encoding", "identity") != "identity"
            ):
                raise ApiError(response.status)
            raw = bytearray()
            while True:
                check_cancelled(cancelled)
                if time.monotonic() >= deadline:
                    raise ApiError()
                channel.settimeout(max(0.01, deadline - time.monotonic()))
                data = response.read1(min(8192, 128 * 1024 + 1 - len(raw)))
                if not data:
                    break
                raw.extend(data)
                if len(raw) > 128 * 1024:
                    raise ApiError()
            check_cancelled(cancelled)
            return json.loads(
                raw,
                object_pairs_hook=unique_object,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError("Nonfinite response")
                ),
            )
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise ApiError() from None
        finally:
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()
            elif channel is not None:
                channel.close()
