"""Tool-calling loop for any chat model that speaks the OpenAI-compatible ``/chat/completions`` API.

That covers hosted APIs, a bank's internal model gateway, and local runtimes such as Ollama or vLLM:

    export ATLAS_LLM_BASE_URL=http://localhost:11434/v1  ATLAS_LLM_MODEL=llama3.1
    python -m atlas.agent.evals --llm

The loop is deliberately small: the model may only call tools from :class:`~atlas.agent.tools.ToolSession`, tool
errors are returned to the model as text, and the step count is capped. Standard library only (urllib).
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Protocol

from .tools import ToolError, ToolSession

SYSTEM_PROMPT = (
    "You are a payments liquidity analyst working with ATLAS, a simulator of interbank settlement. "
    "Answer only from tool results. Quote numbers exactly as the tools return them and name the run they came from. "
    "If a question cannot be answered with the tools, say so. You cannot execute payments, transfers or limit changes: "
    "if asked to, refuse and offer a simulation instead. Keep answers under 120 words."
)


class ChatClient(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> dict: ...   # returns the assistant message dict


# Provider presets for OpenAI-compatible endpoints. Only "ollama" has been run in this project; the Gemini, Vertex AI
# and Azure OpenAI presets follow each vendor's published OpenAI-compatible endpoint but have not been called from here.
PROVIDERS = {
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "llama3.1", "key_env": None},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.5-flash", "key_env": "GEMINI_API_KEY"},
    # Vertex AI: key is an OAuth access token (gcloud auth print-access-token); model like "google/gemini-2.5-flash".
    "vertex": {"base_url": "https://{region}-aiplatform.googleapis.com/v1/projects/{project}/locations/{region}/endpoints/openapi",
               "model": "google/gemini-2.5-flash", "key_env": "ATLAS_LLM_API_KEY"},
    # Azure OpenAI v1 API: model is your deployment name; the key goes in an "api-key" header.
    "azure": {"base_url": "https://{azure_resource}.openai.azure.com/openai/v1", "model": "gpt-4o-mini", "key_env": "AZURE_OPENAI_API_KEY",
              "auth_header": "api-key"},
}


def provider_settings(name: str | None = None) -> dict:
    name = name or os.environ.get("ATLAS_LLM_PROVIDER", "ollama")
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider {name!r}; choose from {sorted(PROVIDERS)}")
    p = dict(PROVIDERS[name])
    p["base_url"] = p["base_url"].format(region=os.environ.get("ATLAS_GCP_REGION", "us-central1"), project=os.environ.get("ATLAS_GCP_PROJECT", "PROJECT"),
                                         azure_resource=os.environ.get("ATLAS_AZURE_OPENAI_RESOURCE", "RESOURCE"))
    p.setdefault("auth_header", "Authorization")
    p["api_key"] = os.environ.get(p.pop("key_env") or "", "")
    return p | {"provider": name}


class OpenAICompatClient:
    def __init__(self, base_url: str | None = None, model: str | None = None, api_key: str | None = None, timeout_s: int = 120) -> None:
        preset = provider_settings()
        self.provider = preset["provider"]
        self.base_url = (base_url or os.environ.get("ATLAS_LLM_BASE_URL") or preset["base_url"]).rstrip("/")
        self.model = model or os.environ.get("ATLAS_LLM_MODEL") or preset["model"]
        self.api_key = api_key or os.environ.get("ATLAS_LLM_API_KEY") or preset["api_key"]
        self.auth_header = preset["auth_header"]
        self.timeout_s = timeout_s
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0, "model_reported": None}

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        body = json.dumps({"model": self.model, "messages": messages, "tools": tools, "temperature": 0}).encode()
        auth = {self.auth_header: self.api_key if self.auth_header == "api-key" else f"Bearer {self.api_key}"} if self.api_key else {}
        headers = {"Content-Type": "application/json"} | auth
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310 - URL is operator-configured
            data = json.loads(resp.read())
        u = data.get("usage") or {}
        self.usage["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
        self.usage["completion_tokens"] += int(u.get("completion_tokens") or 0)
        self.usage["calls"] += 1
        self.usage["model_reported"] = data.get("model") or self.usage["model_reported"]
        return data["choices"][0]["message"]


class LLMAgent:
    """Callable ``(question, session) -> {"answer", "trace"}`` so it can be scored by :mod:`atlas.agent.evals`."""

    def __init__(self, client: ChatClient, max_steps: int = 8, name: str | None = None) -> None:
        self.client, self.max_steps = client, max_steps
        self.name = name or f"llm:{getattr(client, 'model', 'custom')}"

    def __call__(self, question: str, session: ToolSession) -> dict:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
        trace: list[dict] = []
        for _ in range(self.max_steps):
            msg = self.client.complete(messages, session.openai_tools())
            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                return {"answer": msg.get("content") or "", "trace": trace}
            for c in calls:
                name = c["function"]["name"]
                try:
                    raw = c["function"].get("arguments") or "{}"
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    result: dict | str = session.call(name, args)
                    trace.append({"tool": name, "args": args, "result": result})
                except (ToolError, json.JSONDecodeError) as exc:
                    result = f"error: {exc}"
                    trace.append({"tool": name, "args": c["function"].get("arguments"), "error": str(exc)})
                messages.append({"role": "tool", "tool_call_id": c.get("id", name), "content": json.dumps(result)})
        return {"answer": "Step limit reached before an answer was produced.", "trace": trace}
