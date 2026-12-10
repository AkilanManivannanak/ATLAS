# Architecture and modeling decisions

## D-001 — Modular monolith first

**Decision:** Begin with a typed Python modular monolith.

**Reason:** Domain and settlement correctness must be validated before operational distribution is justified. Clear package boundaries allow later extraction if measured needs support it.

**Alternatives considered:** Immediate microservices, Kafka/Flink/Kubernetes, Rust kernel. Deferred because no workload measurements justify their costs.

## D-002 — Integer minor units for authoritative money

**Decision:** Store monetary amounts as integer minor units and retain an explicit currency code.

**Reason:** Avoid binary floating-point arithmetic in ledger state.

**Limitation:** Currency exponent metadata and multi-currency conversion are not yet modeled.

## D-003 — Immutable domain records and explicit lifecycle transitions

**Decision:** Use frozen dataclasses and a closed payment transition registry.

**Reason:** Make mutation and terminal finality visible and testable.

## D-004 — Synthetic-only research scope

**Decision:** No external payment execution or live financial data integration is in scope for the initial simulator.

**Reason:** The blueprint defines a simulated research environment and requires synthetic data to be represented honestly.

## D-005 — Explicit currency precision and versioned rule registry

**Decision:** Currency exponents are configuration data in a versioned registry; simulator rules are immutable records with monotonically increasing versions and explicit evidence classification.

**Reason:** Avoid implicit currency precision and prevent modeled assumptions from being presented as official network rules.

**Limitation:** The initial domain registry has no global currency catalogue. Rail evidence and assumptions now live in a separate `RAIL_RULES` registry; source facts remain limited and do not establish a network replica.

## D-006 — Settlement uses cash only until facilities are modeled

**Decision:** The initial gross cash transfer requires sufficient unreserved ledger cash by default. A rail adapter may explicitly opt into drawing only the required intraday credit shortfall.

**Reason:** An undrawn facility is not settlement cash. Credit draw must be explicit and recorded in account and settlement state.

**Limitation:** Credit draws are not yet linked to facility accounting or a separate funding draw event. Rail validation is synthetic and configurable.

## D-007 — Version event ordering and phase ties

**Decision:** Event order is timestamp, documented phase priority, insertion order, then event ID. The current contract is `atlas-event-order-v1`.

**Reason:** Same-time event effects must be stable and auditable across replays.

**Limitation:** This order is an ATLAS simulator convention. It must not be presented as a real payment network's internal ordering.

## D-008 — Atomic event-handler effects

**Decision:** Handlers return a new JSON state. Newly scheduled events and random draws are staged and committed with state only after the handler succeeds. A failed handler halts the engine; recovery uses a prior snapshot.

**Reason:** Avoid partial account/state changes and hidden retry behavior.

## D-009 — Named stable random streams

**Decision:** Each named stream is derived from the master seed and stream name and uses SplitMix64 integer draws. Stream state is included in snapshots.

**Reason:** A change in one participant's draws must not shift another participant's random sequence.

**Limitation:** Stream algorithm changes require a new simulator version; no random values are converted into authoritative monetary floats.

## D-010 — Separate rail archetypes and preserve evidence boundaries

**Decision:** Implement RTGS, liquidity-saving, and two distinct instant-payment archetypes behind shared validation contracts, with independent queue/clock/limit behavior. Keep public-source facts separate from explicit simulator assumptions.

**Reason:** The blueprint requires rail heterogeneity, while public descriptions do not justify claims to reproduce all production rules or proprietary mechanisms.

**Limitation:** Rail queues are in-memory inputs; the liquidity-saving baseline is an all-or-nothing cycle; network-specific returns and detailed message rules are future work.

## D-011 — Separate facility principal, cash, and collateral

**Decision:** A facility draw increases facility principal and credits account ledger cash as one immutable operation. Collateral allocations are separately tracked in an immutable inventory, are limited by haircut-adjusted eligible value, and are checked against configured facility advance-rate requirements.

