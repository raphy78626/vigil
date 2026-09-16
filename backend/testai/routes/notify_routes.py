"""Channel connector config: Slack/Teams outbound webhooks."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from testai import state

router = APIRouter()


class ConnectorCreate(BaseModel):
    platform: str
    webhook_url: str
    channel: str = ""
    notify_on: str = "failed"


@router.get("/api/integrations/connectors")
async def list_connectors():
    return {"connectors": state.notifier.list_connectors()}


@router.post("/api/integrations/connectors")
async def add_connector(req: ConnectorCreate):
    try:
        return state.notifier.add_connector(
            req.platform, req.webhook_url, req.channel, req.notify_on
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/api/integrations/connectors/{connector_id}")
async def delete_connector(connector_id: str):
    if not state.notifier.delete_connector(connector_id):
        raise HTTPException(status_code=404, detail="Connector not found")
    return {"ok": True}


@router.post("/api/integrations/connectors/{connector_id}/test")
async def test_connector(connector_id: str):
    import asyncio

    loop = asyncio.get_event_loop()
    ok = await loop.run_in_executor(None, state.notifier.test_connector, connector_id)
    if not ok:
        raise HTTPException(status_code=502, detail="Test message failed — check the webhook URL.")
    return {"ok": True}
