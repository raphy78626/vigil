"""Outbound channel connectors — post run results into Slack/Teams channels.

Outbound-only by design: Vigil POSTs to incoming-webhook URLs the user pastes
in Settings. No bot install, no OAuth2, no inbound endpoints.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import httpx

_CONFIG_PATH = Path.home() / ".vigil" / "connectors.json"

NOTIFY_ON = ("failed", "red_verdict", "all")


class Notifier:
    def __init__(self):
        self._connectors: List[Dict] = self._load()

    def _load(self) -> List[Dict]:
        if _CONFIG_PATH.exists():
            try:
                return json.loads(_CONFIG_PATH.read_text())
            except json.JSONDecodeError:
                return []
        return []

    def _save(self) -> None:
        _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CONFIG_PATH.write_text(json.dumps(self._connectors, indent=2))
        _CONFIG_PATH.chmod(0o600)

    # -- config ---------------------------------------------------------------

    def list_connectors(self) -> List[Dict]:
        out = []
        for c in self._connectors:
            masked = dict(c)
            url = c.get("webhook_url", "")
            masked["webhook_url"] = url[:30] + "…" if len(url) > 30 else url
            out.append(masked)
        return out

    def add_connector(self, platform: str, webhook_url: str,
                      channel: str = "", notify_on: str = "failed") -> Dict:
        if platform not in ("slack", "teams"):
            raise ValueError("platform must be 'slack' or 'teams'")
        if not webhook_url.startswith("https://"):
            raise ValueError("webhook_url must be https")
        if notify_on not in NOTIFY_ON:
            notify_on = "failed"
        c = {
            "id": str(uuid.uuid4()),
            "platform": platform,
            "webhook_url": webhook_url,
            "channel": channel,
            "notify_on": notify_on,
            "enabled": True,
        }
        self._connectors.append(c)
        self._save()
        return {**c, "webhook_url": webhook_url[:30] + "…"}

    def delete_connector(self, connector_id: str) -> bool:
        before = len(self._connectors)
        self._connectors = [c for c in self._connectors if c["id"] != connector_id]
        if len(self._connectors) < before:
            self._save()
            return True
        return False

    def _get(self, connector_id: str) -> Optional[Dict]:
        return next((c for c in self._connectors if c["id"] == connector_id), None)

    # -- payload builders -------------------------------------------------------

    @staticmethod
    def _slack_payload(title: str, color: str, fields: List[Dict], channel: str = "") -> Dict:
        payload = {
            "text": title,
            "attachments": [{
                "color": color,
                "fields": fields,
                "footer": "Vigil",
                "ts": int(datetime.now(timezone.utc).timestamp()),
            }],
        }
        if channel:
            payload["channel"] = channel
        return payload

    @staticmethod
    def _teams_payload(title: str, color: str, fields: List[Dict]) -> Dict:
        """Adaptive Card wrapped for Teams incoming webhooks / Workflows."""
        facts = [{"title": f["title"], "value": str(f["value"])} for f in fields]
        return {
            "type": "message",
            "attachments": [{
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {"type": "TextBlock", "text": title, "weight": "Bolder",
                         "size": "Medium", "wrap": True,
                         "color": {"#2eb886": "Good", "#e01e5a": "Attention",
                                   "#daa038": "Warning"}.get(color, "Default")},
                        {"type": "FactSet", "facts": facts},
                    ],
                },
            }],
        }

    def _post(self, connector: Dict, title: str, color: str, fields: List[Dict]) -> bool:
        if connector["platform"] == "teams":
            payload = self._teams_payload(title, color, fields)
        else:
            payload = self._slack_payload(title, color, fields, connector.get("channel", ""))
        try:
            resp = httpx.post(connector["webhook_url"], json=payload, timeout=10)
            return resp.status_code in (200, 202)
        except Exception:
            return False

    # -- notifications ----------------------------------------------------------

    def _should_notify(self, connector: Dict, passed: bool, verdict: str) -> bool:
        if not connector.get("enabled"):
            return False
        mode = connector.get("notify_on", "failed")
        if mode == "all":
            return True
        if mode == "failed":
            return not passed
        if mode == "red_verdict":
            return (not passed) or verdict in ("red", "needs_human")
        return False

    def notify_run(self, *, journey_name: str, passed: bool, run_id: str,
                   base_url: str = "", duration_ms: int = 0, browser: str = "",
                   healed: bool = False, error: str = "", verdict: str = "") -> int:
        """Post a run result to every matching connector. Returns count posted."""
        status = "PASSED" if passed else "FAILED"
        color = "#2eb886" if passed else "#e01e5a"
        fields = [
            {"title": "Journey", "value": journey_name, "short": True},
            {"title": "Status", "value": status, "short": True},
            {"title": "Browser", "value": browser or "chromium", "short": True},
            {"title": "Duration", "value": f"{duration_ms / 1000:.1f}s", "short": True},
        ]
        if verdict:
            fields.append({"title": "Judge verdict", "value": verdict.upper(), "short": True})
        if healed:
            fields.append({"title": "Auto-healed", "value": "yes — selectors drifted", "short": True})
        if base_url:
            fields.append({"title": "Target", "value": base_url, "short": False})
        if error and not passed:
            fields.append({"title": "Error", "value": error[:300], "short": False})
        fields.append({"title": "Run", "value": run_id[:8], "short": True})

        sent = 0
        for c in self._connectors:
            if self._should_notify(c, passed, verdict):
                if self._post(c, f"Vigil: {journey_name} — {status}", color, fields):
                    sent += 1
        return sent

    def notify_suite(self, *, suite_name: str, total: int, passed: int, failed: int) -> int:
        """One digest per suite batch run — never a message per member."""
        ok = failed == 0
        color = "#2eb886" if ok else "#e01e5a"
        fields = [
            {"title": "Suite", "value": suite_name, "short": True},
            {"title": "Result", "value": f"{passed}/{total} passed", "short": True},
        ]
        sent = 0
        for c in self._connectors:
            if self._should_notify(c, ok, ""):
                if self._post(c, f"Vigil suite: {suite_name} — {passed}/{total} passed", color, fields):
                    sent += 1
        return sent

    def test_connector(self, connector_id: str) -> bool:
        c = self._get(connector_id)
        if not c:
            return False
        return self._post(
            c, "Vigil test message",
            "#2eb886",
            [{"title": "Status", "value": "Connector configured correctly", "short": False}],
        )
