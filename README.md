Network device inventory: full plan
1. Goal and principles

Goal: a small, self-maintained inventory of wired devices (work PCs, VMs, servers, printers) across 4-5 subnets and 200-400 devices. It answers "I have an IP, what is this?" and "what appeared or changed on the network?"

Principles we settled on:

Minimal and self-owned. Own schema on your existing Postgres, no NetBox, nothing heavy to maintain.
Layered. Cheap and harmless data first (layer 1), richer per-host data later (layer 2).
Facts versus conclusions. Scans record what was seen, and the device list is derived. Manual data is never overwritten by scans.
Gaps are the product. The useful outputs are differences: new, changed, missing, conflicting.
Hospital safety. Harmless methods by default, per-subnet scan policy, and deep scans only on demand with an exclusion list.
2. Environment facts
Topic	Decision
Size	4-5 subnets, 200-400 devices, wired only
VLANs	Dropped. Subnets are the only network concept
Laptops/Wi-Fi	Essentially none (1-2 people)
OS	Windows (no domain) and RedOS (domain via RedADM)
Hypervisors	Proxmox (your VMs), 2 VMware hosts (legacy)
Legacy VMs	Never change, entered manually once
Location, owner	Entered manually by users
Editing UI	NocoDB or similar over Postgres
3. Layers

Layer 1 (build now): network presence. arp-scan from a dedicated VM gives IP, MAC and vendor. It answers "what is alive and where".

Layer 2 (later): host detail.

Exporters on RedOS (node-exporter plus a script for logged-in and last-login users), a similar script for Windows, and the same approach on VMs.
nmap sits here as the occasional deep tool, run on demand rather than scheduled.
Main wants: existing users, last logged-in users, OS, hostname, uptime.

Retired as a primary source: the MikroTik ip-scan (no MACs, one subnet only). Keep it only as a fallback for a subnet the scan VM can't reach, and for a first sanity check.

4. Data model (conceptual)
Table	Purpose	Written by
subnets	name, CIDR, note, scan policy (allowed / light-only / never)	you
devices	the thing: type, status, name, owner, department, location, notes, expected-always-on flag	manual, plus auto-created as discovered
identifiers	many per device: MAC, IP, hostname (later: Proxmox VMID, LDAP entry). Each has source, first/last seen, current flag	collectors
sightings	latest state per (source, MAC, IP): first_seen, last_seen, vendor, raw data	collectors
events	append-only change log, kept forever	resolver
collector_runs	each run: source, subnet, started, finished, ok/failed, result count	runner

Notes:

Subnet is derived from the IP (ip <<= cidr), not stored on the device.
Online is derived from last_seen, never stored.
Sightings are current state, not a log. That keeps volume tiny, and history lives in events.
Layer 2 hook: later add a host_facts table (device_id, source, collected_at, JSON). Nothing in layer 1 needs to change for that.

Field authority: manual > authoritative sources (Proxmox, RedADM, exporters) > scans.

5. Identity rules (layer 1)
MAC is the primary identifier, and IP is an attribute that can change.
A new MAC creates a device with status discovered.
Vendor prefix hints the type (hypervisor prefixes suggest a VM, printer vendors suggest a printer), and a human confirms.
Caveats the resolver must handle:
Proxy ARP or a router can make many IPs answer with one MAC. Flag the pattern instead of merging devices.
A cloned VM can duplicate a MAC, and a multi-NIC server has several MACs.
A virtual MAC (VRRP and similar) is shared by design.
6. Events and statuses

Status flow: discovered → confirmed → retired.

Events the resolver emits:

new_device: unknown MAC appears (goes to the inbox).
ip_changed: known MAC now on a different IP.
mac_changed_on_ip: known IP now answers with a different MAC (hardware swap or conflict).
ip_conflict: two MACs on one IP at the same time (arp-scan reports duplicates).
device_returned: seen again after a long absence.
not_seen: missing longer than a threshold.

Missing thresholds differ by type: a work PC is off at night and weekends, so something like 30 days is the useful signal. A server or legacy VM expected to be always on should alert after hours, controlled by the per-device "expected always on" flag.

