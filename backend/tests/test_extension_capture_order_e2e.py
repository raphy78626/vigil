"""Capture order: "type, then Enter" must record the typed value before the Enter.

Regression for a bug found while recording the demo on TodoMVC: typed values
were debounced 800 ms and read afterwards, so a quick Enter was recorded first
and the value was read after the app had cleared the field. Replays then
pressed Enter on an empty input and every later step failed.

Loads the real unpacked extension; skipped when Chromium can't load extensions.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

EXTENSION_DIR = Path(__file__).resolve().parents[2] / "extension"

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Todo</title></head><body>
<input id="new" placeholder="What needs to be done?">
<ul id="list"></ul>
<script>
  document.getElementById('new').addEventListener('keydown', e => {
    if (e.key !== 'Enter' || !e.target.value) return;
    const li = document.createElement('li'); li.textContent = e.target.value;
    document.getElementById('list').appendChild(li);
    e.target.value = '';           // apps clear the field on Enter
  });
</script></body></html>"""


def _serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_typed_value_recorded_before_enter(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    bodies: list[str] = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.encode())

        def log_message(self, *a):
            pass

    class Backend(BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *a):
            pass

    site, backend = _serve(Site), _serve(Backend)
    try:
        with sync_api.sync_playwright() as p:
            try:
                ctx = p.chromium.launch_persistent_context(
                    str(tmp_path / "profile"), channel="chromium", headless=True,
                    args=[f"--disable-extensions-except={EXTENSION_DIR}", f"--load-extension={EXTENSION_DIR}"],
                )
            except Exception as e:  # pragma: no cover - environment dependent
                pytest.skip(f"Chromium with extensions unavailable: {e}")
            try:
                sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=10000)
                sw.evaluate(
                    """async (u) => { await _stateReady; state.allowlistedDomains=['127.0.0.1'];
                       state.backendUrl=u; state.ingestToken='t'; await clearAllEvents(); }""",
                    f"http://127.0.0.1:{backend.server_port}",
                )
                page = ctx.new_page()
                page.goto(f"http://127.0.0.1:{site.server_port}/")
                page.wait_for_timeout(500)
                for item in ("Buy groceries", "Book dentist"):
                    page.click("#new")
                    page.keyboard.type(item, delay=30)
                    page.keyboard.press("Enter")       # immediately, like a real user
                assert page.locator("#list li").count() == 2
                page.wait_for_timeout(1500)
                result = sw.evaluate("() => flushToBackend()")
            finally:
                ctx.close()
    finally:
        site.shutdown()
        backend.shutdown()

    assert result.get("ok"), result
    events = sorted((e for b in bodies for e in json.loads(b)["events"]), key=lambda e: e["timestamp"])
    seq = [(e["type"], (e.get("element") or {}).get("value") or e.get("key")) for e in events
           if e["type"] in ("input", "keypress")]
    assert seq == [
        ("input", "Buy groceries"), ("keypress", "Enter"),
        ("input", "Book dentist"), ("keypress", "Enter"),
    ], seq
