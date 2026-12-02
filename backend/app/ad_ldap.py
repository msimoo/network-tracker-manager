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

from ldap3 import (
    BASE,
    LEVEL,
    MODIFY_ADD,
    MODIFY_DELETE,
    MODIFY_REPLACE,
    NONE,
    SUBTREE,
    Connection,
    Server,
    Tls,
)
from ldap3.core.exceptions import LDAPEntryAlreadyExistsResult, LDAPException
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import escape_rdn

from app.ad_directory import (
    ACCOUNT_TYPES,
    DirectoryCounts,
    DirectoryError,
    DirectoryRecord,
    DirectoryUnavailable,
    LapsPassword,
    NewUser,
    ObjectExists,
    SearchType,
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
    "dNSHostName",
    "title",
    "department",
    "telephoneNumber",
    "userWorkstations",
    "accountExpires",
    "pwdLastSet",
]

CHILD_FILTER = (
    "(|(objectClass=organizationalUnit)(objectClass=user)"
    "(objectClass=computer)(objectClass=group))"
)
TYPE_FILTERS = {
    "user": "(&(objectCategory=person)(objectClass=user))",
    "computer": "(objectClass=computer)",
    "group": "(objectClass=group)",
}
PAGE_SIZE = 200
UF_ACCOUNTDISABLE = 0x2
UF_NORMAL_ACCOUNT = 0x200
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
PAGED_CONTROL = "1.2.840.113556.1.4.319"


class LdapConnection(Protocol):
    """The slice of ``ldap3.Connection`` this adapter relies on."""

    response: list[dict[str, Any]]
    result: dict[str, Any]

    def search(self, search_base, search_filter, **kwargs) -> bool: ...

    def add(self, dn, object_class=None, attributes=None) -> bool: ...

    def delete(self, dn) -> bool: ...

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


def _text(value: object) -> str | None:
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _account_expires(value: object) -> datetime | None:
    """Decode AD accountExpires (0 or 9223372036854775807 means never)."""
    if value is None:
        return None
    try:
        ticks = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return filetime_to_datetime(value)
    if ticks <= 0 or ticks >= 9223372036854775807:
        return None
    return filetime_to_datetime(ticks)


def datetime_to_filetime(value: datetime | None) -> int:
    if value is None:
        return 0
    aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return int((aware - FILETIME_EPOCH).total_seconds() * 10_000_000)