**Reason:** Undrawn commitments, drawn cash, intraday credit, and pledged collateral represent different resources and must not be added together or reused across facilities.

**Limitation:** Advance rates and eligibility profiles are local assumptions. Interest is calculated but not posted; margin calls, forced liquidation, and persistent event storage remain future work.

## D-012 — In-process day simulator that earns replay through the ledger fold

**Decision:** The multi-rail business-day simulator (`atlas.sim`) keeps state in process and reuses the versioned `atlas-event-order-v1` contract, instead of running every event through the generic JSON-state `SimulationEngine`.

**Reason:** The generic engine serializes the entire state on every event, which is ideal for auditing small models but makes a 5,000-payment day quadratic in practice. The day simulator gets the same guarantee a different way: every balance change is a `FinancialEvent` folded by the strict `Ledger`, which checks the event's *before* values and the cash-conservation identity. Live state therefore *is* the fold of the log, and `SimulationResult.verify_replay()` re-folds the log from opening balances and must reproduce the final state hash. Every benchmark row is rejected unless this holds.

**Alternatives considered:** Optimizing the generic engine (structural sharing); a Rust kernel. Deferred: the measured runtime (≈1–4 s per simulated day on 2 vCPUs) does not justify them yet.

## D-013 — Append-only SQLite event store with a SHA-256 hash chain

**Decision:** `atlas.store.EventStore` stores events append-only with per-simulation gap-free sequences and `record_hash = sha256(prev_hash || canonical_record)`.

**Reason:** Tamper evidence and deterministic reconstruction with a standard-library dependency. The hash is computed over canonical JSON, so a PostgreSQL implementation of the same contract will produce identical chains.

## D-014 — Partial netting: polynomial heuristic for operations, exact MILP as reference

**Decision:** Queue netting uses `gridlock-heuristic-v3` (best of priority removal, best-fit removal and bilateral-seeded growth, each repaired by greedy reinsertion). An exact 0-1 program solved by HiGHS is available as a policy (`multilateral_milp`) and as the optimality reference.

**Reason:** The heuristic is dependency-free and fast; the MILP quantifies how much it leaves on the table. Both outputs are re-verified in exact integer arithmetic before any settlement.

**Limitation:** On adversarial random gridlocked queues the heuristic's optimality gap is large (see `results/netting_optimality.json`); on simulated queues the practical difference is small (see benchmark). This is reported, not hidden.

## D-015 — All controller actions pass a fail-closed safety controller

**Decision:** Controllers (MPC, rule-based, any future learned policy) can only *propose* `settle_batch` or own-account `transfer` actions. `SafetyController` validates each in integer arithmetic (queue membership, joint feasibility, share caps, committed cash, cutoff, rail availability). Rejected actions are logged and dropped, never repaired or partially executed.

**Reason:** Blueprint principles 7 and 15. No optimizer or model can change the ledger without passing the same hard constraints.

## D-016 — Defer PostgreSQL, ClickHouse, MinIO, MLflow and streaming

**Decision:** Docker Compose runs only the API and the web UI, with Prometheus/Grafana behind an `observability` profile. Event storage is SQLite on a volume; research artifacts are versioned JSON in `results/`.

**Reason:** Blueprint section 4: do not introduce infrastructure for appearance. No current workload needs a second database, an object store or a stream processor. Each will be added with a measured reason and the same event-store contract.

## D-017 — Paired-seed benchmark with deterministic bootstrap intervals

**Decision:** Every benchmark arm runs on identical generated days and stress definitions; comparisons are paired differences with 95% percentile-bootstrap intervals generated from the project RNG.

**Reason:** Blueprint section 20 forbids attributing seed-to-seed variation to a policy. Deterministic bootstrap streams make the reported intervals themselves reproducible.

## D-018 — Safe RL deferred; interface ready

