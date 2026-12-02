#!/usr/bin/python
# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""A complete (or partial) refresh of one ISAM object subtree in one task."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
---
module: isam_refresh
short_description: Refresh one or several ONTs, PONs or cards of an ISAM in one task, every part proven present, absent or a named gap
description:
  - Runs the whole topology refresh of one object (an ONT, a PON, a card, or another
    object kind of the topology model) in one task on one connection; the context
    read of the card types, the discovery rounds that find every child object, the
    configuration reads of every applicable section of every object, and the reads
    of the shared definitions that configuration refers to (the QoS profiles its
    entries name and the VLANs the bridge ports join — the forwarding VLAN where the
    VLAN entry names one, else the VLAN id).
  - With I(roots), several objects (several PONs, several ONTs) are refreshed in one
    task, in the given order, on one connection; C(refreshes) then holds one outcome
    per root, each exactly what a call with that root alone returns. All roots share
    the run's reply cache, so a command several roots need (the device-wide ONT slot
    and UNI family reads above all) goes to the device once. Every root is checked
    before any command. The top-level I(stats) counts the whole task (total seconds
    and the commands sent to the device, every shared command once), while each
    root's own I(stats) counts what that root used, replies taken from the cache
    included.
  - Every applicable (object, section) comes back as C(present), C(absent) (the device
    confirmed it) or a gap with a reason. C(complete) is true only without any gap.
    A gap is never interpreted as empty.
  - Each discovery source is read once per task, however many objects are enumerated
    from it (for example one C(show interface stack) for the bridge and VLAN ports of
    every line of a card). The bridge port and VLAN ports of up to 32 UNIs are read
    from each UNI's own bridge configuration instead (scoped, no device-wide table).
  - A section the measured read plan marks as cheaper to read as a whole family (a
    few small families, and interface ports from 400 instances) is read once with
    C(flat detail) for all its instances. Presence comes from the family's parser,
    absence only from a complete reply that names no line of the instance; every other
    instance is read targeted. Sections no read can show are not read and named as
    not observable.
  - With I(sections), only those configuration sections are read, and discovery only
    goes as deep as the objects they configure. In such a partial refresh
    C(complete) refers to the question asked.
  - This module never writes configuration; check mode reads like a normal run.
version_added: "1.0.0"
author: Jan Kühnemund (@jahknem)
options:
  kind:
    description:
      - Object kind of the root of the refresh; given together with I(identity), as
        the one-root form of this module (I(roots) is the several-roots form).
    type: str
    choices: [pon, ont, ont_slot, uni, card, xdsl_line, ethernet_port, bonding_group, lag]
  identity:
    description:
      - Canonical identity of the root, for example C(1/1/5/1/3) (ONT) or C(lt:1/1/3) (card);
        given together with I(kind).
    type: str
  roots:
    description:
      - Several roots to refresh in one task, in the given order; mutually exclusive with
        I(kind) and I(identity). Every root is checked before any command (its identity
        decodes, no root twice, at least one root).
      - The run shares one connection and one reply cache, so a command several roots need
        goes to the device once; each root's outcome is what a call with that root alone
        returns (see C(refreshes)).
    type: list
    elements: dict
    suboptions:
      kind:
        description: Object kind of this root.
        type: str
        required: true
        choices: [pon, ont, ont_slot, uni, card, xdsl_line, ethernet_port, bonding_group, lag]
      identity:
        description: Canonical identity of this root.
        type: str
        required: true
    version_added: "1.4.0"
  sections:
    description:
      - Read only these configuration sections, as C(resource) (all its sections) or
        C(resource.section), for example C(qos_interfaces) or C(equipment_onts.interfaces).
      - Without it every applicable section is read.
    type: list
    elements: str
  allow_broad_read:
    description:
      - Permit the device- or family-wide discovery sources (port table, interface
        stack, ONT index). Without it discovery returns C(unsupported) and the refresh
        is incomplete.
    type: bool
    default: false
  enumeration:
    description:
      - How the child relations are enumerated (see C(docs/probed-enumeration.md) in the collection).
      - C(source) reads every relation from its declared source, as before.
      - C(probed) reads the relations that have a rule (the card ports of a card of a known planned
        type, the UNIs of an ONT slot of type C(ethernet)) by probing every expected child with its own
        read (C(show interface port <port>)). The relation is C(ok) only when every expected child is
        confirmed. Its record then has C(read_scope=probed), C(bound=rule) and C(discovery_version=2),
        because the upper bound of the children comes from the rule, not from the device. An expected child
        not confirmed makes the relation an error (C(expected_child_missing), C(unconfirmed)).
      - C(auto) probes like C(probed). A relation left unconfirmed then reads its whole source (with
        I(allow_broad_read)).
      - At most 64 single-instance reads per discovery round when probing is on, the scoped reads first as
        with C(source). Relations that do not fit read their whole source.
    type: str
    choices: [source, auto, probed]
    default: source
    version_added: "1.2.0"
  return_data:
    description: Include the configuration read results (C(reads)), credentials removed.
    type: bool
    default: false
"""

EXAMPLES = """
- name: Refresh one ONT completely
  nokia.isam.isam_refresh:
    kind: ont
    identity: 1/1/5/1/3
    allow_broad_read: true
  register: ont

- name: Only the QoS of every UNI and VLAN port of one ONT
  nokia.isam.isam_refresh:
    kind: ont
    identity: 1/1/5/1/3
    sections: [qos_interfaces]
    allow_broad_read: true
  register: ont_qos

