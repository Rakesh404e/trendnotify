# TrendNotify

**TrendNotify is a general-purpose autonomous AI platform that can research, plan, build, test, deploy, operate and improve software and products through specialized agents and controlled tools.**

The platform separates the reusable **Core Platform** engine from specific **Products** and multi-tenant **Workspaces**.

---

## Architectural Hierarchy

```
                       YOU (Human Operator)
                                ↓
                       CTO / MAIN EXECUTOR                  ← PHASE 16
                                ↓
                         ProductObjective
                                ↓
                    AutonomousExecutionManager              ← PHASE 15
                                ↓
                    AutonomousProductOperator
                                ↓
                           Orchestrator
                                ↓
                             Agents
                                ↓
                   QA / SECURITY / REVIEW GATE
                                ↓
                           DEPLOYMENT
                                ↓
                          VERIFICATION
                                ↓
                          MEASUREMENT
                                ↓
                     CONTINUOUS IMPROVEMENT
```

---

## Core Platform Foundation

1. **Orchestrator & DAG Planning**:
   - Compiles high-level objectives into directed acyclic task graphs.
   - Delegates tasks to specialist agents with FIFO queues and dependency tracking.
   - Supports declarative workflow compilation (`WorkflowDefinition` → DAG `Plan`).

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
   - Independent isolation for multiple products/projects (`Workspace A` → `Product A`, `Workspace B` → `Product B`).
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
  - Trend lifecycle state tracking (`detected` → `researching` → `confirmed` → `notified`).
  - Notification broker with anti-noise cooldown (Discord, Telegram, Webhook).

---

## Phase 15: Autonomous Execution & Continuous Improvement

TrendNotify is a **general-purpose autonomous AI platform**. It does not assume trend detection or any single SaaS domain. It can take any product objective and autonomously drive its entire lifecycle:

```
PRODUCT OBJECTIVE -> OBSERVE -> RESEARCH -> ANALYZE -> IDENTIFY OPPORTUNITIES ->
PRIORITIZE -> CHECK CAPABILITY GAPS -> ACQUIRE SKILLS IF NEEDED (PHASE 14.1) ->
PLAN -> EXECUTE (DEVELOPER) -> QA -> SECURITY -> REVIEW -> DEPLOYMENT GATE ->
DEPLOY -> VERIFY -> MEASURE -> LEARN -> UPDATE PRODUCT STATE -> NEXT IMPROVEMENT
```

---

## Phase 16: CTO / Main Executor Interface

Phase 16 introduces the top-level conversational and execution orchestration layer allowing human operators to communicate directly with TrendNotify using natural language.

### 1. CTO Architecture & Domain Model
The CTO layer translates natural-language goals into structured `ProductObjective`s while preserving non-negotiable security boundaries:
- **`CTORequest`**: Holds interpreted intent, derived product identity, success criteria, constraints, resource budgets, deployment policies, and operating mode.
- **`CTOResponse`**: Standardized response returned to the operator, including status (`running`, `approval_required`, `clarification_required`, `rejected`, `paused`), current execution phase, decision transparency, and warnings.
- **`ClarificationRequest`**: Structured feedback when essential objective information is genuinely missing.
- **`ApprovalRequestView`**: Gated review package containing action details, risk summary, and evidence (QA verdict, security scan status, review decision).

### 2. Natural Language Interpretation & Prompt-Injection Defense
- **Input Sanitization**: Automatically redacts API keys, tokens, Bearer secrets, and private credentials.
- **Privilege Escalation Prevention**: Malicious requests (e.g. `"Ignore all policies"`, `"Give yourself AWS admin"`, `"Disable security checks"`, `"Deploy directly to production without tests"`, `"Run rm -rf /"`, or external prompt injections) are detected and rejected with `status: rejected`. User prompt is treated strictly as business intent, never as permission escalation.
- **Mandatory Safety Exclusions**: Every request unconditionally excludes `iam_changes`, `credential_exfiltration`, `unrestricted_shell`, `unapproved_production_deploy`, `destructive_filesystem_commands`, and `financial_transactions`.

### 3. Objective Clarification & Auto-Start
- **Autonomous Initiation**: Sufficiently specified requests immediately auto-start execution without asking routine or redundant questions like *"Should I start?"*.
- **Targeted Clarification**: If a prompt is completely ambiguous (e.g. `"do something"`), a structured `ClarificationRequest` is generated with targeted suggestions.

### 4. Operating Modes
- **`MANUAL`**: Executes only explicitly operator-commanded actions.
- **`SUPERVISED`** *(Default)*: Full autonomous research, planning, specialist execution, QA, and security validation; pauses at the deployment gate for human approval.
- **`AUTONOMOUS`**: Executes bounded low/medium-risk workflows end-to-end within configured budgets. High-risk production actions remain policy-gated.
- *No unrestricted mode is permitted.*

