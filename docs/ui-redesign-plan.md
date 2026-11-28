# Vigil UI redesign — implementation plan for small models

**Goal:** make the dashboard and extension popup read like a professional operations console. Build on the existing system in [`DESIGN.md`](../DESIGN.md) (Operate mode, hairline structure, one signal colour). **This is refinement, not a new look**: no new fonts, colours, libraries or layout framework.

**Who runs it:** a free OpenRouter coding model, one task per session. Every task is a single change in one or two files, names an exact search string (anchor) to find the spot, and ends with a command that prints PASS/FAIL. Nothing here needs the model to look at a screenshot.

Audit sources: Impeccable (`operate`, `polish`, craft floor), Anti UI Slop (`audit`, `craft`), Vercel Web Interface Guidelines, Make Interfaces Feel Better, Emil Kowalski's design-engineering rules. Evidence: screenshots of the running dashboard at 1440×900 and 390×844, plus the extension popup.

---

## How to run a task

### Setup (once)

```bash
cd backend
HOME=/tmp/vigil-ui PLAYWRIGHT_BROWSERS_PATH=$HOME/Library/Caches/ms-playwright .venv/bin/python -m testai server --port 8000
```

That starts a throwaway workspace (its own `~/.vigil`). To get journeys into it, capture with the extension, or run `python -m testai demo-showcase` with the same `HOME`.

Checker (a second terminal, from `backend/`):

```bash
VIGIL_DATA_DIR=/tmp/vigil-ui/.vigil .venv/bin/python scripts/ui_check.py --task T3
```

`--task` runs that task's checks plus the global ones (no page errors, no horizontal scroll at 390px). Add `--shots ../demo/ui-shots` to save screenshots for a human.

### Prompt template (paste one task block into `<TASK>`)

```text
You are editing the Vigil dashboard. Follow these rules exactly.
- Change only the files named in the task. Do not reformat other code.
- Use only CSS custom properties from dashboard/static/style.css (the :root token block). Never write a literal colour.
- Do not add libraries, fonts, frameworks or build steps.
- Keep every existing JavaScript function name and element id; other code calls them.
- Find the anchor text first. If it doesn't match exactly once, stop and report what you found instead of guessing.
- After editing, run the task's Verify commands and paste their output.

<TASK>
```

### Ground rules for every task

1. **Tokens only.** `--paper --surface --sunk --ink --ink-2 --ink-3 --line --line-2 --signal --pass --warn --fail`, plus the radius scale 4/6/10/14 and `--ease-out`.
2. **Motion:** animate only `transform`, `opacity`, `background-color`, `border-color`, `box-shadow`; 120–180 ms; never `transition: all`; everything rests under `prefers-reduced-motion`.
3. **Copy:** sentence case, plain verbs, no emoji, no invented numbers. A button says what happens, and its result uses the same word.
4. **After any JS edit:** `node --check dashboard/static/app.js` must print nothing.
5. **Before committing:** run `ui_check.py` with no `--task`. Previously passing checks must still pass.

### Status

| Task | Title | Files | Check | Status |
|---|---|---|---|---|
| T0 | Text-based UI checker | `backend/scripts/ui_check.py` | — | **done** |
| T1 | Hero becomes first-run onboarding | app.js, style.css | `--task T1` | **done** |
| T2 | Empty states give the real capture path | app.js | `--task T2` | **done** |
| T3 | Journey rows keyboard-operable | app.js, style.css | `--task T3` | **done** |
| T4 | Journey meta without repetition | app.js | grep | **done** |
| T5 | Review actions: one primary | app.js, style.css | grep | **done** |
| T6 | Top stats that answer "what needs me?" | app.js | grep | **done** |
| T7 | Suites inbox copy and duplicate empty state | app.js | grep | **done** |
| T8 | Coverage pluralisation | app.js | `--task T8` | **done** |
| T9 | Ask: hint is text, not a fake input | index.html, style.css | grep | **done** |
| T10 | Capture section leads with the extension | index.html | grep | **done** |
| T11 | Journey modal hides technical steps | app.js | grep | **done** |
| T12 | Replay test inputs use form styles | app.js | grep | **done** |
| T13 | Settings buttons share one size | index.html | grep | **done** |
| T14 | Popup: one primary action | extension/popup.html, popup.js, background.js | grep | **done** |
| T15 | Focus ring on every interactive row | style.css | `--task T3` | **done** |
| T16 | Meta text passes AA contrast | style.css | `--task T16` | **done** |
| T17 | Record the rules in DESIGN.md | DESIGN.md | read-through | **done** |

