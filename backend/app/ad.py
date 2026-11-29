from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.auth import require_access
from app.config import get_settings
from app.models import AuthSession

settings = get_settings()
router = APIRouter(prefix="/api/v1/ad", tags=["active-directory"])


class DirectoryObject(BaseModel):
    id: str
    parent_id: str | None
    object_type: Literal["ou", "user", "computer"]
    name: str
    distinguished_name: str


class DirectoryObjectPage(BaseModel):
    items: list[DirectoryObject]
    next_cursor: str | None


FIXTURE_OBJECTS = (
    DirectoryObject(
        id="00000000-0000-0000-0000-000000000101",
        parent_id=None,
        object_type="ou",
        name="Pilot Users",
        distinguished_name="OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
    ),
    DirectoryObject(
        id="00000000-0000-0000-0000-000000000102",
        parent_id=None,
        object_type="ou",
        name="Pilot Computers",
        distinguished_name="OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test",
    ),
    DirectoryObject(
        id="00000000-0000-0000-0000-000000000201",
        parent_id="00000000-0000-0000-0000-000000000101",
        object_type="user",
        name="Alice Helpdesk Test",
        distinguished_name="CN=Alice Helpdesk Test,OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test",
    ),
    DirectoryObject(
        id="00000000-0000-0000-0000-000000000301",
        parent_id="00000000-0000-0000-0000-000000000102",
        object_type="computer",
        name="LAB-CLIENT-01",
        distinguished_name="CN=LAB-CLIENT-01,OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test",
    ),
)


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


@router.get("/objects", response_model=DirectoryObjectPage)
def list_directory_objects(
    parent_id: str | None = Query(default=None, max_length=64),
    cursor: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=100),
    _actor: AuthSession = Depends(require_access("ad.read", "ou:pilot")),
) -> DirectoryObjectPage:
    if not settings.fixture_mode:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Active Directory integration is not configured",
        )
    children = [item for item in FIXTURE_OBJECTS if item.parent_id == parent_id]
    offset = _decode_cursor(cursor)
    page = children[offset : offset + limit]
    next_offset = offset + len(page)
    next_cursor = _encode_cursor(next_offset) if next_offset < len(children) else None
    return DirectoryObjectPage(items=page, next_cursor=next_cursor)
