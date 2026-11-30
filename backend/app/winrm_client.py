"""Constrained WinRM inventory collection.

The remote script is fixed and read-only: it reads the two uninstall registry
views and the OS caption, then prints one JSON document. Nothing from the
request is interpolated into PowerShell, so a host name cannot smuggle in a
command.

The collector is disabled unless ``ADNMS_WINRM_ENABLED`` is set and lab
credentials are configured; without that it fails closed rather than falling
back to an unauthenticated transport.
"""

import base64
import json
import re
import socket
from dataclasses import dataclass, field
from typing import Literal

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


def _run_ps(host: str, script: str, *, error_message: str) -> str:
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
        result = session.run_ps(script)
    except Exception as error:  # noqa: BLE001 - transport errors vary by backend
        raise WinrmError("WinRM connection failed") from error

    if result.status_code != 0:
        raise WinrmError(error_message)
    return result.std_out.decode("utf-8", errors="replace")


def collect_inventory(host: str) -> InventoryResult:
    output = _run_ps(host, INVENTORY_SCRIPT, error_message="Inventory script failed on the target")
    return parse_inventory(output)


# -- Fleet control & live telemetry -----------------------------------------

SERVICE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
NETBIOS_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,14}$")
PRINTER_UNC_RE = re.compile(r"^\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9 ._-]+$")
MAC_RE = re.compile(r"^(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$")

HEALTH_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
$nic = Get-CimInstance Win32_NetworkAdapterConfiguration -Filter "IPEnabled=TRUE" | Select-Object -First 1
$ip = if ($nic -and $nic.IPAddress) { ($nic.IPAddress | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' } | Select-Object -First 1) } else { $null }
$uptime = [int]((Get-Date) - $os.LastBootUpTime).TotalSeconds
[pscustomobject]@{
    host           = [string]$env:COMPUTERNAME
    os_name        = [string]$os.Caption
    os_version     = [string]$os.Version
    logged_in_user = [string]$cs.UserName
    uptime_seconds = $uptime
    cpu_percent    = if ($null -ne $cpu) { [math]::Round([double]$cpu, 1) } else { $null }
    memory_total_mb = [int]([math]::Round($os.TotalVisibleMemorySize / 1024))
    memory_free_mb  = [int]([math]::Round($os.FreePhysicalMemory / 1024))
    disk_free_gb   = if ($disk) { [math]::Round($disk.FreeSpace / 1GB, 2) } else { $null }
    disk_total_gb  = if ($disk) { [math]::Round($disk.Size / 1GB, 2) } else { $null }
    ip_address     = [string]$ip
    mac_address    = if ($nic) { [string]$nic.MACAddress } else { $null }
} | ConvertTo-Json -Depth 3 -Compress
"""

SESSIONS_SCRIPT = r"""
$ErrorActionPreference = "SilentlyContinue"
$lines = & quser 2>$null
$result = @()
if ($lines) {
    foreach ($line in ($lines | Select-Object -Skip 1)) {
        $clean = ($line -replace '^>', '').Trim()
        if (-not $clean) { continue }
        $parts = $clean -split '\s+'
        if ($parts.Length -ge 4) {
            $idToken = if ($parts[1] -match '^\d+$') { $parts[1] } elseif ($parts[2] -match '^\d+$') { $parts[2] } else { $null }
            $stateToken = if ($parts[1] -match '^\d+$') { $parts[2] } else { $parts[3] }
            if ($idToken) {
                $result += [pscustomobject]@{
                    username   = [string]$parts[0]
                    session_id = [int]$idToken
                    state      = [string]$stateToken
                }
            }
        }
    }
}
[pscustomobject]@{ sessions = @($result) } | ConvertTo-Json -Depth 3 -Compress
"""

SERVICES_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$items = Get-Service | Select-Object -First 300 | ForEach-Object {
    [pscustomobject]@{
        name         = [string]$_.Name
        display_name = [string]$_.DisplayName
        status       = [string]$_.Status
    }
}
[pscustomobject]@{ services = @($items) } | ConvertTo-Json -Depth 3 -Compress
"""


@dataclass(frozen=True)
class HostHealth:
    host: str | None
    os_name: str | None
    os_version: str | None
    logged_in_user: str | None
    uptime_seconds: int | None
    cpu_percent: float | None
    memory_total_mb: int | None
    memory_free_mb: int | None
    disk_free_gb: float | None
    disk_total_gb: float | None
    ip_address: str | None
    mac_address: str | None


@dataclass(frozen=True)
class UserSessionInfo:
    username: str
    session_id: int
    state: str


@dataclass(frozen=True)
class ServiceInfo:
    name: str
    display_name: str
    status: str


def normalize_mac(mac_address: str) -> str:
    raw = mac_address.strip()
    if not MAC_RE.match(raw):
        raise ValueError("Invalid MAC address")
    hex_only = re.sub(r"[:-]", "", raw).upper()
    return ":".join(hex_only[index : index + 2] for index in range(0, 12, 2))


def build_magic_packet(mac_address: str) -> bytes:
    normalized = normalize_mac(mac_address)
    mac_bytes = bytes.fromhex(normalized.replace(":", ""))
    return b"\xff" * 6 + mac_bytes * 16


def send_wake_on_lan(mac_address: str, broadcast_address: str, port: int = 9) -> str:
    packet = build_magic_packet(mac_address)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast_address, port))
    return f"Magic packet sent to {normalize_mac(mac_address)} via {broadcast_address}:{port}"