- name: Refresh two PONs in one task (shared commands go to the device once)
  nokia.isam.isam_refresh:
    roots:
      - kind: pon
        identity: 1/1/5/1
      - kind: pon
        identity: 1/1/5/2
    allow_broad_read: true
  register: two_pons
"""

RETURN = """
refresh:
  description: The refresh outcome; the one-root form (I(kind) and I(identity)).
  returned: when I(roots) is not used
  type: dict
  contains:
    complete:
      description: True only when every applicable part is present or confirmed absent and every relation was enumerated.
      type: bool
    root:
      description: Kind and identity of the root.
      type: list
    objects:
      description: Every object found, as C([kind, identity]).
      type: list
    sections:
      description: One entry per (object, section) with C(status) present, absent or gap (and C(reason) for a gap).
      type: list
    references:
      description:
        - The shared definitions read, with their status — the QoS profiles the
          configuration names and the VLANs the bridge ports join (the forwarding
          VLAN where the VLAN entry names one, else the VLAN id).
      type: list
    rule_drift:
      description:
        - Relations with a rule whose whole-source read found another number of children than the rule
          expects (C(parent), C(child_kind), C(expected), C(found)). Only present when there is one.
        - A drift means the rule is wrong for this device; probing that type is then not trustworthy.
      type: list
      returned: when a whole-source read disagreed with a rule
      version_added: "1.2.0"
    not_applicable:
      description: Sections and child kinds the card-type rules exclude, with the reason.
      type: list
    gaps:
      description:
        - Everything that kept the refresh incomplete, each with a reason. The gap of
          a failed read also carries its short reason (C(error_detail), from the read).
      type: list
    sections_requested:
      description: >-
        The sections of a partial refresh, or null for a complete one. A requested
        section that configures nothing under the root is a gap
        (C(section_not_under_root)).
      type: list
      elements: str
    discovery:
      description:
        - The discovery records (see isam_topology_discovery), without their read time
          — the time a source was read belongs to the run (its length is in
          C(stats.seconds)); the freshness decision was made inside the run.
      type: list
    stats:
      description: Run statistics (seconds, discovery rounds and requests, source reads, probed relations and probes, configuration reads, ids read).
      type: dict
    reads:
      description: The configuration read results (see isam_read), when I(return_data) is true.
      type: list
refreshes:
  description:
    - One outcome per root of I(roots), in the given order, each exactly what a single
      call with that root returns — the same structure as R(refresh), its own C(root)
      and C(stats) included. The root's own C(stats) counts what that root used, also
      the replies it took from the run's cache; what went to the device is in the
      top-level C(stats).
  returned: when I(roots) is used
  type: list
  elements: dict
  version_added: "1.4.0"
stats:
  description:
    - Statistics of the whole task — C(seconds) it took and C(commands_sent), the
      commands that went to the device. Every command several roots shared is
      counted once there, while every root's own C(stats) counts it as the root
      used it.
  returned: when I(roots) is used
  type: dict
  version_added: "1.4.0"
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base import (
    get_resource_connection,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.refresh_run import (
    RefreshNotConverged,
    run,
    run_roots,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.refresh import wanted_sections

ROOT_KINDS = ["pon", "ont", "ont_slot", "uni", "card", "xdsl_line", "ethernet_port", "bonding_group", "lag"]


def main():
    module = AnsibleModule(
        argument_spec=dict(
            kind=dict(type="str", choices=ROOT_KINDS),
            identity=dict(type="str"),
            roots=dict(type="list", elements="dict", options=dict(
                kind=dict(type="str", required=True, choices=ROOT_KINDS),
                identity=dict(type="str", required=True))),
            sections=dict(type="list", elements="str"),
            allow_broad_read=dict(type="bool", default=False),
            return_data=dict(type="bool", default=False),
            enumeration=dict(type="str", choices=["source", "auto", "probed"], default="source"),
        ),
        required_together=[("kind", "identity")],
        required_one_of=[("kind", "roots")],
        mutually_exclusive=[("kind", "roots"), ("identity", "roots")],
        supports_check_mode=True,
    )
    params = module.params
    try:
        wanted_sections(params["sections"])
    except ValueError as exc:
        module.fail_json(msg=str(exc), changed=False)
    if params["roots"] is not None and not params["roots"]:
        module.fail_json(msg="roots must name at least one root", changed=False)
    # One connection for the whole refresh: reads and discovery sources share it.
    module._connection = get_resource_connection(module)
    try:
        if params["roots"]:
            # Several roots in one task, on one connection and one reply cache.
            outcomes, task_stats = run_roots(
                module, [(root["kind"], root["identity"]) for root in params["roots"]],
                sections=params["sections"], allow_broad_read=params["allow_broad_read"],
                data=params["return_data"], enumeration=params["enumeration"])
        else:
            outcomes, task_stats = [run(module, (params["kind"], params["identity"]),
                                        sections=params["sections"], allow_broad_read=params["allow_broad_read"],
                                        data=params["return_data"], enumeration=params["enumeration"])], None
    except (UnknownIdentity, RefreshNotConverged, ValueError) as exc:
        module.fail_json(msg=str(exc), changed=False)
    if task_stats is None:
        module.exit_json(changed=False, refresh=outcomes[0])
    module.exit_json(changed=False, refreshes=outcomes, stats=task_stats)


if __name__ == "__main__":
    main()
