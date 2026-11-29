# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Probed enumeration: expected children, each confirmed by its own read.

Design: docs/probed-enumeration.md. This module holds the parts without device access or
discovery wiring: which children a rule expects, the probe command of one child, and the
classification of one probe reply. Pure functions; no Ansible dependency.

A probe reply is
- "confirmed": after spinner removal and with text after the footer ignored, exactly one
  row naming the probed port and a single 'port count : 1' footer;
- "not_confirmed": one of the complete "not there" answers seen on the fleet
  (read-only, ISAM-HOST-01 and ISAM-LAB-01, 2026-11-29): 'instance does not exist',
  'invalid token', 'interface index is invalid', or a recognised empty table
  ('port count : 0');
- anything else is not understood: UnknownIdentity (the relation is an error).

"not_confirmed" is never confirmed absence. For an expected child it is a gap.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re

from .cards import CARD_TYPES
from .identity import UnknownIdentity, numeric

PROBE_COMMAND = "show interface port %s"

# Child kind -> the port-table name prefix of one child (as discovery.SOURCES port_prefix).
PORT_PREFIX = {
    "pon": "pon:",
    "xdsl_line": "xdsl-line:",
    "ethernet_port": "ethernet-line:",
    "bonding_group": "bonding:",
    "lag": "la-group:",
    "uni": "uni:",
}

# Child kinds of a card that a probe can confirm (the port kinds of the card-type rules).
CARD_PORT_KINDS = ("pon", "xdsl_line", "ethernet_port", "bonding_group", "lag")

# The only ONT slot type with a UNI rule: 'planned-card-type ethernet', one UNI per data port
# (ISAM-HOST-01: 1280 of 1280 slots, the predicted UNIs equal the flat and port-table UNIs).
UNI_SLOT_TYPES = ("ethernet",)

_NOT_THERE = re.compile(
    r"instance does not exist|invalid token|interface index is invalid", re.I)
_FOOTER = re.compile(r"(?m)^\s*port count\s*:\s*(\d+)\s*$")
_SLOT_LINE = re.compile(
    r"^configure equipment ont slot (?P<slot>\S+)\b(?P<rest>.*)$")


def probe_command(child_kind, identity):
    """The single-instance read of one child."""
    return PROBE_COMMAND % (PORT_PREFIX[child_kind] + identity)


def expected_card_ports(card, planned_type, child_kind):
    """The ports of ``child_kind`` a card of ``planned_type`` has, or None without a rule.

    None (use the whole source): not an LT card, no or an unknown planned type, a child
    kind that is not a port kind. An empty list never comes back: a count of 0 is not a
    rule that can be confirmed.
    """
    if child_kind not in CARD_PORT_KINDS or not isinstance(card, str) or not card.startswith("lt:"):
        return None
    address = card[3:]
    if not numeric(address, 3):
        return None
    rules = CARD_TYPES.get(planned_type)
    count = (rules or {}).get("children", {}).get(child_kind)
    if not count:
        return None
    return ["%s/%d" % (address, number) for number in range(1, count + 1)]


def slot_line_fields(text, slot):
    """(planned card type, data ports) from the flat lines of one ONT slot, or None.

    ``text``: flat 'info configure equipment ont slot' output (the whole node or one slot).
    Only the line of ``slot`` is used; None when it is missing or has no data port count.
    """
    if not isinstance(text, str):
        return None
    for raw in text.splitlines():
        match = _SLOT_LINE.match(raw.strip())
        if not match or match.group("slot") != slot:
            continue
        tokens = match.group("rest").split()
        fields = dict(zip(tokens[0::2], tokens[1::2]))
        planned = fields.get("planned-card-type")
        ports = fields.get("plndnumdataports")
        if planned and ports and ports.isdigit():
            return planned, int(ports)
        return None
    return None


def expected_unis(slot, planned_card_type, data_ports):
    """The UNIs of an ONT slot, or None without a rule (other slot types, no data port)."""
    if not numeric(slot, 6) or planned_card_type not in UNI_SLOT_TYPES:
        return None
    if not isinstance(data_ports, int) or isinstance(data_ports, bool) or data_ports < 1:
        return None
    return ["%s/%d" % (slot, number) for number in range(1, data_ports + 1)]


def _despin(text):
    from .discovery import _despin as despin
    return despin(text)


def classify(child_kind, identity, reply):
    """"confirmed" or "not_confirmed" for one probe reply; raises UnknownIdentity when
    the reply is not understood. ``reply`` is the reply text, or the text of the
    exception the read raised."""
    if not isinstance(reply, str) or not reply.strip():
        raise UnknownIdentity("Probe reply is blank")
    text = _despin(reply)
    footers = list(_FOOTER.finditer(text))
    if not footers:
        if _NOT_THERE.search(text):
            return "not_confirmed"
        raise UnknownIdentity("Probe reply is not understood")
    if len(footers) != 1:
        raise UnknownIdentity("Probe reply has more than one count footer")
    footer = footers[0]
    if not any("port" in line and "|" in line for line in text[:footer.start()].splitlines()):
        raise UnknownIdentity("Probe reply has no recognized port table header")
    from ansible_collections.nokia.isam.plugins.module_utils.tables import parse_status_table

    # Text after the footer (asynchronous alarm messages, the prompt) is not the table.
    rows = parse_status_table(text[:footer.end()])
    count = int(footer.group(1))
    if count != len(rows):
        raise UnknownIdentity("Probe reply count does not match its rows")
    if count == 0:
        return "not_confirmed"
    if count != 1:
        raise UnknownIdentity("Probe reply lists more than one port")
    if rows[0].get("port") != PORT_PREFIX[child_kind] + identity:
        raise UnknownIdentity("Probe reply names another port")
    return "confirmed"
