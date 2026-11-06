"""Agent Console lifecycle services.

Thin coordination over existing systems: supervised execution
through AgentExecutor, task investigation/planning adapters,
work-memo generation, verification integration, bounded
correction, and human review. No execution engine, evaluator,
tool registry, or project-authorization logic is duplicated here.
"""

from app.ai.lifecycle.controller import lifecycle_controller
from app.ai.lifecycle.correction import correction_controller
from app.ai.lifecycle.reviews import review_service

__all__ = [
    "correction_controller",
    "lifecycle_controller",
    "review_service",
]
