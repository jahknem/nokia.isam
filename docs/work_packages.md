# Remaining Work Packages

Last reviewed: 2026-08-10

The complete per-RM plan is in [`resource_module_work_packages.md`](resource_module_work_packages.md).
This page records cross-cutting status; the linked plan is authoritative for
individual module gaps, evidence, dependencies, and acceptance criteria.

## Completed

- Read-only gathered validation passed for every resource module on `ISAM-LAB-01`; see `docs/live-validation-2026-08-10.md`.
- Operational facts use explicit `gather_subset` and `ansible_net_*` output names.
- DHCP relay parsing no longer probes IPv6 counters unless IPv6 counters are configured.
- External-authenticator is an explicit action-only module.
- `cli_config` is limited to text configuration because ISAM does not expose replace or rollback operations.
- LineTest uses the documented session destroy command and supports documented optional-field `no` forms.
- The 0.3.0 migration notes document the breaking facts and module API changes.
- Parser fixture bundles now carry device and software-version descriptors.
- All 52 resource modules now have canonical-state contract coverage for parsed,
  rendered, merged, replaced, overridden, and deleted check-mode execution.
- Read-only `info ... detail` evidence from `ISAM-LAB-01` expanded the live
  vocabulary inventory; notably, ANI ONT exposes `tca-thresh`,
  `lower-optical-th`, `upper-optical-th`, and `rssi-profile`.
- Optional PON gathering now treats device-reported unsupported-command errors
  as an absent feature and returns an empty resource. The Nokia references
  confirm the valid installed-feature paths are `configure epon interface`,
  `configure channel-group`, and `configure channel-pair interface`.
- SSH session-limit behavior was analyzed with synchronized raw SSH,
  Paramiko, and Ansible probes. The opt-in ISAM connection wrapper now retries
  only connection establishment after a fresh transport reset; command replay
  and authentication retry remain disabled by default.
- Voice SIP detail-flat vocabulary now covers all words emitted by the current
  target for VSP and redundancy entries, including the corrected
  `dmpm-intdgt-expid` spelling. Positive value-bearing forms still require
  separate grammar validation before being exposed as typed values.
- Voice SIP replacement now removes unrequested list siblings with valid device
  `no` commands; override/delete and full section-specific state assertions
  remain in the linked per-RM package.
- PON interface packed detail-flat lines are split into documented command
  segments instead of allowing `label` to consume the remaining fields. Base
  and documented PM/TCA interface subtrees are covered by parser and renderer
  tests, with technology-aware reset normalization.
- Equipment ONT interface support now includes documented bridge-map, enable,
  optics, VoIP, and IP-host allowance fields.
- System support now includes quoted welcome banners, maximum LT link speed,
  loop-ID syntax, and relay-ID syntax.
- QoS queue profiles now preserve the documented `unit packet|byte` field.

## Remaining

### RM-specific hardening

See `docs/resource_module_work_packages.md`. The highest-priority packages are
Voice SIP, PON interfaces, equipment ONTs, system, ANI ONTs, generic PON, and
software management.

### Parser consistency sweep

Inventory remaining manual parsers and normalize list/string responses, empty
output, hierarchical output, and noise handling. Add regression fixtures before
changing shared helpers.

### State coverage

The generic state contract now covers all 52 resource modules in offline and
check mode. Continue adding resource-specific assertions for command ordering,
negation semantics, and multi-instance reconciliation where the generic
contract does not capture device grammar details. Live validation remains
check-mode only.

### Lint and type quality

The development tools are now part of the documented gate. Generated Ansible
module imports and legacy style patterns are covered by the explicit flake8
policy in Makefile/tox. Mypy runs with the current collection's legacy dynamic
data model exclusions; stricter annotations remain future cleanup.

### Release verification

The local unit, compile, lint, typecheck, documentation, and artifact gates
pass. The complete tox matrix still requires a clean environment with the
`ansible.netcommon` Galaxy collection installed.

### Family boundaries follow the CLI tree (planned, breaking: 2.0.0)

