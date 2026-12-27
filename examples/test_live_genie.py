"""Bounded live LLM verification script for Genie (Phase 6).

Requires LLM_API_KEY in the process environment. Never prints or commits credentials.

Usage:
  $env:LLM_PROVIDER="gemini"
  $env:LLM_MODEL="gemini-3.5-flash"
  $env:LLM_API_KEY="YOUR_KEY"
  python examples/test_live_genie.py
"""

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


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> None:
    if not os.getenv("LLM_API_KEY", "").strip():
        print("LLM_API_KEY is not set. Set LLM_API_KEY in your environment to run live LLM checks.")
        raise SystemExit(2)

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    tmp = tempfile.TemporaryDirectory(prefix="twiggy_live_llm_", ignore_cleanup_errors=True)
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update({
        "APP_ENV": "testing",
        "DB": str(Path(tmp.name) / "live_llm.db"),
        "MCP_URL": f"{base}/mcp",
        "PUBLIC_ORIGIN": base,
        "WEATHER_ENABLED": "0",
        "GENIE_AGENT_MODE": os.getenv("GENIE_AGENT_MODE", "auto"),
    })
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(trust_env=False, timeout=2.0) as hc:
            for _ in range(60):
                try:
                    h = hc.get(f"{base}/health")
                    if h.status_code == 200:
                        print("Health agent:", h.json().get("agent"))
                        break
                except Exception:
                    time.sleep(0.25)

        with httpx.Client(base_url=base, trust_env=False, timeout=40.0) as c:
            tok = c.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}).raise_for_status().json()["token"]
            c.headers["Authorization"] = f"Bearer {tok}"

            def ask(msg: str, key: str | None = None):
                r = c.post("/api/chat", json={"text": msg, "confirmation_id": key}).raise_for_status()
                evs = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
                res = evs[-1]["result"]
                tools = [e["tool"] for e in evs if "tool" in e]
                print(f"USER: {msg}")
                print(f"GENIE ({res['kind']}, mode={res.get('meta', {}).get('mode')}, tokens={res.get('meta', {}).get('tokens_total')}, cost={res.get('meta', {}).get('cost_usd')}, cost_status={res.get('meta', {}).get('cost_status')}): {res['text'][:180]}")
                print(f"TOOLS: {tools}\n")
                return res

            ask("Show me spicy vegetarian dishes under ₹300")
            r2 = ask("Order a masala dosa")
            ask("Make it two", r2.get("confirmation_id"))
            ask("Something nice")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        time.sleep(0.2)
        tmp.cleanup()


if __name__ == "__main__":
    main()
