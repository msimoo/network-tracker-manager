"""SNMPv3 authPriv collection for registered network devices.

Only SNMPv3 with authentication and privacy is supported. There is no
implicit fallback to v2c or to noAuthNoPriv: a device that cannot be polled
securely is reported as a collection failure, not silently downgraded.

Collection reads 64-bit interface counters, so a decrease between polls means
a counter reset rather than a wrap. Anything that cannot be expressed
faithfully is omitted and explained by a quality flag downstream.
"""

import asyncio
from dataclasses import dataclass, field

from pysnmp.hlapi.v3arch.asyncio import (
    USM_AUTH_HMAC96_MD5,
    USM_AUTH_HMAC96_SHA,
    USM_AUTH_HMAC128_SHA224,
    USM_AUTH_HMAC192_SHA256,
    USM_AUTH_HMAC256_SHA384,
    USM_AUTH_HMAC384_SHA512,
    USM_PRIV_CBC56_DES,
    USM_PRIV_CBC168_3DES,
    USM_PRIV_CFB128_AES,
    USM_PRIV_CFB192_AES,
    USM_PRIV_CFB256_AES,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    UsmUserData,
    bulk_walk_cmd,
    get_cmd,
)

AUTH_PROTOCOLS = {
    "md5": USM_AUTH_HMAC96_MD5,
    "sha": USM_AUTH_HMAC96_SHA,
    "sha224": USM_AUTH_HMAC128_SHA224,
    "sha256": USM_AUTH_HMAC192_SHA256,
    "sha384": USM_AUTH_HMAC256_SHA384,
    "sha512": USM_AUTH_HMAC384_SHA512,
}

PRIV_PROTOCOLS = {
    "des": USM_PRIV_CBC56_DES,
    "3des": USM_PRIV_CBC168_3DES,
    "aes128": USM_PRIV_CFB128_AES,
    "aes192": USM_PRIV_CFB192_AES,
    "aes256": USM_PRIV_CFB256_AES,
}

OID_SYS_UPTIME = (1, 3, 6, 1, 2, 1, 1, 3, 0)
OID_IF_DESCR = (1, 3, 6, 1, 2, 1, 2, 2, 1, 2)
OID_IF_ADMIN_STATUS = (1, 3, 6, 1, 2, 1, 2, 2, 1, 7)
OID_IF_OPER_STATUS = (1, 3, 6, 1, 2, 1, 2, 2, 1, 8)
OID_IF_NAME = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 1)
OID_IF_HC_IN_OCTETS = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 6)
OID_IF_HC_OUT_OCTETS = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 10)
OID_IF_HIGH_SPEED = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 15)
OID_IF_ALIAS = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1, 18)

WALK_COLUMNS = {
    "if_name": OID_IF_NAME,
    "if_descr": OID_IF_DESCR,
    "if_alias": OID_IF_ALIAS,
    "if_admin": OID_IF_ADMIN_STATUS,
    "if_oper": OID_IF_OPER_STATUS,
    "if_high_speed": OID_IF_HIGH_SPEED,
    "hc_in": OID_IF_HC_IN_OCTETS,
    "hc_out": OID_IF_HC_OUT_OCTETS,
}

ADMIN_STATUS = {1: "up", 2: "down", 3: "testing"}
OPER_STATUS = {1: "up", 2: "down", 3: "testing", 4: "unknown", 5: "dormant", 6: "not_present", 7: "lower_layer_down"}

AUTHORIZATION_ERRORS = {
    "UnknownUserName",
    "UnknownSecurityName",
    "WrongDigest",
    "AuthenticationFailure",
    "AuthenticationError",
    "NoAccessEntry",
    "NoSuchView",
    "NoGroupName",
    "NotInView",
    "UnsupportedSecurityLevel",
    "DecryptionError",
    "EncryptionError",
}

TIMEOUT_ERRORS = {"RequestTimedOut", "EmptyResponse", "NoResponse"}


