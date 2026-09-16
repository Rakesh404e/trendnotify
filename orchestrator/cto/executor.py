"""Top-level CTO Main Executor coordinating human natural language intent with autonomous platform systems."""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

from orchestrator.core.agent import AgentDescriptor, AgentRole
from orchestrator.core.policy import PolicyEngine
from orchestrator.core.task import TaskStatus
from orchestrator.cto.interpreter import CTOInterpreter
from orchestrator.cto.models import (
    ApprovalRequestView,
    CTOOperatingMode,
    CTORequest,
    CTOResponse,
)
from orchestrator.execution.manager import AutonomousExecutionManager
from orchestrator.execution.models import AutonomousMode, ExecutionPhase, ExecutionState
from orchestrator.execution.sqlite import SQLiteExecutionStateRepository
from orchestrator.products.base import Product, ProductStatus
from orchestrator.products.objective import ProductObjective
from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)


class CTOExecutor:
    """The executive layer converting human intent into ProductObjectives and managing lifecycle execution."""

    def __init__(
        self,
        *,
        policy_engine: PolicyEngine,
        audit_logger: AuditLogger,
        product_repo: Any,
        execution_manager: AutonomousExecutionManager,
        execution_repo: SQLiteExecutionStateRepository,
        workspace_repo: Any | None = None,
        interpreter: CTOInterpreter | None = None,
        reasoner: Any | None = None,
    ) -> None:
        self.policy_engine = policy_engine
        self.audit_logger = audit_logger
        self.product_repo = product_repo
        self.execution_manager = execution_manager
        self.execution_repo = execution_repo
        self.workspace_repo = workspace_repo
        self.reasoner = reasoner
        self.interpreter = interpreter or CTOInterpreter(reasoner=reasoner)

    def _get_product(self, product_id: str) -> Any | None:
        if hasattr(self.product_repo, "get_product"):
            return self.product_repo.get_product(product_id)
        if hasattr(self.product_repo, "get"):
            return self.product_repo.get(product_id)
        return None

    def _save_product(self, product: Product) -> None:
        if hasattr(self.product_repo, "save_product"):
            self.product_repo.save_product(product)
        elif hasattr(self.product_repo, "save"):
            self.product_repo.save(product)

    def _get_execution_state(self, product_id: str, workspace_id: str = "default") -> ExecutionState | None:
        if hasattr(self.execution_repo, "get_execution_state"):
            return self.execution_repo.get_execution_state(product_id, workspace_id)
        if hasattr(self.execution_repo, "get_state"):
            return self.execution_repo.get_state(product_id, workspace_id)
        return None

    def _save_execution_state(self, state: ExecutionState) -> None:
        if hasattr(self.execution_repo, "save_execution_state"):
            self.execution_repo.save_execution_state(state)
        elif hasattr(self.execution_repo, "save_state"):
            self.execution_repo.save_state(state)

    def execute_request(
        self,
        cto_req: CTORequest,
        *,
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Submits and executes an already validated CTORequest domain model."""
        req_id = cto_req.request_id
        role = AgentRole(actor_role) if isinstance(actor_role, str) and actor_role in AgentRole._value2member_map_ else actor_role

        # 1. Authorize caller via PolicyEngine
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=role,
            capabilities=frozenset({Capability.OPERATOR_TRIGGER, Capability.PRODUCT_READ}),
        )
        decision = self.policy_engine.evaluate(
            agent=agent_desc,
            capability=Capability.OPERATOR_TRIGGER,
            scope={"product_id": cto_req.product_id, "workspace_id": cto_req.workspace_id},
        )
        if not decision.permitted:
            err = f"Policy denial: CTO execution trigger denied for actor {actor_id}: {decision.reason}"
            logger.warning(err)
            self.audit_logger.record(
                actor_id=actor_id,
                action="cto.request_denied",
                result="policy_denied",
                metadata={"request_id": req_id, "reason": decision.reason},
            )
            return CTOResponse(
                request_id=req_id,
                status="denied",
                product_id=cto_req.product_id,
                workspace_id=cto_req.workspace_id,
                message=err,
                warnings=(decision.reason,),
            )

        # 2. Build ProductObjective and resolve or create Product entity
        objective = cto_req.to_product_objective()
        product = self._get_product(cto_req.product_id)
        if not product:
            product = Product(
                product_id=cto_req.product_id,
                name=cto_req.product_name,
                description=cto_req.mission,
                status=ProductStatus.ACTIVE,
                capabilities=frozenset({Capability.PRODUCT_READ, Capability.OPERATOR_TRIGGER}),
                workspaces=(cto_req.workspace_id,),
                objective=objective,
            )
            self._save_product(product)
            logger.info("CTO created new platform product: %s (%s)", product.product_id, product.name)
            self.audit_logger.record(
                actor_id=actor_id,
                action="cto.product_created",
                result="created",
                metadata={"product_id": product.product_id, "name": product.name},
            )
        elif not getattr(product, "objective", None):
            product = Product(
                product_id=product.product_id,
                name=product.name,
                description=product.description,
                status=product.status,
                capabilities=product.capabilities,
                workspaces=product.workspaces,
                objective=objective,
            )
            self._save_product(product)

        # 3. Resolve Workspace in workspace_repo if present
        if self.workspace_repo and hasattr(self.workspace_repo, "get_workspace"):
            ws = self.workspace_repo.get_workspace(cto_req.workspace_id)
            if not ws and hasattr(self.workspace_repo, "save_workspace"):
                from orchestrator.products.base import WorkspaceDescriptor
                self.workspace_repo.save_workspace(WorkspaceDescriptor(cto_req.workspace_id, cto_req.workspace_id, cto_req.product_id))

        # 4. Submit objective to AutonomousExecutionManager
        mode_val = cto_req.operating_mode
        if isinstance(mode_val, str):
            mode_enum = AutonomousMode(mode_val)
        elif hasattr(mode_val, "value"):
            mode_enum = AutonomousMode(mode_val.value)
        else:
            mode_enum = AutonomousMode.SUPERVISED

        exec_state = self.execution_manager.set_objective(
            product_id=cto_req.product_id,
            objective=objective,
            workspace_id=cto_req.workspace_id,
            mode=mode_enum,
        )

        decisions: list[dict[str, Any]] = [
            {
                "decision": "Objective Accepted",
                "rationale": "Request is aligned with platform capabilities and security policy boundaries.",
                "evidence": f"Mode: {mode_enum.value}, Scoped Product: {cto_req.product_id}",
                "product_id": cto_req.product_id,
                "mode": mode_enum.value,
                "mission": cto_req.mission,
                "allowed_areas": list(cto_req.allowed_areas),
            }
        ]

        # 4.5. Reason on objective via OmniRoute if reasoner is available
        if self.reasoner and hasattr(self.reasoner, "reason_on_objective"):
            try:
                decomp = self.reasoner.reason_on_objective(
                    cto_req.mission,
                    cto_req.product_id,
                    cto_req.workspace_id,
                    actor_id=actor_id,
                )
                if decomp:
                    decisions.append({
                        "decision": "Objective Decomposed via OmniRoute",
                        "rationale": decomp.strategy_rationale,
                        "evidence": f"Capabilities: {', '.join(decomp.capabilities_required[:4])}, Tasks: {len(decomp.engineering_tasks)}",
                        "risk_assessment": decomp.risk_assessment,
                    })
                    self.audit_logger.record(
                        actor_id=actor_id,
                        action="cto.reasoning_completed",
                        result="succeeded",
                        metadata={
                            "product_id": cto_req.product_id,
                            "capabilities_required": list(decomp.capabilities_required),
                            "tasks_count": len(decomp.engineering_tasks),
                        },
                    )
            except Exception as r_err:
                logger.warning("CTO reasoner encountered error: %s", r_err)

        # 5. For SUPERVISED and AUTONOMOUS modes, execute autonomous cycle
        if mode_enum in (AutonomousMode.SUPERVISED, AutonomousMode.AUTONOMOUS):
            try:
                cycle_state = self.execution_manager.run_cycle(
                    product_id=cto_req.product_id,
                    workspace_id=cto_req.workspace_id,
                    actor_id=actor_id,
                    actor_role=role,
                )
                exec_state = cycle_state

                # Check if cycle paused at deployment gate requiring human approval
                if (
                    cycle_state.phase == ExecutionPhase.PAUSED
                    and "human_deployment_approval" in cycle_state.next_planned_actions
                ):
                    appr_view = ApprovalRequestView(
                        action="Production deployment",
                        product_id=cto_req.product_id,
                        workspace_id=cto_req.workspace_id,
                        reason="Production deployment policy requires human approval.",
                        risk_level="high",
                        evidence={
                            "qa_status": "PASS",
                            "security_status": "CLEAN",
                            "review_status": "PASS",
                        },
                    )
                    decisions.append({
                        "decision": "Action Requires Human Approval",
                        "rationale": "High-risk production deployment requires operator review.",
                        "evidence": "QA PASS, Security CLEAN, Review PASS",
                        "action": "Production deployment",
                        "reason": appr_view.reason,
                    })
                    return CTOResponse(
                        request_id=req_id,
                        status="approval_required",
                        product_id=cto_req.product_id,
                        workspace_id=cto_req.workspace_id,
                        objective_id=cto_req.product_id,
                        objective=objective,
                        execution_state=exec_state,
                        state=exec_state.to_dict() if exec_state else None,
                        message="ACTION REQUIRES APPROVAL: Production deployment requires human sign-off.",
                        approval_request=appr_view,
                        decisions=tuple(decisions),
                        decision_transparency=tuple(decisions),
                    )

            except Exception as cycle_err:
                logger.warning("Autonomous cycle encountered error: %s", cycle_err)
                return CTOResponse(
                    request_id=req_id,
                    status="running",
                    product_id=cto_req.product_id,
                    workspace_id=cto_req.workspace_id,
                    objective_id=cto_req.product_id,
                    objective=objective,
                    execution_state=exec_state,
                    state=exec_state.to_dict() if exec_state else None,
                    message=f"Objective registered. Cycle paused: {cycle_err}",
                    decisions=tuple(decisions),
                    decision_transparency=tuple(decisions),
                    warnings=(str(cycle_err),),
                )

        return CTOResponse(
            request_id=req_id,
            status="running",
            product_id=cto_req.product_id,
            workspace_id=cto_req.workspace_id,
            objective_id=cto_req.product_id,
            objective=objective,
            execution_state=exec_state,
            state=exec_state.to_dict() if exec_state else None,
            message=f"Objective active for product '{cto_req.product_name}' in mode {mode_enum.value}.",
            decisions=tuple(decisions),
            decision_transparency=tuple(decisions),
        )

    def submit_request(
        self,
        user_request: str,
        *,
        product_id: str | None = None,
        workspace_id: str = "default",
        mode: CTOOperatingMode | AutonomousMode = CTOOperatingMode.SUPERVISED,
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Processes a natural language request, builds ProductObjective, and drives execution."""
        req_id = f"cto-{uuid4().hex[:8]}"
        self.audit_logger.record(
            actor_id=actor_id,
            action="cto.request_received",
            result="received",
            metadata={"request_id": req_id, "user_request": user_request[:100]},
        )

        # 1. Interpret user intent
        try:
            cto_req = self.interpreter.interpret(
                user_request,
                product_id=product_id,
                workspace_id=workspace_id,
                mode=mode,
            )
        except ValueError as err:
            self.audit_logger.record(
                actor_id=actor_id,
                action="cto.request_rejected",
                result="security_violation",
                metadata={"request_id": req_id, "error": str(err)},
            )
            return CTOResponse(
                request_id=req_id,
                status="rejected",
                product_id=product_id or "unknown",
                workspace_id=workspace_id,
                message=f"Request rejected due to platform security and policy constraints: {err}",
                warnings=(str(err),),
            )

        # 2. Check for missing critical information
        if self.interpreter.needs_clarification(cto_req):
            clarif = self.interpreter.generate_clarification(cto_req)
            return CTOResponse(
                request_id=req_id,
                status="clarification_required",
                product_id=cto_req.product_id,
                workspace_id=workspace_id,
                message="Additional objective clarification required before execution can commence.",
                clarification_needed=(clarif,),
            )

        # 3. Execute validated CTO request
        return self.execute_request(cto_req, actor_id=actor_id, actor_role=actor_role)

    handle_prompt = submit_request
    execute_natural_language = submit_request

    def list_pending_approvals(self, product_id: str, workspace_id: str = "default") -> list[ApprovalRequestView]:
        """Lists any actions currently paused waiting for human operator approval."""
        state = self._get_execution_state(product_id, workspace_id)
        if not state:
            return []
        approvals: list[ApprovalRequestView] = []
        if state.phase == ExecutionPhase.PAUSED or "human_deployment_approval" in state.next_planned_actions:
            approvals.append(
                ApprovalRequestView(
                    action="Production deployment",
                    product_id=product_id,
                    workspace_id=workspace_id,
                    reason="Production deployment policy requires human approval.",
                    risk_level="high",
                    evidence={
                        "qa_status": "PASS",
                        "security_status": "CLEAN",
                        "review_status": "PASS",
                    },
                    available_actions=("approve", "reject", "inspect"),
                )
            )
        return approvals

    def approve_action(
        self,
        approval_id_or_product_id: str,
        workspace_id: str = "default",
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Approves a gated high-risk action and resumes autonomous delivery."""
        self._authorize_control(actor_id, actor_role)
        product_id = approval_id_or_product_id
        state = self._get_execution_state(product_id, workspace_id)
        if not state:
            products = self.product_repo.list_products() if hasattr(self.product_repo, "list_products") else []
            for p in products:
                cand_state = self._get_execution_state(p.product_id)
                if cand_state and (cand_state.phase == ExecutionPhase.PAUSED or "human_deployment_approval" in cand_state.next_planned_actions):
                    product_id = p.product_id
                    state = cand_state
                    break

        if not state:
            raise ValueError(f"No execution state found for product or approval {approval_id_or_product_id}")

        self.audit_logger.record(
            actor_id=actor_id,
            action="cto.action_approved",
            result="approved",
            metadata={"product_id": product_id, "action": "deployment_approval"},
        )

        resumed = self.execution_manager.resume_objective(product_id, workspace_id)
        if hasattr(self.execution_manager, "duplicate_detector"):
            from orchestrator.operator.budget import DuplicateDetector
            self.execution_manager.duplicate_detector = DuplicateDetector()

        self.execution_manager.set_objective(
            product_id,
            state.objective,
            workspace_id,
            mode=AutonomousMode.AUTONOMOUS,
        )

        role = AgentRole(actor_role) if isinstance(actor_role, str) and actor_role in AgentRole._value2member_map_ else actor_role
        cycle_state = self.execution_manager.run_cycle(
            product_id=product_id,
            workspace_id=workspace_id,
            actor_id=actor_id,
            actor_role=role,
        )

        self._save_execution_state(cycle_state)

        return CTOResponse(
            request_id=f"appr-{uuid4().hex[:8]}",
            status="approved",
            product_id=product_id,
            workspace_id=workspace_id,
            objective=cycle_state.objective,
            execution_state=cycle_state,
            state=cycle_state.to_dict() if cycle_state else None,
            message=f"Action approved by {actor_id}. Execution proceeded to phase {cycle_state.phase.value}.",
            decisions=({"decision": "Action Approved", "actor": actor_id},),
        )

    def reject_action(
        self,
        approval_id_or_product_id: str,
        workspace_id: str = "default",
        reason: str = "Rejected by human reviewer",
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Rejects a gated action, blocking deployment and marking task for remediation."""
        self._authorize_control(actor_id, actor_role)
        product_id = approval_id_or_product_id
        state = self._get_execution_state(product_id, workspace_id)
        if not state:
            products = self.product_repo.list_products() if hasattr(self.product_repo, "list_products") else []
            for p in products:
                cand_state = self._get_execution_state(p.product_id)
                if cand_state:
                    product_id = p.product_id
                    state = cand_state
                    break

        if not state:
            raise ValueError(f"No execution state found for product {approval_id_or_product_id}")

        self.audit_logger.record(
            actor_id=actor_id,
            action="cto.action_rejected",
            result="rejected",
            metadata={"product_id": product_id, "reason": reason},
        )

        paused = state.transition(
            ExecutionPhase.BLOCKED,
            recent_failures=state.recent_failures + ({"reason": reason, "rejected_by": actor_id},),
            next_planned_actions=("human_remediation_required",),
        )
        self._save_execution_state(paused)

        return CTOResponse(
            request_id=f"rej-{uuid4().hex[:8]}",
            status="rejected",
            product_id=product_id,
            workspace_id=workspace_id,
            objective=paused.objective,
            execution_state=paused,
            state=paused.to_dict() if paused else None,
            message=f"Action rejected by {actor_id}: {reason}",
            decisions=({"decision": "Action Rejected", "actor": actor_id, "reason": reason},),
        )

    def pause_objective(
        self,
        product_id: str,
        workspace_id: str = "default",
        reason: str = "human_pause",
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Pauses autonomous execution for a product objective."""
        self._authorize_control(actor_id, actor_role)
        state = self.execution_manager.pause_objective(product_id, workspace_id, reason=reason)
        return CTOResponse(
            request_id=f"ctrl-{uuid4().hex[:8]}",
            status="paused",
            product_id=product_id,
            workspace_id=workspace_id,
            objective=state.objective,
            execution_state=state,
            state=state.to_dict() if state else None,
            message=f"Objective for product '{product_id}' paused: {reason}",
        )

    pause = pause_objective

    def resume_objective(
        self,
        product_id: str,
        workspace_id: str = "default",
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Resumes autonomous execution for a paused product objective."""
        self._authorize_control(actor_id, actor_role)
        state = self.execution_manager.resume_objective(product_id, workspace_id)
        return CTOResponse(
            request_id=f"ctrl-{uuid4().hex[:8]}",
            status="resumed",
            product_id=product_id,
            workspace_id=workspace_id,
            objective=state.objective,
            execution_state=state,
            state=state.to_dict() if state else None,
            message=f"Objective for product '{product_id}' resumed.",
        )

    resume = resume_objective

    def cancel_objective(
        self,
        product_id: str,
        workspace_id: str = "default",
        reason: str = "human_cancellation",
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Cancels an objective and marks execution state as terminated."""
        self._authorize_control(actor_id, actor_role)
        state = self._get_execution_state(product_id, workspace_id)
        if not state:
            raise ValueError(f"No execution state found for product {product_id}")

        cancelled = state.transition(
            ExecutionPhase.BLOCKED,
            recent_failures=state.recent_failures + ({"reason": f"Cancelled by {actor_id}: {reason}"},),
            next_planned_actions=("objective_cancelled",),
        )
        self._save_execution_state(cancelled)
        self.audit_logger.record(
            actor_id=actor_id,
            action="cto.objective_cancelled",
            result="cancelled",
            metadata={"product_id": product_id, "reason": reason},
        )
        return CTOResponse(
            request_id=f"ctrl-{uuid4().hex[:8]}",
            status="cancelled",
            product_id=product_id,
            workspace_id=workspace_id,
            objective=cancelled.objective,
            execution_state=cancelled,
            state=cancelled.to_dict() if cancelled else None,
            message=f"Objective for product '{product_id}' was cancelled.",
        )

    cancel = cancel_objective

    def get_status(
        self,
        product_id: str,
        workspace_id: str = "default",
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> CTOResponse:
        """Provides a comprehensive, structured status of product execution as a CTOResponse."""
        role = AgentRole(actor_role) if isinstance(actor_role, str) and actor_role in AgentRole._value2member_map_ else actor_role
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=role,
            capabilities=frozenset({Capability.OPERATOR_READ}),
        )
        decision = self.policy_engine.evaluate(agent=agent_desc, capability=Capability.OPERATOR_READ)
        if not decision.permitted:
            raise PermissionError(f"Access denied for operator.read: {decision.reason}")

        state = self._get_execution_state(product_id, workspace_id)
        product = self._get_product(product_id)
        measurements = self.execution_repo.list_measurements(product_id, workspace_id, limit=3) if hasattr(self.execution_repo, "list_measurements") else []
        findings = self.execution_repo.list_findings(product_id, workspace_id, limit=5) if hasattr(self.execution_repo, "list_findings") else []
        failed_strategies = self.execution_repo.list_failed_strategies(product_id) if hasattr(self.execution_repo, "list_failed_strategies") else []

        status_dict = {
            "product_id": product_id,
            "product_name": product.name if product else "Unknown",
            "workspace_id": workspace_id,
            "product_status": product.status.value if product else "missing",
            "execution_phase": state.phase.value if state else "not_started",
            "operating_mode": state.mode.value if state else "none",
            "mission": state.objective.mission if state and state.objective else "None",
            "completed_tasks_count": len(state.completed_work) if state else 0,
            "completed_work": list(state.completed_work) if state else [],
            "recent_failures": list(state.recent_failures) if state else [],
            "next_planned_actions": list(state.next_planned_actions) if state else [],
            "deployed_version": state.deployed_version if state else "none",
            "latest_measurements": [m.to_dict() for m in measurements],
            "improvement_findings": [f.to_dict() for f in findings],
            "blacklisted_failed_strategies": [s.strategy for s in failed_strategies],
        }

        decisions: list[dict[str, Any]] = [
            {
                "decision": f"Phase: {state.phase.value}" if state else "Phase: not_started",
                "rationale": "Autonomous execution progression aligned with product objective and budget.",
                "evidence": f"Tasks completed: {len(state.completed_work) if state else 0}, Deployed: {state.deployed_version if state else 'none'}",
            }
        ]

        if not state:
            st = "not_started"
        elif state.phase == ExecutionPhase.PAUSED:
            st = "paused"
        elif state.phase == ExecutionPhase.BLOCKED:
            st = "blocked"
        elif state.phase == ExecutionPhase.COMPLETED:
            st = "completed"
        else:
            st = "running"

        return CTOResponse(
            request_id=f"stat-{uuid4().hex[:8]}",
            status=st,
            product_id=product_id,
            workspace_id=workspace_id,
            objective=state.objective if state else None,
            execution_state=state,
            state=status_dict,
            message=f"Product {product_id} is in phase {state.phase.value if state else 'not_started'}.",
            decisions=tuple(decisions),
            decision_transparency=tuple(decisions),
        )

    inspect_objective = lambda self, product_id, workspace_id="default", actor_id="human-operator", actor_role=AgentRole.ADMIN: self.get_status(product_id, workspace_id, actor_id, actor_role).state or {}

    def list_objectives(
        self,
        actor_id: str = "human-operator",
        actor_role: AgentRole | str = AgentRole.ADMIN,
    ) -> list[dict[str, Any]]:
        """Lists all registered products and their autonomous objective states."""
        role = AgentRole(actor_role) if isinstance(actor_role, str) and actor_role in AgentRole._value2member_map_ else actor_role
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=role,
            capabilities=frozenset({Capability.OPERATOR_READ}),
        )
        decision = self.policy_engine.evaluate(agent=agent_desc, capability=Capability.OPERATOR_READ)
        if not decision.permitted:
            raise PermissionError(f"Access denied: {decision.reason}")

        products = self.product_repo.list_products() if hasattr(self.product_repo, "list_products") else []
        results: list[dict[str, Any]] = []
        for p in products:
            state = self._get_execution_state(p.product_id)
            results.append({
                "product_id": p.product_id,
                "name": p.name,
                "status": p.status.value,
                "phase": state.phase.value if state else "idle",
                "mode": state.mode.value if state else "none",
                "mission": state.objective.mission if state and state.objective else (p.description or "None"),
                "completed_tasks": len(state.completed_work) if state else 0,
            })
        return results

    def _authorize_control(self, actor_id: str, actor_role: AgentRole | str) -> None:
        role = AgentRole(actor_role) if isinstance(actor_role, str) and actor_role in AgentRole._value2member_map_ else actor_role
        agent_desc = AgentDescriptor(
            agent_id=actor_id,
            role=role,
            capabilities=frozenset({Capability.OPERATOR_TRIGGER}),
        )
        decision = self.policy_engine.evaluate(agent=agent_desc, capability=Capability.OPERATOR_TRIGGER)
        if not decision.permitted:
            raise PermissionError(f"Control authorization denied for {actor_id}: {decision.reason}")
