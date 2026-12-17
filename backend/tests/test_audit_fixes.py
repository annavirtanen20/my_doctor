"""Регрессии по аудиту 17.12.2026 (блокеры К1–К6)."""
import asyncio
import json

import httpx

from app.services import consilium


def test_zdr_kept_when_retrying_after_400():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(400, json={"error": "reasoning not supported"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"ok\": true}"}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await consilium._call_openrouter_json(client, "m/x", "sys", "{}", timeout_sec=5)

    consilium.settings.openrouter_enforce_zdr = True
    assert asyncio.run(run()) == {"ok": True}
    assert len(bodies) == 2
    assert all(b.get("provider") == {"data_collection": "deny"} for b in bodies)
