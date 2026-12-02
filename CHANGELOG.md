# Changelog

## Unreleased

### New module `isam_change`: several families of one MSAN in one call, in the device's order

- The resource-module contract for several families at once: `state` (merged, replaced,
  deleted) and `config` with, per family, exactly that family's `config`; or several
  such operations in one call (`operations`), run in the order given. Each family's part
  runs through that family's own config class with that state.
- The order across families comes from `topology.write_order.write_steps` (creation in
  write order, removal in reverse); a family with parts on several levels is one step per
  level. Supported: `ani_onts`, `bridges`, `equipment_onts`, `ethernet_onts`,
  `interfaces`, `isam_arp_relay`, `isam_dhcp_relay`, `isam_equipment`, `ntp_onts`,
  `pon_interfaces`, `qos_interfaces`, `qos_profiles`.
- Check mode reads every instance a step names once per family (the targeted reads of
  `gathered`; families compared against the whole family, whole), then computes every step
  against that read offline, so the commands equal those of the family modules called one
  by one (pinned step by step: for a move of an ONT and for every supported family in each
  of `merged`, `replaced` and `deleted`), with each instance read once instead of once per
  step.
- Offline with `running_config` (per family the configuration as `gathered` returns it):
  the same computation against the given state, no device access, nothing sent; the action
  plugin runs it without opening the connection. A caller computing locally with the same
  collection version gets what check mode gets from a device holding that state (pinned
  per family and state). A call naming a family without offline action states
  (`isam_arp_relay`, `isam_dhcp_relay` — their modules take `running_config` for
  `parsed` only) is refused before anything is computed, naming the families.
- A write runs every step through its family's own write path, as the family module does:
  against the device as it is after the previous steps (the device creates an ONT's ANI
  and NTP entries itself, so a later step can have less to send), with its write
  verification. After a failed step the later steps are not run (pinned: a created
  profile, a removed ONT with the `equipment_onts` shutdown verification, a replaced
  field — same commands per step, same device after the write as the family modules).
- Device rules the topology catalog declares (relations `unique`: the device takes a field
  once per scope; known today: an ONT serial number within its PON, live ISAM-LAB-01
  2026-12-02, GPON MGT error 225) are checked before anything is computed, in every path:
  read once whole, offline against the given state, and an entry naming a value another
  ONT of the same PON already has — on the device or put there by an earlier entry of the
  same call — is refused, naming that ONT and carrying the rule's evidence (pinned:
  refused in check mode and before any write, accepted across PONs and after a step that
  removes the holder, a create-before-its-delete move stays refused, no pre-check read
  for a call that names no serial, the pre-check read counted once in `reads`).
- What the steps require on the device (relations `requires` entries with a `need`: a
  created entry's parent ONT, the VLAN a bridge port joins (its forwarding VLAN where one
  is named), the QoS profiles the entries name (the profile chains by analogy with probe
  P7, not separately probed), the UNI
  entry carrying the upstream bandwidth the attach needs; live ISAM-LAB-01 2026-12-02,
  AWX jobs) is checked for every step at once before anything is computed,
  in check mode, offline and before a write. Required objects are read once per family and
  section by exact identity (the read carries its reason in `reads`); step order decides
  what the call itself provides — an object a step up to the needing one (or that step
  itself) brings counts as present, one an earlier step removes is missing for the later
  step, and one only a later step brings (and the device lacks) is missing too: with
  `operations` the caller's step order is the device order, while `state`+`config` orders
  the parts so the creator comes first; an
  entry the device already has is not
  re-attached, and a gated rule (the UNI bandwidth entry: only where the device has the
  ONT) is applied only with its gate confirmed open. The failed result lists `missing`:
  every missing object once however many steps and instances need it, with `needed_by`
  (step, resource, instance) and the rule's evidence, the msg naming each once with how
  many need it; the needing steps are failed with their own `missing`, the other steps
  computed as usual in check mode and offline, a write sends nothing at all and lists the
  same. Offline the given state is the device; a step whose own parent object lives in a
  family the state does not give is refused by name (no device is ever read). What went
  unchecked (offline a family the state does not give, on the device a read that failed)
  is named in `warnings`, never passed over in silence.
- Values the family argspecs mark `no_log` are masked in the result.
- Design and measurements: `docs/isam-change-design.md`.

### Refresh: the shared definitions now include the VLANs the bridge ports join

- `isam_refresh` closes a subtree over the shared definitions its configuration refers
  to; it did so for the QoS profiles the entries name and plain `references` options.
  It now also reads the VLANs the bridge ports join: the forwarding VLAN when the
  `vlan_id` entry names one, else the VLAN id (live ISAM-LAB-01 2026-12-02, probe
  P5) — the relations `vlans.config` requires entry of the bridges `port` section, the
  same rule the `isam_change` requirements check applies. The derivation of the objects
  a `requires` "need" of the `from` form names moved into one shared helper
  (`topology/needs.py`) used by both; `relations/` stays pure data.
- Those VLANs are dependencies of the subtree like the profiles: read by exact identity
  (`meta.references`), a VLAN not read is a gap (`not_read`), one the device confirms
  absent is known (`absent`), each read once (`references` outcome). The entries of the
  requiring section are taken the way `isam_read` hands them — the family's facts, one
  instance list per section (ISAM-HOST-01 2026-12-02: a real `bridges.port` read returns
  `{"port": [...]}`, not a bare list) — for the `references` options and the `need`
  rules alike.

### `isam_refresh`: several roots in one task

- New option `roots`: a list of `{kind, identity}` objects (the same kind choices as
  `kind`) refreshes several objects — several PONs, several ONTs — in one task, in the
  given order, on one connection. `roots` and `kind`/`identity` are mutually exclusive
  (exactly one form; `kind` and `identity` stay required together); every root is
  checked before any command (its identity decodes, no root twice, at least one root).
  With `roots` the result is `refreshes`: one outcome per root, each exactly what a
  call with that root alone returns (its own `root` and `stats` included); the
  single-root result `refresh` is unchanged. The API baseline records the new option
  and the now-conditional `kind`/`identity`.
- All roots share the run's reply cache, the discovery source cache and the family-read
  cache, so a command several roots need — the device-wide ONT slot and UNI family
  reads above all (~10 s and ~27 s on a 1280-ONT MSAN) — goes to the device once; a
  command that failed is not retried root after root. The freshness window is the
  whole task: a reply read for an earlier root serves the later roots. Per-root stats
  stay per-root (a root served from the cache reports the sources it read or reused);
  the new top-level `stats` counts the whole task (`seconds`, and `commands_sent` with
  every shared command counted once).
- The discovery records embedded in the outcome no longer carry their wall-clock
  `collected_at`: two runs of one root read at different times, and the run is the
  freshness window (its length is in `stats.seconds`); the times of a run now live
  only in its statistics.

### Reads: a failed read says why

- `isam_read`/`read.read_one` ended a failed read with `error: read_failed` and nothing
  else (ISAM-HOST-01 2026-12-02, AWX job, read only: a PON refresh lost 489 sections to
  `read_read_failed` with no reason anywhere). A failed read now keeps `error_detail`:
  the exception's first line, stripped, at most 200 characters. The refresh copies it
  into the gap entries of that read's ids, so a `read_read_failed` gap names the
  failure (e.g. `command timeout triggered, timeout value is 30 secs.`).

### Refresh: interface ports stay targeted on a large MSAN

- The family read of interface ports (`info configure interface port detail flat`, used
  from `min_ids` ids of one refresh) was taken from 40 instances; that threshold came
  from a smaller MSAN (13.5 s). ISAM-HOST-01 2026-12-02 (AWX job, read only): the same
  read took 88 s (1280 ONTs with their UNIs and VLAN ports) against about 0.28 s per
  targeted id — break-even about 314 ids, times 1.25 as for the ONT families: from 400.
  A full PON (17 ONTs, 101 interface ids) is read targeted.

### Fix: `isam_ani_onts` renders a threshold the way the device prints it

- The flat read prints `lower-optical-th -28`; the parse keeps the threshold as a number,
  so a value read as `-28` was rendered back as `-28.0` (live, ISAM-LAB-01,
  2026-12-02). The template now renders whole numbers without the `.0` tail (`-28`) and
  keeps real fractions (`-25.5`); parse -> render -> parse is stable and a create sends
  the value exactly as the device prints it. The comparison was already numeric, so
  idempotence and write verification are unchanged.

## 1.3.1

### Fix: `isam_ethernet_onts` admin-state down is the unprinted default

- The device prints a UNI's `admin-state` only when it is `up`; `down` is the default and
  has no line (lab, ISAM-LAB-01: after `admin-state down` the flat read shows none).
  `merged`/`replaced` with `admin_state: down` for a UNI already down sent the command on
  every run, and the write verification reported it as not applied. Now `down` equals an
  absent value in the comparison (`rendered` still renders it as given). Live on the lab
  UNI: `down` once (`verified: true`), the same again sends nothing, restored.
- the caller's assumption that `admin-state` must not share a command with other UNI
  attributes does not hold for `configure ethernet ont` (the CLI guide states it for the
  ONT interface command only, which `isam_equipment_onts` follows): a combined
  `lpt-mode disabled admin-state down` was applied as a whole on the lab UNI.

### `deleted`: warning for an outdated full entry

- A deletion request removes an instance when it gives the identity alone or names every
  attribute the device has; otherwise only the named attributes are reset. A full entry
  gathered earlier therefore stops removing the instance once the device has gained an
  attribute, silently (the caller's lab incident: an ONT's fields reset instead of the ONT
  removed). Now the module warns in that case -- the request names at least two
  attributes with their current values and the device has more -- and names the
  attributes not covered (no values). Behaviour unchanged. Where an instance can be
  removed: the families on `IsamResourceModule`'s instance tables, `isam_vlans`,
  `isam_equipment_onts`, `isam_dist_service`, trap managers. docs/ont-change-sets.md no
  longer says full entries need no trimming: give the identity alone to remove.

## 1.3.0

### Write verification: is the configuration read back what was asked for?

- After sending commands, a resource module already read the configuration back
  (`after`, read like `before`: some families only the named instances, others, e.g.
  `isam_vlans`, the whole family). Nothing compared it with
  the request. Now the module does, with its own comparison: it generates the commands
  again against `after` and returns `verification: {verified, remaining_commands}`. No
  command left: the device holds what was asked for, and a second run would send nothing.
  Commands left: exactly what still differs (an instance still there after its removal, a
  value the device did not take or stores differently).
- It never fails the module (the write has happened); `failed_when: not
  result.verification.verified` makes a task fail on a difference. `verified: null` with a
  `message` when the comparison could not be made (the family's own refusal message, as
  it would fail the task). Not in check mode and not for offline
  renders (nothing was sent). No extra device read: `after` was read before as well.
- In every module built on `IsamResourceModule` (45 modules) and in `isam_arp_relay` and
  `isam_dhcp_relay`; documented in their RETURN (`tools/sync_resource_return_docs.py`).
  The 25 modules on netcommon's `ResourceModule` without the mixin return no `verification`.
- No rollback: the ISAM has no candidate configuration or commit/confirm. Undoing a write is
  another write built from `before`.

## 1.2.3

### Faster session start: capabilities without device commands

- netcommon asks the cliconf for the capabilities whenever a module opens its connection
  (`get_resource_connection`). For `device_info`, `get_capabilities` ran show commands
  (three before 1.2.1, two since); nothing in the collection or the caller reads them. Now it
  answers without the device: `network_os` and `network_os_platform`, or the full
  `device_info` once `get_device_info()` has read it (that RPC is unchanged). Read-only on
  ISAM-LAB-01 with 1.2.0 (one targeted read through AWX): the capabilities call took
  2.2-2.3 s (it opened the session and ran the commands); now it returns at once and the
  first read opens the session, together 1.7 s instead of 2.5 s; the module task went from
  8.0-9.4 s to 7.2-7.9 s. Since 1.2.1 the call made two short reads, so from 1.2.2 the
  saving is those two reads (about 0.4 s on ISAM-HOST-01, within run-to-run variance there).

