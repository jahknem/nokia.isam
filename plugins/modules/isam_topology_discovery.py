#!/usr/bin/python
# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Read-only child enumeration for the semantic topology graph."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
---
module: isam_topology_discovery
short_description: Enumerate direct children of one ISAM object for recursive refresh
description:
  - Performs one fresh, read-only child enumeration for a single direct-neighbor
    relation in the semantic topology graph.
  - This module never writes configuration; check mode therefore enumerates like a normal run.
  - The ISAM has no scoped "list children of X" command for most of these
    relations, so enumeration reads the smallest whole source that contains the
     children (device-wide ONT index, transceiver inventory, IHUB port inventory or interface stack,
    family-wide ONT, equipment or interface configuration) and filters by the
    parent identity. The true breadth is recorded in C(read_scope); this is the
    documented enumeration method, not a hidden widening of a scoped request.
  - A successful empty result confirms that the requested relation has no
    children within the enumerated source. An unsupported or failed enumeration
    is reported as such and must not be interpreted as an empty child list.
  - The returned record is evidence for one relation only. Recursive coverage
    requires successful fresh evidence for every required relation in the
    selected subtree, assembled by the caller.
  - With I(requests), several relations are enumerated in one call. Each distinct
    source command is read once and every request is enumerated from that reply,
    with the same rules as a single call (C(discoveries), one record per request,
    in request order). A refresh round of one card (bridge ports of every line)
    then costs one read of the interface stack instead of one per line.
