from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.ad_directory import (
    DirectoryError,
    DirectoryRecord,
    DirectoryUnavailable,
    PasswordPolicyRejected,
    TargetNotFound,
    get_directory,
)
from app.audit import append_audit_event
from app.auth import require_access
from app.config import get_settings
from app.database import SessionLocal
from app.models import AdOperation, AuthSession

settings = get_settings()
router = APIRouter(prefix="/api/v1/ad", tags=["active-directory"])

HelpdeskAction = Literal["reset_password", "unlock", "enable"]
HelpdeskOutcome = Literal["succeeded", "failed", "rejected"]


class DirectoryObject(BaseModel):
    id: str
    parent_id: str | None
    object_type: Literal["ou", "user", "computer"]
    name: str
    distinguished_name: str
    account_locked: bool | None = None
    enabled: bool | None = None
    last_logon_at: datetime | None = None


class DirectoryObjectPage(BaseModel):
    items: list[DirectoryObject]
    next_cursor: str | None


class DirectorySummary(BaseModel):
    ous: int
    users: int
    computers: int
    locked_users: int


class HelpdeskOperationRequest(BaseModel):
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ResetPasswordRequest(HelpdeskOperationRequest):
    new_password: SecretStr

    @field_validator("new_password")
    @classmethod
    def reject_implausible_length(cls, value: SecretStr) -> SecretStr:
        if not 12 <= len(value.get_secret_value()) <= 256:
            raise ValueError("Password length is out of range")
        return value


class MoveRequest(BaseModel):
    destination_id: str = Field(min_length=1, max_length=64)
    expected_dn: str = Field(min_length=1, max_length=512)
    request_key: str = Field(min_length=8, max_length=64)


class MoveResult(BaseModel):
    operation_id: str
    target_id: str
    action: Literal["move"] = "move"
    outcome: HelpdeskOutcome
    detail_code: str | None
    new_distinguished_name: str
    deduplicated: bool


class HelpdeskOperationResult(BaseModel):
    operation_id: str
    target_id: str
    action: HelpdeskAction
    outcome: HelpdeskOutcome
    detail_code: str | None = None
    deduplicated: bool = False


def _decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        decoded = urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")
        offset = int(decoded)
    except (UnicodeError, ValueError, Base64Error) as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor") from error
    if offset < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor")
    return offset


def _encode_cursor(offset: int) -> str:
    return urlsafe_b64encode(str(offset).encode("ascii")).decode("ascii")


def _summarize(record: DirectoryRecord) -> DirectoryObject:
    return DirectoryObject(
        id=record.id,
        parent_id=record.parent_id,
        object_type=record.object_type,
        name=record.name,
        distinguished_name=record.distinguished_name,
        account_locked=record.account_locked,
        enabled=record.enabled if record.object_type == "user" else None,
        last_logon_at=record.last_logon_at if record.object_type == "user" else None,
    )


def _load_target(target_id: str) -> DirectoryRecord:
    try:
        return get_directory().get(target_id)
    except TargetNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except DirectoryUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error


def _require_in_scope(actor: AuthSession, record: DirectoryRecord) -> None:
    if record.scope is None or record.scope not in actor.scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target is outside assigned scope",
        )


def _record_rejection(actor: AuthSession, action: str, record: DirectoryRecord, correlation_id: str) -> None:
    try:
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_user",
            target_id=record.id,
            outcome="rejected",
            correlation_id=correlation_id,
            details={"reason": "out_of_scope"},
        )
    except SQLAlchemyError:
        # The caller is already denied; a failed audit insert must not grant access.
        pass


def _existing_operation(request_key: str) -> AdOperation | None:
    with SessionLocal() as database:
        return database.query(AdOperation).filter(AdOperation.request_key == request_key).one_or_none()


def _replay(existing: AdOperation, actor: AuthSession, action: HelpdeskAction, target_id: str) -> HelpdeskOperationResult:
    if (existing.actor_subject, existing.action, existing.target_id) != (actor.subject, action, target_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Request key already used for a different operation",
        )
    if existing.outcome == "intent_recorded":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Operation outcome is unresolved; review required",
        )
    append_audit_event(
        actor=actor,
        action=action,
        target_type="ad_user",
        target_id=target_id,
        outcome="duplicate_ignored",
        correlation_id=existing.id,
    )
    return HelpdeskOperationResult(
        operation_id=existing.id,
        target_id=existing.target_id,
        action=action,
        outcome=existing.outcome,
        detail_code=existing.detail_code,
        deduplicated=True,
    )


