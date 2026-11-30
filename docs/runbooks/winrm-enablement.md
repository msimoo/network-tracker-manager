# WinRM inventory enablement

Turn on software inventory for one workstation before enabling it for a site.
The collector fails closed: without credentials and `ADNMS_WINRM_ENABLED` the
job route answers 503 and nothing is attempted.

## Prerequisites

| Item | Detail |
|---|---|
| Target | Domain-joined Windows 10/11 or Server 2019+ |
| Listener | WinRM on 5985 (HTTP) or 5986 (HTTPS with a trusted certificate) |
| Identity | Dedicated account allowed to connect; local Administrators is typical |
| Firewall | Inbound WinRM allowed from the API/worker host only |
| Registry | The identity can read both uninstall keys under `HKLM\SOFTWARE` |

Prefer 5986 with a certificate issued by the same CA as the domain. Record the
account alias and the target in `docs/lab-inventory.md`.

## Configuration

```dotenv
ADNMS_WINRM_ENABLED=true
ADNMS_WINRM_USER=EXAMPLE\svc-adnms
ADNMS_WINRM_PASSWORD=...                   # from the vault, never committed
ADNMS_WINRM_TRANSPORT=ntlm                 # or kerberos
ADNMS_WINRM_OPERATION_TIMEOUT_SECONDS=30
```

Startup validation rejects enabling the collector without both a user and a
password.

## Preflight

```bash
uv run --project backend python backend/scripts/verify_winrm.py --host LAB-CLIENT-01
```

Runs the same fixed, read-only payload the worker uses:

```
target    LAB-CLIENT-01
transport ntlm
identity  EXAMPLE\svc-adnms
timeout   30s
collect   ok in 4.2s
host      LAB-CLIENT-01
os        Microsoft Windows 11 Pro 10.0.22631
apps      42
  - 7-Zip 23.01 · Igor Pavlov (64-bit)
  - Microsoft Edge 120.0.2210 · Microsoft Corporation (64-bit)
  ...
ready: the collector can read the registry over WinRM.
```

Common failures:

- `FAILED after Ns — WinRM connection failed` — listener, firewall, or the
  identity is not allowed to connect. Check `winrm enumerate winrm/config/listener`
  on the target and the firewall rule scope.
- `Inventory script failed on the target` — the identity connected but could not
  read the registry, or execution policy blocked the payload.
- `apps 0` — the uninstall keys exist but are empty for this view; confirm with
  `Get-ItemProperty` on the target under the same identity.

## Enable for one endpoint

1. Enroll the host:

   ```bash
   uv run --project backend python backend/scripts/enroll_endpoint.py --hostname LAB-CLIENT-01 --site lab-a
   ```

2. Sign in as **Endpoint operator** and open **Endpoints**. The header must read
   `collector ready`.
3. Press **Collect now**. The status line confirms the job was queued.
4. Refresh after the worker finishes. The row shows the snapshot age and item
   count; the right panel lists the software.

With `ADNMS_CELERY_TASK_ALWAYS_EAGER=true` the collection runs inside the
request, so the snapshot appears immediately.

## Rollback

Set `ADNMS_WINRM_ENABLED=false` and restart the API and worker. Existing
snapshots stay readable; only new collections are refused.

## Evidence to record

- One successful collection with elapsed time from `verify_winrm.py`.
- One denied connection: an identity without WinRM rights must be refused.
- One offline target: the endpoint must show `error` with the last good snapshot
  still listed and its age visible.

## Known limits

- Single hop only. There is no credential delegation for scripts that reach a
  second machine, by design.
- The payload is fixed. Host names are passed as the WinRM target and never
  interpolated into the script.
- Inventory is a point-in-time registry read, not an agent. Software installed
  per user profile or via MSIX may not appear.
