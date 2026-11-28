# Vigil — interface system

**Surface mode:** Operate. People are here to check what was captured, approve it, and run it. Precision and restraint over expression; brand lives in the details.

**World:** an observation deck. Vigil watches sessions, so the interface reads like a field instrument: hairline structure, tabular numbers, one signal colour that means *action and live capture*, and status colour used only for pass, warn and fail.

## Colour

All colour goes through tokens in `dashboard/static/style.css`. No literal colours in components.

| Token | Light | Role |
|---|---|---|
| `--paper` | `#f6f6f3` | page ground |
| `--surface` | `#ffffff` | panels, rows, dialogs |
| `--sunk` | `#efefe9` | wells, hover fills, code |
| `--ink` | `#16181c` | primary text |
| `--ink-2` | `#4a4f57` | secondary text |
| `--ink-3` | `#646a72` | labels, meta (≥4.5:1 on paper, sunk and surface) |
| `--line` | `#e3e3dc` | hairline structure |
| `--line-2` | `#d3d3ca` | input borders, hover |
| `--signal` | `#1f43cc` | primary action, links, active nav |
| `--pass` | `#0f6b46` | passed, approved, healed |
| `--warn` | `#8a5500` | pending, stale |
| `--fail` | `#a3202a` | failed, rejected |

A dark palette overrides the same tokens under `prefers-color-scheme: dark`. Nothing outside the token block names a colour.

## Type

- **Display** — Bricolage Grotesque 600, tracking `-0.02em`. Wordmark, section titles, big numbers.
- **UI** — Instrument Sans 400/500/600. Everything else, body at 14px.
- **Data** — JetBrains Mono 400/500. Console output, selectors, URLs, ids. Never for nav labels or headings.

Numbers that change (counts, durations, scores) use `font-variant-numeric: tabular-nums`.

## Layout

- 56px sticky top bar: mark, wordmark, capture stats, provider chip, actions.
- `.shell` is a 200px rail plus the main column, capped at 1320px; the rail is a sticky index of the page. Below 1120px the rail becomes a horizontal chip strip.
- One container width, one column gap, one radius scale (4 / 6 / 10 / 14).
- Sections are separated by 56px of air and a hairline, never by a card wrapper.
- **Operate-first:** once data exists, the first viewport is work (journeys, review, runs). The pipeline explainer appears only as first-run onboarding, and the first visible section never carries a divider above it.
- Top-bar stats answer "what needs me?": journeys, to review, runs passed. Each links to its section.
- Every clickable row is keyboard-operable (`role="button"`, `tabindex="0"`, Enter/Space) and shows the global focus ring.

## Motion

- `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`, durations 120–180ms for controls, 200ms for dialogs.
- Buttons press to `scale(0.96)`; rows lift 1px and darken their border on hover; dialogs scale from `0.98`.
- Only `transform`, `opacity`, `background-color`, `border-color`, `box-shadow` animate. `transition: all` is never used.
- Everything rests under `prefers-reduced-motion: reduce`.

## Writing

One primary action per row or dialog; secondary actions are quiet, and destructive ones turn red only on hover.

Sentence case, plain verbs, sentence-length labels. A button says what happens ("Approve", "Run replay"), and the result keeps the same word. Empty states say what to do next. No eyebrows, no emoji as icons, no invented numbers.
