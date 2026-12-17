from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_company_role
from app.db.models import (
    AgentExecution,
    AgentExecutionEvent,
    AuditLog,
    Company,
    CompanyDocument,
    CompanyRole,
    Conversation,
    ConversationMessage,
    User,
    new_id,
    utc_now,
)
from app.db.session import get_db
from app.schemas.conversations import (
    AgentExecutionControlRequest,
    AgentExecutionEventRead,
    AgentExecutionRead,
    AgentExecutionStartRead,
    ConversationCreate,
    ConversationMessageCreate,
    ConversationMessageRead,
    ConversationRead,
    ConversationUpdate,
)
from app.services.agent_runtime import (
    mark_stale_execution_interrupted,
    record_execution_event,
    run_agent_execution,
)

router = APIRouter(tags=["conversations"])
READ_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor, CompanyRole.viewer}
WRITE_ROLES = {CompanyRole.owner, CompanyRole.admin, CompanyRole.editor}


def _company(db: Session, company_id: str, user: User, *, write: bool = False) -> Company:
    require_company_role(db, company_id, user.id, WRITE_ROLES if write else READ_ROLES)
    company = db.get(Company, company_id)
    if company is None or company.is_archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Company not found")
    return company


def _conversation(db: Session, company_id: str, conversation_id: str) -> Conversation:
    conversation = (
        db.query(Conversation).filter_by(id=conversation_id, company_id=company_id).one_or_none()
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conversation


def _ensure_no_active_execution(
    db: Session, company_id: str, conversation_id: str, *, exclude_id: str | None = None
) -> None:
    query = db.query(AgentExecution.id).filter(
        AgentExecution.company_id == company_id,
        AgentExecution.conversation_id == conversation_id,
        AgentExecution.status.in_(["queued", "running", "paused", "awaiting_user"]),
    )
    if exclude_id:
        query = query.filter(AgentExecution.id != exclude_id)
    if query.first() is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Continue or cancel the active task before starting another."
        )


def _conversation_read(db: Session, conversation: Conversation) -> ConversationRead:
    latest = (
        db.query(ConversationMessage)
        .filter_by(conversation_id=conversation.id, company_id=conversation.company_id)
        .order_by(ConversationMessage.created_at.desc())
        .first()
    )
    return ConversationRead(
        id=conversation.id,
        company_id=conversation.company_id,
        title=conversation.title,
        archived_at=conversation.archived_at,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        preview=latest.content[:180] if latest else None,
    )


@router.get("/companies/{company_id}/conversations", response_model=list[ConversationRead])
def list_conversations(
    company_id: str,
    include_archived: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationRead]:
    _company(db, company_id, user)
    query = db.query(Conversation).filter_by(company_id=company_id)
    if not include_archived:
        query = query.filter(Conversation.archived_at.is_(None))
    conversations = query.order_by(Conversation.updated_at.desc()).limit(100).all()
    return [_conversation_read(db, conversation) for conversation in conversations]


@router.post(
    "/companies/{company_id}/conversations",
    response_model=ConversationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    company_id: str,
    payload: ConversationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationRead:
    _company(db, company_id, user, write=True)
    conversation = Conversation(
        id=new_id(),
        company_id=company_id,
        created_by=user.id,
        title=payload.title,
    )
    db.add(conversation)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="conversation.created",
            resource_type="conversation",
            resource_id=conversation.id,
            details={},
        )
    )
    db.commit()
    db.refresh(conversation)
    return _conversation_read(db, conversation)


@router.patch(
    "/companies/{company_id}/conversations/{conversation_id}",
    response_model=ConversationRead,
)
def update_conversation(
    company_id: str,
    conversation_id: str,
    payload: ConversationUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationRead:
    _company(db, company_id, user, write=True)
    conversation = _conversation(db, company_id, conversation_id)
    if payload.title is not None:
        conversation.title = payload.title
    if payload.archived is not None:
        conversation.archived_at = utc_now() if payload.archived else None
    conversation.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="conversation.updated",
            resource_type="conversation",
            resource_id=conversation.id,
            details={"renamed": payload.title is not None, "archived": payload.archived},
        )
    )
    db.commit()
    db.refresh(conversation)
    return _conversation_read(db, conversation)


