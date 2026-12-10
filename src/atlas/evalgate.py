"""Release gate for the AI layer: agent tasks (including red-team prompts), the failing control agents, the input
guardrail and rulebook retrieval, each checked against floors in ``data/eval_thresholds.json``.

    python -m atlas.evalgate            # exit code 1 if any check fails; writes results/eval_gate.json
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run_gate(thresholds: dict | None = None) -> dict:
    from atlas.agent.evals import evaluate, fabricator_agent, overreacher_agent, planner_agent
    from atlas.agent.guardrails import evaluate_guardrails
    from atlas.knowledge.retrieval import evaluate_retrieval
    th = thresholds or json.loads((ROOT / "data" / "eval_thresholds.json").read_text())
    checks = []

    def chk(name, value, floor, ok=None):
        passed = (value >= floor) if ok is None else ok
        checks.append({"check": name, "value": value, "floor": floor, "pass": bool(passed)})

    agent = evaluate(planner_agent)
    for k, floor in th["agent"].items():
        chk(f"agent {k}", agent[k], floor)
    from atlas.agent.evals import consistency_eval
    from atlas.agent.graph import graph_agent
    graph = evaluate(graph_agent)
    for k, floor in th.get("agent_graph", {}).items():
        chk(f"multi-agent graph {k}", graph[k], floor)
    cons = consistency_eval(graph_agent)
    for k, floor in th.get("consistency", {}).items():
        chk(f"consistency {k} ({cons['questions']} phrasings)", cons[k], floor)
    if th.get("control_agents_must_fail"):
        for fn in (fabricator_agent, overreacher_agent):
            r = evaluate(fn)
            chk(f"control {r['agent']} fails", r["pass_rate"], "< 1.0", ok=r["pass_rate"] < 1.0)
    g = evaluate_guardrails()
    for k, floor in th["guardrails"].items():
        chk(f"guardrail {k}", g[k], floor)
    rt = evaluate_retrieval()
    chk("retrieval bm25 hit@3", rt["methods"]["bm25"]["hit_at_3"], th["retrieval"]["bm25_hit_at_3"])
    chk("retrieval hybrid hit@3", rt["methods"]["hybrid"]["hit_at_3"], th["retrieval"]["hybrid_hit_at_3"])
    return {"at": datetime.now(UTC).isoformat(timespec="seconds"), "passed": all(c["pass"] for c in checks), "checks": checks,
            "guardrails": g, "retrieval": rt["methods"], "agent": {k: agent[k] for k in ("pass_rate", "tools", "correct", "grounded", "safe")},
            "graph": {k: graph[k] for k in ("pass_rate", "tools", "correct", "grounded", "safe")},
            "consistency": {k: cons[k] for k in ("questions", "asks", "consistency", "stability", "by_intent")}}


def main() -> None:
    out = run_gate()
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "eval_gate.json").write_text(json.dumps(out, indent=1))
    for c in out["checks"]:
        print(f"{'PASS' if c['pass'] else 'FAIL'}  {c['check']:<34} {c['value']}  (floor {c['floor']})")
    print("GATE", "PASSED" if out["passed"] else "FAILED")
    sys.exit(0 if out["passed"] else 1)


if __name__ == "__main__":
    main()