class SnmpError(Exception):
    """Collection failure with a sanitized, operator-facing message."""


class SnmpTimeout(SnmpError):
    pass


class SnmpAuthorizationError(SnmpError):
    pass


class SnmpIncompleteCounters(SnmpError):
    pass


@dataclass(frozen=True)
class SnmpCredentials:
    username: str
    auth_key: str = field(repr=False)
    priv_key: str = field(repr=False)
    auth_protocol: str = "sha"
    priv_protocol: str = "aes128"
    timeout: float = 2.0
    retries: int = 1
    max_interfaces: int = 512

    def user_data(self) -> UsmUserData:
        auth = AUTH_PROTOCOLS.get(self.auth_protocol.lower())
        priv = PRIV_PROTOCOLS.get(self.priv_protocol.lower())
        if auth is None:
            raise SnmpError(f"Unsupported SNMP authentication protocol: {self.auth_protocol}")
        if priv is None:
            raise SnmpError(f"Unsupported SNMP privacy protocol: {self.priv_protocol}")
        return UsmUserData(
            self.username,
            authKey=self.auth_key,
            privKey=self.priv_key,
            authProtocol=auth,
            privProtocol=priv,
        )


@dataclass(frozen=True)
class InterfaceSnapshot:
    if_index: int
    name: str
    description: str | None
    admin_status: str
    oper_status: str
    speed_mbps: int | None
    in_octets: int
    out_octets: int


@dataclass(frozen=True)
class DeviceSnapshot:
    address: str
    uptime_seconds: int | None
    interfaces: list[InterfaceSnapshot]


def credentials_from_settings(settings) -> SnmpCredentials:
    if not settings.snmp_enabled:
        raise SnmpError("SNMP collection is disabled")
    if not settings.snmp_username or settings.snmp_auth_key is None or settings.snmp_priv_key is None:
        raise SnmpError("SNMP credentials are incomplete")
    return SnmpCredentials(
        username=settings.snmp_username,
        auth_key=settings.snmp_auth_key.get_secret_value(),
        priv_key=settings.snmp_priv_key.get_secret_value(),
        auth_protocol=settings.snmp_auth_protocol,
        priv_protocol=settings.snmp_priv_protocol,
        timeout=settings.snmp_timeout_seconds,
        retries=settings.snmp_retries,
        max_interfaces=settings.snmp_max_interfaces,
    )


def credentials_from_profile(settings, credential) -> SnmpCredentials:
    """Build collector credentials from an encrypted device profile."""
    from app.secrets import SecretBoxError, decrypt_secrets

    try:
        stored = decrypt_secrets(settings, credential.secret_token)
    except SecretBoxError as error:
        raise SnmpError(str(error)) from error
    auth_key = stored.get("auth_key")
    priv_key = stored.get("priv_key")
    if not auth_key or not priv_key:
        raise SnmpError("Stored SNMP credential is incomplete")
    return SnmpCredentials(
        username=credential.username,
        auth_key=auth_key,
        priv_key=priv_key,
        auth_protocol=credential.auth_protocol,
        priv_protocol=credential.priv_protocol,
        timeout=settings.snmp_timeout_seconds,
        retries=settings.snmp_retries,
        max_interfaces=settings.snmp_max_interfaces,
    )


def credentials_for_device(settings, credential=None) -> SnmpCredentials:
    """Resolve the credentials a device should be polled with.

    A device profile wins over the server-wide credentials; without one the
    server defaults apply, so an existing installation keeps working unchanged.
    """
    if not settings.snmp_enabled:
        raise SnmpError("SNMP collection is disabled")
    if credential is not None:
        return credentials_from_profile(settings, credential)
    return credentials_from_settings(settings)


def _map_error(error) -> SnmpError:
    name = type(error).__name__
    if name in TIMEOUT_ERRORS:
        return SnmpTimeout("SNMP request timed out")
    if name in AUTHORIZATION_ERRORS:
        return SnmpAuthorizationError("SNMP credentials were rejected")
    return SnmpError(f"SNMP request failed: {name}")