@router.delete(
    "/companies/{company_id}/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_conversation(
    company_id: str,
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    _company(db, company_id, user, write=True)
    conversation = _conversation(db, company_id, conversation_id)
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="conversation.deleted",
            resource_type="conversation",
            resource_id=conversation.id,
            details={},
        )
    )
    db.delete(conversation)
    db.commit()


@router.get(
    "/companies/{company_id}/conversations/{conversation_id}/messages",
    response_model=list[ConversationMessageRead],
)
def list_messages(
    company_id: str,
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationMessage]:
    _company(db, company_id, user)
    _conversation(db, company_id, conversation_id)
    rows = (
        db.query(ConversationMessage)
        .filter_by(company_id=company_id, conversation_id=conversation_id)
        .order_by(ConversationMessage.created_at.desc())
        .limit(200)
        .all()
    )
    return list(reversed(rows))


@router.post(
    "/companies/{company_id}/conversations/{conversation_id}/messages",
    response_model=AgentExecutionStartRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def send_message(
    company_id: str,
    conversation_id: str,
    payload: ConversationMessageCreate,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentExecutionStartRead:
    _company(db, company_id, user)
    conversation = _conversation(db, company_id, conversation_id)
    if conversation.archived_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Unarchive this conversation before continuing."
        )
    _ensure_no_active_execution(db, company_id, conversation_id)

    documents: list[CompanyDocument] = []
    if payload.attachment_ids:
        documents = (
            db.query(CompanyDocument)
            .filter(
                CompanyDocument.company_id == company_id,
                CompanyDocument.archived_at.is_(None),
                CompanyDocument.id.in_(set(payload.attachment_ids)),
            )
            .all()
        )
        if len(documents) != len(set(payload.attachment_ids)):
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "An attached document was not found in this company vault.",
            )
    attachment_refs = [
        {
            "id": item.id,
            "filename": item.filename,
            "sha256": item.sha256,
            "category": item.document_type,
        }
        for item in documents
    ]
    had_messages = (
        db.query(ConversationMessage.id)
        .filter_by(company_id=company_id, conversation_id=conversation_id)
        .first()
        is not None
    )
    current = ConversationMessage(
        id=new_id(),
        company_id=company_id,
        conversation_id=conversation_id,
        role="user",
        content=payload.content,
        attachments=attachment_refs,
        details={
            "external_ai_consent": True,
            "browser_context_consent": payload.browser_context_consent,
        },
    )
    db.add(current)
    # Persist the referenced message before the execution row's FK is flushed.
    db.flush()
    if not had_messages and conversation.title == "New conversation":
        conversation.title = payload.content[:72].strip() or "New conversation"
    conversation.updated_at = utc_now()
    db.add(
        AuditLog(
            user_id=user.id,
            company_id=company_id,
            action="conversation.message.sent",
            resource_type="conversation",
            resource_id=conversation.id,
            details={
                "attachment_count": len(attachment_refs),
                "browser_context_consent": payload.browser_context_consent,
            },
        )
    )
    execution = AgentExecution(
        id=new_id(),
        company_id=company_id,
        conversation_id=conversation_id,
        created_by=user.id,
        user_message_id=current.id,
        status="queued",
        plan=[],
        checkpoint={},
        pending_question=None,
    )
    db.add(execution)
    record_execution_event(db, execution, "execution.queued", {"message_id": current.id}, "queued")
    conversation.updated_at = utc_now()
    db.commit()
    db.refresh(current)
    db.refresh(execution)
    background_tasks.add_task(run_agent_execution, execution.id)
    return AgentExecutionStartRead(execution=_execution_read(db, execution), message=current)