def probe_host_tcp(host: str, port: int = 5986, timeout: float = 1.5) -> bool:
    """Fast, rootless reachability check against WinRM (or fallback port)."""
    for candidate_port in (port, 5985, 445):
        try:
            with socket.create_connection((host, candidate_port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _parse_json_object(payload: str, label: str) -> dict:
    text = payload.strip().lstrip("\ufeff")
    if not text:
        raise WinrmError(f"{label} returned no data")
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise WinrmError(f"{label} returned unreadable data") from error
    if not isinstance(document, dict):
        raise WinrmError(f"{label} returned an unexpected shape")
    return document


def _int_or_none(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _float_or_none(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def collect_host_health(host: str) -> HostHealth:
    raw = _run_ps(host, HEALTH_SCRIPT, error_message="Health probe failed on the target")
    doc = _parse_json_object(raw, "Health probe")
    mac = _text(doc.get("mac_address"))
    if mac:
        try:
            mac = normalize_mac(mac)
        except ValueError:
            mac = None
    return HostHealth(
        host=_text(doc.get("host")),
        os_name=_text(doc.get("os_name")),
        os_version=_text(doc.get("os_version")),
        logged_in_user=_text(doc.get("logged_in_user")),
        uptime_seconds=_int_or_none(doc.get("uptime_seconds")),
        cpu_percent=_float_or_none(doc.get("cpu_percent")),
        memory_total_mb=_int_or_none(doc.get("memory_total_mb")),
        memory_free_mb=_int_or_none(doc.get("memory_free_mb")),
        disk_free_gb=_float_or_none(doc.get("disk_free_gb")),
        disk_total_gb=_float_or_none(doc.get("disk_total_gb")),
        ip_address=_text(doc.get("ip_address")),
        mac_address=mac,
    )


def list_sessions(host: str) -> list[UserSessionInfo]:
    raw = _run_ps(host, SESSIONS_SCRIPT, error_message="Session query failed on the target")
    doc = _parse_json_object(raw, "Session query")
    entries = doc.get("sessions") or []
    if isinstance(entries, dict):
        entries = [entries]
    sessions: list[UserSessionInfo] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        username = _text(item.get("username"))
        session_id = _int_or_none(item.get("session_id"))
        state = _text(item.get("state")) or "unknown"
        if username and session_id is not None:
            sessions.append(UserSessionInfo(username=username, session_id=session_id, state=state))
    return sessions


def force_logoff(host: str, session_id: int | None = None) -> str:
    if session_id is not None:
        if not 0 <= session_id <= 65535:
            raise ValueError("Invalid session ID")
        script = f"$ErrorActionPreference = 'Stop'; & logoff {int(session_id)}; 'logged off session {int(session_id)}'"
    else:
        script = (
            "$ErrorActionPreference = 'SilentlyContinue'; "
            "$lines = & quser 2>$null | Select-Object -Skip 1; "
            "$count = 0; "
            "foreach ($line in $lines) { "
            "  $p = (($line -replace '^>','').Trim()) -split '\\s+'; "
            "  $id = if ($p[1] -match '^\\d+$') { $p[1] } elseif ($p[2] -match '^\\d+$') { $p[2] } else { $null }; "
            "  if ($id) { & logoff $id; $count++ } "
            "}; "
            "\"logged off $count session(s)\""
        )
    return _run_ps(host, script, error_message="Force logoff failed on the target").strip()


def run_gpupdate(host: str) -> str:
    script = "$ErrorActionPreference = 'Stop'; & gpupdate /force | Out-String"
    return _run_ps(host, script, error_message="Group Policy refresh failed on the target").strip()[:1000]


def list_services(host: str) -> list[ServiceInfo]:
    raw = _run_ps(host, SERVICES_SCRIPT, error_message="Service listing failed on the target")
    doc = _parse_json_object(raw, "Service listing")
    entries = doc.get("services") or []
    if isinstance(entries, dict):
        entries = [entries]
    result: list[ServiceInfo] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"))
        if not name:
            continue
        result.append(
            ServiceInfo(
                name=name,
                display_name=_text(item.get("display_name")) or name,
                status=_text(item.get("status")) or "Unknown",
            )
        )
    return sorted(result, key=lambda svc: svc.name.lower())


def control_service(
    host: str, service_name: str, action: Literal["start", "stop", "restart"]
) -> str:
    if not SERVICE_NAME_RE.match(service_name):
        raise ValueError("Invalid Windows service name")
    cmdlet = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[action]
    encoded = base64.b64encode(service_name.encode("utf-8")).decode("ascii")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$name = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
        f"{cmdlet} -Name $name -ErrorAction Stop; "
        "(Get-Service -Name $name).Status.ToString()"
    )
    status_text = _run_ps(host, script, error_message=f"Service {action} failed on the target").strip()
    return f"{service_name}: {status_text}"


def power_action(
    host: str,
    action: Literal["restart", "shutdown"],
    delay_seconds: int = 60,
    reason: str = "Scheduled maintenance by DC Admin",
) -> str:
    if not 0 <= delay_seconds <= 3600:
        raise ValueError("Delay must be between 0 and 3600 seconds")
    flag = "/r" if action == "restart" else "/s"
    encoded_reason = base64.b64encode(reason.strip()[:120].encode("utf-8")).decode("ascii")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$msg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded_reason}')); "
        f"& shutdown.exe {flag} /f /t {int(delay_seconds)} /c $msg; "
        f"'{action} scheduled in {int(delay_seconds)}s'"
    )
    return _run_ps(host, script, error_message=f"Remote {action} failed on the target").strip()


def send_message(host: str, message: str) -> str:
    text = message.strip()[:240]
    if not text:
        raise ValueError("Message cannot be empty")
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$msg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
        "& msg.exe * /TIME:60 $msg; 'message delivered'"
    )
    return _run_ps(host, script, error_message="Message delivery failed on the target").strip()


