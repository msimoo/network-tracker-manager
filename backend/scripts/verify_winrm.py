"""Read-only preflight for WinRM inventory collection.

Run this against one enrolled host with the collection identity before enabling
the collector for a site. It runs the same fixed inventory payload the worker
uses and prints what came back.

    uv run --project backend python scripts/verify_winrm.py --host LAB-CLIENT-01

Exit codes: 0 ready, 1 failed, 2 not configured.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.winrm_client import WinrmError, collect_inventory  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="target host name or FQDN")
    parser.add_argument("--top", type=int, default=5, help="how many applications to print")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.winrm_enabled:
        print("ADNMS_WINRM_ENABLED is false. Configure the WinRM block in .env first.")
        return 2
    if not settings.winrm_user or settings.winrm_password is None:
        print("ADNMS_WINRM_USER / ADNMS_WINRM_PASSWORD are not set.")
        return 2

    print(f"target    {args.host}")
    print(f"transport {settings.winrm_transport}")
    print(f"identity  {settings.winrm_user}")
    print(f"timeout   {settings.winrm_operation_timeout_seconds:.0f}s")

    started = time.monotonic()
    try:
        result = collect_inventory(args.host)
    except WinrmError as error:
        elapsed = time.monotonic() - started
        print(f"collect   FAILED after {elapsed:.1f}s — {error}")
        print("          Check: WinRM listener on 5985/5986, the identity is allowed to")
        print("          connect, and the host trusts the collector's authentication.")
        return 1

    elapsed = time.monotonic() - started
    print(f"collect   ok in {elapsed:.1f}s")
    print(f"host      {result.host or 'unknown'}")
    print(f"os        {result.os_name or 'unknown'} {result.os_version or ''}".rstrip())
    print(f"apps      {len(result.items)}")

    for item in result.items[: args.top]:
        version = item.version or "no version"
        publisher = f" · {item.publisher}" if item.publisher else ""
        print(f"  - {item.name} {version}{publisher} ({item.registry_view}-bit)")

    if not result.items:
        print("\nnot ready: no installed software was returned.")
        print("The uninstall registry keys may be unreadable for this identity.")
        return 1

    print("\nready: the collector can read the registry over WinRM.")
    print("Next: POST /api/v1/endpoints/{id}/inventory-jobs and confirm the snapshot lands.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