## 1.2.2

### Fix: a read that leaves the CLI in a context waited until the command timeout

- 1.2.1's exact-prompt reads ended only at the top-level prompt (`<system>:<user>>#`). A
  read command that is incomplete makes ISAM enter that context and answer with its
  prompt: `show pon interface` (the `pon_status` read) answers with
  `<system>:<user>>show>pon>interface#`, so the read waited until the command timeout
  (600 s in AWX) and failed. Found in the isolated AWX validation of 1.2.1 before any
  rollout. Now any prompt of the login user at a line start ends the read; afterwards the
  session is in a context and reads take the normal path, as before 1.2.1.
- Live, read-only on ISAM-HOST-01 (production EE, 30 s command timeout): `show pon interface`
  and three further reads; 1.2.1 failed the first, now all succeed with the same replies
  as with `ansible_isam_exact_prompt_reads: false`.

## 1.2.1

Faster reads and four fixes; no new options except the opt-out variable
`ansible_isam_exact_prompt_reads`. Read commands end at the exact top-level prompt instead
of waiting 0.1 s after every reply; `isam_refresh` shares replies within a run, takes a
card's bridge and VLAN ports from the bridge-port reads it makes anyway instead of
`show interface stack`, and reads the ONT slot node once; the per-connection device
information needs two short reads instead of three. Four fixes: changing the network VLAN
of a VLAN on a bridge port (the device refused it); `deleted` with named fields on trap
managers; on alarm entries; the import with netcommon 8.2.0.

Live, read-only on ISAM-HOST-01 in the production EE (netcommon network_cli, libssh): card
refresh `lt:1/1/3` 667 s (1.2.0) to 423 s with identical results (objects, sections,
gaps, discovery children; a later run took 445 s under heavier device load, the unchanged
QoS reads alone 23 s longer); ONT refresh 9.2 s to 5.8 s (the exact-prompt reads, below);
connection setup 2.4 s to 1.7 s.

### Fix: another network VLAN for a VLAN on a bridge port

- `isam_bridges` (`merged`, `replaced`, `overridden`): another `l2fwder_vlan` or
  `vlan_scope` for a VLAN already on the port was sent as `vlan-id N l2fwder-vlan M`. The
  device refuses that (`VLAN MGT error 150 : The VLAN port is already attached to a
  L2-forwarder`, ISAM-LAB-01, 710 to 711). Now the VLAN leaves the port
  (`no vlan-id N`) and joins again with all its attributes, static users included. Its
  VLAN port goes with it, and with that what is configured on it (interface, QoS,
  relays); the module warns about it. The PVID VLAN (before or after the request) is
  refused with a message: set another PVID first. Same forwarder, or the default
  `vlan-scope l2fwder` that a read omits: unchanged.

### Fix: 1.2.0 failed to import with netcommon 8.2.0