All tasks were applied on 2026-11-28 (`ui_check.py`: 8/8). Notes from applying them:
- T6 used the real stat fields (`by_status.pending_review.count`, `total_passed`/`total_runs`). It also needed the counter-animation wrapper around `loadStats` removed, because it turned `1/1` into `1`.
- T11 also matches steps whose description starts with "performance on …", because those are stored as `click`. URLs now show only when the page changes.
- T15: a global `:focus-visible` ring already existed, so making rows focusable (T3, plus run cards) was enough.
- T16: the dark-mode `--ink-3` already passes (4.69:1 on sunk), so only the light value changed.

The tasks stay useful as a reference for small-model edits in the same style.

---

## Audit summary (why these tasks)

| # | Finding | Evidence | Task |
|---|---|---|---|
| 1 | The first screen is spent on a marketing hero and a 4-step explainer, even for returning users with work waiting. Operate surfaces lead with the task. | desktop and mobile first viewports | T1 |
| 2 | Empty states point at a CLI demo, not at the real capture path (extension → token → Flush). | `app.js` empty-state strings | T2 |
| 3 | Journey rows are `<div onclick>`: unreachable with Tab, invisible to screen readers. | `ui_check` T3 | T3, T15 |
| 4 | Meta lines repeat themselves ("Dropdown → Dropdown") and mix date formats (`28/11/2026`, `28/11/2026, 15:18:40`, `17m ago`). | journeys and runs lists | T4 |
| 5 | Each review row has three equal-weight tinted buttons; Reject is red at rest. Pill overload on the same row: status pill + confidence pill + tags. | review queue | T5 |
| 6 | Top-bar stats (Domains, Features, Confidence) don't answer what needs attention. "Domain" is really an inferred feature area. | top bar | T6 |
| 7 | The Suites inbox shows "Create a suite first" plus a second empty-state card below it. | suites section | T7 |
| 8 | "1 journeys discovered". | coverage cards | T8 |
| 9 | Ask shows its greeting inside a bordered box that looks like a second text field above the real one. | ask section | T9 |
| 10 | Capture only offers JSON upload, though the extension can now flush directly. | capture section | T10 |
| 11 | Journey steps include non-actions ("performance on …", scroll, hover) between real steps. | journey modal | T11 |
| 12 | Replay env-var labels render as large unstyled text. | replay modal | T12 |
| 13 | Settings "Save" and "Test connection" are different heights. | settings modal | T13 |
| 14 | The popup has two primary buttons (Pause and Flush). The "Session" stat is a meaningless hash. The allowlist label wraps onto two lines. | popup | T14 |
| 15 | `--ink-3` meta text is 4.42:1 on paper and 4.15:1 on sunk (AA needs 4.5). | computed | T16 |

What already works, so leave it alone: the token system, type pairing, hairline section rhythm, run row, settings layout, popup visual language, and dark palette structure.

---

## Tasks

### T1 — Hero becomes first-run onboarding *(done, pilot)*

**Why:** returning users should land on their work. New users still need the explainer.
**File:** `dashboard/static/app.js`
**Anchor:** `async function loadJourneys(domain, highlightNew = false) {`
**Change:** inside `loadJourneys`, after `journeys` is fetched, toggle the hero by data presence. Only an unfiltered load decides it, so filtering by domain never brings the hero back:

```js
  if (!domain) {
    const hero = document.querySelector('.hero-section');
    if (hero) hero.hidden = !!(journeys && journeys.length);
  }
```

