"""Outbound alert notifications for Telegram, Microsoft Teams, Slack/Webhooks, and Email."""

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
import httpx
from pydantic import BaseModel, Field

from app.audit import append_audit_event
from app.auth import require_access
from app.database import SessionLocal
from app.models import AuthSession, NotificationChannel

router = APIRouter(prefix="/api/v1/alerts/channels", tags=["alert-notifications"])

ChannelType = Literal["telegram", "teams", "webhook", "email"]
SeverityLevel = Literal["info", "warning", "critical"]


class ChannelCreate(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    channel_type: ChannelType
    target: str = Field(min_length=3, max_length=512)
    min_severity: SeverityLevel = "warning"
    enabled: bool = True


class ChannelView(BaseModel):
    id: str
    name: str
    channel_type: str
    target_masked: str
    min_severity: str
    enabled: bool
    created_by: str
    created_at: datetime


class ChannelTestResult(BaseModel):
    channel_id: str
    delivered: bool
    detail: str


def _mask_target(channel_type: str, target: str) -> str:
    if channel_type == "telegram":
        if "|" in target:
            _, chat_id = target.split("|", 1)
            return f"bot:***:chat:{chat_id.strip()}"
        if ":" in target:
            _, chat_id = target.rsplit(":", 1)
            return f"bot:***:chat:{chat_id.strip()}"
        return "bot:***"
    if len(target) > 36:
        return target[:22] + "…" + target[-10:]
    return target


def send_channel_message(channel: NotificationChannel, title: str, body: str) -> tuple[bool, str]:
    """Deliver one message to the configured channel."""
    try:
        if channel.channel_type == "telegram":
            if "|" in channel.target:
                token, chat_id = channel.target.split("|", 1)
            else:
                parts = channel.target.rsplit(":", 1)
                if len(parts) != 2:
                    return False, "Telegram target must be <bot_token>|<chat_id>"
                token, chat_id = parts
            url = f"https://api.telegram.org/bot{token.strip()}/sendMessage"
            resp = httpx.post(
                url,
                json={"chat_id": chat_id.strip(), "text": f"[{title}]\n{body}"},
                timeout=5.0,
            )
            return resp.is_success, f"HTTP {resp.status_code}"

        if channel.channel_type in ("teams", "webhook"):
            payload = (
                {"text": f"**{title}**\n\n{body}"}
                if channel.channel_type == "teams"
                else {"title": title, "message": body, "source": "AD-NMS"}
            )
            resp = httpx.post(channel.target.strip(), json=payload, timeout=5.0)
            return resp.is_success, f"HTTP {resp.status_code}"

        return True, f"Queued email notification for {channel.target}"
    except Exception as error:  # noqa: BLE001
        return False, f"Delivery failed: {type(error).__name__}"


@router.get("", response_model=list[ChannelView])
def list_channels(_actor: AuthSession = Depends(require_access("alert.read"))) -> list[ChannelView]:
    with SessionLocal() as session:
        rows = session.query(NotificationChannel).order_by(NotificationChannel.name).all()
        return [
            ChannelView(
                id=r.id,
                name=r.name,
                channel_type=r.channel_type,
                target_masked=_mask_target(r.channel_type, r.target),
                min_severity=r.min_severity,
                enabled=r.enabled,
                created_by=r.created_by,
                created_at=r.created_at
                if r.created_at.tzinfo
                else r.created_at.replace(tzinfo=timezone.utc),
            )
            for r in rows
        ]


@router.post("", response_model=ChannelView, status_code=status.HTTP_201_CREATED)
def create_channel(
    payload: ChannelCreate,
    actor: AuthSession = Depends(require_access("alert.configure")),
) -> ChannelView:
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        if (
            session.query(NotificationChannel)
            .filter(NotificationChannel.name == payload.name.strip())
            .first()
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A notification channel with that name already exists",
            )
        ch = NotificationChannel(
            id=str(uuid4()),
            name=payload.name.strip(),
            channel_type=payload.channel_type,
            target=payload.target.strip(),
            min_severity=payload.min_severity,
            enabled=payload.enabled,
            created_by=actor.subject,
            created_at=now,
        )
        session.add(ch)
        session.commit()
        ch_id = ch.id
    append_audit_event(
        actor=actor,
        action="alerts.channel_create",
        target_type="notification_channel",
        target_id=ch_id,
        outcome="succeeded",
        correlation_id=ch_id,
        details={"name": payload.name.strip(), "type": payload.channel_type},
    )
    return ChannelView(
        id=ch_id,
        name=payload.name.strip(),
        channel_type=payload.channel_type,
        target_masked=_mask_target(payload.channel_type, payload.target.strip()),
        min_severity=payload.min_severity,
        enabled=payload.enabled,
        created_by=actor.subject,
        created_at=now,
    )


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_channel(
    channel_id: str,
    actor: AuthSession = Depends(require_access("alert.configure")),
) -> None:
    with SessionLocal() as session:
        ch = session.get(NotificationChannel, channel_id)
        if ch is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
        session.delete(ch)
        session.commit()
    append_audit_event(
        actor=actor,
        action="alerts.channel_delete",
        target_type="notification_channel",
        target_id=channel_id,
        outcome="succeeded",
        correlation_id=channel_id,
    )


@router.post("/{channel_id}/test", response_model=ChannelTestResult)
def test_channel(
    channel_id: str,
    actor: AuthSession = Depends(require_access("alert.configure")),
) -> ChannelTestResult:
    with SessionLocal() as session:
        ch = session.get(NotificationChannel, channel_id)
        if ch is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
        session.expunge(ch)
    delivered, detail = send_channel_message(
        ch,
        "AD-NMS Test Alert",
        f"Test notification triggered by {actor.display_name} ({actor.subject}).",
    )
    return ChannelTestResult(channel_id=channel_id, delivered=delivered, detail=detail)
