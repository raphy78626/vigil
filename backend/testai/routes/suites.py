"""Persistent test suites: CRUD, candidate approval, batch runs, CI export."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from testai import state
from testai.auth import get_auth_for_url
from testai.team.auth import require_auth

router = APIRouter()


class SuiteCreate(BaseModel):
    name: str
    description: str = ""


class SuiteUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class AssignRequest(BaseModel):
    suite_id: str


def _audit(journey_id: str, action: str, reviewer: str, note: str = "") -> None:
    try:
        state.db.conn.execute(
            "INSERT INTO review_actions (id, journey_id, action, reviewer, note) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), journey_id, action, reviewer, note),
        )
        state.db.conn.commit()
    except Exception as e:
        print(f"[warn] audit write failed: {e}", file=sys.stderr)


@router.get("/api/suites")
async def list_suites():
    return {"suites": state.suite_store.list_suites()}


@router.post("/api/suites")
async def create_suite(req: SuiteCreate):
    if not req.name.strip() or req.name.strip().startswith("_"):
        raise HTTPException(status_code=400, detail="Suite name required (no leading underscore).")
    if state.suite_store.get_suite_by_name(req.name.strip()):
        raise HTTPException(status_code=409, detail="A suite with that name already exists.")
    return state.suite_store.create_suite(req.name.strip(), req.description)


@router.get("/api/suites/candidates")
async def list_candidates():
    return {"candidates": state.suite_store.list_candidates()}


@router.get("/api/suites/{suite_id}")
async def get_suite(suite_id: str):
    suite = state.suite_store.get_suite(suite_id)
    if not suite:
        raise HTTPException(status_code=404, detail="Suite not found")
    suite["members"] = state.suite_store.list_members(suite_id)
    return suite


@router.patch("/api/suites/{suite_id}")
async def update_suite(suite_id: str, req: SuiteUpdate):
    if not state.suite_store.update_suite(suite_id, req.name, req.description):
        raise HTTPException(status_code=404, detail="Suite not found")
    return {"ok": True}


@router.delete("/api/suites/{suite_id}")
async def delete_suite(suite_id: str):
    if not state.suite_store.delete_suite(suite_id):
        raise HTTPException(status_code=404, detail="Suite not found")
    return {"ok": True}


@router.post("/api/suites/members/{member_id}/assign")
async def assign_member(member_id: str, req: AssignRequest):
    if not state.suite_store.get_suite(req.suite_id):
        raise HTTPException(status_code=404, detail="Target suite not found")
    if not state.suite_store.assign_member(member_id, req.suite_id):
        raise HTTPException(status_code=404, detail="Member not found")
    return {"ok": True}


@router.post("/api/suites/members/{member_id}/approve")
async def approve_member(member_id: str, payload: dict = Depends(require_auth)):
    member = state.suite_store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    reviewer = payload.get("username", "")
    state.suite_store.set_member_status(member_id, "approved", reviewer)
    _audit(member["journey_id"], "suite_member_approved", reviewer, f"member={member_id}")
    return {"ok": True, "status": "approved"}


@router.post("/api/suites/members/{member_id}/reject")
async def reject_member(member_id: str, payload: dict = Depends(require_auth)):
    member = state.suite_store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    reviewer = payload.get("username", "")
    state.suite_store.set_member_status(member_id, "rejected")
    _audit(member["journey_id"], "suite_member_rejected", reviewer, f"member={member_id}")
    return {"ok": True, "status": "rejected"}


@router.post("/api/suites/members/{member_id}/refresh")
async def refresh_member(member_id: str, payload: dict = Depends(require_auth)):
    """Explicitly regenerate a stale member's code from the journey's current steps."""
    from testai.routes.helpers import build_journey

    member = state.suite_store.get_member(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    journey_data = state.db.get_journey_with_steps(member["journey_id"])
    if not journey_data:
        raise HTTPException(status_code=404, detail="Source journey no longer exists")

    journey = build_journey(member["journey_id"], journey_data)
    from testai.suites.store import step_signature, _snapshot

    new_code = state.playwright_exporter.export(journey)
    new_conftest = state.playwright_exporter.export_conftest(journey)
    state.db.conn.execute(
        """UPDATE suite_members
           SET code = ?, conftest = ?, journey_snapshot = ?, step_signature = ?,
               status = 'candidate', approved_by = '', approved_at = ''
           WHERE id = ?""",
        (new_code, new_conftest, _snapshot(journey.steps), step_signature(journey.steps), member_id),
    )
    state.db.conn.commit()
    _audit(member["journey_id"], "suite_member_refreshed", payload.get("username", ""), f"member={member_id}")
    return {"ok": True, "status": "candidate", "note": "Refreshed from journey — needs re-approval."}


# ---------------------------------------------------------------------------
# Batch run
# ---------------------------------------------------------------------------

async def _run_member(member: dict, run_id: str) -> dict:
    """Run one pinned suite member. No heal loop — a suite is a regression check."""
    import os
    import re as _re

    started_at = datetime.now(timezone.utc).isoformat()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        screenshot_dir = tmp / "screenshots"
        screenshot_dir.mkdir()

        conftest = member.get("conftest") or ""
        if not conftest:
            # legacy member without pinned conftest — regenerate from journey
            from testai.routes.helpers import build_journey
            journey_data = state.db.get_journey_with_steps(member["journey_id"])
            if journey_data:
                conftest = state.playwright_exporter.export_conftest(
                    build_journey(member["journey_id"], journey_data)
                )
        (tmp / "conftest.py").write_text(conftest)
        (tmp / "test_replay.py").write_text(member["code"])

        cmd = [
            sys.executable, "-m", "pytest", "test_replay.py",
            "-v", "-s", "--tb=short", "--no-header",
            "--base-url", member["base_url"],
            "--browser", member.get("browser") or "chromium",
        ]

        env = {**os.environ, "PYTHONUNBUFFERED": "1", "SCREENSHOT_DIR": str(screenshot_dir)}
        auth_path = get_auth_for_url(member["base_url"])
        if auth_path:
            import shutil
            local_auth = tmp / "auth.json"
            shutil.copy2(auth_path, local_auth)
            env["STORAGE_STATE"] = str(local_auth)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=tmpdir,
            env=env,
        )

        console_errors: list = []
        network_failures: list = []
        api_calls: list = []
        step_timings: dict = {}
        error_msg = ""
        step_count = 0

        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip()
            if "__CONSOLE_ERROR__:" in line:
                console_errors.append(line.split("__CONSOLE_ERROR__:", 1)[1].strip())
            elif "__PAGE_ERROR__:" in line:
                console_errors.append("[pageerror] " + line.split("__PAGE_ERROR__:", 1)[1].strip())
            elif "__NET_FAIL__:" in line:
                network_failures.append(line.split("__NET_FAIL__:", 1)[1].strip())
            elif "__API_CALL__:" in line:
                try:
                    api_calls.append(json.loads(line.split("__API_CALL__:", 1)[1].strip()))
                except json.JSONDecodeError:
                    pass
            elif "__STEP_TIMING__:" in line:
                parts = line.split("__STEP_TIMING__:")[1].strip().split(":")
                if len(parts) >= 2:
                    try:
                        step_timings[parts[0]] = int(parts[1])
                    except ValueError:
                        pass
            step_m = _re.search(r"Step (\d+)/(\d+)", line)
            if step_m:
                step_count = int(step_m.group(1))
            if "FAILED" in line or "Error" in line:
                error_msg = line[:300]

        await proc.wait()

        finished_at = datetime.now(timezone.utc).isoformat()
        passed = proc.returncode == 0
        duration = int(
            (datetime.fromisoformat(finished_at) - datetime.fromisoformat(started_at)).total_seconds() * 1000
        )

        try:
            state.db.insert_test_run({
                "id": run_id,
                "journey_id": member["journey_id"],
                "base_url": member["base_url"],
                "passed": passed,
                "total_steps": step_count,
                "passed_steps": step_count,
                "duration_ms": duration,
                "exit_code": proc.returncode,
                "headed": False,
                "error_message": "" if passed else error_msg,
                "started_at": started_at,
                "finished_at": finished_at,
                "console_errors": console_errors[:100],
                "network_failures": network_failures[:100],
                "api_calls": api_calls[:200],
                "step_timings": step_timings,
                "browser": member.get("browser") or "chromium",
                "device": "",
            })
        except Exception as e:
            print(f"[warn] failed to record suite member run {run_id}: {e}", file=sys.stderr)

        return {
            "passed": passed,
            "duration_ms": duration,
            "error": "" if passed else error_msg,
            "console_error_count": len(console_errors),
            "network_failure_count": len(network_failures),
        }


@router.get("/api/suites/{suite_id}/export/ci")
async def export_suite_ci(suite_id: str):
    """Download a zip: suite/<browser>/<slug>/{test_replay.py,conftest.py} + GH Actions workflow."""
    import io
    import re as _re
    import zipfile

    from fastapi.responses import Response
    from testai.export.ci import generate_github_actions

    suite = state.suite_store.get_suite(suite_id)
    if not suite:
        raise HTTPException(status_code=404, detail="Suite not found")
    members = [m for m in state.suite_store.list_members(suite_id) if m["status"] == "approved"]
    if not members:
        raise HTTPException(status_code=400, detail="Suite has no approved members to export.")

    browsers = sorted({m["browser"] or "chromium" for m in members})
    base_urls = {m["base_url"] for m in members}
    test_path = "suite/${{ matrix.browser }}/" if len(browsers) > 1 else f"suite/{browsers[0]}/"

    workflow = generate_github_actions(
        framework="playwright",
        base_url=sorted(base_urls)[0],
        browsers=browsers,
        test_path=test_path,
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for m in members:
            full = state.suite_store.get_member(m["id"])
            slug = _re.sub(r"[^a-z0-9]+", "_", (m.get("journey_name") or m["journey_id"]).lower()).strip("_")[:60]
            d = f"suite/{m['browser'] or 'chromium'}/{slug}_{m['id'][:8]}"
            zf.writestr(f"{d}/test_replay.py", full["code"])
            zf.writestr(f"{d}/conftest.py", full.get("conftest") or "")
        zf.writestr(".github/workflows/vigil-suite.yml", workflow)
        zf.writestr(
            "README.md",
            f"# Vigil suite: {suite['name']}\n\n"
            f"{len(members)} approved test(s), browsers: {', '.join(browsers)}.\n\n"
            "Run locally:\n\n"
            "    pip install pytest pytest-playwright\n"
            f"    playwright install {browsers[0]}\n"
            f"    pytest suite/{browsers[0]}/ --base-url <your-app-url> --browser {browsers[0]}\n\n"
            "CI: commit this folder to your repo — the included GitHub Actions workflow\n"
            "runs the suite on push/PR with retries and artifact uploads.\n",
        )

    fname = _re.sub(r"[^a-z0-9]+", "-", suite["name"].lower()).strip("-") or "suite"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="vigil-{fname}.zip"'},
    )


@router.post("/api/suites/{suite_id}/run")
async def run_suite(suite_id: str):
    suite = state.suite_store.get_suite(suite_id)
    if not suite:
        raise HTTPException(status_code=404, detail="Suite not found")
    members = [m for m in state.suite_store.list_members(suite_id) if m["status"] == "approved"]
    if not members:
        raise HTTPException(status_code=400, detail="Suite has no approved members to run.")

    async def _stream():
        results = []
        yield f"data: {json.dumps({'type': 'suite_start', 'suite': suite['name'], 'members': len(members)})}\n\n"
        for i, m in enumerate(members):
            full = state.suite_store.get_member(m["id"])
            run_id = str(uuid.uuid4())
            yield f"data: {json.dumps({'type': 'member_start', 'index': i, 'member_id': m['id'], 'journey_name': m.get('journey_name', ''), 'browser': m['browser']})}\n\n"
            try:
                result = await _run_member(full, run_id)
            except Exception as e:
                result = {"passed": False, "duration_ms": 0, "error": str(e)[:300],
                          "console_error_count": 0, "network_failure_count": 0}
            state.suite_store.record_member_run(m["id"], run_id, result["passed"])
            results.append(result)
            yield f"data: {json.dumps({'type': 'member_done', 'index': i, 'member_id': m['id'], 'run_id': run_id, **result})}\n\n"

        passed_count = sum(1 for r in results if r["passed"])
        # One digest per suite run — never a message per member
        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, lambda: state.notifier.notify_suite(
                suite_name=suite["name"], total=len(results),
                passed=passed_count, failed=len(results) - passed_count,
            ))
        except Exception as e:
            print(f"[warn] suite notify failed: {e}", file=sys.stderr)
        yield f"data: {json.dumps({'type': 'suite_done', 'suite': suite['name'], 'total': len(results), 'passed': passed_count, 'failed': len(results) - passed_count})}\n\n"

    return StreamingResponse(_stream(), media_type="text/event-stream")