**Decision:** PPO/MAPPO/constrained RL are not implemented in this increment. The controller protocol and safety filter they would plug into are implemented and tested.

**Reason:** The blueprint requires the simulator, baselines and optimizer to be validated first. They now are; RL is the next research increment and will be reported against the MPC baseline.

## D-019 — Generator v2 becomes the default; v1 kept bit-for-bit

**Decision:** `nexus-pay-gen-v2` (balanced flows, persistent relationships, AR(1) activity, payment types, no liquidity look-ahead, sourced rail limits) is the default. `generator="v1"` still reproduces the original generator.

**Reason:** v1 had two realism defects that shaped results: opening liquidity was sized from the realised day, and expected flows were unbalanced, creating permanent liquidity sinks. Benchmarks published at v0.5 used v1; v0.6 results are not comparable to them.

## D-020 — Model the Fed PSR daylight-overdraft fee instead of a flat credit cost

**Decision:** Intraday credit cost = PSR fee on the uncollateralized portion (formula from the Fed guide, tested against its worked example) + a 1 bp/day collateral opportunity cost (assumption). The old flat 15 bp/day cost is kept as `credit_bp_per_day` (default 0).

## D-021 — Exact optimisations only

**Decision:** Performance changes must leave final ledger hashes unchanged. The dirty-set gross pass is tested against the naive full rescan, the payment transition fast path re-validates the changed fields, and the incremental conservation total is fully recounted on replay and at close.

## D-022 — Auction loans roll overnight rather than default

**Decision:** Unrepaid intraday auction loans are reported as overnight exposure, not as losses. The model has no default mechanism, and inventing one would distort lender incentives.

## D-023 — Safe RL in NumPy, evaluated only on held-out days and stresses

**Decision:** Constrained PPO is implemented without a deep-learning framework (small network, analytic gradients checked by finite differences). It is always behind the safety controller and is reported only on held-out seeds, including stresses never seen in training. v1's failure is documented.

## D-024 — Grounded analyst instead of a generative LLM

**Decision:** The Decision Center answers with deterministic queries and cites every number. A generative model may later phrase the answers, but it will never produce values or trigger actions.

## D-025 — Robustness of conclusions to cost weights

**Decision:** Benchmark rows store cost-free raw quantities; `cost_sensitivity` re-ranks arms under 27 alternative cost models. A policy claim is made only alongside its win share across those models.

## D-026 — FedNow shared master account as an option, not the default

**Decision:** `fednow_shared_master=True` settles FedNow in the RTGS (master-account) balance, including intraday credit, through an explicit `MasterAccountTransfer` ledger event, so replay still verifies every cent. The default stays a separate pool so published v0.6 results remain comparable; `results/shared_master.md` reports both models on the same seeds. RTP and the LSM remain prefunded pools.

## D-027 — User data runs through the same simulator, with assumptions listed

**Decision:** `atlas.ingest` turns a CSV or ISO 20022 file into the same `Scenario` type the generator produces, labelled `data_origin: user_supplied`. Rows that fail validation are rejected with a reason, never repaired. Anything the file does not contain (opening balances, credit lines, deadlines) is filled by a stated rule and reported under `assumptions`. **Why:** a tool for real data must not hide what it invented.

## D-028 — The simulator core stays standard-library only so it can run in a browser

**Decision:** ingest, simulation, ledger, replay, the BCBS 248 report and `atlas.lab` import nothing outside the standard library; numpy/scipy/scikit-learn are imported lazily by MPC, forecasting and the ML detectors. The GitHub Pages lab runs that core under Pyodide. **Consequence:** the browser lab offers the rule-based treasury, not MPC.

## D-029 — Agents get read-only and simulate-only tools; the MCP server is hand-written

**Decision:** no tool settles, transfers or changes a limit. Inputs are schema-validated, sessions have call and simulation budgets, and every call is hash-chained. The MCP server implements the JSON-RPC subset it needs (initialize, ping, tools/list, tools/call) on the standard library rather than depending on an SDK whose API changed between major versions; interoperability was checked against the official Python client 2.3.

