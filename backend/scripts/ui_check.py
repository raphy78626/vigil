"""Text-based UI checks for the Vigil dashboard — one check per redesign task.

Small models usually can't look at screenshots, so every task in
docs/ui-redesign-plan.md has a check here that prints PASS or FAIL.
Screenshots are still saved for a human to look at.

Usage (from backend/, with the server running):
    .venv/bin/python scripts/ui_check.py                 # all checks
    .venv/bin/python scripts/ui_check.py --task T1       # one task's checks (+ global ones)
    .venv/bin/python scripts/ui_check.py --shots ../demo/ui-shots

Login: uses $VIGIL_ADMIN_PASSWORD, else <data-dir>/admin.passwd (default ~/.vigil).
Exit code 0 when every selected check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

DESK = {"width": 1440, "height": 900}
MOBILE = {"width": 390, "height": 844}


def login(base: str, data_dir: Path) -> str:
    pw = os.environ.get("VIGIL_ADMIN_PASSWORD") or (data_dir / "admin.passwd").read_text().strip()
    req = urllib.request.Request(
        f"{base}/api/team/login",
        data=json.dumps({"username": "admin", "password": pw}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)["token"]


def open_dashboard(page: Page, base: str, token: str, empty: bool = False) -> None:
    """Load the dashboard logged in. empty=True fakes a workspace with no journeys."""
    if empty:
        page.route("**/api/journeys*", lambda route: route.fulfill(json=[]))
        page.route("**/api/coverage", lambda route: route.fulfill(
            json={"total_journeys": 0, "unique_domains": 0, "unique_features": 0, "avg_confidence": 0}))
    page.goto(f"{base}/")
    page.evaluate("t => localStorage.setItem('vigil_token', t)", token)
    page.goto(f"{base}/")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(600)


def visible(page: Page, selector: str) -> bool:
    loc = page.locator(selector)
    return loc.count() > 0 and loc.first.is_visible()


def contrast(fg: str, bg: str) -> float:
    def lum(rgb):
        c = [x / 255 for x in rgb]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def parse(s):
        s = s.strip()
        if s.startswith("#"):
            return [int(s[i:i + 2], 16) for i in (1, 3, 5)]
        return [int(float(v)) for v in s[s.index("(") + 1:s.index(")")].split(",")[:3]]

    a, b = sorted([lum(parse(fg)), lum(parse(bg))], reverse=True)
    return (a + 0.05) / (b + 0.05)


# ---------------------------------------------------------------------------
# Checks: (task id, description, fn(ctx) -> (ok, detail)). "ALL" runs for every task.
# ---------------------------------------------------------------------------

def c_no_page_errors(ctx):
    errs = ctx["errors"]
    return (not errs, "; ".join(errs[:3]) or "no uncaught page errors")


def c_mobile_no_hscroll(ctx):
    p = ctx["mobile"]
    sw, iw = p.evaluate("[document.documentElement.scrollWidth, innerWidth]")
    return (sw <= iw + 1, f"scrollWidth {sw} vs viewport {iw}")


def c_t1_hero_hidden_with_data(ctx):
    p = ctx["desk"]
    n = p.locator("#journeys-list .journey-card").count()
    if n == 0:
        return (False, "needs at least one journey in the DB to test")
    hero = visible(p, ".hero-section")
    # The first real section must not keep the divider meant to sit under the hero.
    border = p.evaluate("getComputedStyle(document.getElementById('journeys')).borderTopWidth")
    return (not hero and border == "0px", f"{n} journeys; hero visible={hero}; journeys border-top={border}")


def c_t1_hero_shown_when_empty(ctx):
    p = ctx["empty"]
    return (visible(p, ".hero-section"), f"empty workspace; hero visible={visible(p, '.hero-section')}")


def c_t2_empty_state_real_path(ctx):
    text = ctx["empty"].locator("#journeys-list").inner_text()
    ok = "Flush" in text and "python -m testai" not in text
    return (ok, f"journeys empty state: {text.strip()[:120]!r}")


def c_t3_rows_keyboard(ctx):
    p = ctx["desk"]
    row = p.locator("#journeys-list .journey-card").first
    if row.count() == 0:
        return (False, "no journey rows")
    tag = row.evaluate("e => e.tagName.toLowerCase()")
    tab = row.get_attribute("tabindex")
    role = row.get_attribute("role")
    ok = tag in ("button", "a") or (tab == "0" and role == "button")
    return (ok, f"row is <{tag}> tabindex={tab} role={role}")


def c_t8_coverage_plural(ctx):
    text = ctx["desk"].locator("#coverage-grid").inner_text()
    return ("1 journeys" not in text.replace("\n", " "), "coverage text has no '1 journeys'")


def c_t16_meta_contrast(ctx):
    p = ctx["desk"]
    ink3, paper, sunk = p.evaluate("""() => {
        const s = getComputedStyle(document.documentElement);
        return ['--ink-3','--paper','--sunk'].map(v => s.getPropertyValue(v).trim());
    }""")
    r1, r2 = contrast(ink3, paper), contrast(ink3, sunk)
    return (min(r1, r2) >= 4.5, f"--ink-3 {ink3}: {r1:.2f} on paper, {r2:.2f} on sunk (need 4.5)")


CHECKS = [
    ("ALL", "No uncaught page errors", c_no_page_errors),
    ("ALL", "No horizontal scroll at 390px", c_mobile_no_hscroll),
    ("T1", "Hero hidden once journeys exist", c_t1_hero_hidden_with_data),
    ("T1", "Hero shown as onboarding when empty", c_t1_hero_shown_when_empty),
    ("T2", "Empty state gives the extension path", c_t2_empty_state_real_path),
    ("T3", "Journey rows are keyboard-operable", c_t3_rows_keyboard),
    ("T8", "Coverage pluralises correctly", c_t8_coverage_plural),
    ("T16", "Meta text passes AA contrast", c_t16_meta_contrast),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--data-dir", default=os.environ.get("VIGIL_DATA_DIR", "~/.vigil"))
    ap.add_argument("--task", help="run this task's checks plus the global ones, e.g. T3")
    ap.add_argument("--shots", help="directory to save desktop/mobile screenshots")
    args = ap.parse_args()

    token = login(args.base, Path(args.data_dir).expanduser())
    selected = [c for c in CHECKS if not args.task or c[0] in ("ALL", args.task)]

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = {"errors": []}
        for name, vp, empty in (("desk", DESK, False), ("mobile", MOBILE, False), ("empty", DESK, True)):
            page = browser.new_page(viewport=vp)
            page.on("pageerror", lambda e: ctx["errors"].append(str(e)[:160]))
            open_dashboard(page, args.base, token, empty=empty)
            ctx[name] = page
        if args.shots:
            out = Path(args.shots)
            out.mkdir(parents=True, exist_ok=True)
            ctx["desk"].screenshot(path=str(out / "desktop.png"), full_page=True)
            ctx["mobile"].screenshot(path=str(out / "mobile.png"), full_page=True)
            ctx["empty"].screenshot(path=str(out / "empty.png"))

        failed = 0
        for task, desc, fn in selected:
            try:
                ok, detail = fn(ctx)
            except Exception as e:  # a crashing check is a failing check
                ok, detail = False, f"check crashed: {e}"
            failed += not ok
            print(f"{'PASS' if ok else 'FAIL'}  [{task}] {desc} — {detail}")
        browser.close()

    print(f"\n{len(selected) - failed}/{len(selected)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
