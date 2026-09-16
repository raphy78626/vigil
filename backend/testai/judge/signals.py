"""Deterministic run scoring — the judge's T1. No LLM required.

Scores four dimensions 0-100 from signals the run already collected.
This alone produces a verdict when no LLM is reachable.
"""

from __future__ import annotations

from typing import Dict, List

LAYOUT_PENALTY = {
    "h_overflow": 20,
    "overlap": 15,
    "offscreen": 10,
    "zero_size": 5,
    "small_target": 3,
}

SLOW_API_MS = 3000


def score_functional(run: Dict) -> Dict:
    signals: List[str] = []
    score = 100

    if not run.get("passed"):
        total = max(run.get("total_steps", 0), 1)
        reached = run.get("passed_steps", 0)
        score = int(30 * reached / total)
        signals.append(f"run failed at step {reached}/{total}: {run.get('error_message', '')[:120]}")
    if run.get("healed"):
        attempts = max(run.get("heal_attempts", 1), 1)
        score = max(score - 20 * attempts, 0)
        signals.append(f"required {attempts} heal attempt(s) — selectors are drifting")
    if run.get("vision_healed"):
        score = max(score - 15, 0)
        signals.append(f"vision healing used {run.get('vision_heal_count', 1)}x")

    timings = run.get("step_timings") or {}
    vals = sorted(v for v in timings.values() if isinstance(v, (int, float)))
    if len(vals) >= 3:
        median = vals[len(vals) // 2]
        outliers = [(k, v) for k, v in timings.items() if median > 0 and v > 3 * median and v > 2000]
        if outliers:
            score = max(score - 5 * len(outliers), 0)
            worst = max(outliers, key=lambda kv: kv[1])
            signals.append(f"{len(outliers)} slow step(s), worst: step {worst[0]} at {worst[1]}ms")

    return {"score": score, "signals": signals}


def score_health(run: Dict) -> Dict:
    signals: List[str] = []
    score = 100

    console = run.get("console_errors") or []
    page_errors = [e for e in console if isinstance(e, str) and e.startswith("[pageerror]")]
    plain_errors = [e for e in console if e not in page_errors]
    if page_errors:
        score -= 20 * min(len(page_errors), 3)
        signals.append(f"{len(page_errors)} uncaught JS exception(s): {page_errors[0][:120]}")
    if plain_errors:
        score -= 10 * min(len(plain_errors), 4)
        signals.append(f"{len(plain_errors)} console error(s): {plain_errors[0][:120]}")

    net = run.get("network_failures") or []
    if net:
        score -= 10 * min(len(net), 4)
        signals.append(f"{len(net)} network failure(s): {str(net[0])[:120]}")

    api = run.get("api_calls") or []
    server_errors = [c for c in api if isinstance(c, dict) and c.get("status", 0) >= 500]
    client_errors = [c for c in api if isinstance(c, dict) and 400 <= c.get("status", 0) < 500]
    slow = [c for c in api if isinstance(c, dict) and c.get("duration_ms", -1) > SLOW_API_MS]
    if server_errors:
        score -= 15 * min(len(server_errors), 3)
        signals.append(f"{len(server_errors)} API 5xx: {server_errors[0].get('url', '')[:100]}")
    if client_errors:
        score -= 5 * min(len(client_errors), 4)
        signals.append(f"{len(client_errors)} API 4xx: {client_errors[0].get('url', '')[:100]}")
    if slow:
        worst = max(slow, key=lambda c: c.get("duration_ms", 0))
        score -= 5 * min(len(slow), 4)
        signals.append(
            f"{len(slow)} slow API call(s) >{SLOW_API_MS}ms, worst {worst.get('duration_ms')}ms: "
            f"{worst.get('url', '')[:100]}"
        )

    return {"score": max(score, 0), "signals": signals}


def score_layout(run: Dict) -> Dict:
    signals: List[str] = []
    score = 100
    findings = run.get("layout_findings") or []
    by_kind: Dict[str, int] = {}
    for f in findings:
        kind = f.get("kind", "")
        by_kind[kind] = by_kind.get(kind, 0) + 1
    for kind, count in sorted(by_kind.items()):
        score -= LAYOUT_PENALTY.get(kind, 5) * min(count, 3)
        example = next((f for f in findings if f.get("kind") == kind), {})
        signals.append(
            f"{count}x {kind} (e.g. {example.get('selector', '?')}"
            f"{' — ' + example.get('detail', '') if example.get('detail') else ''})"
        )
    return {"score": max(score, 0), "signals": signals, "finding_counts": by_kind}


def deterministic_verdict(run: Dict) -> Dict:
    """Full T1 verdict from rules alone."""
    functional = score_functional(run)
    health = score_health(run)
    layout = score_layout(run)

    scores = [functional["score"], health["score"], layout["score"]]
    if not run.get("passed"):
        verdict = "red"
    elif run.get("healed") or run.get("vision_healed"):
        verdict = "needs_human"
    elif min(scores) < 40:
        verdict = "red"
    elif min(scores) < 70:
        verdict = "amber"
    else:
        verdict = "green"

    summary_bits = functional["signals"][:1] + health["signals"][:1] + layout["signals"][:1]
    summary = "; ".join(summary_bits) if summary_bits else "All deterministic checks clean."

    return {
        "verdict": verdict,
        "confidence": 0.5,
        "functional": functional,
        "health": health,
        "layout": layout,
        "cross_browser": {},
        "summary": summary,
        "deterministic_only": True,
    }
