"""Shared pytest fixtures using an isolated temp SQLite DB and live uvicorn server."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def dataset() -> dict:
    return {
        "restaurants": json.loads((ROOT / "data/restaurants.json").read_text(encoding="utf-8")),
        "dishes": json.loads((ROOT / "data/dishes.json").read_text(encoding="utf-8")),
        "intents": json.loads((ROOT / "data/intents.json").read_text(encoding="utf-8")),
    }


@pytest.fixture(scope="session")
def server_url():
    """Launch an isolated uvicorn instance with a temp SQLite DB and deterministic mode."""
    tmp = tempfile.TemporaryDirectory(prefix="twiggy_pytest_")
    db_path = str(Path(tmp.name) / "pytest.db")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("LLM_API_KEY", None)
    env.update(
        {
            "APP_ENV": "testing",
            "DB": db_path,
            "MCP_URL": f"{base}/mcp",
            "PUBLIC_ORIGIN": base,
            "WEATHER_ENABLED": "0",
            "STEP_SECONDS": "2",
            "RATE_LIMIT_PER_MIN": "5000",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ready = False
    try:
        with httpx.Client(trust_env=False, timeout=2.0) as c:
            for _ in range(60):
                if proc.poll() is not None:
                    break
                try:
                    r = c.get(f"{base}/health")
                    if r.status_code == 200 and r.json().get("ok"):
                        ready = True
                        break
                except Exception:
                    time.sleep(0.25)
        if not ready:
            raise RuntimeError(f"Test server failed to start on {base}")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        time.sleep(0.2)
        tmp.cleanup()


@pytest.fixture
def make_client(server_url: str):
    """Factory creating an authenticated httpx.Client for a fresh isolated eval user."""
    created: list[httpx.Client] = []

    def _create(profile: dict | None = None) -> httpx.Client:
        prof = profile or {
            "diet": "veg",
            "allergens": [],
            "city": "Bengaluru",
            "budget": 1000,
        }
        c = httpx.Client(base_url=server_url, trust_env=False, timeout=20.0)
        tok = c.post("/api/eval/token", json=prof).raise_for_status().json()["token"]
        c.headers["Authorization"] = f"Bearer {tok}"
        created.append(c)
        return c

    yield _create
    for c in created:
        c.close()


def chat_turn(client: httpx.Client, text: str, confirmation_id: str | None = None) -> tuple[dict, list[dict]]:
    r = client.post("/api/chat", json={"text": text, "confirmation_id": confirmation_id})
    r.raise_for_status()
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    tool_events = [e for e in events if "tool" in e]
    return events[-1]["result"], tool_events
