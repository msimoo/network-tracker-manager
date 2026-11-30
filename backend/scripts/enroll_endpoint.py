"""Enroll or list Windows endpoints for inventory collection.

    uv run python scripts/enroll_endpoint.py --hostname LAB-CLIENT-01 --site lab-a
    uv run python scripts/enroll_endpoint.py --list
"""

import argparse
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal  # noqa: E402
from app.models import Endpoint  # noqa: E402


def list_endpoints() -> None:
    with SessionLocal() as session:
        endpoints = session.query(Endpoint).order_by(Endpoint.hostname).all()
        if not endpoints:
            print("No endpoints enrolled.")
            return
        for endpoint in endpoints:
            print(
                f"{endpoint.id}  {endpoint.hostname:<20} {endpoint.site:<8} "
                f"status={endpoint.status} last_seen={endpoint.last_seen_at}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--hostname")
    parser.add_argument("--site")
    args = parser.parse_args()

    if args.list:
        list_endpoints()
        return
    if not args.hostname or not args.site:
        parser.error("--hostname and --site are required unless --list is used")

    with SessionLocal() as session:
        endpoint = (
            session.query(Endpoint).filter(Endpoint.hostname == args.hostname).one_or_none()
        )
        if endpoint is None:
            endpoint = Endpoint(
                id=str(uuid4()),
                hostname=args.hostname,
                site=args.site,
                status="enrolled",
            )
            session.add(endpoint)
            action = "enrolled"
        else:
            endpoint.site = args.site
            action = "updated"
        session.commit()
        print(f"{action} {endpoint.hostname} ({endpoint.id}) in site {endpoint.site}")


if __name__ == "__main__":
    main()
