"""Constrained WinRM inventory collection.

The remote script is fixed and read-only: it reads the two uninstall registry
views and the OS caption, then prints one JSON document. Nothing from the
request is interpolated into PowerShell, so a host name cannot smuggle in a
command.

The collector is disabled unless ``ADNMS_WINRM_ENABLED`` is set and lab
credentials are configured; without that it fails closed rather than falling
back to an unauthenticated transport.
"""

import json
from dataclasses import dataclass, field

from app.config import get_settings

INVENTORY_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$views = @(
    @{ Path = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"; View = "64" },
    @{ Path = "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*"; View = "32" }
)
$items = foreach ($entry in $views) {
    Get-ItemProperty -Path $entry.Path -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName } |
        ForEach-Object {
            [pscustomobject]@{
                name      = [string]$_.DisplayName
                version   = [string]$_.DisplayVersion
                publisher = [string]$_.Publisher
                view      = [string]$entry.View
            }
        }
}
$os = Get-CimInstance Win32_OperatingSystem
[pscustomobject]@{
    host       = [string]$env:COMPUTERNAME
    os_name    = [string]$os.Caption
    os_version = [string]$os.Version
    items      = @($items)
} | ConvertTo-Json -Depth 4 -Compress
"""


class WinrmError(Exception):
    """Collection failure with a sanitized, operator-facing message."""


@dataclass(frozen=True)
class SoftwareRecord:
    name: str
    version: str | None
    publisher: str | None
    registry_view: str


@dataclass(frozen=True)
class InventoryResult:
    host: str | None
    os_name: str | None
    os_version: str | None
    items: list[SoftwareRecord] = field(default_factory=list)


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_inventory(payload: str) -> InventoryResult:
    """Parse the collector's JSON, de-duplicating views and dropping blanks.

    PowerShell collapses a single-element array into a bare object, so both
    shapes are accepted. The same application registered in both registry views
    is kept once, preferring the 64-bit entry.
    """
    text = payload.strip().lstrip("\ufeff")
    if not text:
        raise WinrmError("Inventory returned no data")
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise WinrmError("Inventory returned unreadable data") from error
    if not isinstance(document, dict):
        raise WinrmError("Inventory returned an unexpected shape")

    raw_items = document.get("items") or []
    if isinstance(raw_items, dict):
        raw_items = [raw_items]
    if not isinstance(raw_items, list):
        raise WinrmError("Inventory returned an unexpected item list")

    collected: dict[tuple[str, str, str], SoftwareRecord] = {}
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        name = _text(raw.get("name"))
        if not name:
            continue
        version = _text(raw.get("version"))
        publisher = _text(raw.get("publisher"))
        view = _text(raw.get("view")) or "64"
        key = (name.lower(), (version or "").lower(), (publisher or "").lower())
        candidate = SoftwareRecord(name=name, version=version, publisher=publisher, registry_view=view)
        existing = collected.get(key)
        if existing is None or (existing.registry_view != "64" and view == "64"):
            collected[key] = candidate

    return InventoryResult(
        host=_text(document.get("host")),
        os_name=_text(document.get("os_name")),
        os_version=_text(document.get("os_version")),
        items=sorted(collected.values(), key=lambda item: item.name.lower()),
    )


def collect_inventory(host: str) -> InventoryResult:
    settings = get_settings()
    if not settings.winrm_enabled:
        raise WinrmError("WinRM collection is disabled")
    if not settings.winrm_user or settings.winrm_password is None:
        raise WinrmError("WinRM credentials are not configured")

    import winrm  # imported lazily so the module loads without the dependency

    try:
        session = winrm.Session(
            host,
            auth=(settings.winrm_user, settings.winrm_password.get_secret_value()),
            transport=settings.winrm_transport,
            operation_timeout_sec=settings.winrm_operation_timeout_seconds,
            read_timeout_sec=settings.winrm_operation_timeout_seconds + 10,
        )
        result = session.run_ps(INVENTORY_SCRIPT)
    except Exception as error:  # noqa: BLE001 - transport errors vary by backend
        raise WinrmError("WinRM connection failed") from error

    if result.status_code != 0:
        raise WinrmError("Inventory script failed on the target")
    return parse_inventory(result.std_out.decode("utf-8", errors="replace"))
