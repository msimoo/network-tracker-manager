"""Enroll or update a network device for polling.

Run from the backend directory::

    uv run python scripts/enroll_device.py --name LAB-CORE-01 \
        --address 10.20.0.11 --site lab-a --vendor Cisco --model "Catalyst 9300"

    uv run python scripts/enroll_device.py --list
"""

import argparse
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal  # noqa: E402
from app.models import NetworkDevice  # noqa: E402


def list_devices() -> None:
    with SessionLocal() as session:
        devices = session.query(NetworkDevice).order_by(NetworkDevice.name).all()
        if not devices:
            print("No devices enrolled.")
            return
        for device in devices:
            print(
                f"{device.id}  {device.name:<16} {device.site:<8} "
                f"{device.management_address}:{device.snmp_port}  "
                f"collector={device.collector} status={device.status}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list enrolled devices and exit")
    parser.add_argument("--name")
    parser.add_argument("--address")
    parser.add_argument("--site")
    parser.add_argument("--port", type=int, default=161)
    parser.add_argument("--vendor")
    parser.add_argument("--model")
    parser.add_argument("--collector", choices=("snmp", "fixture"), default="snmp")
    args = parser.parse_args()

    if args.list:
        list_devices()
        return

    if not args.name or not args.address or not args.site:
        parser.error("--name, --address, and --site are required unless --list is used")

    with SessionLocal() as session:
        device = (
            session.query(NetworkDevice).filter(NetworkDevice.name == args.name).one_or_none()
        )
        if device is None:
            device = NetworkDevice(
                id=str(uuid4()),
                name=args.name,
                site=args.site,
                management_address=args.address,
                snmp_port=args.port,
                vendor=args.vendor,
                model=args.model,
                collector=args.collector,
                status="enrolled",
            )
            session.add(device)
            action = "enrolled"
        else:
            device.site = args.site
            device.management_address = args.address
            device.snmp_port = args.port
            device.vendor = args.vendor or device.vendor
            device.model = args.model or device.model
            device.collector = args.collector
            action = "updated"
        session.commit()
        print(f"{action} {device.name} ({device.id}) at {device.management_address}:{device.snmp_port}")


if __name__ == "__main__":
    main()