def map_printer(host: str, unc_path: str) -> str:
    cleaned = unc_path.strip()
    if not PRINTER_UNC_RE.match(cleaned):
        raise ValueError("Printer path must be a valid UNC share (\\\\server\\printer)")
    encoded = base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$path = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
        "Add-Printer -ConnectionName $path; "
        "\"mapped $path\""
    )
    return _run_ps(host, script, error_message="Printer mapping failed on the target").strip()


def rename_computer(host: str, new_name: str, restart: bool = False) -> str:
    cleaned = new_name.strip()
    if not NETBIOS_NAME_RE.match(cleaned):
        raise ValueError("Computer name must be 1-15 alphanumeric/hyphen characters")
    encoded = base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
    restart_flag = " -Restart" if restart else ""
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$target = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
        f"Rename-Computer -NewName $target -Force{restart_flag}; "
        "\"renamed to $target\""
    )
    return _run_ps(host, script, error_message="Computer rename failed on the target").strip()


# -- Section 2: Advanced Workstation & Security Controls --------------------

PACKAGE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{2,128}$")
ACCOUNT_NAME_RE = re.compile(r"^[A-Za-z0-9._\\-]{1,128}$")
EVENT_LOGS = ("System", "Application", "Security")

PROCESSES_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$items = Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 80 | ForEach-Object {
    [pscustomobject]@{
        pid       = [int]$_.Id
        name      = [string]$_.ProcessName
        memory_mb = [math]::Round($_.WorkingSet64 / 1MB, 1)
        cpu_sec   = if ($null -ne $_.CPU) { [math]::Round([double]$_.CPU, 1) } else { $null }
    }
}
[pscustomobject]@{ processes = @($items) } | ConvertTo-Json -Depth 3 -Compress
"""

LOCAL_ADMINS_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$members = Get-LocalGroupMember -Group "Administrators" | ForEach-Object {
    [pscustomobject]@{
        name        = [string]$_.Name
        object_class = [string]$_.ObjectClass
        principal_source = [string]$_.PrincipalSource
    }
}
[pscustomobject]@{ members = @($members) } | ConvertTo-Json -Depth 3 -Compress
"""

