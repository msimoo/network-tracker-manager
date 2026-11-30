from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from collections.abc import Callable
import csv
from datetime import datetime, timezone
import io
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.ad_directory import (
    ACCOUNT_TYPES,
    DirectoryError,
    DirectoryRecord,
    DirectoryUnavailable,
    NewUser,
    ObjectExists,
    PasswordPolicyRejected,
    SearchType,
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

HelpdeskAction = Literal[
    "reset_password",
    "unlock",
    "enable",
    "disable",
    "force_password_change",
    "computer_enable",
    "computer_disable",
]
HelpdeskOutcome = Literal["succeeded", "failed", "rejected"]


class DirectoryObject(BaseModel):
    id: str
    parent_id: str | None
    object_type: Literal["ou", "user", "computer", "group"]
    name: str
    distinguished_name: str
    account_locked: bool | None = None
    enabled: bool | None = None
    last_logon_at: datetime | None = None
    sam_account_name: str | None = None
    dns_host_name: str | None = None
    protected: bool | None = None
    title: str | None = None
    department: str | None = None
    telephone_number: str | None = None
    allowed_workstations: str | None = None
    account_expires_at: datetime | None = None
    must_change_password: bool | None = None


class ExpirationRequest(BaseModel):
    expires_at: datetime | None = None


class UserProfileUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=128)
    department: str | None = Field(default=None, max_length=128)
    telephone_number: str | None = Field(default=None, max_length=64)
    allowed_workstations: str | None = Field(
        default=None, max_length=512, pattern=r"^[A-Za-z0-9,._-]*$"
    )


class BulkImportRequest(BaseModel):
    parent_ou_id: str = Field(min_length=1, max_length=64)
    csv_text: str = Field(min_length=1, max_length=100_000)
    dry_run: bool = True


class BulkImportRowResult(BaseModel):
    row: int
    sam_account_name: str
    display_name: str
    status: Literal["valid", "created", "rejected", "failed"]
    detail: str | None = None


class BulkImportResponse(BaseModel):
    dry_run: bool
    total: int
    succeeded: int
    rejected: int
    rows: list[BulkImportRowResult]


class CreateContainerRequest(BaseModel):
    parent_ou_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9 ._&-]+$")


class LapsRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=255)


class LapsResponse(BaseModel):
    computer_id: str
    computer_name: str
    account_name: str
    password: str
    expires_at: datetime | None = None


class CreateUserRequest(BaseModel):
    parent_ou_id: str = Field(min_length=1, max_length=64)
    given_name: str = Field(min_length=1, max_length=64)
    surname: str = Field(min_length=1, max_length=64)
    sam_account_name: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9._-]+$")
    display_name: str | None = Field(default=None, max_length=128)
    password: SecretStr
    enabled: bool = True
    must_change_password: bool = True
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("password")
    @classmethod
    def reject_implausible_length(cls, value: SecretStr) -> SecretStr:
        if not 12 <= len(value.get_secret_value()) <= 256:
            raise ValueError("Password length is out of range")
        return value


class GroupMembershipRequest(BaseModel):
    member_id: str = Field(min_length=1, max_length=64)
    request_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class GroupMembershipResult(BaseModel):
    operation_id: str
    group_id: str
    member_id: str
    action: Literal["group_add_member", "group_remove_member"]
    outcome: HelpdeskOutcome
    detail_code: str | None = None
    deduplicated: bool = False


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


def _protected_group_names() -> set[str]:
    return {name.strip().lower() for name in settings.ad_protected_groups if name.strip()}


def _is_protected_group(record: DirectoryRecord) -> bool:
    if record.object_type != "group":
        return False
    protected = _protected_group_names()
    return (
        record.name.strip().lower() in protected
        or (record.sam_account_name or "").strip().lower() in protected
    )


def _is_protected_account(record: DirectoryRecord) -> str | None:
    if record.protected_reason:
        return record.protected_reason
    protected = {name.strip().lower() for name in settings.ad_protected_accounts if name.strip()}
    if record.name.strip().lower() in protected or (record.sam_account_name or "").strip().lower() in protected:
        return "explicitly_protected"
    return None


