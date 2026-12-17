import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    AgentExecution,
    AgentExecutionEvent,
    AuditLog,
    Company,
    Conversation,
    ConversationMessage,
    User,
    new_id,
    utc_now,
)
from app.db.session import SessionLocal
from app.services.chat_agent import (
    AgentAwaitingUser,
    AgentCancelled,
    AgentPaused,
    ChatAgent,
    ChatAgentUnavailable,
)

STALE_EXECUTION_AFTER = timedelta(seconds=120)
logger = logging.getLogger(__name__)


def record_execution_event(
    db: Session,
    execution: AgentExecution,
    kind: str,
    detail: dict[str, Any] | None = None,
    status: str = "completed",
) -> AgentExecutionEvent:
    db.flush()
    db.query(AgentExecution.id).filter_by(id=execution.id).with_for_update().one()
    sequence = (
        db.query(func.max(AgentExecutionEvent.sequence))
        .filter_by(execution_id=execution.id)
        .scalar()
        or 0
    ) + 1
    event = AgentExecutionEvent(
        id=new_id(),
        company_id=execution.company_id,
        execution_id=execution.id,
        sequence=sequence,
        kind=kind,
        status=status,
        detail=detail or {},
    )
    db.add(event)
    return event


def mark_stale_execution_interrupted(db: Session, execution: AgentExecution) -> bool:
    if execution.status not in {"queued", "running"}:
        return False
    heartbeat = execution.heartbeat_at or execution.started_at or execution.updated_at
    if heartbeat.tzinfo is None:
        heartbeat = heartbeat.replace(tzinfo=UTC)
    if datetime.now(UTC) - heartbeat <= STALE_EXECUTION_AFTER:
        return False
    execution.pause_requested = False
    if execution.cancel_requested:
        execution.status = "cancelled"
        execution.cancel_requested = False
        execution.completed_at = utc_now()
        record_execution_event(
            db,
            execution,
            "execution.cancelled",
            {"worker_interrupted": True},
            "cancelled",
        )
    else:
        execution.status = "interrupted"
        execution.error_code = "WORKER_INTERRUPTED"
        execution.error_message = (
            "The worker stopped before this task completed. "
            "Resume to continue from its last checkpoint."
        )
        record_execution_event(
            db,
            execution,
            "execution.interrupted",
            {
                "previous_status": execution.status,
                "checkpoint_saved": bool(execution.checkpoint),
            },
            "interrupted",
        )
    db.commit()
    return True


def _assistant_message(
    db: Session,
    execution: AgentExecution,
    content: str,
    details: dict[str, Any],
) -> ConversationMessage:
    message = ConversationMessage(
        id=new_id(),
        company_id=execution.company_id,
        conversation_id=execution.conversation_id,
        role="assistant",
        content=content,
        attachments=[],
        details={**details, "execution_id": execution.id},
    )
    db.add(message)
    return message


