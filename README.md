# TrendNotify

**TrendNotify is a general-purpose autonomous AI platform that can research, plan, build, test, deploy, operate and improve software and products through specialized agents and controlled tools.**

The platform separates the reusable **Core Platform** engine from specific **Products** and multi-tenant **Workspaces**.

---

## Architectural Hierarchy

```
                       TrendNotify
          General-Purpose Autonomous AI Platform
                        │
         ┌──────────────┴──────────────┐
         ▼                             ▼
   Core Platform                    Products
         │                             │
   ┌─────┼─────┬─────┬─────┐           ├── Trend Intelligence (Module)
   ▼     ▼     ▼     ▼     ▼           ├── SaaS Builder (Future)
Agents Tools Memory Workflows Policy        └── DevOps Sentinel (Future)
   │     │     │     │     │
   └─────┴─────┼─────┴─────┘
               ▼
         Orchestrator
               │
    Research → Plan → Build
               ↓
    Test → Security → Deploy
               ↓
    Monitor → Measure → Improve
```

---

## Core Platform Foundation

1. **Orchestrator & DAG Planning**:
   - Compiles high-level objectives into directed acyclic task graphs.
   - Delegates tasks to specialist agents with FIFO queues and dependency tracking.
   - Supports declarative workflow compilation (`WorkflowDefinition` $\to$ DAG `Plan`).

2. **Generic Specialist Agents**:
   - **Research Agent**: Scans external information, documents findings, and synthesizes intelligence.
   - **Developer Agent**: Implements features, generates code diffs, and inspects repositories.
   - **QA Agent**: Executes unit/integration test suites, verifies coverage, and identifies regressions.
   - **Security Agent**: Audits capability scopes, reviews dependency boundaries, and checks static safety.

3. **Capability-Based Security & PolicyEngine**:
   - Central default-deny authorization for every tool and agent action.
   - Explicit capabilities (`research.execute`, `llm.route`, `code.modify`, `test.run`, `deploy.execute`, etc.).
   - Role-based constraints, expiration, and high-risk approval workflows.

4. **Multi-Tenant Workspace & Scoped Memory**:
   - Independent isolation for multiple products/projects (`Workspace A` $\to$ `Product A`, `Workspace B` $\to$ `Product B`).
   - Scoped short-term and long-term memory preventing cross-project pollution.
   - Durable SQLite WAL persistence with automatic state recovery on restart.

5. **Runtime & Systemd Daemon**:
   - Autonomous background service (`trendnotify.service`) running on EC2.
   - Concurrent `WorkerDaemon` (agent task execution) and `TrendDeliveryLoop` (data collection).
   - Real-time operational telemetry, circuit breakers, and bounded backoff.

6. **Platform Control Plane**:
   - Secure local CLI administration: `python3 -m orchestrator.control <subcommand>`.
   - Control products (`list-products`, `pause-product`), workspaces (`list-workspaces`), and runtime loops.
   - Tamper-evident configuration versioning and zero secret leakage.

---

## Products Layer

Products are self-contained business applications running atop the TrendNotify core platform:

- **Trend Intelligence (`orchestrator/products/trend_intelligence/`)**:
  - Ingestion from Hacker News, Reddit, and RSS feeds.
  - Deterministic and explainable topic filtering (keyword allowlist, blocklist, score thresholds).
  - Trend lifecycle state tracking (`detected` $\to$ `researching` $\to$ `confirmed` $\to$ `notified`).
  - Notification broker with anti-noise cooldown (Discord, Telegram, Webhook).

---

## Running Tests

Run the complete platform and product test suite:

```sh
python3 -m unittest discover -s tests -v
```


---

## Phase 15: Autonomous Execution & Continuous Improvement

TrendNotify is a **general-purpose autonomous AI platform**. It does not assume trend detection or any single SaaS domain. It can take any product objective and autonomously drive its entire lifecycle:

```
PRODUCT OBJECTIVE -> OBSERVE -> RESEARCH -> ANALYZE -> IDENTIFY OPPORTUNITIES ->
PRIORITIZE -> CHECK CAPABILITY GAPS -> ACQUIRE SKILLS IF NEEDED (PHASE 14.1) ->
PLAN -> EXECUTE (DEVELOPER) -> QA -> SECURITY -> REVIEW -> DEPLOYMENT GATE ->
DEPLOY -> VERIFY -> MEASURE -> LEARN -> UPDATE PRODUCT STATE -> NEXT IMPROVEMENT
```

### 1. ProductObjective
Defines the mission, success criteria, allowed improvement areas, excluded areas, operating constraints, risk limits, resource budgets, and deployment policies.
- Example: `"Maintain documentation quality and correctness"` with constraints and budgets.
- Does NOT grant unlimited authority; strictly bounded by policy.

### 2. AutonomousExecutionManager
Coordinates long-running product objectives across the 18-stage lifecycle:
- Accepts `ProductObjective` and maintains persistent `ExecutionState` in SQLite.
- Triggers observations and untrusted-data sanitized research.
- Scores and deduplicates opportunities (`Prioritizer` with formula-based ranking).
- Detects capability gaps and invokes closed-loop skill acquisition (`AutonomousAcquisitionService`).
- Dispatches tasks to `DeveloperAgent`, `QAAgent`, and `SecurityAgent`.
- Enforces evidence-based review and gated deployment pipelines (`SafeDeploymentPipeline`).
- Executes post-deployment health verification, records product measurements, and generates continuous improvement findings.

### 3. Operating Modes
- `MANUAL`: Autonomous loop requires human approval for each individual task.
- `SUPERVISED`: Autonomous research and planning; automatically pauses before deployment for explicit human sign-off.
- `AUTONOMOUS`: Executes bounded low/medium-risk work end-to-end automatically. High-risk actions remain policy-gated.

### 4. Budgets & Guardrails
- `max_tasks_per_cycle`: Bounds task generation per cycle (default: 3).
- `max_concurrent_tasks`: Concurrency limits with backlog backoff.
- `DuplicateDetector`: Windowed deduplication preventing repetitive redundant work.
- `FailedStrategyRecord`: Prevents repeating known-failed strategies across cycles.

### 5. ProductMeasurement & Continuous Improvement
- Generic `ProductMeasurement` records task success rate, test pass rate, deployment health, and runtime health without assuming a specific product domain. Explicitly records `measurement_unavailable` if data cannot be retrieved.
- `ContinuousImprovementEngine` produces structured `ImprovementFinding` items.
- Repeatedly successful procedures ($\\ge 2$ successes) are promoted to internal, versioned `KnowledgeItem`s with trust level `INTERNAL`.
- Failed approaches are blacklisted into `FailedStrategyRecord`s to prevent cyclic regression.

### 6. Human Control Plane
Authoritative control commands exposed via `ControlPlane`:
- `pause-objective`: Pauses autonomous execution for a product.
- `resume-objective`: Resumes execution from persistent state.
- `get-execution-state`: Inspects current phase, active opportunities, completed work, and metrics.
- `list-measurements`: Inspects historical product performance metrics.
- `list-findings`: Inspects continuous improvement insights and learned procedures.
