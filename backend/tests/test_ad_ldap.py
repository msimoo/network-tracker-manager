from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from app.ad_directory import DirectoryError
from app.ad_ldap import (
    UF_ACCOUNTDISABLE,
    LdapDirectory,
    filetime_to_datetime,
    guid_filter,
    is_disabled,
    object_id_from_guid,
)

PILOT_DN = "OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test"
COMPUTERS_DN = "OU=Pilot Computers,OU=AD-NMS Lab,DC=example,DC=test"
ROOT_DN = "OU=AD-NMS Lab,DC=example,DC=test"


def settings(**overrides) -> SimpleNamespace:
    values = {
        "ad_ldap_host": "dc01.example.test",
        "ad_ldap_port": 636,
        "ad_ldap_start_tls": False,
        "ad_ldap_ca_bundle": "ca.pem",
        "ad_ldap_bind_dn": "CN=svc-adnms,OU=Service,DC=example,DC=test",
        "ad_ldap_bind_password": SimpleNamespace(get_secret_value=lambda: "secret"),
        "ad_ldap_root_dn": ROOT_DN,
        "ad_ldap_scope_map": {"ou:pilot": PILOT_DN, "ou:lab": ROOT_DN},
        "ad_ldap_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def to_filetime(value: datetime) -> int:
    epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    return int((value - epoch).total_seconds() * 10_000_000)


def entry(
    dn: str,
    name: str,
    classes: list[str],
    guid: str | None = None,
    uac: int = 512,
    last_logon: datetime | None = None,
    lockout: int = 0,
) -> dict:
    return {
        "type": "searchResEntry",
        "dn": dn,
        "attributes": {
            "objectGUID": UUID(guid or str(uuid4())).bytes_le,
            "name": name,
            "objectClass": classes,
            "userAccountControl": uac,
            "lastLogonTimestamp": to_filetime(last_logon) if last_logon else 0,
            "lockoutTime": lockout,
        },
    }


class FakeConnection:
    def __init__(self, entries: list[dict]) -> None:
        self.entries = entries
        self.response = []
        self.result = {}
        self.searches: list[tuple[str, str, dict]] = []
        self.modified: list[tuple[str, dict]] = []
        self.renamed: list[tuple[str, str, str]] = []
        self.unbound = False

    def search(self, base, search_filter, **kwargs):
        self.searches.append((base, search_filter, kwargs))
        self.response = list(self.entries)
        self.result = {
            "controls": {"1.2.840.113556.1.4.319": {"value": {"cookie": b""}}}
        }
        return True

    def modify(self, dn, changes):
        self.modified.append((dn, changes))
        return True

    def modify_dn(self, dn, relative_dn=None, new_superior=None):
        self.renamed.append((dn, relative_dn, new_superior))
        return True

    def unbind(self):
        self.unbound = True


def build(entries: list[dict], **overrides) -> tuple[LdapDirectory, FakeConnection]:
    connection = FakeConnection(entries)
    directory = LdapDirectory(settings(**overrides), connection_factory=lambda: connection)
    return directory, connection


def test_filetime_round_trip() -> None:
    moment = datetime(2026, 7, 22, 10, 30, tzinfo=timezone.utc)

    assert filetime_to_datetime(to_filetime(moment)) == moment
    assert filetime_to_datetime(0) is None
    assert filetime_to_datetime(None) is None


def test_account_control_flag() -> None:
    assert is_disabled(512) is False
    assert is_disabled(514) is True
    assert is_disabled(512 | UF_ACCOUNTDISABLE) is True
    assert is_disabled(None) is False


def test_guid_filter_escapes_sixteen_bytes() -> None:
    identifier = str(uuid4())

    value = guid_filter(identifier)

    assert value.startswith("(objectGUID=")
    assert value.count("\\") == 16
    assert object_id_from_guid(UUID(identifier).bytes_le) == identifier


def test_scope_uses_the_longest_matching_ou() -> None:
    directory, _ = build([])

    assert directory.scope_for_dn(f"CN=Alice,{PILOT_DN}") == "ou:pilot"
    assert directory.scope_for_dn(f"OU=Something,{ROOT_DN}") == "ou:lab"
    assert directory.scope_for_dn("CN=Outside,DC=elsewhere,DC=test") is None


def test_lists_direct_children_and_links_the_parent() -> None:
    child = entry(f"CN=Alice Helpdesk Test,{PILOT_DN}", "Alice Helpdesk Test", ["top", "person", "user"])
    directory, connection = build([child])
    parent_id = str(uuid4())

    records = directory.list_children(parent_id)

    # First the parent is resolved by GUID from the root, then its children
    # are read one level down.
    assert connection.searches[0][0] == ROOT_DN
    assert connection.searches[0][2]["search_scope"] == "SUBTREE"
    assert connection.searches[1][2]["search_scope"] == "LEVEL"
    assert records[0].parent_id == parent_id
    assert records[0].object_type == "user"


def test_maps_disabled_locked_and_inactive_users() -> None:
    moment = datetime(2026, 7, 22, tzinfo=timezone.utc)
    child = entry(
        f"CN=Alice,{PILOT_DN}",
        "Alice",
        ["top", "person", "user"],
        uac=514,
        last_logon=moment,
        lockout=133_000_000_000_000_000,
    )
    directory, _ = build([child])

    record = directory.get(str(UUID(bytes_le=child["attributes"]["objectGUID"])))

    assert record.enabled is False
    assert record.account_locked is True
    assert record.last_logon_at == moment
    assert record.scope == "ou:pilot"


def test_disable_preserves_other_account_flags() -> None:
    child = entry(f"CN=Alice,{PILOT_DN}", "Alice", ["top", "person", "user"], uac=66048)
    directory, connection = build([child])
    record = directory.get(str(UUID(bytes_le=child["attributes"]["objectGUID"])))

    changed = directory.disable(record)

    assert changed is True
    dn, changes = connection.modified[0]
    assert dn == f"CN=Alice,{PILOT_DN}"
    assert changes["userAccountControl"][0][1] == [66048 | UF_ACCOUNTDISABLE]


def test_reset_password_sends_utf16_quoted_value() -> None:
    child = entry(f"CN=Alice,{PILOT_DN}", "Alice", ["top", "person", "user"])
    directory, connection = build([child])
    record = directory.get(str(UUID(bytes_le=child["attributes"]["objectGUID"])))

    directory.reset_password(record, "CorrectHorse12!")

    _, changes = connection.modified[0]
    assert changes["unicodePwd"][0][1] == ['"CorrectHorse12!"'.encode("utf-16-le")]


def test_password_change_requires_encryption() -> None:
    child = entry(f"CN=Alice,{PILOT_DN}", "Alice", ["top", "person", "user"])
    directory, _ = build([child], ad_ldap_port=389, ad_ldap_start_tls=False)
    record = directory.get(str(UUID(bytes_le=child["attributes"]["objectGUID"])))

    try:
        directory.reset_password(record, "CorrectHorse12!")
    except DirectoryError as error:
        assert "encrypted" in str(error)
    else:
        raise AssertionError("password change unexpectedly allowed")


def test_move_uses_the_current_dn_and_destination() -> None:
    child = entry(f"CN=Alice,{PILOT_DN}", "Alice", ["top", "person", "user"])
    directory, connection = build([child])
    record = directory.get(str(UUID(bytes_le=child["attributes"]["objectGUID"])))

    directory.move(record, COMPUTERS_DN)

    assert connection.renamed[0] == (f"CN=Alice,{PILOT_DN}", "CN=Alice", COMPUTERS_DN)


def test_summary_counts_only_configured_scopes() -> None:
    entries = [
        entry(f"OU=Pilot Users,{ROOT_DN}", "Pilot Users", ["top", "organizationalUnit"]),
        entry(f"CN=Alice,{PILOT_DN}", "Alice", ["top", "person", "user"], lockout=1),
        entry(f"CN=Bob,{PILOT_DN}", "Bob", ["top", "person", "user"]),
        entry(f"CN=PC01,{PILOT_DN}", "PC01", ["top", "person", "user", "computer"]),
    ]
    directory, _ = build(entries)

    counts = directory.summary({"ou:pilot"})

    assert counts.users == 2
    assert counts.computers == 1
    assert counts.locked_users == 1
    assert counts.ous == 1


def test_searches_are_paged() -> None:
    child = entry(f"CN=Alice,{PILOT_DN}", "Alice", ["top", "person", "user"])
    directory, connection = build([child])

    directory.list_children(str(uuid4()))

    assert connection.searches[0][2]["paged_size"] == 200
