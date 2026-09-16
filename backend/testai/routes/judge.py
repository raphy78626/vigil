"""Run verdict routes: read a run's judge verdict, or re-judge on demand."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException

from testai import state

router = APIRouter()


@router.get("/api/runs/{run_id}/verdict")
async def get_verdict(run_id: str):
    v = state.db.get_run_verdict(run_id)
    if not v:
        raise HTTPException(status_code=404, detail="No verdict for this run.")
    return v


@router.post("/api/runs/{run_id}/judge")
async def rejudge(run_id: str):
    """Re-run the judge on a stored run (e.g. after switching LLM model)."""
    row = state.db.conn.execute("SELECT * FROM test_runs WHERE id = ?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Run not found.")
    run = dict(row)
    for k in ("console_errors", "network_failures", "api_calls", "layout_findings"):
        try:
            run[k] = json.loads(run.get(k) or "[]")
        except json.JSONDecodeError:
            run[k] = []
    for k in ("step_timings", "web_vitals"):
        try:
            run[k] = json.loads(run.get(k) or "{}")
        except json.JSONDecodeError:
            run[k] = {}

    jrow = state.db.conn.execute(
        "SELECT name FROM journeys WHERE id = ?", (run["journey_id"],)
    ).fetchone()
    journey_name = jrow["name"] if jrow else ""

    from testai.judge import judge_run

    loop = asyncio.get_event_loop()
    # no screenshots persisted per-run — re-judge is signals-only
    verdict = await loop.run_in_executor(
        None, lambda: judge_run(state.db, state.llm, run, journey_name, None)
    )
    state.db.insert_run_verdict(verdict)
    return verdict