Then in `dashboard/static/style.css`, directly after the `main > section + section` rule, remove the divider that would otherwise float above the first real section:

```css
main > .hero-section[hidden] + section {
    margin-top: 0;
    padding-top: 0;
    border-top: 0;
}
```

**Verify:** `ui_check.py --task T1` gives 2× PASS. The first check also confirms that `#journeys` has no top border.

### T2 — Empty states give the real capture path *(done, pilot)*

**File:** `dashboard/static/app.js` (and the initial markup in `dashboard/index.html`, which has the same text)
**Anchors:** `No journeys discovered yet.` in app.js and `Nothing captured yet.` in index.html
**Change:** replace both texts with:

```html
<p class="empty-state">Nothing captured yet. In the Vigil extension, add your app's domain, paste the ingest token from <a href="#" onclick="openSettingsModal();return false">Settings</a>, browse for a few minutes, then press <strong>Flush to backend</strong>.</p>
```

**Verify:** `ui_check.py --task T2` gives PASS.

### T3 — Journey rows keyboard-operable

**File:** `dashboard/static/app.js` and `dashboard/static/style.css`
**Anchor (app.js):** `<div class="journey-card${isNew ? ' journey-new' : ''}" onclick="openJourney('${j.id}')" id="journey-${j.id}">`
**Change:** keep the `div`, but make it a real control:

```js
<div class="journey-card${isNew ? ' journey-new' : ''}" role="button" tabindex="0"
     onclick="openJourney('${j.id}')"
     onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openJourney('${j.id}')}"
     id="journey-${j.id}">
```

**Change (style.css), at the end of the file:**

```css
.journey-card:focus-visible {
    outline: 2px solid var(--signal);
    outline-offset: 2px;
}
```

**Verify:** `ui_check.py --task T3` gives PASS. Pressing Tab on the page moves to a journey row, and Enter opens it.

### T4 — Journey meta without repetition

**File:** `dashboard/static/app.js`
**Anchor:** `<span>${esc(j.domain || 'Uncategorized')} &rarr; ${esc(j.feature || 'General')}</span>`
**Change:** show "Area → Feature" only when they differ. Show relative time, with the absolute time in a tooltip. Add this helper once, directly above `async function loadJourneys`:

```js
function relTime(iso) {
  if (!iso) return '';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}
```

Replace the meta block with:

```js
const area = j.domain || 'Uncategorized', feat = j.feature || 'General';
// inside the template:
<span>${esc(area)}${feat !== area ? ' &rarr; ' + esc(feat) : ''}</span>
<span title="${j.discovered_at ? new Date(j.discovered_at).toLocaleString() : ''}">${relTime(j.discovered_at)}</span>
```

Then delete the now-unused `const date = ...` line.
**Verify:** `node --check dashboard/static/app.js`; `grep -c "relTime(j.discovered_at)" dashboard/static/app.js` gives `1`.

### T5 — Review actions: one primary

**File:** `dashboard/static/app.js`, `dashboard/static/style.css`
**Anchor:** `<button class="btn-approve" onclick="event.stopPropagation(); approveJourney('${j.id}')">Approve</button>`
**Change:** keep the three buttons and their handlers. Approve stays the visible action; Correct and Reject become quiet text buttons. In style.css, find the rules for `.btn-reject` and `.btn-correct`, and set at rest:

```css
.btn-reject, .btn-correct {
    background: transparent;
    border-color: transparent;
    color: var(--ink-2);
}
.btn-reject:hover { color: var(--fail); background: var(--sunk); }
.btn-correct:hover { color: var(--ink); background: var(--sunk); }
```

**Verify:** `grep -n "\.btn-reject" dashboard/static/style.css` shows the rule above. Reject is no longer red until hover.

### T6 — Top stats that answer "what needs me?"

**File:** `dashboard/static/app.js`
**Anchor:** `async function loadStats() {`
**Change:** replace the Domains/Features/Confidence stats with Pending review and Runs passed. Fetch both endpoints, which already exist:

