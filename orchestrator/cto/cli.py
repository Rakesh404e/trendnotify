"""Command-Line Interface and Interactive Shell for the CTO Main Executor."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

from orchestrator.core.agent import AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import CapabilityRule, PolicyEngine
from orchestrator.cto.executor import CTOExecutor
from orchestrator.cto.interpreter import CTOInterpreter
from orchestrator.cto.models import AutonomousMode, CTOResponse
from orchestrator.delivery.deployer import LocalGitDeploymentExecutor, SafeDeploymentPipeline
from orchestrator.delivery.models import DeploymentConfig, Environment
from orchestrator.deployment.cloudflare import CloudflarePreviewDeployer
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteDatabase,
    SQLiteDeploymentRepository,
    SQLiteExecutionHistoryRepository,
    SQLitePlanRepository,
    SQLiteScopedMemoryRepository,
    SQLiteTaskRepository,
)
from orchestrator.agents.registry import AgentRegistry
from orchestrator.agents.research import create_research_agent
from orchestrator.agents.resolver import EffectiveCapabilityResolver
from orchestrator.agents.specialists import register_engineering_agents, register_foundation_specialists
from orchestrator.cto.reasoner import CTOReasoner
from orchestrator.products.sqlite import SQLiteProductRepository
from orchestrator.security.capabilities import Capability
from orchestrator.security.credentials import InMemoryCredentialBroker
from orchestrator.skills.discovery_service import AutonomousAcquisitionService
from orchestrator.skills.models import ResourceBudget
from orchestrator.skills.sqlite import (
    SQLiteAcquisitionRepository,
    SQLiteKnowledgeRepository,
    SQLiteMCPRepository,
    SQLiteSkillRepository,
)
from orchestrator.tools.git_tools import register_git_tools
from orchestrator.tools.llm_router import create_llm_router_tool
from orchestrator.tools.tool_registry import ToolRegistry


def build_default_cto_executor(
    db_path: str | None = None,
    repo_dir: str | None = None,
) -> CTOExecutor:
    """Instantiates a fully wired CTOExecutor connected to SQLite storage and policies."""
    resolved_db = db_path or os.environ.get("TRENDNOTIFY_DB", "data/trendnotify.db")
    resolved_repo = repo_dir or os.environ.get("TRENDNOTIFY_REPO", os.getcwd())

    db = SQLiteDatabase(resolved_db)
    product_repo = SQLiteProductRepository(db)
    task_repo = SQLiteTaskRepository(db)
    plan_repo = SQLitePlanRepository(db)
    history_repo = SQLiteExecutionHistoryRepository(db)
    memory_repo = SQLiteScopedMemoryRepository(db)
    skill_repo = SQLiteSkillRepository(db)
    mcp_repo = SQLiteMCPRepository(db)
    knowledge_repo = SQLiteKnowledgeRepository(db)
    acquisition_repo = SQLiteAcquisitionRepository(db)
    audit_logger = SQLiteAuditLogger(db)
    execution_repo = SQLiteExecutionStateRepository(db)
    deployment_repo = SQLiteDeploymentRepository(db)
    credential_broker = InMemoryCredentialBroker()

    rules = [
        CapabilityRule(capability="operator.trigger", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
        CapabilityRule(capability="operator.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "auditor"})),
        CapabilityRule(capability="product.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer"})),
        CapabilityRule(capability="product.configure", allowed_roles=frozenset({"admin", "operator"})),
        CapabilityRule(capability="product.manage", allowed_roles=frozenset({"admin", "operator"})),
        CapabilityRule(capability="deployment.execute", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
        CapabilityRule(capability="llm.route", allowed_roles=frozenset({"admin", "operator", "research", "developer", "security", "orchestrator", "qa"})),
        CapabilityRule(capability="github.commit", allowed_roles=frozenset({"developer", "admin", "orchestrator"})),
        CapabilityRule(capability="github.create_branch", allowed_roles=frozenset({"developer", "admin", "orchestrator"})),
        CapabilityRule(capability="github.read", allowed_roles=frozenset({"developer", "qa", "orchestrator", "security", "admin"})),
        CapabilityRule(capability="code.write", allowed_roles=frozenset({"developer", "orchestrator"})),
        CapabilityRule(capability="test.run", allowed_roles=frozenset({"qa", "orchestrator"})),
        CapabilityRule(capability="security.scan", allowed_roles=frozenset({"security", "orchestrator"})),
        CapabilityRule(capability="skill.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer", "research", "security", "qa"})),
        CapabilityRule(capability="skill.discover", allowed_roles=frozenset({"admin", "operator", "orchestrator", "research", "developer"})),
        CapabilityRule(capability="skill.register", allowed_roles=frozenset({"admin", "operator", "orchestrator", "research"})),
        CapabilityRule(capability="knowledge.read", allowed_roles=frozenset({"admin", "operator", "orchestrator", "developer", "research", "security", "qa"})),
        CapabilityRule(capability="runtime.create", allowed_roles=frozenset({"developer", "orchestrator", "admin"})),
        CapabilityRule(capability="runtime.exec", allowed_roles=frozenset({"developer", "orchestrator", "admin", "qa"})),
        CapabilityRule(capability="runtime.install", allowed_roles=frozenset({"developer", "orchestrator", "admin"})),
        CapabilityRule(capability="runtime.build", allowed_roles=frozenset({"developer", "orchestrator", "admin", "qa"})),
        CapabilityRule(capability="runtime.test", allowed_roles=frozenset({"qa", "orchestrator", "developer", "admin"})),
        CapabilityRule(capability="runtime.logs", allowed_roles=frozenset({"qa", "orchestrator", "developer", "admin", "operator"})),
        CapabilityRule(capability="runtime.health", allowed_roles=frozenset({"qa", "orchestrator", "developer", "admin", "operator"})),
        CapabilityRule(capability="deployment.cloudflare.preview", allowed_roles=frozenset({"admin", "operator", "orchestrator"})),
    ]
    policy_engine = PolicyEngine(rules)

    registry = AgentRegistry()
    tool_registry = ToolRegistry()
    tool_registry.register(create_llm_router_tool())
    register_git_tools(tool_registry, resolved_repo)

    acquisition_service = AutonomousAcquisitionService(
        skill_repo=skill_repo,
        mcp_repo=mcp_repo,
        knowledge_repo=knowledge_repo,
        acquisition_repo=acquisition_repo,
        policy_engine=policy_engine,
        credential_broker=credential_broker,
        audit_logger=audit_logger,
        budget=ResourceBudget(max_candidates=5, max_evaluations_per_cycle=3),
    )

    capability_resolver = EffectiveCapabilityResolver(
        skill_repo=skill_repo,
        policy_engine=policy_engine,
        audit_logger=audit_logger,
    )
    registry.set_resolver(capability_resolver)

    orchestrator = Orchestrator(
        policy=policy_engine,
        agents=registry,
        tools=tool_registry,
        audit=audit_logger,
        credentials=credential_broker,
        task_repo=task_repo,
        plan_repo=plan_repo,
        history_repo=history_repo,
        scoped_memory=memory_repo,
        acquisition_service=acquisition_service,
        skill_repo=skill_repo,
    )

    research_desc, research_agent = create_research_agent(orchestrator, agent_id="researcher-cto")
    registry.register(research_desc, research_agent)
    register_engineering_agents(registry, orchestrator, resolved_repo)
    register_foundation_specialists(registry, tool_registry)

    deployment_executor = LocalGitDeploymentExecutor(repo_dir=resolved_repo)
    deployment_pipeline = SafeDeploymentPipeline(
        executor=deployment_executor,
        policy_engine=policy_engine,
        audit_logger=audit_logger,
        deployment_repo=deployment_repo,
        config=DeploymentConfig(
            environment=Environment.PRODUCTION,
            allowed_branches=("main", "agent/.*", "feature/.*"),
            approval_required=False,
        ),
    )

    cloudflare_deployer = CloudflarePreviewDeployer(
        credential_broker=credential_broker,
    )

    execution_manager = AutonomousExecutionManager(
        policy_engine=policy_engine,
        audit_logger=audit_logger,
        product_repo=product_repo,
        task_repo=task_repo,
        orchestrator=orchestrator,
        execution_repo=execution_repo,
        deployment_pipeline=deployment_pipeline,
        cloudflare_deployer=cloudflare_deployer,
        acquisition_service=acquisition_service,
    )

    reasoner = CTOReasoner(
        coordinator=orchestrator,
        policy_engine=policy_engine,
    )

    return CTOExecutor(
        policy_engine=policy_engine,
        audit_logger=audit_logger,
        product_repo=product_repo,
        execution_manager=execution_manager,
        execution_repo=execution_repo,
        reasoner=reasoner,
        interpreter=CTOInterpreter(reasoner=reasoner),
    )


def format_status_output(status: dict[str, Any], json_output: bool = False) -> str:
    """Formats status dictionary into human-readable table or structured JSON."""
    if json_output:
        return json.dumps(status, indent=2)

    lines = [
        "============================================================",
        f" STATUS: {status.get('product_name')} ({status.get('product_id')})",
        "============================================================",
        f" Workspace:        {status.get('workspace_id')}",
        f" Product Status:   {status.get('product_status')}",
        f" Execution Phase:  {status.get('execution_phase')}",
        f" Operating Mode:   {status.get('operating_mode')}",
        f" Mission:          {status.get('mission')}",
        f" Completed Tasks:  {status.get('completed_tasks_count')}",
        f" Deployed Version: {status.get('deployed_version')}",
        f" Next Action(s):   {', '.join(status.get('next_planned_actions', [])) or 'None'}",
    ]

    failures = status.get("recent_failures", [])
    if failures:
        lines.append(" Recent Failures:")
        for f in failures[:3]:
            lines.append(f"   - {f.get('reason', f)}")

    meas = status.get("latest_measurements", [])
    if meas:
        latest = meas[0]
        lines.append(" Performance & Quality:")
        lines.append(f"   - Task Success Rate: {latest.get('task_success_rate')}")
        lines.append(f"   - Test Pass Rate:    {latest.get('test_pass_rate')}")
        lines.append(f"   - Deployment Health: {latest.get('deployment_healthy')}")

    findings = status.get("improvement_findings", [])
    if findings:
        lines.append(" Continuous Improvement Insights:")
        for f in findings[:3]:
            lines.append(f"   - [{f.get('category')}]: {f.get('summary')}")

    lines.append("============================================================")
    return "\n".join(lines)


def run_interactive_shell(
    executor: CTOExecutor,
    default_product_id: str | None = None,
    actor_id: str = "human-operator",
    actor_role: str | AgentRole = AgentRole.ADMIN,
) -> None:
    """Launches an interactive prompt allowing direct conversation with the CTO."""
    print("============================================================")
    print(" TrendNotify CTO Interactive Shell")
    print(" Type your product goals, or commands: status, pause, resume,")
    print(" approve, reject, inspect, objectives, or exit.")
    print("============================================================")

    current_product = default_product_id

    while True:
        try:
            prompt_str = f"trendnotify [{current_product or 'no-product'}]> "
            user_input = input(prompt_str).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting CTO shell.")
            break

        if not user_input:
            continue

        cmd_lower = user_input.lower()
        if cmd_lower in ("exit", "quit", "q"):
            print("Exiting CTO shell.")
            break

        if cmd_lower == "status":
            if not current_product:
                print("STATUS: No product selected. Active objectives:")
                objs = executor.list_objectives(actor_id=actor_id)
                for o in objs:
                    print(f"  - {o['product_id']} ({o['status']}) - Phase: {o['phase']}")
            else:
                stat = executor.get_status(current_product, actor_id=actor_id)
                stat_dict = stat.state if hasattr(stat, "state") and stat.state else stat.to_dict()
                print(format_status_output(stat_dict))
            continue

        if cmd_lower == "objectives":
            objs = executor.list_objectives(actor_id=actor_id)
            print("Registered Product Objectives:")
            for o in objs:
                print(f"  - {o['product_id']} ({o['name']}): phase={o['phase']}, mode={o['mode']}")
            continue

        if cmd_lower.startswith("pause"):
            if not current_product:
                print("No active product selected.")
                continue
            resp = executor.pause_objective(current_product, actor_id=actor_id)
            print(f"CTO: {resp.message}")
            continue

        if cmd_lower.startswith("resume"):
            if not current_product:
                print("No active product selected.")
                continue
            resp = executor.resume_objective(current_product, actor_id=actor_id)
            print(f"CTO: {resp.message}")
            continue

        if cmd_lower.startswith("approve"):
            if not current_product:
                print("No active product selected.")
                continue
            resp = executor.approve_action(current_product, actor_id=actor_id)
            print(f"CTO: {resp.message}")
            continue

        if cmd_lower.startswith("reject"):
            if not current_product:
                print("No active product selected.")
                continue
            reason = user_input[6:].strip() or "Rejected by operator in shell"
            resp = executor.reject_action(current_product, reason=reason, actor_id=actor_id)
            print(f"CTO: {resp.message}")
            continue

        if cmd_lower == "inspect":
            if not current_product:
                print("No active product selected.")
                continue
            stat = executor.get_status(current_product, actor_id=actor_id)
            stat_dict = stat.state if hasattr(stat, "state") and stat.state else stat.to_dict()
            print(json.dumps(stat_dict, indent=2))
            continue

        # Treat any other input as natural language product objective request
        print("\nCTO: Interpreting request and evaluating boundaries...")
        resp = executor.submit_request(
            user_input,
            product_id=current_product,
            actor_id=actor_id,
        )

        if resp.status == "rejected":
            print(f"\n[!] CTO REJECTED REQUEST: {resp.message}")
            for w in resp.warnings:
                print(f"    - {w}")
        elif resp.status == "clarification_required":
            print(f"\n[?] CLARIFICATION NEEDED: {resp.message}")
            for c in resp.clarification_needed:
                print(f"    {c.question}")
                if c.suggestions:
                    print("    Suggestions:")
                    for s in c.suggestions:
                        print(f"      * {s}")
        elif resp.status == "approval_required":
            appr = resp.approval_request
            print("\n[!] ACTION REQUIRES HUMAN APPROVAL:")
            print(f"    Action: {appr.action if appr else 'Gated Step'}")
            print(f"    Reason: {appr.reason if appr else ''}")
            if appr:
                print("    Evidence:")
                for k, v in appr.evidence.items():
                    print(f"      * {k}: {v}")
            print("    Commands available: 'approve', 'reject'")
            current_product = resp.product_id
        else:
            print(f"\n[+] CTO: Objective created. {resp.message}")
            current_product = resp.product_id
            print(f"    Product ID: {resp.product_id}")
            if resp.execution_state:
                print(f"    Phase:      {resp.execution_state.phase.value}")
                print(f"    Mode:       {resp.execution_state.mode.value}")
        print("")


class CTOCommandLine:
    """Command-line runner and interactive shell wrapper for TrendNotify CTO."""

    def __init__(self, executor: CTOExecutor | None = None) -> None:
        self.executor = executor

    def run(self, args: list[str]) -> int:
        return main(args, executor=self.executor)

    def interactive_shell(
        self,
        default_product_id: str | None = None,
        actor_id: str = "human-operator",
        actor_role: str | AgentRole = AgentRole.ADMIN,
    ) -> int:
        exec_instance = self.executor or build_default_cto_executor()
        run_interactive_shell(
            exec_instance,
            default_product_id=default_product_id,
            actor_id=actor_id,
            actor_role=actor_role,
        )
        return 0


def main(args: list[str] | None = None, executor: CTOExecutor | None = None) -> int:
    base_parent = argparse.ArgumentParser(add_help=False)
    base_parent.add_argument("--actor", default=os.environ.get("USER", "admin"), help="Actor ID")
    base_parent.add_argument("--role", default="admin", help="Role (admin, operator, etc.)")
    base_parent.add_argument("--db", default=os.environ.get("TRENDNOTIFY_DB", "data/trendnotify.db"), help="Database path")
    base_parent.add_argument("--repo", default=os.environ.get("TRENDNOTIFY_REPO", os.getcwd()), help="Repository directory")
    base_parent.add_argument("--json", action="store_true", help="Output in JSON")

    parser = argparse.ArgumentParser(description="TrendNotify CTO Main Executor Interface", parents=[base_parent])
    subparsers = parser.add_subparsers(dest="command")

    # Subcommands
    subparsers.add_parser("shell", parents=[base_parent], help="Launch interactive conversational CTO shell")

    p_run = subparsers.add_parser("run", parents=[base_parent], help="Submit natural language product request")
    p_run.add_argument("request", help="Natural language objective instruction")
    p_run.add_argument("--product", default=None, help="Target product ID")
    p_run.add_argument("--workspace", default="default", help="Target workspace ID")
    p_run.add_argument("--mode", default="supervised", choices=["manual", "supervised", "autonomous"], help="Operating mode")

    p_stat = subparsers.add_parser("status", parents=[base_parent], help="Inspect operational execution status")
    p_stat.add_argument("product_id", nargs="?", default=None, help="Product ID to inspect")
    p_stat.add_argument("--workspace", default="default", help="Workspace ID")

    subparsers.add_parser("objectives", parents=[base_parent], help="List all active product objectives")

    p_pause = subparsers.add_parser("pause", parents=[base_parent], help="Pause autonomous objective")
    p_pause.add_argument("product_id", help="Product ID")
    p_pause.add_argument("--reason", default="human_pause", help="Pause reason")

    p_resume = subparsers.add_parser("resume", parents=[base_parent], help="Resume autonomous objective")
    p_resume.add_argument("product_id", help="Product ID")

    p_cancel = subparsers.add_parser("cancel", parents=[base_parent], help="Cancel autonomous objective")
    p_cancel.add_argument("product_id", help="Product ID")
    p_cancel.add_argument("--reason", default="human_cancellation", help="Cancel reason")

    p_appr = subparsers.add_parser("approve", parents=[base_parent], help="Approve gated deployment action")
    p_appr.add_argument("product_id", help="Product ID")

    p_rej = subparsers.add_parser("reject", parents=[base_parent], help="Reject gated action")
    p_rej.add_argument("product_id", help="Product ID")
    p_rej.add_argument("--reason", default="Rejected by operator", help="Rejection reason")

    p_inspect = subparsers.add_parser("inspect", parents=[base_parent], help="Detailed transparency dump")
    p_inspect.add_argument("product_id", help="Product ID")

    parsed = parser.parse_args(args)

    # Initialize executor if not provided
    if executor is None:
        try:
            executor = build_default_cto_executor(parsed.db, parsed.repo)
        except Exception as e:
            print(f"Error initializing CTO Executor: {e}", file=sys.stderr)
            return 1

    # Launch interactive shell if no subcommand specified or subcommand is 'shell'
    if not parsed.command or parsed.command == "shell":
        run_interactive_shell(executor, actor_id=parsed.actor)
        return 0

    role = AgentRole.ADMIN if parsed.role == "admin" else AgentRole.OPERATOR

    try:
        if parsed.command == "run":
            mode = AutonomousMode(parsed.mode)
            resp = executor.submit_request(
                parsed.request,
                product_id=parsed.product,
                workspace_id=parsed.workspace,
                mode=mode,
                actor_id=parsed.actor,
                actor_role=role,
            )
            if parsed.json:
                print(json.dumps(resp.to_dict(), indent=2))
            else:
                print(f"Objective created for product {resp.product_id}")
                print(f"Status: {resp.status}")
                print(f"Message: {resp.message}")
                if resp.approval_request:
                    print(f"Action Requires Approval: {resp.approval_request.action}")
            return 0 if resp.status in ("accepted", "running", "completed", "approval_required") else 1

        elif parsed.command == "status":
            if parsed.product_id:
                stat = executor.get_status(parsed.product_id, parsed.workspace, actor_id=parsed.actor, actor_role=role)
                stat_dict = stat.state if hasattr(stat, "state") and stat.state else stat.to_dict()
                print("STATUS SUMMARY:")
                print(format_status_output(stat_dict, parsed.json))
            else:
                objs = executor.list_objectives(actor_id=parsed.actor, actor_role=role)
                if parsed.json:
                    print(json.dumps(objs, indent=2))
                else:
                    print("STATUS OF ACTIVE OBJECTIVES:")
                    for o in objs:
                        print(f"Product: {o['product_id']:<20} Phase: {o['phase']:<12} Mode: {o['mode']:<12} Mission: {o['mission'][:40]}")
            return 0

        elif parsed.command == "objectives":
            objs = executor.list_objectives(actor_id=parsed.actor, actor_role=role)
            if parsed.json:
                print(json.dumps(objs, indent=2))
            else:
                print("OBJECTIVES:")
                for o in objs:
                    print(f"Product: {o['product_id']:<20} Phase: {o['phase']:<12} Mode: {o['mode']:<12} Completed: {o['completed_tasks']}")
            return 0

        elif parsed.command == "pause":
            resp = executor.pause_objective(parsed.product_id, reason=parsed.reason, actor_id=parsed.actor, actor_role=role)
            print(json.dumps(resp.to_dict(), indent=2) if parsed.json else f"Objective paused: {resp.message}")
            return 0

        elif parsed.command == "resume":
            resp = executor.resume_objective(parsed.product_id, actor_id=parsed.actor, actor_role=role)
            print(json.dumps(resp.to_dict(), indent=2) if parsed.json else f"Objective resumed: {resp.message}")
            return 0

        elif parsed.command == "cancel":
            resp = executor.cancel_objective(parsed.product_id, reason=parsed.reason, actor_id=parsed.actor, actor_role=role)
            print(json.dumps(resp.to_dict(), indent=2) if parsed.json else f"Objective cancelled: {resp.message}")
            return 0

        elif parsed.command == "approve":
            resp = executor.approve_action(parsed.product_id, actor_id=parsed.actor, actor_role=role)
            print(json.dumps(resp.to_dict(), indent=2) if parsed.json else f"Action approved: {resp.message}")
            return 0

        elif parsed.command == "reject":
            resp = executor.reject_action(parsed.product_id, reason=parsed.reason, actor_id=parsed.actor, actor_role=role)
            print(json.dumps(resp.to_dict(), indent=2) if parsed.json else f"Action rejected: {resp.message}")
            return 0

        elif parsed.command == "inspect":
            stat = executor.get_status(parsed.product_id, actor_id=parsed.actor, actor_role=role)
            stat_dict = dict(stat.state) if hasattr(stat, "state") and stat.state else stat.to_dict()
            manifest_p = Path(parsed.repo) / "workspaces" / parsed.product_id / ".project_manifest.json"
            if manifest_p.is_file():
                try:
                    stat_dict["manifest"] = json.loads(manifest_p.read_text(encoding="utf-8"))
                except Exception:
                    pass
            if parsed.json:
                print(json.dumps(stat_dict, indent=2))
            else:
                print(f"=== TrendNotify CTO Inspection: {parsed.product_id} ===")
                print(f"Phase:             {stat_dict.get('phase', 'unknown')}")
                print(f"Mode:              {stat_dict.get('mode', 'unknown')}")
                if stat_dict.get("deployed_version"):
                    print(f"Deployment URL:    {stat_dict.get('deployed_version')}")
                if "manifest" in stat_dict:
                    m = stat_dict["manifest"]
                    print(f"Tech Stack:        {m.get('tech_stack')}")
                    print(f"Structure Valid:   {'PASSED' if m.get('validation_passed') else 'FAILED'}")
                print("\nDetailed Execution State:")
                print(json.dumps(stat_dict, indent=2))
            return 0

    except Exception as err:
        print(f"Command '{parsed.command}' failed: {err}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
