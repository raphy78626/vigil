# Vigil end-to-end demo, driven in the user's real Chrome through browser-harness.
#
#   browser-harness < backend/scripts/vigil_demo_harness.py
#
# Env: VIGIL_EXT (extension id), VIGIL_LOGIN (dashboard login token),
#      VIGIL_INGEST (ingest token), FRAMES (output dir for frames + frames.json).
# Then: python3 backend/scripts/assemble_demo.py $FRAMES demo/vigil-demo.mp4
#
# Flow: empty workspace -> extension setup -> a teammate uses TodoMVC and
# the-internet -> Flush -> journeys appear -> reviewer corrects a name ->
# journey steps -> exported Playwright test -> live replay -> judge verdict.
# Wrapped in run() because browser-harness exec()s this file inside a function.


def run():
    import base64, json, os, time, urllib.request

    EXT = os.environ["VIGIL_EXT"]
    LOGIN = os.environ["VIGIL_LOGIN"]
    INGEST = os.environ["VIGIL_INGEST"]
    OUT = os.environ["FRAMES"]
    DASH = "http://127.0.0.1:8000"
    os.makedirs(OUT, exist_ok=True)
    frames, st = [], {"n": 0, "ff": False, "step": 0}

    # ---------- recording ----------
    def snap():
        r = cdp("Page.captureScreenshot", format="jpeg", quality=85)
        p = f"{OUT}/f{st['n']:05d}.jpg"
        with open(p, "wb") as f:
            f.write(base64.b64decode(r["data"]))
        frames.append({"t": time.time(), "file": os.path.basename(p), "ff": st["ff"]})
        st["n"] += 1

    def hold(sec):
        end = time.time() + sec
        snap()
        while time.time() < end:
            snap()

    # ---------- overlay: caption bar + cursor (never captured: data-vigil-mask) ----------
    OVERLAY = r"""(() => {
      if (document.getElementById('vg-demo-cap')) return;
      const s = document.createElement('style');
      s.textContent = `
        #vg-demo-cap{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:2147483646;
          max-width:1100px;display:flex;gap:14px;align-items:center;padding:14px 22px;border-radius:12px;
          background:rgba(17,19,24,.94);color:#f5f5f2;font:500 19px/1.35 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
          box-shadow:0 10px 30px rgba(0,0,0,.25)}
        #vg-demo-cap b{flex:none;font:600 12px/1 ui-monospace,Menlo,monospace;letter-spacing:.08em;color:#9fb0ff;
          border:1px solid #3a4470;border-radius:6px;padding:6px 8px}
        #vg-demo-cur{position:fixed;z-index:2147483647;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;
          border:2px solid #1f43cc;background:rgba(31,67,204,.18);pointer-events:none;
          transition:left .35s cubic-bezier(.23,1,.32,1),top .35s cubic-bezier(.23,1,.32,1),transform .15s}
        #vg-demo-cur.press{transform:scale(.7);background:rgba(31,67,204,.45)}`;
      document.documentElement.appendChild(s);
      const c = document.createElement('div'); c.id = 'vg-demo-cap'; c.setAttribute('data-vigil-mask', '');
      c.innerHTML = '<b></b><span></span>'; document.documentElement.appendChild(c);
      const k = document.createElement('div'); k.id = 'vg-demo-cur'; k.setAttribute('data-vigil-mask', '');
      k.style.left = (window.__vgx || innerWidth/2) + 'px'; k.style.top = (window.__vgy || innerHeight/2) + 'px';
      document.documentElement.appendChild(k);
    })()"""

    cur = {"x": 720, "y": 450}

    def overlay():
        js(f"window.__vgx={cur['x']};window.__vgy={cur['y']};")
        js(OVERLAY)

    def cap(text, sec=2.2, new_step=True):
        if new_step:
            st["step"] += 1
        overlay()
        js(f"(()=>{{const c=document.getElementById('vg-demo-cap');c.querySelector('b').textContent={json.dumps('STEP %d' % st['step'])};c.querySelector('span').textContent={json.dumps(text)};}})()")
        hold(sec)

    def viewport():
        cdp("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
        cdp("Emulation.setFocusEmulationEnabled", enabled=True)

    def nav(url, settle=0.8):
        goto(url)
        wait_for_load()
        viewport()
        time.sleep(settle)
        overlay()

    def center(sel):
        r = js(f"(()=>{{const e=document.querySelector({json.dumps(sel)}); if(!e) return null; e.scrollIntoView({{block:'center',behavior:'instant'}}); const b=e.getBoundingClientRect(); return [b.x+b.width/2, b.y+b.height/2];}})()")
        if not r:
            raise RuntimeError("missing " + sel)
        return r

    def move(x, y):
        cur["x"], cur["y"] = x, y
        js(f"(()=>{{const k=document.getElementById('vg-demo-cur'); if(k){{k.style.left='{x}px';k.style.top='{y}px';}}}})()")
        hold(0.45)

    def tap(sel, after=0.5):
        overlay()
        x, y = center(sel)
        move(x, y)
        js("document.getElementById('vg-demo-cur')?.classList.add('press')")
        click(x, y)
        snap()
        js("document.getElementById('vg-demo-cur')?.classList.remove('press')")
        hold(after)

    def type_slow(text):
        for ch in text:
            type_text(ch)
            snap()

    def api(path):
        req = urllib.request.Request(DASH + path, headers={"Authorization": f"Bearer {LOGIN}"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)

    def sw():
        for t in cdp("Target.getTargets")["targetInfos"]:
            if t["type"] == "service_worker" and EXT in t["url"]:
                return cdp("Target.attachToTarget", targetId=t["targetId"], flatten=True)["sessionId"]

    def swev(e):
        return cdp("Runtime.evaluate", session_id=sw(), expression=e, returnByValue=True, awaitPromise=True)["result"].get("value")

    def popup():
        nav(f"chrome-extension://{EXT}/popup.html", 1.0)
        js("document.body.style.zoom='1.55';document.body.style.margin='36px auto'")
        time.sleep(0.2)

    # ---------- prep (not recorded) ----------
    viewport()
    cdp("Page.bringToFront")
    nav(f"chrome-extension://{EXT}/popup.html", 1.0)  # wakes the service worker
    try:  # reload so Chrome runs the current content.js / background.js from disk
        cdp("Runtime.evaluate", session_id=sw(), expression="setTimeout(()=>chrome.runtime.reload(),50);1")
    except Exception:
        pass
    time.sleep(3)
    nav(f"chrome-extension://{EXT}/popup.html", 1.0)
    swev(f"""(async()=>{{await _stateReady; await clearAllEvents(); state.eventsToday=0;
          state.allowlistedDomains=[]; state.ingestToken={json.dumps(INGEST)}; state.lastFlushAt=undefined;
          await chrome.storage.local.set({{allowlistedDomains: [], ingestToken: state.ingestToken}}); return 1}})()""")
    nav("https://todomvc.com/examples/react/dist/")
    js("localStorage.clear()")  # not captured: allowlist is empty right now
    nav(DASH + "/")
    js(f"localStorage.setItem('vigil_token', {json.dumps(LOGIN)})")

    # ---------- 1. title + empty workspace ----------
    nav(DASH + "/", 2.0)
    cap("A fresh Vigil workspace — nothing captured yet, so it opens on first-run onboarding.", 3.5)

    tap('button.icon-btn[onclick="openSettingsModal()"]', 1.0)
    js("document.getElementById('ingest-token')?.scrollIntoView({block:'center'})")
    x, y = center("#ingest-token")
    move(x - 200, y)
    cap("Settings → Browser extension: a long-lived ingest token. It can only upload events.", 3.5)
    press_key("Escape")
    hold(0.4)

    # ---------- 2. extension setup ----------
    popup()
    cap("The Vigil extension. Nothing is recorded until a domain is approved.", 2.8)
    js("document.getElementById('domain-input').value=''")
    tap("#domain-input", 0.2)
    type_slow("todomvc.com, the-internet.herokuapp.com")
    press_key("Tab")
    hold(0.4)
    cap("Approve two sites. The ingest token is already saved from Settings.", 2.8)

    # ---------- 3. a teammate uses the app ----------
    nav("https://todomvc.com/examples/react/dist/", 1.5)
    cap("A teammate uses the app normally. Vigil records in the background — redacted at the source.", 3.0)
    for item in ["Buy groceries", "Book dentist", "Ship release notes"]:
        tap(".new-todo", 0.1)
        type_slow(item)
        press_key("Enter")
        hold(0.5)
    tap(".todo-list li:nth-child(1) .toggle", 0.5)
    cap("Complete a todo, switch filters, clear completed…", 1.6)
    tap('a[href="#/active"]', 0.6)
    tap('a[href="#/completed"]', 0.6)
    tap('a[href="#/"]', 0.6)
    tap(".clear-completed", 0.8)

    nav("https://the-internet.herokuapp.com/checkboxes", 1.0)
    cap("…then a couple of pages on another approved site.", 1.8)
    tap("#checkboxes input:nth-of-type(1)", 0.4)
    tap("#checkboxes input:nth-of-type(2)", 0.6)
    nav("https://the-internet.herokuapp.com/dropdown", 1.0)
    x, y = center("#dropdown")
    move(x, y)
    js("(()=>{const s=document.querySelector('#dropdown'); s.value='2'; s.dispatchEvent(new Event('input',{bubbles:true})); s.dispatchEvent(new Event('change',{bubbles:true}));})()")
    hold(1.2)

    # ---------- 4. flush ----------
    popup()
    cap("Back in the extension: the events are buffered locally until you flush.", 2.6)
    tap("#flush-btn", 0.3)
    hold(2.2)
    cap("Flushed to the local backend over the ingest token — no cloud involved.", 2.8)

    # ---------- 5. journeys ----------
    nav(DASH + "/", 2.2)
    cap("Vigil grouped the events into journeys. Onboarding is gone — the page opens on the work.", 3.5)

    journeys = api("/api/journeys")
    todo = None
    for j in journeys:
        detail = api(f"/api/journeys/{j['id']}")
        steps = detail.get("steps", []) if isinstance(detail, dict) else []
        if any("todomvc.com" in (s.get("url") or "") for s in steps):
            todo = j
            break
    if not todo:  # detail endpoint without steps: fall back to the non-herokuapp journey
        others = [j for j in journeys if not any(k in (j.get("name", "") + j.get("domain", "")).lower()
                                                   for k in ("checkbox", "dropdown"))]
        todo = (others or journeys)[0]

    # ---------- 6. review: correct the suggested name ----------
    sel_row = f'.review-card[data-journey-id="{todo["id"]}"] .btn-correct'
    center(sel_row)
    hold(0.4)
    cap(f"The offline labeler suggested “{todo['name']}”. A reviewer corrects it.", 2.8)
    tap(sel_row, 0.8)
    js("document.getElementById('correct-name').select()")
    tap("#correct-name", 0.1)
    js("document.getElementById('correct-name').select()")
    type_slow("Manage the todo list")
    js("document.getElementById('correct-domain').value=''")
    tap("#correct-domain", 0.1)
    type_slow("TodoMVC")
    js("document.getElementById('correct-feature').value=''")
    tap("#correct-feature", 0.1)
    type_slow("Todo list")
    hold(0.6)
    tap('#correct-modal button[onclick="submitCorrection()"]', 1.2)
    nav(DASH + "/", 1.6)
    cap("Saved and approved. The correction also teaches Vigil's label vocabulary.", 2.8)

    # ---------- 7. journey steps ----------
    tap(f"#journey-{todo['id']}", 1.0)
    cap("Every step Vigil recorded, with the selectors it will use to replay it.", 3.0)
    js("document.querySelector('#journey-modal .modal-content')?.scrollBy({top:420,behavior:'instant'})")
    hold(1.6)

    # ---------- 8. exported test ----------
    js(f"""(async()=>{{
      const code = await (await authFetch('/api/journeys/{todo["id"]}/export/playwright')).text();
      const box = document.createElement('div'); box.id='vg-code'; box.setAttribute('data-vigil-mask','');
      box.style.cssText='position:fixed;inset:60px 120px 120px;z-index:2147483600;background:#111318;color:#e9e9e4;border-radius:14px;padding:22px 26px;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.35);font:13px/1.55 ui-monospace,Menlo,monospace;white-space:pre';
      const lines = code.split('\\n');
      // Show the readable step section, not the setup hooks at the top of the test.
      const firstStep = lines.findIndex(l => l.includes('Step 1/'));
      const start = Math.max(0, (firstStep > 0 ? firstStep : lines.findIndex(l => l.startsWith('def test_'))) - 1);
      box.textContent = 'test_{todo["id"][:8]}.py — exported Playwright test\\n\\n' + lines.slice(start, start + 34).join('\\n');
      document.documentElement.appendChild(box); return lines.length;
    }})()""")
    cap("Export: a runnable Playwright test. Typed values become env vars, never hard-coded.", 4.2)
    js("document.getElementById('vg-code')?.remove()")

    # ---------- 9. replay ----------
    btn_replay = '#journey-modal button'
    rx = js("(()=>{const b=[...document.querySelectorAll('#journey-modal button')].find(b=>b.textContent.trim()==='Replay'); b.scrollIntoView({block:'center'}); const r=b.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2]})()")
    move(*rx)
    click(*rx)
    hold(1.0)
    js("(()=>{const h=document.getElementById('replay-headed'); if(h&&h.checked) h.click();})()")
    js("document.querySelectorAll('#replay-modal input[id^=\"env-\"]').forEach(i=>{ if(!i.value){ i.value='Buy groceries'; i.dispatchEvent(new Event('input',{bubbles:true})); } })")
    cap("Replay it against the live site, headless, with self-healing selectors.", 2.4)
    tap("#replay-run-btn", 0.5)
    st["ff"] = True
    t0 = time.time()
    js("document.getElementById('vg-demo-cap').querySelector('span').textContent='Running the test… (sped up)'")
    while time.time() - t0 < 480:
        if not js("document.getElementById('replay-run-btn').disabled"):
            break
        js("(()=>{const o=document.querySelector('#replay-modal pre, #replay-modal .terminal, #replay-modal [class*=output]'); if(o) o.scrollTop=o.scrollHeight;})()")
        hold(1.0)
    st["ff"] = False
    js("document.querySelector('#replay-modal .modal-content')?.scrollTo(0, 99999)")
    js("(()=>{const o=document.querySelector('#replay-modal pre, #replay-modal .terminal, #replay-modal [class*=output]'); if(o) o.scrollTop=o.scrollHeight;})()")
    out = js("document.getElementById('replay-modal').innerText") or ""
    finished = not js("document.getElementById('replay-run-btn').disabled")
    if finished and "passed" in out and "GREEN" in out:
        cap("Passed. An AI judge scores functional, health and layout — and a green run becomes a suite candidate.", 6.0)
    elif finished:
        cap("Replay finished — the run log and judge verdict show exactly what happened.", 6.0)
    else:
        raise RuntimeError("replay did not finish within 8 minutes")

    # ---------- end card ----------
    js("document.querySelectorAll('.modal').forEach(m=>m.classList.add('hidden'))")
    nav(DASH + "/#runs", 1.5)
    cap("Vigil: your team browses the app, Vigil writes and verifies the tests. Local-first, open source.", 4.5)

    cdp("Emulation.clearDeviceMetricsOverride")
    with open(f"{OUT}/frames.json", "w") as f:
        json.dump(frames, f)
    print(f"frames: {len(frames)}; todo journey: {todo['id']}; replay wait {int(time.time() - t0)}s")


run()
