"""Command Line Interface for TrendNotify Control Plane."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sys

from orchestrator.config import load_configuration
from orchestrator.control.service import ControlPlane
from orchestrator.core.agent import AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.operator.models import OpportunityStatus
from orchestrator.operator.observation import ObserverRegistry, PlatformProductObserver
from orchestrator.operator.service import AutonomousProductOperator
from orchestrator.operator.sqlite import SQLiteOperatorCycleRepository, SQLiteOpportunityRepository
from orchestrator.persistence.sqlite import (
    SQLiteAuditLogger,
    SQLiteConfigVersionRepository,
    SQLiteControlStateRepository,
    SQLiteDatabase,
    SQLiteNotificationRepository,
    SQLiteSourceControlRepository,
    SQLiteTaskRepository,
    SQLiteTopicFilterRepository,
    SQLiteTrendSignalRepository,
)
from orchestrator.products.base import ProductRegistry
from orchestrator.products.sqlite import SQLiteProductRepository, SQLiteWorkspaceRepository
from orchestrator.products.trend_intelligence import TREND_INTELLIGENCE_DESCRIPTOR, TrendIntelligenceProduct
from orchestrator.products.trend_intelligence.observer import TrendIntelligenceObserver


def build_control_plane(db_path: str = "data/trendnotify.db") -> ControlPlane:
    config_dir = Path(os.environ.get("TRENDNOTIFY_CONFIG_DIR", "config"))
    config = load_configuration(config_dir)
    policy_engine = PolicyEngine(config.policy_rules)

    db = SQLiteDatabase(db_path)
    audit_logger = SQLiteAuditLogger(db)
    control_repo = SQLiteControlStateRepository(db)
    source_repo = SQLiteSourceControlRepository(db)
    filter_repo = SQLiteTopicFilterRepository(db)
    version_repo = SQLiteConfigVersionRepository(db)
    signal_repo = SQLiteTrendSignalRepository(db)
    task_repo = SQLiteTaskRepository(db)
    notif_repo = SQLiteNotificationRepository(db)
    product_repo = SQLiteProductRepository(db)
    workspace_repo = SQLiteWorkspaceRepository(db)
    opportunity_repo = SQLiteOpportunityRepository(db)
    cycle_repo = SQLiteOperatorCycleRepository(db)

    # Register default trend intelligence product if not present
    registry = ProductRegistry()
    registry.register(TREND_INTELLIGENCE_DESCRIPTOR)
    if not product_repo.get_product("trend_intelligence"):
        product_repo.save_product(TrendIntelligenceProduct().to_product())

    observer_reg = ObserverRegistry(default_observer=PlatformProductObserver(task_repo=task_repo))
    trend_obs = TrendIntelligenceObserver(signal_repo=signal_repo, notification_repo=notif_repo, task_repo=task_repo)
    observer_reg.register_observer("trend_intelligence", trend_obs)

    operator_service = AutonomousProductOperator(
        policy_engine=policy_engine,
        audit_logger=audit_logger,
        product_repo=product_repo,
        task_repo=task_repo,
        opportunity_repo=opportunity_repo,
        cycle_repo=cycle_repo,
        observer_registry=observer_reg,
    )

    return ControlPlane(
        policy_engine=policy_engine,
        audit_logger=audit_logger,
        control_repo=control_repo,
        source_repo=source_repo,
        filter_repo=filter_repo,
        version_repo=version_repo,
        signal_repo=signal_repo,
        task_repo=task_repo,
        notification_repo=notif_repo,
        product_repo=product_repo,
        workspace_repo=workspace_repo,
        product_registry=registry,
        operator_service=operator_service,
        opportunity_repo=opportunity_repo,
        cycle_repo=cycle_repo,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="TrendNotify Operational Control Plane")
    parser.add_argument("--actor", default=os.environ.get("USER", "admin"), help="Caller ID")
    parser.add_argument("--role", default="admin", help="Role (admin, operator, auditor, etc.)")
    parser.add_argument("--db", default=os.environ.get("TRENDNOTIFY_DB", "data/trendnotify.db"), help="Database path")
    parser.add_argument("--json", action="store_true", help="Output results as JSON")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # Runtime Commands
    subparsers.add_parser("status", help="Get operational status")
    p_pause = subparsers.add_parser("pause-runtime", help="Pause autonomous loops")
    p_pause.add_argument("--reason", default="", help="Reason for pausing")
    p_resume = subparsers.add_parser("resume-runtime", help="Resume autonomous loops")
    p_resume.add_argument("--reason", default="", help="Reason for resuming")

    # Source Commands
    subparsers.add_parser("list-sources", help="List external sources")
    p_pause_s = subparsers.add_parser("pause-source", help="Pause a source")
    p_pause_s.add_argument("source", help="Source name")
    p_resume_s = subparsers.add_parser("resume-source", help="Resume a source")
    p_resume_s.add_argument("source", help="Source name")
    p_cfg_s = subparsers.add_parser("configure-source", help="Set polling interval")
    p_cfg_s.add_argument("source", help="Source name")
    p_cfg_s.add_argument("--interval", type=float, required=True, help="Interval in seconds")

    # Ingestion & Research Triggers
    p_trig_in = subparsers.add_parser("trigger-ingestion", help="Trigger ingestion")
    p_trig_in.add_argument("source", help="Source name")
    p_trig_res = subparsers.add_parser("trigger-research", help="Trigger research")
    p_trig_res.add_argument("topic", help="Topic to research")

    # Product and Workspace Commands
    subparsers.add_parser("list-products", help="List all registered platform products")
    p_get_prod = subparsers.add_parser("get-product", help="Get details for a product")
    p_get_prod.add_argument("product_id", help="Product ID")
    p_pause_prod = subparsers.add_parser("pause-product", help="Pause a product")
    p_pause_prod.add_argument("product_id", help="Product ID")
    p_pause_prod.add_argument("--reason", default="", help="Reason")
    p_res_prod = subparsers.add_parser("resume-product", help="Resume a product")
    p_res_prod.add_argument("product_id", help="Product ID")
    p_res_prod.add_argument("--reason", default="", help="Reason")

    subparsers.add_parser("list-workspaces", help="List workspaces")
    p_cr_ws = subparsers.add_parser("create-workspace", help="Create a workspace")
    p_cr_ws.add_argument("workspace_id", help="Workspace ID")
    p_cr_ws.add_argument("name", help="Workspace Name")
    p_cr_ws.add_argument("product_id", help="Associated Product ID")

    # Operator and Opportunities Commands
    p_list_opp = subparsers.add_parser("list-opportunities", help="List discovered opportunities")
    p_list_opp.add_argument("--product", default=None, help="Filter by product ID")
    p_list_opp.add_argument("--status", default=None, help="Filter by status (detected, qualified, rejected)")
    p_get_opp = subparsers.add_parser("get-opportunity", help="Get opportunity details")
    p_get_opp.add_argument("opportunity_id", help="Opportunity ID")

    p_trig_op = subparsers.add_parser("trigger-operator-cycle", help="Trigger autonomous operator cycle")
    p_trig_op.add_argument("product_id", help="Product ID to operate")
    p_trig_op.add_argument("--workspace", default="default", help="Workspace ID")

    p_op_stat = subparsers.add_parser("operator-status", help="Get operator telemetry and recent cycles")
    p_op_stat.add_argument("--product", default=None, help="Filter by product ID")

    
        # Phase 14: Skill + MCP + Knowledge Acquisition Commands
    p_sk = subparsers.add_parser("skills", help="Manage and inspect procedural skills")
    p_sk.add_argument("action", choices=["list", "search", "get", "status", "quarantine", "deactivate", "discover"], default="list", nargs="?")
    p_sk.add_argument("target", nargs="?", default=None, help="Skill ID or search query")
    p_sk.add_argument("--domain", default=None, help="Filter by domain")
    p_sk.add_argument("--product", default=None, help="Filter by product ID")
    p_sk.add_argument("--limit", type=int, default=20, help="Max results")

    p_mcp = subparsers.add_parser("mcp", help="Manage and inspect MCP servers and manifests")
    p_mcp.add_argument("action", choices=["list", "search", "get", "status", "quarantine", "deactivate", "discover"], default="list", nargs="?")
    p_mcp.add_argument("target", nargs="?", default=None, help="MCP ID or search query")
    p_mcp.add_argument("--product", default=None, help="Filter by product ID")
    p_mcp.add_argument("--limit", type=int, default=20, help="Max results")

    p_kn = subparsers.add_parser("knowledge", help="Search and inspect authoritative knowledge items")
    p_kn.add_argument("action", choices=["list", "search", "discover"], default="list", nargs="?")
    p_kn.add_argument("query", nargs="?", default=None, help="Search query")
    p_kn.add_argument("--limit", type=int, default=20, help="Max results")

    p_gaps = subparsers.add_parser("capability-gaps", help="Display identified capability gaps across tasks")
    p_gaps.add_argument("--status", default=None, help="Filter by gap status")
    p_gaps.add_argument("--limit", type=int, default=20, help="Max results")

    p_acq = subparsers.add_parser("acquisition-history", help="Display audit trace of discovery, validation, and activation events")
    p_acq.add_argument("--limit", type=int, default=25, help="Max results")

    # Observability Commands
    subparsers.add_parser("agent-status", help="Display active agents, busy/idle status, current tasks, and recent actions")
    subparsers.add_parser("active-tasks", help="Display in-flight tasks, queue depth, and pending dependency blockers")
    p_td = subparsers.add_parser("task-details", help="Display comprehensive task details, provenance, and history")
    p_td.add_argument("task_id", help="Task ID to inspect")
    p_ev = subparsers.add_parser("recent-events", help="Display chronological audit events and tool usage")
    p_ev.add_argument("--limit", type=int, default=25, help="Max events to display")
    p_oh = subparsers.add_parser("operator-history", help="Display autonomous operator cycles and summaries")
    p_oh.add_argument("--product", default=None, help="Filter by product ID")
    p_oh.add_argument("--limit", type=int, default=10, help="Max cycles to display")
    subparsers.add_parser("deployment-status", help="Display latest controlled deployment and health check status")

    # Queries
    subparsers.add_parser("list-tasks", help="List tasks")
    subparsers.add_parser("list-trends", help="List signals")
    subparsers.add_parser("list-notifications", help="List alerts")

    args = parser.parse_args()
    cp = build_control_plane(args.db)

    try:
        role = AgentRole(args.role)
        result: Any = None

        if args.command == "status":
            result = cp.get_runtime_status(args.actor, role)
        elif args.command == "pause-runtime":
            result = cp.pause_runtime(args.actor, role, reason=args.reason)
        elif args.command == "resume-runtime":
            result = cp.resume_runtime(args.actor, role, reason=args.reason)
        elif args.command == "list-sources":
            result = cp.list_sources(args.actor, role)
        elif args.command == "pause-source":
            result = cp.pause_source(args.source, args.actor, role)
        elif args.command == "resume-source":
            result = cp.resume_source(args.source, args.actor, role)
        elif args.command == "configure-source":
            result = cp.configure_source(args.source, args.interval, args.actor, role)
        elif args.command == "trigger-ingestion":
            result = cp.trigger_ingestion(args.source, args.actor, role)
        elif args.command == "trigger-research":
            result = cp.trigger_research(args.topic, args.actor, role)
        elif args.command == "list-products":
            result = cp.list_products(args.actor, role)
        elif args.command == "get-product":
            result = cp.get_product(args.product_id, args.actor, role)
        elif args.command == "pause-product":
            result = cp.pause_product(args.product_id, args.actor, role, reason=args.reason)
        elif args.command == "resume-product":
            result = cp.resume_product(args.product_id, args.actor, role, reason=args.reason)
        elif args.command == "list-workspaces":
            result = cp.list_workspaces(args.actor, role)
        elif args.command == "create-workspace":
            result = cp.create_workspace(args.workspace_id, args.name, args.product_id, args.actor, role)
        elif args.command == "list-opportunities":
            result = cp.list_opportunities(args.actor, role, product_id=args.product, status=args.status)
        elif args.command == "get-opportunity":
            result = cp.get_opportunity(args.opportunity_id, args.actor, role)
        elif args.command == "trigger-operator-cycle":
            result = cp.trigger_operator_cycle(args.product_id, args.workspace, args.actor, role)
        elif args.command == "operator-status":
            result = cp.get_operator_status(args.actor, role, product_id=args.product)
        elif args.command == "skills":
            if args.action == "list":
                result = cp.list_skills(domain=args.domain, limit=args.limit, actor_id=args.actor, actor_role=role, product_id=args.product)
            elif args.action == "search":
                result = cp.search_skills(query=args.target or "", limit=args.limit, actor_id=args.actor, actor_role=role, product_id=args.product)
            elif args.action in ("get", "status"):
                result = cp.get_skill(skill_id=args.target or "", actor_id=args.actor, actor_role=role)
            elif args.action == "discover":
                result = cp.discover_skill(query=args.target or "", domain=args.domain, actor_id=args.actor, actor_role=role, product_id=args.product)
            elif args.action == "quarantine":
                result = cp.quarantine_skill(skill_id=args.target or "", actor_id=args.actor, actor_role=role)
            elif args.action == "deactivate":
                result = cp.deactivate_skill(skill_id=args.target or "", actor_id=args.actor, actor_role=role)
            else:
                result = {"status": "failed", "message": f"Unknown action: {args.action}"}

        elif args.command == "mcp":
            if args.action == "list":
                result = cp.list_mcps(limit=args.limit, actor_id=args.actor, actor_role=role, product_id=args.product)
            elif args.action == "search":
                result = cp.search_mcps(query=args.target or "", limit=args.limit, actor_id=args.actor, actor_role=role, product_id=args.product)
            elif args.action in ("get", "status"):
                result = cp.get_mcp(mcp_id=args.target or "", actor_id=args.actor, actor_role=role)
            elif args.action == "discover":
                result = cp.discover_mcp(query=args.target or "", actor_id=args.actor, actor_role=role, product_id=args.product)
            elif args.action == "quarantine":
                result = cp.quarantine_mcp(mcp_id=args.target or "", actor_id=args.actor, actor_role=role)
            elif args.action == "deactivate":
                result = cp.deactivate_mcp(mcp_id=args.target or "", actor_id=args.actor, actor_role=role)
            else:
                result = {"status": "failed", "message": f"Unknown action: {args.action}"}

        elif args.command == "knowledge":
            if args.action == "list":
                result = cp.list_knowledge(limit=args.limit, actor_id=args.actor, actor_role=role)
            elif args.action == "search":
                result = cp.search_knowledge(query=args.query or "", limit=args.limit, actor_id=args.actor, actor_role=role)
            elif args.action == "discover":
                result = cp.discover_knowledge(query=args.query or "", limit=args.limit, actor_id=args.actor, actor_role=role)
            else:
                result = {"status": "failed", "message": f"Unknown action: {args.action}"}

        elif args.command == "capability-gaps":
            result = cp.list_capability_gaps(status=args.status, limit=args.limit, actor_id=args.actor, actor_role=role)

        elif args.command == "acquisition-history":
            result = cp.list_acquisition_history(limit=args.limit, actor_id=args.actor, actor_role=role)

        elif args.command == "agent-status":
            result = cp.get_agent_status(args.actor, role)
        elif args.command == "active-tasks":
            result = cp.get_active_tasks(args.actor, role)
        elif args.command == "task-details":
            result = cp.get_task_details(args.task_id, args.actor, role)
        elif args.command == "recent-events":
            result = cp.get_recent_events(limit=args.limit, actor_id=args.actor, actor_role=role)
        elif args.command == "operator-history":
            result = cp.get_operator_history(product_id=args.product, limit=args.limit, actor_id=args.actor, actor_role=role)
        elif args.command == "deployment-status":
            result = cp.get_deployment_status(args.actor, role)
        elif args.command == "list-tasks":
            result = cp.list_tasks(args.actor, role)
        elif args.command == "list-trends":
            result = cp.list_trends(args.actor, role)
        elif args.command == "list-notifications":
            result = cp.list_notifications(args.actor, role)

        if args.json:
            print(json.dumps(result, indent=2, default=str))
        else:
            print("=" * 60)
            print(f"Control Command Result: {args.command}")
            print("=" * 60)
            if isinstance(result, dict):
                for k, v in result.items():
                    if isinstance(v, (dict, list)):
                        print(f"{k}:\n{json.dumps(v, indent=2, default=str)}")
                    else:
                        print(f"{k:<20}: {v}")
            elif isinstance(result, list):
                print(json.dumps(result, indent=2, default=str))
            else:
                print(result)
            print("=" * 60)

    except PermissionError as err:
        print(f"AUTHORIZATION DENIED: {err}", file=sys.stderr)
        sys.exit(2)
    except Exception as err:
        print(f"COMMAND FAILED: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
