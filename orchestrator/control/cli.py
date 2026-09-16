"""CLI tool for local TrendNotify control plane operations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from orchestrator.config import load_configuration
from orchestrator.control.service import ControlPlane
from orchestrator.core.policy import PolicyEngine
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
from orchestrator.products.sqlite import SQLiteProductRepository, SQLiteWorkspaceRepository
from orchestrator.trends.filter import TopicFilterCriteria


def create_cli_control_plane(db_path: str = "/home/ssm-user/trendnotify/data/trendnotify.db", config_dir: str = "/home/ssm-user/trendnotify/config") -> ControlPlane:
    db = SQLiteDatabase(db_path)
    config = load_configuration(Path(config_dir))
    policy = PolicyEngine(list(config.policy_rules))
    audit = SQLiteAuditLogger(db)

    control_repo = SQLiteControlStateRepository(db)
    source_repo = SQLiteSourceControlRepository(db)
    filter_repo = SQLiteTopicFilterRepository(db)
    version_repo = SQLiteConfigVersionRepository(db)
    signal_repo = SQLiteTrendSignalRepository(db)
    task_repo = SQLiteTaskRepository(db)
    notif_repo = SQLiteNotificationRepository(db)
    product_repo = SQLiteProductRepository(db)
    workspace_repo = SQLiteWorkspaceRepository(db)

    return ControlPlane(
        policy_engine=policy,
        audit_logger=audit,
        control_repo=control_repo,
        source_repo=source_repo,
        filter_repo=filter_repo,
        version_repo=version_repo,
        signal_repo=signal_repo,
        task_repo=task_repo,
        notification_repo=notif_repo,
        product_repo=product_repo,
        workspace_repo=workspace_repo,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="TrendNotify Control Plane CLI")
    parser.add_argument("--db", default="/home/ssm-user/trendnotify/data/trendnotify.db", help="Path to SQLite database")
    parser.add_argument("--config", default="/home/ssm-user/trendnotify/config", help="Path to config directory")
    parser.add_argument("--user", default="cli-admin", help="Actor identity (default: cli-admin)")
    parser.add_argument("--role", default="admin", help="Actor role (admin, operator, auditor)")
    parser.add_argument("--json", action="store_true", help="Output in JSON format")

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("status", help="View control status")
    subparsers.add_parser("view-config", help="View runtime configuration")

    p_pause = subparsers.add_parser("pause-runtime", help="Pause runtime execution")
    p_pause.add_argument("--reason", default=None, help="Reason for pausing")

    p_resume = subparsers.add_parser("resume-runtime", help="Resume runtime execution")
    p_resume.add_argument("--reason", default=None, help="Reason for resuming")

    # Platform Product controls
    subparsers.add_parser("list-products", help="List registered platform products")
    p_get_prod = subparsers.add_parser("get-product", help="Inspect a specific product")
    p_get_prod.add_argument("product_id")

    p_pause_prod = subparsers.add_parser("pause-product", help="Pause a specific product")
    p_pause_prod.add_argument("product_id")
    p_pause_prod.add_argument("--reason", default=None)

    p_resume_prod = subparsers.add_parser("resume-product", help="Resume a specific product")
    p_resume_prod.add_argument("product_id")
    p_resume_prod.add_argument("--reason", default=None)

    # Workspace controls
    p_list_ws = subparsers.add_parser("list-workspaces", help="List workspaces")
    p_list_ws.add_argument("--product", default=None, help="Filter by product_id")

    p_create_ws = subparsers.add_parser("create-workspace", help="Create a workspace")
    p_create_ws.add_argument("workspace_id")
    p_create_ws.add_argument("--name", required=True)
    p_create_ws.add_argument("--product", required=True)

    p_src_pause = subparsers.add_parser("pause-source", help="Pause an ingestion source")
    p_src_pause.add_argument("source", help="Source name (e.g. reddit, hackernews, rss)")
    p_src_pause.add_argument("--reason", default=None)

    p_src_res = subparsers.add_parser("resume-source", help="Resume an ingestion source")
    p_src_res.add_argument("source", help="Source name")
    p_src_res.add_argument("--reason", default=None)

    p_src_cfg = subparsers.add_parser("configure-source", help="Configure source interval")
    p_src_cfg.add_argument("source", help="Source name")
    p_src_cfg.add_argument("--interval", type=float, required=True, help="Polling interval in seconds")
    p_src_cfg.add_argument("--reason", default=None)

    p_src_rst = subparsers.add_parser("reset-source-backoff", help="Reset backoff for a source")
    p_src_rst.add_argument("source", help="Source name")

    subparsers.add_parser("list-sources", help="List all sources and states")

    p_tasks = subparsers.add_parser("list-tasks", help="List active/recent tasks")
    p_tasks.add_argument("--status", default=None, help="Filter by task status")
    p_tasks.add_argument("--limit", type=int, default=20)

    p_trends = subparsers.add_parser("list-trends", help="List detected trend signals")
    p_trends.add_argument("--limit", type=int, default=20)

    p_notifs = subparsers.add_parser("list-notifications", help="List recent notifications")
    p_notifs.add_argument("--limit", type=int, default=20)

    p_filter = subparsers.add_parser("configure-topic-filter", help="Configure topic filter rules")
    p_filter.add_argument("--allow", default="", help="Comma-separated allowed keywords")
    p_filter.add_argument("--block", default="", help="Comma-separated blocked keywords")
    p_filter.add_argument("--min-score", type=float, default=1.5)
    p_filter.add_argument("--min-diversity", type=int, default=1)
    p_filter.add_argument("--threshold", type=float, default=2.0)
    p_filter.add_argument("--reason", default=None)

    subparsers.add_parser("view-topic-filter", help="View active topic filter")

    p_research = subparsers.add_parser("trigger-research", help="Trigger a manual research task")
    p_research.add_argument("topic", help="Topic to research")

    args = parser.parse_args()

    try:
        cp = create_cli_control_plane(args.db, args.config)
        result: dict[str, Any] = {}

        if args.command == "status" or args.command == "view-config":
            result = cp.view_config(actor_id=args.user, actor_role=args.role)
        elif args.command == "pause-runtime":
            result = cp.pause_runtime(actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "resume-runtime":
            result = cp.resume_runtime(actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "list-products":
            result = {"status": "succeeded", "products": cp.list_products(actor_id=args.user, actor_role=args.role)}
        elif args.command == "get-product":
            result = {"status": "succeeded", "product": cp.get_product(args.product_id, actor_id=args.user, actor_role=args.role)}
        elif args.command == "pause-product":
            result = cp.pause_product(args.product_id, actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "resume-product":
            result = cp.resume_product(args.product_id, actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "list-workspaces":
            result = {"status": "succeeded", "workspaces": cp.list_workspaces(product_id=args.product, actor_id=args.user, actor_role=args.role)}
        elif args.command == "create-workspace":
            result = cp.create_workspace(args.workspace_id, args.name, args.product, actor_id=args.user, actor_role=args.role)
        elif args.command == "pause-source":
            result = cp.pause_source(args.source, actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "resume-source":
            result = cp.resume_source(args.source, actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "configure-source":
            result = cp.configure_source(args.source, args.interval, actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "reset-source-backoff":
            result = cp.reset_source_backoff(args.source, actor_id=args.user, actor_role=args.role)
        elif args.command == "list-sources":
            result = cp.list_sources(actor_id=args.user, actor_role=args.role)
        elif args.command == "list-tasks":
            result = cp.list_tasks(status=args.status, limit=args.limit, actor_id=args.user, actor_role=args.role)
        elif args.command == "list-trends":
            result = cp.list_trends(limit=args.limit, actor_id=args.user, actor_role=args.role)
        elif args.command == "list-notifications":
            result = cp.list_notifications(limit=args.limit, actor_id=args.user, actor_role=args.role)
        elif args.command == "configure-topic-filter":
            allow = tuple(k.strip() for k in args.allow.split(",") if k.strip())
            block = tuple(k.strip() for k in args.block.split(",") if k.strip())
            crit = TopicFilterCriteria(allowed_keywords=allow, blocked_keywords=block, min_score=args.min_score, min_source_diversity=args.min_diversity, notification_threshold=args.threshold)
            result = cp.configure_topic_filter(crit, actor_id=args.user, actor_role=args.role, reason=args.reason)
        elif args.command == "view-topic-filter":
            result = cp.get_topic_filter(actor_id=args.user, actor_role=args.role)
        elif args.command == "trigger-research":
            result = cp.trigger_research(args.topic, actor_id=args.user, actor_role=args.role)

        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print("=" * 60)
            print(f"Control Command Result: {args.command}")
            print("=" * 60)
            for k, v in result.items():
                if isinstance(v, (dict, list)):
                    print(f"{k}:")
                    print(json.dumps(v, indent=2))
                else:
                    print(f"{k:<20}: {v}")
            print("=" * 60)
    except Exception as err:
        if args.json:
            print(json.dumps({"status": "failed", "error": str(err)}, indent=2))
        else:
            print(f"ERROR: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
