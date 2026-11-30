"""Server-side directory access for the Active Directory module.

The fixture directory returns the same record shapes the LDAPS adapter will
return, so scope checks, helpdesk writes, audit ordering, and the UI can be
exercised before the lab gate passes. Real directory access stays disabled
until the LDAPS transport and delegation evidence in ``docs/lab-inventory.md``
is signed off.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from threading import Lock
from typing import Literal, Protocol

from app.config import get_settings

ObjectType = Literal["ou", "user", "computer"]


def _days_ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


class DirectoryError(Exception):
    """Directory failure that maps to a safe, sanitized API response."""


class TargetNotFound(DirectoryError):
    pass


class PasswordPolicyRejected(DirectoryError):
    pass


class DirectoryUnavailable(DirectoryError):
    pass


@dataclass(frozen=True)
class DirectoryRecord:
    """A directory object summary plus the scope it belongs to.

    ``scope`` is resolved server-side from the object's DN. It is never
    supplied by the caller.
    """

    id: str
    parent_id: str | None
    object_type: ObjectType
    name: str
    distinguished_name: str
    scope: str | None = None
    account_locked: bool | None = None
    enabled: bool = True
    last_logon_at: datetime | None = None
    protected_reason: str | None = None


@dataclass(frozen=True)
class DirectoryCounts:
    """In-scope object totals for the dashboard summary."""

    ous: int
    users: int
    computers: int
    locked_users: int


class Directory(Protocol):
    def list_children(self, parent_id: str | None) -> list[DirectoryRecord]: ...

    def get(self, object_id: str) -> DirectoryRecord: ...

    def summary(self, scopes: set[str]) -> DirectoryCounts: ...

    def list_users(self, scopes: set[str]) -> list[DirectoryRecord]: ...

    def reset_password(self, record: DirectoryRecord, new_password: str) -> None: ...

    def unlock(self, record: DirectoryRecord) -> bool: ...

    def disable(self, record: DirectoryRecord) -> bool: ...

    def enable(self, record: DirectoryRecord) -> bool: ...


def check_password_policy(password: str) -> None:
    """Reject passwords that cannot satisfy the pilot domain policy.

    Only the outcome is reported. The candidate password is never logged,
    echoed, or persisted.
    """
    if len(password) < 12:
        raise PasswordPolicyRejected("Password does not meet the domain password policy")
    if not any(character.islower() for character in password):
        raise PasswordPolicyRejected("Password does not meet the domain password policy")
    if not any(character.isupper() for character in password):
        raise PasswordPolicyRejected("Password does not meet the domain password policy")
    if not any(character.isdigit() for character in password):
        raise PasswordPolicyRejected("Password does not meet the domain password policy")


def _seed_records() -> dict[str, DirectoryRecord]:
    lab_dn = "OU=AD-NMS Lab,DC=example,DC=test"
    users_dn = f"OU=Pilot Users,{lab_dn}"
    computers_dn = f"OU=Pilot Computers,{lab_dn}"
    legacy_dn = f"OU=Legacy Users,{lab_dn}"
    return {
        "00000000-0000-0000-0000-000000000100": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000100",
            parent_id=None,
            object_type="ou",
            name="AD-NMS Lab",
            distinguished_name=lab_dn,
        ),
        "00000000-0000-0000-0000-000000000101": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000101",
            parent_id="00000000-0000-0000-0000-000000000100",
            object_type="ou",
            name="Pilot Users",
            distinguished_name=users_dn,
            scope="ou:pilot",
        ),
        "00000000-0000-0000-0000-000000000102": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000102",
            parent_id="00000000-0000-0000-0000-000000000100",
            object_type="ou",
            name="Pilot Computers",
            distinguished_name=computers_dn,
            scope="ou:pilot",
        ),
        "00000000-0000-0000-0000-000000000103": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000103",
            parent_id="00000000-0000-0000-0000-000000000100",
            object_type="ou",
            name="Legacy Users",
            distinguished_name=legacy_dn,
            scope="ou:legacy",
        ),
        "00000000-0000-0000-0000-000000000201": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000201",
            parent_id="00000000-0000-0000-0000-000000000101",
            object_type="user",
            name="Alice Helpdesk Test",
            distinguished_name=f"CN=Alice Helpdesk Test,{users_dn}",
            scope="ou:pilot",
            account_locked=True,
            last_logon_at=_days_ago(131),
        ),
        "00000000-0000-0000-0000-000000000202": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000202",
            parent_id="00000000-0000-0000-0000-000000000101",
            object_type="user",
            name="Bob Warehouse",
            distinguished_name=f"CN=Bob Warehouse,{users_dn}",
            scope="ou:pilot",
            account_locked=False,
            last_logon_at=_days_ago(2),
        ),
        "00000000-0000-0000-0000-000000000203": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000203",
            parent_id="00000000-0000-0000-0000-000000000101",
            object_type="user",
            name="Dave Finance",
            distinguished_name=f"CN=Dave Finance,{users_dn}",
            scope="ou:pilot",
            account_locked=False,
            last_logon_at=_days_ago(118),
        ),
        "00000000-0000-0000-0000-000000000204": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000204",
            parent_id="00000000-0000-0000-0000-000000000101",
            object_type="user",
            name="svc-backup",
            distinguished_name=f"CN=svc-backup,{users_dn}",
            scope="ou:pilot",
            account_locked=False,
            last_logon_at=_days_ago(400),
            protected_reason="service_account",
        ),
        "00000000-0000-0000-0000-000000000205": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000205",
            parent_id="00000000-0000-0000-0000-000000000101",
            object_type="user",
            name="Erin Temp",
            distinguished_name=f"CN=Erin Temp,{users_dn}",
            scope="ou:pilot",
            account_locked=False,
            last_logon_at=None,
        ),
        "00000000-0000-0000-0000-000000000301": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000301",
            parent_id="00000000-0000-0000-0000-000000000102",
            object_type="computer",
            name="LAB-CLIENT-01",
            distinguished_name=f"CN=LAB-CLIENT-01,{computers_dn}",
            scope="ou:pilot",
        ),
        "00000000-0000-0000-0000-000000000302": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000302",
            parent_id="00000000-0000-0000-0000-000000000102",
            object_type="computer",
            name="LAB-CLIENT-02",
            distinguished_name=f"CN=LAB-CLIENT-02,{computers_dn}",
            scope="ou:pilot",
        ),
        "00000000-0000-0000-0000-000000000401": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000401",
            parent_id="00000000-0000-0000-0000-000000000103",
            object_type="user",
            name="Carol Legacy",
            distinguished_name=f"CN=Carol Legacy,{legacy_dn}",
            scope="ou:legacy",
            account_locked=True,
            last_logon_at=_days_ago(240),
        ),
    }


class FixtureDirectory:
    """In-memory directory used only while ``ADNMS_FIXTURE_MODE`` is enabled."""

    def __init__(self) -> None:
        self._records = _seed_records()
        self._lock = Lock()

    def list_children(self, parent_id: str | None) -> list[DirectoryRecord]:
        return [record for record in self._records.values() if record.parent_id == parent_id]

    def get(self, object_id: str) -> DirectoryRecord:
        try:
            return self._records[object_id]
        except KeyError as error:
            raise TargetNotFound("Directory object not found") from error

    def summary(self, scopes: set[str]) -> DirectoryCounts:
        visible = [
            record
            for record in self._records.values()
            if record.scope is None or record.scope in scopes
        ]
        return DirectoryCounts(
            ous=sum(1 for record in visible if record.object_type == "ou"),
            users=sum(1 for record in visible if record.object_type == "user"),
            computers=sum(1 for record in visible if record.object_type == "computer"),
            locked_users=sum(
                1
                for record in visible
                if record.object_type == "user" and record.account_locked
            ),
        )

    def list_users(self, scopes: set[str]) -> list[DirectoryRecord]:
        return [
            record
            for record in self._records.values()
            if record.object_type == "user" and record.scope is not None and record.scope in scopes
        ]

    def reset_password(self, record: DirectoryRecord, new_password: str) -> None:
        self._require_user(record)
        check_password_policy(new_password)
        # A password reset does not clear an account lockout in Active Directory.
        with self._lock:
            self._records[record.id] = replace(self._records[record.id])

    def unlock(self, record: DirectoryRecord) -> bool:
        self._require_user(record)
        with self._lock:
            current = self._records[record.id]
            if not current.account_locked:
                return False
            self._records[record.id] = replace(current, account_locked=False)
            return True

    def disable(self, record: DirectoryRecord) -> bool:
        self._require_user(record)
        with self._lock:
            current = self._records[record.id]
            if not current.enabled:
                return False
            self._records[record.id] = replace(current, enabled=False)
            return True

    def enable(self, record: DirectoryRecord) -> bool:
        self._require_user(record)
        with self._lock:
            current = self._records[record.id]
            if current.enabled:
                return False
            self._records[record.id] = replace(current, enabled=True)
            return True

    def move(self, record: DirectoryRecord, destination_dn: str) -> DirectoryRecord:
        self._require_user(record)
        with self._lock:
            destination = next(
                (
                    item
                    for item in self._records.values()
                    if item.object_type == "ou" and item.distinguished_name == destination_dn
                ),
                None,
            )
            if destination is None:
                raise TargetNotFound("Destination OU not found")
            current = self._records[record.id]
            moved = replace(
                current,
                parent_id=destination.id,
                distinguished_name=f"CN={current.name},{destination.distinguished_name}",
            )
            self._records[record.id] = moved
            return moved

    @staticmethod
    def _require_user(record: DirectoryRecord) -> None:
        if record.object_type != "user":
            raise TargetNotFound("Directory object is not a user account")


class DisabledDirectory:
    """Stands in for LDAPS until the lab transport gate passes."""

    def list_children(self, parent_id: str | None) -> list[DirectoryRecord]:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def get(self, object_id: str) -> DirectoryRecord:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def summary(self, scopes: set[str]) -> DirectoryCounts:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def list_users(self, scopes: set[str]) -> list[DirectoryRecord]:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def reset_password(self, record: DirectoryRecord, new_password: str) -> None:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def unlock(self, record: DirectoryRecord) -> bool:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def disable(self, record: DirectoryRecord) -> bool:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def enable(self, record: DirectoryRecord) -> bool:
        raise DirectoryUnavailable("Active Directory integration is not configured")

    def move(self, record: DirectoryRecord, destination_dn: str) -> DirectoryRecord:
        raise DirectoryUnavailable("Active Directory integration is not configured")


@lru_cache
def get_directory() -> Directory:
    settings = get_settings()
    if settings.ad_ldap_host:
        from app.ad_ldap import LdapDirectory

        return LdapDirectory(settings)
    if settings.fixture_mode:
        return FixtureDirectory()
    return DisabledDirectory()


def reset_directory() -> None:
    """Drop cached state. Tests call this between cases."""
    get_directory.cache_clear()