- 1.2.0's `NetworkTemplate` imported `JinjaTemplate` from ansible.netcommon, the name
  since its rename from `Template`. The ansible package bundles netcommon 8.2.0, which
  has only `Template`; Python code that imports the collection directly (not through
  `ansible-playbook`, which uses the collection path's 8.6.1) resolved to it and failed,
  e.g. the caller's local plan render and its argspec export in the EE image. The import now
  falls back to `Template`. Found before any rollout of 1.2.0.

### Refresh: bridge and VLAN ports from the bridge-port reads the refresh makes anyway

- `isam_refresh` keeps one reply per read command for its run (discovery and
  configuration reads share them, as discovery sources always did; only successful
  `info`/`show` replies). A UNI's bridge port and its VLAN ports come from
  `info configure bridge port <UNI> flat detail`, which is also the `bridges.port` read of
  that bridge port. When the refresh reads `bridges.port`, these scoped reads cost nothing
  extra and are used for up to 256 UNIs per round (a UNI without a bridge port still costs
  its read), instead of the device-wide `show interface stack` (69 s on ISAM-HOST-01) above
  32 UNIs. Without `bridges.port` (a partial refresh) and above 256 UNIs the choice is
  unchanged.
- Live, read-only on ISAM-HOST-01 (production EE): card refresh `lt:1/1/3` 498 s to 423 s;
  all 615 discovery relations have the same children, results identical. `stats.source_reads`
  now counts the scoped reads (37 to 185).

### Fix: deleted with named fields on trap managers and alarm entries

- `isam_traps`: a manager (`managers`, `v6managers`) named with some of its fields lost
  the whole manager (`no manager <address>`); now only the named fields are reset (`no
  priority`, `no <shaping field>`, a named trap type switched off). The address alone, or
  every field the manager has, still removes it (docs/development-style.md).
- `isam_alarm`: naming a flag (`service_affecting`, `reporting`, `logging`) of an entry
  reset its severity. The flags have no reset form (`no logging` sets false), so a named
  flag is now left with a warning; `severity` is reset when named or when the index is
  given alone, as before.

### Connection: shorter device information

- The cliconf plugin's device information (asked once per connection, so once per job)
  reads `show equipment slot nt-a` instead of the whole slot table filtered on the device,
  and no longer reads `show equipment slot nt-a detail`, whose serial number was never
  returned. Same model and version (ISAM-HOST-01: `get_capabilities` 2.4 s to 1.7 s,
  including the SSH login). A reply without the model or release now leaves that value
  empty instead of failing the connection.

### Refresh: ONT slots discovered from the slots family read

- ONT -> ONT slot discovery reads the `equipment ont slot` node as `flat detail`, the
  command of the `equipment_onts.slots` family read, so a refresh reads that node once
  (9.7 s on ISAM-HOST-01). Read-only on ISAM-HOST-01 both forms cost the same and list the same
  1280 slots, with the same children for every ONT and the same probe-rule fields
  (planned card type, data ports) for every slot. Card refresh results identical; the
  `command` of these discovery records is now the `flat detail` form.

### Reads: no fixed wait after each reply

- network_cli waits `persistent_buffer_read_timeout` (default 0.1 s) after every
  prompt match, because the generic ISAM prompt pattern can match inside output. A card
  refresh sends about 1500 commands, mostly small per-instance reads of 0.17 s each on
  the device, so the wait was a third of their time. The cliconf plugin now ends a read
  command (`info ...`, `show ...`) sent at the top-level prompt as soon as that exact
  prompt line (`<system>:<user>>#`, the login user's, at a line start) arrives. All
  other commands, every command in a configuration context, and connections with their
  own `terminal_stdout_re` keep their settings; after a write that leaves the CLI in a
  configuration context, reads take the normal path. Opt out per host with
  `ansible_isam_exact_prompt_reads: false`. Verified live with
  `ansible.netcommon.network_cli` and libssh (production's transport); paramiko and
  `nokia.isam.isam_network_cli` take the same two connection options.
- Live, read-only on ISAM-HOST-01 in the production EE image (netcommon network_cli,
  libssh): card refresh `lt:1/1/3` 667 s to 498 s with identical results (1530
  commands; per-instance reads 0.28 s to 0.18 s). Whole-family reads cannot replace
  the per-instance QoS reads: `info configure qos interface flat` alone takes 810 s
  there. ONT refresh (one ONT of `lt:1/1/3`, `enumeration: auto`), the same code with
  `ansible_isam_exact_prompt_reads` false and true: 9.2 s to 5.8 s, same 40 sections and
  4 gaps.

## 1.2.0

Faster refresh, topology reads and parsing, two additive options, and fixes found by
live reads and by the caller's render. New options: `sections` (`isam_equipment`,
`isam_read`, `equipment_onts`; read only the named sections, `gather_subset` style) and
`enumeration` (`isam_refresh`, `isam_topology_discovery`; default `source` leaves results
unchanged, `auto`/`probed` opt in). Write fixes: `deleted` with named fields on PON
interfaces and equipment slots reset more than those fields (a card could be unplanned);
`user` on a PON port is refused. Read fixes: enabled PPPoE L2 statistics read as absent;
ONTs of a PON from the status table; ACU slot identity; IPv6 antispoofing slots with only
defaults. Parsing is linear in the reply length (same results).

Live, read-only on ISAM-HOST-01 (1281 ONTs): card refresh `lt:1/1/3` with
`enumeration: auto` 1455 s (before the family reads) to 667 s, with identical results
(5961 sections, 615 discovery requests, 1222 objects) apart from the antispoofing slot,
now present instead of a gap; the remaining 577 gaps are the unobservable DHCP-relay
statistics. ONT refresh 45 s to 10.7 s. See the upgrade note under "One registry of
family reads" for discovery results recorded before this release.

### Parsing: linear in the reply length

- Every family's parse went through netcommon's `NetworkTemplate.parse()`, which merges
  each parsed line into the whole result with `dict_merge` and so deep-copies the result
  once per line (quadratic), and compiled every result template again per line. The
  collection's `NetworkTemplate` (`module_utils/network/isam/utils/network_template.py`)
  merges in place with exactly `dict_merge`'s rules and compiles each template once; all
  templates use it.
- `isam_interfaces` on a whole `info configure interface port detail flat` reply of
  ISAM-HOST-01 (7648 lines): 216.6 s to 12.3 s of CPU; in a card refresh that was about
  300 s after the read. Lab captures: `isam_pon_interfaces` detail 7.1 s to 0.5 s,
  `isam_xdsl_lines` 6.7 s to 1.2 s.
- Same results: every resource module parsing both lab captures, and `isam_interfaces`
  the ISAM-HOST-01 reply (87 combinations, 60 non-empty), gives output identical to
  netcommon's parse; unit tests compare `merge_into` with `dict_merge` on random nested
  data (results and exceptions) and the compiled templates with netcommon's.

### Fix: an IPv6 antispoofing slot with only defaults read as unverified

- `isam_ipv6_antispoofing_slot` targeted reads add `detail`
  (`info configure ipv6-antispoofing slot <slot> detail`). Without it a slot with only
  the default `bit-len` (64) prints just the header, so a card refresh reported the card's
  slot as a gap (`unverified`). Read-only on ISAM-HOST-01: with `detail` the slot prints
  (`no bit-len # value=64`) and parses as present with `bit_len` 64.

### Fix: `deleted` with named fields reset more than the named fields

Found by the caller's render with the real collection, before anything was written. The
state contract says that with `deleted`, named attributes reset only themselves; two
families reset the whole entry instead.
- `isam_pon_interfaces`: deleting `label` gave `no label no admin-state`; with `fec-dn`
  set it also took the PON down, reset `fec-dn` and brought it up again. Now only the named
  fields are reset (a named nested field keeps its siblings). A named restricted field
  (`fec_dn`, `closest_ont`, `diff_reach`, `auth_method`) still bounces the PON through
  admin-state down/up, as the device requires. A name alone still changes nothing; no
  config still resets every PON.
- `isam_equipment` slots, shelves, appliques and the other list sections: any named field
  (e.g. `capab_profile`) gave `no planned-type`, which unplans the card. Now only the named
  fields are reset; `planned_type` or the identity alone still unplans. The named fields
  are taken before defaults are stripped, so a named default value still counts.
- `isam_interfaces`: `user` on a `pon:` port fails before any command (the device answers
  "it is not possible to configure a name on this interface"); the ONT's `desc1` is the
  place for it.

### Topology: an ONT's slots read slot by slot

- ONT -> ONT slot reads the ONT's slots one by one over the documented range
  (`Gpon::OntSlotId` 1-14, CLI reference 6.14):
  `info configure equipment ont slot <ont>/<n> flat detail`, about 0.07 s each on
  ISAM-HOST-01. Before, it read the whole `equipment ont slot` node (9.9 s there) for a single
  ONT. A slot is present by its own line; absent by `instance does not exist` or a complete
  header-only reply; anything else makes the relation an error. Exhaustive over the
  identity space, so absence is proven, not taken from a rule.
- The scoped limit (32) now counts reads: 14 per ONT, one per UNI or PON address as
  before, so the UNI and PON decisions are unchanged and more than two ONTs read the node.
- Live, read-only on ISAM-HOST-01: scanned children equal the node's for 12 ONTs; an ONT
  refresh takes 10.7 s (22.8 s before, with the UNI probe; 45 s with neither).

### Refresh: family reads for PPPoE L2 and ARP-relay statistics

- `pppoel2_statistics` and `isam_arp_relay` (both `silent`: a targeted read of an enabled
  VLAN port prints only the header) are read with one whole `flat detail` read in a
  refresh from 4 instances on. Live writes on ISAM-LAB-01 (restored) showed that the
  whole read lists every enabled port and nothing for a disabled one, so a complete whole
  read proves both states. On ISAM-HOST-01 that read takes 0.07–0.08 s, against 577 targeted
  reads (about 160 s) per section for one card. Ports the whole read names are present
  (`isam_arp_relay`) or read targeted (`pppoel2_statistics`, no facts parser here).
- `FAMILY_READS` entries may set `lists_silent` for a `silent` section with that live
  evidence; every other section with an absence policy stays targeted.
- A family read proves absence only when every line is understood: spinner residue at a
  line start is removed first (it hid the line from parser and prefix, so an enabled port
  read as absent), and a reply with any other unrecognised line leaves every unnamed
  instance unverified (read targeted).

### Fix: enabled PPPoE L2 statistics were read as absent

- `pppoel2_statistics` is a switch without attributes. With statistics on, a targeted read
  of the VLAN port prints only the header (also with `detail`); the whole read lists the
  port. With statistics off, the targeted read answers `instance does not exist`. Live
  write, ISAM-LAB-01 2026-11-30, restored. The section had no absence policy, so the
  header-only answer of an *enabled* port was taken as confirmed absence (`isam_read`,
  targeted gathering, `isam_refresh`). It now has the `silent` policy, like
  `isam_arp_relay`: header only means present, only the explicit error proves absence.

### Refresh: family reads for the ONT families; alarm messages after a reply

- A refresh reads `ani_onts`, `ntp_onts`, `uni_onts`, `l2uni_onts` (both sections),
  `xdsl_onts`, `ethernet_onts` and `equipment_onts` (interfaces, slots, loops,
  pm-collects) with one `flat detail` family read instead of one targeted read per
  instance, from a measured number of instances on (`topology/family_reads.py`). On
  ISAM-HOST-01 (1281 ONTs, read-only) each family read names every instance and takes 7–69 s,
  against about 0.28 s per targeted read. A card with 149 ONTs needs 149 reads per
  section; most of these sections now take one read. Thresholds are the ISAM-HOST-01
  break-even times 1.25. `qos_interfaces` (> 600 s whole) and `pppoel2_statistics`
  (251 s) stay targeted.
- The device prints asynchronous alarm messages into replies (`… major alarm cleared for
  ont …`). Such a message after the terminator no longer makes a flat reply incomplete
  (family reads, discovery sources, scoped bridge-port reads); only the device's alarm
  format is dropped, and a message inside a reply is still not understood. Before, one
  alarm turned a whole family read into unverified instances read again one by one.
- `facts/node_reads.detail_command`: the `flat detail` form of a registry read; the
  registry guard accepts it.

### Probed enumeration: one whole source, all relations or none

- A round probes the relations of one whole source only when all of them fit in the
  budget. Otherwise the whole source is read once and serves every relation of it. Before,
  a ISAM-HOST-01 card refresh probed 64 UNIs and then read `info configure ethernet ont flat`
  for the rest anyway.

### Probed enumeration (opt-in): card ports and UNIs without the whole source

- New option `enumeration` (`source` default, `auto`, `probed`) on `isam_refresh` and
  `isam_topology_discovery` (docs/probed-enumeration.md). With probing on, card → PON /
  xDSL line / Ethernet port / bonding group / LAG (cards of a planned type in
  `topology/cards.py`) and ONT slot → UNI (slot type `ethernet`, one UNI per data port)
  are enumerated by reading every expected child on its own
  (`show interface port <port>`) instead of the whole `show interface port` (68 s on
  ISAM-HOST-01) or `info configure ethernet ont flat` (26 s).
- A probed relation is `ok` only when every expected child is confirmed; its record has
  `read_scope: probed`, `bound: rule` and `discovery_version: 2`. The upper bound of the
  children comes from the rule. An expected child not confirmed is an error
  (`expected_child_missing`, `unconfirmed`), never fewer children. `auto` then reads the
  whole source (with `allow_broad_read`).
- At most 64 single-instance reads per round when probing is on, scoped reads first as
  with `source`; a whole source already read in the run is reused, never probed.
- `rule_drift`: a whole-source read of a relation with a rule that found another number
  of children than the rule expects (outcome of `isam_refresh`, field of the discovery
  record). Present only when there is a drift.
- `isam_topology_discovery` takes the card's `planned_type` (top level, as the default for
  every card request, or per request; conflicting types for one card fail) as the rule
  input; an ONT slot's line is read with one slot read, counted against the budget.
- With probing on, `isam_refresh` statistics add `probed_relations` and `probes`.
- With `enumeration: source` nothing changes: same reads, version 1 records, same
  statistics, same scoped limit (32 parents).

### `equipment_onts`: read only the sections you need

- `isam_equipment_onts` has the `sections` option of `isam_equipment` (with
  `state: gathered`), and `isam_read` accepts `sections` for `equipment_onts`: `interfaces`,
  `slots`, `sw_ctrls`, `loops`, `pm_collects`. Only the CLI nodes of the selected sections
  are read. On ISAM-HOST-01 (1281 ONTs, read-only) the whole family takes 64.7 s, `slots`
  alone 9.9 s, `interfaces` alone 44.4 s. Without `sections` the family is still read with
  the one whole command.
- The facts side of `sections` is one shared helper (`facts_base.selected_sections`,
  `only_sections`) and the module check one function (`node_reads.check_sections_option`),
  so further node-read families only register their nodes.

### Topology: ONTs of a PON from the status table, ONT slots from their node

- Fix: PON -> ONT discovery read `show equipment ont interface`, which lists only ONTs
  with equipment data. On ISAM-HOST-01 it omitted two configured ONTs that had never come
  up (1279 rows for 1281 configured ONTs), so discovery confirmed their absence. It now
  reads the ONT status table, which lists every configured ONT (1281 of 1281):
  `show equipment ont status pon <pon>` for one PON (`read_scope: scoped`, about 0.5 s
  per PON instead of the 9.4 s index; no `allow_broad_read` needed), the whole table for
  more than `SCOPED_MAX_PARENTS` parents. The footer count must match the rows; text
  after the footer (asynchronous alarm messages) is ignored. A PON the device says does
  not exist has no ONTs.
- ONT -> ONT slot reads `info configure equipment ont slot flat` instead of the whole
  `info configure equipment ont flat` (ISAM-HOST-01: 9.9 s instead of 64.7 s; the slot node
  holds exactly the whole reply's slot lines).
- `ont_serials` (`isam_facts`) documents that the index can omit configured ONTs: to
  check whether a serial is in use, use `ont_status`.
- Upgrade note: discovery results recorded before name the old commands and no longer
  attach to a graph; re-run discovery.

### Non-LT card refresh planning

- Refresh planning no longer raises `NotEncodable` for NT, VLT or ACU cards on
  sections that require a bare LT-card identity. Such sections are explicitly
  listed as `identity_not_applicable`, not as absent. Equipment slot reads keep
  the original card identity; missing discovery evidence still prevents a
  complete refresh.

### Read only the sections you need (`isam_equipment`, `isam_read`)

- New option `sections` on `isam_equipment` (with `state: gathered` only) and on an
  `isam_read` request: select which sections of the family to read, the way
  `gather_subset` of the network facts modules does. A name adds a section, `all` adds
  every one, `!name` removes one (only exclusions start from all). Only the CLI nodes of
  the selected sections are read, and only those sections are returned, every instance of
  each. On a production FX-8 `sections: [slots]` is one `info configure equipment slot
  flat` (about 0.6 s) and `sections: ["!diagnostics_sfp"]` skips the slowest node (6.2 s
  for 350 bytes); the whole resource takes about 8.3 s.
- `isam_equipment` sections: `shelves`, `slots`, `appliques`, `protection_groups`,
  `diagnostics_sfp`, `protection_elements`, `racks`, `external_link_assigns`,
  `external_link_hosts`, `envbox`, `isam`, `fan_tray`. An unknown name or a selection
  that names no section (`["slots", "!slots"]`) is refused, an empty list reads the whole
  family; `sections` cannot be combined with `config` naming instances or
  with `ids`/`section` of an `isam_read` request, and a write state with `sections` fails
  (it compares against the whole resource). Without `sections` nothing changes.
- A failing node still falls back to the whole read; the result then keeps only the
  sections asked for. `facts/node_reads.py` has the section-to-node map (`SECTION_NODES`)
  and `resolve_sections`, which other node-read families can register with.

### ACU slot identity

- The documented `acu:<rack>/<shelf>` equipment slot is now a shelf-owned `card`.
  Card discovery no longer rejects the whole slot source on FX-8 shelves (ISAM-HOST-01,
  ISAM-HOST-01) because of `configure equipment slot acu:1/1`, and an ACU slot from
  `isam_equipment.slots` gets a resource-graph edge instead of an `unknown_owner` gap.
  Transceiver identities under `acu:` remain unmodelled.

### One registry of family reads (facts and topology discovery)

- `facts/node_reads.py` writes each family's device reads down once (node commands,
  whole reads, `read_nodes` with fallback). The `isam_equipment`, `ethernet_onts`,
  `equipment_onts` facts, the `interface_status` and `ont_serials` subsets and topology
  discovery resolve their commands there, so an improvement to a family's read reaches
  discovery as well.
- Discovery reads only the equipment nodes it needs instead of
  `info configure equipment flat` (every ONT's configuration included): cards from the
  slot node, shelves from the shelf node, appliques from the applique node, racks from
  the rack **and** shelf nodes (racks without a line of their own come from shelf
  identities). Each part must be complete (terminal delimiter) or nothing is confirmed
  absent. Read-only: ISAM-HOST-01 rack/shelf/applique discovery 79.8 s to 9.4 s, lab 11.0 s
  to 9.8 s, identical results.
- Tests fail when discovery or the refresh family reads spell out a registry command.
- Upgrade note: a discovery result recorded before this release names its source as
  `info configure equipment flat`; attaching such a result to a graph now fails
  (`ValueError`, the source no longer matches). Results already in a stored graph keep
  counting until they expire (the whole read was valid evidence). Re-run discovery
  instead of re-attaching old results.

## 1.1.0

Faster `isam_equipment` reads and one new option (additive). Live on a test instance, read-only,
ISAM-HOST-01 overview (8 families): read task 170.7 s (1.0.1, production) to 105.6 s, with
identical data apart from the new `fan_tray` and volatile ONT optical levels. Also adds
planned work for family boundaries and a shared read registry
(`docs/work_packages.md`).

### isam_equipment: fan tray mode

- New settings block `fan_tray.fanmode` (`auto`, `eco`, `protect`, `classic`) for
  `configure equipment fan-tray fanmode` (Equipment Configuration Commands 5.19). It was
  listed by the device but modelled by no family. The device has no `no` form and the
  reference documents no default, so `deleted` never sends it and `replaced`/`overridden`
  leave it as it is when `config` has no `fanmode`; a given `fanmode` is sent. Read with
  the other equipment nodes (now twelve). Read-only: ISAM-HOST-01 reports `classic`, the lab and ISAM-HOST-01 list nothing;
  all other facts unchanged.

### Faster isam_equipment reads (overview refresh)

- `isam_equipment` reads the whole resource node by node (`info configure equipment
  <node> flat` for shelf, slot, applique, protection-group, diagnostics sfp,
  protection-element, rack, external-link-assign, external-link-host, envbox, isam)
  instead of `info configure equipment flat`, which also renders every ONT's
  configuration (the `equipment_onts` family, not parsed here). ISAM-HOST-01 (FX-8, GPON):
  72.5 s to 8.7 s device time; the same facts read through Ansible 83.7 s to 17.5 s.
- Read-only evidence on four device types (lab FX-8, ISAM-HOST-01, ISAM-HOST-01 7330 FTTN,
  ISAM-HOST-01 FX-4): the node reads hold exactly the whole read's lines of these nodes,
  and the parsed facts are identical (also through the real connection on the lab and
  ISAM-HOST-01). The whole read only adds fan-tray and replan, which this family does not
  parse. On a near-empty MSAN the node reads cost about one second more.
- If any node read fails (for example a release without one of the nodes), the previous
  whole read is used, so no node is ever lost. A unit test keeps the node list in step
  with the template's parsers.

## 1.0.1

Performance release; no schema or behaviour change of the configuration modules.

### Faster ONT refresh: scoped bridge-port discovery

- The bridge port of a UNI and its VLAN ports are discovered from the bridge port's own
  `info configure bridge port <uni> flat detail` read instead of the device-wide
  `show interface stack` (7.5 of 15.4 s of an ONT refresh on the lab, 111 KB; larger on
  production MSANs). Lab, template ONT: 16.4 s to 9.1 to 11.3 s, with identical objects,
  all 40 section outcomes and gaps; an absent ONT's refresh is unchanged and complete.
- Read-only evidence: the lab's whole stack and its `flat detail` bridge configuration
  list the same 139 bridge ports and the same 359 VLAN ports. Absence follows the
  targeted-read contract (header only or "instance does not exist": none; a missing
  lower interface: a gap). The command echo is stripped strictly; anything else in
  the reply fails closed as a named discovery gap.
- Bare line/LAG addresses keep the stack (an Ethernet port and its LAG share the
  address; only the stack's typed lower layer tells which carries the bridge port). With
  more than 32 UNIs in one discovery round the single stack read is cheaper and used.
  A scoped read needs no `allow_broad_read`.

## 1.0.0

First major release, combining the previously unpublished 1.0.0 and 1.1.0 work.
This is a breaking upgrade from 0.3.14: review the schema and state-contract changes
below before replaying older configuration. Targeted reads distinguish presence,
confirmed absence and named gaps; topology refreshes discover and read an object's
subtree. The ONT lifecycle is lab-verified: creation and deletion through the caller's real
check/apply pipeline, read-back through the caller's reads, idempotence by a repeated the caller check, field changes
through direct module runs (see `docs/live-validation-2026-11-28-ont-lifecycle.md`). Validation is
configuration-plane evidence, not a claim of live subscriber traffic testing.

### Upgrade and validation boundary

- Configuration schemas and deletion semantics changed from 0.3.14. Use the current
  argspecs, a fresh targeted read and check mode before applying an older plan.
- ONT creation/removal, bridge VLAN transitions, UNI settings and QoS bindings were
  exercised on scratch lab objects. Live service interruption, optical registration
  and subscriber traffic are not covered by those configuration tests.
- DHCP relay state is not observable on the tested firmware; a read reports a named
  gap, never invented presence or absence. The QoS owner of a bonded xDSL line also
  stays a named gap: the configuration plane cannot decide it
  (`docs/live-validation-2026-11-28-bonded-qos.md`).
- Some non-ONT families still use netcommon's resource base; they do not support the
  offline removal preview or the migrated base's partial-execution reporting. The
  module's RETURN documentation describes the supported behavior.

### Owner-absence proofs

- `isam_read`: a missing dependency can be resolved by a fresh, exact owner-existence
  read chosen from the shared relations and containment model. Only confirmed absence
  proves the dependent entry absent; missing output, failed reads, ambiguous ownership
  and conflicting evidence do not. Proof reads are reused within the batch, returned
  as `absence_evidence`, and never widen the requested data. This closes the bridge
  port left unverified after its UNI was removed, without a bridge-specific exception.

### Read outcomes (`read_outcomes`)

- Every targeted read (`state: gathered` with `config` naming instances) of the
  ONT/access families now reports `read_outcomes`: one sanitized outcome per
  addressed instance naming the config section, the selector (composite
  identities joined by `/`), the command axis (`ok`, `rejected`, `failed`) and
  the instance-existence axis (`present`, `confirmed_absent`, `unknown`), plus
  the resource-level parse axis (`failed`, `unverified`). Outcomes are stable
  enums — raw device text is never recorded, and the failure message of a
  failed targeted read names only the resource, the selectors and the error
  class.
- A named instance the device rejects (`invalid token`) is missing from
  `gathered` like an absent one; the module warns, naming the rejected
  selectors, and `read_outcomes` keeps its existence `unknown`.
- Absence and rejection are recognized only on device message lines, not in
  configuration text (a description reading "instance does not exist" no
  longer marks a present instance absent). "The interface index cannot be
  calculated" is a missing dependency (`dependency_gap: interface-index`,
  existence `unknown`), not a confirmed absence; write states still drop
  such a reply, as before.
- `confirmed_absent` is the only outcome consumers may act on: the device's
  explicit "instance does not exist" about that instance, or the header only
  in both `flat` and `flat detail` (docs/targeted-read-contract.md).
  `unknown` (an invalid-token rejection, a missing dependency, another
  instance's line, a section whose reads never show it, or a failed read) is
  never treated as absence — keep, do not remove, configuration for `unknown`
  instances.
- An explicit targeted request is never served partially or silently widened:
  a request that cannot be read in full (a named instance without an identity)
  fails before any command is sent, and a failed read fails the module
  carrying the sanitized outcomes.
- The logic is central (`facts_base.get_scoped_config` /
  `get_targeted_config`, attached once in `IsamResourceModule.result`); there
  is no per-family outcome code. Whole reads, write states and `isam_facts`
  carry no `read_outcomes`, as before.

### Whole-node reads

- Two instance lists have no single-instance read on the firmware
  (`interface_alarms`; the `isam_vlan_global` priority-regen profiles, which
  answer "invalid token" when addressed individually). For them a targeted
  request reads the whole node once — the only read the device exposes — and
  reports each named instance from the parsed catalog: `present` when the
  catalog lists it, `unknown` when it does not. Catalog absence is never
  `confirmed_absent` (the parser's catalog completeness is unverified, and an
  unrecognized reply line would make a configured instance vanish from the
  catalog); only the device's own node-absence signal confirms absence.
  `gathered` stays the full catalog, unfiltered — the documented exception to
  the scoped-read contract.
- The per-resource read scope is machine-readable in `TARGETED_READ_SCOPE`
  (`whole_node` for these two families, `instance` for the rest), derived from
  the read commands the facts classes send; a test pins it against the facts
  classes that call the whole-node read path, in both directions.
- A reply the family parser cannot process is classified before the module
  fails: parse axis `failed`, every requested instance `unknown`.

### Module interfaces and documentation

- `config` and `running_config` are no longer mutually exclusive in any
  resource module that offers the offline preview (an action state with
  `running_config` renders against it), including the grammar-table families,
  `isam_ethernet_line` and the QoS families; their API baseline constraints
  changed accordingly.
- Documentation matches the argspec of the ONT/access modules: `isam_ntp_onts`
  documented options it does not have; `isam_pon_interfaces` and
  `isam_ani_onts` options were undocumented. The standard resource RETURN
  values (`before`, `after`, `commands`, `rendered`, `gathered`, `parsed`)
  carry a generated, argspec-checked doc block in every module.
- `isam_bridges` moves to the shared resource base: targeted `gathered` reads
  return `read_outcomes` (a missing bridge port is `confirmed_absent`), and
  `running_config` with an action state renders an offline preview, so
  `config` and `running_config` are no longer mutually exclusive. Its
  documentation matches the argspec (`rendered`/`parsed` states, the
  `insert-mirror-vlan` and `filtervlanandpbit` choices; device defaults are no
  longer documented as option defaults).
- `isam_system_security`: option descriptions written from the CLI guide; its docs
  match the argspec (enforced by the contract tests once the module is registered).
- `isam_system_security`: `overridden` fails, before anything is sent, instead of
  removing a RADIUS auth server a kept RADIUS policy references, or a RADIUS policy
  the auth-super-user operator-policy or a kept domain references.
- `isam_security_ext_authenticator`: the undocumented, unused `provider` option is
  removed.

### Review follow-ups

- `isam_software_mngt`: an OSWP slot (1 or 2) is never removed (`no oswp N` is
  not a device form); its resettable attributes (`activate`, `auto-verify`,
  `on-schedule-time`) return to their defaults instead. `admin-state` changes
  only when named; `activate` and `auto-verify enabled` are never sent unless
  named.
- `isam_linetest`: `overridden` fails before any command when it would write a
  parameter to a session it destroys.
- Settings blocks (`isam_pppox_relay_global`, `isam_nat`, `isam_error`,
  `isam_cwmp_plt`, `isam_pon_global`): `deleted` with config resets only the
  named attributes.
- `isam_xdsl_lines`, `isam_ethernet_line`: the docs warn that `overridden` and an
  identity-only `deleted` send `no admin-up` (the line goes down).

### Topology refresh

- New module `isam_read`: several isolated reads on one MSAN in one task (whole
  families, named instances of one instance list, or operational subsets), each with
  its own outcome: `returned_ids`, `confirmed_absent_ids`, `unverified_ids`, and
  `dependency_gaps` for unverified instances whose read named a missing object they
  depend on. Credentials are removed (argspec `no_log` fields and known secret names);
  warnings are reduced to stable categories.
- `topology.refresh`: the complete refresh of an ONT, PON or card in rounds (context,
  discovery, configuration reads, referenced definitions) and its evaluation: every
  applicable (object, section) is present, confirmed absent or a named gap.
  - An entry the device creates with its object is present with defaults only when
    the object exists, and absent when it is proven absent.
  - A dependency gap ("lower-interface does not exist") is absent when the object it
    hangs on, or an ancestor, is proven absent; otherwise a labelled gap.
  - Card-type rules (`topology/cards.py`): child kinds per card type, sections that
    do not apply, entries created with the card; from a read-only fleet survey.
- The topology catalog is derived from one relations file per family
  (`relations/`): identity, object kind, `creates`, `created_with`, `references`,
  `requires`, observability, with their evidence. `export_catalog()` is unchanged
  for every existing key and adds `creates`, `created_with` and `requires`.
- Write order and dependency graph (`topology/write_order.py`, `dependencies.py`) with
  the filters `isam_write_steps` and `isam_dependency_graph`.
- Behaviour change in owner resolution: a bare QoS index belongs to the LAG where one
  exists (QOS MGT error 216, lab 2026-11-25); before, the Ethernet port and the LAG were
  reported as ambiguous. A bare QoS index shared by a DSL line and its bonding group
  stays ambiguous (owner not verified).
- `evaluate()`: discovery and a creating section that disagree on an object's existence
  are a `conflicting_existence` gap; nothing below that object is concluded from either
  side.
- Test: every `created_with` section is reset, never removed, by its module in
  `deleted` and `overridden`.
- New module `isam_refresh`: the whole refresh of one object (ONT, PON, card, ...) in
  one task on one connection: context, discovery rounds, configuration and reference
  reads, evaluation. Every discovery source is read once per task. `sections` makes it
  a partial refresh: only those sections are read, and discovery goes only as deep as
  the objects they configure. A discovery source that is not understood is a named
  gap, not a failed task. Returns run statistics (`stats`).
- `isam_refresh` reads a section as one `flat detail` family read where the measured
  read plan (`topology/family_reads.py`) says it is cheaper: PAE ports, EFM OAM, INM
  sensors, L2CP user ports, PPPoE client interfaces, and interface ports from 40
  instances (QoS interfaces stay targeted: 1 MB on a production MSAN). Presence comes
  from the family's parser; absence only from a complete reply (terminal delimiter) in
  which no line names the instance; every other instance is read targeted. Sections no
  read can show (`observable: False`) are not read and stay named as not observable.
  A requested section that configures nothing under the root is a gap
  (`section_not_under_root`); a refresh that does not converge fails cleanly.
- Discovery records are dated when their source was read, not when the cached reply
  was parsed. In `isam_topology_discovery`, a connection failure is reported as a
  `status: error` record (error class only), never as an empty child list.
- `isam_topology_discovery`: `requests` enumerates several relations in one call and
  reads each source command once (results in `discoveries`). The bridge-port and
  VLAN-port rounds of a card read the interface stack once each instead of once per
  line (96 reads of ~8.5 s on an NDLT-F card).

### xDSL bonding

- `isam_xdsl_bonding` reads bonding groups (`group_profile`, `group_rtx_profile`,
  `up`) and boards (`vect_fallback`, `group_profile`, `group_rtx_profile`), also
  targeted with `state: gathered` and `config` (with `read_outcomes`). Writing groups
  or boards fails before any command (no write form verified on a device yet).
- `group_assembly_time` is parsed also from `flat detail` output; the whole read is
  `info configure xdsl-bonding flat`. The module renders action states offline against
  `running_config` like the other families.

### RADIUS removal order

- `isam_system_security`: removals of RADIUS policies and auth servers are rendered
  last, policies before servers, after domains, auth-super-user and every policy update.
  An `overridden` that removes a policy and the server it uses (or `deleted` of
  everything) no longer has the device refuse the server removal midway. The check
  that refuses removing an entry a kept referrer still names is unchanged.

### QoS interface write guard

- `isam_qos_interfaces` refuses, before anything is rendered or sent, a setting the
  interface kind never accepts (relations `refuses`, live write on the lab
  2026-11-25: e.g. a CAC profile on an ONT, QOS MGT error 42; an upstream queue count
  on a UNI or a bare port, error 48). A value a kind only displays (a LAG's
  `ds_num_queue`, error 45) never becomes a command: equal to or omitted against the
  device's value it is left alone (no `no ds-num-queue` either), a different value is
  refused, and without a device value (`rendered`) it is skipped with a warning. Check
  mode and `rendered` show a refusal instead of an apply failing midway. The guard
  existed on the old write-order line only.

### RADIUS policy servers in deleted

- `isam_system_security` `deleted` naming servers of a RADIUS policy
  (`{name: P, servers: [{index: 2}]}`) removes those server entries (`no servers 2`),
  not the whole policy. The policy itself is removed by its identity alone, or by an
  entry naming every attribute and every server with all its attributes (a gathered
  entry), as before.

### QoS owner of a bonded xDSL line: investigated, stays a named gap (lab write 2026-11-28, restored)

- A bare QoS index on a bonded xDSL line remains an `ambiguous_owner` gap (line or
  bonding group). A scratch experiment on the service-free card 7 (temporarily planned
  NDLT-F without a board, restored with identical full captures) showed that the
  configuration plane cannot decide it: every index has a line, a bonding group and one
  QoS entry; a group must start with its own line (XDSL MGT error 35 otherwise), so its
  index is always also a line's; bonded member lines keep and accept their own QoS
  entries, unlike LAG members (QOS MGT error 216). Deciding it needs traffic or
  operational data on an equipped NDLT card with two service-free lines.
  Details: `docs/live-validation-2026-11-28-bonded-qos.md`.

### Remaining gaps (2026-11-28)

- Resource modules built on `IsamResourceModule` (every ONT family, QoS, xDSL, VLANs,
  system security and the other migrated families) send their commands one per
  transaction and, when the device refuses one, report the partial execution in the
  shared schema (as the action modules and the ONT deletion): `accepted` (applied before
  it), `failed_command` (outcome unknown), `pending` (never sent),
  `failure_phase: execution`; `changed` is true, since the failed command may have taken
  effect. Before, the failure named only the device message and which commands had been
  applied was lost. The 20 families still on netcommon's `ResourceModule` (among them
  `isam_link_agg`, `isam_system`, `isam_traps`, `isam_igmp`, `isam_xstp`) are unchanged. Lab 2026-11-28: `isam_qos_maps` with an accepted and
  a refused ctrl-pkt command reported exactly that (restored, snapshot identical).
- `isam_link_agg`: `deleted`/`replaced`/`overridden` no longer re-send `no max-active-port`,
  `no swo-threshold` or `no priority` to a group that already shows them (read as 8/0/0).
  Documented that resetting `mode` was verified on a LAG with its own port only.
- Generated module docs: `tools/sync_resource_return_docs.py` crashed on modules without
  `RETURN` (`isam_igmp`, `isam_mcast_control`, which now have one); it documents the
  offline removal preview only for modules that have it (built on `IsamResourceModule`,
  `deleted` allowed without `config`), not for those on netcommon's base, which ignore
  `running_config` in `deleted`; `tools/sync_read_outcomes_docs.py`
  could not insert its block into 8 targeted modules, and 21 modules carried an outdated
  text. All regenerated; the `docs` gate now runs both tools with `--check`.
- The targeted syslog route read (`isam_system`, `syslog.routes`) answers present and
  confirmed absent on the lab device; no change needed.

### ONT lifecycle lab test (2026-11-28, card 7 test ONT, device restored: 0 differing lines)

A complete customer ONT was created, read, changed and removed on the lab device through
the caller's change pipeline (plan reads → change set → check → apply with approval). Fixed:

- `isam_interfaces` reports read outcomes: a targeted read now records each port present,
  confirmed absent ("instance does not exist") or unknown. It read through
  `get_scoped_config` without an outcome collector, so `isam_read` reported every port
  unverified, even ports the device said were gone. The config class now uses
  `IsamResourceModule` like the other ONT families (read outcomes, command safety, and the
  offline removal preview: `deleted` with `running_config` and no `config`).
- `isam_interfaces`: `severity no-value` (no severity set, and none settable on a VLAN
  port) is never sent, and a device value `no-value` is never reset; `deleted` sent
  `no severity`, which the device refuses on VLAN ports ("it is not possible to configure
  a severity on this interface"). A desired `no-value` on a port with a set severity
  means unset and sends `no severity`.
- `isam_bridges`: the port's TPID table (`vlan-tpid<n> <n> no tpid`, device-created,
  printed only by detail reads) no longer becomes unknown fields (`vlan_tpid0: 0`) that
  the argspec rejects; a set TPID is reported with a warning (not modelled).

### Deterministic command order (ONT lifecycle lab test 2026-11-28)

- Every resource module sends the same commands in the same order for the same input,
  in every process. netcommon's `dict_merge` added new instances through a set
  difference and merged lists through a set, so the order followed Python's per-process
  hash seed. the caller fingerprints a check and writes only when the re-check is identical; its
  apply gate refused a complete ONT creation on the lab device because `isam_interfaces`
  and `isam_qos_interfaces` listed the same commands in another order. The collection now
  uses its own order-preserving `dict_merge` (instances in the order given; lists as the
  ordered union). `isam_arp_relay` `replaced`/`overridden` removes in device order.

### Lab-verified resets (lab write 2026-11-28, everything restored, snapshot identical)

- `isam_link_agg`: `deleted`, and `replaced`/`overridden` omitting them, return
  `load_sharing_policy` and `mode` to `mac-src`/`static` by setting them: the device has
  no `no load-sharing-policy`/`no mode` (invalid token). A group already at those values
  gets no command. Adding and removing a member port stay their own lines (no longer
  packed with other group settings).
- `isam_qos_interfaces`: `deleted` never resets a value a kind only displays
  (`ds_num_queue` of a user port, i.e. a bare port address such as a LAG or an xDSL line;
  setting it on a LAG is refused with QOS MGT error 45).
- `isam_qos_maps`: the ctrl-pkt reset form (`no dscp`/`no pbit`/`no tc`, alone or
  combined) is verified on the device; which values a protocol accepts depends on the NT.
- `isam_interfaces`: documented that `deleted` never brings an interface up.

### ONT and access resource coverage

- New resources `isam_l2uni_onts` (UNI performance monitor incl.
  `pm-collect-ext`, TC-layer thresholds) and `isam_uni_onts` (UNI TC layer),
  keyed by `uni_idx`; defaults are not reported; removal resets to the default.
- New resources for small global settings: `isam_pon_global` (burst-burst and
  ranging mode) and `isam_trouble_shooting_pon` (statistics interfaces and
  thresholds, targeted by name).
- `isam_equipment` models more sub-regions: `diagnostics_sfp`,
  `protection_elements`, `racks`, `external_link_assigns`,
  `external_link_hosts` (lists, targeted by id) and the `envbox`/`isam`
  settings blocks. Previously dropped (detail-only on the lab device).
- Attribute coverage extended for equipment shelf/slot/applique slots read
  `capab_profile` and `operational_mode`; equipment ONT interface docs include
  previously undocumented options. VLAN priority-regen profiles
  (`isam_vlan_global`) and CFM settings extended where ONT access needs them.
- Detail output: every ONT/access family reads `info configure detail flat`
  without failing (unknown keywords are dropped, never fail the read). Fixed:
  `isam_equipment_onts` (sw-ctrl cfgfiles and `delay_act`, ten interface
  sub-nodes such as `tc_layer`, `ethernet`, `cpu_load`; new `loops` and
  `pm_collects` lists).
- `isam_generic_pon` rebuilt on the attribute table: values are read and
  written as values (a bare node line is the default, not a flag), `deleted`
  touches only named sections and settings, and naming a subsection keeps the
  parent attributes.

### ONT write-path fixes (lab-verified)

- `isam_equipment_onts`: `admin-state` is sent on its own line (the device
  rejects it packed into the ONT creation command). `deleted` admin-downs ONT
  slots as well as ONTs before removing them, removes the removed ONT's
  unnamed slots, and keeps sibling ONTs untouched. `replaced` no longer sends
  `no subslocid` (which does not exist); `WILDCARD` (the device's unset value)
  counts as unset and a set value is kept. A `log-auth-pwd` shown masked no
  longer counts as configured.
- `isam_ani_onts`: a changed threshold of an existing entry is sent (the
  compare only looked at `tca_thresh`). The entry exists as long as its ONT,
  so `deleted`, `overridden` and `tca_thresh: false` reset its thresholds
  instead of sending `no tca-thresh`, which left it in place and made
  `deleted` never idempotent. The upper threshold must not be below the lower
  one (GPON MGT error 238).
- `isam_ntp_onts`: the NTP ONT entry also exists as long as its ONT, and
  `configure ntp no ont` is accepted without any effect; `deleted` and
  `overridden` reset the set attributes instead.
- `isam_ethernet_onts` `deleted`: a UNI named by `uni_idx` alone resets the
  UNI, and a UNI named with settings resets only the named settings.
- Whole-entry `equipment_onts` deletion reasserts shutdown even for
  gathered-down interfaces/slots, waits for propagation and verifies each
  targeted detail read before sending any removal. Readiness checks are
  bounded; read errors/timeouts stop the operation. No write is retried, and
  failures report accepted, failed and pending commands with an unknown
  outcome. Check mode neither waits nor sends shutdown/removal commands.
- Targeted `gathered` no longer misses `isam_trouble_shooting_pon` interfaces
  with only default settings: their detail read prints nothing either; the
  instance exists when that read does not fail with "instance does not exist".

### QoS: new resources

- New resource `isam_qos_tca`: per-port/queue QoS threshold crossing alarms
  (`configure qos tca <port> queue <n>`), composite identity (`name`, `queue`), targeted
  gathering, all seven states. Queues always exist on the device and reset in place:
  `deleted`/`overridden` reset attributes (named attributes only themselves), and
  `tca_enable=false` equals the device default when comparing.
- New resource `isam_qos_global`: the bare `configure qos` settings (`general`),
  per line card `qos global <lt>` (`line_cards`, targeted by name), the
  DSL/NNI/protocol ctrl-pkt policers, `pbit_scheduling` and `upstr_prot_dsl`. Reading
  `general` needs `info configure qos flat` (the node has no own `info` path), so it is
  only read when in scope; per-node reads replace absent nodes with empty settings.
- `isam_qos_global` and `isam_qos_maps` `overridden` act only on the named sections
  (an empty dict or list names a section): overriding `general` no longer resets line
  cards, policers or pbit scheduling nor removes ctrl-pkt policers, and overriding
  `tc_map_dot1p` no longer removes the dscp and ctrl-pkt entries. Within a named list
  section, entries not given are still removed or reset.

### QoS: profile and map rework

- `isam_qos_profiles` is rebuilt: every parameter of the eleven profile types parses
  (flat and `detail` forms incl. `no X` defaults), dependent parameters go in one packed
  command per profile (the device rejects `excess-info-rate` before `type`), changing a
  shaper's type fails before anything is sent, mandatory parameters are kept instead of
  invalid `no` resets (warned), profile deletion emits no trailing field resets, and
  `use-dei` renders as a bare flag. Options keep their historical CLI spelling; the
  snake_case spelling of every CLI-named option is accepted as an alias, and all options
  are documented. The packed command names each parameter once (a request omitting a
  mandatory parameter sent the changed one twice), and the documentation states that
  `overridden`/`deleted` remove profiles without checking whether they are in use.
- Breaking: `isam_qos_maps` models `up-ctrl-pkt`/`dn-ctrl-pkt` in the real device form
  (`<protocol> [dscp <n>] [pbit <n>] [tc <n>]`; was `queue`/`profile`), requires the
  fields the device needs to set an entry, and renders `dscp-map-dot1p ... dot1p-value`
  (was `dot1p`). `deleted` removes only the named entries, not whole map families.
  `replaced`/`overridden` reset the ctrl-pkt parameters an entry omits with the inline
  `no dscp`/`no pbit`/`no tc` form (they never converged before), and device defaults
  (`dscp -1`, `pbit 7`, `tc -1`) count as unset when comparing.

### QoS: interfaces

- `isam_qos_interfaces` runs on `IsamResourceModule` (offline action states, command
  safety). Detail placeholders (`none`, `not-applicable`) no longer become removal
  commands: `not-applicable` is never sent (a real target value is kept), unset
  `none`/`not-applicable` top-level and queue settings render no resets, and an explicit
  `none` still clears a configured profile. `deleted`, `replaced` and `overridden`
  keep the `scheduler_node` an interface with downstream queues requires (warned; the
  device rejects its removal, QOS MGT error 52). Facts read targeted (`state:
  gathered` with `config` reads only the named interfaces); the module documents the
  QoS-before-bridge prerequisites (QOS MGT error 41, VLAN MGT error 277).

### Grammar-table families: major-release integration

- VLAN facts use snake_case keys (CLI spellings remain option aliases);
  documented value options in VLANs, SIP and software management replace
  legacy boolean approximations. Preserve the 0.3.14 safety regressions under
  the migrated schemas, including escaping embedded quotes in VLAN names.

### Shared infrastructure, state semantics and safety

- The compiled CLI grammar ships
  (`plugins/module_utils/network/isam/config_grammar.py`, generated from the
  rm_models syntaxes by `tools/compile_config_grammar.py`; rm_models itself is
  not shipped. Run the tool after CLI model changes). It records, per CLI
  node path, the attribute keywords with their value/negatable/required
  forms; the root config tree consumes it in its own PR.
- Table-driven `replaced` preserves unnamed list instances (SIP VSPs and
  software OSWPs); only `overridden` removes them. Named-instance omitted
  attributes still reset where the device supports it. LineTest `overridden`
  now permits removing a session together with its parameters, while
  rejecting unsupported parameter-only deletion on retained sessions.
- Attribute-table parsing retains known clauses after unknown leading
  attributes on explicit leaf nodes; a synthetic forward-compatibility fixture
  (`voice_sip/unknown-leading-attribute`) and parser regressions pin the case.
- Fixed configured LineTest replay: `replaced` no longer resends an unchanged
  parameter, and Ansible-injected unset options no longer cause spurious
  resets in merged/rendered. Replaced/overridden reset supported omitted
  options only when currently configured.
- Focused LineTest parser tests cover hierarchical/scoped output, duplicate
  identities, every declared session/parameter field and reset round-trips.
  Fixed trailing-`no` resets (`group-opt no`, `busy-overwrite no`,
  `force-measure no`) parsing as the string `"no"` instead of unset. No
  LineTest action is invoked by parsing or rendering.
- `isam_vlans` rebuilt as the collection's reference module: one attribute
  table (`VLAN_ATTRS`) generates the parsers, drives the facts and holds the
  device defaults; every state goes through the template and `compare()`.
  **Facts now use snake_case keys** (`protocol_filter`, `new_broadcast`, ...);
  the CLI spellings (`protocol-filter`, ...) stay accepted as option aliases.
  Fixed on the way (verified on the device with VLANs 3990/3991):
  `rendered`/`merged` dropped `dhcpv6-itf-id` and `dhcpv6-remote-id`; names
  with spaces were sent in single quotes (invalid token; now double quotes, as
  the device prints them); `replaced` sent `no mode` (mode is mandatory, no
  removal form); a new VLAN without `mode` now fails before sending. Parse ->
  render of all 47 lab VLANs reproduces the device's lines exactly (fixture
  `vlans/r6.2.04m-all-vlans`). Attribute kinds taken from the CLI guide and
  probed on the device: 16 options modelled as on/off flags are value options
  (the bare keyword is "not complete"): `dhcp_opt82_nni`, `dhcp_opt82_uplink`,
  `relay_id_dhcp`, the `*_linerate`, `*_l2_encaps`, `l2_encaps1`,
  `*_vlanaware`, `drly_srv_usr_side`, `dhcpv6_relay_id`, `dhcpv6_trst_port` --
  they are now strings with the guide's choices and defaults (setting any of
  them never worked before). Commands are packed like the device's two printed
  lines; a bare flag at the end of a command was sent separately before.
- `isam_voice_sip` rebuilt on one grammar table (`TABLE` in `rm_templates/voice_sip.py`) that
  generates the argspec and documentation and drives the facts and config.
  ~70 options modelled as on/off flags are values per the CLI guide (e.g. vsp
  `ta4`, `tinfo`, `digit_send_mode`, register/redundancy timers and modes,
  statistics `stats_5min_config`/`cdr_config`, cas `version_nbr`/
  `outg_from_no_cgpn`); a set value was read as `true` and `true` rendered a
  bare, incomplete keyword. Device defaults count as unset; `deleted` naming
  an instance removes it, naming attributes resets only those with a removal
  form; creating a vsp/cas profile requires its mandatory values. **Breaking
  schema fixes:** `system.session_timer` (the node name, never settable) is
  now the `enable` flag; `redundancy_cmd.geo_fail_over` (a value of
  `fail_x_type`, not a field) is removed and `start_time`/`end_time` are ints.
  Parse -> render -> parse of the lab capture round-trips; merged/replaced of
  the gathered facts send nothing.
- `isam_software_mngt` rebuilt on one grammar table (`TABLE` in `rm_templates/software_mngt.py`)
  generating the argspec and documentation and driving facts and config (the
  hand-written facts parser and the fragile ordered-regex template are gone).
  oswp `activate`/`auto-verify` (enums), `on-schedule-time` (datetime) and
  database `activate` are values, not bool flags (a set value was read as
  `true`); added the missing oswp `download_set`/`autofetch` and database
  `activate`. Packed attributes share a line; `version`/`url`/`admin-state`
  and the scalar `sw-replacement-mode` keep their own command forms.
  `on-schedule-time` and `backup`/`backupv6` are kept as raw string values.
- Setting a value back to its device default now resets it (`no <kw>`) instead
  of being a silent no-op, and is a no-op when the device is already at
  default (`isam_voice_sip`, `isam_software_mngt`). Previously the default was
  stripped from the request, so e.g. turning `auto-verify` back to `disabled`
  did nothing.
- `isam_software_mngt` and `isam_voice_sip` use the shared attribute-table
  core (`attribute_table.py`) and config base `TableResourceModule`, replacing
  their per-family copies of the table parser, default stripping, diff/render
  rules, argspec generator and state handling (they had already drifted:
  `software_mngt` did not quote `#` values, `voice_sip` lacked the option-name
  fix). One parsing rule for every table: a line belongs to a node only when
  it is bare or starts with one of its keywords; a `#` starting a word outside
  quotes begins a comment. A shared test checks that each table, its argspec
  and its documentation agree.
- `isam_linetest` migrated onto `IsamResourceModule`, so it shares the
  standard facts gathering, check-mode write path and before/after result. It
  now creates a requested session that does not exist (`session-cmd create`);
  its other device rules are unchanged and pinned by tests across every state:
  sessions are destroyed with `session-cmd destroy` (never rendered as
  configuration), parameters have no delete command (delete their session),
  and `group-opt`/`busy-overwrite`/`force-measure` reset with a trailing `no`.
  Read-only on the lab ISAM (no LineTest configured): gathered returns the
  empty structure, rendered emits declarative commands only.
- Device defaults out of the argspecs (they were injected into every request):
  `isam_vlans` merged renaming a VLAN reset `protocol-filter`,
  `new-broadcast` and `drly-srv-usr-side`; `deleted` naming a setting deleted
  the whole VLAN and sent `no id` for VLANs that do not exist (verified on the
  device with VLAN 3990). `isam_dist_service` merged reset the service type to
  apipe; `deleted` left the service (now `configure no dist-service <id>`,
  verified), the bare service line was not read. `isam_l2cp` and
  `isam_ipv6_antispoofing_slot` merged reset an unnamed setting;
  `isam_ipv6_antispoofing_slot` replaced reset unlisted slots. Facts of these
  families no longer report device defaults (`isam_dist_service` still reports
  its `service_type`).

### Lab validation

- `isam_l2cp_session`: changing an existing session always failed (the full
  creation command was re-sent; the device only accepts
  `session <index> alive-timer <value>`), and `merged` overwrote unnamed
  attributes with argspec defaults (one of them wrong,
  `dslam-name 00 : 00 : 00`). Defaults are now the device's, kept in the
  module; creation sends the given attributes, changes use the short form, and
  attributes the device only accepts at creation fail the module before any
  change.

### Regression coverage and reconciliation fixes

- Fixture audit: the synthetic L2CP fixture's always-true `len(parsed) >= 0`
  assertion is replaced with a concrete identity/value check
  (`partition_type: fixed-assigned`), with the fixture data corrected against
  the CLI guide.

### New module isam_system_security

- New resource `isam_system_security` (slice 1): operators, profiles (permissions as a
  dict), SNMP communities/views/managers/notify-profiles, RADIUS auth-servers/policies/
  auth-super-user/dyn-auth-clients. Targeted gathering by name; secret values (operator
  passwords, RADIUS secrets, SNMP community strings) registered for redaction. Derived
  from real device output (this tree is not in rm_models).
- Slice 2: SNMP notify-views, domains, SSH (server profile, access, SFTP users), file
  transfer (servers), TACACS, LI, password policy, default profile, slots,
  peripheral-management MAC filters, PAE (802.1X) port access and per-port
  authenticator / ext-authenticator, and the general settings line. Slice-1 fixes: SNMP
  communities are keyed by name and host-address, views by name and subtree; removals use
  the device form (`snmp no view X subtree S`); `deleted` with config only touches the
  named sections; values with spaces are quoted; replaced/overridden reset omitted
  attributes. All 679 security lines of the lab detail capture parse.
- RADIUS policies preserve multiple servers in `servers[]` (indexed by `index`); legacy
  flat server fields map to server 1. Dynamic authorization clients expose `admin_down`.
- Global value options fixed (`isam_system_security`): password `mixed_case`, ssh access
  `debug`/`debugkernel`, filetransfer `tftp_rollovr` (int) — options modelled as on/off
  flags that take values per the CLI guide; before, a set value was read as `true`.
- Targeted reads: `ssh.sftp_users` uses the ssh node (the device rejects
  `ssh sftp-user <name>` with `invalid token`), keeps only the named users' lines and
  reports each user present or unknown (never confirmed absent).
- `overridden` acts only on the list types and settings blocks named in `config`; an
  unnamed type is left alone (overriding every type would remove all operators, SNMP
  access and RADIUS servers of a request that only tunes, e.g., the password policy).

### Secret handling (isam_system_security)

- Fixed redacted gathered-facts replay in `system_security`: device masks and Ansible's
  `VALUE_SPECIFIED_IN_NO_LOG_PARAMETER` preserve existing secrets rather than generating
  placeholder credential commands. Masked credentials are omitted from unrelated updates
  and rejected when creating/rendering entries; concrete credential updates still work.
  Redacted identities are never guessed: merged/replaced leave those entries unchanged
  with a warning, while destructive states, rendering and targeted gathering reject them.
  Embedded redacted notify-profile communities preserve the existing SNMP version only.
- The SNMP community inside a notify profile's `snmp-version v1:<community>` is
  registered as a no_log value even when a targeted read does not read the community
  list, so it is masked in module output.
- `isam_system_security` SNMP views: the device stores well-known numeric OIDs under
  their MIB names (`1.3.6.1.2.1` -> `mib_2`, ...); merged re-sent them every run. The
  15 verified names are compared as equal to their OIDs.

### isam_security_ext_authenticator on the shared action base

- `isam_security_ext_authenticator` now runs on the shared `IsamActionModule` base
  (check mode, one command per transaction, responses and failure propagation).
  **Bug fix:** with `clear_statistics: false` it sent the bare resource path
  `admin security ext-authenticator <port>` (which only navigates the admin hierarchy,
  CLI guide global commands) and reported `changed: true`; it now rejects an entry
  without the `clear-statistics` operation.
- The unreachable ext-authenticator facts/template (and its synthetic
  command-as-facts fixture) are removed; ext-authenticator remains action-only and
  gathers nothing.

### New xDSL resources

- `isam_xdsl_inm`: impulse noise sensors, near-end and far-end lists keyed by
  name, targeted gathering per sensor.
- `isam_xdsl_onts`: the xDSL ONT interface, keyed by `ont_idx`, targeted
  gathering per ONT.
- `isam_xdsl_system`: the xDSL system settings line (`auto-port-reset`).

### xDSL boards, profiles and lines

- Breaking: `isam_xdsl_boards` `vp_boards[].vp_link`/`lt_expect` (only the
  last link survived) became `vp_boards[].vp_links[]` with `link_id` and
  `lt_expect`. New board fields: vplt/vce/vect-class settings, `vect_fallback`
  and `auto_port_reset`. `deleted`/`overridden` reset the board's attributes
  instead of sending `configure xdsl no board`, which the device refuses;
  `deleted` without config now removes all boards instead of silently doing
  nothing.
- `isam_xdsl_profiles` models the service/spectrum/DPBO/vectoring/VCE profile
  attributes and indexed PSD/PBO sub-nodes; detail defaults no longer land in
  `commands`, false flags are idempotent, and `deleted` with config touches
  only the named profiles (it used to delete every profile of the other
  types).
- `isam_xdsl_lines`: xDSL line TCA thresholds modelled; targeted gathering by
  line name.

### Ethernet line rebuild

- `isam_ethernet_line` rebuilt in the collection style: `power down` was read
  as `up`, TCA settings were never rendered, MAU flags rendered with
  underscores, `admin-up` was not read, and removal forms like
  `configure ethernet no line <l> port-type` do not exist. One parser per
  attribute, packed lines split on read and packed on write; `overridden`
  resets unnamed lines, `deleted` resets named settings, an empty device
  returns `[]`, and a port-type line without a `mau` block no longer crashes
  the parser.

### New operational action modules

- Tier-1 operational action modules on `IsamActionModule` (one-shot
  counter/MAC operations, guide-verified syntax, an explicit operation is
  required, identifiers validated): `isam_ethernet_statistics`
  (`admin ethernet statistics <index> clear-stats`),
  `isam_dhcp_relay_port_stats` (`admin dhcp-relay port-stats <vlan-port>
  clear-statistics`) and `isam_bridge_learned_mac` (`admin bridge
  learned-unicast-mac <vlan-port> unicast-mac-address <mac> delete`, with
  MAC-address validation). Check-mode verified on the lab ISAM; the
  operations themselves are not executed without a per-action decision.

### New global settings resources

- New resources for small global settings: `isam_nat`, `isam_error`,
  `isam_cwmp_plt` and `isam_pppox_relay_global`, each targeted by its single
  settings node. Reading and writing `isam_nat` requires the CWMP platform to
  be enabled on the device.

### Targeted gathering consistency (Ethernet and xDSL lines)

- A `gathered` read of an Ethernet line uses the same compact `flat` form as
  the complete read, not `flat detail` (which prints every default and parsed
  into a different configuration). Write states keep the detail form.
- For `gathered` reads, a node the firmware does not know (`invalid token`)
  is skipped, not raised; `read_outcomes` reports the instance `rejected` with
  existence `unknown` (never absent). Write states still surface the error.

### New read-only modules (topology and IHUB)

- `isam_topology_discovery`: enumerates the direct children of one object in
  the semantic topology graph, read-only (check mode reads like a normal run).
  Where the ISAM has no scoped "list children" command, the module reads the
  smallest whole source containing the children, records its breadth in
  `read_scope`, and requires explicit `allow_broad_read` consent for a
  device/family-wide source. A failed or unsupported enumeration is reported
  as such (error class and exception type, never raw exception text) and is
  never an empty child list.
- `isam_ihub_ports`, `isam_ihub_lags`, `isam_ihub_services`: read-only IHUB
  configuration families from the evidenced hierarchical CLI sources
  (`info configure`, `info configure service`), which the flat root source
  omits. The device-wide port and LAG sources require explicit
  `allow_broad_read=true`; services have a verified family source. The
  modules never write: they accept only identity keys in their `config`
  selection, check mode reads like a normal run, and `parsed` no longer
  sets `ansible_facts`.
- `plugins/filter/topology.py`: playbook access to the versioned topology
  catalog and the known-read plan (`docs/resource-topology.md`,
  `docs/ihub-configuration.md`, `docs/targeted-gathering.md`,
  `tools/topology_report.py`).

### Discovery and IHUB parsing fixes

- Topology discovery: a flat configuration source (`info configure ... flat`)
  must end with the device's terminal `#-----` delimiter. A truncated or
  comment/echo-only reply was reported `ok` with a partial or empty child list;
  it now fails instead of confirming children or their absence.
- IHUB configuration: lines are tokenized like the device (`"…"` or a blank-free
  run), not by POSIX shell rules: an unquoted apostrophe (`description Bob's`)
  no longer fails the whole read, and backslashes are kept.

## 0.3.14 — A slice of π, without the breaking crust

Patch release based on 0.3.13. Existing module names, option names, types,
choices and aliases are preserved. New resources, root-config-tree support and
incompatible schema corrections remain on the feature branch for a major release.
See [the release audit](docs/release-0.3.14-audit.md) for the boundary and
[the validation matrix](docs/live-test-matrix.md) for evidence limitations.

### Fixes

- Keep libssh transport options after writes and failed connections so reconnects
  do not fail with `Hostname required`. Reset CLI context before `admin` as well
  as `configure` commands.
- Scope explicit deletion to named sections/instances in equipment, xDSL profiles,
  QoS maps, link aggregation, traps, system, xSTP and VLAN-global settings. Named
  field deletion preserves other attributes in interfaces, xDSL lines, Ethernet
  ONTs, equipment ONTs, EFM OAM and link-aggregation ports.
- ONT creation sends `admin-state` separately. Deletion admin-downs slots and
  interfaces before removing them, removes slots first, and handles an omitted
  config correctly. Keep unset `subslocid` and masked authentication passwords;
  recognize Ansible-redacted secrets as placeholders, not usable credentials.
- Bridge partial VLAN merges preserve unnamed attributes. Replacement removes stale
  VLAN membership after switching PVID instead of sending invalid field resets.
  Default-off detail flags remain off; priority flags render as bare keywords and
  TPIDs retain string types and their supported reset form.
- QoS interface deletion keeps scheduler nodes required by downstream queues and
  skips unset `none`/`not-applicable` settings. Profile `none` equals unset on replay.
  QoS profiles use packed dependent parameters, reject immutable type changes,
  remove profiles without trailing resets, and keep mandatory parameters.
- Ethernet-line parsing/rendering handles MAU power, flags, admin state and TCA
  thresholds consistently. Comparison is idempotent, resets use supported forms,
  and set-only attributes are retained. Empty Ethernet resources return lists.
- EFM OAM compares with current configuration, preserves omitted merged settings
  and understands interval defaults. Gathering never generates write commands.
  xDSL boards reset attributes instead of sending invalid `no board` commands;
  unknown board attributes do not make facts fail. Equipment slot type changes
  fail before sending and unplanning sends only `no planned-type`.
- L2CP session updates use the short update form and reject creation-only changes
  before sending. Remove injected device defaults from L2CP, L2CP sessions, VLANs,
  distribution services, IPv6 anti-spoofing and Ethernet TCA requests so partial
  merges do not reset unnamed settings. Facts omit those injected defaults.
- VLAN deletion resets named settings, removes identity/full-entry targets and
  skips absent VLANs. Preserve mandatory mode on replacement; creating a VLAN
  requires mode. Render DHCPv6 identifiers and use double quotes for spaced names.
  Distribution-service deletion removes the service, including bare instances.
- Deduplicate targeted reads, strip wrapped command echoes and recheck default-only
  ANI/NTP/alarm/QoS/trap instances with detail reads before treating them as absent.
  Fix PON-variant deletion crashes and ignore unrelated configuration lines.
- Preserve device defaults during PON/interface replay, avoiding unnecessary PON
  shutdown/restart commands. Fix xDSL-bonding overridden idempotence, multicast
  fast-change resets, system SNTP/syslog parsing and generic-PON section scope.
- CFM SLM/domain requests no longer affect each other's sections. Domain identity
  is its index; immutable name/level changes fail safely. Unchanged SLM, remote-MEP
  and Y.1731 PM settings no longer generate redundant commands.
- LineTest replay does not resend unchanged parameters or interpret Ansible-injected
  unset fields as resets. Supported omission resets remain explicit, trailing-`no`
  forms parse as unset, and removing a session can remove its parameters with it.
- SIP `replaced` preserves unnamed list instances in every existing SIP list;
  only `overridden` removes them. Software-management replacement already had
  this behavior in 0.3.13 and is now pinned by a regression test.
- Render explicit false flags instead of dropping their `no` commands. The existing
  ext-authenticator action requires an explicit operation, validates identifiers,
  sends one operation per transaction and reports partial failure with
  `failed_command` (not Ansible's reserved `failed` boolean), without retrying.

### Upgrade notes

Corrected deletion/reset behavior intentionally changes generated commands. Review
check-mode output before applying changes. The legacy bool/value schemas of generic
PON, SIP, software management and VLAN flags, and the legacy QoS-map `queue`/`profile`
options, are not migrated by this patch. Their schema corrections require the major
release. Historical feature-branch lab tests are not release-specific validation.

## 0.3.13

- Targeted gathering for every resource with instance lists: with `state: gathered`
  and `config`, a resource module reads only the instances named in `config` (one or
  several, by their identity fields) instead of the whole resource; absent instances
  are not returned, other device errors fail. An instance with nothing configured
  answers like an absent one (only a header) and is not returned either. Echoed
  command text is stripped from single-instance replies. Without `config` nothing
  changes.
  `TARGETED_GATHER` in `plugins/module_utils/network/isam/targeted.py`
  (dependency-free) lists every instance list and its identity, including nested lists
  (`system` `syslog.destinations`) and composite identities (`qos_profiles` by
  `profile_type` and `name`). Resources without instance lists (`dhcp_server`,
  `generic_pon`, `l2cp`, ...) are single settings blocks and read completely;
  `isam_security_ext_authenticator` only runs an action and gathers nothing.
- Writes: `merged`/`replaced`/`deleted` compare against only the named instances for
  the resources made of instance lists (`TARGETED_WRITES`: as before, plus `ntp_onts`,
  `ani_onts`, `isam_dhcp_relay`, `isam_arp_relay`, `efm_oam_interface`). All other
  resources keep reading the whole resource for writes.
- Modules that never read the device in the module path now do for `gathered`:
  `isam_efm_oam_interface` (also `merged`/`deleted`), `isam_l2cp`, `isam_l2cp_session`,
  `isam_l2cp_user_port`, `isam_pppoe_client_interface`, `isam_pppoe_client_ppp_profile`,
  `isam_pppoel2_statistics` (their `gathered` always returned nothing).
- Device errors fail with `fail_json` instead of a traceback in the module path of
  EFM OAM, ARP/DHCP relay, CFM, PON variants, linetest, xDSL profiles, dist-service,
  IPv6 anti-spoofing, L2CP and PPPoE modules.
- Parsing fixes (lines that were silently dropped or misread):
  - `isam_interface_alarms`: the unindented one-line-per-alarm output was nested into
    one line; each alarm is now parsed on its own.
  - `isam_alarm`: `custom_profiles` and `hgutr069_custs` are parsed (`visibleN`/
    `audibleN` enable/disable map to bool).
  - `isam_traps`: a `configure trap` header with indented children is parsed;
    attributes are found by indentation relative to their resource line.
  - `isam_linetest`: attributes indented under `ltsession`/`ltparm` lines.
  - `isam_qos_profiles`: flat `configure qos profiles marker d1p` lines.
  - `isam_dist_service`: flat lines with several attributes.
  - `isam_ipv6_antispoofing_slot`: a single-slot block.
- Bug fixes (writes; check the command differences before upgrading playbooks):
  - `isam_alarm`: merged/replaced/overridden/deleted/rendered crashed for every list
    section; rewritten per section with the removal forms of the CLI help. Entries,
    filters and suppressions cannot be removed on the device: their resettable
    attributes are reset (`no severity`, `no status no threshold no window`), the rest
    is left with a warning. Custom profiles and hgutr069 entries are removed
    (`configure alarm no custom-profile|hgutr069-cust <id>`). Log/delta-log send only
    known or changed values.
  - `isam_alarm` parsing: the device's one-line entry form (`entry door severity
    critical service-affecting reporting logging`) was dropped; `no severity` means
    the default (unset), not `indeterminate`; filter/suppression `status` is
    `used`/`not-used` (string, was int); `no threshold`/`no window` read as the CLI
    defaults; suppressions without their temporal filter line keep their identity.
    `entries[].index` and `filters[].alarmid` no longer restrict `choices` (open sets
    that change per release; the device validates); entry `severity` gains `ignore`.
  - `isam_vlan_global` `priority_regen` used a form the device does not know
    (`priority-regen dot1p N regen-dot1p M`). It now models the device form
    `priority-regen <id> profile-name <name> pbit0..pbit7` (identity `id`; argspec
    `dot1p`/`regen_dot1p` replaced by `id`, `profile_name`, `pbit0`-`pbit7`); removal
    `configure vlan no priority-regen <id>`.
  - `isam_l2cp`, `isam_l2cp_session`, `isam_l2cp_user_port`,
    `isam_pppoe_client_interface`, `isam_pppoe_client_ppp_profile`,
    `isam_pppoel2_statistics` never read the device for writes (deleted/overridden did
    nothing, merged always resent). All states read the device now; invalid removal
    forms fixed (`no ppp-profile`, `no interface <port> client-id <id>`,
    `no user-port <port> partition-id <id>`); replaced/overridden change in place
    instead of delete and recreate. PPPoE client interfaces are keyed by port and
    client id. The PPPoE password is never compared (the device hides it).
  - `isam_ipv6_antispoofing_slot`: `bit_len` 64-128 is enforced (argspec `min`/`max`
    are not supported by AnsibleModule).
- Bug fixes (parsing): `isam_xstp` (all options of a line, option-less ports,
  validation), `isam_interface_alarms` (`default_severity` was never parsed), PON
  variants (module path and `isam_facts` share one typed parser),
  `isam_interface_cages` (tuple replies), `isam_cfm` (short y1731pm lines raised).
  `isam_xdsl_profiles` gathers through the normal facts path.
- Documentation: `state` describes targeted gathering with an example in every
  targetable module; full option docs, examples and return values for the modules that
  only had stubs (EFM OAM, ARP/DHCP relay, CFM, PON variants, L2CP, PPPoE, linetest,
  dist-service, IPv6 anti-spoofing).
- Tests: a shared harness (`targeted_harness.py`, cases in `targeted_cases_*.py`)
  checks every instance list: only the named instances, several at once, absence,
  device errors, whole resource without config; a coverage test fails when an
  instance list has no case. Test classes now stop their patchers (25 files stopped
  the mock instead, leaking patches into later tests).

## 0.3.12

- QoS interface facts: parse the flat configuration directly instead of one
  template regex/Jinja pass per field and line. Same facts (verified field by field
  against the template on the full ISAM-LAB-01 capture and the fixtures); a full
  family read on a 452-ONT MSAN no longer spends many minutes in the parser
  (lab capture: 48 s -> 0.04 s for 9,982 lines).

## 0.3.11

- Accept full gathered ONT entries as deletion input. Fix interface-port negation,
  QoS nested deletion (never reapply requested queue values), bare NTP ONT creation
  and object deletion, and equipment ONT slot-before-interface removal ordering.
- Create a complete bridge port in one call: bootstrap the requested PVID VLAN,
  assign the PVID, then create service VLANs. Full-entry deletion removes the bridge
  port; partial deletion preserves other ports/VLANs and handles both named port
  attributes and VLANs. Keep structural VLAN/PVID removals out of CLI compaction.
- Accept underscore bridge fact keys as input aliases, correct committed-MAC and
  VLAN max-unicast-MAC spelling mismatches, and normalize keys before merging.
- Never invent `no auto-detect` or downstream queue reset syntax: these fields have
  no standalone removal form in the Nokia reference. Warn and retain them until the
  parent object is removed.
- QoS `oper-weight`, `oper-rate` and queue `oper-weight` are derived by the device
  (live: "instance can not be modified"; `oper-rate` follows the scheduler-node
  profile). They are still parsed, but never rendered (`read_only` parser flag).
- Parse scoped QoS replies that carry non-configuration lines (they produced no
  entries, so deletion rendered nothing on a live device).
- Bridge full-entry deletion is decided by the VLANs: a request naming every VLAN of
  the port removes the port, even when a `detail` read reports extra defaults.
- Do not copy masked equipment ONT passwords or NTP keys. Quote interface customer
  labels when needed, and parse compact multi-attribute NTP ONT replies.
- Safety net for every resource: a parser without a removal form now fails the
  module with a clear message instead of rendering netcommon's `no configure ...`,
  which the ISAM never accepts. `xdsl_lines` `admin-up` gets its documented
  `no admin-up` form (it rendered `no configure xdsl line X admin-up` before).
- Add offline full-entry gather/merge/delete, command round-trip, sibling isolation,
  absent-target and check-mode regressions, plus a synthetic compact NTP fixture.

## 0.3.10

- Fix `isam_equipment` parsing of compact multi-property equipment lines, including
  scoped linecard `flat detail` output. Preserve the existing native resource
  schema, negated `unlock` values, and rendering behavior.
- Accept scoped hierarchical dumps headed by `configure equipment` or a complete
  equipment object path. Both `state: parsed` and `isam_facts` use the corrected
  input normalization. Add sanitized live fixtures and parser, module,
  idempotency and round-trip regressions.

## 0.3.9

- Add lightweight, strict monitoring table filters for unprovisioned ONTs and
  xDSL operational line data. Preserve blank
  fixed-width cells and verify row counts before callers replace metrics.
- Share the status-table parser through a dependency-light utility while retaining
  existing facts import paths. Monitoring filter imports no longer need the ISAM
  resource-module initialization path.
- Document bounded-batch monitoring, explicit connection cleanup and local-only
  publication validation in `docs/monitoring-memory.md`.

## 0.3.8

- Canonicalize the second bridge VLAN alias documented by the device. The
  `vlan-scope` value `network` is described in the device help as an "obsolete
  alternative replaced by l2fwder", so it is normalized to `l2fwder` for module
  input, parsed configuration and rendered commands. `local` is passed through
  unchanged and no caller has to migrate.
  - Rendered commands only ever contain `vlan-scope l2fwder`.
  - A device already configured with `vlan-scope network` compares as
    unchanged instead of triggering a rewrite.

## 0.3.7

- Fix creation of bare bridge VLANs. A requested VLAN without attributes, such
  as a PVID VLAN, must still emit its `configure bridge port <port> vlan-id
  <id>` bootstrap command. The 0.3.6 emptiness check ran after normalization,
  which always stamps addressing keys, so the command was silently dropped.

## 0.3.6

- Consolidate bridge VLAN mapping onto the single canonical `l2fwder_vlan`
  attribute. `network_vlan` is accepted as the obsolete CLI alias and is
  normalized at one entry point, so alias input, legacy device output,
  validation, comparison and rendering all share the same field.
  - Rendered commands always use `l2fwder-vlan`; the module never emits the
    obsolete `network-vlan` form.
  - Supplying both names with different values now fails instead of writing
    two conflicting mappings.
  - The VLAN/PVID ordering guard applies to alias input as well, so
    `network_vlan` cannot bypass the bootstrap requirement.
  - Gathered and parsed `l2fwder_vlan` values are strings, matching the
    resource argspec.
  - Bridge VLAN removal against a device configured with `network-vlan` is
    rendered as `no l2fwder-vlan`, which clears the same setting.

## 0.3.5

- Preserve `network_vlan` as the backwards-compatible alias for
  `l2fwder_vlan`. The CLI guide marks `network-vlan` obsolete-and-replaced,
  and specifies that obsolete-and-replaced parameters remain executable even
  though `info` reports the replacement. Do not reject an alias-only request.

## 0.3.4

- Added the `ont_serials` `isam_facts` operational subset, which reads
  `show equipment ont interface` and returns an MSAN-wide `ont-idx` to `sernum`
  index under `ansible_net_ont_serials`. This is substantially cheaper than
  expanding the whole `info configure equipment ont flat` tree and is
  sufficient for ONT-serial reuse detection and per-PON population counting.
  A device that rejects the command omits the key rather than reporting an
  empty index, so callers can distinguish "unsupported" from "no ONTs".

## 0.3.3

- Allow bridge network VLANs without an l2fwder VLAN.
- Fixed `isam_bridges` rendering `tag`/`l2fwder-vlan`/`vlan-scope`/`qos` as
  separate commands. Live devices require these to be issued together on a
  single `configure bridge port <id> vlan-id <id> ...` command; issuing
  `vlan-scope`/`qos` as separate trailing commands after `tag`+`l2fwder-vlan`
  is rejected with `VLAN MGT error 149: Such configuration mode of VLAN
  port is not permitted`. Confirmed and fixed against a live device.

## 0.3.2

- Treat missing lower interfaces as absent during scoped resource reads.

## 0.3.1

- Fixed scoped QoS interface fact parsing when compact device output includes trailing separator or echo lines.

## 0.3.0

- Made operational facts use explicit `gather_subset` values and `ansible_net_*` output names.
- Restricted `cli_config` to supported text configuration.
- Made external-authenticator an explicit action-only module.
- Corrected LineTest deletion and optional-field `no` handling.
- Corrected DHCPv6 statistics probing and optional facts error handling.
- Added migration and read-only live-validation documentation.
