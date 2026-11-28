"""Record a narrated demo of Vigil's privacy boundary (headed browser + MP4).

What it shows, in a real Chromium window with the real unpacked extension:
  1. A test page whose URL, title and links carry fake secrets.
  2. Secrets being typed into password / card / CVC / OTP / free-text fields,
     a data-vigil-mask region, and a shadow-DOM password input.
  3. The extension flushing its buffer to a stub backend.
  4. A results page built from the *actual HTTP body* the extension sent:
     each secret checked against the payload, plus excerpts of what was sent.

Usage (from backend/):
    .venv/bin/python scripts/record_privacy_demo.py [--out ../demo/vigil-privacy-demo.mp4] [--headless]
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
EXTENSION_DIR = ROOT / "extension"
W, H = 1280, 800

SECRETS = [
    ("Email (URL, title, link, field)", "alice.secret@example.com"),
    ("Password field", "hunter2-SuperSecret"),
    ("Card number (name=card_number)", "4242 4242 4242 4242"),
    ("CVC (autocomplete=cc-csc)", "CVC-913X"),
    ("One-time code (name=otp)", "OTP-ZQX-778"),
    ("API key typed in notes", "sk_live_ABCDEF123456"),
    ("SSN typed in notes", "987-65-4321"),
    ("Reset token in page URL", "tok9f8e7d6c5b4a39281706f5e4d3c2b1a0"),
    ("OAuth token in URL fragment", "frag-access-token-xyz"),
    ("Token in a link href", "href-token-5150"),
    ("Email in a data-* attribute", "carol.data@example.com"),
    ("Text inside data-vigil-mask", "Secret Person"),
    ("Value inside data-vigil-mask", "masked-field-value"),
    ("Shadow-DOM password", "shadow-open-pw"),
    ("Session id via pushState", "sess-pushstate-0042"),
]

STYLE = """
  * { box-sizing: border-box; }
  body { margin: 0; font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
         background: #f4f5f7; color: #1d2433; }
  #cap { position: fixed; top: 0; left: 0; right: 0; z-index: 10; padding: 14px 28px;
         background: #111827; color: #f9fafb; display: flex; gap: 14px; align-items: center;
         box-shadow: 0 2px 10px rgba(0,0,0,.25); min-height: 64px; }
  #cap .tag { background: #6366f1; color: white; font-weight: 700; font-size: 12px;
              letter-spacing: .08em; padding: 4px 9px; border-radius: 4px; white-space: nowrap; }
  #cap .step { color: #a5b4fc; font-weight: 600; white-space: nowrap; }
  #cap .msg { font-size: 17px; }
  main { max-width: 980px; margin: 92px auto 40px; display: grid;
         grid-template-columns: 1fr 1fr; gap: 20px; padding: 0 20px; }
  .card { background: white; border-radius: 10px; padding: 18px 22px;
          box-shadow: 0 1px 3px rgba(0,0,0,.08); }
  .card h2 { margin: 0 0 12px; font-size: 15px; text-transform: uppercase;
             letter-spacing: .06em; color: #6b7280; }
  label { display: block; font-size: 13px; color: #4b5563; margin: 10px 0 4px; }
  input, textarea, select { width: 100%; padding: 8px 10px; font: inherit;
         border: 1px solid #d1d5db; border-radius: 6px; }
  textarea { height: 64px; }
  .masked { border: 2px dashed #f59e0b; background: #fffbeb; }
  .hint { font-size: 12px; color: #92400e; }
  a { color: #4f46e5; }
  button { margin-top: 12px; padding: 8px 14px; border: 0; border-radius: 6px;
           background: #4f46e5; color: white; font: inherit; cursor: pointer; }
  .focus { outline: 3px solid #f59e0b; outline-offset: 2px; }
"""

FIXTURE_HTML = f"""<!doctype html>
<html><head><meta charset="utf-8">
<title>Account settings — alice.secret@example.com</title>
<style>{STYLE}</style></head>
<body>
  <div id="cap" data-vigil-mask><span class="tag">VIGIL PRIVACY DEMO</span>
    <span class="step" id="cap-step"></span><span class="msg" id="cap-msg">Loading…</span></div>
  <main>
    <section class="card">
      <h2>Profile</h2>
      <p style="margin:0">Signed in as <a id="me" href="/profile?email=alice.secret@example.com">alice.secret@example.com</a></p>
      <div id="user-card" data-user="carol.data@example.com" role="button" tabindex="0"
           style="margin-top:8px;color:#4f46e5;cursor:pointer">Team member: Carol</div>
      <form id="f" onsubmit="return false">
        <label for="first">First name</label><input id="first" name="firstName">
        <label for="email">Email</label><input id="email" type="email" name="contact">
        <label for="pw">Password</label><input id="pw" type="password" name="pw">
        <label for="plan">Plan</label>
        <select id="plan" name="plan"><option>Free</option><option>Team</option></select>
        <button id="save" type="submit">Save profile</button>
      </form>
    </section>
    <section class="card">
      <h2>Billing</h2>
      <label for="card">Card number</label><input id="card" name="card_number">
      <label for="cvc">CVC</label><input id="cvc" autocomplete="cc-csc" name="c1">
      <label for="otp">One-time code</label><input id="otp" name="otp">
      <label for="notes">Notes</label><textarea id="notes" name="notes"></textarea>
      <p><a id="reset" href="/reset?token=href-token-5150&next=/home">Reset password</a></p>
    </section>
    <section class="card masked" data-vigil-mask>
      <h2>Private notes</h2>
      <div class="hint">This card has <code>data-vigil-mask</code></div>
      <button id="masked-btn">Secret Person</button>
      <label for="masked-input">Nickname</label><input id="masked-input" name="nickname">
    </section>
    <section class="card">
      <h2>Web component</h2>
      <div class="hint" style="color:#4b5563">Password input inside an open shadow root</div>
      <open-pw></open-pw>
    </section>
  </main>
  <script>
    customElements.define('open-pw', class extends HTMLElement {{
      connectedCallback() {{
        const r = this.attachShadow({{mode: 'open'}});
        r.innerHTML = '<style>input{{width:100%;padding:8px 10px;font:inherit;border:1px solid #d1d5db;border-radius:6px;margin-top:8px}}</style><input id="inner-pw" type="password" placeholder="Shadow password">';
      }}
    }});
    window.caption = (step, msg) => {{
      document.getElementById('cap-step').textContent = step;
      document.getElementById('cap-msg').textContent = msg;
    }};
  </script>
</body></html>
"""


def _highlight(s: str) -> str:
    out = html.escape(s)
    for ph in ("[REDACTED]", "[EMAIL]", "[CARD]", "[SSN]", "[SECRET]", "[TOKEN]", "[MASKED]", "[PHONE]", "[JWT]"):
        out = out.replace(html.escape(ph), f'<mark>{html.escape(ph)}</mark>')
    return out


def build_results_html(bodies: list[str]) -> str:
    blob = "\n".join(bodies)
    events = [e for b in bodies for e in json.loads(b).get("events", [])]
    events.sort(key=lambda e: e.get("timestamp") or 0)  # IndexedDB returns them keyed by random id
    rows = []
    leaked = 0
    for label, secret in SECRETS:
        found = secret in blob
        leaked += found
        badge = '<span class="bad">LEAKED</span>' if found else '<span class="ok">not sent ✓</span>'
        rows.append(f"<tr><td>{html.escape(label)}</td><td><code>{html.escape(secret)}</code></td><td class='badge'>{badge}</td></tr>")

    samples = []
    pl = next((e for e in events if e.get("type") == "pageload" and "access_token" in e.get("url", "")),
              next((e for e in events if e.get("type") == "pageload"), None))
    if pl:
        samples.append(("pageload · url", pl.get("url", "")))
        samples.append(("pageload · pageTitle", pl.get("pageTitle", "")))
    seen = set()
    for e in events:
        el = e.get("element") or {}
        sel = el.get("selectors") or {}
        name = sel.get("name") or sel.get("label") or sel.get("placeholder") or el.get("tagName")
        if e.get("type") == "input" and name not in seen:
            seen.add(name)
            samples.append((f"input · {name}", str(el.get("value"))))
        if e.get("type") == "click" and sel.get("href") and "href" not in seen:
            seen.add("href")
            samples.append(("click · href", sel["href"]))
        if e.get("type") == "click" and sel.get("text") == "[MASKED]" and "masked" not in seen:
            seen.add("masked")
            samples.append(("click · text (masked region)", sel["text"]))
    after_push = [e for e in events if "/settings" in (e.get("url") or "")]
    if after_push:
        samples.append((f"{after_push[-1]['type']} · url (after pushState)", after_push[-1]["url"]))
    sample_rows = "".join(
        f"<tr><td class='k'>{html.escape(k)}</td><td><code>{_highlight(v)}</code></td></tr>" for k, v in samples
    )

    verdict_cls = "ok" if leaked == 0 else "bad"
    verdict = (f"0 of {len(SECRETS)} secrets left the browser" if leaked == 0
               else f"{leaked} of {len(SECRETS)} secrets leaked")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Outbound payload check</title>
<style>{STYLE}
  main {{ display:block; max-width: 1160px; margin: 92px auto 40px; }}
  h1 {{ font-size: 30px; margin: 0 0 6px; }} h1.ok {{ color:#047857 }} h1.bad {{ color:#b91c1c }}
  .sub {{ color:#6b7280; margin-bottom:18px }}
  main {{ margin-top: 84px }} h1 {{ font-size: 26px }} .sub {{ margin-bottom: 12px }}
  .card {{ padding: 12px 16px }}
  .cols {{ display:grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr); gap:16px }}
  table {{ width:100%; border-collapse: collapse; font-size: 12px; table-layout: auto }}
  td {{ padding: 3px 5px; border-bottom: 1px solid #eef0f3; vertical-align: top }}
  td.badge {{ white-space: nowrap }}
  td.k {{ color:#6b7280; white-space:nowrap }}
  code {{ font: 12px ui-monospace, Menlo, monospace; word-break: break-all }}
  .ok {{ color:#047857; font-weight:600 }} .bad {{ color:#b91c1c; font-weight:700 }}
  mark {{ background:#dcfce7; color:#065f46; padding:0 2px; border-radius:3px; font-weight:600 }}
</style></head><body>
<div id="cap"><span class="tag">VIGIL PRIVACY DEMO</span><span class="step">Result</span>
<span class="msg">Checked against the exact HTTP body the extension POSTed to the backend</span></div>
<main>
  <h1 class="{verdict_cls}">{verdict}</h1>
  <div class="sub">{len(events)} events captured and flushed · {len(blob):,} bytes inspected</div>
  <div class="cols">
    <section class="card"><h2>Seeded secrets</h2><table>{''.join(rows)}</table></section>
    <section class="card"><h2>What the extension actually sent</h2><table>{sample_rows}</table></section>
  </div>
</main></body></html>"""


def serve(handler_cls) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "demo" / "vigil-privacy-demo.mp4"))
    ap.add_argument("--headless", action="store_true", help="don't open a visible window")
    args = ap.parse_args()

    bodies: list[str] = []
    results_html = {"page": "<p>No flush yet</p>"}

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            body = FIXTURE_HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    class Backend(BaseHTTPRequestHandler):
        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            bodies.append(self.rfile.read(n).decode("utf-8", "replace"))
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def do_GET(self):
            body = results_html["page"].encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    site, backend = serve(Site), serve(Backend)
    site_url = f"http://127.0.0.1:{site.server_port}"
    backend_url = f"http://127.0.0.1:{backend.server_port}"

    video_dir = Path(tempfile.mkdtemp(prefix="vigil-demo-video-"))
    profile = Path(tempfile.mkdtemp(prefix="vigil-demo-profile-"))

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(profile),
            channel="chromium",
            headless=args.headless,
            viewport={"width": W, "height": H},
            record_video_dir=str(video_dir),
            record_video_size={"width": W, "height": H},
            args=[
                f"--disable-extensions-except={EXTENSION_DIR}",
                f"--load-extension={EXTENSION_DIR}",
                f"--window-size={W},{H + 90}",
            ],
        )
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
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

        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        n = {"i": 0}

        def cap(msg: str, hold: int = 1600):
            n["i"] += 1
            page.evaluate("([s, m]) => window.caption(s, m)", [f"Step {n['i']}", msg])
            page.wait_for_timeout(hold)

        def typed(selector: str, value: str, msg: str):
            cap(msg, 900)
            loc = page.locator(selector)
            loc.scroll_into_view_if_needed()
            loc.evaluate("el => el.classList.add('focus')")
            loc.click()
            loc.press_sequentially(value, delay=55)
            page.wait_for_timeout(1100)  # content script debounces input by 800 ms
            loc.evaluate("el => el.classList.remove('focus')")

        page.goto(
            f"{site_url}/account?token=tok9f8e7d6c5b4a39281706f5e4d3c2b1a0"
            f"&email=alice.secret@example.com&tab=billing#access_token=frag-access-token-xyz"
        )
        page.wait_for_timeout(800)
        cap("Real Vigil extension loaded. This page's URL and title already carry a reset token, an OAuth token and an email.", 3200)

        typed("#first", "Zed", "An ordinary field — Vigil should capture this value as-is.")
        typed("#email", "alice.secret@example.com", "Typing an email address…")
        typed("#pw", "hunter2-SuperSecret", "Typing a password…")
        page.select_option("#plan", "Team")
        typed("#card", "4242 4242 4242 4242", "Typing a card number…")
        typed("#cvc", "CVC-913X", "Typing a CVC (autocomplete=cc-csc)…")
        typed("#otp", "OTP-ZQX-778", "Typing a one-time code…")
        typed("#notes", "key sk_live_ABCDEF123456 ssn 987-65-4321",
              "Pasting an API key and an SSN into a free-text notes field…")
        typed("#masked-input", "masked-field-value",
              "Typing inside a region marked data-vigil-mask…")
        cap("Clicking a button whose label is inside the masked region…", 900)
        page.click("#masked-btn")
        typed("open-pw #inner-pw", "shadow-open-pw", "Typing a password inside a web component's shadow DOM…")

        cap("Clicking links and elements that carry emails and tokens in href / data-* attributes…", 900)
        page.click("#me", no_wait_after=True)
        page.wait_for_timeout(500)
        page.click("#user-card")
        page.wait_for_timeout(500)
        page.evaluate("() => document.querySelector('#reset').click()")
        page.wait_for_timeout(500)
        page.goto(f"{site_url}/account")
        page.wait_for_timeout(600)
        cap("A single-page-app route change puts a session id in the URL…", 900)
        page.evaluate("() => history.pushState({}, '', '/settings?session_id=sess-pushstate-0042')")
        page.wait_for_timeout(600)
        page.click("#save")  # an event on the new URL, so its session id is really in the payload
        page.wait_for_timeout(1200)

        cap("Flushing everything the extension recorded to the backend…", 1200)
        result = sw.evaluate("() => flushToBackend()")
        print("flush:", result)
        results_html["page"] = build_results_html(bodies)
        page.goto(f"{backend_url}/results")
        page.wait_for_timeout(7000)
        ctx.close()

    site.shutdown()
    backend.shutdown()

    webms = sorted(video_dir.glob("*.webm"), key=lambda f: f.stat().st_size, reverse=True)
    if not webms:
        print("no video recorded")
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(webms[0]),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", str(out)],
        check=True,
    )
    shutil.rmtree(video_dir, ignore_errors=True)
    shutil.rmtree(profile, ignore_errors=True)

    blob = "\n".join(bodies)
    leaks = [label for label, s in SECRETS if s in blob]
    print(f"video: {out}")
    print(f"leaks: {leaks or 'none'}")
    print(f"event captured after pushState: {'/settings' in blob}")
    return 0 if not leaks else 2


if __name__ == "__main__":
    raise SystemExit(main())
