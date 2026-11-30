"""Active Directory access over LDAPS.

TLS is mandatory and certificate validation is never relaxed: the server is
built with an explicit CA bundle and the platform's hostname checks, so an
untrusted issuer or a mismatched name fails the connection instead of silently
degrading to cleartext.

Object identity is the immutable ``objectGUID``. Distinguished names are
reported alongside it, but a rename or move never changes the ID the UI holds.
"""

import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import UUID

from ldap3 import BASE, LEVEL, MODIFY_REPLACE, NONE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException

from app.ad_directory import (
    DirectoryCounts,
    DirectoryError,
    DirectoryRecord,
    DirectoryUnavailable,
    TargetNotFound,
)

ATTRS = [
    "objectGUID",
    "distinguishedName",
    "name",
    "sAMAccountName",
    "objectClass",
    "userAccountControl",
    "lastLogonTimestamp",
    "lockoutTime",
]

CHILD_FILTER = "(|(objectClass=organizationalUnit)(objectClass=user)(objectClass=computer))"
PAGE_SIZE = 200
UF_ACCOUNTDISABLE = 0x2
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
PAGED_CONTROL = "1.2.840.113556.1.4.319"


class LdapConnection(Protocol):
    """The slice of ``ldap3.Connection`` this adapter relies on."""

    response: list[dict[str, Any]]
    result: dict[str, Any]

    def search(self, search_base, search_filter, **kwargs) -> bool: ...

    def modify(self, dn, changes) -> bool: ...

    def modify_dn(self, dn, relative_dn=None, new_superior=None) -> bool: ...

    def unbind(self) -> None: ...


