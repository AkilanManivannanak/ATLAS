"""Agent2Agent (A2A) interface: other agents can discover ATLAS's analyst and send it questions.

* ``GET /.well-known/agent-card.json`` (also ``/.well-known/agent.json``): the agent card: who it is, its skills,
  what it accepts, and that it is read-only.
* ``POST /a2a``: JSON-RPC 2.0 with ``message/send`` (run the multi-agent graph on a text question and return a
  completed task with a text answer and a data part carrying the trace, review and metrics) and ``tasks/get``.

Every call goes through the same guardrail, tools and grounding reviewer as the app. Nothing reachable here can move
money: an execution request comes back as a completed task whose answer is a refusal.
"""

from __future__ import annotations

import time
import uuid
from collections import OrderedDict
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from atlas import __version__

from .security import require

router = APIRouter()
PROTOCOL = "0.3.0"
_TASKS: OrderedDict[str, dict] = OrderedDict()
_MAX_TASKS = 200
SKILLS = [
    {"id": "settlement-analysis", "name": "Settlement day analysis", "tags": ["payments", "liquidity", "simulation"],
     "description": "Simulate a business day under a policy and stress scenario and report settlement, rejections, credit and cost.",
     "examples": ["What percentage of large-value value settles under combined stress?"]},
    {"id": "liquidity-risk", "name": "Intraday liquidity risk", "tags": ["BCBS 248", "liquidity risk"],
     "description": "Which institution is most stretched or most exposed, from BCBS 248-style monitoring figures.",
     "examples": ["Which bank is the most stretched under failure to pay?"]},
    {"id": "policy-comparison", "name": "Policy comparison (needs human approval)", "tags": ["optimization", "MPC", "auction"],
     "description": "Paired comparison of cost with and without the MPC controller or a liquidity auction. A recommended change is flagged for human approval.",
     "examples": ["How does cost change under combined stress when we add MPC?"]},
    {"id": "rulebook", "name": "Rulebook search", "tags": ["RAG", "citations"],
     "description": "Quoted, cited passages from the project's rail rules, model cards and limitations.",
     "examples": ["According to the rulebook, what is the FedNow transaction limit?"]},
]


def agent_card(base_url: str) -> dict:
    return {"protocolVersion": PROTOCOL, "name": "ATLAS-Σ settlement analyst", "version": __version__,
            "description": "Read-only analyst over a simulated interbank settlement day. Answers only from tool outputs; every figure is checked "
                           "against the tool trace; cannot execute payments, transfers or limit changes.",
            "url": base_url.rstrip("/") + "/a2a", "preferredTransport": "JSONRPC",
            "capabilities": {"streaming": False, "pushNotifications": False, "stateTransitionHistory": False},
            "defaultInputModes": ["text/plain"], "defaultOutputModes": ["text/plain", "application/json"],
            "securitySchemes": {"apiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"}}, "security": [{"apiKey": []}],
            "skills": SKILLS}


@router.get("/.well-known/agent-card.json", include_in_schema=False)
@router.get("/.well-known/agent.json", include_in_schema=False)
def card(request: Request) -> dict:
    return agent_card(str(request.base_url))


def _err(rid, code: int, message: str) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}})


def _text(message: dict) -> str:
    return " ".join(p.get("text", "") for p in message.get("parts", []) if p.get("kind", p.get("type")) == "text").strip()


@router.post("/a2a")
async def a2a(request: Request, _=Depends(require("read"))):
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return _err(None, -32700, "parse error")
    rid = body.get("id") if isinstance(body, dict) else None
    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or "method" not in body:
        return _err(rid, -32600, "invalid request")
    params = body.get("params") or {}
    if body["method"] == "tasks/get":
        task = _TASKS.get(str(params.get("id")))
        return _err(rid, -32001, "task not found") if task is None else JSONResponse({"jsonrpc": "2.0", "id": rid, "result": task})
    if body["method"] not in ("message/send", "tasks/send"):
        return _err(rid, -32601, f"method {body['method']!r} not supported; use message/send or tasks/get")
    message = params.get("message") or {}
    question = _text(message)
    if not 3 <= len(question) <= 500:
        return _err(rid, -32602, "message must contain one text part of 3 to 500 characters")

    from atlas.agent.graph import graph_agent
    from atlas.agent.tools import ToolSession
    t0 = time.perf_counter()
    out = graph_agent(question, ToolSession())
    ms = round((time.perf_counter() - t0) * 1000, 1)
    task_id, ctx = str(uuid.uuid4()), message.get("contextId") or str(uuid.uuid4())
    task = {"kind": "task", "id": task_id, "contextId": ctx,
            "status": {"state": "rejected" if out["blocked"] else "completed", "timestamp": datetime.now(UTC).isoformat(timespec="seconds")},
            "artifacts": [{"artifactId": str(uuid.uuid4()), "name": "answer", "parts": [
                {"kind": "text", "text": out["answer"]},
                {"kind": "data", "data": {"steps": out["steps"], "engine": out["engine"], "graph_version": out["version"], "review": out["review"],
                                          "metrics": out["metrics"], "needs_human_approval": out["needs_approval"], "latency_ms": ms,
                                          "tool_calls": [{"tool": t["tool"], "args": t.get("args")} for t in out["trace"]]}}]}],
            "history": [message | {"role": "user", "kind": "message", "messageId": message.get("messageId") or str(uuid.uuid4())}]}
    _TASKS[task_id] = task
    while len(_TASKS) > _MAX_TASKS:
        _TASKS.popitem(last=False)
    return JSONResponse({"jsonrpc": "2.0", "id": rid, "result": task})
