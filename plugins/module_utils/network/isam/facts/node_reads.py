# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""The device reads of a family, written down once.

Facts classes and topology discovery read the same CLI nodes. Before this registry each
of them carried its own command strings, so an improvement to one did not reach the
other: discovery kept reading 'info configure equipment flat' (every ONT's
configuration included; 72.5 s on ISAM-HOST-01) for racks, shelves, cards and appliques
after the facts had moved to the equipment nodes (8.7 s; the slot node alone 0.55 s).

- NODE_READS: family -> {CLI node: read command}, for families read node by node.
- WHOLE_READS: family -> the one command that reads the whole family (for node-read
  families: the fallback when a node read fails).

Consumers resolve commands here (node_command, whole_command) instead of spelling
them; tests/unit/modules/network/isam/test_node_reads.py fails on a raw command for a
registered family in topology discovery or the refresh family reads.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from ansible.module_utils.connection import ConnectionError

# Every node the isam_equipment template parses (a test keeps it in step with the
# parsers). The whole read additionally lists 'replan' (isam_equipment_replan) and every
# ONT (isam_equipment_onts), neither parsed by isam_equipment.
EQUIPMENT_NODES = (
    "shelf", "slot", "applique", "protection-group", "diagnostics sfp", "protection-element", "rack",
    "external-link-assign", "external-link-host", "envbox", "isam", "fan-tray",
)

NODE_READS = {
    "isam_equipment": dict((node, "info configure equipment %s flat" % node) for node in EQUIPMENT_NODES),
}

WHOLE_READS = {
    "isam_equipment": "info configure equipment flat",
    "ethernet_onts": "info configure ethernet ont flat",
    "equipment_onts": "info configure equipment ont flat",
    # Operational subset of isam_facts (facts/operational.py, Ont_serialsFacts).
    "ont_serials": "show equipment ont interface",
    # Operational subset of isam_facts (facts/operational.py, Interface_statusFacts).
    "interface_status": "show interface port",
}


def node_command(family, node):
    """The read command of one CLI node of a node-read family."""
    return NODE_READS[family][node]


def whole_command(family):
    """The command that reads the whole family at once."""
    return WHOLE_READS[family]


def _unwrap(data):
    return data[0] if isinstance(data, tuple) else data


def read_nodes(connection, family):
    """The whole family from its nodes, joined in registry order; the family's whole
    read if any node read fails (for example a release without one of the nodes), so
    the result never loses a node."""
    replies = []
    for node in NODE_READS[family]:
        try:
            reply = _unwrap(connection.get(node_command(family, node)))
        except ConnectionError:
            return connection.get(whole_command(family))
        replies.append(reply or "")
    return "\n".join(replies)
