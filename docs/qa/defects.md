# Defect log

Defects found by the project's own tests, with how they were found, fixed and guarded against.

| ID | Found by | Symptom | Root cause | Fix | Regression guard | Status |
|---|---|---|---|---|---|---|
| DEF-001 | `consistency_eval` (96 wordings × 2 asks) | "Most exposed bank under combined stress?" answered "outside what these tools cover"; the other seven wordings of the same question were answered | The keyword planner's in-scope vocabulary lacked "exposed", so a question with no other known word was routed out of scope | Added "exposed" to the in-scope vocabulary (`route_by_keywords`) | Consistency floor 0.95 in `data/eval_thresholds.json`; gate fails CI below it | Closed, 2026-12-10 |
| DEF-002 | Code review of the governance page | Run-cache tags on the Platform tab raised `TypeError` when the cache had no traffic | Two adjacent f-strings with a parenthesised expression between them were parsed as a call | Joined with `+` | `tests/test_app_pages.py` renders every page | Closed, 2026-12-10 |
| DEF-003 | Load test (`scripts/load_test.py`) | A2A refusals took p50 598 ms, p95 858 ms, though a refusal runs no tool | Every agent session generated a full synthetic business day up front, even when no tool would read it | Scenario generated lazily on first use (`ToolSession.scenario`) | Load-test p95 budget of 500 ms for refusals, run in CI; now p50 35 ms, p95 40 ms | Closed, 2026-12-10 |
