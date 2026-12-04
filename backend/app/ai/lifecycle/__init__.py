"""Agent Console lifecycle services.

Thin coordination over existing systems: supervised execution
through AgentExecutor, task investigation/planning adapters,
work-memo generation, verification integration, bounded
correction, and human review. No execution engine, evaluator,
tool registry, or project-authorization logic is duplicated here.
"""

from app.ai.lifecycle.controller import lifecycle_controller
from app.ai.lifecycle.correction import correction_controller
from app.ai.lifecycle.device_investigation import (
    device_investigation_service,
)
from app.ai.lifecycle.review_proposal import (
    proposal_review_service,
)
from app.ai.lifecycle.reviews import review_service

__all__ = [
    "correction_controller",
    "device_investigation_service",
    "lifecycle_controller",
    "proposal_review_service",
    "review_service",
]
