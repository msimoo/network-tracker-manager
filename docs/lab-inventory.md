# Lab inventory and transport evidence

Record aliases only. Keep secrets and production identifiers outside version control.

## Ownership

| Area | Owner | Backup | Maintenance window |
|---|---|---|---|
| Active Directory | Unassigned | Unassigned | Unconfirmed |
| Windows endpoints | Unassigned | Unassigned | Unconfirmed |
| Network devices | Unassigned | Unassigned | Unconfirmed |
| Platform and database | Unassigned | Unassigned | Unconfirmed |
| Security and audit | Unassigned | Unassigned | Unconfirmed |

## Planned lab targets

| Target type | Alias | Version or firmware | Scope | Status |
|---|---|---|---|---|
| Writable test DC | Unassigned | Unconfirmed | Pilot OU only | Blocked pending owner input |
| Windows client VM 1 | Unassigned | Unconfirmed | Pilot OU only | Blocked pending provisioning |
| Windows client VM 2 | Unassigned | Unconfirmed | Pilot OU only | Blocked pending provisioning |
| Managed switch | Unassigned | Unconfirmed | Isolated access ports | Blocked pending provisioning |
| VLAN node 1 | Unassigned | Unconfirmed | Lab VLAN 1 | Blocked pending provisioning |
| VLAN node 2 | Unassigned | Unconfirmed | Lab VLAN 2 | Blocked pending provisioning |

## Transport evidence

| Time (UTC) | Source alias | Destination alias | Protocol | Credential role | Expected | Actual | Evidence | Owner |
|---|---|---|---|---|---|---|---|---|
| Unscheduled | Linux worker | Test DC | LDAPS 636 | Directory reader | Verified bind and scoped read | Pending | Pending | AD owner |
| Unscheduled | Linux worker | Client VM | WinRM HTTPS 5986 | Endpoint reader | Kerberos registry read | Pending | Pending | Desktop owner |
| Unscheduled | Linux worker | Managed switch | SNMPv3 | Network collector | Two read-only counter polls | Pending | Pending | Network owner |

## Required negative checks

- Reject an LDAPS or WinRM certificate with an untrusted issuer.
- Reject an LDAPS or WinRM certificate whose name does not match the target FQDN.
- Deny directory writes outside the pilot OU using the service account's delegated permissions.
- Deny WinRM access to domain controllers using the endpoint service account.
- Deny SNMP writes using the network collector identity and device policy.

## Cutover checklist

Run these before flipping either integration live, and paste the output into the
transport evidence table.

| Step | Command | Evidence to keep |
|---|---|---|
| LDAPS bind and scoped read | `uv run --project backend python backend/scripts/verify_ldaps.py` | Full output, including the per-scope counts and the GUID lookup line |
| LDAPS denied write outside the pilot OU | Attempt one unlock against an account in a non-delegated OU | Expected denial message, no change on the DC |
| LDAPS certificate rejection | Point `ADNMS_AD_LDAP_HOST` at a name the certificate does not cover, then revert | Connection failure, never a successful bind |
| WinRM collection | `uv run --project backend python backend/scripts/verify_winrm.py --host <alias>` | Elapsed time, OS string, application count |
| WinRM denied identity | Run the same command with an account that has no WinRM rights | Connection refused or authorization failure |
| WinRM offline target | Stop the target, collect again | Endpoint shows `error`, previous snapshot still readable |

Update the ownership table at the same time: an unowned integration is not ready
for a pilot, regardless of what the scripts report.
