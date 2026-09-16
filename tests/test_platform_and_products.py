"""Tests for TrendNotify Platform, Product Abstraction, Workspace Scoping, and Workflows."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from pathlib import Path

from orchestrator.config import load_configuration
from orchestrator.control.service import ControlPlane
from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.orchestrator import Orchestrator
from orchestrator.core.policy import PolicyEngine
from orchestrator.core.task import Task, TaskResult, TaskStatus
from orchestrator.events.event_bus import InMemoryEventBus
from orchestrator.memory.memory import InMemoryMemoryStore
from orchestrator.memory.scoped import MemoryCategory, MemoryItem, MemoryScope
from orchestrator.persistence.sqlite import (
    SQLiteConfigVersionRepository,
    SQLiteControlStateRepository,
    SQLiteDatabase,
    SQLiteMemoryRepository,
    SQLiteNotificationRepository,
    SQLiteSourceControlRepository,
    SQLiteTaskRepository,
    SQLiteTopicFilterRepository,
    SQLiteTrendSignalRepository,
)
from orchestrator.products.base import Product, ProductDescriptor, ProductRegistry, ProductStatus
from orchestrator.products.sqlite import SQLiteProductRepository, SQLiteWorkspaceRepository
from orchestrator.products.trend_intelligence import TREND_INTELLIGENCE_DESCRIPTOR, TrendIntelligenceProduct
from orchestrator.products.workspace import Workspace, WorkspaceContext
from orchestrator.scheduler.scheduler import InMemoryTaskQueue
from orchestrator.security.audit import InMemoryAuditLogger
from orchestrator.security.capabilities import Capability
from orchestrator.workflows.engine import WorkflowEngine
from orchestrator.workflows.models import (
    WorkflowDefinition,
    WorkflowStep,
    WorkflowTrigger,
    WorkflowTriggerType,
)


class MockAgentHandler:
    def handle(self, task: Task) -> TaskResult:
        return TaskResult.succeeded(f"Processed {task.task_id}", msg=f"Processed {task.task_id}")


class PlatformAndProductTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SQLiteDatabase(":memory:")
        self.product_repo = SQLiteProductRepository(self.db)
        self.workspace_repo = SQLiteWorkspaceRepository(self.db)
        self.task_repo = SQLiteTaskRepository(self.db)
        self.memory_repo = SQLiteMemoryRepository(self.db)
        self.signal_repo = SQLiteTrendSignalRepository(self.db)
        self.notification_repo = SQLiteNotificationRepository(self.db)

        # Policy & Audit
        config_dir = Path("/home/ssm-user/trendnotify/config")
        if not config_dir.exists():
            config_dir = Path("config")
        cfg = load_configuration(config_dir)
        self.policy = PolicyEngine(list(cfg.policy_rules))
        self.audit = InMemoryAuditLogger()

        self.control_repo = SQLiteControlStateRepository(self.db)
        self.source_repo = SQLiteSourceControlRepository(self.db)
        self.filter_repo = SQLiteTopicFilterRepository(self.db)
        self.version_repo = SQLiteConfigVersionRepository(self.db)

        self.cp = ControlPlane(
            policy_engine=self.policy,
            audit_logger=self.audit,
            control_repo=self.control_repo,
            source_repo=self.source_repo,
            filter_repo=self.filter_repo,
            version_repo=self.version_repo,
            signal_repo=self.signal_repo,
            task_repo=self.task_repo,
            notification_repo=self.notification_repo,
            product_repo=self.product_repo,
            workspace_repo=self.workspace_repo,
        )

    # 1. Product Descriptor and Registry
    def test_product_registry_and_descriptors(self) -> None:
        registry = ProductRegistry()
        registry.register(TREND_INTELLIGENCE_DESCRIPTOR)

        desc = ProductDescriptor(
            product_id="saas_builder",
            name="SaaS Builder",
            description="Autonomous full-stack SaaS generation",
            allowed_capabilities=frozenset({Capability.GITHUB_COMMIT, Capability.DEPLOYMENT_EXECUTE}),
        )
        registry.register(desc)

        self.assertTrue(registry.is_registered("trend_intelligence"))
        self.assertTrue(registry.is_registered("saas_builder"))
        self.assertEqual(len(registry.list_descriptors()), 2)

    # 2. Product Persistence and State Transitions
    def test_product_persistence_and_status_lifecycle(self) -> None:
        prod = Product(
            product_id="p1",
            name="Platform Product 1",
            description="Test product",
            status=ProductStatus.ACTIVE,
            capabilities=frozenset({Capability.LLM_ROUTE}),
            configuration={"key": "val"},
        )
        self.product_repo.save_product(prod)

        loaded = self.product_repo.get_product("p1")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.product_id, "p1")
        self.assertEqual(loaded.status, ProductStatus.ACTIVE)
        self.assertEqual(loaded.configuration["key"], "val")

        # Pause product
        self.product_repo.set_product_status("p1", ProductStatus.PAUSED)
        self.assertEqual(self.product_repo.get_product("p1").status, ProductStatus.PAUSED)

    # 3. Workspace Scoping and Isolation
    def test_workspace_persistence_and_isolation(self) -> None:
        ws_a = Workspace(workspace_id="ws-client-a", name="Client A Workspace", product_id="trend_intelligence")
        ws_b = Workspace(workspace_id="ws-client-b", name="Client B Workspace", product_id="saas_builder")

        self.workspace_repo.save_workspace(ws_a)
        self.workspace_repo.save_workspace(ws_b)

        all_ws = self.workspace_repo.list_workspaces()
        self.assertEqual(len(all_ws), 2)

        prod_a_ws = self.workspace_repo.list_workspaces(product_id="trend_intelligence")
        self.assertEqual(len(prod_a_ws), 1)
        self.assertEqual(prod_a_ws[0].workspace_id, "ws-client-a")

    # 4. Multi-Workspace Task and Memory Isolation
    def test_multi_workspace_task_and_memory_isolation(self) -> None:
        task_a = Task.create(
            title="Task A",
            role=AgentRole.RESEARCH,
            requested_capabilities=frozenset({Capability.RESEARCH_TRIGGER.value}),
            payload={"topic": "ai"},
            product_id="trend_intelligence",
            workspace_id="ws-client-a",
            task_id="t-ws-a",
        )
        task_b = Task.create(
            title="Task B",
            role=AgentRole.DEVELOPER,
            requested_capabilities=frozenset({Capability.GITHUB_COMMIT.value}),
            payload={"repo": "app"},
            product_id="saas_builder",
            workspace_id="ws-client-b",
            task_id="t-ws-b",
        )

        self.task_repo.save_task(task_a)
        self.task_repo.save_task(task_b)

        loaded_a = self.task_repo.get_task("t-ws-a")
        loaded_b = self.task_repo.get_task("t-ws-b")

        self.assertEqual(loaded_a.product_id, "trend_intelligence")
        self.assertEqual(loaded_a.workspace_id, "ws-client-a")
        self.assertEqual(loaded_b.product_id, "saas_builder")
        self.assertEqual(loaded_b.workspace_id, "ws-client-b")

        # Memory isolation check
        mem_a = MemoryItem.create(
            memory_id="m-a",
            scope=MemoryScope.PROJECT,
            category=MemoryCategory.SHORT_TERM,
            key="api_key",
            content="secret-a",
            metadata={"workspace_id": "ws-client-a", "product_id": "trend_intelligence"},
        )
        mem_b = MemoryItem.create(
            memory_id="m-b",
            scope=MemoryScope.PROJECT,
            category=MemoryCategory.SHORT_TERM,
            key="api_key",
            content="secret-b",
            metadata={"workspace_id": "ws-client-b", "product_id": "saas_builder"},
        )
        self.memory_repo.save_memory(mem_a)
        self.memory_repo.save_memory(mem_b)

        ctx_a = WorkspaceContext("ws-client-a", "trend_intelligence")
        ctx_b = WorkspaceContext("ws-client-b", "saas_builder")

        self.assertTrue(ctx_a.matches(mem_a.metadata.get("workspace_id"), mem_a.metadata.get("product_id")))
        self.assertFalse(ctx_a.matches(mem_b.metadata.get("workspace_id"), mem_b.metadata.get("product_id")))
        self.assertTrue(ctx_b.matches(mem_b.metadata.get("workspace_id"), mem_b.metadata.get("product_id")))

    # 5. Generic Workflow Compilation and Execution
    def test_generic_workflow_compilation_and_dag_execution(self) -> None:
        coordinator = Orchestrator(
            policy=self.policy,
            audit=InMemoryAuditLogger(),
            events=InMemoryEventBus(),
            memory=InMemoryMemoryStore(),
            queue=InMemoryTaskQueue(),
        )
        coordinator.register_agent(
            AgentDescriptor(agent_id="mock-res", role=AgentRole.RESEARCH, capabilities=frozenset({Capability.LLM_ROUTE.value})),
            MockAgentHandler(),
        )
        coordinator.register_agent(
            AgentDescriptor(agent_id="mock-dev", role=AgentRole.DEVELOPER, capabilities=frozenset({Capability.GITHUB_COMMIT.value})),
            MockAgentHandler(),
        )

        step1 = WorkflowStep(
            step_id="step-research",
            name="Research Requirements",
            agent_role=AgentRole.RESEARCH,
            capability=Capability.LLM_ROUTE,
            inputs={"query": "OAuth architecture"},
        )
        step2 = WorkflowStep(
            step_id="step-implement",
            name="Implement Feature",
            agent_role=AgentRole.DEVELOPER,
            capability=Capability.GITHUB_COMMIT,
            inputs={"diff": "..."},
            depends_on=("step-research",),
        )

        workflow = WorkflowDefinition(
            workflow_id="wf-feat-dev",
            product_id="saas_builder",
            name="Feature Development Pipeline",
            steps=(step1, step2),
            trigger=WorkflowTrigger(trigger_type=WorkflowTriggerType.MANUAL),
        )

        engine = WorkflowEngine(coordinator)
        plan = engine.compile_to_plan(workflow, workspace_id="ws-client-b")

        self.assertEqual(len(plan.tasks), 2)
        t_res = next(t for t in plan.tasks if t.role == AgentRole.RESEARCH)
        t_dev = next(t for t in plan.tasks if t.role == AgentRole.DEVELOPER)

        self.assertEqual(t_res.product_id, "saas_builder")
        self.assertEqual(t_res.workspace_id, "ws-client-b")
        self.assertEqual(len(plan.dependencies), 1)
        self.assertEqual(plan.dependencies[0].depends_on_task_id, t_res.task_id)

    # 6. Trend Intelligence Product Integration
    def test_trend_intelligence_product_module_integration(self) -> None:
        tip = TrendIntelligenceProduct()
        prod = tip.to_product()

        self.assertEqual(prod.product_id, "trend_intelligence")
        self.assertEqual(prod.name, "Trend Intelligence")
        self.assertIn(Capability.TREND_READ, prod.capabilities)
        self.assertIn(Capability.NOTIFICATION_SEND, prod.capabilities)
        self.assertEqual(prod.status, ProductStatus.ACTIVE)

    # 7. Control Plane Product and Workspace Commands
    def test_control_plane_product_and_workspace_commands(self) -> None:
        # List products
        prods = self.cp.list_products(actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertTrue(any(p["product_id"] == "trend_intelligence" for p in prods))

        # Pause product
        pause_res = self.cp.pause_product("trend_intelligence", actor_id="admin-1", actor_role=AgentRole.ADMIN, reason="Maintenance")
        self.assertEqual(pause_res["status"], "succeeded")
        self.assertEqual(pause_res["product_status"], "paused")

        # Resume product
        resume_res = self.cp.resume_product("trend_intelligence", actor_id="admin-1", actor_role=AgentRole.ADMIN, reason="Maintenance complete")
        self.assertEqual(resume_res["status"], "succeeded")
        self.assertEqual(resume_res["product_status"], "active")

        # Create and list workspaces
        ws_res = self.cp.create_workspace("ws-alpha", "Alpha Workspace", "trend_intelligence", actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertEqual(ws_res["status"], "succeeded")

        workspaces = self.cp.list_workspaces(actor_id="admin-1", actor_role=AgentRole.ADMIN)
        self.assertTrue(any(w["workspace_id"] == "ws-alpha" for w in workspaces))

    # 8. Capability-Based Policy Bounding for Products
    def test_product_management_requires_admin_or_operator(self) -> None:
        # Research agent denied product management
        with self.assertRaises(PermissionError):
            self.cp.pause_product("trend_intelligence", actor_id="researcher-1", actor_role=AgentRole.RESEARCH)

        # Developer agent denied workspace creation
        with self.assertRaises(PermissionError):
            self.cp.create_workspace("ws-bad", "Bad", "trend_intelligence", actor_id="dev-1", actor_role=AgentRole.DEVELOPER)


if __name__ == "__main__":
    unittest.main()