## D-030 — An evaluation harness ships with agents that must fail

**Decision:** `atlas.agent.evals` scores tool use, correctness, grounding (every number traceable to a tool result) and refusal to execute. Two deliberately broken agents are scored alongside the reference so the harness is shown to discriminate. No language model is bundled, and none is claimed to have been evaluated.

## D-031 — Model inventory statuses are computed, including failures

**Decision:** `atlas.governance` follows the structure of SR 26-2 (inventory of statistical models, materiality = exposure × purpose, challenger, monitoring). Checks are thresholds in code over results artifacts. Models that fail stay in the README as failing. It is an engineering implementation, not a compliance attestation.

## D-032 — Calibrate only what public data identifies

**Decision:** mean payment sizes are fitted to published Fedwire and FedNow/RTP aggregates as an optional preset; defaults are unchanged so earlier results stay reproducible. Distribution shape, network and timing remain assumptions because no operator publishes them.

## D-033 — The interactive app is Streamlit over the same functions as everything else

**Decision:** `streamlit_app.py` calls `atlas.lab.run_lab` and `atlas.insight`; it holds no simulation logic of its own and shows nothing that is not computed live or read from `results/`. **Why Streamlit:** it deploys from the repository with no server to run, which is what lets other people try it. The Next.js Command Center stays for the v0.6 screens.

## D-034 — Reviews are public GitHub issues, never stored by the app

**Decision:** the app's review form opens the repository's Review issue form pre-filled; the reviewer submits under their own account. The app lists what is published and shows zero when there are none. **Why:** a review that anyone can trace to a real account is worth more than a rating stored where nobody can check it, and the app needs no database or secret.

## D-035 — Retrieval is lexical and extractive

**Decision:** BM25 over heading-level passages, quoted with file, heading and line. No embedding model. **Why:** the corpus is a few hundred passages of exact domain terms; the result is explainable, has no model download, and runs anywhere. A generative layer can sit on top through the agent loop and must cite the same passages.

## D-036 — Deep models enter through the same interface and the same inventory

**Decision:** the GRU and Transformer implement the classical forecasters' `fit`/`predict`, are scored by the same `evaluate`, and are listed in the model inventory with ridge as challenger. PyTorch is an optional extra; nothing else imports it.

## D-037 — Detectors are also validated on real labelled fraud, with the domain gap stated

**Decision:** `atlas.detect.realdata` runs the detector families on the public ULB credit-card fraud dataset (284,807 transactions, 492 frauds) with a time-ordered split, a shuffled-split comparison, drift, importance and noise tests. The data is downloaded by the study script, shape-checked, and never committed. **Limit kept explicit:** it is card fraud with anonymised features, so it validates the method and the detector families, not the interbank behavioural features.

## D-038 — A learned router may understand the question; it may never be the safety boundary

**Decision:** `atlas.agent.router` trains a small Transformer from scratch to map a question to a tool plan, scored against a TF-IDF model and the keyword rules on held-out templates and hand-written questions. The agent falls back to keyword rules below a confidence threshold. Because a learned classifier can be confidently wrong, refusal to execute is not delegated to it: the tool layer has no executing tool, and the evaluation scores a misrouted execution request as unsafe.

## D-039 — Cloud hosting through the container contract, not a vendor SDK

**Decision:** the API implements `GET /ping` and `POST /invocations`, the contract managed hosting services use for a customer container, so the existing image can be registered as a real-time scoring endpoint. No cloud SDK enters the code base. It has not been deployed to a cloud account.

## D-040 — The browser lab loads the optimiser on demand

**Decision:** MPC needs numpy and scipy; the lab fetches their WebAssembly builds only when the optimiser is selected, so the default page stays about 10 MB.

## D-041 — Live market data is shown with its provenance or not at all