def _summarize(record: DirectoryRecord) -> DirectoryObject:
    return DirectoryObject(
        id=record.id,
        parent_id=record.parent_id,
        object_type=record.object_type,
        name=record.name,
        distinguished_name=record.distinguished_name,
        account_locked=record.account_locked,
        enabled=record.enabled if record.object_type in ACCOUNT_TYPES else None,
        last_logon_at=record.last_logon_at if record.object_type == "user" else None,
        sam_account_name=record.sam_account_name,
        dns_host_name=record.dns_host_name,
        protected=_is_protected_group(record) if record.object_type == "group" else None,
        title=record.title,
        department=record.department,
        telephone_number=record.telephone_number,
        allowed_workstations=record.allowed_workstations,
        account_expires_at=record.account_expires_at if record.object_type == "user" else None,
        must_change_password=record.must_change_password if record.object_type == "user" else None,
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
    expected_type: Literal["user", "computer"] = "user",
) -> HelpdeskOperationResult:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )

    record = _load_target(target_id)
    if record.object_type != expected_type:
        detail = (
            "Directory object is not a user account"
            if expected_type == "user"
            else "Directory object is not a computer account"
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)

    target_type = "ad_user" if expected_type == "user" else "ad_computer"

    if record.scope is None or record.scope not in actor.scopes:
        _record_rejection(actor, action, record, str(uuid4()))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target is outside assigned scope",
        )

    if action == "disable":
        reason = _is_protected_account(record)
        if reason is not None:
            append_audit_event(
                actor=actor,
                action=action,
                target_type=target_type,
                target_id=record.id,
                outcome="rejected",
                correlation_id=str(uuid4()),
                details={"reason": reason},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Protected account cannot be disabled from the console",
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
            target_type=target_type,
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
            target_type=target_type,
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
            target_type=target_type,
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
            target_type=target_type,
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
            target_type=target_type,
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
        target_type=target_type,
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


@router.post("/users/{target_id}/disable", response_model=HelpdeskOperationResult)
def disable_user(
    target_id: str,
    request: HelpdeskOperationRequest,
    actor: AuthSession = Depends(require_access("ad.user.disable")),
) -> HelpdeskOperationResult:
    def mutate(record: DirectoryRecord) -> str | None:
        changed = get_directory().disable(record)
        return None if changed else "already_disabled"

    return _execute_helpdesk_action(
        actor=actor,
        action="disable",
        target_id=target_id,
        request_key=request.request_key,
        mutate=mutate,
    )


@router.get("/search", response_model=DirectoryObjectPage)
def search_directory(
    q: str = Query(min_length=1, max_length=100),
    object_type: SearchType | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectoryObjectPage:
    try:
        matches = get_directory().search(set(actor.scopes), q, object_type, limit)
    except DirectoryUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    return DirectoryObjectPage(items=[_summarize(record) for record in matches], next_cursor=None)


@router.get("/groups", response_model=DirectoryObjectPage)
def list_groups(
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectoryObjectPage:
    try:
        groups = get_directory().list_groups(set(actor.scopes))
    except DirectoryUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    ordered = sorted(groups, key=lambda record: record.name.lower())
    return DirectoryObjectPage(items=[_summarize(record) for record in ordered], next_cursor=None)


@router.get("/computers", response_model=DirectoryObjectPage)
def list_computers(
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectoryObjectPage:
    try:
        computers = get_directory().list_computers(set(actor.scopes))
    except DirectoryUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    ordered = sorted(computers, key=lambda record: record.name.lower())
    return DirectoryObjectPage(items=[_summarize(record) for record in ordered], next_cursor=None)


@router.post("/users", response_model=DirectoryObject, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    actor: AuthSession = Depends(require_access("ad.user.create")),
) -> DirectoryObject:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    directory = get_directory()
    parent = _load_target(payload.parent_ou_id)
    if parent.object_type != "ou":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Destination is not an organizational unit",
        )
    if parent.scope is None or parent.scope not in actor.scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Destination is outside assigned scope",
        )

    if existing := _existing_operation(payload.request_key):
        if existing.actor_subject != actor.subject or existing.action != "create_user":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Request key already used for a different operation",
            )
        if existing.outcome == "succeeded":
            return _summarize(directory.get(existing.target_id))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Operation outcome is unresolved; review required",
        )

    display_name = (payload.display_name or f"{payload.given_name} {payload.surname}").strip()
    spec = NewUser(
        given_name=payload.given_name.strip(),
        surname=payload.surname.strip(),
        sam_account_name=payload.sam_account_name.strip(),
        display_name=display_name,
        enabled=payload.enabled,
        must_change_password=payload.must_change_password,
    )
    operation = AdOperation(
        id=str(uuid4()),
        request_key=payload.request_key,
        actor_subject=actor.subject,
        action="create_user",
        target_id=parent.id,
        target_dn=parent.distinguished_name,
        outcome="intent_recorded",
    )
    append_audit_event(
        actor=actor,
        action="create_user",
        target_type="ad_user",
        target_id=spec.sam_account_name,
        outcome="intent_recorded",
        correlation_id=operation.id,
        details={"parent_ou": parent.distinguished_name},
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

    password = payload.password.get_secret_value()
    try:
        created = directory.create_user(parent, spec, password)
    except PasswordPolicyRejected as error:
        _finish_operation(operation.id, "rejected", "password_policy")
        append_audit_event(
            actor=actor,
            action="create_user",
            target_type="ad_user",
            target_id=spec.sam_account_name,
            outcome="rejected",
            correlation_id=operation.id,
            details={"reason": "password_policy"},
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    except ObjectExists as error:
        _finish_operation(operation.id, "rejected", "already_exists")
        append_audit_event(
            actor=actor,
            action="create_user",
            target_type="ad_user",
            target_id=spec.sam_account_name,
            outcome="rejected",
            correlation_id=operation.id,
            details={"reason": "already_exists"},
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except DirectoryError as error:
        _finish_operation(operation.id, "failed", "directory_error")
        append_audit_event(
            actor=actor,
            action="create_user",
            target_type="ad_user",
            target_id=spec.sam_account_name,
            outcome="failed",
            correlation_id=operation.id,
            details={"reason": "directory_error"},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Directory operation failed"
        ) from error
    finally:
        del password

    with SessionLocal() as database:
        stored = database.get(AdOperation, operation.id)
        if stored is not None:
            stored.target_id = created.id
            stored.target_dn = created.distinguished_name
            stored.outcome = "succeeded"
            stored.updated_at = datetime.now(timezone.utc)
            database.commit()
    append_audit_event(
        actor=actor,
        action="create_user",
        target_type="ad_user",
        target_id=created.id,
        outcome="succeeded",
        correlation_id=operation.id,
        details={"sam_account_name": spec.sam_account_name, "parent_ou": parent.distinguished_name},
    )
    return _summarize(created)


@router.get("/users/{target_id}/groups", response_model=DirectoryObjectPage)
def list_user_groups(
    target_id: str,
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectoryObjectPage:
    record = _load_target(target_id)
    if record.object_type not in ACCOUNT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Directory object is not a user or computer account",
        )
    _require_in_scope(actor, record)
    try:
        groups = get_directory().groups_of(record)
    except DirectoryUnavailable as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    visible = [group for group in groups if group.scope is None or group.scope in actor.scopes]
    return DirectoryObjectPage(items=[_summarize(group) for group in visible], next_cursor=None)


def _change_group_membership(
    *,
    group_id: str,
    member_id: str,
    request_key: str,
    action: Literal["group_add_member", "group_remove_member"],
    actor: AuthSession,
) -> GroupMembershipResult:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    directory = get_directory()
    group = _load_target(group_id)
    if group.object_type != "group":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not a group")
    if group.scope is None or group.scope not in actor.scopes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope")
    if _is_protected_group(group):
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_group",
            target_id=group.id,
            outcome="rejected",
            correlation_id=str(uuid4()),
            details={"reason": "protected_group", "member_id": member_id},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Group is protected from console changes",
        )
    member = _load_target(member_id)
    if member.object_type not in ACCOUNT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Member is not a user or computer account",
        )
    if member.scope is None or member.scope not in actor.scopes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Target is outside assigned scope")

    if existing := _existing_operation(request_key):
        if existing.actor_subject != actor.subject or existing.action != action or existing.target_id != group.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Request key already used for a different operation",
            )
        return GroupMembershipResult(
            operation_id=existing.id,
            group_id=group.id,
            member_id=member.id,
            action=action,
            outcome=existing.outcome,
            detail_code=existing.detail_code,
            deduplicated=True,
        )

    operation = AdOperation(
        id=str(uuid4()),
        request_key=request_key,
        actor_subject=actor.subject,
        action=action,
        target_id=group.id,
        target_dn=group.distinguished_name,
        outcome="intent_recorded",
    )
    append_audit_event(
        actor=actor,
        action=action,
        target_type="ad_group",
        target_id=group.id,
        outcome="intent_recorded",
        correlation_id=operation.id,
        details={"member_id": member.id, "member_name": member.name},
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
        if action == "group_add_member":
            changed = directory.add_member(group, member)
            detail_code = None if changed else "already_member"
        else:
            changed = directory.remove_member(group, member)
            detail_code = None if changed else "not_a_member"
    except DirectoryError as error:
        _finish_operation(operation.id, "failed", "directory_error")
        append_audit_event(
            actor=actor,
            action=action,
            target_type="ad_group",
            target_id=group.id,
            outcome="failed",
            correlation_id=operation.id,
            details={"reason": "directory_error", "member_id": member.id},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail="Directory operation failed"
        ) from error

    _finish_operation(operation.id, "succeeded", detail_code)
    append_audit_event(
        actor=actor,
        action=action,
        target_type="ad_group",
        target_id=group.id,
        outcome="succeeded",
        correlation_id=operation.id,
        details={"member_id": member.id, "member_name": member.name},
    )
    return GroupMembershipResult(
        operation_id=operation.id,
        group_id=group.id,
        member_id=member.id,
        action=action,
        outcome="succeeded",
        detail_code=detail_code,
    )


@router.post("/groups/{group_id}/members", response_model=GroupMembershipResult)
def add_group_member(
    group_id: str,
    payload: GroupMembershipRequest,
    actor: AuthSession = Depends(require_access("ad.group.manage")),
) -> GroupMembershipResult:
    return _change_group_membership(
        group_id=group_id,
        member_id=payload.member_id,
        request_key=payload.request_key,
        action="group_add_member",
        actor=actor,
    )


@router.delete("/groups/{group_id}/members/{member_id}", response_model=GroupMembershipResult)
def remove_group_member(
    group_id: str,
    member_id: str,
    request_key: str = Query(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    actor: AuthSession = Depends(require_access("ad.group.manage")),
) -> GroupMembershipResult:
    return _change_group_membership(
        group_id=group_id,
        member_id=member_id,
        request_key=request_key,
        action="group_remove_member",
        actor=actor,
    )


@router.post("/computers/{target_id}/enable", response_model=HelpdeskOperationResult)
def enable_computer(
    target_id: str,
    request: HelpdeskOperationRequest,
    actor: AuthSession = Depends(require_access("ad.computer.manage")),
) -> HelpdeskOperationResult:
    def mutate(record: DirectoryRecord) -> str | None:
        changed = get_directory().enable(record)
        return None if changed else "already_enabled"

    return _execute_helpdesk_action(
        actor=actor,
        action="computer_enable",
        target_id=target_id,
        request_key=request.request_key,
        mutate=mutate,
        expected_type="computer",
    )


@router.post("/computers/{target_id}/disable", response_model=HelpdeskOperationResult)
def disable_computer(
    target_id: str,
    request: HelpdeskOperationRequest,
    actor: AuthSession = Depends(require_access("ad.computer.manage")),
) -> HelpdeskOperationResult:
    def mutate(record: DirectoryRecord) -> str | None:
        changed = get_directory().disable(record)
        return None if changed else "already_disabled"

    return _execute_helpdesk_action(
        actor=actor,
        action="computer_disable",
        target_id=target_id,
        request_key=request.request_key,
        mutate=mutate,
        expected_type="computer",
    )


@router.post("/computers/{target_id}/move", response_model=MoveResult)
def move_computer(
    target_id: str,
    payload: MoveRequest,
    actor: AuthSession = Depends(require_access("ad.computer.manage")),
) -> MoveResult:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    directory = get_directory()
    record = _load_target(target_id)
    if record.object_type != "computer":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Directory object is not a computer account",
        )
    if record.scope is None or record.scope not in actor.scopes:
        _record_rejection(actor, "computer_move", record, str(uuid4()))
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Target is outside assigned scope",
        )
    if existing := _existing_operation(payload.request_key):
        if (
            existing.actor_subject != actor.subject
            or existing.action != "computer_move"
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
        action="computer_move",
        target_id=record.id,
        target_dn=record.distinguished_name,
        outcome="intent_recorded",
    )
    append_audit_event(
        actor=actor,
        action="computer_move",
        target_type="ad_computer",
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
    except DirectoryError as error:
        _finish_operation(operation.id, "failed", "directory_error")
        append_audit_event(
            actor=actor,
            action="computer_move",
            target_type="ad_computer",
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
        action="computer_move",
        target_type="ad_computer",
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


@router.post("/users/{target_id}/force-password-change", response_model=HelpdeskOperationResult)
def force_password_change(
    target_id: str,
    request: HelpdeskOperationRequest,
    actor: AuthSession = Depends(require_access("ad.user.reset")),
) -> HelpdeskOperationResult:
    def mutate(record: DirectoryRecord) -> str | None:
        get_directory().force_password_change(record)
        return None

    return _execute_helpdesk_action(
        actor=actor,
        action="force_password_change",
        target_id=target_id,
        request_key=request.request_key,
        mutate=mutate,
    )


@router.patch("/users/{target_id}/expiration", response_model=DirectoryObject)
def set_user_expiration(
    target_id: str,
    payload: ExpirationRequest,
    actor: AuthSession = Depends(require_access("ad.user.disable")),
) -> DirectoryObject:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    record = _load_target(target_id)
    if record.object_type != "user":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not a user account")
    _require_in_scope(actor, record)
    updated = get_directory().set_expiration(record, payload.expires_at)
    append_audit_event(
        actor=actor,
        action="user.set_expiration",
        target_type="ad_user",
        target_id=record.id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"expires_at": payload.expires_at.isoformat() if payload.expires_at else "never"},
    )
    return _summarize(updated)


@router.patch("/users/{target_id}/profile", response_model=DirectoryObject)
def update_user_profile(
    target_id: str,
    payload: UserProfileUpdate,
    actor: AuthSession = Depends(require_access("ad.user.create")),
) -> DirectoryObject:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    record = _load_target(target_id)
    if record.object_type != "user":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not a user account")
    _require_in_scope(actor, record)
    fields = payload.model_fields_set
    updated = get_directory().update_user_profile(
        record,
        title=payload.title if "title" in fields else record.title,
        department=payload.department if "department" in fields else record.department,
        telephone_number=payload.telephone_number if "telephone_number" in fields else record.telephone_number,
        allowed_workstations=payload.allowed_workstations
        if "allowed_workstations" in fields
        else record.allowed_workstations,
    )
    append_audit_event(
        actor=actor,
        action="user.update_profile",
        target_type="ad_user",
        target_id=record.id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"fields": ",".join(sorted(fields))},
    )
    return _summarize(updated)


