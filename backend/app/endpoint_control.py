"""Scoped remote PC control operations for the DC Admin controller.

Every action records intent in ``endpoint_actions`` and ``audit_events`` before
touching the remote host, enforces strict input validation (delegated to
:mod:`app.winrm_client`), and updates live host telemetry when probed.
"""

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from app.ad_directory import DirectoryError, get_directory
from app.audit import append_audit_event
from app.config import get_settings
from app.database import SessionLocal
from app.models import AuthSession, Endpoint, EndpointAction
from app.winrm_client import (
    EventLogEntry,
    HardwareInfo,
    HostHealth,
    LocalAdminMember,
    ProcessInfo,
    ScheduledTaskInfo,
    ServiceInfo,
    StartupItemInfo,
    UserSessionInfo,
    WinrmError,
    apply_usb_whitelist,
    check_windows_update,
    collect_hardware_info,
    collect_host_health,
    control_scheduled_task,
    control_service,
    disable_startup_item,
    force_logoff,
    get_bitlocker_status,
    get_defender_status,
    kill_process,
    klist_purge,
    list_event_logs,
    list_local_admins,
    list_processes,
    list_scheduled_tasks,
    list_services,
    list_sessions,
    list_startup_items,
    lock_workstation,
    manage_local_admin,
    map_printer,
    network_repair,
    power_action,
    probe_host_tcp,
    push_staged_file,
    rename_computer,
    run_defender_scan,
    run_disk_cleanup,
    run_gpupdate,
    send_message,
    send_wake_on_lan,
    set_firewall_quarantine,
    set_power_plan,
    set_rdp_enabled,
    set_usb_storage,
    software_package_action,
)

POWER_ACTIONS = frozenset(
    {
        "restart",
        "shutdown",
        "logoff",
        "wol",
        "rename",
        "local_admin",
        "usb_storage",
        "usb_whitelist_apply",
        "toggle_rdp",
        "quarantine",
        "unquarantine",
        "push_file",
    }
)
CONTROL_ACTIONS = frozenset(
    {
        "probe",
        "gpupdate",
        "klist_purge",
        "message",
        "map_printer",
        "service_control",
        "kill_process",
        "software_install",
        "software_uninstall",
        "windows_update",
        "bitlocker_status",
        "defender_status",
        "defender_scan",
        "scheduled_task_control",
        "disable_startup_item",
        "disk_cleanup",
        "power_plan",
        "network_repair",
        "lock_screen",
    }
)
ALL_ACTIONS = POWER_ACTIONS | CONTROL_ACTIONS

ActionName = Literal[
    "probe",
    "gpupdate",
    "klist_purge",
    "message",
    "map_printer",
    "service_control",
    "kill_process",
    "software_install",
    "software_uninstall",
    "windows_update",
    "bitlocker_status",
    "defender_status",
    "defender_scan",
    "scheduled_task_control",
    "disable_startup_item",
    "disk_cleanup",
    "power_plan",
    "network_repair",
    "lock_screen",
    "restart",
    "shutdown",
    "logoff",
    "wol",
    "rename",
    "local_admin",
    "usb_storage",
    "usb_whitelist_apply",
    "toggle_rdp",
    "quarantine",
    "unquarantine",
    "push_file",
]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _record_intent(
    actor: AuthSession,
    endpoint: Endpoint,
    action: str,
    parameters: dict[str, object],
    batch_id: str | None = None,
) -> str:
    action_id = str(uuid4())
    with SessionLocal() as session:
        session.add(
            EndpointAction(
                id=action_id,
                endpoint_id=endpoint.id,
                batch_id=batch_id,
                actor_subject=actor.subject,
                action=action,
                parameters=parameters,
                outcome="intent_recorded",
            )
        )
        session.commit()
    append_audit_event(
        actor=actor,
        action=f"endpoint.{action}",
        target_type="endpoint",
        target_id=endpoint.id,
        outcome="intent_recorded",
        correlation_id=batch_id or action_id,
        details={"hostname": endpoint.hostname, "action": action},
    )
    return action_id