def _execution_read(db: Session, execution: AgentExecution) -> AgentExecutionRead:
    events = (
        db.query(AgentExecutionEvent)
        .filter_by(company_id=execution.company_id, execution_id=execution.id)
        .order_by(AgentExecutionEvent.sequence.asc())
        .limit(500)
        .all()
    )
    return AgentExecutionRead(
        id=execution.id,
        company_id=execution.company_id,
        conversation_id=execution.conversation_id,
        user_message_id=execution.user_message_id,
        status=execution.status,
        plan=execution.plan or [],
        pending_question=execution.pending_question,
        pause_requested=execution.pause_requested,
        cancel_requested=execution.cancel_requested,
        attempt_count=execution.attempt_count,
        tool_call_count=execution.tool_call_count,
        input_tokens=execution.input_tokens,
        output_tokens=execution.output_tokens,
        error_code=execution.error_code,
        error_message=execution.error_message,
        heartbeat_at=execution.heartbeat_at,
        started_at=execution.started_at,
        paused_at=execution.paused_at,
        completed_at=execution.completed_at,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
        events=[
            AgentExecutionEventRead(
                id=event.id,
                sequence=event.sequence,
                kind=event.kind,
                status=event.status,
                detail=event.detail or {},
                created_at=event.created_at,
            )
            for event in events
        ],
    )


def _get_execution(
    db: Session, company_id: str, conversation_id: str, execution_id: str
) -> AgentExecution:
    execution = (
        db.query(AgentExecution)
        .filter_by(id=execution_id, company_id=company_id, conversation_id=conversation_id)
        .one_or_none()
    )
    if execution is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent execution not found")
    return execution


@router.get(
    "/companies/{company_id}/conversations/{conversation_id}/executions",
    response_model=list[AgentExecutionRead],
)
def list_executions(
    company_id: str,
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AgentExecutionRead]:
    _company(db, company_id, user)
    _conversation(db, company_id, conversation_id)
    rows = (
        db.query(AgentExecution)
        .filter_by(company_id=company_id, conversation_id=conversation_id)
        .order_by(AgentExecution.created_at.desc())
        .limit(50)
        .all()
    )
    for execution in rows:
        mark_stale_execution_interrupted(db, execution)
    return [_execution_read(db, execution) for execution in rows]


