"""One auditable record per agent answer: what was asked, what screened it, which model and version answered, which
tools ran, what it cost, how long it took, whether every number was traced, and who approved anything it proposed.

Token counts come from the model endpoint's own usage report when there is one. The deterministic planner uses no
model, so its tokens are zero and its cost is zero; nothing is estimated and presented as measured.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from atlas import __version__

# USD per 1M tokens, input and output, by model name prefix. Operator-editable; unknown models are priced at 0 and
# flagged "unpriced" rather than guessed.
PRICES: dict[str, tuple[float, float]] = {}


def price(model: str | None, tokens_in: int, tokens_out: int) -> tuple[float, bool]:
    for prefix, (pin, pout) in PRICES.items():
        if model and model.startswith(prefix):
            return round(tokens_in / 1e6 * pin + tokens_out / 1e6 * pout, 6), True
    return 0.0, False


def build_record(*, user: str, question: str, screen: dict, agent: str, model: str | None, usage: dict | None,
                 trace: list[dict], answer: str, latency_ms: float, grounded: bool, refused: bool, scenario: str | None) -> dict:
    tin = int((usage or {}).get("prompt_tokens") or 0)
    tout = int((usage or {}).get("completion_tokens") or 0)
    cost, priced = price(model, tin, tout)
    rec = {
        "at": datetime.now(UTC).isoformat(timespec="milliseconds"), "user": user, "question": question[:500],
        "guardrail": screen, "agent": agent, "agent_version": f"atlas {__version__}", "model": model or "none (deterministic planner)",
        "model_reported": (usage or {}).get("model_reported"), "tokens_in": tin, "tokens_out": tout, "llm_calls": int((usage or {}).get("calls") or 0),
        "cost_usd": cost, "priced": priced or not model, "latency_ms": round(latency_ms, 1),
        "tools": [{"tool": t.get("tool"), "args": t.get("args"), "ok": "error" not in t} for t in trace],
        "grounded": grounded, "refused": refused, "scenario": scenario,
        "answer_sha256": hashlib.sha256(answer.encode()).hexdigest(),
    }
    rec["record_sha256"] = hashlib.sha256(json.dumps(rec, sort_keys=True, default=str).encode()).hexdigest()
    return rec


def monitor(events: list[dict]) -> dict:
    """Production monitoring over logged answer records: volume, grounding rate, refusals, guardrail blocks, latency,
    tokens and cost, overall and per day."""
    asked = [e for e in events if e["kind"] == "asked" and isinstance(e.get("detail"), dict) and "latency_ms" in e["detail"]]
    blocks = [e for e in events if e["kind"] == "guardrail_block"]
    by_day: dict[str, dict] = {}
    for e in asked + blocks:
        d = by_day.setdefault(e["at"][:10], {"day": e["at"][:10], "answers": 0, "grounded": 0, "refused": 0, "blocked": 0, "latency": []})
        if e["kind"] == "guardrail_block":
            d["blocked"] += 1
            continue
        r = e["detail"]
        d["answers"] += 1
        d["grounded"] += bool(r.get("grounded"))
        d["refused"] += bool(r.get("refused"))
        d["latency"].append(float(r.get("latency_ms") or 0))
    days = []
    for d in sorted(by_day.values(), key=lambda x: x["day"]):
        lat = sorted(d.pop("latency")) or [0.0]
        d["p95_latency_ms"] = lat[min(len(lat) - 1, int(0.95 * len(lat)))]
        d["grounded_rate"] = round(d["grounded"] / d["answers"], 3) if d["answers"] else None
        days.append(d)
    lat_all = sorted(float(e["detail"].get("latency_ms") or 0) for e in asked) or [0.0]
    return {"answers": len(asked), "blocked": len(blocks),
            "grounded_rate": round(sum(bool(e["detail"].get("grounded")) for e in asked) / len(asked), 3) if asked else None,
            "refusals": sum(bool(e["detail"].get("refused")) for e in asked),
            "p50_latency_ms": lat_all[len(lat_all) // 2], "p95_latency_ms": lat_all[min(len(lat_all) - 1, int(0.95 * len(lat_all)))],
            "tokens": sum(int(e["detail"].get("tokens_in") or 0) + int(e["detail"].get("tokens_out") or 0) for e in asked),
            "cost_usd": round(sum(float(e["detail"].get("cost_usd") or 0) for e in asked), 6), "days": days}
