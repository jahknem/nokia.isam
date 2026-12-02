# Probed enumeration: expected children, each confirmed by its own read (design)

Status: implemented (opt-in, `enumeration`), live equivalence shown on ISAM-HOST-01 and the lab (2026-12-02, Rollout step 2). Read-only evidence from ISAM-HOST-01 (FX-8, GPON, 1281
ONTs) and ISAM-LAB-01 (lab: GPON fglt-b, xDSL ndlt-f, Ethernet nelt-b, vectoring
ndps-c), 2026-11-29. Revised after an independent review against `origin/main`.

## Problem

Two discovery relations read a whole device- or family-wide source to list the children
of one parent, because the ISAM has no "children of X" command for them:

| Relation | Source today | ISAM-HOST-01 |
| --- | --- | --- |
| Card → PON / xDSL line / Ethernet port / bonding group / LAG | `show interface port` | 68.2 s, 708 KB |
| ONT slot → UNI | `info configure ethernet ont flat` | 26.0 s, 164 KB |

Reading less of these sources is not possible: there is no per-card form
(`show interface port lt:<card>` and `show interface port pon` answer `invalid token`),
`| match exact:` saves bytes but not time, and parallel CLI sessions slow every command
(3 sessions: 57.8 s wall for 62.0 s of serial work).

## Idea

The children of these relations follow from data a refresh already has:

- A line card's ports are created with the card. `topology/cards.py` records the child
  kinds and their number per planned type: fglt-b / fglt-d 16 `pon`; ndlt-f 48
  `xdsl_line` and 48 `bonding_group`; nelt-b 36 `ethernet_port` and 36 `lag`; ndps-c none.
  The `ethernet-line:` facets of ndlt-f lines exist (`ethernet-line:1/1/3/48` answers a
  row on the lab) but are not children of the card, and are never probed.
- An ONT slot line `planned-card-type ethernet plndnumdataports N` (N ≥ 1) means the UNIs
  `<slot>/1` .. `<slot>/N`. Source of the cross-check: read-only ISAM-HOST-01 captures of
  `info configure equipment ont slot flat`, `info configure ethernet ont flat` and
  `show interface port` (2026-11-29). All 1280 slot lines are `ethernet` with 1 data port.
  The 1280 UNIs they predict are exactly the UNIs in both other sources. One of the 1281
  ONTs has no slot line, and therefore no UNI.

A probed enumeration takes the expected children from these rules and confirms each with
its own single-instance read. The relation is `ok` only when every expected child is
confirmed. The rule, not the device, sets the upper bound (see "Trust boundary").

## Evidence: what a single-instance read answers

Read-only probes. The card type of each address comes from the slot configuration of the
same device, not from the probe reply.

`show interface port <type>:<address>`:

| Case | ISAM-HOST-01 | Lab |
| --- | --- | --- |
| present (`pon:`, `xdsl-line:`, `bonding:`, `ethernet-line:`, `la-group:`, `uni:`) | one row naming the identity, `port count : 1` | same |
| port number beyond the card (`pon:…/17`) | `Error : The specified instance does not exist` | `invalid token` |
| wrong port type for the card (`xdsl-line:` on GPON / vectoring, `pon:` on xDSL) | `invalid token` | `invalid token` |
| `xdsl-line:` on an Ethernet card | – | `Error : The specified interface index is invalid` |
| slot without a card (`pon:1/1/9/1`) | `invalid token` | – |
| UNI number beyond the slot's data ports | `Error : The specified instance does not exist` | same |
| ONT number not configured (`ont:`) | header, `port count : 0` | same |

Slot line, `info configure equipment ont slot <slot> flat detail`: present gives the line
with `planned-card-type` and `plndnumdataports` and the delimiter; missing gives
`Error : instance does not exist`.

`info configure ethernet ont <uni> flat detail` (not used as the probe, listed for
completeness): present gives the UNI's lines and the delimiter; missing gives
`Error : field uni-idx_ : specified instance does not exist`.

Conclusions:

1. A present child is unambiguous: exactly one row naming the probed identity, footer 1.
2. The "not there" answers vary with firmware and card type. `invalid token` is also the
   answer to syntax a firmware does not know. Probing one past the last expected child
   therefore cannot prove where a card ends.
3. The UNI probe is `show interface port uni:<uni>`, which has the same answer forms as
   the card port probes. One reader serves both relations.

## Model

### Probe reader (new, not `read_scoped`)

`read_scoped` turns `instance does not exist` into "none", which `enumerate_request`
reports as `ok, children: []`, i.e. confirmed absence. That path must never serve a
probe. The probe gets its own reader:

- **confirmed:** after `_despin` and the post-footer handling of `parse_ont_status` (alarm
  text after the footer is ignored), exactly one row naming the probed identity, and a
  single `port count : 1` footer.
- **not confirmed:** one of an explicit allow-list of complete answers:
  `instance does not exist`, `invalid token`, `interface index is invalid`, or a recognised
  header with `port count : 0`. This applies to the reply text and to the text of an
  exception from `connection.get`.
- **error:** anything else: a transport exception that is not on the list, a blank,
  truncated or unrecognised reply, a row naming another identity, or a footer other than
  0 or 1.

### Relation outcome

- Every expected child confirmed: `status: ok`, `children` = the expected set,
  `read_scope: probed`, `command` = the probe template (for example
  `show interface port pon:%s`).
- Any expected child not confirmed: `status: error`,
  `error: expected_child_missing`, and the unconfirmed identities in a new field
  `unconfirmed`. `result()` forbids children on a non-`ok` status, so the confirmed ones
  are not listed. `evaluate()` reports this as the gap `discovery_error`, and `coverage()`
  lists it under `failed`. It is never `ok` with fewer children: hardware the card type
  always has, missing, is an anomaly, not absence. A planned type that does not match the
  installed board answers `invalid token` for every probe and so ends here too, which is
  fail closed. A planned slot with no board is expected to behave the same way; this is
  unverified until the equivalence run covers one.
- Any probe error: `status: error` with that probe's error class.
- Expected set empty, for example `plndnumdataports 0`: never a zero-probe `ok`. Use the
  whole source.

### Where the rule comes from

- **Card → ports:** the planned type of the card. In `isam_refresh` the context read
  already has it. `isam_topology_discovery` has no context today; it gets an optional
  per-request `planned_type`, or reads `info configure equipment slot <card> flat detail`
  itself (one read, about 0.1 s). Without a planned type, the whole source is used.
- **ONT slot → UNI:** the slot line. In a refresh, the ont → ont_slot read
  (`info configure equipment ont slot flat detail`) is already in the per-run `sources` cache.
  The expander parses the line from there instead of keeping only the identity. In a
  standalone call, the slot-line probe above is used (about 0.1 s). A slot line that is
  missing (`instance does not exist`), unreadable or without a data port count means no
  rule: the whole source is used, never an `ok` without children.
- Only planned types in `CARD_TYPES` and slot type `ethernet` with N ≥ 1 have a rule. NT,
  VLT, ACU and unplanned slots (`card_of` returns `None`), unknown types and every other
  slot type (POTS, VEIP, ...) use the whole source, as today.

### Fit with the existing structures (required code changes)

- **`result()`:** allow `read_scope: probed`. Add the optional field `unconfirmed`, and a
  field `bound: rule` on probed results so stored evidence says that the upper bound comes
  from the rule. Only probed results (and probed errors) carry `discovery_version: 2`;
  every other result stays version 1, exactly as today, so `enumeration: source` output
  is byte for byte unchanged (a test checks it). `_attach_one` accepts versions 1 and 2,
  and its re-validation passes `unconfirmed` and `bound` through (round-trip test). A
  consumer that only knows version 1 rejects probed results, which is why the default
  stays `source`.
- **`_attach_one`:** a third accepted adapter, the probed one (template and `read_scope`).
  `attach` has no context and cannot check the children against the rule. It checks shape
  only: the children are of the child kind and belong to the parent, as today. The rule
  is the producer's responsibility, and the record says so (`bound: rule`).
- **`adapter_for`, `evidence_for`, `discovery_requests`:** take the context and the
  round's plan (below), so a request reports `read_scope: probed` and evidence
  `rule_probed` exactly where the round will probe.
- **`coverage()`:** passes `read_scope` and `bound` through for `ok` relations, so the
  certificate names rule-bounded relations.
- **`allow_broad_read`:** probes are not broad and need no permission. Past the budget the
  whole source does, so without the flag a large round becomes `unsupported` for those
  relations, and the result depends on the card count. This is documented.
- **Module RETURN docs:** `read_scope` gains `probed`, and `bound` and `unconfirmed` are
  documented.

### Budget (one per round, only when probing is on)

- With `enumeration: source` (the default) nothing changes: the existing scoped reads keep
  `SCOPED_MAX_PARENTS` (32 parents), and nothing is probed.