def _finish(
    actor: AuthSession,
    endpoint_id: str,
    hostname: str,
    action_id: str,
    action: str,
    outcome: Literal["succeeded", "failed", "rejected"],
    *,
    output: str | None = None,
    detail_code: str | None = None,
    batch_id: str | None = None,
) -> EndpointAction:
    now = _now()
    with SessionLocal() as session:
        row = session.get(EndpointAction, action_id)
        if row is None:
            raise RuntimeError("EndpointAction disappeared")
        row.outcome = outcome
        row.output = output[:2000] if output else None
        row.detail_code = detail_code
        row.updated_at = now
        session.commit()
        session.refresh(row)
        session.expunge(row)
    append_audit_event(
        actor=actor,
        action=f"endpoint.{action}",
        target_type="endpoint",
        target_id=endpoint_id,
        outcome=outcome,
        correlation_id=batch_id or action_id,
        details={
            "hostname": hostname,
            "action": action,
            **({"detail_code": detail_code} if detail_code else {}),
        },
    )
    return row


def run_endpoint_action(
    *,
    actor: AuthSession,
    endpoint: Endpoint,
    action: ActionName,
    parameters: dict[str, object] | None = None,
    batch_id: str | None = None,
) -> tuple[EndpointAction, HostHealth | None]:
    """Execute one remote control action against ``endpoint``.

    Raises ``ValueError`` for invalid parameters and ``WinrmError`` when the
    transport is unavailable or fails on the remote host (after recording the
    failure in ``endpoint_actions`` and ``audit_events``).
    """
    settings = get_settings()
    params = dict(parameters or {})
    action_id = _record_intent(actor, endpoint, action, params, batch_id=batch_id)
    target_host = endpoint.ip_address or endpoint.hostname
    health: HostHealth | None = None

    try:
        if action == "wol":
            if not settings.wol_enabled:
                raise WinrmError("Wake-on-LAN is not configured")
            mac = str(params.get("mac_address") or endpoint.mac_address or "").strip()
            if not mac:
                raise ValueError("Endpoint has no MAC address recorded for Wake-on-LAN")
            broadcast = settings.wol_site_broadcasts.get(
                endpoint.site, settings.wol_broadcast_address
            )
            output = send_wake_on_lan(mac, broadcast, settings.wol_port)

        elif action == "probe":
            if settings.winrm_enabled:
                health = collect_host_health(target_host)
                now = _now()
                with SessionLocal() as session:
                    stored = session.get(Endpoint, endpoint.id)
                    if stored is not None:
                        stored.online = True
                        stored.last_probe_at = now
                        stored.last_seen_at = now
                        stored.os_name = health.os_name or stored.os_name
                        stored.os_version = health.os_version or stored.os_version
                        stored.logged_in_user = health.logged_in_user
                        stored.uptime_seconds = health.uptime_seconds
                        stored.ip_address = health.ip_address or stored.ip_address
                        stored.mac_address = health.mac_address or stored.mac_address
                        if stored.status == "enrolled":
                            stored.status = "ok"
                        session.commit()
                output = (
                    f"online · user={health.logged_in_user or 'none'} · "
                    f"cpu={health.cpu_percent if health.cpu_percent is not None else '?'}%"
                )
            else:
                reachable = probe_host_tcp(
                    target_host, timeout=settings.endpoint_probe_timeout_seconds
                )
                now = _now()
                with SessionLocal() as session:
                    stored = session.get(Endpoint, endpoint.id)
                    if stored is not None:
                        stored.online = reachable
                        stored.last_probe_at = now
                        if reachable:
                            stored.last_seen_at = now
                        session.commit()
                output = "online (TCP reachable)" if reachable else "offline (unreachable)"

        elif action == "gpupdate":
            output = run_gpupdate(target_host)

        elif action == "message":
            text = str(params.get("message") or "")
            output = send_message(target_host, text)

        elif action == "map_printer":
            unc_path = str(params.get("unc_path") or "")
            output = map_printer(target_host, unc_path)

        elif action == "service_control":
            service_name = str(params.get("service_name") or "")
            svc_action = str(params.get("service_action") or "")
            if svc_action not in ("start", "stop", "restart"):
                raise ValueError("service_action must be start, stop, or restart")
            output = control_service(target_host, service_name, svc_action)  # type: ignore[arg-type]

        elif action in ("restart", "shutdown"):
            delay = int(params.get("delay_seconds", settings.endpoint_restart_delay_seconds))
            reason = str(params.get("reason") or "Scheduled maintenance by DC Admin")
            output = power_action(target_host, action, delay_seconds=delay, reason=reason)

        elif action == "logoff":
            raw_sid = params.get("session_id")
            sid = int(raw_sid) if raw_sid is not None else None
            output = force_logoff(target_host, session_id=sid)

        elif action == "rename":
            new_name = str(params.get("new_name") or "")
            restart = bool(params.get("restart", False))
            output = rename_computer(target_host, new_name, restart=restart)
            with SessionLocal() as session:
                stored = session.get(Endpoint, endpoint.id)
                if stored is not None:
                    stored.hostname = new_name.strip()
                    session.commit()

        elif action == "kill_process":
            raw_pid = params.get("pid")
            if raw_pid is None:
                raise ValueError("pid is required")
            output = kill_process(target_host, int(raw_pid))

        elif action in ("software_install", "software_uninstall"):
            package_id = str(params.get("package_id") or "")
            mode = "install" if action == "software_install" else "uninstall"
            output = software_package_action(target_host, mode, package_id)

        elif action == "windows_update":
            install = bool(params.get("install", False))
            pending, _missing, output = check_windows_update(target_host, install=install)
            with SessionLocal() as session:
                stored = session.get(Endpoint, endpoint.id)
                if stored is not None:
                    stored.pending_reboot = pending
                    session.commit()

        elif action == "bitlocker_status":
            output = get_bitlocker_status(target_host)

        elif action == "local_admin":
            mode = str(params.get("mode") or "")
            account = str(params.get("account") or "")
            if mode not in ("add", "remove"):
                raise ValueError("mode must be add or remove")
            output = manage_local_admin(target_host, mode, account)  # type: ignore[arg-type]

        elif action == "usb_storage":
            enabled = bool(params.get("enabled", False))
            output = set_usb_storage(target_host, enabled=enabled)

        elif action == "network_repair":
            mode = str(params.get("mode") or "flush_dns")
            output = network_repair(target_host, mode)  # type: ignore[arg-type]

        elif action == "lock_screen":
            output = lock_workstation(target_host)

        elif action == "toggle_rdp":
            enabled = bool(params.get("enabled", False))
            output = set_rdp_enabled(target_host, enabled=enabled)

        elif action == "klist_purge":
            output = klist_purge(target_host)

        elif action == "defender_status":
            output = get_defender_status(target_host)

        elif action == "defender_scan":
            scan_type = str(params.get("scan_type") or "QuickScan")
            output = run_defender_scan(target_host, scan_type)  # type: ignore[arg-type]

        elif action == "scheduled_task_control":
            task_name = str(params.get("task_name") or "")
            task_action = str(params.get("task_action") or "")
            if task_action not in ("run", "enable", "disable"):
                raise ValueError("task_action must be run, enable, or disable")
            output = control_scheduled_task(target_host, task_name, task_action)  # type: ignore[arg-type]

        elif action == "disable_startup_item":
            name = str(params.get("name") or "")
            location = str(params.get("location") or "")
            output = disable_startup_item(target_host, name, location)

        elif action == "disk_cleanup":
            output = run_disk_cleanup(target_host)

        elif action == "power_plan":
            mode = str(params.get("mode") or "balanced")
            output = set_power_plan(target_host, mode)  # type: ignore[arg-type]

        elif action == "push_file":
            filename = str(params.get("filename") or "")
            content_b64 = str(params.get("content_b64") or "")
            output = push_staged_file(target_host, filename, content_b64)

        elif action == "usb_whitelist_apply":
            from app.models import UsbWhitelistDevice

            with SessionLocal() as session:
                ids = [row.device_id for row in session.query(UsbWhitelistDevice).all()]
            output = apply_usb_whitelist(target_host, ids)

        elif action in ("quarantine", "unquarantine"):
            isolate = action == "quarantine"
            notes: list[str] = []
            if endpoint.ad_object_id:
                try:
                    directory = get_directory()
                    ad_rec = directory.get(endpoint.ad_object_id)
                    if isolate:
                        directory.disable(ad_rec)
                        notes.append("AD computer disabled")
                    else:
                        directory.enable(ad_rec)
                        notes.append("AD computer re-enabled")
                except DirectoryError:
                    notes.append("AD sync skipped")
            if isolate:
                try:
                    notes.append(force_logoff(target_host))
                except WinrmError:
                    pass
            notes.append(set_firewall_quarantine(target_host, isolate=isolate))
            with SessionLocal() as session:
                stored = session.get(Endpoint, endpoint.id)
                if stored is not None:
                    stored.quarantined = isolate
                    session.commit()
            output = " · ".join(notes)

        else:
            raise ValueError(f"Unsupported action: {action}")

    except ValueError as error:
        _finish(
            actor,
            endpoint.id,
            endpoint.hostname,
            action_id,
            action,
            "rejected",
            output=str(error),
            detail_code="invalid_parameters",
            batch_id=batch_id,
        )
        raise
    except (WinrmError, OSError) as error:
        if action == "probe":
            with SessionLocal() as session:
                stored = session.get(Endpoint, endpoint.id)
                if stored is not None:
                    stored.online = False
                    stored.last_probe_at = _now()
                    session.commit()
        _finish(
            actor,
            endpoint.id,
            endpoint.hostname,
            action_id,
            action,
            "failed",
            output=str(error),
            detail_code="transport_failed",
            batch_id=batch_id,
        )
        raise WinrmError(str(error)) from error

    row = _finish(
        actor,
        endpoint.id,
        endpoint.hostname,
        action_id,
        action,
        "succeeded",
        output=output,
        batch_id=batch_id,
    )
    return row, health