Safety rule: if a collector run fails or returns suspiciously few results, nothing is marked missing. This is why collector_runs exists.

7. Layer 1 collector details
Where: a dedicated VM with an interface in each subnet. The mesh network doesn't replace this, because arp-scan works at layer 2 and only sees the segment its interface is attached to. A routed mesh gives reachability, not ARP visibility. If a subnet is only reachable over the mesh, it needs a small scanner node on that segment, or the MikroTik fallback.
How: one arp-scan run per interface (--localnet on that interface), with retries or two passes, because single ARP sweeps can miss hosts.
Privileges: needs raw socket capability (cap_net_raw) rather than full root.
Frequency: every 5-10 minutes is fine. ARP sweeps of a /24 are light and harmless. Respect each subnet's scan policy.
Vendor data: keep the OUI database updated.
Validation: compare the first results against what you already know (the ~15 hosts from the MikroTik ip-scan, plus the Supermicro boxes on ether3, which are worth identifying). If known hosts are missing, the VM isn't really on that segment.
8. Editing UI
NocoDB connected directly to your Postgres. As far as I know, Baserow keeps its own data store and doesn't edit external tables as naturally, so verify before choosing it.
Views for people:
Inbox: devices with status discovered.
All devices: with IP, MAC, vendor, last seen and the manual fields.
Recent events.
Permissions: editors get write access only to the manual columns (name, type, owner, department, location, notes, status). Collector-owned tables (identifiers, sightings, events) are read-only to the UI. Use a separate database role for the UI and another for the collectors.
Expect a big first inbox: the first scan will find all 200-400 devices as discovered. Plan a bulk triage session, using vendor and IP ranges to confirm groups quickly.
9. Layer 2 preview (design only, not now)
Exporters:
node-exporter on RedOS, with a small script feeding its textfile collector for user and last-login data.
The Windows equivalent (windows_exporter or a custom script, same idea).
A collector scrapes them and stores results as host facts.
If you already run Prometheus, query it instead of every host.
Security: exporters are typically unauthenticated, so firewall them to the scan VM only. Last-login data is personal data, so restrict who can see it.
nmap: on demand only, slow timing, service ports only, exclusion list for medical and embedded equipment, and written approval from the network and equipment owners before any deep scan.
Authoritative sources, optional later: Proxmox API for your VMs, RedADM for domain-joined RedOS machines.
10. Project structure (brief)
collectors/: one per source, returns a common shape, knows nothing about the database.
runner: runs a collector, writes sightings and the run log.
resolver: turns sightings into devices, identifiers and events. The most tested part.
config: subnets, scan policy, exclusions, interface mapping. Secrets kept out of the repo.
migrations/: plain versioned SQL files.
tests/: saved arp-scan outputs as fixtures, so the resolver can be tested without a network.
Scheduling: cron or systemd timers.
Language: Python with psycopg fits what you already have.
11. Phase 1 milestones
Prerequisites: list the subnets and policies, decide the scan VM and its interfaces, collect any existing IP list or spreadsheet for seeding, and get sign-off for scanning.
Scanner VM: interfaces up, arp-scan runs manually on each, results checked against known hosts.
Database: schema, roles and migrations.
Runner and resolver: sightings in, devices, identifiers and events out, tested on saved outputs.
Scheduling: timers, run logging, failure handling.
NocoDB: the three views and column permissions.
First triage: classify the initial inbox, add legacy VMs manually.
Notifications: a simple daily digest of new devices, conflicts and MAC changes.

Done when: every subnet is scanned on schedule, unknown devices show up in the inbox within minutes, a known IP returns a device card with manual fields and history, and a failed scan never marks devices missing.

12. Risks and open questions
Mesh network: is it routed or bridged? It decides which subnets need an on-segment scanner.
Windows PCs without a domain stay weakly identified until layer 2, so they rely on manual classification.
Proxy ARP or odd gateways (those Supermicro boxes) could distort what arp-scan sees. Worth checking early.
Who edits the manual fields, and who gets alerts: you only, or several people?
Notification channel for the digest (email, Telegram, other).

I can put this into a document you can edit and share, if you'd like. Once you're happy with the plan, the natural next step is the schema in detail, then the resolver rules, before writing any collector code.
