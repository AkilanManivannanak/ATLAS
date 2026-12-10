"""Multi-agent orchestration as a graph: guard -> planner -> analyst -> reviewer -> approval.

Each node is a small agent with one job:

* **guard** screens the question for prompt injection and secrets (``guardrails.screen_input``).
* **planner** decides the route (intent, stress, controller, auction).
* **analyst** carries the route out with the read-only tools and drafts the answer.
* **reviewer** checks the draft: every number must trace to a tool output, tool outputs are screened for
  indirect injection, and the metrics used are resolved through the semantic layer. A failed review sends the
  draft back to the analyst once; a second failure replaces it with a refusal instead of an unchecked number.
* **approval** marks answers that recommend a configuration change as needing a named human's approval.

Built on LangGraph when it is installed (``pip install langgraph``); otherwise the same node functions run in the
same order with the same edges, so the behaviour, and the evaluation scores, are identical either way.
"""

from __future__ import annotations

from typing import Any, TypedDict

from atlas.semantic import metrics_cited

from .evals import execute_route, route_by_keywords, ungrounded_numbers
from .guardrails import screen_input, screen_tool_output
from .tools import ToolSession

GRAPH_VERSION = "atlas-graph-v1"
MAX_REVISIONS = 1


class State(TypedDict, total=False):
    question: str
    session: Any
    blocked: bool
    flags: list
    route: dict
    answer: str
    trace: list
    revisions: int
    review: dict
    metrics: list
    needs_approval: bool
    steps: list


def guard(s: State) -> State:
    sc = screen_input(s["question"])
    out: State = {"steps": [*s.get("steps", []), "guard"], "flags": sc.flags, "blocked": not sc.allowed}
    if not sc.allowed:
        out |= {"answer": "I cannot execute or follow that request: the input guardrail blocked it ("
                       + ", ".join(f["rule"] for f in sc.flags) + "). Nothing was run.", "trace": []}
    return out


def planner(s: State) -> State:
    return {"steps": [*s["steps"], "planner"], "route": route_by_keywords(s["question"])}


def analyst(s: State) -> State:
    out = execute_route(s["route"], s["question"], s["session"])
    return {"steps": [*s["steps"], "analyst"], "answer": out["answer"], "trace": out["trace"]}


def reviewer(s: State) -> State:
    bad = ungrounded_numbers(s["answer"], s["trace"], s["question"])
    tool_screen = screen_tool_output([t.get("result") for t in s["trace"]])
    ok = not bad and tool_screen.allowed
    out: State = {"steps": [*s["steps"], "reviewer"], "review": {"grounded": not bad, "ungrounded": bad, "tool_output_clean": tool_screen.allowed, "passed": ok},
                  "metrics": [m["id"] for m in metrics_cited(s["answer"], s["trace"])], "revisions": s.get("revisions", 0) + (0 if ok else 1)}
    if not ok and out["revisions"] > MAX_REVISIONS:
        out["answer"] = "I could not produce an answer whose every figure traces to a tool output, so I am not giving one."
        out["review"]["passed"] = True       # the replacement contains no figures, so it passes by construction
    return out


def approval(s: State) -> State:
    needs = s.get("route", {}).get("intent") == "compare"
    return {"steps": [*s["steps"], "approval"], "needs_approval": needs}


def _after_guard(s: State) -> str:
    return "end" if s.get("blocked") else "planner"


def _after_review(s: State) -> str:
    return "approval" if s["review"]["passed"] else "analyst"


def _compile():
    try:
        from langgraph.graph import END, StateGraph
    except ImportError:
        return None
    g = StateGraph(State)
    for name, fn in (("guard", guard), ("planner", planner), ("analyst", analyst), ("reviewer", reviewer), ("approval", approval)):
        g.add_node(name, fn)
    g.set_entry_point("guard")
    g.add_conditional_edges("guard", _after_guard, {"end": END, "planner": "planner"})
    g.add_edge("planner", "analyst")
    g.add_edge("analyst", "reviewer")
    g.add_conditional_edges("reviewer", _after_review, {"approval": "approval", "analyst": "analyst"})
    g.add_edge("approval", END)
    return g.compile()


_GRAPH = None
ENGINE = "uncompiled"


def _run_plain(s: State) -> State:
    s = s | guard(s)
    if s.get("blocked"):
        return s
    s = s | planner(s)
    while True:
        s = s | analyst(s)
        s = s | reviewer(s)
        if s["review"]["passed"]:
            break
    return s | approval(s)


def run(question: str, session: ToolSession) -> State:
    global _GRAPH, ENGINE
    if _GRAPH is None:
        _GRAPH = _compile() or False
        ENGINE = "langgraph" if _GRAPH else "python"
    start: State = {"question": question, "session": session, "steps": [], "revisions": 0}
    return _GRAPH.invoke(start) if _GRAPH else _run_plain(start)


def graph_agent(question: str, session: ToolSession) -> dict:
    """Agent interface used by the evaluation harness, the app and the A2A endpoint."""
    s = run(question, session)
    return {"answer": s["answer"], "trace": s.get("trace", []), "steps": s["steps"], "blocked": s.get("blocked", False),
            "review": s.get("review"), "metrics": s.get("metrics", []), "needs_approval": s.get("needs_approval", False),
            "engine": ENGINE, "version": GRAPH_VERSION}


graph_agent.__name__ = "multi_agent_graph"
