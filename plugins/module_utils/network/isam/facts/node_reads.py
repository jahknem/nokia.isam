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

# Every node of 'info configure equipment ont flat' (equipment_onts). Read-only on ISAM-HOST-01
# (2026-11-29): the six node replies hold exactly the whole reply's 3847 lines, each only its
# own; 'slot' alone is 9.9 s of the whole read's 64.7 s.
EQUIPMENT_ONT_NODES = ("interface", "slot", "sw-ctrl", "loop", "pm-collect", "gis")

NODE_READS = {
    "isam_equipment": dict((node, "info configure equipment %s flat" % node) for node in EQUIPMENT_NODES),
    "equipment_onts": dict((node, "info configure equipment ont %s flat" % node) for node in EQUIPMENT_ONT_NODES),
}

# family -> {section of the family's facts: the CLI node whose read holds it}. This is what a
# caller may ask for with 'sections' (isam_equipment state=gathered, isam_read 'section'
# without ids): every instance of that section, reading only its node.
SECTION_NODES = {
    "isam_equipment": {
        "shelves": "shelf", "slots": "slot", "appliques": "applique", "protection_groups": "protection-group",
        "diagnostics_sfp": "diagnostics sfp", "protection_elements": "protection-element", "racks": "rack",
        "external_link_assigns": "external-link-assign", "external_link_hosts": "external-link-host",
        "envbox": "envbox", "isam": "isam", "fan_tray": "fan-tray",
    },
    "equipment_onts": {
        "interfaces": "interface", "slots": "slot", "sw_ctrls": "sw-ctrl", "loops": "loop", "pm_collects": "pm-collect",
    },
}

WHOLE_READS = {
    "isam_equipment": "info configure equipment flat",
    "ethernet_onts": "info configure ethernet ont flat",
    "equipment_onts": "info configure equipment ont flat",
    # Operational subset of isam_facts (facts/operational.py, Ont_statusFacts). With a PON
    # appended it lists only that PON's ONTs (scoped_command).
    "ont_status": "show equipment ont status pon",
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


def detail_command(command):
    """The 'flat detail' form of a registry read: every instance, also one with default
    values only (topology/family_reads.py)."""
    if not command.endswith(" flat"):
        raise ValueError("not a flat read: %r" % command)
    return command + " detail"


# family -> the whole read narrowed to one instance by appending its identity.
SCOPED_READS = {"ont_status": "ont_status"}


def scoped_command(family, identity):
    """The whole read of ``family`` narrowed to one instance (for example one PON)."""
    return "%s %s" % (WHOLE_READS[SCOPED_READS[family]], identity)


def _unwrap(data):
    return data[0] if isinstance(data, tuple) else data


def section_names(family):
    """The sections of a node-read family that can be asked for by name; () for others."""
    return tuple(SECTION_NODES.get(family, ()))


def resolve_sections(family, requested):
    """The sections a ``sections`` selection names, in registry order, or None for all.

    Same idiom as gather_subset / gather_network_resources of the network facts modules:
    names add, ``all`` adds every section, ``!name`` removes one; a selection of only
    exclusions starts from all. Raises ValueError for an unknown name, a family without
    named sections or a selection that is empty."""
    known = section_names(family)
    if not known:
        raise ValueError("%s has no named sections" % family)
    if not requested:
        return None
    if not isinstance(requested, (list, tuple)) or not all(isinstance(item, str) for item in requested):
        raise ValueError("sections must be a list of names")
    if "!all" in requested:
        raise ValueError("!all would select nothing; name the sections to read instead")
    names = [item[1:] if item.startswith("!") else item for item in requested]
    unknown = sorted(set(name for name in names if name != "all" and name not in known))
    if unknown:
        raise ValueError("unknown %s section(s): %s (known: all, %s; exclude with !name)"
                         % (family, ", ".join(unknown), ", ".join(known)))
    chosen = set()
    positive = [item for item in requested if not item.startswith("!")]
    chosen = set(known) if (not positive or "all" in positive) else set(positive)
    chosen -= set(item[1:] for item in requested if item.startswith("!"))
    if not chosen:
        raise ValueError("the sections selection %s names no section" % list(requested))
    return [name for name in known if name in chosen]


def check_sections_option(module, family):
    """Fail the module when its ``sections`` option is invalid: only with state gathered (a
    write state compares against the whole family) and only a valid selection."""
    if not module.params.get("sections"):
        return
    if module.params.get("state") != "gathered":
        module.fail_json(msg="sections is only valid with state=gathered: a write state compares against the whole resource")
    try:
        resolve_sections(family, module.params["sections"])
    except ValueError as exc:
        module.fail_json(msg=str(exc))


def read_nodes(connection, family, sections=None):
    """The family from its nodes, joined in registry order; the family's whole read if any
    node read fails (for example a release without one of the nodes), so the result never
    loses a node. With ``sections`` only the nodes of those sections are read; the fallback
    then returns more than was asked for, and the caller keeps only what it asked for."""
    nodes = list(NODE_READS[family])
    if sections is not None:
        wanted = set(SECTION_NODES[family][name] for name in sections)
        nodes = [node for node in nodes if node in wanted]
    replies = []
    for node in nodes:
        try:
            reply = _unwrap(connection.get(node_command(family, node)))
        except ConnectionError:
            return connection.get(whole_command(family))
        replies.append(reply or "")
    return "\n".join(replies)
