"""Persistent test suites: harvest green runs into candidates, approve into suites."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

CANDIDATE_INBOX = "_candidates"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def step_signature(steps: list) -> str:
    """Stable hash of a journey's behavior: normalized (action, selector, path) tuples.

    Two journeys that do the same thing hash the same, so harvest is idempotent
    even across re-clustering.
    """
    normalized = []
    for s in steps:
        action = getattr(s, "action_type", "") or ""
        sels = getattr(s, "selectors", None) or {}
        if not isinstance(sels, dict):
            sels = {}
        selector = (
            sels.get("test_id") or sels.get("css") or sels.get("xpath")
            or sels.get("text") or ""
        )
        url = getattr(s, "url", "") or ""
        # strip origin so the signature is base_url-independent
        path = url.split("://", 1)[-1]
        path = path[path.find("/"):] if "/" in path else "/"
        normalized.append((action, selector, path))
    payload = json.dumps(normalized, sort_keys=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def _snapshot(steps: list) -> str:
    out = []
    for s in steps:
        out.append({
            "order": getattr(s, "order", 0),
            "action_type": getattr(s, "action_type", ""),
            "description": getattr(s, "description", ""),
            "url": getattr(s, "url", ""),
            "selectors": getattr(s, "selectors", None) or {},
        })
    return json.dumps(out)


class SuiteStore:
    def __init__(self, db):
        self.db = db

    # -- suites ---------------------------------------------------------------

    def create_suite(self, name: str, description: str = "") -> Dict:
        sid = str(uuid.uuid4())
        self.db.conn.execute(
            "INSERT INTO suites (id, name, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (sid, name, description, _now(), _now()),
        )
        self.db.conn.commit()
        return {"id": sid, "name": name, "description": description}

    def get_suite_by_name(self, name: str) -> Optional[Dict]:
        row = self.db.conn.execute("SELECT * FROM suites WHERE name = ?", (name,)).fetchone()
        return dict(row) if row else None

    def get_suite(self, suite_id: str) -> Optional[Dict]:
        row = self.db.conn.execute("SELECT * FROM suites WHERE id = ?", (suite_id,)).fetchone()
        return dict(row) if row else None

    def list_suites(self) -> List[Dict]:
        rows = self.db.conn.execute(
            """SELECT s.*,
                      COUNT(m.id) AS member_count,
                      SUM(CASE WHEN m.status = 'approved' THEN 1 ELSE 0 END) AS approved_count
               FROM suites s LEFT JOIN suite_members m ON m.suite_id = s.id
               WHERE s.name != ?
               GROUP BY s.id ORDER BY s.created_at""",
            (CANDIDATE_INBOX,),
        ).fetchall()
        return [dict(r) for r in rows]

    def update_suite(self, suite_id: str, name: Optional[str] = None,
                     description: Optional[str] = None) -> bool:
        suite = self.get_suite(suite_id)
        if not suite:
            return False
        self.db.conn.execute(
            "UPDATE suites SET name = ?, description = ?, updated_at = ? WHERE id = ?",
            (name or suite["name"], description if description is not None else suite["description"],
             _now(), suite_id),
        )
        self.db.conn.commit()
        return True

    def delete_suite(self, suite_id: str) -> bool:
        self.db.conn.execute("DELETE FROM suite_members WHERE suite_id = ?", (suite_id,))
        cur = self.db.conn.execute("DELETE FROM suites WHERE id = ?", (suite_id,))
        self.db.conn.commit()
        return cur.rowcount > 0

    def _inbox_id(self) -> str:
        inbox = self.get_suite_by_name(CANDIDATE_INBOX)
        if inbox:
            return inbox["id"]
        return self.create_suite(CANDIDATE_INBOX, "Auto-harvested candidates awaiting review")["id"]

    # -- harvest --------------------------------------------------------------

    def harvest_candidate(
        self, *, run_id: str, journey, code: str, browser: str, base_url: str,
        conftest: str = "", exporter_version: str = "",
    ) -> Optional[Dict]:
        """Save the code that just passed as a candidate. Returns the new member,
        or None when an identical candidate/member already exists (idempotent)."""
        sig = step_signature(journey.steps)
        inbox_id = self._inbox_id()

        # dedup across ALL suites, not just the inbox — an approved member with
        # the same behavior means this run adds nothing new
        existing = self.db.conn.execute(
            """SELECT id FROM suite_members
               WHERE step_signature = ? AND base_url = ? AND browser = ?
                 AND status != 'rejected'""",
            (sig, base_url, browser),
        ).fetchone()
        if existing:
            return None

        mid = str(uuid.uuid4())
        self.db.conn.execute(
            """INSERT OR IGNORE INTO suite_members
               (id, suite_id, journey_id, source_run_id, base_url, browser,
                code, conftest, journey_snapshot, step_signature, exporter_version,
                status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'candidate', ?)""",
            (mid, inbox_id, journey.id, run_id, base_url, browser,
             code, conftest, _snapshot(journey.steps), sig, exporter_version, _now()),
        )
        self.db.conn.commit()
        return {"id": mid, "suite_id": inbox_id, "journey_id": journey.id,
                "journey_name": getattr(journey, "name", ""), "status": "candidate"}

    # -- members --------------------------------------------------------------

    def list_candidates(self) -> List[Dict]:
        rows = self.db.conn.execute(
            """SELECT m.id, m.journey_id, m.source_run_id, m.base_url, m.browser,
                      m.step_signature, m.status, m.created_at, j.name AS journey_name
               FROM suite_members m LEFT JOIN journeys j ON j.id = m.journey_id
               WHERE m.status = 'candidate'
               ORDER BY m.created_at DESC""",
        ).fetchall()
        return [dict(r) for r in rows]

    def list_members(self, suite_id: str) -> List[Dict]:
        rows = self.db.conn.execute(
            """SELECT m.id, m.journey_id, m.source_run_id, m.base_url, m.browser,
                      m.step_signature, m.status, m.approved_by, m.approved_at,
                      m.last_run_id, m.last_run_passed, m.created_at,
                      j.name AS journey_name
               FROM suite_members m LEFT JOIN journeys j ON j.id = m.journey_id
               WHERE m.suite_id = ? ORDER BY m.created_at""",
            (suite_id,),
        ).fetchall()
        members = [dict(r) for r in rows]
        for m in members:
            m["stale"] = self._is_stale(m)
        return members

    def get_member(self, member_id: str) -> Optional[Dict]:
        row = self.db.conn.execute(
            "SELECT * FROM suite_members WHERE id = ?", (member_id,)
        ).fetchone()
        return dict(row) if row else None

    def assign_member(self, member_id: str, suite_id: str) -> bool:
        cur = self.db.conn.execute(
            "UPDATE suite_members SET suite_id = ? WHERE id = ?", (suite_id, member_id)
        )
        self.db.conn.commit()
        return cur.rowcount > 0

    def set_member_status(self, member_id: str, status: str, approved_by: str = "") -> bool:
        if status == "approved":
            cur = self.db.conn.execute(
                "UPDATE suite_members SET status = 'approved', approved_by = ?, approved_at = ? WHERE id = ?",
                (approved_by, _now(), member_id),
            )
        else:
            cur = self.db.conn.execute(
                "UPDATE suite_members SET status = ? WHERE id = ?", (status, member_id)
            )
        self.db.conn.commit()
        return cur.rowcount > 0

    def record_member_run(self, member_id: str, run_id: str, passed: bool) -> None:
        self.db.conn.execute(
            "UPDATE suite_members SET last_run_id = ?, last_run_passed = ? WHERE id = ?",
            (run_id, 1 if passed else 0, member_id),
        )
        self.db.conn.commit()

    def _is_stale(self, member: Dict) -> bool:
        """A member is stale when its journey's live steps no longer hash to
        the snapshot's signature (journey was edited/re-clustered since harvest)."""
        try:
            data = self.db.get_journey_with_steps(member["journey_id"])
            if not data:
                return True
            live = []
            for s in data.get("steps", []):
                live.append(_StepView(s))
            return step_signature(live) != member["step_signature"]
        except Exception:
            return False


class _StepView:
    """Duck-typed step wrapper so step_signature works on DB row dicts too."""

    def __init__(self, row: Dict):
        self.action_type = row.get("action_type", "")
        self.url = row.get("url", "")
        sels = row.get("selectors", {})
        if isinstance(sels, str):
            try:
                sels = json.loads(sels)
            except (json.JSONDecodeError, TypeError):
                sels = {}
        self.selectors = sels
        self.order = row.get("step_order", row.get("order", 0))
        self.description = row.get("description", "")