Found 2026-11-29 while speeding up `isam_equipment` (#39). Nothing here changes
behaviour; it changes names and ownership so a family maps to the CLI nodes a user sees
under `configure <node> <Tab>`.

- **`isam_equipment` claims a parent node it does not own.** `configure equipment` has
  16 children: `isam_equipment` models 11 of them (12 once #40 adds `fan-tray`): shelf, slot,
  applique, protection-group, protection-element, rack, diagnostics sfp,
  external-link-assign, external-link-host, envbox, isam; `ont` is
  `isam_equipment_onts`, `replan` is `isam_equipment_replan`; `rssiprof` and `sfpe1t1`
  are modelled by none. Plan: rename to a name for what it holds (proposal
  `isam_equipment_hardware`) so every family under `configure equipment` is a sibling
  named by the node it owns; keep `isam_equipment` one minor cycle as a deprecated
  alias with a warning; model `rssiprof`/`sfpe1t1` where they fit. Consumers to migrate
  (the caller): argspec schema, `canonical_view.py` (planned card types), config view, object
  details, read activity, stored observations (read under both names or migrate).
- **One CLI node, two families:** `configure system security ssh` -- `isam_system`
  models `ssh enable`/`telnet enable`, `isam_system_security` models `ssh
  server-profile`/`access`/`sftp-user`. No SSH line is modelled twice, but the node has
  two owners. Plan: move `security ssh/telnet enable` into `isam_system_security` with
  the same deprecation path.
- **One line, two families:** `configure system security welcome-banner` is modelled by
  both `isam_system` (`rm_templates/system.py`) and `isam_system_security`. A change set
  naming both families could write it twice or contradict itself. Plan: one owner
  (`isam_system_security`, where the rest of `system security` lives), the other keeps a
  deprecated read-only alias for one cycle.
- **Rule for new families:** a family is named by the node(s) it owns; a parent node is
  not a family name when its children are families of their own. Settings that sit
  directly on a parent (`configure qos <attr>`) belong to a `<parent>_global` family
  (`isam_qos_global`, `isam_pon_global`, `isam_vlan_global`).

### Whole reads that include other families (audit 2026-11-29)

ISAM `info` has no depth limit: `info configure <parent> flat` returns every child
node, also those owned by other families. A family that owns only child nodes can read
them one by one (`isam_equipment` since #39: ISAM-HOST-01 72.5 s to 8.7 s; `isam_qos_global`
for every section but `general`; `isam_xdsl_profiles`). A family with settings directly
on the parent cannot; it pays for its siblings (read-only, device time):

| Family (own settings) | Whole read | Other families in it | ISAM-HOST-01 | ISAM-HOST-01 |
|---|---|---|---|---|
| `isam_system` (`id`, `max-lt-link-speed`, ...) | `info configure system flat` | `system security` | 13.7 s (security 13.4 s) | 1.8 s |
| `isam_pon_global` (`pwrbrst-mode`, `range-mode`) | `info configure pon flat` | `pon interface` | 6.5 s (interfaces 6.6 s) | 0.8 s |
| `isam_vlan_global` | `info configure vlan flat` | `vlan id` | 0.3 s | 0.4 s |
| `isam_l2cp` (`partition-type`) | `info configure l2cp flat` | `l2cp session`, `user-port` | 0.1 s | 0.1 s |
| `isam_qos_global` (`general`) | `info configure qos flat` | interface, profiles, tca, maps | only with `general` | |

Planned: **serve child families from a parent read in the same run.** When one
`isam_read`/refresh reads a parent family and one of its child families, the child is
parsed from the parent's reply instead of a second device read (e.g. `pon_global` +
`pon_interfaces`, `system` + `system_security`). Requires the child's completeness
rule (terminator per reply) to hold for the shared reply.

### One registry of family reads for facts and topology discovery (implemented)

Today the same device reads are written down several times: in each facts class
(`get_config`), in `topology/family_reads.FAMILY_READS` and in `topology/discovery`
source descriptors (`targeted.TARGETED_GATHER` only maps sections to identity fields,
not commands). An improvement to one (such as the node
reads of `isam_equipment`) does not reach the others: discovery still reads
`info configure equipment flat` for racks, shelves, cards and appliques (72.5 s on
ISAM-HOST-01), though cards need only the `slot` node (0.55 s).

Implemented in `facts/node_reads.py` (NODE_READS, WHOLE_READS, `read_nodes`): discovery
now reads the equipment nodes (ISAM-HOST-01 rack/shelf/applique discovery 79.8 s to 9.4 s,
identical results) and the `ethernet_onts`, `equipment_onts`, `ont_serials` and
`interface_status` reads of the facts. Plan, as built:

1. Each facts class exports its reads as data: its node commands (node -> command) and
   its whole reader (callable). A small shared helper reads a set of nodes with the
   collection's unsupported-node and fallback rules (generalising
   `isam_equipment.read_equipment_nodes` and `isam_qos_global._get_full_config`).
2. Discovery source descriptors name `(family, node)` instead of a command string:
   `card` -> `("isam_equipment", "slot")`, `shelf` -> `shelf`, `applique` ->
   `applique`, `uni` -> `("ethernet_onts", whole)`. A source may name several nodes:
   `rack` needs `rack` **and** `shelf`, because discovery also derives racks without a
   configuration line of their own from the shelf identities (`discovery.py`,
   implicit racks); each reply keeps its own completeness check. port-table sources name
   the operational subset (`interface_status`). `source_reads` resolves the command
   through the registry, keeps its own completeness and absence proof (terminator,
   unsupported, absent) per reply, and still caches one reply per command per run.
3. A test fails when a discovery source or `FAMILY_READS` entry carries a raw
   `info configure` string for a family that has a registry entry, so reads cannot drift
   apart again (`test_node_reads.py`; also any registry command spelled out as a literal).

The documented `acu:<rack>/<shelf>` slot (CLI Table 5.4-1, present on FX-8 shelves) is
now decoded as a shelf-owned card; the alarm control unit's two-part address is not run
through the LT card's slot-dropping parent rule. This also lets card discovery read the
whole slot node on those MSANs instead of failing on the ACU line.

### Probed enumeration for card ports and UNIs (accepted, not implemented)

Card → ports (`show interface port`, 68 s on ISAM-HOST-01) and ONT slot → UNI
(`info configure ethernet ont flat`, 26 s) read a whole source for one parent. Design:
take the expected children from the card-type rules and the slot line, confirm each with
a single-instance read, and fall back to the whole source where no rule applies. See
[probed-enumeration.md](probed-enumeration.md). Decided: the rule bounds the children,
default `source` (probing opt-in), budget 64 per round.

## Explicit Limitations

- `nokia.isam.cli_config` supports `config` only.
- `isam_security_ext_authenticator` is action-only and must be given `config`.
- LineTest parameter deletion has no documented device command; delete the
  containing session instead.
- No live mutating commands are authorized by the collection's validation
  workflow.
