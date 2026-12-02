# isam_change: one module call for a whole change (design)

Status: first version implemented on `feature/isam-change` (base `origin/main` 1b079108,
1.3.1): `plugins/modules/isam_change.py`, `plugins/module_utils/network/isam/change.py`,
tests in `tests/unit/modules/network/isam/test_isam_change.py`. Not live-tested yet.

In one sentence: like a resource module, with `state` (merged, replaced, deleted, rendered)
and `config`, only that `config` holds several families, each exactly as its module's
`config`; nokia.isam hands each module its part with that state, in the order the device
needs, and reports the commands per step.

## Problem

A caller that changes several resource families on one MSAN (the caller: moving or copying
an ONT) calls one family module per write step, in the order of
`topology/write_order.write_steps`. Its docstring says so: *"One module call cannot
reorder another, so callers need this order."*

Every step is a separate Ansible task, a separate module process and a separate device
read of the step's instances. The same family is read again for each of its steps:
in a move, `interfaces` has four create steps and three delete steps.

Measured on ISAM-LAB-01 (the caller on a test instance, one ONT moved 1/1/5/1/9 → 1/1/5/2/9):

| Job | Total | Steps | Per step |
|---|---|---|---|
| Check (AWX job, 2026-12-02) | 61 s playbook | 26 (14 create, 12 delete), 52 s | ≈ 2 s: module ≈ 1.3 s, the caller helper tasks ≈ 0.7 s |
| Same check right after a project update (AWX job) | 117 s | 26 | ≈ 4 s |
| Apply, create part (AWX job, 2026-12-01) | 123 s | 14 re-checked, then 14 written | ≈ 4 s |
| Apply, delete part (AWX job) | 113 s | 12 re-checked, then 12 written | ≈ 4 s |

For comparison: one `isam_read` call with the 12 targeted reads of the same ONTs took 7.5 s
(≈ 0.6 s per read). The difference between 2 s and 4 s per step on different days is not
explained yet (see *Open questions*).

Some device knowledge also lives with the caller today, because no module sees the whole
change:

* the caller splits `admin_state` out of `ethernet_onts` creations into a step of its own
  (`ADMIN_STATE_ALONE`: the ISAM refuses admin-state together with other parameters;
  `isam_equipment_onts` already sends it alone itself since 1.3.0).
* the caller calls `write_steps` and loops over the steps.

## Goal