@router.get(
    "/companies/{company_id}/conversations/{conversation_id}/executions/{execution_id}",
    response_model=AgentExecutionRead,
)
def get_execution(
    company_id: str,
    conversation_id: str,
    execution_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentExecutionRead:
    _company(db, company_id, user)
    _conversation(db, company_id, conversation_id)
    execution = _get_execution(db, company_id, conversation_id, execution_id)
    mark_stale_execution_interrupted(db, execution)
    return _execution_read(db, execution)


def _queue_execution(
    db: Session, execution: AgentExecution, background_tasks: BackgroundTasks, event_kind: str
) -> AgentExecutionRead:
    execution.status = "queued"
    execution.pause_requested = False
    execution.cancel_requested = False
    execution.error_code = None
    execution.error_message = None
    execution.completed_at = None
    execution.paused_at = None
    record_execution_event(
        db, execution, event_kind, {"checkpoint_resumed": bool(execution.checkpoint)}, "queued"
    )
    db.commit()
    db.refresh(execution)
    background_tasks.add_task(run_agent_execution, execution.id)
    return _execution_read(db, execution)


@router.post(
    "/companies/{company_id}/conversations/{conversation_id}/executions/{execution_id}/pause",
    response_model=AgentExecutionRead,
)
def pause_execution(
    company_id: str,
    conversation_id: str,
    execution_id: str,
    payload: AgentExecutionControlRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentExecutionRead:
    _company(db, company_id, user, write=True)
    _conversation(db, company_id, conversation_id)
    execution = _get_execution(db, company_id, conversation_id, execution_id)
    if execution.status not in {"queued", "running"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only a queued or running task can be paused."
        )
    execution.pause_requested = True
    record_execution_event(db, execution, "pause.requested", {"reason": payload.reason}, "pending")
    db.commit()
    return _execution_read(db, execution)


@router.post(
    "/companies/{company_id}/conversations/{conversation_id}/executions/{execution_id}/resume",
    response_model=AgentExecutionRead,
)
def resume_execution(
    company_id: str,
    conversation_id: str,
    execution_id: str,
    payload: AgentExecutionControlRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentExecutionRead:
    _company(db, company_id, user, write=True)
    conversation = _conversation(db, company_id, conversation_id)
    execution = _get_execution(db, company_id, conversation_id, execution_id)
    _ensure_no_active_execution(db, company_id, conversation_id, exclude_id=execution.id)
    if execution.status == "awaiting_user":
        if not payload.response:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "A response is required to continue."
            )
        checkpoint = dict(execution.checkpoint or {})
        calls = checkpoint.get("pending_calls") or []
        index = int(checkpoint.get("pending_index", 0))
        if index >= len(calls) or calls[index].get("name") != "request_user_input":
            raise HTTPException(
                status.HTTP_409_CONFLICT, "The saved user question could not be resumed."
            )
        responses = list(checkpoint.get("pending_responses") or [])
        responses.append(
            {
                "functionResponse": {
                    "name": "request_user_input",
                    "response": {"status": "completed", "user_response": payload.response},
                }
            }
        )
        checkpoint["pending_responses"] = responses
        checkpoint["pending_index"] = index + 1
        execution.checkpoint = checkpoint
        execution.pending_question = None
        db.add(
            ConversationMessage(
                id=new_id(),
                company_id=company_id,
                conversation_id=conversation_id,
                role="user",
                content=payload.response,
                attachments=[],
                details={"agent_execution_response": execution.id},
            )
        )
        conversation.updated_at = utc_now()
    elif execution.status not in {"paused", "interrupted"}:
        raise HTTPException(status.HTTP_409_CONFLICT, "This task is not waiting to be resumed.")
    return _queue_execution(db, execution, background_tasks, "execution.resumed")


@router.post(
    "/companies/{company_id}/conversations/{conversation_id}/executions/{execution_id}/cancel",
    response_model=AgentExecutionRead,
)
def cancel_execution(
    company_id: str,
    conversation_id: str,
    execution_id: str,
    payload: AgentExecutionControlRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentExecutionRead:
    _company(db, company_id, user, write=True)
    _conversation(db, company_id, conversation_id)
    execution = _get_execution(db, company_id, conversation_id, execution_id)
    if execution.status in {"queued", "running"}:
        execution.cancel_requested = True
        record_execution_event(
            db, execution, "cancel.requested", {"reason": payload.reason}, "pending"
        )
    elif execution.status in {"paused", "awaiting_user", "interrupted"}:
        execution.status = "cancelled"
        execution.pending_question = None
        execution.pause_requested = False
        execution.cancel_requested = False
        execution.error_code = None
        execution.error_message = None
        execution.completed_at = utc_now()
        record_execution_event(
            db, execution, "execution.cancelled", {"reason": payload.reason}, "cancelled"
        )
    else:
        raise HTTPException(status.HTTP_409_CONFLICT, "This task can no longer be cancelled.")
    db.commit()
    return _execution_read(db, execution)


@router.post(
    "/companies/{company_id}/conversations/{conversation_id}/executions/{execution_id}/retry",
    response_model=AgentExecutionRead,
)
def retry_execution(
    company_id: str,
    conversation_id: str,
    execution_id: str,
    payload: AgentExecutionControlRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentExecutionRead:
    _company(db, company_id, user, write=True)
    _conversation(db, company_id, conversation_id)
    execution = _get_execution(db, company_id, conversation_id, execution_id)
    _ensure_no_active_execution(db, company_id, conversation_id, exclude_id=execution.id)
    if execution.status not in {"failed", "interrupted"}:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Only a failed or interrupted task can be retried."
        )
    return _queue_execution(db, execution, background_tasks, "execution.retried")
