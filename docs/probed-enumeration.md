# Probed enumeration: expected children, each confirmed by its own read (design)

Status: proposed, not implemented. Read-only evidence from ISAM-HOST-01 (FX-8, GPON, 1281
ONTs) and ISAM-LAB-01 (lab, GPON + xDSL + Ethernet + vectoring cards), 2026-11-29.

## Problem

Three discovery relations still read a whole device- or family-wide source to list the
children of one parent, because the ISAM has no "children of X" command for them:

| Relation | Source today | ISAM-HOST-01 | Lab |
| --- | --- | --- | --- |
| Card → PON / xDSL line / Ethernet port / bonding group / LAG | `show interface port` | 68.2 s, 708 KB | not measured |
| ONT slot → UNI | `info configure ethernet ont flat` | 26.0 s, 164 KB | <1 s |
| UNI / line → bridge port, bridge port → VLAN port | `show interface stack` (scoped per UNI up to 32 parents) | 69.2 s, 953 KB | 7.5 s |

A refresh of one ONT therefore pays 26 s for its single UNI on ISAM-HOST-01, and a refresh of
one GPON card pays 68 s for its 16 PONs. Reading less of these sources is not possible:
there is no per-card form (`show interface port lt:<card>`, `show interface port pon`,
`show equipment transceiver-inventory lt:<card>` answer `invalid token`), `| match exact:`
saves bytes but not time, and parallel CLI sessions slow every command down (3 sessions:
57.8 s wall for 62.0 s of serial work).

## Idea

For these relations the children are not arbitrary: they follow from data the refresh
already has.

- A line card's ports are created with the card. `topology/cards.py` already records, per
  planned type, the child kinds and their number (fglt-b/fglt-d: 16 `pon`; ndlt-f: 48
  `xdsl_line` and 48 `bonding_group`; nelt-b: 36 `ethernet_port` and 36 `lag`; ndps-c:
  none), from a fleet survey and live writes. A count that differs is already a
  `population_mismatch` gap.
