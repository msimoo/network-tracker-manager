"""Encrypted SNMP credential profiles and per-device polling."""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.database import Base, SessionLocal, engine as db_engine
from app.main import app
from app.models import (
    Alert,
    AlertRule,
    AuditEvent,
    AuthSession,
    InterfaceSample,
    NetworkDevice,
    NetworkInterface,
    SnmpCredential,
)
from app.network_collect import poll_device_now
from app.secrets import SecretBoxError, decrypt_secrets, encrypt_secrets
from app.snmp_client import DeviceSnapshot, InterfaceSnapshot

client = TestClient(app)

DEVICE = "dev-cred-1"
KEY = "test-key-material-that-is-long-enough-123"


def setup_module() -> None:
    Base.metadata.create_all(db_engine)


def teardown_module() -> None:
    Base.metadata.drop_all(db_engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(Alert).delete()
        session.query(AlertRule).delete()
        session.query(InterfaceSample).delete()
        session.query(NetworkInterface).delete()
        session.query(NetworkDevice).delete()
        session.query(SnmpCredential).delete()
        session.query(AuditEvent).delete()
        session.query(AuthSession).delete()
        session.commit()


def authenticate(scopes: list[str] | None = None) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "role": "platform_admin",
            "subject": "fixture-user",
            "scopes": scopes if scopes is not None else ["site:lab-a"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


@pytest.fixture(autouse=True)
def configured_key(monkeypatch):
    monkeypatch.setattr("app.network.settings.secret_key", SecretStr(KEY))


def create_credential(name: str = "lab-profile") -> dict:
    csrf = authenticate()
    response = client.post(
        "/api/v1/network/credentials",
        json={
            "name": name,
            "username": "adnms-probe",
            "auth_protocol": "sha",
            "priv_protocol": "aes128",
            "auth_key": "profile-auth-key",
            "priv_key": "profile-priv-key",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_credential_is_encrypted_at_rest_and_never_returned() -> None:
    created = create_credential()

    assert set(created) == {
        "id",
        "name",
        "username",
        "auth_protocol",
        "priv_protocol",
        "device_count",
    }

    with SessionLocal() as session:
        stored = session.get(SnmpCredential, created["id"])
        assert "profile-auth-key" not in stored.secret_token
        assert "profile-priv-key" not in stored.secret_token
        opened = decrypt_secrets(_settings(), stored.secret_token)
    assert opened == {"auth_key": "profile-auth-key", "priv_key": "profile-priv-key"}

    listing = client.get("/api/v1/network/credentials").json()
    assert listing["configured"] is True
    assert "secret_token" not in listing["items"][0]
    assert "auth_key" not in listing["items"][0]


def _settings() -> Settings:
    return Settings(_env_file=None, fixture_mode=True, secret_key=SecretStr(KEY))


def test_credential_creation_fails_closed_without_a_key(monkeypatch) -> None:
    monkeypatch.setattr("app.network.settings.secret_key", None)
    csrf = authenticate()

    response = client.post(
        "/api/v1/network/credentials",
        json={
            "name": "no-key",
            "username": "probe",
            "auth_key": "profile-auth-key",
            "priv_key": "profile-priv-key",
        },
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]
    with SessionLocal() as session:
        assert session.query(SnmpCredential).count() == 0


def test_a_different_key_cannot_open_a_stored_credential() -> None:
    token = encrypt_secrets(_settings(), {"auth_key": "a", "priv_key": "b"})

    other = Settings(
        _env_file=None, fixture_mode=True, secret_key=SecretStr("another-key-that-is-long-enough-9")
    )

    with pytest.raises(SecretBoxError):
        decrypt_secrets(other, token)


def test_audit_records_the_profile_without_key_material() -> None:
    create_credential()

    with SessionLocal() as session:
        event = (
            session.query(AuditEvent)
            .filter(AuditEvent.action == "network.credential.create")
            .one()
        )
    blob = str(event.details)
    assert "profile-auth-key" not in blob
    assert "profile-priv-key" not in blob
    assert event.details["username"] == "adnms-probe"


def test_a_device_with_a_profile_polls_with_that_profile(monkeypatch) -> None:
    created = create_credential()
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="CRED-SW-01",
                site="lab-a",
                management_address="10.0.0.11",
                credential_id=created["id"],
                collector="snmp",
            )
        )
        session.commit()

    captured: dict[str, object] = {}

    def fake_collect(address, port, credentials):
        captured["address"] = address
        captured["credentials"] = credentials
        return DeviceSnapshot(
            address=address,
            uptime_seconds=120,
            interfaces=[
                InterfaceSnapshot(
                    if_index=1,
                    name="Gi1/0/1",
                    description=None,
                    admin_status="up",
                    oper_status="up",
                    speed_mbps=1000,
                    in_octets=1000,
                    out_octets=500,
                )
            ],
        )

    settings = Settings(
        _env_file=None,
        fixture_mode=True,
        snmp_enabled=True,
        snmp_username="global-user",
        snmp_auth_key=SecretStr("global-auth-key"),
        snmp_priv_key=SecretStr("global-priv-key"),
        secret_key=SecretStr(KEY),
    )
    monkeypatch.setattr("app.network_collect.get_settings", lambda: settings)
    monkeypatch.setattr("app.network_collect.collect_device", fake_collect)

    poll_device_now(DEVICE)

    credentials = captured["credentials"]
    assert credentials.username == "adnms-probe"
    assert credentials.auth_key == "profile-auth-key"
    assert credentials.priv_key == "profile-priv-key"


def test_a_device_without_a_profile_uses_server_credentials(monkeypatch) -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="CRED-SW-02",
                site="lab-a",
                management_address="10.0.0.12",
                collector="snmp",
            )
        )
        session.commit()

    captured: dict[str, object] = {}

    def fake_collect(address, port, credentials):
        captured["credentials"] = credentials
        return DeviceSnapshot(address=address, uptime_seconds=0, interfaces=[])

    settings = Settings(
        _env_file=None,
        fixture_mode=True,
        snmp_enabled=True,
        snmp_username="global-user",
        snmp_auth_key=SecretStr("global-auth-key"),
        snmp_priv_key=SecretStr("global-priv-key"),
        secret_key=SecretStr(KEY),
    )
    monkeypatch.setattr("app.network_collect.get_settings", lambda: settings)
    monkeypatch.setattr("app.network_collect.collect_device", fake_collect)

    poll_device_now(DEVICE)

    assert captured["credentials"].username == "global-user"


