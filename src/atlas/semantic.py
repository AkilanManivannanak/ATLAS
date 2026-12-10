"""Semantic layer: one definition, unit, grain and owner for every metric an agent may state.

Tools return metric keys; :func:`metrics_in` finds which registered metrics a tool trace produced, and
:func:`coverage` checks that the tools and the registry agree, so a new tool field cannot reach an answer
without a definition (tested in ``tests/test_jd_capabilities.py``).
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

# Source checkout: <repo>/data/...; installed package (API image): $ATLAS_ROOT/data/...
_ROOT = Path(os.environ.get("ATLAS_ROOT") or Path(__file__).resolve().parents[2])
PATH = _ROOT / "data" / "semantic" / "metrics.json"


@lru_cache(maxsize=1)
def registry() -> dict:
    return json.loads(PATH.read_text())


def metric(key: str) -> dict | None:
    m = registry()["metrics"].get(key)
    return None if m is None else {"id": key, **m}


def _keys(obj, out: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _keys(v, out)


def metrics_in(trace: list[dict]) -> list[dict]:
    """Registered metrics present in the results of a tool trace, in registry order."""
    seen: set[str] = set()
    for step in trace:
        _keys(step.get("result"), seen)
    return [metric(k) for k in registry()["metrics"] if k in seen]


def coverage(fields: set[str]) -> dict:
    reg = set(registry()["metrics"])
    return {"undefined": sorted(fields - reg), "unused": sorted(reg - fields)}


def metrics_cited(answer: str, trace: list[dict]) -> list[dict]:
    """Registered metrics whose value, as a tool returned it, appears in the answer text."""
    values: dict[str, set[str]] = {}

    def walk(obj) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in registry()["metrics"] and isinstance(v, int | float) and not isinstance(v, bool):
                    values.setdefault(k, set()).add(f"{v}")
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    for step in trace:
        walk(step.get("result"))
    import re
    text = re.sub(r"\b(run|bank)-[0-9a-f]+", "", answer.replace(",", ""))   # ids are not figures
    hit = lambda v: re.search(rf"(?<![\d.]){re.escape(v)}(?![\d])", text) is not None
    return [metric(k) for k in registry()["metrics"] if any(hit(v) for v in values.get(k, ()))]