- With `auto` or `probed`, one budget of 64 per round covers both kinds of single-instance
  reads. It counts reads, not parents: one per probe, one per scoped parent (a UNI's
  bridge-port read, a PON's status read).
- A relation whose whole source is already in the round's `sources` cache is never
  probed: one `show interface port` read serves every card port relation of the round,
  and one `info configure ethernet ont flat` read serves every UNI relation.
- Order within the budget: the scoped reads are planned first, exactly as today (all
  scoped parents up to `SCOPED_MAX_PARENTS` 32, else none). Their reads are taken from the
  64. The probed relations then use what remains, smallest first. A probed relation that
  does not fit reads its whole source. So probing never takes a scoped read away, and the
  scoped decision is the same as in `source` mode.
- The plan of a round (which relations probe, which are scoped, which read the whole
  source) is made once, by the caller that holds `sources` (`refresh_run`, or
  `isam_topology_discovery` for its one batch). It is passed to `discovery_requests` and
  to `prepare`, so the reported `read_scope` and evidence always match the read used. This
  replaces the three separate `scoped_allowed` calls when probing is on.
- A relation the probes left unconfirmed, in `auto` mode, falls back to its whole source in
  the same round (one read), so `auto` gives a definite answer. In `probed` mode it stays
  an `error` (`expected_child_missing`). For the fallback:
  - the plan's `read_scope: probed` was the first attempt only; the result records the
    scope, command and evidence of the read actually used, and its `collected_at` is the
    time of the whole-source read;
  - without `allow_broad_read` the whole source cannot be read; the result then stays the
    probed `error` with `expected_child_missing` and `unconfirmed`, not `unsupported`.
- The per-probe time through the persistent connection is an estimate: about 0.23 s for
  scoped reads on the lab. It is measured in the equivalence run.

### Rule drift

- When a round reads a whole source for a relation that has a rule (budget fallback, `auto`
  fallback, or `enumeration: source`), the collection compares the children with the rule.
  This covers card ports, as `population_mismatch` does today, and, new, UNIs against the
  slot line.
- A difference is reported in a new outcome field `rule_drift` (`isam_refresh`) and a field
  of the same name on the discovery result (`isam_topology_discovery`): parent, child
  kind, expected count, found count. These are counts and identities only.
- The field is additive and present only when a drift is found. Without a drift, results
  are byte for byte today's, also in `source` mode. A version 1 result that carries
  `rule_drift` still passes `result()` and `_attach_one` (its re-validation passes
  `rule_drift` through, as `unconfirmed` and `bound`).
- Drift needs the rule: `isam_topology_discovery` without a planned type (card ports) or
  without the slot line (UNIs) cannot compute it and omits the field.
- Enforcement is manual. A drift on a probed type means the rule in `cards.py` (or the
  slot rule) is wrong, and the fix is a code change that removes or corrects the rule.
  the caller surfaces `rule_drift` from its periodic full reads.

## Trust boundary

Probing proves that every expected child exists. It cannot see a child beyond the rule.
In probed mode `population_mismatch` cannot fire, because the children are the expected
set by construction. An `ok` probed relation therefore means "every child the rule
expects is confirmed", not "complete".

The only check of the rules against the device is a whole-source read: `enumeration:
source`, a relation over budget, or a periodic full read in the caller. The rules are
already trusted today, but only to exclude child kinds (`not_applicable`). What is new
is trusting the count as an upper bound.

To keep this visible:

- Only live-verified card types and slot type `ethernet` are probed.
- Every probed record carries `read_scope: probed` and `bound: rule`, and the coverage
  certificate names it.
- After every whole-source read of a relation with a rule, the collection reports any
  difference as `rule_drift` (see "Rule drift").

## Effect per relation (ISAM-HOST-01, estimates)

| Relation, one parent | Today | Probed |
| --- | --- | --- |
| ONT slot → UNI (1 UNI) | 26 s | about 0.25 s, or 0.35 s standalone with the slot-line probe |
| GPON card → 16 PONs | 68 s | about 4 s |

These are relations, not whole refreshes. An ONT refresh still pays about 10 s for
ont → ont_slot (`info configure equipment ont slot flat detail`). A card refresh still reads
cages (`info configure interface cage flat`, 0.6 s) and transceivers
(`show equipment transceiver-inventory`, 6.9 s). An xDSL or Ethernet card refresh still
reads `show interface stack` for the bridge ports of bare line and LAG addresses (69 s on
ISAM-HOST-01; FLO has no such cards). PON → ONT reads are scoped at about 0.5 s per PON and
share the budget. For a whole MSAN the budget falls back to the source, which keeps
complete-source semantics.

### Measured: whole PON refresh, ISAM-HOST-01, 2026-12-02 (read only)

`isam_refresh` (`feature/isam-change` @ 578b529b), one job per run, AWX job-406481.
Every run complete except the VLAN-port DHCP relay sections no read can show
(`not_observable`); the shared definitions include the bridge ports' VLANs.

| Root | Objects / sections | `source` | `probed` |
| --- | --- | --- | --- |
| PON 1/1/7/14 (17 ONTs) | 135 / 673, 20 profiles, 6 VLANs | 90.7 s on the device (96 s task) | 67.4 s (73 s task) |
| PON 1/1/1/1 (13 ONTs) | 102 / 507, 20 profiles, 4 VLANs | 78.2 s | - |
| ONT 1/1/7/14/1 | 8 / 40, 6 profiles, 4 VLANs | 32.9 s | - |

Most of a PON's time is fixed per refresh (the ONT slot and UNI family reads, about 10 s
and 27 s on this MSAN; `probed` replaces the UNI one); each further ONT adds about 2-3 s.
Before the interface-port family read was raised to 400 ids (`family_reads.py`), the same
PON read the whole interface family (88 s) and every targeted read after it failed.