def run_agent_execution(execution_id: str) -> None:
    """Run one persisted agent execution; safe to resume from its last checkpoint."""
    db = SessionLocal()
    try:
        execution = db.get(AgentExecution, execution_id)
        if execution is None:
            return
        claimed_at = utc_now()
        claimed = (
            db.query(AgentExecution)
            .filter_by(id=execution_id, status="queued")
            .update(
                {
                    AgentExecution.status: "running",
                    AgentExecution.attempt_count: AgentExecution.attempt_count + 1,
                    AgentExecution.started_at: func.coalesce(AgentExecution.started_at, claimed_at),
                    AgentExecution.heartbeat_at: claimed_at,
                    AgentExecution.error_code: None,
                    AgentExecution.error_message: None,
                },
                synchronize_session=False,
            )
        )
        if claimed != 1:
            db.rollback()
            return
        db.commit()
        execution = db.get(AgentExecution, execution_id)
        if execution is None:
            return
        company = db.get(Company, execution.company_id)
        conversation = db.get(Conversation, execution.conversation_id)
        user = db.get(User, execution.created_by)
        current_message = db.get(ConversationMessage, execution.user_message_id)
        if not all((company, conversation, user, current_message)):
            execution.status = "failed"
            execution.error_code = "EXECUTION_CONTEXT_MISSING"
            execution.error_message = "The conversation context could not be loaded."
            execution.completed_at = utc_now()
            record_execution_event(
                db, execution, "execution.failed", {"code": execution.error_code}, "failed"
            )
            db.commit()
            return
        record_execution_event(
            db, execution, "execution.started", {"attempt": execution.attempt_count}, "running"
        )
        db.commit()
        history = (
            db.query(ConversationMessage)
            .filter(
                ConversationMessage.company_id == execution.company_id,
                ConversationMessage.conversation_id == execution.conversation_id,
                ConversationMessage.id != current_message.id,
                ConversationMessage.created_at < current_message.created_at,
            )
            .order_by(ConversationMessage.created_at.asc())
            .limit(24)
            .all()
        )
        history = [
            message for message in history if message.details.get("execution_id") != execution.id
        ]
        try:
            result = ChatAgent(
                db,
                company=company,
                conversation=conversation,
                user=user,
                settings=get_settings(),
                execution=execution,
            ).run(history=history, current_message=current_message)
        except AgentPaused:
            execution.status = "paused"
            execution.pause_requested = False
            execution.paused_at = utc_now()
            execution.heartbeat_at = utc_now()
            record_execution_event(
                db, execution, "execution.paused", {"checkpoint_saved": True}, "paused"
            )
        except AgentAwaitingUser:
            execution.status = "awaiting_user"
            execution.pause_requested = False
            execution.paused_at = utc_now()
            question = execution.pending_question or {
                "question": "Please provide the requested information."
            }
            _assistant_message(
                db,
                execution,
                question["question"],
                {"status": "awaiting_user", "question": question},
            )
            record_execution_event(
                db,
                execution,
                "execution.awaiting_user",
                {"question": question["question"]},
                "waiting",
            )
        except AgentCancelled:
            execution.status = "cancelled"
            execution.cancel_requested = False
            execution.completed_at = utc_now()
            _assistant_message(db, execution, "This task was cancelled.", {"status": "cancelled"})
            record_execution_event(db, execution, "execution.cancelled", {}, "cancelled")
        except ChatAgentUnavailable as exc:
            execution.status = "failed"
            execution.error_code = "AGENT_UNAVAILABLE"
            execution.error_message = str(exc)
            execution.completed_at = utc_now()
            _assistant_message(db, execution, str(exc), {"status": "failed"})
            record_execution_event(
                db, execution, "execution.failed", {"message": str(exc)}, "failed"
            )
            db.add(
                AuditLog(
                    user_id=user.id,
                    company_id=company.id,
                    action="agent_execution.failed",
                    resource_type="agent_execution",
                    resource_id=execution.id,
                    details={"failure_type": type(exc).__name__},
                )
            )
        else:
            db.refresh(execution, attribute_names=["pause_requested", "cancel_requested"])
            if execution.cancel_requested:
                execution.status = "cancelled"
                execution.cancel_requested = False
                execution.completed_at = utc_now()
                _assistant_message(
                    db, execution, "This task was cancelled.", {"status": "cancelled"}
                )
                record_execution_event(db, execution, "execution.cancelled", {}, "cancelled")
            elif execution.pause_requested:
                execution.status = "paused"
                execution.pause_requested = False
                execution.paused_at = utc_now()
                record_execution_event(
                    db, execution, "execution.paused", {"checkpoint_saved": True}, "paused"
                )
            else:
                activity = []
                for event in (
                    db.query(AgentExecutionEvent)
                    .filter_by(execution_id=execution.id)
                    .filter(AgentExecutionEvent.kind.in_(["tool.completed", "tool.failed"]))
                    .order_by(AgentExecutionEvent.sequence.asc())
                    .all()
                ):
                    activity.append(
                        {
                            "tool": event.detail.get("tool", "tool"),
                            "status": event.detail.get("status", event.status),
                            "summary": event.detail.get("summary", "Completed"),
                        }
                    )
                _assistant_message(
                    db,
                    execution,
                    result["content"],
                    {**result["details"], "activity": activity, "execution_id": execution.id},
                )
                execution.status = "completed"
                execution.completed_at = utc_now()
                execution.heartbeat_at = utc_now()
                conversation.updated_at = utc_now()
                record_execution_event(
                    db,
                    execution,
                    "execution.completed",
                    {"tool_call_count": execution.tool_call_count},
                    "completed",
                )
                db.add(
                    AuditLog(
                        user_id=user.id,
                        company_id=company.id,
                        action="agent_execution.completed",
                        resource_type="agent_execution",
                        resource_id=execution.id,
                        details={
                            "tool_call_count": execution.tool_call_count,
                            "attempt_count": execution.attempt_count,
                        },
                    )
                )
        db.commit()
    except Exception as exc:
        logger.warning(
            "Agent execution %s stopped unexpectedly (%s)",
            execution_id,
            type(exc).__name__,
        )
        db.rollback()
        execution = db.get(AgentExecution, execution_id)
        if execution is not None and execution.status == "running":
            execution.status = "failed"
            execution.error_code = "EXECUTION_ERROR"
            execution.error_message = (
                "The agent stopped unexpectedly. Retry to continue from its last checkpoint."
            )
            execution.completed_at = utc_now()
            record_execution_event(
                db,
                execution,
                "execution.failed",
                {"code": execution.error_code, "failure_type": type(exc).__name__},
                "failed",
            )
            db.commit()
    finally:
        db.close()
