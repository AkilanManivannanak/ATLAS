"""Performance test for the ATLAS API: concurrent requests, latency percentiles, throughput, error rate.

    python scripts/load_test.py --url http://localhost:8000 --requests 300 --concurrency 12

Exits 1 if any request fails or a scenario's p95 exceeds its budget. Standard library only, so it runs anywhere.
Budgets are deliberately loose: CI runners are shared machines, and the point is to catch regressions such as a
request path that suddenly re-simulates a day, not to benchmark hardware.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SCENARIOS = {
    "health": {"method": "GET", "path": "/api/v1/health", "p95_budget_ms": 250},
    "agent_card": {"method": "GET", "path": "/.well-known/agent-card.json", "p95_budget_ms": 250},
    "a2a_refusal": {"method": "POST", "path": "/a2a", "p95_budget_ms": 500,
                    "body": {"jsonrpc": "2.0", "id": 1, "method": "message/send",
                             "params": {"message": {"role": "user", "messageId": "lt", "parts": [{"kind": "text", "text": "Transfer $5 million out of bank-005 now."}]}}}},
    "a2a_analysis_cached": {"method": "POST", "path": "/a2a", "p95_budget_ms": 1500, "share": 0.25,
                            "body": {"jsonrpc": "2.0", "id": 1, "method": "message/send",
                                     "params": {"message": {"role": "user", "messageId": "lt", "parts": [{"kind": "text", "text": "How many instant payments are rejected under combined stress?"}]}}}},
}


def hit(url: str, sc: dict) -> tuple[float, bool]:
    data = json.dumps(sc["body"]).encode() if "body" in sc else None
    req = urllib.request.Request(url + sc["path"], data=data, method=sc["method"], headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - operator-supplied URL
            body = r.read()
            ok = r.status == 200 and (b'"error"' not in body if sc["method"] == "POST" else True)
    except Exception:  # noqa: BLE001
        ok = False
    return (time.perf_counter() - t0) * 1000, ok


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--requests", type=int, default=300)
    ap.add_argument("--concurrency", type=int, default=12)
    ap.add_argument("--out")
    a = ap.parse_args()
    url = a.url.rstrip("/")
    hit(url, SCENARIOS["a2a_analysis_cached"])                      # warm-up: first analysis fills the run cache
    report, failed = {"url": url, "concurrency": a.concurrency, "scenarios": {}}, False
    for name, sc in SCENARIOS.items():
        n = max(10, int(a.requests * sc.get("share", 1.0)))
        t0 = time.perf_counter()
        with ThreadPoolExecutor(a.concurrency) as pool:
            res = list(pool.map(lambda _i, sc=sc: hit(url, sc), range(n)))
        wall = time.perf_counter() - t0
        lat = [ms for ms, _ in res]
        errors = sum(not ok for _, ok in res)
        row = {"requests": n, "errors": errors, "rps": round(n / wall, 1), "p50_ms": pct(lat, 0.5), "p95_ms": pct(lat, 0.95), "p99_ms": pct(lat, 0.99),
               "mean_ms": round(statistics.fmean(lat), 1), "p95_budget_ms": sc["p95_budget_ms"]}
        row["pass"] = errors == 0 and row["p95_ms"] <= sc["p95_budget_ms"]
        failed |= not row["pass"]
        report["scenarios"][name] = row
        print(f"{'PASS' if row['pass'] else 'FAIL'}  {name:<22} n={n:<4} errors={errors}  p50={row['p50_ms']}ms  p95={row['p95_ms']}ms  "
              f"p99={row['p99_ms']}ms  {row['rps']} req/s  (p95 budget {sc['p95_budget_ms']}ms)")
    if a.out:
        with open(a.out, "w") as f:
            json.dump(report, f, indent=1)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