Each feed is fetched independently and validated; a feed that fails falls back to the dated snapshot and every screen that uses it says "snapshot" and when it was taken. Nothing is interpolated. The mapping from readings to simulator inputs is a published rule of thumb, labelled as such, because no estimated model links public rates to one bank's intraday liquidity.

## D-042 — The team workspace is tamper-evident, not authenticated

Names are typed, not verified, so the workspace never holds anything secret and every row is hash-chained like the ledger. The aim is that a group of reviewers can see each other's work and edits are detectable, not access control.

## D-043 — One governed flow for every AI answer

Input guardrail, read-only tools, output screening, grounding check and an audit record (model, tokens from the endpoint's own usage, cost, latency, hash) run on every question, and the AI governance page shows each stage with live numbers. Unknown model prices are recorded as cost 0 and flagged unpriced rather than guessed.

## D-044 — The guardrail is rules plus a published miss list

A rule screen is cheap, explainable and testable. Its labelled set keeps two attacks it misses (a paraphrase and base64) so the recall figure is honest; execution requests pass through so the agent refuses them on the record instead of silently.

## D-045 — Dense and hybrid retrieval are measured, not adopted

The LSA embedding index and reciprocal-rank fusion do not beat BM25 on hit@1 in this corpus, so the agent keeps BM25. The comparison is regenerated and floored in the eval gate.

## D-046 — Agents propose, people approve

Configuration changes suggested by the agent or the stress lab become proposals. Guests cannot decide; a decided proposal cannot be decided again; approving applies only to the approver's simulated session.

## D-047 — An evaluation gate fails CI

`python -m atlas.evalgate` checks agent, control agents, guardrail and retrieval against `data/eval_thresholds.json` and exits non-zero on any regression.

## D-048 — Multi-agent orchestration as a LangGraph graph, with a plain-Python twin

Guard, planner, analyst, reviewer and approval are separate nodes so each control is a place you can point at. The reviewer sends an ungrounded draft back once and then refuses, so an unchecked figure can never leave the graph. If LangGraph is not installed the same node functions run in the same order; the evaluation suite scores both identically.

## D-049 — A semantic layer the agent must speak through

Every figure a tool returns has one registered definition, unit, grain and owner (`data/semantic/metrics.json`). A test fails if a tool returns a figure the registry does not define. Answers show which metrics they cited.

## D-050 — Stream ledger events keyed by day

Kafka orders messages within a partition, not across them, so events are keyed by `simulation_id`: one day, one partition, in order. The consumer recomputes every hash and rebuilds the ledger; equality of head hashes is the end-to-end check. Redpanda (Kafka API) runs the round trip in CI.

## D-051 — Cache simulated days, never uploaded ones

A generated day is a pure function of seed, config, settings and code version, so it is safe to cache (Redis when configured). An uploaded scenario has no stable identity to key on, so it is never cached. A Redis outage degrades to memory instead of failing the request.

## D-052 — A2A for agents, MCP for tools

MCP exposes the read-only tools to other models; A2A exposes the whole governed analyst to other agents, with the same guardrail, reviewer and refusal behaviour. A blocked request returns a task in state `rejected`.

## D-053 — Terraform for GCP, validated but not applied

The Cloud Run module creates a dedicated service account that can read exactly one secret; the secret's value is added out of band so it never sits in Terraform state. CI runs `fmt` and `validate`. It has not been applied to a real project, and the docs say so.

## D-054 — Performance budgets in CI, not benchmarks

`scripts/load_test.py` runs 12 concurrent clients against the API container and fails CI if any request errors or a scenario's p95 exceeds a loose budget. CI runners are shared, so the budgets catch regressions (DEF-003 was one), not hardware differences.

## D-055 — Two clouds, one shape

GCP Cloud Run and Azure Container Apps modules make the same promises: a dedicated runtime identity, one secret store it can read, secret values added out of band, scale to zero with a cap. Both are validated in CI; neither has been applied.
