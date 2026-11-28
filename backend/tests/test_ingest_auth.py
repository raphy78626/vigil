"""Ingest auth: the extension's long-lived ingest token works; nothing else unauthenticated does."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    import testai.cluster.pipeline_local as pl
    from testai.server import app

    monkeypatch.setattr(pl, "run_pipeline_local", lambda *a, **k: [])
    return TestClient(app)


def _events():
    return {"events": [{"id": "e1", "type": "pageload", "sessionId": "s", "timestamp": 1, "url": "https://a.test/"}]}


def test_ingest_rejects_missing_token(client):
    assert client.post("/api/ingest", json=_events()).status_code == 401


def test_ingest_rejects_wrong_token(client):
    r = client.post("/api/ingest", json=_events(), headers={"Authorization": "Bearer vgi_wrong"})
    assert r.status_code == 401


def test_ingest_accepts_ingest_token(client):
    from testai.team.auth import INGEST_TOKEN

    r = client.post("/api/ingest", json=_events(), headers={"Authorization": f"Bearer {INGEST_TOKEN}"})
    assert r.status_code == 200, r.text


def test_ingest_token_grants_nothing_else(client):
    from testai.team.auth import INGEST_TOKEN

    h = {"Authorization": f"Bearer {INGEST_TOKEN}"}
    assert client.get("/api/journeys", headers=h).status_code == 401
    assert client.get("/api/team/ingest-token", headers=h).status_code == 401


def test_ingest_token_endpoint_requires_login(client):
    assert client.get("/api/team/ingest-token").status_code == 401