version_added: "1.0.0"
author: Jan Kühnemund (@jahknem)
options:
  kind:
    description:
      - Parent object kind in the semantic topology graph.
      - Required unless I(requests) is given; mutually exclusive with it.
    type: str
    choices: [msan, rack, shelf, pon, ont, ont_slot, card, applique, uni, xdsl_line, ethernet_port, bonding_group, lag,
              bridge_port]
  identity:
    description:
      - Canonical identity of the parent object.
      - For C(kind=bridge_port), use the encoding C(<port kind>:<port identity>),
        for example C(lag:1/1/8/1), C(xdsl_line:1/1/3/1) or C(uni:1/1/5/1/3/1/1).
      - Required unless I(requests) is given.
    type: str
  child_kind:
    description:
      - Direct child kind to enumerate.
      - Required unless I(requests) is given.
    type: str
    choices: [rack, shelf, card, applique, ont, ont_slot, uni, pon, xdsl_line, ethernet_port, cage, bonding_group, lag,
              channel_pair, transceiver, bridge_port, vlan_port, uplink]
  requests:
    description:
      - Several enumerations in one call, each with I(kind), I(identity) and
        I(child_kind) as above. Every distinct source command is read once.
      - An invalid parent or relation in any request fails the call before any read.
    type: list
    elements: dict
    suboptions:
      kind:
        description: Parent object kind.
        type: str
        required: true
        choices: [msan, rack, shelf, pon, ont, ont_slot, card, applique, uni, xdsl_line, ethernet_port, bonding_group,
                  lag, bridge_port]
      identity:
        description: Canonical identity of the parent object (see I(identity)).
        type: str
        required: true
      child_kind:
        description: Direct child kind to enumerate.
        type: str
        required: true
        choices: [rack, shelf, card, applique, ont, ont_slot, uni, pon, xdsl_line, ethernet_port, cage, bonding_group,
                  lag, channel_pair, transceiver, bridge_port, vlan_port, uplink]
      planned_type:
        description: As I(planned_type), for this request (overrides the top-level I(planned_type)).
        type: str
        version_added: "1.2.0"
  planned_type:
    description:
      - For C(kind=card), the planned type of the card (for example C(fglt-b)). It is the rule input for
        probing its ports with I(enumeration) C(probed) or C(auto). Without it the ports of the card are
        read from the whole source.
    type: str
    version_added: "1.2.0"
  enumeration:
    description:
      - How the child relations are enumerated (see C(docs/probed-enumeration.md) in the collection).
      - C(source) reads every relation from its declared source, as before.
      - C(probed) reads the relations that have a rule (the ports of a card of a known planned type, the
        UNIs of an ONT slot of type C(ethernet)) by probing every expected child with its own read
        (C(show interface port <port>)). The relation is C(ok) only when every expected child is
        confirmed. Its record then has C(read_scope=probed), C(bound=rule) and C(discovery_version=2),
        because the upper bound of the children comes from the rule, not from the device. An expected
        child not confirmed makes the relation an error (C(expected_child_missing), C(unconfirmed)).
      - C(auto) probes like C(probed). A relation left unconfirmed then reads its whole source (with
        I(allow_broad_read)).
      - At most 64 single-instance reads per call when probing is on, the scoped reads first as with
        C(source). Relations that do not fit read their whole source.
    type: str
    choices: [source, auto, probed]
    default: source
    version_added: "1.2.0"
  allow_broad_read:
    description:
      - Explicitly permit the device/family-wide enumeration source declared
        for this relation. Without permission, returns unsupported without
        issuing enumeration commands. Merely requesting a scoped root does not
        authorize reading its siblings' configuration.
      - Not needed for a scoped source, which reads only the parent itself (the bridge
        port of a UNI and that bridge port's VLAN ports, up to 32 UNIs per call).
    type: bool
    default: false
"""

EXAMPLES = """
- name: Enumerate the ONTs configured on one PON
  nokia.isam.isam_topology_discovery:
    kind: pon
    identity: 1/1/5/10
    child_kind: ont
    allow_broad_read: true
  register: pon_children

- name: Enumerate the slots of one ONT
  nokia.isam.isam_topology_discovery:
    kind: ont
    identity: 1/1/5/10/1
    child_kind: ont_slot
    allow_broad_read: true
  register: ont_children

- name: Enumerate the UNIs of one ONT slot
  nokia.isam.isam_topology_discovery:
    kind: ont_slot
    identity: 1/1/5/10/1/1
    child_kind: uni
    allow_broad_read: true
  register: slot_children

- name: Enumerate the PON ports of one linecard
  nokia.isam.isam_topology_discovery:
    kind: card
    identity: lt:1/1/5
    child_kind: pon
    allow_broad_read: true
  register: card_children

- name: Enumerate the transceiver cages of one controller card
  nokia.isam.isam_topology_discovery:
    kind: card
    identity: nt-a
    child_kind: transceiver
    allow_broad_read: true
  register: nt_cages

- name: Enumerate the bridge port of one UNI
  nokia.isam.isam_topology_discovery:
    kind: uni
    identity: 1/1/5/1/3/1/1
    child_kind: bridge_port
    allow_broad_read: true
  register: uni_bridge

- name: Enumerate the IHUB optical ports of one controller card
  nokia.isam.isam_topology_discovery:
    kind: card
    identity: nt-a
    child_kind: uplink
    allow_broad_read: true
  register: nt_ports

- name: Enumerate the bridge ports of two lines with one read of the interface stack
  nokia.isam.isam_topology_discovery:
    requests:
      - {kind: xdsl_line, identity: 1/1/3/1, child_kind: bridge_port}
      - {kind: xdsl_line, identity: 1/1/3/2, child_kind: bridge_port}
    allow_broad_read: true
  register: line_bridges

- name: Enumerate the VLAN ports of one bridge port
  nokia.isam.isam_topology_discovery:
    kind: bridge_port
    identity: lag:1/1/8/1
    child_kind: vlan_port
    allow_broad_read: true
  register: lag_vlans
"""

RETURN = """
discoveries:
  description: With I(requests), one enumeration result per request, in request order, each shaped like C(discovery).
  returned: when I(requests) is given
  type: list
  elements: dict
discovery:
  description: One direct-neighbor enumeration result.
  returned: without I(requests)
  type: dict
  contains:
    schema_version:
      description: Topology graph schema version.
      type: int
    discovery_version:
      description: Discovery result contract version (2 for probed records, else 1).
      type: int
    parent:
      description: Graph node key of the parent.
      type: str
    child_kind:
      description: Direct child kind enumerated.
      type: str
    status:
      description: C(ok), C(unsupported) or C(error).
      type: str
    children:
      description: Sorted child identities; empty only when status is C(ok).
      type: list
      elements: str
    command:
      description: The read command used, when status is C(ok).
      type: str
    read_scope:
      description: True breadth of the enumeration source (C(device), C(family), C(scoped) or C(probed)).
      type: str
    collected_at:
      description: UTC timestamp of the enumeration.
      type: str
    error:
      description:
        - Failure reason when status is not C(ok), a stable token such as
          C(broad_enumeration_requires_allow_broad_read).
        - For a failed read, the error class (C(timeout), C(connection_error) or C(device_error))
          and the exception type, for example C(connection_error (ConnectionError)); raw
          device or exception text is never returned.
      type: str
    source:
      description: Evidence source.
      type: str
    bound:
      description: C(rule) on a probed record, the upper bound of the children comes from the rule.
      type: str
      version_added: "1.2.0"
    unconfirmed:
      description: On a failed probed record, the expected children no read confirmed.
      type: list
      elements: str
      version_added: "1.2.0"
    rule_drift:
      description: >-
        When a whole-source read found another number of children than the rule expects
        (C(expected), C(found)). Only present when there is one.
      type: dict
      version_added: "1.2.0"
changed:
  description: Always false; this module only reads.
  returned: always
  type: bool
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base import (
    get_resource_connection,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import _validate_parent
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.source_reads import (
    CHILD_KINDS,
    KINDS,
    _key,
    enumerate_request,
    plan_round,
    prepare,
    rule_reader,
)


def main():
    module = AnsibleModule(
        argument_spec=dict(
            kind=dict(type="str", choices=KINDS),
            identity=dict(type="str"),
            allow_broad_read=dict(type="bool", default=False),
            child_kind=dict(type="str", choices=CHILD_KINDS),
            requests=dict(type="list", elements="dict", options=dict(
                kind=dict(type="str", required=True, choices=KINDS),
                identity=dict(type="str", required=True),
                child_kind=dict(type="str", required=True, choices=CHILD_KINDS),
                planned_type=dict(type="str"),
            )),
            planned_type=dict(type="str"),
            enumeration=dict(type="str", choices=["source", "auto", "probed"], default="source"),
        ),
        required_one_of=[["kind", "requests"]],
        mutually_exclusive=[["kind", "requests"], ["identity", "requests"], ["child_kind", "requests"]],
        required_together=[["kind", "identity", "child_kind"]],
        supports_check_mode=True,
    )
    params = module.params
    batch = params["requests"] is not None
    wanted = params["requests"] if batch else [
        {"kind": params["kind"], "identity": params["identity"], "child_kind": params["child_kind"],
         "planned_type": params["planned_type"]}]
    enumeration = params["enumeration"]
    # The planned type of a card is the rule input for its ports; without one, no rule. The
    # top-level planned_type applies to every card request that names none.
    planned = {}
    for item in wanted:
        card_type = item.get("planned_type") or params["planned_type"]
        if item["kind"] != "card" or not card_type:
            continue
        if planned.setdefault(item["identity"], card_type) != card_type:
            module.fail_json(msg="conflicting planned_type for card %s" % item["identity"], changed=False)

    # Read-only: enumeration never changes the device, so check mode reads like a normal run.
    connections = []

    def connection():
        if not connections:
            connections.append(get_resource_connection(module))
        return connections[0]

    sources = {}
    try:
        for item in wanted:
            _validate_parent(item["kind"], item["identity"])
        triples = [(item["kind"], item["identity"], item["child_kind"]) for item in wanted]
        # A request's parent and relation are checked before any read (as before).
        for triple in triples:
            prepare(*triple)
        rule_for = rule_reader(sources, connection, enumeration, planned)
        scoped, rules, probed = plan_round(triples, sources, enumeration, rule_for)
        prepared = []
        for triple in triples:
            key = _key(triple)
            prepared.append(prepare(*triple, scoped=scoped, rule=rules.get(key), probe=key in probed,
                                    fallback=enumeration == "auto"))
    except UnknownIdentity as exc:
        module.fail_json(msg=str(exc), changed=False)

    try:
        discoveries = [enumerate_request(sources, connection, request, params["allow_broad_read"]) for request in prepared]
    except UnknownIdentity as exc:
        module.fail_json(msg=str(exc), changed=False)
    if batch:
        module.exit_json(changed=False, discoveries=discoveries)
    module.exit_json(changed=False, discovery=discoveries[0])


if __name__ == "__main__":
    main()