def fetch_endpoint_sessions(endpoint: Endpoint) -> list[UserSessionInfo]:
    return list_sessions(endpoint.ip_address or endpoint.hostname)


def fetch_endpoint_services(endpoint: Endpoint) -> list[ServiceInfo]:
    return list_services(endpoint.ip_address or endpoint.hostname)


def fetch_endpoint_processes(endpoint: Endpoint) -> list[ProcessInfo]:
    return list_processes(endpoint.ip_address or endpoint.hostname)


def fetch_endpoint_event_logs(
    endpoint: Endpoint, log_name: Literal["System", "Application", "Security"] = "System", limit: int = 25
) -> list[EventLogEntry]:
    return list_event_logs(endpoint.ip_address or endpoint.hostname, log_name=log_name, limit=limit)


def fetch_endpoint_local_admins(endpoint: Endpoint) -> list[LocalAdminMember]:
    return list_local_admins(endpoint.ip_address or endpoint.hostname)


def fetch_endpoint_scheduled_tasks(endpoint: Endpoint) -> list[ScheduledTaskInfo]:
    return list_scheduled_tasks(endpoint.ip_address or endpoint.hostname)


def fetch_endpoint_startup_items(endpoint: Endpoint) -> list[StartupItemInfo]:
    return list_startup_items(endpoint.ip_address or endpoint.hostname)


def fetch_endpoint_hardware(endpoint: Endpoint) -> HardwareInfo:
    info = collect_hardware_info(endpoint.ip_address or endpoint.hostname)
    with SessionLocal() as session:
        stored = session.get(Endpoint, endpoint.id)
        if stored is not None:
            stored.hardware_summary = {
                "manufacturer": info.manufacturer,
                "model": info.model,
                "serial_number": info.serial_number,
                "bios_version": info.bios_version,
                "ram_gb": info.ram_gb,
                "disks": info.disks,
            }
            session.commit()
    return info
