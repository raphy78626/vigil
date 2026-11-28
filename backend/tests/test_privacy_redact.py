"""Server-side redaction: parity with extension/redact.js + ingest wiring."""

import json
from pathlib import Path

import pytest

from testai.privacy import redact_event, redact_text, redact_url

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "extension" / "tests" / "redaction-vectors.json").read_text()
)


@pytest.mark.parametrize("raw,expected", VECTORS["text"])
def test_text_vectors(raw, expected):
    assert redact_text(raw) == expected


@pytest.mark.parametrize("raw,expected", VECTORS["url"])
def test_url_vectors(raw, expected):
    assert redact_url(raw) == expected


def test_redact_event_nested_and_structural():
    ev = {
        "id": "evt-1", "sessionId": "s-1", "type": "click", "timestamp": 1, "domain": "a.test",
        "url": "https://a.test/x?token=t",
        "pageTitle": "Inbox — alice@example.com",
        "element": {
            "tagName": "a",
            "value": "4111 1111 1111 1111",
            "selectors": {
                "id": "row_bob@example.com",
                "text": "Bob 415-555-0132",
                "href": "/u?email=bob@example.com",
                "dataAttributes": {"data-user": "carol@example.com"},
            },
            "ancestors": [{"tagName": "div", "href": "/reset?code=123456"}],
        },
        "navigation": {"fromUrl": "https://a.test/?sid=1", "toUrl": "https://a.test/", "trigger": "pageload"},
    }
    out = redact_event(ev)
    assert out["id"] == "evt-1" and out["sessionId"] == "s-1" and out["type"] == "click"
    assert out["url"] == "https://a.test/x?token=[REDACTED]"
    assert out["pageTitle"] == "Inbox — [EMAIL]"
    assert out["element"]["value"] == "[CARD]"
    assert out["element"]["selectors"]["id"] == "[EMAIL]"
    assert out["element"]["selectors"]["text"] == "Bob [PHONE]"
    assert out["element"]["selectors"]["href"] == "/u?email=[REDACTED]"
    assert out["element"]["selectors"]["dataAttributes"]["data-user"] == "[EMAIL]"
    assert out["element"]["ancestors"][0]["href"] == "/reset?code=[REDACTED]"
    assert out["navigation"]["fromUrl"] == "https://a.test/?sid=[REDACTED]"
    assert ev["pageTitle"] == "Inbox — alice@example.com", "input must not be mutated"


def test_ingest_redacts_before_pipeline(monkeypatch):
    """POST /api/ingest must hand the clustering pipeline redacted events only."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import testai.cluster.pipeline_local as pl
    from testai.routes import ingest

    seen = {}

    def fake_pipeline(path, db_path=None, verbose=False):
        seen["events"] = json.loads(Path(path).read_text())
        return []

    monkeypatch.setattr(pl, "run_pipeline_local", fake_pipeline)
    from testai.team.auth import INGEST_TOKEN

    app = FastAPI()
    app.include_router(ingest.token_router)
    client = TestClient(app)

    raw = [{
        "id": "e1", "type": "input", "sessionId": "s1", "timestamp": 1,
        "url": "https://app.test/signup?email=alice@example.com&ref=home",
        "pageTitle": "Welcome alice@example.com",
        "element": {"tagName": "input", "value": "alice@example.com", "selectors": {"name": "contact"}},
    }]
    resp = client.post("/api/ingest", json={"events": raw}, headers={"Authorization": f"Bearer {INGEST_TOKEN}"})
    assert resp.status_code == 200, resp.text
    blob = json.dumps(seen["events"])
    assert "alice@example.com" not in blob
    assert seen["events"][0]["url"] == "https://app.test/signup?email=[REDACTED]&ref=home"