@router.post("/users/bulk-import", response_model=BulkImportResponse)
def bulk_import_users(
    payload: BulkImportRequest,
    actor: AuthSession = Depends(require_access("ad.user.create")),
) -> BulkImportResponse:
    if not payload.dry_run and not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    directory = get_directory()
    parent = _load_target(payload.parent_ou_id)
    if parent.object_type != "ou":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Destination is not an organizational unit",
        )
    _require_in_scope(actor, parent)

    from app.ad_directory import check_password_policy

    reader = csv.DictReader(io.StringIO(payload.csv_text.strip()))
    rows_out: list[BulkImportRowResult] = []
    seen_sams: set[str] = set()
    existing_sams = {
        (user.sam_account_name or "").lower()
        for user in directory.list_users(set(actor.scopes))
        if user.sam_account_name
    }
    succeeded = 0
    rejected = 0
    correlation = str(uuid4())

    for idx, raw in enumerate(reader, start=1):
        if idx > settings.plan_max_targets:
            rows_out.append(
                BulkImportRowResult(
                    row=idx,
                    sam_account_name="",
                    display_name="",
                    status="rejected",
                    detail=f"Import capped at {settings.plan_max_targets} rows",
                )
            )
            rejected += 1
            break
        given = (raw.get("given_name") or "").strip()
        surname = (raw.get("surname") or "").strip()
        sam = (raw.get("sam_account_name") or "").strip()
        pwd = (raw.get("password") or "").strip()
        display = (raw.get("display_name") or f"{given} {surname}").strip()
        if not given or not surname or not sam or not pwd:
            rows_out.append(
                BulkImportRowResult(
                    row=idx,
                    sam_account_name=sam,
                    display_name=display,
                    status="rejected",
                    detail="Missing required column (given_name, surname, sam_account_name, password)",
                )
            )
            rejected += 1
            continue
        if sam.lower() in seen_sams or sam.lower() in existing_sams:
            rows_out.append(
                BulkImportRowResult(
                    row=idx,
                    sam_account_name=sam,
                    display_name=display,
                    status="rejected",
                    detail="Duplicate sAMAccountName",
                )
            )
            rejected += 1
            continue
        try:
            check_password_policy(pwd)
        except PasswordPolicyRejected as error:
            rows_out.append(
                BulkImportRowResult(
                    row=idx,
                    sam_account_name=sam,
                    display_name=display,
                    status="rejected",
                    detail=str(error),
                )
            )
            rejected += 1
            continue

        seen_sams.add(sam.lower())
        if payload.dry_run:
            rows_out.append(
                BulkImportRowResult(
                    row=idx, sam_account_name=sam, display_name=display, status="valid"
                )
            )
            succeeded += 1
            continue

        try:
            created = directory.create_user(
                parent,
                NewUser(
                    given_name=given,
                    surname=surname,
                    sam_account_name=sam,
                    display_name=display,
                ),
                pwd,
            )
            title = (raw.get("title") or "").strip() or None
            dept = (raw.get("department") or "").strip() or None
            if title or dept:
                directory.update_user_profile(created, title=title, department=dept)
            rows_out.append(
                BulkImportRowResult(
                    row=idx, sam_account_name=sam, display_name=display, status="created"
                )
            )
            succeeded += 1
        except (ObjectExists, DirectoryError) as error:
            rows_out.append(
                BulkImportRowResult(
                    row=idx,
                    sam_account_name=sam,
                    display_name=display,
                    status="failed",
                    detail=str(error),
                )
            )
            rejected += 1

    append_audit_event(
        actor=actor,
        action="user.bulk_import",
        target_type="ad_ou",
        target_id=parent.id,
        outcome="succeeded",
        correlation_id=correlation,
        details={
            "dry_run": str(payload.dry_run),
            "succeeded": str(succeeded),
            "rejected": str(rejected),
        },
    )
    return BulkImportResponse(
        dry_run=payload.dry_run,
        total=len(rows_out),
        succeeded=succeeded,
        rejected=rejected,
        rows=rows_out,
    )