def filetime_to_datetime(value: object) -> datetime | None:
    """Decode a Windows FILETIME (100 ns ticks since 1601) into UTC."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        ticks = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if ticks <= 0:
        return None
    return FILETIME_EPOCH + timedelta(microseconds=ticks // 10)


def is_disabled(user_account_control: object) -> bool:
    try:
        return bool(int(user_account_control) & UF_ACCOUNTDISABLE)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def guid_filter(object_id: str) -> str:
    """AD filter matching one objectGUID, escaped per RFC 4515."""
    raw = UUID(object_id).bytes_le
    return "(objectGUID=" + "".join(f"\\{byte:02x}" for byte in raw) + ")"


def object_id_from_guid(value: object) -> str:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes):
        return str(UUID(bytes_le=value))
    if isinstance(value, str):
        return value
    raise DirectoryError("Directory object has no usable identifier")


def _as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value]
    return [str(value)]


@dataclass(frozen=True)
class ScopeBinding:
    token: str
    dn: str


class LdapDirectory:
    """Directory implementation backed by a real domain controller."""

    def __init__(self, settings, connection_factory: Callable[[], LdapConnection] | None = None) -> None:
        self._settings = settings
        self._connection_factory = connection_factory or self._connect
        self._scopes = [
            ScopeBinding(token=token, dn=dn)
            for token, dn in settings.ad_ldap_scope_map.items()
        ]

    # -- connection -----------------------------------------------------

    def _connect(self) -> LdapConnection:
        settings = self._settings
        tls = Tls(
            validate=ssl.CERT_REQUIRED,
            ca_certs_file=settings.ad_ldap_ca_bundle,
            version=ssl.PROTOCOL_TLS_CLIENT,
        )
        server = Server(
            settings.ad_ldap_host,
            port=settings.ad_ldap_port,
            use_ssl=not settings.ad_ldap_start_tls,
            tls=tls,
            connect_timeout=settings.ad_ldap_timeout_seconds,
            get_info=NONE,
        )
        try:
            connection = Connection(
                server,
                user=settings.ad_ldap_bind_dn,
                password=settings.ad_ldap_bind_password.get_secret_value(),
                authentication="SIMPLE",
                receive_timeout=settings.ad_ldap_timeout_seconds,
                raise_exceptions=True,
            )
            if settings.ad_ldap_start_tls:
                connection.open()
                connection.start_tls()
                connection.bind()
            else:
                connection.bind()
        except LDAPException as error:
            raise DirectoryUnavailable("Directory connection failed") from error
        return connection  # type: ignore[return-value]

    @contextmanager
    def _session(self) -> Iterator[LdapConnection]:
        connection = self._connection_factory()
        try:
            yield connection
        finally:
            try:
                connection.unbind()
            except Exception:  # noqa: BLE001 - a failed unbind must not mask the result
                pass

    # -- mapping --------------------------------------------------------

    def scope_for_dn(self, dn: str) -> str | None:
        lowered = dn.lower()
        matches = [binding for binding in self._scopes if lowered.endswith(binding.dn.lower())]
        if not matches:
            return None
        return max(matches, key=lambda binding: len(binding.dn)).token

    def _record(self, entry: dict[str, Any]) -> DirectoryRecord:
        attributes = entry.get("attributes") or {}
        dn = str(entry.get("dn") or attributes.get("distinguishedName") or "")
        classes = _as_list(attributes.get("objectClass"))
        if "organizationalUnit" in classes:
            object_type = "ou"
        elif "computer" in classes:
            object_type = "computer"
        else:
            object_type = "user"

        enabled = not is_disabled(attributes.get("userAccountControl"))
        locked: bool | None = None
        if object_type == "user":
            try:
                locked = int(attributes.get("lockoutTime") or 0) > 0
            except (TypeError, ValueError):
                locked = False

        return DirectoryRecord(
            id=object_id_from_guid(attributes.get("objectGUID")),
            parent_id=None,
            object_type=object_type,  # type: ignore[arg-type]
            name=str(attributes.get("name") or attributes.get("sAMAccountName") or dn),
            distinguished_name=dn,
            scope=self.scope_for_dn(dn),
            account_locked=locked,
            enabled=enabled,
            last_logon_at=filetime_to_datetime(attributes.get("lastLogonTimestamp"))
            if object_type == "user"
            else None,
        )

    # -- reads ----------------------------------------------------------

    def _search(
        self,
        connection: LdapConnection,
        base: str,
        search_filter: str,
        scope: str,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        cookie: bytes | None = None
        while True:
            try:
                connection.search(
                    base,
                    search_filter,
                    search_scope=scope,
                    attributes=ATTRS,
                    paged_size=PAGE_SIZE,
                    paged_cookie=cookie,
                )
            except LDAPException as error:
                raise DirectoryError("Directory search failed") from error
            entries.extend(
                item for item in connection.response if item.get("type") == "searchResEntry"
            )
            cookie = self._paged_cookie(connection)
            if not cookie or (limit is not None and len(entries) >= limit):
                break
        return entries

    @staticmethod
    def _paged_cookie(connection: LdapConnection) -> bytes:
        result = getattr(connection, "result", None) or {}
        controls = result.get("controls") or {}
        paged = controls.get(PAGED_CONTROL) or {}
        value = paged.get("value") or {}
        return value.get("cookie") or b""

    def _dn_for(self, connection: LdapConnection, object_id: str) -> str:
        entries = self._search(
            connection,
            self._settings.ad_ldap_root_dn,
            guid_filter(object_id),
            SUBTREE,
            limit=1,
        )
        if not entries:
            raise TargetNotFound("Directory object not found")
        return str(entries[0].get("dn"))

    def list_children(self, parent_id: str | None) -> list[DirectoryRecord]:
        with self._session() as connection:
            base = (
                self._settings.ad_ldap_root_dn
                if parent_id is None
                else self._dn_for(connection, parent_id)
            )
            entries = self._search(connection, base, CHILD_FILTER, LEVEL)
        # Direct children by definition, so the parent is known without a lookup.
        return [replace(self._record(entry), parent_id=parent_id) for entry in entries]

    def get(self, object_id: str) -> DirectoryRecord:
        with self._session() as connection:
            entries = self._search(
                connection,
                self._settings.ad_ldap_root_dn,
                guid_filter(object_id),
                SUBTREE,
                limit=1,
            )
        if not entries:
            raise TargetNotFound("Directory object not found")
        return self._record(entries[0])

    def summary(self, scopes: set[str]) -> DirectoryCounts:
        ous = users = computers = locked = 0
        with self._session() as connection:
            for binding in self._scopes:
                if binding.token not in scopes:
                    continue
                for entry in self._search(connection, binding.dn, CHILD_FILTER, SUBTREE):
                    record = self._record(entry)
                    if record.object_type == "ou":
                        ous += 1
                    elif record.object_type == "computer":
                        computers += 1
                    else:
                        users += 1
                        if record.account_locked:
                            locked += 1
        return DirectoryCounts(ous=ous, users=users, computers=computers, locked_users=locked)

    def list_users(self, scopes: set[str]) -> list[DirectoryRecord]:
        users: list[DirectoryRecord] = []
        with self._session() as connection:
            for binding in self._scopes:
                if binding.token not in scopes:
                    continue
                for entry in self._search(connection, binding.dn, CHILD_FILTER, SUBTREE):
                    record = self._record(entry)
                    if record.object_type == "user":
                        users.append(record)
        return users

    # -- writes ---------------------------------------------------------

    def _modify(self, dn: str, changes: dict[str, list[tuple[int, list[Any]]]]) -> None:
        with self._session() as connection:
            try:
                if not connection.modify(dn, changes):
                    raise DirectoryError("Directory rejected the change")
            except LDAPException as error:
                raise DirectoryError("Directory rejected the change") from error

    def disable(self, record: DirectoryRecord) -> bool:
        self._require_user(record)
        current = self.get(record.id)
        if not current.enabled:
            return False
        flags = self._user_account_control(current.distinguished_name)
        self._modify(
            current.distinguished_name,
            {"userAccountControl": [(MODIFY_REPLACE, [flags | UF_ACCOUNTDISABLE])]},
        )
        return True

    def enable(self, record: DirectoryRecord) -> bool:
        self._require_user(record)
        current = self.get(record.id)
        if current.enabled:
            return False
        flags = self._user_account_control(current.distinguished_name)
        self._modify(
            current.distinguished_name,
            {"userAccountControl": [(MODIFY_REPLACE, [flags & ~UF_ACCOUNTDISABLE])]},
        )
        return True

    def unlock(self, record: DirectoryRecord) -> bool:
        self._require_user(record)
        current = self.get(record.id)
        if not current.account_locked:
            return False
        self._modify(current.distinguished_name, {"lockoutTime": [(MODIFY_REPLACE, [0])]})
        return True

    def reset_password(self, record: DirectoryRecord, new_password: str) -> None:
        self._require_user(record)
        if not (self._settings.ad_ldap_start_tls or self._settings.ad_ldap_port == 636):
            raise DirectoryError("Password changes require an encrypted connection")
        current = self.get(record.id)
        encoded = f'"{new_password}"'.encode("utf-16-le")
        self._modify(current.distinguished_name, {"unicodePwd": [(MODIFY_REPLACE, [encoded])]})

    def move(self, record: DirectoryRecord, destination_dn: str) -> DirectoryRecord:
        self._require_user(record)
        current = self.get(record.id)
        relative_dn = current.distinguished_name.split(",", 1)[0]
        with self._session() as connection:
            try:
                if not connection.modify_dn(
                    current.distinguished_name, relative_dn, new_superior=destination_dn
                ):
                    raise DirectoryError("Directory rejected the move")
            except LDAPException as error:
                raise DirectoryError("Directory rejected the move") from error
        return self.get(record.id)

    def _user_account_control(self, dn: str) -> int:
        with self._session() as connection:
            entries = self._search(connection, dn, "(objectClass=user)", BASE, limit=1)
        if not entries:
            raise TargetNotFound("Directory object not found")
        try:
            return int((entries[0].get("attributes") or {}).get("userAccountControl") or 0)
        except (TypeError, ValueError) as error:
            raise DirectoryError("Directory returned an unusable account state") from error

    @staticmethod
    def _require_user(record: DirectoryRecord) -> None:
        if record.object_type != "user":
            raise TargetNotFound("Directory object is not a user account")
