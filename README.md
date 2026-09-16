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
