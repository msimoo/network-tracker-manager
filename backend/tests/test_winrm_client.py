import pytest

from app.winrm_client import INVENTORY_SCRIPT, WinrmError, parse_inventory


def test_parses_and_deduplicates_registry_views() -> None:
    payload = """
    {"host": "LAB-CLIENT-01", "os_name": "Windows 11 Pro", "os_version": "10.0.22631",
     "items": [
       {"name": "7-Zip", "version": "23.01", "publisher": "Igor Pavlov", "view": "64"},
       {"name": "7-Zip", "version": "23.01", "publisher": "Igor Pavlov", "view": "32"},
       {"name": "Microsoft Edge", "version": "120.0", "publisher": "Microsoft", "view": "64"}
     ]}
    """

    result = parse_inventory(payload)

    assert result.host == "LAB-CLIENT-01"
    assert result.os_name == "Windows 11 Pro"
    assert [item.name for item in result.items] == ["7-Zip", "Microsoft Edge"]
    assert result.items[0].registry_view == "64"


def test_accepts_a_single_item_object() -> None:
    payload = """
    {"host": "PC1", "items": {"name": "Notepad++", "version": "8.6", "publisher": "Don Ho", "view": "64"}}
    """

    result = parse_inventory(payload)

    assert len(result.items) == 1
    assert result.items[0].name == "Notepad++"


def test_drops_entries_without_a_name() -> None:
    payload = """
    {"host": "PC1", "items": [
      {"name": "  ", "version": "1"},
      {"name": "Real App", "version": "1", "publisher": "Vendor", "view": "64"}
    ]}
    """

    result = parse_inventory(payload)

    assert [item.name for item in result.items] == ["Real App"]


def test_strips_a_byte_order_mark() -> None:
    result = parse_inventory('\ufeff{"host": "PC1", "items": []}')

    assert result.host == "PC1"
    assert result.items == []


def test_rejects_empty_and_broken_payloads() -> None:
    with pytest.raises(WinrmError):
        parse_inventory("   ")
    with pytest.raises(WinrmError):
        parse_inventory("not json")
    with pytest.raises(WinrmError):
        parse_inventory("[1, 2, 3]")


def test_script_reads_both_views_and_emits_json() -> None:
    assert "WOW6432Node" in INVENTORY_SCRIPT
    assert "CurrentVersion\\Uninstall" in INVENTORY_SCRIPT
    assert "ConvertTo-Json" in INVENTORY_SCRIPT
    assert "Get-ItemProperty" in INVENTORY_SCRIPT
    # Read-only: no write verbs or remoting calls in the payload.
    for forbidden in ("Remove-Item", "Set-ItemProperty", "New-Item", "Invoke-Command", "Start-Process"):
        assert forbidden not in INVENTORY_SCRIPT
