"""Adversarial check of the extension's outbound payload.

Loads the real unpacked extension (../extension) into Chromium, drives a page
seeded with fake secrets, flushes to a stub backend, and asserts that none of
the secrets appear anywhere in the HTTP body the extension actually sent.

This tests the boundary that matters — what leaves the browser — rather than
what the dashboard or database shows.

Skipped automatically when Chromium can't load extensions in this environment.
Run alone: .venv/bin/python -m pytest tests/test_extension_privacy_e2e.py -v
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

EXTENSION_DIR = Path(__file__).resolve().parents[2] / "extension"

# Every one of these must be absent from the flushed payload.
SECRETS = {
    "email in URL/title/text/field": "alice.secret@example.com",
    "password field": "hunter2-SuperSecret",
    "card (name=card_number)": "4242 4242 4242 4242",
    "card digits": "4242424242424242",
    "CVC (autocomplete=cc-csc)": "CVC-913X",
    "OTP (name=otp)": "OTP-ZQX-778",
    "API key in free text": "sk_live_ABCDEF123456",
    "reset token in query": "tok9f8e7d6c5b4a39281706f5e4d3c2b1a0",
    "SSN in free-text field": "987-65-4321",
    "data-* attribute email": "carol.data@example.com",
    "masked-region text": "Secret Person",
    "masked-region field value": "masked-field-value",
    "open-shadow password": "shadow-open-pw",
    "closed-shadow custom element value": "closed-shadow-secret",
    "OAuth fragment token": "frag-access-token-xyz",
    "pushState session id": "sess-pushstate-0042",
    "href token": "href-token-5150",
}

FIXTURE_HTML = """<!doctype html>
<html><head><meta charset="utf-8">
<title>Account — alice.secret@example.com</title></head>
<body>
  <p>Signed in as <a id="me" href="/profile?email=alice.secret@example.com">alice.secret@example.com</a></p>
  <a id="reset" href="/reset?token=href-token-5150&next=/home">Reset password</a>
  <div id="user-card" data-user="carol.data@example.com" role="button" tabindex="0">Carol</div>

  <form id="f" onsubmit="return false">
    <label for="first">First name</label><input id="first" name="firstName">
    <input id="email" type="email" name="contact">
    <input id="pw" type="password" name="pw">
    <input id="card" name="card_number">
    <input id="cvc" autocomplete="cc-csc" name="c1">
    <input id="otp" name="otp">
    <textarea id="notes" name="notes"></textarea>
    <select id="plan" name="plan"><option>Free</option><option>Team</option></select>
    <button id="save" type="submit">Save</button>
  </form>

  <section data-vigil-mask>
    <button id="masked-btn">Secret Person</button>
    <input id="masked-input" name="nickname">
  </section>

  <open-pw></open-pw>
  <closed-field id="closed"></closed-field>

  <script>
    customElements.define('open-pw', class extends HTMLElement {
      connectedCallback() {
        const r = this.attachShadow({mode: 'open'});
        r.innerHTML = '<input id="inner-pw" type="password">';
      }
    });
    customElements.define('closed-field', class extends HTMLElement {
      constructor() { super(); this._v = ''; this.attachShadow({mode: 'closed'}).innerHTML = '<input>'; }
      get value() { return this._v; }
      set value(v) { this._v = v; }
    });
  </script>
</body></html>
"""


class _Recorder:
    def __init__(self):
        self.bodies: list[str] = []


def _start(handler_cls) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture()
def servers():
    rec = _Recorder()

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            body = FIXTURE_HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    class Backend(BaseHTTPRequestHandler):
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            rec.bodies.append(self.rfile.read(n).decode("utf-8", "replace"))
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *a):
            pass

    site, backend = _start(Site), _start(Backend)
    yield site, backend, rec
    site.shutdown()
    backend.shutdown()


def test_no_secret_leaves_the_browser(servers, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    site, backend, rec = servers
    site_url = f"http://127.0.0.1:{site.server_port}"
    backend_url = f"http://127.0.0.1:{backend.server_port}"

    with sync_api.sync_playwright() as p:
        try:
            ctx = p.chromium.launch_persistent_context(
                str(tmp_path / "profile"),
                channel="chromium",
                headless=True,
                args=[
                    f"--disable-extensions-except={EXTENSION_DIR}",
                    f"--load-extension={EXTENSION_DIR}",
                ],
            )
        except Exception as e:  # pragma: no cover - environment dependent
            pytest.skip(f"Chromium with extensions unavailable: {e}")

        try:
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=10000)
            # Approve the fixture site and point the worker at the stub backend.
            sw.evaluate(
                """async (backendUrl) => {
                    await _stateReady;
                    state.allowlistedDomains = ['127.0.0.1'];
                    state.backendUrl = backendUrl;
                    state.ingestToken = 'stub-backend-token';
                    await chrome.storage.local.set({allowlistedDomains: state.allowlistedDomains, backendUrl});
                    await clearAllEvents();
                }""",
                backend_url,
            )

            page = ctx.new_page()
            page.goto(
                f"{site_url}/account?token=tok9f8e7d6c5b4a39281706f5e4d3c2b1a0&email=alice.secret@example.com"
                f"&tab=billing#access_token=frag-access-token-xyz"
            )
            page.wait_for_timeout(500)

            def fill(selector, value):
                page.fill(selector, value)
                page.wait_for_timeout(1000)  # content script debounces input by 800ms

            fill("#first", "Zed")  # non-sensitive: must still be captured
            fill("#email", "alice.secret@example.com")
            fill("#pw", "hunter2-SuperSecret")
            fill("#card", "4242 4242 4242 4242")
            fill("#cvc", "CVC-913X")
            fill("#otp", "OTP-ZQX-778")
            fill("#notes", "key sk_live_ABCDEF123456 ssn 987-65-4321")
            page.select_option("#plan", "Team")
            fill("#masked-input", "masked-field-value")
            fill("open-pw #inner-pw", "shadow-open-pw")
            page.evaluate(
                """() => {
                    const el = document.getElementById('closed');
                    el.value = 'closed-shadow-secret';
                    el.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
                }"""
            )
            page.wait_for_timeout(1000)

            for sel in ("#me", "#user-card", "#masked-btn", "#save"):
                page.click(sel, no_wait_after=True)
            page.evaluate("() => { document.querySelector('#reset').click(); }")
            page.wait_for_timeout(300)
            page.goto(f"{site_url}/account")
            page.wait_for_timeout(500)
            page.evaluate("() => history.pushState({}, '', '/settings?session_id=sess-pushstate-0042')")
            page.wait_for_timeout(1500)

            result = sw.evaluate("() => flushToBackend()")
        finally:
            ctx.close()

    assert result.get("ok"), f"flush failed: {result}"
    assert rec.bodies, "extension sent nothing to the backend"
    body = "\n".join(rec.bodies)
    events = [e for b in rec.bodies for e in json.loads(b)["events"]]

    # Sanity: capture still works for ordinary data.
    types = {e["type"] for e in events}
    assert {"pageload", "input", "click"} <= types, types
    assert any((e.get("element") or {}).get("value") == "Zed" for e in events), "non-sensitive input lost"
    assert "tab=billing" in body, "non-sensitive query params should survive"

    leaks = {label: s for label, s in SECRETS.items() if s in body}
    assert not leaks, f"secrets leaked in outbound payload: {leaks}"