One module, `nokia.isam.isam_change`, that behaves like the resource modules for several
families at once: the caller gives the behaviour (`state`) and the relevant content
(`config`, per family exactly the family module's `config`). Each family's part is handled
by that family's module code with that state, as if the module had been called with it.
What the module adds: the order across families, one read of the current state, one result.

Not a goal:

* Transactions or rollback (the ISAM has neither; unchanged).
* Order across MSANs. "Create on every MSAN before removing a cut source on any MSAN"
  stays with the caller (one call per MSAN and state, see *Calls of a the caller change*).
* New device semantics. The module composes what exists: `write_steps`, the targeted
  reads of `read.py`, the family config classes with their own execution paths
  (`equipment_onts.run_commands`, `bridges.execute_module`), write verification.

## Prior art

Checked 2026-12-02 (sources below):

* **Resource-module collections** (cisco.ios, cisco.nxos, arista.eos, junipernetworks.junos,
  ...): one module per resource; none takes several resources. Ordering across resources
  (VLANs before L2 interfaces) is the playbook author's job.
* **`ansible.netcommon.network_resource`**: a generic front for the platform resource
  modules, still one resource per call (`name`, `config`, `state`).
* **`network.base`** (Red Hat validated content), role `deploy`: one host_vars file per
  resource, a loop with `network_resource` over the files as `find` returns them, state
  `merged` by default. That is the caller's step loop without any dependency order.
* **`nokia.srlinux.config`**: one call with `update`, `replace` and `delete` lists of
  paths and values; check mode is the device's `diff`, a write is one transaction in the
  candidate datastore (`confirm_timeout`). The order inside a call is fixed (deletes,
  replaces, updates); dependencies are the device's business at commit. The ISAM has no
  candidate configuration, so this model does not carry over.
* **`cisco.nso.nso_config`**: one `data` tree for any amount of configuration; deletions
  are marked per list entry (`__state: absent`). NSO diffs against its own copy of the
  device configuration; for CLI devices the NED orders the commands by YANG schema order
  and dependency annotations (`tailf:cli-diff-dependency`), removals reversed. This is the
  closest match: `write_steps` plays the part of the NED ordering.

`isam_change` keeps the resource-module contract (state per call, content per family)
and adds what NSO's NEDs do for CLI devices: the order across resources.

Sources: docs.ansible.com (`ansible.netcommon.network_resource`, `cisco.nso.nso_config`),
github.com/redhat-cop/network.base (`roles/deploy/tasks`),
github.com/nokia/srlinux-ansible-collection (`plugins/modules/config.py`),
nso-docs.cisco.com (CLI NED development, `tailf:cli-diff-dependency`).

## Interface

The same contract as the resource modules: `state` says what to do, `config` names only
the content that matters. The only difference: `config` holds several families.

```yaml
# Create the target: every family at once, in the device's create order.
- nokia.isam.isam_change:
    state: merged
    config:
      equipment_onts: {interfaces: [...], slots: [...]}
      interfaces: [...]
      ethernet_onts: [...]
      bridges: {port: [...]}
      qos_interfaces: [...]
      ani_onts: [...]
      ntp_onts: [...]

# Remove the source: an identity alone removes the whole instance, exactly as with the
# family modules; named fields would reset only themselves.
- nokia.isam.isam_change:
    state: deleted
    config:
      equipment_onts: {interfaces: [{ont_idx: 1/1/5/1/9}]}
      interfaces: [{name: "ont:1/1/5/1/9"}, ...]
      ...
```

* Per family, the semantics are exactly the family module's for that state and that part of
  `config`. Every part is validated with the family's argspec before anything is read.
* Order: `merged`, `replaced` and `rendered` in `write_steps(create)` order, `deleted` in
  `write_steps(delete)` order. A family with parts on several levels is called once per
  level (`interfaces`: ONT, UNI, VLAN port); that is what `write_steps` already computes.
* `running_config` (offline, no device): as with the family modules, here per family
  (`{family: current config}`), for `merged` and `deleted`. `rendered` needs no device
  either. Both together cover today's offline preview.
* Not offered: `overridden` (it removes and creates in one family at once; across families
  that needs both orders in one call; callers use the family modules), `gathered` and
  `parsed` (`isam_read` reads several families already).
* `admin_state` alone: fixed in `isam_ethernet_onts` itself, like `isam_equipment_onts`;
  `isam_change` has no special case for any family.
* `running_config` (offline): per family its current configuration as `gathered` returns
  it; every family the operations name must be given (`[]`/`{}` for none). The same
  computation as check mode, against this state instead of a read; no device access,
  nothing sent. This replaces `rendered` for a caller that knows the target's state.
* Several operations in one call: `operations: [{state, config}, ...]`, run in the order
  given, with one read and one result (for example the removal of named fields, then the
  new values; or, on one MSAN, the target and then the source). Each entry is exactly a
  resource-module call; the order between entries is the caller's, the order inside an
  entry nokia.isam's. `state` with `config` is the same as one operation.

Result:

```yaml
changed: true
steps:                       # one entry per write step, in execution order
  - resource: interfaces
    kinds: [ont]             # from write_steps
    commands: [...]          # check mode: would be sent; otherwise: sent
    status: ok               # ok | failed | not_run
    accepted: [...]          # on failure: the partial-execution schema of run_commands
    failed_command: ...
    pending: [...]
    verification: {verified: true, remaining_commands: []}   # writes only
    warnings: [...]
reads:                       # what was read, without data
  - {resource: interfaces, section: config, ids: [...], collected_at: ...}
```

The step list has the same structure as today's step loop (same decomposition, same
order). A caller that fingerprints each step's commands (the caller's approval) keeps working.
The configuration is customer data; callers keep `no_log` on the task, as today.

## Check mode: read once