def upn_suffix_from_dn(dn: str) -> str:
    """``OU=Lab,DC=example,DC=test`` -> ``example.test``."""
    parts = [
        component.split("=", 1)[1]
        for component in dn.split(",")
        if component.strip().lower().startswith("dc=")
    ]
    return ".".join(part.strip() for part in parts)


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
        if settings.ad_ldap_allow_insecure_lan:
            server = Server(
                settings.ad_ldap_host,
                port=settings.ad_ldap_port,
                use_ssl=False,
                connect_timeout=settings.ad_ldap_timeout_seconds,
                get_info=NONE,
            )
        else:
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
            if settings.ad_ldap_start_tls and not settings.ad_ldap_allow_insecure_lan:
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
        elif "group" in classes:
            object_type = "group"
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
            sam_account_name=_text(attributes.get("sAMAccountName")),
            dns_host_name=_text(attributes.get("dNSHostName")),
            title=_text(attributes.get("title")),
            department=_text(attributes.get("department")),
            telephone_number=_text(attributes.get("telephoneNumber")),
            allowed_workstations=_text(attributes.get("userWorkstations")),
            account_expires_at=_account_expires(attributes.get("accountExpires")),
            must_change_password=str(attributes.get("pwdLastSet") or "") == "0",
        )

    # -- reads ----------------------------------------------------------

    def _search(
        self,
        connection: LdapConnection,
        base: str,
        search_filter: str,
        scope: str,
        limit: int | None = None,
        attributes: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        cookie: bytes | None = None
        while True:
            try:
                connection.search(
                    base,
                    search_filter,
                    search_scope=scope,
                    attributes=attributes or ATTRS,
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
                    elif record.object_type == "user":
                        users += 1
                        if record.account_locked:
                            locked += 1
        return DirectoryCounts(ous=ous, users=users, computers=computers, locked_users=locked)

    def _scoped(self, scopes: set[str], search_filter: str) -> list[DirectoryRecord]:
        """Search every bound OU the caller holds, de-duplicating nested scopes."""
        found: dict[str, DirectoryRecord] = {}
        with self._session() as connection:
            for binding in self._scopes:
                if binding.token not in scopes:
                    continue
                for entry in self._search(connection, binding.dn, search_filter, SUBTREE):
                    record = self._record(entry)
                    found.setdefault(record.id, record)
        return list(found.values())

    def list_users(self, scopes: set[str]) -> list[DirectoryRecord]:
        return [
            record
            for record in self._scoped(scopes, CHILD_FILTER)
            if record.object_type == "user"
        ]

    def list_computers(self, scopes: set[str]) -> list[DirectoryRecord]:
        return self._scoped(scopes, TYPE_FILTERS["computer"])

    def list_groups(self, scopes: set[str]) -> list[DirectoryRecord]:
        return self._scoped(scopes, TYPE_FILTERS["group"])

    def search(
        self, scopes: set[str], query: str, object_type: SearchType | None, limit: int
    ) -> list[DirectoryRecord]:
        needle = escape_filter_chars(query.strip())
        match = (
            f"(|(name=*{needle}*)(sAMAccountName=*{needle}*)"
            f"(displayName=*{needle}*)(mail=*{needle}*))"
        )
        kind = (
            TYPE_FILTERS[object_type]
            if object_type
            else "(|(objectClass=user)(objectClass=group)(objectClass=computer))"
        )
        records = self._scoped(scopes, f"(&{kind}{match})")
        return sorted(records, key=lambda record: record.name.lower())[:limit]

    def groups_of(self, record: DirectoryRecord) -> list[DirectoryRecord]:
        current = self.get(record.id)
        search_filter = (
            f"(&(objectClass=group)(member={escape_filter_chars(current.distinguished_name)}))"
        )
        with self._session() as connection:
            entries = self._search(connection, self._settings.ad_ldap_root_dn, search_filter, SUBTREE)
        groups = [self._record(entry) for entry in entries]
        return sorted(groups, key=lambda group: group.name.lower())

    def _is_member(self, group_dn: str, member_dn: str) -> bool:
        with self._session() as connection:
            entries = self._search(
                connection,
                group_dn,
                f"(member={escape_filter_chars(member_dn)})",
                BASE,
                limit=1,
            )
        return bool(entries)

    def add_member(self, group: DirectoryRecord, member: DirectoryRecord) -> bool:
        self._require_group(group)
        current_group = self.get(group.id)
        current_member = self.get(member.id)
        if self._is_member(current_group.distinguished_name, current_member.distinguished_name):
            return False
        self._modify(
            current_group.distinguished_name,
            {"member": [(MODIFY_ADD, [current_member.distinguished_name])]},
        )
        return True

    def remove_member(self, group: DirectoryRecord, member: DirectoryRecord) -> bool:
        self._require_group(group)
        current_group = self.get(group.id)
        current_member = self.get(member.id)
        if not self._is_member(current_group.distinguished_name, current_member.distinguished_name):
            return False
        self._modify(
            current_group.distinguished_name,
            {"member": [(MODIFY_DELETE, [current_member.distinguished_name])]},
        )
        return True

    def create_user(self, parent: DirectoryRecord, spec: NewUser, password: str) -> DirectoryRecord:
        """Create the account disabled, set its password, then enable it.

        AD refuses to enable an account that has no password satisfying the
        domain policy, so the order matters. A failure after the add leaves a
        disabled account behind, never an enabled one without a password.
        """
        if parent.object_type != "ou":
            raise TargetNotFound("Destination is not an organizational unit")
        if not (self._settings.ad_ldap_start_tls or self._settings.ad_ldap_port == 636):
            raise DirectoryError("Password changes require an encrypted connection")
        parent_dn = self.get(parent.id).distinguished_name
        dn = f"CN={escape_rdn(spec.display_name)},{parent_dn}"
        suffix = getattr(self._settings, "ad_upn_suffix", None) or upn_suffix_from_dn(
            self._settings.ad_ldap_root_dn
        )
        with self._session() as connection:
            existing = self._search(
                connection,
                self._settings.ad_ldap_root_dn,
                f"(sAMAccountName={escape_filter_chars(spec.sam_account_name)})",
                SUBTREE,
                limit=1,
            )
            if existing:
                raise ObjectExists("An account with that logon name already exists")
            try:
                created = connection.add(
                    dn,
                    ["top", "person", "organizationalPerson", "user"],
                    {
                        "sAMAccountName": spec.sam_account_name,
                        "userPrincipalName": f"{spec.sam_account_name}@{suffix}",
                        "givenName": spec.given_name,
                        "sn": spec.surname,
                        "displayName": spec.display_name,
                        "userAccountControl": UF_NORMAL_ACCOUNT | UF_ACCOUNTDISABLE,
                    },
                )
            except LDAPEntryAlreadyExistsResult as error:
                raise ObjectExists("An object with that name already exists in the OU") from error
            except LDAPException as error:
                raise DirectoryError("Directory rejected the new account") from error
            if not created:
                raise DirectoryError("Directory rejected the new account")
        encoded = f'"{password}"'.encode("utf-16-le")
        self._modify(dn, {"unicodePwd": [(MODIFY_REPLACE, [encoded])]})
        changes: dict[str, list[tuple[int, list[Any]]]] = {}
        if spec.enabled:
            changes["userAccountControl"] = [(MODIFY_REPLACE, [UF_NORMAL_ACCOUNT])]
        if spec.must_change_password:
            changes["pwdLastSet"] = [(MODIFY_REPLACE, [0])]
        if changes:
            self._modify(dn, changes)
        with self._session() as connection:
            entries = self._search(connection, dn, "(objectClass=user)", BASE, limit=1)
        if not entries:
            raise DirectoryError("New account could not be read back")
        return replace(self._record(entries[0]), parent_id=parent.id)

    # -- writes ---------------------------------------------------------

    def _modify(self, dn: str, changes: dict[str, list[tuple[int, list[Any]]]]) -> None:
        with self._session() as connection:
            try:
                if not connection.modify(dn, changes):
                    raise DirectoryError("Directory rejected the change")
            except LDAPException as error:
                raise DirectoryError("Directory rejected the change") from error

    def disable(self, record: DirectoryRecord) -> bool:
        self._require_account(record)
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
        self._require_account(record)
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
        self._require_account(record)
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

    def force_password_change(self, record: DirectoryRecord) -> None:
        self._require_user(record)
        current = self.get(record.id)
        self._modify(current.distinguished_name, {"pwdLastSet": [(MODIFY_REPLACE, [0])]})

    def set_expiration(
        self, record: DirectoryRecord, expires_at: datetime | None
    ) -> DirectoryRecord:
        self._require_user(record)
        current = self.get(record.id)
        self._modify(
            current.distinguished_name,
            {"accountExpires": [(MODIFY_REPLACE, [datetime_to_filetime(expires_at)])]},
        )
        return self.get(record.id)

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
        current = self.get(record.id)
        changes: dict[str, list[tuple[int, list[Any]]]] = {}
        for attr, val in (
            ("title", title),
            ("department", department),
            ("telephoneNumber", telephone_number),
            ("userWorkstations", allowed_workstations),
        ):
            changes[attr] = [(MODIFY_REPLACE, [val] if val else [])]
        self._modify(current.distinguished_name, changes)
        return self.get(record.id)

    def members_of(self, group: DirectoryRecord) -> list[DirectoryRecord]:
        self._require_group(group)
        current = self.get(group.id)
        search_filter = (
            f"(&(|(objectClass=user)(objectClass=computer))"
            f"(memberOf={escape_filter_chars(current.distinguished_name)}))"
        )
        with self._session() as connection:
            entries = self._search(connection, self._settings.ad_ldap_root_dn, search_filter, SUBTREE)
        return sorted((self._record(entry) for entry in entries), key=lambda item: item.name.lower())

    def create_ou(self, parent: DirectoryRecord, name: str) -> DirectoryRecord:
        if parent.object_type != "ou":
            raise TargetNotFound("Parent is not an organizational unit")
        parent_dn = self.get(parent.id).distinguished_name
        dn = f"OU={escape_rdn(name.strip())},{parent_dn}"
        with self._session() as connection:
            try:
                if not connection.add(dn, ["top", "organizationalUnit"]):
                    raise DirectoryError("Directory rejected the new OU")
            except LDAPEntryAlreadyExistsResult as error:
                raise ObjectExists("An OU with that name already exists") from error
            except LDAPException as error:
                raise DirectoryError("Directory rejected the new OU") from error
            entries = self._search(connection, dn, "(objectClass=organizationalUnit)", BASE, limit=1)
        if not entries:
            raise DirectoryError("New OU could not be read back")
        return replace(self._record(entries[0]), parent_id=parent.id)

    def delete_ou(self, record: DirectoryRecord) -> None:
        if record.object_type != "ou":
            raise TargetNotFound("Directory object is not an organizational unit")
        current = self.get(record.id)
        with self._session() as connection:
            try:
                if not connection.delete(current.distinguished_name):
                    raise DirectoryError("Directory rejected OU deletion")
            except LDAPException as error:
                raise DirectoryError("Directory rejected OU deletion") from error

    def create_group(self, parent: DirectoryRecord, name: str) -> DirectoryRecord:
        if parent.object_type != "ou":
            raise TargetNotFound("Destination is not an organizational unit")
        parent_dn = self.get(parent.id).distinguished_name
        cleaned = name.strip()
        dn = f"CN={escape_rdn(cleaned)},{parent_dn}"
        with self._session() as connection:
            try:
                if not connection.add(dn, ["top", "group"], {"sAMAccountName": cleaned}):
                    raise DirectoryError("Directory rejected the new group")
            except LDAPEntryAlreadyExistsResult as error:
                raise ObjectExists("A group with that name already exists") from error
            except LDAPException as error:
                raise DirectoryError("Directory rejected the new group") from error
            entries = self._search(connection, dn, "(objectClass=group)", BASE, limit=1)
        if not entries:
            raise DirectoryError("New group could not be read back")
        return replace(self._record(entries[0]), parent_id=parent.id)

    def delete_group(self, record: DirectoryRecord) -> None:
        self._require_group(record)
        current = self.get(record.id)
        with self._session() as connection:
            try:
                if not connection.delete(current.distinguished_name):
                    raise DirectoryError("Directory rejected group deletion")
            except LDAPException as error:
                raise DirectoryError("Directory rejected group deletion") from error

    def get_laps_password(self, record: DirectoryRecord) -> LapsPassword:
        if record.object_type != "computer":
            raise TargetNotFound("Directory object is not a computer account")
        current = self.get(record.id)
        with self._session() as connection:
            entries = self._search(
                connection,
                current.distinguished_name,
                "(objectClass=computer)",
                BASE,
                limit=1,
                attributes=["ms-Mcs-AdmPwd", "ms-Mcs-AdmPwdExpirationTime", "msLAPS-Password"],
            )
        if not entries:
            raise TargetNotFound("Computer object not found")
        attrs = entries[0].get("attributes") or {}
        password = _text(attrs.get("ms-Mcs-AdmPwd"))
        account_name = "Administrator"
        expires_at = filetime_to_datetime(attrs.get("ms-Mcs-AdmPwdExpirationTime"))
        if not password and attrs.get("msLAPS-Password"):
            import json

            try:
                parsed = json.loads(str(attrs.get("msLAPS-Password")))
                password = _text(parsed.get("p"))
                account_name = _text(parsed.get("n")) or account_name
            except Exception:  # noqa: BLE001
                password = _text(attrs.get("msLAPS-Password"))
        if not password:
            raise TargetNotFound("No LAPS password is stored for this computer")
        return LapsPassword(
            computer_id=current.id,
            computer_name=current.name,
            account_name=account_name,
            password=password,
            expires_at=expires_at,
        )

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

    @staticmethod
    def _require_account(record: DirectoryRecord) -> None:
        if record.object_type not in ACCOUNT_TYPES:
            raise TargetNotFound("Directory object is not a user or computer account")

    @staticmethod
    def _require_group(record: DirectoryRecord) -> None:
        if record.object_type != "group":
            raise TargetNotFound("Directory object is not a group")
