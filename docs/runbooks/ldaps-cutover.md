# LDAPS cutover

Switch the directory module from the fixture tree to the lab domain controller.
Read this end to end before touching `.env`; the adapter refuses to start on a
half-configured directory, so a mistake shows up as a startup failure rather
than a silent fallback.

## Prerequisites

| Item | Detail |
|---|---|
| Domain controller | Reachable from the API host on 636 (or 389 with StartTLS) |
| Service account | Dedicated bind account, no interactive logon, password in the vault |
| Certificate | Issued for the DC's FQDN by a CA the API host trusts |
| CA bundle | PEM file readable by the service user, copied outside the repo |
| Delegation | Write rights limited to the pilot OU: reset password, unlock, disable, move |
| Scope map | One entry per permitted OU, e.g. `ou:pilot` → `OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test` |

Record the account alias, OU, and delegation grant in `docs/lab-inventory.md`
before proceeding. Do not commit the bind password or the bundle.

## Configuration

```dotenv
ADNMS_AD_LDAP_HOST=dc01.example.test
ADNMS_AD_LDAP_PORT=636
ADNMS_AD_LDAP_START_TLS=false
ADNMS_AD_LDAP_CA_BUNDLE=/etc/ad-nms/domain-ca.pem
ADNMS_AD_LDAP_BIND_DN=CN=svc-adnms,OU=Service,DC=example,DC=test
ADNMS_AD_LDAP_BIND_PASSWORD=...            # from the vault, never committed
ADNMS_AD_LDAP_ROOT_DN=OU=AD-NMS Lab,DC=example,DC=test
ADNMS_AD_LDAP_SCOPE_MAP={"ou:pilot":"OU=Pilot Users,OU=AD-NMS Lab,DC=example,DC=test"}
```

Startup validation rejects: a missing bind DN, password, root DN, or CA bundle;
a bundle path that is not a readable file; an empty scope map; and port 389
without StartTLS.

## Preflight

```bash
uv run --project backend python backend/scripts/verify_ldaps.py
```

Reads only — no account is modified. Expected shape:

```
host      dc01.example.test:636 (LDAPS)
root      OU=AD-NMS Lab,DC=example,DC=test
scopes    ou:pilot
ca bundle /etc/ad-nms/domain-ca.pem
bind      ok — 3 object(s) directly under the root
scope     ou:pilot: 3 OUs, 5 users, 2 computers, 1 locked
guid      ok — Alice Helpdesk Test resolves by objectGUID
logons    5/5 users report lastLogonTimestamp
state     0 disabled, 1 locked
ready: the adapter can bind, read scopes, and resolve objects by GUID.
```

Failures to expect and what they mean:

- `bind FAILED` — wrong DN/password, untrusted issuer, or a certificate name
  that does not match `ADNMS_AD_LDAP_HOST`. The adapter never disables
  verification, so this is a hard stop, not a warning.
- `scope ... FAILED` — the bind account cannot read that OU, or the DN in the
  scope map is wrong.
- `logons 0/N` — `lastLogonTimestamp` is unreadable for this identity; the
  stale review would put every account into manual review.

## Cutover

1. Stop the API and the worker.
2. Add the configuration block above to `.env` on the API host and the worker.
3. Start the API. A validation error means the configuration is incomplete —
   fix it before continuing.
4. `GET /api/v1/status` must report `ad.mode = "live"` with the DC host.
5. Sign in as **Platform admin**, open **Directory**, and expand the pilot OU.
   Compare the counts with `verify_ldaps.py`.
6. Run one unlock on the test account. Confirm **Activity** shows
   `unlock / intent_recorded` followed by `unlock / succeeded`.
7. Open **Review** and confirm candidates match the expected inactivity window.
   Do not submit a disable plan on the first day.

## Rollback

Remove or comment `ADNMS_AD_LDAP_HOST` and restart. With fixture mode on, the
app returns to the in-memory tree; with fixture mode off it reports the
directory as not configured. Stored audit events and plans are unaffected.

## Evidence to record

Add rows to `docs/lab-inventory.md`:

- LDAPS bind from the worker host, with the `verify_ldaps.py` summary pasted in.
- One denied write outside the pilot OU (expected failure).
- One rejected certificate: wrong issuer, then wrong host name.

## Known limits

- `summary` counts by scanning each scope subtree. That is fine for a pilot OU
  and should become a paged count before a domain-wide rollout.
- The preflight does not attempt writes. The first real write is the unlock in
  step 6, deliberately on a test account.
- Rename is not implemented over LDAPS; it stays with the WinRM workflow.