- An ONT slot's UNIs follow from its slot line: `planned-card-type ethernet
  plndnumdataports N` means UNIs `<slot>/1` .. `<slot>/N`. On ISAM-HOST-01 all 1280 slots are
  `ethernet` with 1 data port, and the 1280 UNIs this predicts are exactly the UNIs in
  `info configure ethernet ont flat` and in the port table.

A probed enumeration takes the expected children from these rules and confirms each with
its own single-instance read (about 0.08 s raw on the device, about 0.25 s through the
persistent connection). The relation is `ok` only when every expected child is confirmed.

## Evidence: what a single-instance read answers

`show interface port <type>:<address>` (and `uni:<uni>`), read-only:

| Case | ISAM-HOST-01 | Lab |
| --- | --- | --- |
| present | one row, `port count : 1` | same |
| port number beyond the card (`pon:…/17`) | `Error : The specified instance does not exist` | `invalid token` |
| wrong port type for the card (`xdsl-line:` on GPON / vectoring, `pon:` on xDSL) | `invalid token` | `invalid token` |
| `xdsl-line:` on an Ethernet card | – | `Error : The specified interface index is invalid` |
| slot without a card (`pon:1/1/9/1`) | `invalid token` | – |
| missing UNI (`uni:…/1/2`, slot has 1 data port) | `Error : The specified instance does not exist` | same |
| missing ONT (`ont:<missing>`) | header, `port count : 0` | same |

`info configure ethernet ont <uni> flat detail`: present → the UNI's lines with the
delimiter; missing → `Error : field uni-idx_ : specified instance does not exist`.

Conclusions:

1. A present child is unambiguous: exactly one row naming the probed identity, footer 1.
2. The "not there" answers vary with firmware and card type (`instance does not exist`,
   `invalid token`, `interface index is invalid`, an empty table). Probing one past the
   last expected child therefore cannot prove where a card ends: `invalid token` is also
   the answer to syntax the firmware does not know.
3. So the upper bound of the child set comes from the rule, not from the device. This is
   the one trust assumption of the design (below).

## Model

A new source kind `probed` for the relations above:

- `expected(parent, context)` lists the expected child identities, or `None` when no rule
  applies (unknown or unread planned type, slot type other than `ethernet`, no context).
  `None` means: use the existing whole source, unchanged.
- One probe per expected child, cached per run like every source read.
- Classification of one probe:
  - one row naming the identity, footer 1 → confirmed;
  - any other complete answer (the "not there" forms above, an empty table) → **not
    confirmed**. An expected child that is not confirmed makes the relation a gap
    (`expected_child_missing`), never an `ok` with fewer children: hardware that the card
    type always has but that is missing is an anomaly, not absence;
  - transport error, truncated or unrecognised reply → the relation is an `error`.
- Result: `status: ok`, `children` = the expected set, `read_scope: probed`,
  `command` = the probe template (for example `show interface port pon:%s`), and
  `evidence: rule_probed`. Consumers can tell "every child confirmed, upper bound from the
  card-type rule" from "complete source read" (`device` / `family`).
- Choice per call (as `SCOPED_MAX_PARENTS` today): probes when the expected probes are at
  most `PROBE_MAX` (proposed 128, about 32 s through the connection), else the whole
  source. A GPON card is 16 probes, an xDSL card 96 (lines + bonding groups; the
  `ethernet-line` facets are not children), an Ethernet card 72, one ONT slot 1–4.
- A module option `enumeration: auto | probed | source` on `isam_topology_discovery` and
  `isam_refresh` (default `auto`). `source` keeps today's behaviour exactly, for a full
  audit or when a rule is in doubt.

## Trust assumption and how it is bounded

Probing proves that every expected child exists. It cannot see a child beyond the rule.
That is acceptable only where the rule is about hardware the device creates with the
object:

- Only planned types in `CARD_TYPES` (live-verified counts) and slot type `ethernet` are
  probed. Every other type uses the whole source, as today.
- The planned type comes from the context read the refresh already makes; a context read
  that failed means no rule (whole source).
- Evidence is recorded as `rule_probed`, never as `live_verified` source evidence, and the
  coverage certificate names it.
- `enumeration: source` stays available, and a periodic full read (the caller "komplett"
  profile) keeps checking the rules against the device: a card whose port table ever
  disagrees with its rule is already a `population_mismatch` gap.

## Expected effect (ISAM-HOST-01, estimates from the measured per-read times)

| Refresh | Today | Probed |
| --- | --- | --- |
| One ONT (slot → UNI) | 26 s (family read) | about 0.3 s (1 probe) |
| One GPON card (card → 16 PONs) | 68 s (port table) | about 4 s (16 probes) |
| One xDSL card (lab type) | port table | about 24 s (96 probes) |
| Whole MSAN, 8 GPON cards | 68 s | 128 probes ≈ 32 s, or the table if over `PROBE_MAX` |

## Not in scope

- `show interface stack`: bridge and VLAN ports of a UNI are already read per UNI. For
  bare line / LAG addresses, the stack's typed lower layer is what tells a LAG's bridge
  port from a line's; a probe of `info configure bridge port <addr>` cannot, so these stay
  on the stack.
- Transceivers (`show equipment transceiver-inventory`, 6.9 s): no per-card form; could
  use the same pattern later (the rules list 16 SFP cages per GPON card).
- Changing the caller.

## Tests and verification (when implemented)

- Classification of every answer form above (fixtures from the probes, sanitized).
- An expected child not confirmed → gap, never fewer children; transport error → error.
- No rule → the whole source, byte-for-byte today's request.
- `PROBE_MAX` fallback; `enumeration: source` unchanged.
- Equivalence live, read-only: for every card and ONT slot of ISAM-HOST-01 and the lab, the
  probed children equal the children from the whole source.

## Decisions needed

1. Accept the rule as the upper bound for card ports and UNIs (with the bounds above)?
2. Default `auto` (probe where a rule applies), or opt-in `probed`?
3. `PROBE_MAX` 128?
