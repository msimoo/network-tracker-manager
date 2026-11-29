Here is the complete, refined, and comprehensive Master Plan in English, incorporating all the advanced engineering constraints, security safeguards, and the new Network Diagnostics module we discussed.
You can save this directly as AD_Network_Management_Master_Plan.md.
Enterprise Active Directory & Network Management System (AD-NMS)
Master Engineering Plan & Architecture Document
1. System Architecture & Tech Stack
 * Approach: 100% Agentless (Minimizes endpoint footprint and maintenance).
 * Backend Framework: Python with FastAPI (High performance, async-ready for polling).
 * Frontend: React.js / Vue.js (Decoupled architecture).
 * Database: PostgreSQL (with partitioning for time-series SNMP data) + Redis (Celery Message Broker & Caching).
 * Asynchronous Engine: Celery (For bulk operations, SNMP polling, and network probes).
 * Communication Protocols:
   * Active Directory: ldap3 over LDAPS (Port 636) strictly.
   * Endpoints: pywinrm[kerberos] over HTTPS (Port 5986).
   * Network Devices: pysnmp using SNMPv3 (authPriv).
2. Core Modules & Features
Module A: Active Directory & Identity Management
 * Visual AD Tree: Browse OUs, Users, and Computers dynamically.
 * Helpdesk Operations: Reset passwords (updates unicodePwd securely over LDAPS) and unlock accounts.
 * Stale Account Management:
   * Detect inactive computers and users utilizing the lastLogonTimestamp attribute (replicated across DCs).
   * Implement a strict Whitelist (Service Accounts, Emergency Accounts) to prevent accidental disabling.
 * Computer Object Management: Move objects between OUs securely.
Module B: Endpoint Management (WinRM / PowerShell)
 * Software Inventory: Extract installed applications directly from the Windows Registry (HKLM\Software\...\Uninstall and Wow6432Node) to avoid the extreme slowness and MSI-repair triggers of Win32_Product.
 * Safe Computer Renaming: Utilize Rename-Computer -DomainCredential via WinRM to ensure the AD trust relationship is maintained without dropping the computer from the domain.
 * Printer Provisioning: Rely on a Centralized Print Server. Use WinRM/PowerShell to map network printers to endpoints rather than pushing driver files directly, avoiding "PrintNightmare" vulnerabilities.
 * Power Management (Wake-on-LAN): Send Magic Packets. Utilize dedicated "Subnet Relays" (or small scripts on always-on devices in each VLAN) to bypass router broadcast restrictions.
Module C: Network Performance & Diagnostics (The "Ghost" Hunter)
 * Bandwidth & Bottleneck Monitoring:
   * Poll switch ports using SNMPv3.
   * Use 64-bit counters (ifHCInOctets / ifHCOutOctets) to prevent counter wrap on Gigabit/10G links.
   * Calculate traffic rate (Mbps) by comparing time-deltas between polls.
 * Latency & Health Probes (Distributed):
   * SMB Probes: Create and immediately delete temporary dummy files on designated shares to measure exact file-server read/write latency.
   * LDAP Probes: Perform authentication time tests using a dedicated "Dummy/Probe Account" to prevent flooding Domain Controller Event Logs with service account logins.
   * Architecture Note: Deploy lightweight probe scripts in different VLANs to measure actual User Experience, not just the server's perspective.
 * Switch Port Bouncing (Highly Restricted):
   * Whitelisting: Hardcoded blocking of Uplinks, Server ports, and Hypervisor ports.
   * Human-in-the-Loop: The system suggests a bounce, but requires explicit approval from a Network Administrator.
3. Security, Access Control, & Governance
 * Zero "Domain Admin" Rule (Least Privilege):
   * AD Service Account: Granted "Delegation of Control" ONLY for specific OUs and tasks (Reset Password, Unlock).
   * WinRM Service Account: Distributed via GPO to the local Remote Management Users and Administrators groups on Client PCs only, with zero access to Domain Controllers.
   * Switch Account: Separate limited account for SNMP and SSH, with SNMP-Write disabled by default.
 * Protocol Security:
   * WinRM operates exclusively on Kerberos to solve the "Double-Hop" issue and avoid NTLM hashes.
   * SNMP operates on v3 with AES/SHA (authPriv). Fallback to v2c only for legacy devices (Read-only + IP ACLs).
 * Audit Logging (Append-Only):
   * All administrative actions (Who did what, when, to whom) are written to an Append-Only database table.
   * Logs are continuously forwarded to an external Syslog server (e.g., Wazuh, Graylog) to guarantee immutability even if the app is compromised.
 * Mass Execution Safeguards:
   * "Dry-Run" feature mandatory before any bulk operation (e.g., disabling 50 stale accounts).
   * Rate limiting on bulk commands to protect network and AD resources.
4. Development Roadmap & Phased Delivery
Phase 1: The MVP (Weeks 1 - 4)
 * Core Setup: FastAPI backend, LDAPS connection, WinRM + Kerberos engine.
 * Features: AD Tree visualization, Password Reset, Account Unlock.
 * Inventory: Ping status (Online/Offline) and Registry-based Software Inventory.
 * Security: Basic RBAC and Append-Only internal Audit Log.
Phase 2: Diagnostics & Infrastructure (Weeks 5 - 7)
 * Network: SNMPv3 read-only polling (64-bit counters for Bandwidth).
 * Probes: SMB and LDAP latency checks using dummy accounts/shares.
 * Endpoints: Safe Computer Renaming and OU moving.
 * Stale Assets: lastLogonTimestamp querying with Whitelist implementation.
Phase 3: Advanced Automation & Hardening (Weeks 8 - 11)
 * Operations: Centralized Printer Mapping via WinRM. Wake-on-LAN routing.
 * Network Actions: Switch Port Bouncing (with Human-in-the-loop approvals and strict whitelisting).
 * Enterprise Security: External Syslog integration, MFA for app login, and transitioning credentials to a secure Vault.
 * UAT: 2 weeks of User Acceptance Testing in a staging environment.
