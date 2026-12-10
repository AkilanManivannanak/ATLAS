"""Data-readiness profiling for payment files and live market feeds.

Each check returns pass / warn / fail with the evidence, so an agent or analyst can see why data is or is not fit to
use. Nothing is repaired here: the profiler reports, people decide. Standard library only.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from statistics import median

REQUIRED = ("payment_id", "sender", "receiver", "amount_minor", "arrival")


def _check(name: str, status: str, value, rule: str) -> dict:
    return {"check": name, "status": status, "value": value, "rule": rule}


def profile_payments(rows: list[dict]) -> dict:
    """rows: payments as the simulator or loader holds them (amount in minor units, ISO timestamps)."""
    n = len(rows)
    checks: list[dict] = []
    if n == 0:
        return {"rows": 0, "score": 0, "checks": [_check("rows present", "fail", 0, "at least one payment")], "columns": {}}
    cols = sorted({k for r in rows for k in r})
    columns = {}
    for c in cols:
        vals = [r.get(c) for r in rows]
        missing = sum(1 for v in vals if v in (None, ""))
        columns[c] = {"missing_pct": round(100 * missing / n, 2), "distinct": len({str(v) for v in vals})}
    for c in REQUIRED:
        miss = columns.get(c, {"missing_pct": 100.0})["missing_pct"]
        checks.append(_check(f"{c} complete", "pass" if miss == 0 else "warn" if miss < 1 else "fail", f"{miss}% missing", "0% missing"))
    ids = Counter(r.get("payment_id") for r in rows)
    dup = sum(c - 1 for c in ids.values() if c > 1)
    checks.append(_check("payment_id unique", "pass" if dup == 0 else "fail", f"{dup} duplicates", "no duplicates"))
    amounts = [r.get("amount_minor") for r in rows if isinstance(r.get("amount_minor"), (int, float))]
    nonpos = sum(1 for a in amounts if a <= 0)
    checks.append(_check("amounts positive", "pass" if nonpos == 0 else "fail", f"{nonpos} non-positive", "all > 0"))
    if amounts:
        med = median(amounts)
        extreme = sum(1 for a in amounts if med and a > 1000 * med)
        checks.append(_check("no extreme outliers", "pass" if extreme == 0 else "warn", f"{extreme} above 1000x median",
                             "none above 1000x the median amount"))
    selfpay = sum(1 for r in rows if r.get("sender") and r.get("sender") == r.get("receiver"))
    checks.append(_check("no self-payments", "pass" if selfpay == 0 else "warn", f"{selfpay} rows", "sender differs from receiver"))
    times = []
    for r in rows:
        try:
            times.append(datetime.fromisoformat(str(r.get("arrival"))))
        except ValueError:
            pass
    unparsable = n - len(times)
    checks.append(_check("timestamps parse", "pass" if unparsable == 0 else "fail", f"{unparsable} unparsable", "ISO 8601"))
    if times:
        days = {t.date() for t in times}
        checks.append(_check("single business day", "pass" if len(days) == 1 else "warn", f"{len(days)} distinct dates",
                             "one settlement day per file"))
    rails = Counter(r.get("rail") for r in rows)
    banks = {r.get("sender") for r in rows} | {r.get("receiver") for r in rows}
    weight = {"pass": 1.0, "warn": 0.5, "fail": 0.0}
    score = round(100 * sum(weight[c["status"]] for c in checks) / len(checks))
    return {"rows": n, "banks": len(banks - {None}), "rails": dict(rails), "score": score, "checks": checks, "columns": columns,
            "verdict": "ready" if score >= 90 and not any(c["status"] == "fail" for c in checks) else "usable with care" if score >= 70 else "not ready"}


def profile_feeds(md, today: date | None = None) -> dict:
    """Live market feeds: freshness, gaps between business days, and value ranges."""
    from atlas.live.markets import SERIES, freshness
    checks = []
    for f in freshness(md, today):
        checks.append(_check(f"{f['series']} fresh", "pass" if f["fresh"] and f["origin"] == "live" else "warn" if f["fresh"] else "fail",
                             f"{f['origin']}, {f['age_business_days']} business day(s) old", f"<= {f['target_lag_days']} business day(s), live"))
    for k in SERIES:
        rows = md.series.get(k) or []
        ds = [date.fromisoformat(r["date"]) for r in rows]
        gaps = sum(1 for a, b in zip(ds, ds[1:]) if (b - a).days > 4)
        checks.append(_check(f"{SERIES[k]['name']} continuous", "pass" if gaps == 0 else "warn", f"{gaps} gaps over 4 days", "no gaps beyond a long weekend"))
    weight = {"pass": 1.0, "warn": 0.5, "fail": 0.0}
    score = round(100 * sum(weight[c["status"]] for c in checks) / len(checks))
    return {"score": score, "checks": checks}
