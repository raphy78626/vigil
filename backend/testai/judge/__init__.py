"""Post-run LLM judge. Inform-only: verdicts annotate runs, never gate anything.

Tiers:
  T1 — deterministic rule scoring (signals.py); works with no LLM.
  T2 — LLM adjudication over the T1 signals (text; screenshots when vision).
  Cross-browser — compares recent runs of the same journey across browsers.
"""

from __future__ import annotations

import json
import sys
from typing import Dict, List, Optional

from testai.judge.signals import deterministic_verdict

VERDICTS = ("green", "amber", "red", "needs_human")

_JUDGE_SYSTEM = (
    "You are a QA test-run judge. You receive structured signals from an "
    "automated browser test run and must return a strict JSON verdict. "
    "Be conservative: only 'red' for clear breakage, 'needs_human' when "
    "evidence is ambiguous. Never invent findings not present in the signals."
)


def _build_prompt(run: Dict, journey_name: str, det: Dict, cross: Dict) -> str:
    lines = [
        f"Journey: {journey_name}",
        f"Result: {'PASSED' if run.get('passed') else 'FAILED'} "
        f"({run.get('passed_steps', 0)}/{run.get('total_steps', 0)} steps, "
        f"{run.get('duration_ms', 0)}ms, browser={run.get('browser', 'chromium')}"
        f"{', device=' + run['device'] if run.get('device') else ''})",
    ]
    if run.get("error_message"):
        lines.append(f"Error: {run['error_message'][:200]}")
    if run.get("healed") or run.get("vision_healed"):
        lines.append(f"Self-healed: {run.get('heal_attempts', 0)} attempt(s) — selectors drifted.")

    for dim in ("functional", "health", "layout"):
        sig = det[dim]["signals"]
        lines.append(f"\n{dim.capitalize()} signals (rule score {det[dim]['score']}/100):")
        if sig:
            lines.extend(f"  - {s}" for s in sig[:6])
        else:
            lines.append("  - clean")

    if cross:
        lines.append("\nCross-browser (same journey, last 24h):")
        for b, info in cross.get("browsers", {}).items():
            lines.append(
                f"  - {b}: {'passed' if info.get('passed') else 'FAILED'}, "
                f"{info.get('layout_findings', 0)} layout finding(s)"
            )
        if not cross.get("consistent", True):
            lines.append("  ⚠ results differ across browsers")

    lines.append(
        '\nReturn ONLY this JSON (no markdown):\n'
        '{"verdict":"green|amber|red|needs_human","confidence":0.0-1.0,'
        '"functional":{"score":0-100,"summary":"one line"},'
        '"health":{"score":0-100,"summary":"one line"},'
        '"layout":{"score":0-100,"summary":"one line"},'
        '"cross_browser":{"consistent":true,"summary":"one line"},'
        '"summary":"one short paragraph for a QA engineer",'
        '"needs_human_reason":""}'
    )
    return "\n".join(lines)


def _cross_browser(db, journey_id: str, base_url: str, current_run_id: str) -> Dict:
    """Compare the latest run per browser for this journey+base_url (24h window)."""
    try:
        rows = db.conn.execute(
            """SELECT browser, passed, layout_findings, id FROM test_runs
               WHERE journey_id = ? AND base_url = ?
                 AND started_at > datetime('now', '-1 day')
               ORDER BY started_at DESC""",
            (journey_id, base_url),
        ).fetchall()
    except Exception:
        return {}

    latest: Dict[str, Dict] = {}
    for r in rows:
        b = r["browser"] or "chromium"
        if b not in latest:
            try:
                lf = len(json.loads(r["layout_findings"] or "[]"))
            except (json.JSONDecodeError, TypeError):
                lf = 0
            latest[b] = {"passed": bool(r["passed"]), "layout_findings": lf}

    if len(latest) < 2:
        return {}

    outcomes = {info["passed"] for info in latest.values()}
    layout_spread = max(i["layout_findings"] for i in latest.values()) - min(
        i["layout_findings"] for i in latest.values()
    )
    return {
        "browsers": latest,
        "consistent": len(outcomes) == 1 and layout_spread <= 3,
    }


def _merge_llm(det: Dict, llm_out: Dict) -> Dict:
    """LLM adjudicates; deterministic signals are preserved as evidence."""
    verdict = llm_out.get("verdict", "")
    if verdict not in VERDICTS:
        return det
    merged = dict(det)
    merged["verdict"] = verdict
    merged["confidence"] = float(llm_out.get("confidence", 0.6))
    merged["summary"] = llm_out.get("summary", det["summary"])[:1000]
    for dim in ("functional", "health", "layout"):
        llm_dim = llm_out.get(dim) or {}
        merged[dim] = {
            **det[dim],
            "score": int(llm_dim.get("score", det[dim]["score"])),
            "summary": str(llm_dim.get("summary", ""))[:300],
        }
    if llm_out.get("cross_browser"):
        merged["cross_browser"] = {**merged.get("cross_browser", {}),
                                   "summary": str(llm_out["cross_browser"].get("summary", ""))[:300]}
    if verdict == "needs_human" and llm_out.get("needs_human_reason"):
        merged["needs_human_reason"] = str(llm_out["needs_human_reason"])[:300]
    merged["deterministic_only"] = False
    return merged


def judge_run(
    db, llm, run: Dict, journey_name: str = "",
    screenshots: Optional[List[str]] = None,
) -> Dict:
    """Produce a verdict for a completed run. Never raises.

    run: the dict passed to insert_test_run (same shape).
    screenshots: base64 PNG strings (first/last/failed step), vision tier only.
    """
    det = deterministic_verdict(run)
    cross = _cross_browser(db, run["journey_id"], run.get("base_url", ""), run["id"])
    det["cross_browser"] = cross

    result = det
    model = ""
    vision_used = False

    try:
        if llm is not None and getattr(llm, "get_status", lambda: {"has_key": False})().get("has_key"):
            prompt = _build_prompt(run, journey_name, det, cross)
            images = None
            if screenshots and getattr(llm, "has_vision", False):
                images = screenshots[:4]
                vision_used = True
            raw = llm.ask(prompt, system=_JUDGE_SYSTEM, temperature=0.1,
                          max_tokens=1024, images=images)
            if raw:
                if raw.startswith("```"):
                    raw = raw.split("\n", 1)[1].rsplit("```", 1)[0]
                result = _merge_llm(det, json.loads(raw))
                model = getattr(llm, "model", "")
    except Exception as e:
        print(f"[warn] LLM judge failed, using deterministic verdict: {e}", file=sys.stderr)
        result = det
        vision_used = False

    return {
        "run_id": run["id"],
        "journey_id": run["journey_id"],
        "verdict": result["verdict"],
        "confidence": result.get("confidence", 0.5),
        "functional": result["functional"],
        "health": result["health"],
        "layout": result["layout"],
        "cross_browser": result.get("cross_browser", {}),
        "summary": result.get("summary", ""),
        "model": model,
        "vision_used": vision_used,
        "deterministic_only": result.get("deterministic_only", True),
        "needs_human_reason": result.get("needs_human_reason", ""),
    }
