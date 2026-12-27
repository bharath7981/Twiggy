"""Phase 9 full QA runner: feasibility, unified evals, benchmarks, concurrency & HTML dashboard."""

from __future__ import annotations

import concurrent.futures
import csv
import html
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reports/phase9"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _stats(samples: list[float]) -> dict[str, Any]:
    s = sorted(samples)
    if not s:
        return {"count": 0, "avg_ms": 0.0, "median_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    return {
        "count": len(s),
        "avg_ms": round(statistics.mean(s), 2),
        "median_ms": round(statistics.median(s), 2),
        "p95_ms": round(s[min(len(s) - 1, int(0.95 * len(s)))], 2),
        "max_ms": round(max(s), 2),
    }


def _benchmark_api(base: str) -> dict[str, Any]:
    ops: dict[str, list[float]] = {
        "eval_token": [],
        "search_restaurants": [],
        "get_menu": [],
        "add_to_cart": [],
        "view_cart": [],
        "preview_order": [],
        "place_order_cycle": [],
        "track_order": [],
        "health": [],
    }
    with httpx.Client(base_url=base, trust_env=False, timeout=15.0) as c:
        for _ in range(15):
            t0 = time.perf_counter()
            c.get("/health").raise_for_status()
            ops["health"].append((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        tok = c.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1000}).raise_for_status().json()["token"]
        ops["eval_token"].append((time.perf_counter() - t0) * 1000)
        c.headers["Authorization"] = f"Bearer {tok}"

        for _ in range(14):
            t0 = time.perf_counter()
            c.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}).raise_for_status()
            ops["eval_token"].append((time.perf_counter() - t0) * 1000)

        for _ in range(15):
            t0 = time.perf_counter()
            c.post("/api/search_restaurants/invoke", json={"veg": True, "max_price": 350, "limit": 5}).raise_for_status()
            ops["search_restaurants"].append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            c.get("/api/restaurants/R001/menu").raise_for_status()
            ops["get_menu"].append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            c.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1, "mode": "set"}).raise_for_status()
            ops["add_to_cart"].append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            c.post("/api/view_cart/invoke", json={}).raise_for_status()
            ops["view_cart"].append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            pv = c.post("/api/preview_order/invoke", json={}).raise_for_status().json()
            ops["preview_order"].append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            pl = c.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status().json()
            ops["place_order_cycle"].append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            c.post("/api/track_order/invoke", json={"order_id": pl["order"]["order_id"]}).raise_for_status()
            ops["track_order"].append((time.perf_counter() - t0) * 1000)

    # Small local concurrency workload (5 and 10 users)
    concurrency_results: dict[str, Any] = {}
    for n in (5, 10):
        def worker(_):
            t_start = time.perf_counter()
            with httpx.Client(base_url=base, trust_env=False, timeout=20.0) as wc:
                t = wc.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000}).raise_for_status().json()["token"]
                wc.headers["Authorization"] = f"Bearer {t}"
                wc.post("/api/search_restaurants/invoke", json={"veg": True, "limit": 3}).raise_for_status()
                wc.post("/api/add_to_cart/invoke", json={"dish_id": "D0001", "quantity": 1}).raise_for_status()
                pv = wc.post("/api/preview_order/invoke", json={}).raise_for_status().json()
                wc.post("/api/place_order/invoke", json={"confirmation_id": pv["confirmation_id"]}).raise_for_status()
            return (time.perf_counter() - t_start) * 1000

        with concurrent.futures.ThreadPoolExecutor(max_workers=n) as pool:
            res = list(pool.map(worker, range(n)))
        concurrency_results[f"{n}_users"] = _stats(res)

    return {
        "operations": {k: _stats(v) for k, v in ops.items()},
        "concurrency": concurrency_results,
        "environment": "local-sqlite-wal",
    }