BITLOCKER_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$vols = Get-BitLockerVolume -ErrorAction SilentlyContinue | ForEach-Object {
    [pscustomobject]@{
        mount_point       = [string]$_.MountPoint
        volume_status     = [string]$_.VolumeStatus
        protection_status = [string]$_.ProtectionStatus
        encryption_pct    = [int]$_.EncryptionPercentage
    }
}
[pscustomobject]@{ volumes = @($vols) } | ConvertTo-Json -Depth 3 -Compress
"""

WINDOWS_UPDATE_CHECK_SCRIPT = r"""
$ErrorActionPreference = "SilentlyContinue"
$pending = (Test-Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending") -or
           (Test-Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired")
$session = New-Object -ComObject Microsoft.Update.Session
$searcher = $session.CreateUpdateSearcher()
$count = 0
try { $count = ($searcher.Search("IsInstalled=0 and Type='Software'")).Updates.Count } catch {}
[pscustomobject]@{
    pending_reboot = [bool]$pending
    missing_updates = [int]$count
} | ConvertTo-Json -Depth 2 -Compress
"""


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str
    memory_mb: float
    cpu_sec: float | None = None


@dataclass(frozen=True)
class EventLogEntry:
    time_created: str
    event_id: int
    level: str
    provider: str
    message: str


@dataclass(frozen=True)
class LocalAdminMember:
    name: str
    object_class: str
    principal_source: str


def list_processes(host: str) -> list[ProcessInfo]:
    raw = _run_ps(host, PROCESSES_SCRIPT, error_message="Process query failed on the target")
    doc = _parse_json_object(raw, "Process query")
    entries = doc.get("processes") or []
    if isinstance(entries, dict):
        entries = [entries]
    result: list[ProcessInfo] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        pid = _int_or_none(item.get("pid"))
        name = _text(item.get("name"))
        if pid is not None and name:
            result.append(
                ProcessInfo(
                    pid=pid,
                    name=name,
                    memory_mb=_float_or_none(item.get("memory_mb")) or 0.0,
                    cpu_sec=_float_or_none(item.get("cpu_sec")),
                )
            )
    return result


def kill_process(host: str, pid: int) -> str:
    if not 4 <= pid <= 4_000_000:
        raise ValueError("Invalid process ID")
    script = f"$ErrorActionPreference = 'Stop'; Stop-Process -Id {int(pid)} -Force; 'terminated PID {int(pid)}'"
    return _run_ps(host, script, error_message="Process termination failed on the target").strip()


def list_event_logs(
    host: str, log_name: Literal["System", "Application", "Security"] = "System", limit: int = 25
) -> list[EventLogEntry]:
    if log_name not in EVENT_LOGS:
        raise ValueError("Log must be System, Application, or Security")
    bounded = max(1, min(int(limit), 100))
    script = (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        f"$ev = Get-WinEvent -LogName '{log_name}' -MaxEvents {bounded} | ForEach-Object {{ "
        "[pscustomobject]@{ time_created = $_.TimeCreated.ToUniversalTime().ToString('o'); "
        "event_id = [int]$_.Id; level = [string]$_.LevelDisplayName; "
        "provider = [string]$_.ProviderName; message = ([string]$_.Message).Substring(0, [math]::Min(240, ([string]$_.Message).Length)) } }; "
        "[pscustomobject]@{ events = @($ev) } | ConvertTo-Json -Depth 3 -Compress"
    )
    raw = _run_ps(host, script, error_message="Event log query failed on the target")
    doc = _parse_json_object(raw, "Event log query")
    entries = doc.get("events") or []
    if isinstance(entries, dict):
        entries = [entries]
    result: list[EventLogEntry] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        result.append(
            EventLogEntry(
                time_created=_text(item.get("time_created")) or "",
                event_id=_int_or_none(item.get("event_id")) or 0,
                level=_text(item.get("level")) or "Information",
                provider=_text(item.get("provider")) or "",
                message=_text(item.get("message")) or "",
            )
        )
    return result


def list_local_admins(host: str) -> list[LocalAdminMember]:
    raw = _run_ps(host, LOCAL_ADMINS_SCRIPT, error_message="Local Administrators query failed")
    doc = _parse_json_object(raw, "Local Administrators query")
    entries = doc.get("members") or []
    if isinstance(entries, dict):
        entries = [entries]
    return [
        LocalAdminMember(
            name=_text(item.get("name")) or "",
            object_class=_text(item.get("object_class")) or "User",
            principal_source=_text(item.get("principal_source")) or "Unknown",
        )
        for item in entries
        if isinstance(item, dict) and _text(item.get("name"))
    ]


def manage_local_admin(host: str, action: Literal["add", "remove"], account: str) -> str:
    cleaned = account.strip()
    if not ACCOUNT_NAME_RE.match(cleaned):
        raise ValueError("Invalid domain/local account name")
    cmdlet = "Add-LocalGroupMember" if action == "add" else "Remove-LocalGroupMember"
    encoded = base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$acct = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
        f"{cmdlet} -Group 'Administrators' -Member $acct; "
        f"\"{action}ed $acct in Administrators\""
    )
    return _run_ps(host, script, error_message="Local Administrators update failed").strip()


def software_package_action(
    host: str, action: Literal["install", "uninstall"], package_id: str
) -> str:
    cleaned = package_id.strip()
    if not PACKAGE_ID_RE.match(cleaned):
        raise ValueError("Invalid package identifier")
    encoded = base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
    extra = "--accept-package-agreements --accept-source-agreements" if action == "install" else ""
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$pkg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}')); "
        f"& winget {action} --id $pkg --exact --silent {extra} | Out-String"
    )
    return _run_ps(host, script, error_message=f"Software {action} failed on the target").strip()[:1000]


def check_windows_update(host: str, install: bool = False) -> tuple[bool, int, str]:
    raw = _run_ps(host, WINDOWS_UPDATE_CHECK_SCRIPT, error_message="Windows Update check failed")
    doc = _parse_json_object(raw, "Windows Update")
    pending = bool(doc.get("pending_reboot"))
    missing = _int_or_none(doc.get("missing_updates")) or 0
    if install:
        _run_ps(
            host,
            "$ErrorActionPreference = 'SilentlyContinue'; & UsoClient StartInteractiveScan; 'scan triggered'",
            error_message="Windows Update trigger failed",
        )
        return pending, missing, f"scan triggered · {missing} update(s) missing · pending_reboot={pending}"
    return pending, missing, f"{missing} update(s) missing · pending_reboot={pending}"


def get_bitlocker_status(host: str) -> str:
    raw = _run_ps(host, BITLOCKER_SCRIPT, error_message="BitLocker query failed on the target")
    doc = _parse_json_object(raw, "BitLocker")
    vols = doc.get("volumes") or []
    if isinstance(vols, dict):
        vols = [vols]
    if not vols:
        return "No BitLocker volumes reported"
    parts = [
        f"{v.get('mount_point','?')}: {v.get('volume_status','?')} ({v.get('encryption_pct',0)}%, {v.get('protection_status','?')})"
        for v in vols
        if isinstance(v, dict)
    ]
    return "; ".join(parts)


def set_usb_storage(host: str, enabled: bool) -> str:
    start_val = 3 if enabled else 4
    state = "enabled" if enabled else "disabled"
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"Set-ItemProperty -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\USBSTOR' -Name Start -Value {start_val}; "
        f"'USB mass storage {state}'"
    )
    return _run_ps(host, script, error_message="USB storage policy update failed").strip()


def network_repair(
    host: str, mode: Literal["flush_dns", "renew_dhcp", "firewall_on", "firewall_off"]
) -> str:
    commands = {
        "flush_dns": "& ipconfig /flushdns | Out-String",
        "renew_dhcp": "& ipconfig /renew | Out-String",
        "firewall_on": "Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled True; 'Firewall enabled'",
        "firewall_off": "Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled False; 'Firewall disabled'",
    }
    if mode not in commands:
        raise ValueError("Unsupported network repair mode")
    return _run_ps(
        host,
        f"$ErrorActionPreference = 'Stop'; {commands[mode]}",
        error_message=f"Network action {mode} failed on the target",
    ).strip()[:1000]


def lock_workstation(host: str) -> str:
    script = "$ErrorActionPreference = 'Stop'; & rundll32.exe user32.dll,LockWorkStation; 'workstation locked'"
    return _run_ps(host, script, error_message="Screen lock failed on the target").strip()


def set_rdp_enabled(host: str, enabled: bool) -> str:
    deny = 0 if enabled else 1
    state = "enabled" if enabled else "disabled"
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"Set-ItemProperty -Path 'HKLM:\\System\\CurrentControlSet\\Control\\Terminal Server' -Name 'fDenyTSConnections' -Value {deny}; "
        f"'RDP {state}'"
    )
    return _run_ps(host, script, error_message="RDP toggle failed on the target").strip()


def set_firewall_quarantine(host: str, isolate: bool) -> str:
    if isolate:
        script = (
            "$ErrorActionPreference = 'Stop'; "
            "New-NetFirewallRule -DisplayName 'ADNMS-Quarantine-BlockOut' -Direction Outbound -Action Block -Profile Any -ErrorAction SilentlyContinue | Out-Null; "
            "New-NetFirewallRule -DisplayName 'ADNMS-Quarantine-AllowWinRM' -Direction Inbound -Protocol TCP -LocalPort 5985,5986 -Action Allow -Profile Any -ErrorAction SilentlyContinue | Out-Null; "
            "'Host quarantined (outbound blocked, WinRM kept open)'"
        )
    else:
        script = (
            "$ErrorActionPreference = 'SilentlyContinue'; "
            "Remove-NetFirewallRule -DisplayName 'ADNMS-Quarantine-BlockOut'; "
            "Remove-NetFirewallRule -DisplayName 'ADNMS-Quarantine-AllowWinRM'; "
            "'Host quarantine lifted'"
        )
    return _run_ps(host, script, error_message="Quarantine rule update failed").strip()
