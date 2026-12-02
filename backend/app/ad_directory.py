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
from uuid import uuid4

from app.config import get_settings

ObjectType = Literal["ou", "user", "computer", "group"]
SearchType = Literal["user", "computer", "group"]
ACCOUNT_TYPES = ("user", "computer")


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


class ObjectExists(DirectoryError):
    """A create would collide with an existing name or logon name."""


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
    sam_account_name: str | None = None
    dns_host_name: str | None = None
    title: str | None = None
    department: str | None = None
    telephone_number: str | None = None
    allowed_workstations: str | None = None
    account_expires_at: datetime | None = None
    must_change_password: bool = False


@dataclass(frozen=True)
class LapsPassword:
    computer_id: str
    computer_name: str
    account_name: str
    password: str
    expires_at: datetime | None = None


@dataclass(frozen=True)
class NewUser:
    """Validated attributes for an account the console creates."""

    given_name: str
    surname: str
    sam_account_name: str
    display_name: str
    enabled: bool = True
    must_change_password: bool = True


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

    def list_computers(self, scopes: set[str]) -> list[DirectoryRecord]: ...

    def list_groups(self, scopes: set[str]) -> list[DirectoryRecord]: ...

    def search(
        self, scopes: set[str], query: str, object_type: SearchType | None, limit: int
    ) -> list[DirectoryRecord]: ...

    def groups_of(self, record: DirectoryRecord) -> list[DirectoryRecord]: ...

    def add_member(self, group: DirectoryRecord, member: DirectoryRecord) -> bool: ...

    def remove_member(self, group: DirectoryRecord, member: DirectoryRecord) -> bool: ...

    def create_user(
        self, parent: DirectoryRecord, spec: NewUser, password: str
    ) -> DirectoryRecord: ...

    def reset_password(self, record: DirectoryRecord, new_password: str) -> None: ...

    def unlock(self, record: DirectoryRecord) -> bool: ...

    def disable(self, record: DirectoryRecord) -> bool: ...

    def enable(self, record: DirectoryRecord) -> bool: ...

    def move(self, record: DirectoryRecord, destination_dn: str) -> DirectoryRecord: ...

    def force_password_change(self, record: DirectoryRecord) -> None: ...

    def set_expiration(self, record: DirectoryRecord, expires_at: datetime | None) -> DirectoryRecord: ...

    def update_user_profile(
        self,
        record: DirectoryRecord,
        *,
        title: str | None = None,
        department: str | None = None,
        telephone_number: str | None = None,
        allowed_workstations: str | None = None,
    ) -> DirectoryRecord: ...

    def members_of(self, group: DirectoryRecord) -> list[DirectoryRecord]: ...

    def create_ou(self, parent: DirectoryRecord, name: str) -> DirectoryRecord: ...

    def delete_ou(self, record: DirectoryRecord) -> None: ...

    def create_group(self, parent: DirectoryRecord, name: str) -> DirectoryRecord: ...

    def delete_group(self, record: DirectoryRecord) -> None: ...

    def get_laps_password(self, record: DirectoryRecord) -> LapsPassword: ...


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
            sam_account_name="LAB-CLIENT-01$",
            dns_host_name="LAB-CLIENT-01.example.test",
        ),
        "00000000-0000-0000-0000-000000000302": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000302",
            parent_id="00000000-0000-0000-0000-000000000102",
            object_type="computer",
            name="LAB-CLIENT-02",
            distinguished_name=f"CN=LAB-CLIENT-02,{computers_dn}",
            scope="ou:pilot",
            sam_account_name="LAB-CLIENT-02$",
            dns_host_name="LAB-CLIENT-02.example.test",
        ),
        "00000000-0000-0000-0000-000000000501": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000501",
            parent_id="00000000-0000-0000-0000-000000000109",
            object_type="group",
            name="Pilot Staff",
            distinguished_name=f"CN=Pilot Staff,{users_dn}",
            scope="ou:pilot",
            sam_account_name="Pilot Staff",
        ),
        "00000000-0000-0000-0000-000000000502": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000502",
            parent_id="00000000-0000-0000-0000-000000000109",
            object_type="group",
            name="Finance Share",
            distinguished_name=f"CN=Finance Share,{users_dn}",
            scope="ou:pilot",
            sam_account_name="Finance Share",
        ),
        "00000000-0000-0000-0000-000000000503": DirectoryRecord(
            id="00000000-0000-0000-0000-000000000503",
            parent_id="00000000-0000-0000-0000-000000000109",
            object_type="group",
            name="Domain Admins",
            distinguished_name=f"CN=Domain Admins,{users_dn}",
            scope="ou:pilot",
            sam_account_name="Domain Admins",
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
        self._members: dict[str, set[str]] = {
            "00000000-0000-0000-0000-000000000501": {
                "00000000-0000-0000-0000-000000000201",
                "00000000-0000-0000-0000-000000000202",
            },
            "00000000-0000-0000-0000-000000000502": {"00000000-0000-0000-0000-000000000203"},
            "00000000-0000-0000-0000-000000000503": set(),
        }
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
        return self._in_scope("user", scopes)

    def list_computers(self, scopes: set[str]) -> list[DirectoryRecord]:
        return self._in_scope("computer", scopes)

    def list_groups(self, scopes: set[str]) -> list[DirectoryRecord]:
        return self._in_scope("group", scopes)

    def _in_scope(self, object_type: str, scopes: set[str]) -> list[DirectoryRecord]:
        return [
            record
            for record in self._records.values()
            if record.object_type == object_type
            and record.scope is not None
            and record.scope in scopes
        ]

    def search(
        self, scopes: set[str], query: str, object_type: SearchType | None, limit: int
    ) -> list[DirectoryRecord]:
        needle = query.strip().lower()
        types = (object_type,) if object_type else ("user", "computer", "group")
        matches = [
            record
            for record in self._records.values()
            if record.object_type in types
            and record.scope is not None
            and record.scope in scopes
            and (
                needle in record.name.lower()
                or needle in (record.sam_account_name or "").lower()
            )
        ]
        return sorted(matches, key=lambda record: record.name.lower())[:limit]

    def groups_of(self, record: DirectoryRecord) -> list[DirectoryRecord]:
        return sorted(
            (
                self._records[group_id]
                for group_id, members in self._members.items()
                if record.id in members
            ),
            key=lambda group: group.name.lower(),
        )

    def add_member(self, group: DirectoryRecord, member: DirectoryRecord) -> bool:
        self._require_group(group)
        with self._lock:
            members = self._members.setdefault(group.id, set())
            if member.id in members:
                return False
            members.add(member.id)
            return True

    def remove_member(self, group: DirectoryRecord, member: DirectoryRecord) -> bool:
        self._require_group(group)
        with self._lock:
            members = self._members.setdefault(group.id, set())
            if member.id not in members:
                return False
            members.discard(member.id)
            return True

    def create_user(self, parent: DirectoryRecord, spec: NewUser, password: str) -> DirectoryRecord:
        if parent.object_type != "ou":
            raise TargetNotFound("Destination is not an organizational unit")
        check_password_policy(password)
        with self._lock:
            for record in self._records.values():
                if (record.sam_account_name or "").lower() == spec.sam_account_name.lower():
                    raise ObjectExists("An account with that logon name already exists")
                if record.parent_id == parent.id and record.name.lower() == spec.display_name.lower():
                    raise ObjectExists("An object with that name already exists in the OU")
            record = DirectoryRecord(
                id=str(uuid4()),
                parent_id=parent.id,
                object_type="user",
                name=spec.display_name,
                distinguished_name=f"CN={spec.display_name},{parent.distinguished_name}",
                scope=parent.scope,
                account_locked=False,
                enabled=spec.enabled,
                sam_account_name=spec.sam_account_name,
            )
            self._records[record.id] = record
            return record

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
        self._require_account(record)
        with self._lock:
            current = self._records[record.id]
            if not current.enabled:
                return False
            self._records[record.id] = replace(current, enabled=False)
            return True

    def enable(self, record: DirectoryRecord) -> bool:
        self._require_account(record)
        with self._lock:
            current = self._records[record.id]
            if current.enabled:
                return False
            self._records[record.id] = replace(current, enabled=True)
            return True

    def move(self, record: DirectoryRecord, destination_dn: str) -> DirectoryRecord:
        self._require_account(record)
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

    def force_password_change(self, record: DirectoryRecord) -> None:
        self._require_user(record)
        with self._lock:
            current = self._records[record.id]
            self._records[record.id] = replace(current, must_change_password=True)

    def set_expiration(
        self, record: DirectoryRecord, expires_at: datetime | None
    ) -> DirectoryRecord:
        self._require_user(record)
        with self._lock:
            current = self._records[record.id]
            updated = replace(current, account_expires_at=expires_at)
            self._records[record.id] = updated
            return updated

    def update_user_profile(
        self,
        record: DirectoryRecord,
        *,
        title: str | None = None,
        department: str | None = None,
        telephone_number: str | None = None,
        allowed_workstations: str | None = None,
    ) -> DirectoryRecord:
        self._require_user(record)
        with self._lock:
            current = self._records[record.id]
            updated = replace(
                current,
                title=title,
                department=department,
                telephone_number=telephone_number,
                allowed_workstations=allowed_workstations,
            )
            self._records[record.id] = updated
            return updated

    def members_of(self, group: DirectoryRecord) -> list[DirectoryRecord]:
        self._require_group(group)
        member_ids = self._members.get(group.id, set())
        return sorted(
            (self._records[mid] for mid in member_ids if mid in self._records),
            key=lambda item: item.name.lower(),
        )

    def create_ou(self, parent: DirectoryRecord, name: str) -> DirectoryRecord:
        if parent.object_type != "ou":
            raise TargetNotFound("Parent is not an organizational unit")
        cleaned = name.strip()
        with self._lock:
            for item in self._records.values():
                if item.parent_id == parent.id and item.name.lower() == cleaned.lower():
                    raise ObjectExists("An object with that name already exists in the OU")
            record = DirectoryRecord(
                id=str(uuid4()),
                parent_id=parent.id,
                object_type="ou",
                name=cleaned,
                distinguished_name=f"OU={cleaned},{parent.distinguished_name}",
                scope=parent.scope,
            )
            self._records[record.id] = record
            return record

    def delete_ou(self, record: DirectoryRecord) -> None:
        if record.object_type != "ou":
            raise TargetNotFound("Directory object is not an organizational unit")
        with self._lock:
            if any(item.parent_id == record.id for item in self._records.values()):
                raise DirectoryError("Organizational unit is not empty")
            self._records.pop(record.id, None)

    def create_group(self, parent: DirectoryRecord, name: str) -> DirectoryRecord:
        if parent.object_type != "ou":
            raise TargetNotFound("Destination is not an organizational unit")
        cleaned = name.strip()
        with self._lock:
            for item in self._records.values():
                if item.object_type == "group" and item.name.lower() == cleaned.lower():
                    raise ObjectExists("A group with that name already exists")
            record = DirectoryRecord(
                id=str(uuid4()),
                parent_id=parent.id,
                object_type="group",
                name=cleaned,
                distinguished_name=f"CN={cleaned},{parent.distinguished_name}",
                scope=parent.scope,
                sam_account_name=cleaned,
            )
            self._records[record.id] = record
            self._members[record.id] = set()
            return record

    def delete_group(self, record: DirectoryRecord) -> None:
        self._require_group(record)
        with self._lock:
            self._records.pop(record.id, None)
            self._members.pop(record.id, None)

    def get_laps_password(self, record: DirectoryRecord) -> LapsPassword:
        if record.object_type != "computer":
            raise TargetNotFound("Directory object is not a computer account")
        return LapsPassword(
            computer_id=record.id,
            computer_name=record.name,
            account_name="Administrator",
            password=f"Laps-{record.name[-2:]}-9xK!4mQ2",
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        )

    @staticmethod
    def _require_user(record: DirectoryRecord) -> None:
        if record.object_type != "user":
            raise TargetNotFound("Directory object is not a user account")

    @staticmethod
    def _require_account(record: DirectoryRecord) -> None:
        if record.object_type not in ACCOUNT_TYPES:
            raise TargetNotFound("Directory object is not a user or computer account")

    @staticmethod
    def _require_group(record: DirectoryRecord) -> None:
        if record.object_type != "group":
            raise TargetNotFound("Directory object is not a group")


_UNAVAILABLE = "Active Directory integration is not configured"


class DisabledDirectory:
    """Stands in for LDAPS until the lab transport gate passes.

    Every call fails the same way, so the API answers 503 instead of
    pretending an empty directory exists.
    """

    def __getattr__(self, name: str):
        def unavailable(*_args, **_kwargs):
            raise DirectoryUnavailable(_UNAVAILABLE)

        return unavailable


@lru_cache
def get_directory() -> Directory:
    settings = get_settings()
    if settings.ad_ldap_host and settings.ad_ldap_bind_dn and settings.ad_ldap_bind_password:
        from app.ad_ldap import LdapDirectory

        return LdapDirectory(settings)
    if settings.fixture_mode:
        return FixtureDirectory()
    return DisabledDirectory()


def reset_directory() -> None:
    """Drop cached state. Tests call this between cases."""
    get_directory.cache_clear()