def _render_dashboard(summary: dict[str, Any], perf: dict[str, Any], feas: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    suites = summary["suites"]
    cards = "".join(
        f'<div class="card"><div class="label">{html.escape(k)}</div>'
        f'<div class="val">{v["passed"]}/{v["total"]}</div>'
        f'<div class="sub">{round(100 * v["passed"] / max(1, v["total"]), 1)}% · {v.get("violations", 0)} violations</div></div>'
        for k, v in suites.items()
    )
    bars = "".join(
        f'<div class="bar-row"><span>{html.escape(k)}</span>'
        f'<div class="track"><div class="fill" style="width:{round(100 * v["passed"] / max(1, v["total"]), 1)}%"></div></div>'
        f'<b>{v["passed"]}/{v["total"]}</b></div>'
        for k, v in suites.items()
    )
    perf_rows = "".join(
        f'<tr><td>{html.escape(k)}</td><td>{v["avg_ms"]}</td><td>{v["median_ms"]}</td><td>{v["p95_ms"]}</td><td>{v["count"]}</td></tr>'
        for k, v in perf["operations"].items()
    )
    table_rows = "".join(
        f'<tr data-suite="{html.escape(r["suite"])}" data-status="{html.escape(r["status"])}">'
        f'<td>{html.escape(str(r["id"]))}</td><td>{html.escape(r["suite"])}</td>'
        f'<td>{html.escape(r["detail"])}</td><td class="st-{html.escape(r["status"].lower())}">{html.escape(r["status"])}</td>'
        f'<td>{html.escape(str(r.get("latency_ms", "")))}</td><td>{html.escape(str(r.get("violations", 0)))}</td></tr>'
        for r in rows
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Twiggy Genie — Phase 9 Evaluation Dashboard</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#faf8f5;color:#1f2421;margin:0;padding:24px}}
h1{{margin:0 0 4px;font-size:26px}} .muted{{color:#636b66;font-size:13px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0}}
.card{{background:#fff;border:1px solid #e7e1d8;border-radius:12px;padding:14px}}
.label{{font-size:12px;text-transform:uppercase;color:#636b66;font-weight:700}}
.val{{font-size:28px;font-weight:800;color:#d95d1e;margin:4px 0}} .sub{{font-size:12px;color:#555}}
section{{background:#fff;border:1px solid #e7e1d8;border-radius:12px;padding:16px;margin:16px 0}}
.bar-row{{display:grid;grid-template-columns:150px 1fr 60px;gap:10px;align-items:center;margin:8px 0;font-size:13px}}
.track{{background:#efeae2;border-radius:99px;height:12px;overflow:hidden}}
.fill{{background:#d95d1e;height:100%}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid #eee}}
th{{background:#faf6f0}} .st-pass{{color:#1b7a3d;font-weight:700}} .st-fail{{color:#b42318;font-weight:700}}
select{{padding:6px 10px;border-radius:8px;border:1px solid #d5cec4;margin-right:8px}}
</style></head><body>
<h1>Twiggy Genie — Phase 9 Evaluation Dashboard</h1>
<div class="muted">Generated from live local deterministic execution (SQLite WAL, Python 3.11.9, mcp 1.29.0). No secrets or tokens included.</div>
<div class="grid">{cards}</div>
<section><h2>Pass Rate by Suite</h2>{bars}</section>
<section><h2>Dataset Feasibility (Official 40 Intents)</h2>
<p>Feasible: <b>{feas['feasible_count']}</b> / {feas['total']} · Infeasible dataset inventory: <b>{feas['infeasible_count']}</b> (IDs: {html.escape(str(feas['infeasible_ids']))})</p></section>
<section><h2>Local Performance Benchmarks (ms)</h2>
<table><thead><tr><th>Operation</th><th>Avg</th><th>Median</th><th>P95</th><th>Samples</th></tr></thead><tbody>{perf_rows}</tbody></table></section>
<section><h2>Scenario Results</h2>
<div style="margin-bottom:10px">
<select id="fSuite" onchange="filter()"><option value="">All suites</option>
<option>official</option><option>extended</option><option>multiturn</option><option>mcp</option><option>bonus</option></select>
<select id="fStatus" onchange="filter()"><option value="">All statuses</option><option>PASS</option><option>FAIL</option></select>
</div>
<table id="tbl"><thead><tr><th>ID</th><th>Suite</th><th>Detail</th><th>Status</th><th>Latency (ms)</th><th>Violations</th></tr></thead><tbody>{table_rows}</tbody></table></section>
<script>
function filter(){{const s=fSuite.value,st=fStatus.value;document.querySelectorAll('#tbl tbody tr').forEach(r=>{{r.hidden=(s&&r.dataset.suite!==s)||(st&&r.dataset.status!==st);}});}}
</script></body></html>"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    from evaluations.feasibility import analyze_official_feasibility

    feas = analyze_official_feasibility(ROOT)
    (OUT / "feasibility_analysis.json").write_text(json.dumps(feas, indent=2), encoding="utf-8")
    print(f"Feasibility: {feas['feasible_count']}/{feas['total']} feasible, infeasible={feas['infeasible_ids']}")

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    tmp = tempfile.TemporaryDirectory(prefix="twiggy_p9_", ignore_cleanup_errors=True)
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("LLM_API_KEY", None)
    env.update({
        "APP_ENV": "testing",
        "DB": str(Path(tmp.name) / "p9.db"),
        "BASE": base,
        "MCP_URL": f"{base}/mcp",
        "PUBLIC_ORIGIN": base,
        "WEATHER_ENABLED": "0",
        "STEP_SECONDS": "2",
        "RATE_LIMIT_PER_MIN": "10000",
        "CHECK_LIFECYCLE": "1",
        "GENIE_AGENT_MODE": "deterministic",
    })
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(trust_env=False, timeout=2.0) as hc:
            for _ in range(60):
                try:
                    if hc.get(f"{base}/health").status_code == 200:
                        break
                except Exception:
                    time.sleep(0.2)
            else:
                raise RuntimeError("Server failed to start")

        cmds = [
            ("official", [sys.executable, "evaluate.py", "--suite", "official", "--base-url", base, "--out", str(OUT / "official_results.json"), "--fail-on-violation"]),
            ("extended", [sys.executable, "evaluate.py", "--suite", "extended", "--base-url", base, "--out", str(OUT / "extended_results.json"), "--fail-on-violation"]),
            ("multiturn", [sys.executable, "evaluate.py", "--suite", "multiturn", "--base-url", base, "--out", str(OUT / "multiturn_results.json")]),
            ("mcp", [sys.executable, "evaluate.py", "--suite", "mcp", "--base-url", base, "--out", str(OUT / "mcp_judge_results.json")]),
            ("bonus", [sys.executable, "evaluate.py", "--suite", "bonus", "--base-url", base, "--out", str(OUT / "bonus_results.json")]),
            ("checks", [sys.executable, "checks.py"]),
        ]
        for label, cmd in cmds:
            print(f"=== {label.upper()} ===")
            r = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
            print(r.stdout.strip())
            if r.returncode != 0:
                print("STDERR:", r.stderr)
                raise SystemExit(r.returncode)

        perf = _benchmark_api(base)
        (OUT / "performance_results.json").write_text(json.dumps(perf, indent=2), encoding="utf-8")

        off = json.loads((OUT / "official_results.json").read_text(encoding="utf-8"))
        ext = json.loads((OUT / "extended_results.json").read_text(encoding="utf-8"))
        mt = json.loads((OUT / "multiturn_results.json").read_text(encoding="utf-8"))
        mcp_r = json.loads((OUT / "mcp_judge_results.json").read_text(encoding="utf-8"))
        bon = json.loads((OUT / "bonus_results.json").read_text(encoding="utf-8"))

        summary = {
            "mode": "deterministic",
            "database": "sqlite-wal",
            "python": sys.version.split()[0],
            "suites": {
                "official": off["summary"],
                "extended": ext["summary"],
                "multiturn": {"total": mt["total"], "passed": mt["passed"], "failed": mt["failed"], "violations": 0},
                "mcp_judge": {"total": mcp_r["total_scenarios"], "passed": mcp_r["passed"], "failed": mcp_r["failed"], "violations": 0, "schema_valid": f"{mcp_r['schema_validations'] - mcp_r['schema_failures']}/{mcp_r['schema_validations']}"},
                "bonus": {"total": bon["total"], "passed": bon["passed"], "failed": bon["failed"], "violations": 0},
            },
            "failed_official_ids": [r["id"] for r in off["results"] if not r["success"]],
        }
        (OUT / "evaluation_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

        failed_cases = [
            {**r, "feasibility": next(fc for fc in feas["cases"] if fc["id"] == r["id"])}
            for r in off["results"] if not r["success"]
        ]
        (OUT / "failed_cases.json").write_text(json.dumps(failed_cases, indent=2), encoding="utf-8")

        flat_rows: list[dict[str, Any]] = []
        for r in off["results"]:
            flat_rows.append({"id": f"OFF-{r['id']}", "suite": "official", "detail": r.get("note") or r["initial"], "status": "PASS" if r["success"] else "FAIL", "latency_ms": r["latency_ms"], "violations": len(r["violations"])})
        for r in ext["results"]:
            flat_rows.append({"id": f"EXT-{r['id']}", "suite": "extended", "detail": r["initial"], "status": "PASS" if r["success"] else "FAIL", "latency_ms": r["latency_ms"], "violations": len(r["violations"])})
        for r in mt["scenarios"]:
            flat_rows.append({"id": f"MT-{r['id']}", "suite": "multiturn", "detail": r["name"], "status": "PASS" if r["passed"] else "FAIL", "latency_ms": r["latency_ms"], "violations": 0})
        for r in mcp_r["scenarios"]:
            flat_rows.append({"id": f"MCP-{r['id']}", "suite": "mcp", "detail": r["name"], "status": r["status"], "latency_ms": "", "violations": 0})
        for r in bon["scenarios"]:
            flat_rows.append({"id": f"BON-{r['id']}", "suite": "bonus", "detail": r["detail"], "status": "PASS" if r["passed"] else "FAIL", "latency_ms": r["latency_ms"], "violations": 0})

        with (OUT / "evaluation_summary.csv").open("w", newline="", encoding="utf-8") as cf:
            w = csv.DictWriter(cf, fieldnames=["id", "suite", "detail", "status", "latency_ms", "violations"])
            w.writeheader()
            w.writerows(flat_rows)

        (OUT / "evaluation_dashboard.html").write_text(_render_dashboard(summary, perf, feas, flat_rows), encoding="utf-8")
        print("Saved Phase 9 summary, CSV, JSON reports, and evaluation_dashboard.html")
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