@router.get("/groups/{group_id}/members", response_model=DirectoryObjectPage)
def list_group_members(
    group_id: str,
    actor: AuthSession = Depends(require_access("ad.read")),
) -> DirectoryObjectPage:
    group = _load_target(group_id)
    if group.object_type != "group":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not a group")
    _require_in_scope(actor, group)
    members = get_directory().members_of(group)
    visible = [item for item in members if item.scope is None or item.scope in actor.scopes]
    return DirectoryObjectPage(items=[_summarize(item) for item in visible], next_cursor=None)


@router.post("/groups", response_model=DirectoryObject, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: CreateContainerRequest,
    actor: AuthSession = Depends(require_access("ad.group.manage")),
) -> DirectoryObject:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    parent = _load_target(payload.parent_ou_id)
    _require_in_scope(actor, parent)
    try:
        created = get_directory().create_group(parent, payload.name)
    except ObjectExists as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except DirectoryError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    append_audit_event(
        actor=actor,
        action="group.create",
        target_type="ad_group",
        target_id=created.id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"name": created.name},
    )
    return _summarize(created)


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(
    group_id: str,
    actor: AuthSession = Depends(require_access("ad.group.manage")),
) -> None:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    group = _load_target(group_id)
    if group.object_type != "group":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not a group")
    _require_in_scope(actor, group)
    if _is_protected_group(group):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Group is protected from console changes",
        )
    get_directory().delete_group(group)
    append_audit_event(
        actor=actor,
        action="group.delete",
        target_type="ad_group",
        target_id=group_id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"name": group.name},
    )


