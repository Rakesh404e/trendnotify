"""Post-deployment verification and rollback orchestration."""

from __future__ import annotations

import logging
from typing import Any

from orchestrator.security.audit import AuditLogger
from orchestrator.security.capabilities import Capability

logger = logging.getLogger(__name__)


class PostDeploymentVerifier:
    """Verifies operational health post-deployment and triggers rollback on regression."""

    def __init__(
        self,
        deployment_engine: Any = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.deployment_engine = deployment_engine
        self.audit_logger = audit_logger

    def verify_and_remediate(
        self,
        deployment_record: Any,
        health_check: Any,
        actor_id: str = "operator-verifier",
    ) -> bool:
        """Verifies deployment success; triggers rollback if health fails."""
        is_healthy = getattr(health_check, "healthy", True)

        if not is_healthy:
            logger.error("Post-deployment verification failed for %s", deployment_record.deployment_id)
            if self.audit_logger:
                self.audit_logger.record(
                    actor_id=actor_id,
                    action="operator.verification_failed",
                    result="failed",
                    capability=Capability.DEPLOYMENT_ROLLBACK,
                    metadata={"deployment_id": deployment_record.deployment_id},
                )

            # Trigger automated rollback if engine supports it
            if self.deployment_engine and hasattr(self.deployment_engine, "rollback"):
                self.deployment_engine.rollback(deployment_record)
            return False

        if self.audit_logger:
            self.audit_logger.record(
                actor_id=actor_id,
                action="operator.verification_succeeded",
                result="verified",
                capability=Capability.DEPLOYMENT_EXECUTE,
                metadata={"deployment_id": deployment_record.deployment_id},
            )
        return True