def _finish_operation(operation_id: str, outcome: HelpdeskOutcome, detail_code: str | None) -> None:
    with SessionLocal() as database:
        operation = database.get(AdOperation, operation_id)
        if operation is not None:
            operation.outcome = outcome
            operation.detail_code = detail_code
            operation.updated_at = datetime.now(timezone.utc)
            database.commit()


def _execute_helpdesk_action(
    *,
    actor: AuthSession,
    action: HelpdeskAction,
    target_id: str,
    request_key: str,
    mutate: Callable[[DirectoryRecord], str | None],
) -> HelpdeskOperationResult:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )

    record = _load_target(target_id)
    if record.object_type != "user":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Directory object is not a user account",
        )

    if record.scope is None or record.scope not in actor.scopes:
        _record_rejection(actor, action, record, str(uuid4()))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target is outside assigned scope",
        )

    if existing := _existing_operation(request_key):
        return _replay(existing, actor, action, target_id)

    operation = AdOperation(
        id=str(uuid4()),
        request_key=request_key,
        actor_subject=actor.subject,
        action=action,
        target_id=record.id,
        target_dn=record.distinguished_name,
        outcome="intent_recorded",
    )
    try:
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_user",
            target_id=record.id,
            outcome="intent_recorded",
            correlation_id=operation.id,
        )
    except SQLAlchemyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit storage unavailable",
        ) from error

    with SessionLocal() as database:
        database.add(operation)
        try:
            database.commit()
        except IntegrityError:
            database.rollback()
            if existing := _existing_operation(request_key):
                return _replay(existing, actor, action, target_id)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Request key already used for a different operation",
            ) from None

    try:
        detail_code = mutate(record)
    except PasswordPolicyRejected as error:
        _finish_operation(operation.id, "rejected", "password_policy")
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_user",
            target_id=record.id,
            outcome="rejected",
            correlation_id=operation.id,
            details={"reason": "password_policy"},
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    except TargetNotFound as error:
        _finish_operation(operation.id, "rejected", "target_not_found")
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_user",
            target_id=record.id,
            outcome="rejected",
            correlation_id=operation.id,
            details={"reason": "target_not_found"},
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except DirectoryUnavailable as error:
        _finish_operation(operation.id, "failed", "directory_unavailable")
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_user",
            target_id=record.id,
            outcome="failed",
            correlation_id=operation.id,
            details={"reason": "directory_unavailable"},
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    except DirectoryError as error:
        _finish_operation(operation.id, "failed", "directory_error")
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_user",
            target_id=record.id,
            outcome="failed",
            correlation_id=operation.id,
            details={"reason": "directory_error"},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Directory operation failed",
        ) from error

    _finish_operation(operation.id, "succeeded", detail_code)
    append_audit_event(
        actor=actor,
        action=action,
        target_type="ad_user",
        target_id=record.id,
        outcome="succeeded",
        correlation_id=operation.id,
        details={"detail_code": detail_code} if detail_code else None,
    )
    return HelpdeskOperationResult(
        operation_id=operation.id,
        target_id=record.id,
        action=action,
        outcome="succeeded",
        detail_code=detail_code,
    )


@router.get("/objects", response_model=DirectoryObjectPage)
def list_directory_objects(
    parent_id: str | None = Query(default=None, max_length=64),
    cursor: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=100),
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectoryObjectPage:
    try:
        children = get_directory().list_children(parent_id)
    except DirectoryUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    visible = [
        record
        for record in children
        if record.scope is None or record.scope in actor.scopes
    ]
    offset = _decode_cursor(cursor)
    page = visible[offset : offset + limit]
    next_offset = offset + len(page)
    next_cursor = _encode_cursor(next_offset) if next_offset < len(visible) else None
    return DirectoryObjectPage(items=[_summarize(record) for record in page], next_cursor=next_cursor)