@router.post("/ous", response_model=DirectoryObject, status_code=status.HTTP_201_CREATED)
def create_ou(
    payload: CreateContainerRequest,
    actor: AuthSession = Depends(require_access("ad.computer.manage")),
) -> DirectoryObject:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    parent = _load_target(payload.parent_ou_id)
    _require_in_scope(actor, parent)
    try:
        created = get_directory().create_ou(parent, payload.name)
    except ObjectExists as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except DirectoryError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    append_audit_event(
        actor=actor,
        action="ou.create",
        target_type="ad_ou",
        target_id=created.id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"name": created.name},
    )
    return _summarize(created)


@router.delete("/ous/{ou_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ou(
    ou_id: str,
    actor: AuthSession = Depends(require_access("ad.computer.manage")),
) -> None:
    if not settings.fixture_mode and not settings.ad_write_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory writes are disabled",
        )
    ou = _load_target(ou_id)
    if ou.object_type != "ou":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not an organizational unit")
    _require_in_scope(actor, ou)
    try:
        get_directory().delete_ou(ou)
    except DirectoryError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    append_audit_event(
        actor=actor,
        action="ou.delete",
        target_type="ad_ou",
        target_id=ou_id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"name": ou.name},
    )


@router.post("/computers/{target_id}/laps", response_model=LapsResponse)
def retrieve_laps_password(
    target_id: str,
    payload: LapsRequest,
    actor: AuthSession = Depends(require_access("ad.laps.read")),
) -> LapsResponse:
    record = _load_target(target_id)
    if record.object_type != "computer":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Directory object is not a computer account"
        )
    _require_in_scope(actor, record)
    try:
        laps = get_directory().get_laps_password(record)
    except TargetNotFound as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    append_audit_event(
        actor=actor,
        action="computer.laps_read",
        target_type="ad_computer",
        target_id=record.id,
        outcome="succeeded",
        correlation_id=str(uuid4()),
        details={"computer": record.name, "reason": payload.reason.strip()[:200]},
    )
    return LapsResponse(
        computer_id=laps.computer_id,
        computer_name=laps.computer_name,
        account_name=laps.account_name,
        password=laps.password,
        expires_at=laps.expires_at,
    )