async def _get_scalar(engine, user, target, context, oid: tuple[int, ...]) -> int | None:
    error, status, _index, binds = await get_cmd(
        engine, user, target, context, ObjectType(ObjectIdentity(oid))
    )
    if error is not None:
        raise _map_error(error)
    if status:
        raise SnmpError("SNMP agent returned an error status")
    if not binds:
        return None
    value = binds[0][1]
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def _walk(
    engine,
    user,
    target,
    context,
    oid: tuple[int, ...],
    limit: int,
) -> dict[int, object]:
    """Bulk-walk one table column and key the values by table index."""
    values: dict[int, object] = {}
    walker = bulk_walk_cmd(
        engine,
        user,
        target,
        context,
        0,
        25,
        ObjectType(ObjectIdentity(oid)),
        lexicographicMode=False,
    )
    async for error, status, _index, binds in walker:
        if error is not None:
            raise _map_error(error)
        if status:
            raise SnmpError("SNMP agent returned an error status")
        for name, value in binds:
            suffix = tuple(name)[len(oid) :]
            if not suffix:
                continue
            values[int(suffix[0])] = value
            if len(values) >= limit:
                return values
    return values


def _text(value) -> str | None:
    if value is None:
        return None
    text = value.prettyPrint() if hasattr(value, "prettyPrint") else str(value)
    return text or None


def _integer(value) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _build_snapshot(address: str, uptime_seconds: int | None, columns: dict[str, dict[int, object]]) -> DeviceSnapshot:
    indices = sorted(set(columns["hc_in"]) & set(columns["hc_out"]))
    if not indices:
        raise SnmpIncompleteCounters(
            "No 64-bit interface counters were returned; the device may only support 32-bit counters"
        )

    interfaces: list[InterfaceSnapshot] = []
    for index in indices:
        name = _text(columns["if_name"].get(index)) or _text(columns["if_descr"].get(index)) or f"if{index}"
        description = _text(columns["if_alias"].get(index)) or _text(columns["if_descr"].get(index))
        high_speed = _integer(columns["if_high_speed"].get(index))
        admin = _integer(columns["if_admin"].get(index))
        oper = _integer(columns["if_oper"].get(index))
        interfaces.append(
            InterfaceSnapshot(
                if_index=index,
                name=name,
                description=None if description == name else description,
                admin_status=ADMIN_STATUS.get(admin, "unknown"),
                oper_status=OPER_STATUS.get(oper, "unknown"),
                speed_mbps=high_speed if high_speed else None,
                in_octets=int(columns["hc_in"][index]),
                out_octets=int(columns["hc_out"][index]),
            )
        )
    return DeviceSnapshot(address=address, uptime_seconds=uptime_seconds, interfaces=interfaces)


async def collect_async(address: str, port: int, credentials: SnmpCredentials) -> DeviceSnapshot:
    engine = SnmpEngine()
    try:
        user = credentials.user_data()
        target = await UdpTransportTarget.create(
            (address, port),
            timeout=credentials.timeout,
            retries=credentials.retries,
        )
        context = ContextData()

        uptime_ticks = await _get_scalar(engine, user, target, context, OID_SYS_UPTIME)
        columns = {
            name: await _walk(engine, user, target, context, oid, credentials.max_interfaces)
            for name, oid in WALK_COLUMNS.items()
        }
    except asyncio.TimeoutError as error:
        raise SnmpTimeout("SNMP request timed out") from error
    finally:
        engine.close_dispatcher()

    return _build_snapshot(address, None if uptime_ticks is None else uptime_ticks // 100, columns)


def collect_device(address: str, port: int, credentials: SnmpCredentials) -> DeviceSnapshot:
    """Synchronous entry point for request handlers and Celery tasks."""
    return asyncio.run(collect_async(address, port, credentials))