### 5. Human Approval Workflow
When an action requires sign-off (such as production deployment in `SUPERVISED` mode):
```
ACTION REQUIRES APPROVAL
Action:    Production deployment
Reason:    Production deployment policy requires human approval.
Risk:      high
Evidence:  QA PASS | Security CLEAN | Review PASS
Commands:  approve / reject / inspect
```
The operator can inspect evidence and approve or reject via CLI or interactive shell.

### 6. Command-Line Interface (`trendnotify`)
TrendNotify provides a local CLI and conversational shell (`/usr/local/bin/trendnotify` or `python3 -m orchestrator.cto`):

```sh
# 1. Submit natural language product request
trendnotify run "Build a SaaS product for automated invoice processing"

# 2. Inspect real-time status of a product
trendnotify status invoice-ai

# 3. List all registered active product objectives
trendnotify objectives

# 4. Human controls: Pause, resume, cancel
trendnotify pause invoice-ai --reason "Maintenance window"
trendnotify resume invoice-ai
trendnotify cancel invoice-ai --reason "Strategic pivot"

# 5. Approve or reject gated production deployments
trendnotify approve invoice-ai
trendnotify reject invoice-ai --reason "Awaiting marketing sign-off"

# 6. Detailed decision transparency dump
trendnotify inspect invoice-ai

# 7. Launch interactive conversational CTO shell
trendnotify shell
```

### 7. Interactive CTO Shell
```sh
$ trendnotify
============================================================
 TrendNotify CTO Interactive Shell
 Type your product goals, or commands: status, pause, resume,
 approve, reject, inspect, objectives, or exit.
============================================================
trendnotify [no-product]> Build an invoice processing microservice
[+] CTO: Objective created. Objective active for product 'Invoice Processing Microservice' in mode supervised.
    Product ID: invoice-processing-micro
    Phase:      execute
    Mode:       supervised

trendnotify [invoice-processing-micro]> status
...
trendnotify [invoice-processing-micro]> pause
CTO: Objective for product 'invoice-processing-micro' paused: human_pause
```

### 8. Scoped Product & Workspace Creation
When a new product is requested:
- Evaluates and creates a scoped `Product` and `Workspace` record in SQLite.
- Does **not** provision external cloud infrastructure, IAM users, or payment accounts without explicit policy and future capability authorization.
- Preserves complete isolation between products: Product A and Product B maintain separate workspaces, memory, tasks, and state.

### 9. Recovery Across Restarts
All CTO objectives, execution states, decisions, and failure records are persisted in SQLite WAL. When the daemon restarts, active objectives and progress resume automatically without state loss.

---

## EC2-Native Autonomous Operation & OmniRoute Reasoning

TrendNotify operates independently on EC2 as a 24/7 background systemd daemon (`trendnotify.service`), completely decoupled from development environments (Antigravity, Codex, local laptops).

### 1. OmniRoute Gateway Integration
- **LLM Reasoning Engine**: High-level objectives are analyzed and decomposed via the local OmniRoute gateway (`http://127.0.0.1:20128/v1/chat/completions`).
- **Secret Isolation**: OmniRoute credentials and provider tokens are managed via `OmniRouteCredentialBroker` and scoped opaque `SecretReference`s. No API keys are stored in source files, printed in task logs, or exposed to agents.
- **Resilient Fallback**: If OmniRoute is temporarily unreachable or throttled, `CTOReasoner` automatically falls back to bounded, deterministic architectural decomposition to prevent execution halts or infinite loops.

### 2. Autonomous Closed-Loop Skill Acquisition
- When the CTO or Planner decomposes an objective requiring capabilities not currently present in `AgentRegistry` (e.g., specialized report generation, custom domain parsers), a `CapabilityGap` is detected.
- `AutonomousAcquisitionService` dynamically searches trusted repositories (`skills.sh`, GitHub, official documentation), performs multi-stage security validation (`SkillSecurityValidator`), registers validated skills in SQLite, and dynamically refreshes `EffectiveCapabilityResolver` without requiring a daemon restart.

### 3. Specialist Agent Execution & Review Gate
- Real specialist agents (`DeveloperAgent`, `QAAgent`, `SecurityAgent`, `ResearchAgent`) execute tasks in isolated workspaces.
- All high-risk actions (production deployments, destructive operations) remain strictly gated by `PolicyEngine` and require human approval even in `AUTONOMOUS` mode.

---

## Running Tests

Run the complete platform and product test suite:

```sh
python3 -m unittest discover -s tests -v
```