def test_delete_refuses_a_profile_that_is_in_use() -> None:
    created = create_credential()
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="CRED-SW-03",
                site="lab-a",
                management_address="10.0.0.13",
                credential_id=created["id"],
                collector="snmp",
            )
        )
        session.commit()
    csrf = authenticate()

    response = client.delete(
        f"/api/v1/network/credentials/{created['id']}", headers={"X-CSRF-Token": csrf}
    )

    assert response.status_code == 409
    assert "still use" in response.json()["detail"]


def test_device_update_switches_address_and_profile() -> None:
    created = create_credential()
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="CRED-SW-04",
                site="lab-a",
                management_address="10.0.0.14",
                collector="snmp",
            )
        )
        session.commit()
    csrf = authenticate()

    response = client.patch(
        f"/api/v1/network/devices/{DEVICE}",
        json={"management_address": "10.0.0.99", "credential_id": created["id"]},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["management_address"] == "10.0.0.99"
    assert body["credential_name"] == "lab-profile"

    with SessionLocal() as session:
        event = (
            session.query(AuditEvent)
            .filter(AuditEvent.action == "network.device.update")
            .one()
        )
    assert "10.0.0.14 -> 10.0.0.99" in str(event.details)


def test_device_update_rejects_a_missing_profile() -> None:
    with SessionLocal() as session:
        session.add(
            NetworkDevice(
                id=DEVICE,
                name="CRED-SW-05",
                site="lab-a",
                management_address="10.0.0.15",
                collector="snmp",
            )
        )
        session.commit()
    csrf = authenticate()

    response = client.patch(
        f"/api/v1/network/devices/{DEVICE}",
        json={"credential_id": "does-not-exist"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 404