## Not in scope

- `show interface stack`: for bare line and LAG addresses only the stack's typed lower
  layer tells a LAG's bridge port from a line's. A probe of `info configure bridge port
  <addr>` cannot, so these stay on the stack.
- Transceivers: there is no per-card form. They could use the same pattern later (16 SFP
  cages per GPON card).
- Changing the caller.

## Rollout

1. Implement behind `enumeration: auto | probed | source` on `isam_topology_discovery`
   and `isam_refresh`, **default `source`**: today's behaviour, byte for byte.
2. Live equivalence, read-only, on ISAM-HOST-01 and the lab (every card type there,
   including ndps-c, a non-ethernet ONT slot if the lab has one, and a planned slot
   without a board if available): for every card and ONT slot, the probed children
   equal the whole-source children. Measure the per-probe time.
   **Done 2026-12-02** (read only, `isam_refresh` with every card of the MSAN as `roots`,
   sections chosen so discovery reaches every probed child kind: `ethernet_onts`,
   `xdsl_lines`, `ethernet_line`, `xdsl_bonding`, `link_agg`; one job per mode):
   - Lab, ISAM-LAB-01 (ndps-c, ndlt-f, fglt-b, nelt-b; AWX job source / 406501
     probed): every card's objects identical (1, 97, 47, 73), no rule drift, no gaps;
     35.3 s / 36.3 s on the device.
   - ISAM-HOST-01 (eight GPON cards, 1281 ONTs; AWX job source / 406512 probed): every
     card's objects identical (3977 in all, 410-560 per card), no rule drift, no gaps;
     294.3 s / 237.7 s on the device, the saving being the device-wide
     `show interface port` (the first card 128.3 s / 61.6 s, the others alike).
3. the caller accepts `DISCOVERY_VERSION` 2 and `probed`, and runs a periodic full read
   (`source`) that surfaces `rule_drift`.
4. Only then consider `auto` as the default.

## Tests

- **Reader:** every answer form above, as reply text and as exception text, using
  sanitized fixtures; a row naming another identity; footer counts other than 0 or 1;
  alarm text after the footer; spinner residue.
- **Outcome:** an expected child not confirmed → `error`, `expected_child_missing`,
  `unconfirmed`, and never fewer children. A transport error → `error`. Zero expected
  children → the whole source.
- **No rule** (NT, VLT, ACU, unknown type, non-ethernet slot, no planned type): the whole
  source, the same request as today.
- **Facets:** the `ethernet-line:` facets of ndlt-f are never children.
- **Round trip:** `result()` → `attach_discovery` → `coverage()` for version 1 and
  version 2 records. A forged probed record with children of another parent is rejected.
- **Budget:** a whole source already in `sources` is reused; the shared budget across
  probes and scoped reads; fallback over budget; without `allow_broad_read`.
- **Standalone module:** without a planned type, with a planned type, and with a slot-line
  probe.
- **`rule_drift`:** reported after a whole-source read that disagrees with the rule, for
  card ports and for UNIs; absent when they agree.
- **Default unchanged:** with `enumeration: source` and no rule drift, the requests, the
  results (version 1) and `SCOPED_MAX_PARENTS` are exactly today's. A version 1 result
  with `rule_drift` passes `attach_discovery`.
- **`auto` fallback:** an unconfirmed relation reads its whole source in the same round,
  and the result records that read's scope and time; without `allow_broad_read` it stays
  the probed error.
- **Budget order:** scoped reads planned as in `source` mode first, probes in the rest.

## Decisions (user, 2026-11-29)

1. The rule is accepted as the upper bound for card ports and UNIs, within the limits above.
2. The default is `source` until the caller accepts `DISCOVERY_VERSION` 2 and runs periodic
   drift checks. `probed` is opt-in.
3. The budget is 64 reads per round, shared with the scoped reads, when probing is on.
