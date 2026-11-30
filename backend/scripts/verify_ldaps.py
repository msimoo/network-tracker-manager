"""Read-only preflight for the LDAPS cutover.

Run this with the bind credentials the application will use, before setting the
adapter live. It performs reads only; no account is modified.

    uv run --project backend python scripts/verify_ldaps.py

Exit codes: 0 ready, 1 failed, 2 not configured.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ad_directory import DirectoryError, DirectoryUnavailable  # noqa: E402
from app.ad_ldap import LdapDirectory  # noqa: E402
from app.config import get_settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit a machine-readable summary")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.ad_ldap_host:
        print("ADNMS_AD_LDAP_HOST is not set. Configure the LDAPS block in .env first.")
        return 2

    mode = "StartTLS" if settings.ad_ldap_start_tls else "LDAPS"
    print(f"host      {settings.ad_ldap_host}:{settings.ad_ldap_port} ({mode})")
    print(f"root      {settings.ad_ldap_root_dn}")
    print(f"scopes    {', '.join(sorted(settings.ad_ldap_scope_map))}")
    print(f"ca bundle {settings.ad_ldap_ca_bundle}")

    directory = LdapDirectory(settings)
    problems: list[str] = []

    try:
        children = directory.list_children(None)
    except (DirectoryError, DirectoryUnavailable) as error:
        print(f"bind      FAILED — {error}")
        print("          Check the bind DN, password, CA bundle, and that the host name on")
        print("          the certificate matches ADNMS_AD_LDAP_HOST.")
        return 1
    print(f"bind      ok — {len(children)} object(s) directly under the root")

    for token in sorted(settings.ad_ldap_scope_map):
        try:
            counts = directory.summary({token})
        except (DirectoryError, DirectoryUnavailable) as error:
            problems.append(f"scope {token}: {error}")
            print(f"scope     {token}: FAILED — {error}")
            continue
        print(
            f"scope     {token}: {counts.ous} OUs, {counts.users} users, "
            f"{counts.computers} computers, {counts.locked_users} locked"
        )

    try:
        users = directory.list_users(set(settings.ad_ldap_scope_map))
    except (DirectoryError, DirectoryUnavailable) as error:
        print(f"users     FAILED — {error}")
        return 1

    if not users:
        problems.append("no user accounts found in the configured scopes")
        print("users     none found — check the scope map DNs")
    else:
        sample = users[0]
        try:
            resolved = directory.get(sample.id)
        except (DirectoryError, DirectoryUnavailable) as error:
            problems.append(f"objectGUID lookup failed: {error}")
            print(f"guid      FAILED — {error}")
        else:
            if resolved.distinguished_name == sample.distinguished_name:
                print(f"guid      ok — {sample.name} resolves by objectGUID")
            else:
                problems.append("objectGUID lookup returned a different object")
                print("guid      MISMATCH — objectGUID lookup returned another object")

        missing = [user for user in users if user.last_logon_at is None]
        print(f"logons    {len(users) - len(missing)}/{len(users)} users report lastLogonTimestamp")
        if len(missing) == len(users):
            problems.append("no user reports a logon timestamp; stale review would be all manual")

        disabled = [user for user in users if not user.enabled]
        print(f"state     {len(disabled)} disabled, {sum(1 for u in users if u.account_locked)} locked")

    if args.json:
        print(
            "summary   "
            f'{{"host": "{settings.ad_ldap_host}", "users": {len(users)}, "problems": {len(problems)}}}'
        )

    if problems:
        print("\nnot ready:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nready: the adapter can bind, read scopes, and resolve objects by GUID.")
    print("Writes are not attempted here. After cutover, run one unlock on a test")
    print("account from the console and confirm the audit trail records it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
