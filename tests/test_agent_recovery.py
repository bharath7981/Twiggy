"""Category H: Agent mid-turn LLM failure recovery, code gates, and concurrency safety."""

from __future__ import annotations

import concurrent.futures
import json
import os
import tempfile
from pathlib import Path

import httpx
import pytest


@pytest.mark.asyncio
async def test_llm_cannot_place_order_on_conditional_yes_or_same_turn_mutation():
    import importlib

    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    db_file = str(Path(tmp.name) / "gate.db")
    old_db = os.environ.get("DB")
    old_key = os.environ.get("LLM_API_KEY")
    os.environ["DB"] = db_file
    os.environ["LLM_API_KEY"] = "fake-key"
    try:
        import config
        config.reload_settings()
        import db, commerce, agent
        importlib.reload(db)
        importlib.reload(commerce)
        importlib.reload(agent)

        commerce.create(commerce.Profile(city="Bengaluru", diet="veg", allergens=[], budget=1000))
        from sqlalchemy import func, select
        with db.read_session() as s:
            u = s.execute(select(func.max(db.UserRow.id))).scalar_one()
        commerce.uid.set(u)
        commerce.add_to_cart("D0001", 1)
        pv = commerce.preview_order()

        step = {"n": 0}

        class FakeResp:
            status_code = 200
            def __init__(self, data):
                self._data = data
            def raise_for_status(self):
                pass
            def json(self):
                return self._data

        async def fake_post(self, url, **kwargs):
            step["n"] += 1
            if step["n"] == 1:
                return FakeResp({
                    "usage": {"prompt_tokens": 5, "completion_tokens": 5},
                    "choices": [{"message": {"role": "assistant", "tool_calls": [
                        {"id": "tc1", "type": "function", "function": {"name": "place_order", "arguments": json.dumps({"confirmation_id": pv.confirmation_id})}}
                    ]}}],
                })
            return FakeResp({
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
                "choices": [{"message": {"role": "assistant", "content": "Blocked safely."}}],
            })

        class FakeSession:
            async def list_tools(self):
                class T:
                    name = "place_order"
                    description = "place"
                    inputSchema = {"type": "object", "properties": {}}
                class R:
                    tools = [T()]
                return R()

        async def fake_call(name, **args):
            return commerce.invoke_tool(name, args)

        orig_post = httpx.AsyncClient.post
        httpx.AsyncClient.post = fake_post
        try:
            ts = agent._new_turn_state()
            reply, _ = await agent._run_llm("yes, but make it two", pv.confirmation_id, FakeSession(), fake_call, agent.llm_config(), ts)
            assert reply["kind"] != "ordered"
            assert ts["placed_order"] is False
        finally:
            httpx.AsyncClient.post = orig_post

        try:
            commerce.current_order()
            assert False, "No order should exist"
        except commerce.CommerceError as exc:
            assert exc.code == "ORDER_NOT_FOUND"
        db.engine.dispose()
    finally:
        if old_db is None:
            os.environ.pop("DB", None)
        else:
            os.environ["DB"] = old_db
        if old_key is None:
            os.environ.pop("LLM_API_KEY", None)
        else:
            os.environ["LLM_API_KEY"] = old_key
        import config
        config.reload_settings()
        tmp.cleanup()


def test_concurrent_double_submit_places_only_once(make_client):
    c = make_client({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000})
    c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
    pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
    key = pv["confirmation_id"]

    def attempt(_):
        return c.post("/api/place_order/invoke", json={"confirmation_id": key}).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        codes = list(pool.map(attempt, range(5)))

    assert codes.count(200) == 1, f"Expected exactly 1 success, got {codes}"
    assert codes.count(400) == 4