@router.get("/summary", response_model=DirectorySummary)
def summarize_directory(
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectorySummary:
    try:
        counts = get_directory().summary(set(actor.scopes))
    except DirectoryUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error
    return DirectorySummary(
        ous=counts.ous,
        users=counts.users,
        computers=counts.computers,
        locked_users=counts.locked_users,
    )


@router.post("/users/{target_id}/reset-password", response_model=HelpdeskOperationResult)
def reset_user_password(
    target_id: str,
    request: ResetPasswordRequest,
    actor: AuthSession = Depends(require_access("ad.user.reset")),
) -> HelpdeskOperationResult:
    password = request.new_password.get_secret_value()
    try:
        return _execute_helpdesk_action(
            actor=actor,
            action="reset_password",
            target_id=target_id,
            request_key=request.request_key,
            mutate=lambda record: get_directory().reset_password(record, password),
        )
    finally:
        del password


@router.post("/users/{target_id}/move", response_model=MoveResult)
def move_user(
    target_id: str,
    payload: MoveRequest,
    actor: AuthSession = Depends(require_access("ad.user.move")),
) -> MoveResult:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )

    directory = get_directory()
    record = _load_target(target_id)
    if record.object_type != "user":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Directory object is not a user account",
        )
    if record.scope is None or record.scope not in actor.scopes:
        _record_rejection(actor, "move", record, str(uuid4()))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target is outside assigned scope",
        )
    if existing := _existing_operation(payload.request_key):
        if (
            existing.actor_subject != actor.subject
            or existing.action != "move"
            or existing.target_id != target_id
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Request key already used for a different operation",
            )
        current = directory.get(target_id)
        return MoveResult(
            operation_id=existing.id,
            target_id=target_id,
            outcome=existing.outcome,
            detail_code=existing.detail_code,
            new_distinguished_name=current.distinguished_name,
            deduplicated=True,
        )

    if record.distinguished_name != payload.expected_dn:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Target changed since review",
        )

    try:
        destination = directory.get(payload.destination_id)
    except TargetNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Destination OU not found"
        ) from error
    if destination.object_type != "ou":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Destination is not an organizational unit",
        )
    if destination.scope is None or destination.scope not in actor.scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Destination is outside assigned scope",
        )
    if destination.id == record.parent_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Target is already in that OU",
        )

    operation = AdOperation(
        id=str(uuid4()),
        request_key=payload.request_key,
        actor_subject=actor.subject,
        action="move",
        target_id=record.id,
        target_dn=record.distinguished_name,
        outcome="intent_recorded",
    )
    append_audit_event(
        actor=actor,
        action="move",
        target_type="ad_user",
        target_id=record.id,
        outcome="intent_recorded",
        correlation_id=operation.id,
        details={"destination": destination.distinguished_name},
    )
    with SessionLocal() as database:
        database.add(operation)
        try:
            database.commit()
        except IntegrityError:
            database.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Request key already used for a different operation",
            ) from None

    try:
        moved = directory.move(record, destination.distinguished_name)
    except TargetNotFound as error:
        _finish_operation(operation.id, "rejected", "destination_not_found")
        append_audit_event(
            actor=actor,
            action="move",
            target_type="ad_user",
            target_id=record.id,
            outcome="rejected",
            correlation_id=operation.id,
            details={"reason": "destination_not_found"},
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except DirectoryError as error:
        _finish_operation(operation.id, "failed", "directory_error")
        append_audit_event(
            actor=actor,
            action="move",
            target_type="ad_user",
            target_id=record.id,
            outcome="failed",
            correlation_id=operation.id,
            details={"reason": "directory_error"},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Directory operation failed"
        ) from error

    _finish_operation(operation.id, "succeeded", None)
    append_audit_event(
        actor=actor,
        action="move",
        target_type="ad_user",
        target_id=record.id,
        outcome="succeeded",
        correlation_id=operation.id,
        details={"destination": destination.distinguished_name},
    )
    return MoveResult(
        operation_id=operation.id,
        target_id=record.id,
        outcome="succeeded",
        detail_code=None,
        new_distinguished_name=moved.distinguished_name,
        deduplicated=False,
    )


@router.post("/users/{target_id}/enable", response_model=HelpdeskOperationResult)
def enable_user(
    target_id: str,
    request: HelpdeskOperationRequest,
    actor: AuthSession = Depends(require_access("ad.user.enable")),
) -> HelpdeskOperationResult:
    def mutate(record: DirectoryRecord) -> str | None:
        changed = get_directory().enable(record)
        return None if changed else "already_enabled"

    return _execute_helpdesk_action(
        actor=actor,
        action="enable",
        target_id=target_id,
        request_key=request.request_key,
        mutate=mutate,
    )


@router.post("/users/{target_id}/unlock", response_model=HelpdeskOperationResult)
def unlock_user(
    target_id: str,
    request: HelpdeskOperationRequest,
    actor: AuthSession = Depends(require_access("ad.user.unlock")),
) -> HelpdeskOperationResult:
    def mutate(record: DirectoryRecord) -> str | None:
        changed = get_directory().unlock(record)
        return None if changed else "already_unlocked"

    return _execute_helpdesk_action(
        actor=actor,
        action="unlock",
        target_id=target_id,
        request_key=request.request_key,
        mutate=mutate,
    )