```js
async function loadStats() {
  const [stats, review, runs] = await Promise.all([
    fetchJSON('/api/coverage'), fetchJSON('/api/reviews/stats'), fetchJSON('/api/runs/stats'),
  ]);
  if (!stats) return;
  const pending = review && review.pending != null ? review.pending : '—';
  const passRate = runs && runs.total ? `${runs.passed}/${runs.total}` : '—';
  document.getElementById('stats').innerHTML = `
    <div class="stat"><div class="stat-value">${stats.total_journeys}</div><div class="stat-label">Journeys</div></div>
    <a class="stat" href="#review"><div class="stat-value">${pending}</div><div class="stat-label">To review</div></a>
    <a class="stat" href="#runs"><div class="stat-value">${passRate}</div><div class="stat-label">Runs passed</div></a>`;
}
```

**Before writing:** open `backend/testai/routes/reviews.py` and `backend/testai/routes/runs.py`, and confirm the stats route paths and field names. If they differ, use the real names. Don't add backend routes.
**Verify:** `node --check dashboard/static/app.js`; `grep -c "To review" dashboard/static/app.js` gives ≥1.

### T7 — Suites inbox copy and duplicate empty state

**File:** `dashboard/static/app.js`
**Anchors:** `Create a suite first` and `Candidate inbox — green runs awaiting review`
**Change:** the button text becomes `New suite`. The heading becomes `Green runs waiting for a suite`, and its inline `style="font-size:0.85rem"` is removed. In `renderSuites(suites)`, when the list is empty **and** candidates exist, render nothing instead of the "No suites yet" paragraph. Track candidate count in a module variable `_candidateCount`, set in `renderCandidates`.
**Verify:** `grep -c "Create a suite first" dashboard/static/app.js` gives `0`.

### T8 — Coverage pluralisation

**File:** `dashboard/static/app.js`
**Anchor:** `<div class="coverage-label">journeys discovered</div>`
**Change:** `<div class="coverage-label">${d.journey_count === 1 ? 'journey' : 'journeys'}</div>`
**Verify:** `ui_check.py --task T8` gives PASS.

### T9 — Ask: hint is text, not a fake input

**File:** `dashboard/index.html`, `dashboard/static/style.css`
**Anchor (html):** `<div class="message bot">Ask what QA covers, or search a name`
**Change:** give that first message an extra class: `class="message bot message-hint"`. In style.css add:

```css
.message-hint {
    background: transparent;
    border: 0;
    padding: 0;
    color: var(--ink-3);
}
```

Change the input placeholder from `Search journeys…` to `Ask a question or type a journey name`.
**Verify:** `grep -c "message-hint" dashboard/index.html` gives `1`.

### T10 — Capture section leads with the extension

**File:** `dashboard/index.html`
**Anchor:** `<span class="section-note">export from the extension, then import here</span>`
**Change:** the note becomes `the extension flushes here directly; a JSON export works too`. Directly under the section header, add:

```html
<p class="section-desc">Paste the ingest token from <a href="#" onclick="openSettingsModal();return false">Settings</a> into the extension, then press <strong>Flush to backend</strong>.</p>
```

The file-chooser text `Choose a JSON events file` becomes `Import an exported JSON file`.
**Verify:** `grep -c "flushes here directly" dashboard/index.html` gives `1`.

### T11 — Journey modal hides technical steps

**File:** `dashboard/static/app.js`
**Anchor:** `async function openJourney(id) {`
**Change:** steps whose `action_type` is `performance`, `scroll` or `hover` render inside a collapsed `<details>` at the end of the list, with the summary "N technical steps". All other steps render as now. Find where steps are mapped to HTML inside `openJourney`, and split them with:

```js
const TECH = new Set(['performance', 'scroll', 'hover']);
const mainSteps = steps.filter(s => !TECH.has(s.action_type));
const techSteps = steps.filter(s => TECH.has(s.action_type));
```

Render `mainSteps` as today. If `techSteps.length`, append `<details class="tech-steps"><summary>${techSteps.length} technical steps</summary>…same row markup…</details>`. Keep the existing step numbering on main steps.
**Verify:** `node --check dashboard/static/app.js`; `grep -c "technical steps" dashboard/static/app.js` gives ≥1.