1. Validate, then compute the steps (`write_steps` for the call's state).
2. Read set: per `(resource, section)` the union of the instance identities of every
   step; a family outside `TARGETED_WRITES` (e.g. `qos_profiles`) whole. One targeted
   gather per `(resource, section)` with the machinery of `read.py`, kept unredacted
   inside the module.
3. Per step: the family's config class with a proxy module (as `read._ReadModule`):
   params `{config: <step config>, state}`, check mode on, and as `have` exactly the
   read instances the step names. The existing offline path can carry this
   (`running_config` as canonical JSON), the same path the caller render already uses for
   deletions; or a small injected-`have` hook in `IsamResourceModule.gather_current`.

Why the commands stay the same: in check mode nothing is written, so today every step
reads the same device state again. The module reads it once. Equivalence is the first
thing to prove (*Validation* 1 and 3), not an assumption to rely on.

Expected: about one `isam_read` with roughly 12 reads (7.5 s measured) plus generating
commands (well under 1 s), instead of 26 module calls (52 s).

## Apply: the next step sees the device after the previous one

What a write job sent differs from what its check showed. In every one of the 9 the caller
writes on ISAM-LAB-01 (a test instance, jobs 234–278), between 1 and 8 steps differ
(job 261/check 260 and job 265/check 264 shown; the others are the same pattern):

| Step | Check showed (state before) | Write sent (state after the earlier steps) |
|---|---|---|
| create ani_onts | `configure ani ont tca-thresh 1/1/5/2/9` | nothing |
| create interfaces (ont) | `configure interface port ont:1/1/5/2/9 admin-up link-updown-trap` | nothing |
| create ntp_onts | `configure ntp ont 1/1/5/2/9` | nothing |
| create ethernet_onts | `… cust-info "CUST-1" auto-detect auto` | `… cust-info "CUST-1"` |
| create interfaces (uni) | `… admin-up user CUST-1` | `… user CUST-1` |
| create qos_interfaces | 8 lines | 3 lines |
| delete ethernet_onts | `… no cust-info no admin-state` | `… no cust-info` |

Evidently, creating the ONT makes the device create the ANI TCA entry, the NTP ONT, the ONT
interface (admin-up), UNI defaults and QoS queues itself. A later step then has less to
send. In the delete phase, an earlier removal already reset `admin-state`.

The write sent less than approved, never more: all 176 lines the 9 writes sent are
contained in the approved commands of their check (per CLI node, attribute by attribute;
a sent line can be shorter than the approved one because the module packs the attributes
of one node into one line). Nothing outside the approval was sent.

That is observed, not enforced. Today the guarantee is: the re-check right before writing
must give exactly the approved commands (the device is where the operator saw it), and
every step then works towards the same approved target. For a creation that can only
shrink the commands; for a removal, a step could in principle find something new (created
by the device or an earlier step) and remove it although nobody approved that.

Consequences:

* Sending the commands of the check unchanged would send creations for objects the
  device has just created itself. Whether the ISAM accepts them all is untested, so the
  module does not do it.
* A write behaves like the family modules: every step runs through its family's own write
  path (read the step's instances, send what is needed to reach the requested state, read
  back, verify), against the device as it is after the previous steps. On a failure: that
  step `failed` with the partial-execution fields, every later step `not_run`, `changed`
  true if anything was sent.
* No approval guard in the module (decided 2026-12-02). Forcing a write to send only the
  approved lines would make the request a list of commands; then `cli_config` with those
  lines would do, and the resource modules would not be needed on AWX. The request is the
  wanted state; the safety is that the caller computes its preview with the same module in
  the same collection version (offline, `running_config`) as the check on the device.

First version: per write step the same reads as a family module call (before and after),
without a module process and without the caller's helper tasks. Later, once measured: one
verification read for the whole call instead of the after-read per step (a step whose
instances a later step changes again then needs its own after-read, so a later step
cannot make it look wrong).

## Requirements: what a step requires on the device

The device refuses a creation whose requirements it misses (live ISAM-LAB-01
2026-12-02, AWX jobs: an ONT slot without its ONT, a QoS interface of a
missing ONT, a bridge port VLAN whose forwarding VLAN the vlans family lacks, a VLAN
attached before the UNI's qos entry carries an upstream-queue bandwidth profile, a
reference to a QoS profile that does not exist — probe P7, live for the QoS interface
entry; the profile-chain case (a scheduler-node profile naming an absent shaper) is
taken by analogy with P7 and the reference syntax, not probed live). `isam_change`
checks those requirements
itself before anything is computed, in check mode, offline and before a write, so one
check shows everything that is missing at once — the list a caller can offer to add to
the plan.

The rules are data: the relations `requires` entries with a `need` (format: relations
README). `_requirements_preflight` derives, per creating step and instance, the concrete
required object — the parent of a kind (topology identity rules), a value of the entry
(`from`/`value`/`else`, in the shared `topology/needs.py` which the refresh's
reference closure applies too), the profiles an entry names (`profile_references`) — and asks
the device for it, once per family and section, by exact identity (`read.read_one`; the
read is recorded in `reads` with its reason). Satisfaction rules, all of them tested
against the device's own behaviour:

* step order decides what the call itself provides: an object a step up to the needing
  one (or that step itself — a family orders its parts inside a step) counts as present;
  `write_steps` puts the creating step first, so `state`+`config` calls need no thinking
  about order. With `operations` the caller's order is the device order: what an earlier
  step removed, and what only a later step brings while the device lacks it, is missing
  for the needing step (the device would refuse the command — pinned through the family
  module for the create case, by the check for both), so the check refuses instead of
  sending;
* an entry the device already has is not re-checked (the device took its attachments when
  they were made; re-attaching is what the rule is about, so only attachments the call
  introduces anew can be missing) — this keeps an idempotent check and a move silent;
* a requirement with a `gate` (the UNI's bandwidth entry) is checked only where the gate
  ancestor (the ONT) is confirmed on the device; a chain the call creates itself does not
  open it: a fresh provisioning writes the qos entry before the bridge port in step order
  and the device judges the attachment (a pinned test shows its error surfacing);
* nowhere confirmed absent is never reported: an unverified or failed identity stays
  unknown and the call proceeds. Only confirmations are refused, never guesses.

The failed result: `missing` lists every missing object once, however many steps and
instances need it (`{"resource", "section", "id"}` — the authoritative existence read —
plus `needed_by` with step index, resource and instance, and `reason` with the rule and
its evidence); the msg names each object once with how many need it; the needing steps
are `failed` with their own `missing`, in check mode and offline every other step is
computed as usual, and a write sends nothing at all and lists the same (`missing` equals
the check's). Offline the given state is the device: a family the state does not give
says nothing (its requirements are not checked), and a step whose own parent object lives
in such a family is refused by name rather than pretended. Nothing goes unchecked in
silence: the result's `warnings` name, once per target section, what could not be
checked — offline a family `running_config` does not give, on the device a requirement
read that failed — with how many instances or objects it leaves unjudged.

## Calls of a the caller change

The caller decides the behaviour per call, as with the family modules:

* Move or cut: `merged` with the target configuration on every MSAN; then, only when every
  MSAN's call succeeded, `deleted` with the source identities. "Create everywhere before
  removing anywhere" stays with the caller.
* Edit with removed fields: `deleted` naming the fields (resets only those), then `merged`
  with the new values.
* Check: the same calls in check mode. The steps of these calls, in this order, are
  today's step list, so an approval maps onto the write step by step.

## Changes in the caller (after a release)

* `ansible/noc_change_check.yaml`: per MSAN and call one `isam_change` task instead of the
  step loops; the per-step helper tasks go away; the summary comes from `result.steps`.
* `ansible/filter_plugins/noc_change.py`: `_write_order`, `_split_admin_state` and
  `ADMIN_STATE_ALONE` go away. The change set's sections map onto calls: `create` →
  `merged`, `remove` and `delete` → `deleted` (already identities or named fields, the
  content contract of the family modules). Fingerprints and display stay.
* Local preview (`backend/local_render.py`): `isam_change` with `running_config` (the stored
  reads; `[]`/`{}` for the target's families) instead of `rendered` per step, from the same
  pinned collection as AWX.
* `collections/requirements.yml`: raise the pin to the release; regenerate the argspec
  export. AWX installs the pin on every project update; no new execution environment.

## Validation

1. **Unit, nokia.isam** (done, `test_isam_change.py`, `test_isam_change_families.py`): for a move of a synthetic ONT, the
   per-step family module calls (fake device) and `isam_change` in check mode give the
   same commands per step, with every instance read once; offline against the same state
   gives the same commands without any device access (also through the action plugin).
   Now pinned for every supported family and every state (`merged`, `replaced`,
   `deleted`): check mode equals the per-step family module calls step by step, offline
   equals check mode with a neighbour instance in the given state (one case per family
   and state, `test_isam_change_families.py`); a write (created profile, removed ONT
   with the `equipment_onts` shutdown verification, replaced field) sends the same
   commands per step and leaves the same device as the family module calls. Plus (as
   before): a write against a device that creates an entry itself (that step sends
   nothing, a second check finds nothing to do), a failed step (later steps not run),
   masked `no_log` values (request and given state), the refusals. Two family
   behaviours stand out: `isam_arp_relay` and `isam_dhcp_relay` have no offline action
   states (plain netcommon `ResourceModule`, `running_config` only for `parsed`), so a
   call naming one with `running_config` is refused before anything is computed; an
   identity-only `deleted` on `pon_interfaces`
   computes nothing there by its own contract (hardware resource) and is pinned as the
   equality it is. Open: fixtures from the lab's captures.
1a. **Live, ISAM-LAB-01, 2026-12-02** (done): an ONT moved 1/1/5/1/9 -> 1/1/5/3/9 and
   back, the caller building the change set, once with the per-step playbook and once with
   `isam_change` (test playbook, same collection version). Check, write and a second check
   per direction; the full read before and after identical both times. Commands per phase
   and family identical in check and write, except ethernet_onts admin-state, which the
   per-step playbook sent as a line of its own and `isam_change` in the UNI's line (device
   accepted, verified). Every written step verified; the second check found nothing to do.
   Times per direction: check 102 s of steps (per-step) vs 8 s (`isam_change`); write
   120 s of write steps plus a 107 s re-check vs 29 s. `isam_change` stops at the first
   failed step; the per-step playbook went on sending the later creations after the ONT
   creation had failed (a serial number already on the target PON, GPON MGT error 225).
1c. **Device rules from the catalog (unit)**: the relations rule `unique` (an ONT serial
   once per PON — 1b's refused creation, while 1a's move across PONs with the same serial
   was accepted) is exported by `export_catalog` and checked by `isam_change` before
   anything is computed: refused in check mode and before any write (naming the ONT that
   holds the serial, with the rule's evidence), accepted across PONs and when an earlier
   step removes the holder, a create before its delete (the move shape) and a second new
   ONT of one PON with the same serial stay refused, a call naming no serial does no
   pre-check read, and the pre-check read counts once in `reads`
   (`test_isam_change_families.py`).
1d. **Live, requirements check, ISAM-LAB-01, 2026-12-02** (done; `feature/isam-change`
   @ 1318ddd5, test playbook, AWX job-406440, free place 1/1/5/3/9, the full read before
   and after empty there). Check mode: a slot without its ONT lists the ONT as missing;
   one call with a slot and the ONT's QoS entry on that absent ONT (naming an absent
   scheduler-node profile) plus an NTP entry of an existing ONT lists the ONT once
   (needed by 2 instances) and the profile, and still computes the NTP step; two bridge
   ports joining the absent VLAN 3999 and a forwarding VLAN 3998 list 3999 once (needed by
   2 instances) and 3998, not the plain id 10; `operations` with the slot before its ONT
   lists the ONT as needed by step 0; a full provisioning of the place (ONT, slot, UNI,
   QoS with existing profiles, bridge port 10 via 710) passes with nothing missing. Write:
   the slot without its ONT is refused with the same list and nothing sent; ONT, slot and
   the ONT's QoS entry are written and accepted, then removed. Every job 13-18 s.
2. **the caller playbook tests** with a fixture module in place of `isam_change`.
3. **Live, check only, ISAM-LAB-01**: the same change set with the old playbook and the
   new one; identical lines per step; time of both.
4. **Live write with restore, ISAM-LAB-01**: move and move back. Commands sent per
   step equal those of the earlier write jobs (AWX job/405562), verification true for
   every step.

## Expected times (estimates, not measured)

| | Today | With isam_change |
|---|---|---|
| Check of a move (playbook) | 61 s | ≈ 15–20 s (read 7.5 s + read set 7–9 s + start) |
| Apply of a move (both parts) | ≈ 235 s | ≈ 50–60 s (re-check, 26 targeted reads, verification) |

## Open questions

1. Name: `isam_change`, or `isam_resources` (resource modules for several resources)?
   (`isam_config` is taken by the action plugin's config-module path.)
2. Why a step took ≈ 2 s on 2026-12-02 but ≈ 4 s on 2026-12-01 and right after a project
   update. Measure first (module time vs device time per step) before relying on the
   estimates above.
