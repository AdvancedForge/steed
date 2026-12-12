"""A local site with sign-in pages, for password tests."""

from http.server import BaseHTTPRequestHandler

LOGIN = b"""<title>Sign in</title><form method=post action=/home>
<input id=user name=username autocomplete=username>
<input id=pass name=password type=password autocomplete=current-password>
<button id=go>Sign in</button></form>"""
APP = b"""<title>App sign in</title><div id=box><input id=user name=email type=email>
<input id=pass type=password><button id=go type=button>Continue</button></div>
<script>go.onclick = () => setTimeout(() => box.remove(), 50);
pass.onkeydown = e => { if (e.key === 'Enter') go.onclick(); };</script>"""
CODE = b"""<title>Code</title><input id=code autocomplete=one-time-code>"""
HOME = b"<title>Home</title>Signed in"
# A sign-in form inside a web component's shadow root.
SHADOW = b"""<title>Component sign in</title><sign-in></sign-in><script>
customElements.define('sign-in', class extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: 'open'}).innerHTML = `<form method=post action=/home>
      <input id=user name=username autocomplete=username>
      <input id=pass name=password type=password autocomplete=current-password>
      <button id=go>Sign in</button></form>`;
  }
});
</script>"""


class Site(BaseHTTPRequestHandler):
    def respond(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/frame"):
            port = self.server.server_port
            # The embedded sign-in box comes from another origin (localhost).
            self.respond(
                f'<title>Shop</title><iframe src="http://localhost:{port}/login"'
                ' style="width:400px;height:200px"></iframe>'.encode()
            )
            return
        self.respond(
            {"/login": LOGIN, "/app": APP, "/code": CODE, "/shadow": SHADOW}.get(
                self.path, HOME
            )
        )

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.respond(HOME)

    def log_message(self, *args):
        pass