### T12 — Replay test inputs use form styles

**File:** `dashboard/static/app.js`
**Anchor:** `label.textContent = 'Test inputs (env vars)';`
**Change:** that label gets `label.className = 'field-label';`. In the same function, each per-variable label element gets `className = 'field-label'` and each input gets `className = 'text-input'`. Read 30 lines around the anchor to find them.
**Verify:** `node --check dashboard/static/app.js`. Open a replay modal: the env labels match the "Base URL" label.

### T13 — Settings buttons share one size

**File:** `dashboard/index.html`
**Anchor:** `<button class="btn btn-outline btn-sm" onclick="testLLMConnection()">Test connection</button>`
**Change:** remove `btn-sm` from that button, so it matches the Save button next to it.
**Verify:** `grep -c 'btn-outline btn-sm" onclick="testLLMConnection' dashboard/index.html` gives `0`.

### T14 — Popup: one primary action

**Files:** `extension/popup.html`, `extension/popup.js`, `extension/background.js`
**Changes:**
1. popup.html: the toggle button `id="toggle-btn"` changes class from `btn btn-primary` to `btn btn-ghost` (add a `.btn-ghost` rule using `--ink-2`, transparent background and a `--line-2` border, if none exists).
2. popup.html: the stat labelled `Session` becomes `Last flush`. Its value element id stays `session-id`; leave the id unchanged.
3. background.js: in `flushToBackend`, on success, set `state.lastFlushAt = Date.now();` and `chrome.storage.local.set({ lastFlushAt: state.lastFlushAt });`. Add `lastFlushAt` to the `chrome.storage.local.get([...])` restore list and assign it the same way as `backendUrl`.
4. popup.js: in `updateUI`, replace the session line with `document.getElementById('session-id').textContent = s.lastFlushAt ? new Date(s.lastFlushAt).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'}) : '—';`
5. popup.html: the domains label becomes `Capture on these domains`. Add helper text under the input: `Empty captures nothing. * captures every site.` using the existing small-text style.

**Verify:** `node --check extension/popup.js && node --check extension/background.js`; `cd extension && npm test` all pass; `grep -c "Last flush" extension/popup.html` gives `1`.

### T15 — Focus ring on every interactive row

**File:** `dashboard/static/style.css`
**Change:** extend the T3 rule so that every clickable row and card shares it: `.journey-card, .review-item, .run-item, .coverage-card, .ai-card` with `:focus-visible` and the same outline. First grep for each class name; include only those that exist.
**Verify:** `ui_check.py --task T3` still gives PASS.

### T16 — Meta text passes AA contrast

**File:** `dashboard/static/style.css`
**Anchor:** `--ink-3: #6d737b;`
**Change:** `--ink-3: #646a72;` (5.04:1 on paper, 4.73:1 on sunk, 5.46:1 on white). Then find the dark-mode block (`prefers-color-scheme: dark`) and check its `--ink-3` against its `--paper` and `--sunk` with the formula in `ui_check.py` (`contrast()`). If a dark value is below 4.5, lighten it in steps of `#060606` until it passes.
**Verify:** `ui_check.py --task T16` gives PASS.

### T17 — Record the rules in DESIGN.md

**File:** `DESIGN.md`
**Change:** under **Layout**, add: "Operate-first: once data exists, the first viewport is work (journeys, review, runs); the pipeline explainer appears only as first-run onboarding." Under **Writing**, add: "One primary action per row or dialog; destructive actions stay quiet until hover." Under **Colour**, change `--ink-3` to the new value.
**Verify:** a human reads it.

---

## Out of scope (separate decisions)

- The journey list and review queue still show the same items twice. Merging them changes navigation and needs a product call.
- Journey names come from the offline labeler ("Enter Data in Dist"). Better names are backend work: the LLM labeler is hard-wired to `gpt-4o-mini`, a known pilot-plan item.
- "Technical" steps should ideally be removed at ingest (the noise filter isn't wired). T11 only hides them in the UI.
