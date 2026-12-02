# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Family reads for a refresh: one ``flat detail`` read instead of many targeted reads.

A refresh of a card needs a section for every port of the card. For some sections the
whole family, read once with ``flat detail``, costs a fraction of one targeted read per
port; for others (QoS interfaces) the family is so large that targeted reads win. The
choice is data (FAMILY_READS), from read-only measurements, not a constant in code.

Proof stays the core read contract's (docs/targeted-read-contract.md):

- present: the family's own parser returns the instance from the reply;
- confirmed absent: the reply is complete (it ends with the device's terminal
  delimiter) and no line of it names the instance at its position -- ``flat detail``
  prints a line for every existing instance, also one with default values only;
- otherwise unverified: a line names the instance but the parser did not return it,
  the reply is incomplete, or the section answers the same whether it is set or not
  (targeted.ABSENCE_POLICY). Unverified instances are read targeted afterwards.

Absence is never taken from the parsed catalog alone: a line the parser does not
recognize would make an existing instance vanish from it.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.node_reads import (
    detail_command,
    node_command,
    whole_command,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import TARGETED_GATHER, absence_policy

# Measured read-only 2026-11-27: lab ISAM-LAB-01 (NDLT-F card lt:1/1/3, 48 lines) and
# one production MSAN with eight LT cards. Targeted: ~0.3-0.9 s per id (flat, plus flat
# detail for a default-only instance). Family flat detail, production: pae port 2.1 s
# (17 KB), efm-oam interface 1.5 s (20 KB), xdsl imp-noise-sensor 2.4 s (59 KB, both
# ends), l2cp user-port and pppoe-client interface 0.9 s (header only), interface port
# 13.5 s (210 KB); qos interface 98.5 s (1 MB, targeted stays cheaper). The interface
# port figure was a smaller MSAN: on ISAM-HOST-01 (1280 ONTs) the same read took 88 s, see
# the entry. min_ids: from how many instances of one refresh the family read is cheaper.
FAMILY_READS = {
    ("isam_system_security", "pae.ports"): {
        "command": "info configure system security pae port flat detail",
        "prefix": "configure system security pae port", "min_ids": 4},
    ("efm_oam_interface", "config"): {
        "command": "info configure efm-oam interface flat detail",
        "prefix": "configure efm-oam interface", "min_ids": 4},
    ("xdsl_inm", "near_end"): {
        "command": "info configure xdsl imp-noise-sensor flat detail",
        "prefix": "configure xdsl imp-noise-sensor near-end", "min_ids": 4},
    ("xdsl_inm", "far_end"): {
        "command": "info configure xdsl imp-noise-sensor flat detail",
        "prefix": "configure xdsl imp-noise-sensor far-end", "min_ids": 4},
    ("l2cp_user_port", "config"): {
        "command": "info configure l2cp user-port flat detail",
        "prefix": "configure l2cp user-port", "min_ids": 4},
    ("pppoe_client_interface", "config"): {
        "command": "info configure pppoe-client interface flat detail",
        "prefix": "configure pppoe-client interface", "min_ids": 4},
    ("interfaces", "config"): {
        # ISAM-HOST-01 2026-12-02 (AWX job, read only): 'info configure interface port
        # detail flat' took 88 s (1280 ONTs with their UNIs and VLAN ports), against
        # about 0.28 s per targeted id: break-even about 314 ids, times 1.25 as for the
        # ONT families. The 13.5 s above was a smaller MSAN; a full PON (17 ONTs, 101
        # interface ids) stays targeted.
        "command": "info configure interface port detail flat",
        "prefix": "configure interface port", "min_ids": 400},
}

# The ONT families. Measured read-only on ISAM-HOST-01 (FX-8, 1281 ONTs, 1280 UNIs) 2026-11-29:
# each 'flat detail' family read names every instance (1281 of 1281 ONTs, 1280 of 1280
# UNIs, none extra) and ends with the terminator. A targeted read costs about 0.28 s per
# id through the connection (card refresh, 5961 ids). min_ids is the break-even on
# ISAM-HOST-01 times 1.25: smaller MSANs have smaller family reads, so the family read only
# gets cheaper there; on a larger MSAN than ISAM-HOST-01 the threshold may be too low.
# Not here: qos interface (> 600 s, 5.2 MB) and pppoel2 statistics (251 s): targeted wins.
# Switches without attributes (targeted.ABSENCE_POLICY "silent": on, the targeted read prints
# only the header; off, "instance does not exist"). The whole read lists every enabled
# instance by its line and nothing for a disabled one, so a complete whole read proves both
# states. Live writes, ISAM-LAB-01 2026-11-30 (vlan-port:1/1/5/10/1/1/1:10, restored):
# the line appeared in 'flat' and 'flat detail' while on and disappeared when off. Whole
# read on ISAM-HOST-01: 0.07 s (pppoel2) and 0.08 s (arp-relay) with nothing enabled, against
# 577 targeted reads (~160 s each) for one card. 'lists_silent' allows the family read for
# these sections only; every other section with an absence policy stays targeted.
# pppoel2_statistics has no facts parser here (refresh_run._parsed): a port the whole read
# names stays unverified and is read targeted; every port it does not name is absent.
FAMILY_READS[("pppoel2_statistics", "config")] = {
    "command": "info configure pppoel2 statistics flat detail",
    "prefix": "configure pppoel2 statistics", "min_ids": 4, "lists_silent": True}
FAMILY_READS[("isam_arp_relay", "config")] = {
    "command": "info configure arp-relay statistics flat detail",
    "prefix": "configure arp-relay statistics", "min_ids": 4, "lists_silent": True}

# Families of the read registry (facts/node_reads.py) take their command from it.
_ONT_FAMILIES = (
    # (resource, section, flat read, seconds on ISAM-HOST-01)
    ("ani_onts", "config", "info configure ani ont tca-thresh flat", 7.3),
    ("ntp_onts", "config", "info configure ntp ont flat", 7.8),
    ("uni_onts", "config", "info configure uni ont tc-layer flat", 8.1),
    ("l2uni_onts", "performance_monitor", "info configure l2uni ont performance-monitor flat", 13.7),
    ("l2uni_onts", "tc_layer_threshold", "info configure l2uni ont tc-layer-threshold flat", 8.2),
    ("xdsl_onts", "config", "info configure xdsl ont interface flat", 8.9),
    ("ethernet_onts", "config", whole_command("ethernet_onts"), 33.7),
    ("equipment_onts", "interfaces", node_command("equipment_onts", "interface"), 68.6),
    ("equipment_onts", "slots", node_command("equipment_onts", "slot"), 9.8),
    ("equipment_onts", "loops", node_command("equipment_onts", "loop"), 7.4),
    ("equipment_onts", "pm_collects", node_command("equipment_onts", "pm-collect"), 7.2),
)
TARGETED_SECONDS = 0.28
for _resource, _section, _flat, _seconds in _ONT_FAMILIES:
    FAMILY_READS[(_resource, _section)] = {
        "command": detail_command(_flat),
        "prefix": _flat[len("info "):-len(" flat")],
        "min_ids": int(_seconds / TARGETED_SECONDS * 1.25) + 1,
    }

# The device closes every flat reply with this delimiter, also an empty one
# (topology/discovery.py, _FLAT_TERMINATOR): without it the reply may be cut short.
_TERMINATOR = re.compile(r"#-{10,}")


def family_read_for(resource, section, ids):
    """The FAMILY_READS entry to use for this read, or None (read targeted).

    Never for a section under ABSENCE_POLICY (its detail read cannot prove absence), except a
    "silent" section whose entry records, from a live write, that the whole read lists every
    enabled instance (lists_silent); never below the entry's minimum number of instances.
    """
    entry = FAMILY_READS.get((resource, section))
    if entry is None:
        return None
    policy = absence_policy(resource, section)
    if policy is not None and not (policy == "silent" and entry.get("lists_silent")):
        return None
    if not isinstance(TARGETED_GATHER.get(resource, {}).get(section), str):
        return None
    return entry if len(ids) >= int(entry["min_ids"]) else None  # type: ignore[call-overload]


# Asynchronous alarm messages the device prints into a reply (ISAM-HOST-01, after the
# terminator: '26/11/29 23:45:15 major alarm cleared for ont 1/1/7/15/14 (service
# affecting) : Received optical signal too high').
ALARM_MESSAGE = re.compile(
    r"\d{2}/\d{2}/\d{2} \d{2}:\d{2}:\d{2} (?:critical|major|minor|warning|indeterminate) alarm "
    r"(?:occurred|cleared) for .*")


def without_trailing_alarms(lines):
    """``lines`` without the device's alarm messages at their end (only there: a message
    inside a reply still makes it not understood where the caller checks every line)."""
    lines = list(lines)
    while lines and ALARM_MESSAGE.fullmatch(lines[-1].strip()):
        lines.pop()
    return lines


# Progress spinner the device draws while it builds a long reply: its frames stay in front
# of a line ('-\\|/ configure ...') once the terminal plugin removed the cursor moves.
SPINNER = re.compile(r"^[-\\|/]+ +(?=\S)", re.M)


def despin(reply):
    """The reply without spinner residue at line starts (separator lines keep theirs)."""
    return SPINNER.sub("", reply) if isinstance(reply, str) else reply


def complete(reply):
    lines = without_trailing_alarms(line.strip() for line in str(reply or "").splitlines() if line.strip())
    return bool(lines) and bool(_TERMINATOR.fullmatch(lines[-1]))


_ECHO_SPINNER = re.compile(r"[-\\|/]+\s*$")


def understood(reply, entry):
    """Whether every line of a family reply is the echo, a header or delimiter line, or a line
    of the family (entry prefix): a mangled line must never let an instance pass as absent."""
    command = entry["command"]
    lines = [line.strip() for line in str(reply or "").splitlines() if line.strip()]
    lines = without_trailing_alarms(lines)
    joined = ""
    while lines:  # the echoed command, possibly wrapped at the terminal width
        # The device draws its spinner right after the echo, on the same line ('... flat-\\|/').
        candidate = _ECHO_SPINNER.sub("", joined + lines[0]).strip()
        if candidate and command.startswith(candidate):
            joined = candidate
            lines.pop(0)
            if joined == command:
                break
        else:
            break
    prefix = entry["prefix"]
    return all(line.startswith(("#", "echo ")) or line == prefix or line.startswith(prefix + " ")
               for line in lines)


def mentioned(reply, prefix, identity):
    """Whether a line of the reply names ``identity`` at the instance position."""
    pattern = re.compile(r"^\s*%s %s(?:\s|$)" % (re.escape(prefix), re.escape(str(identity))))
    return any(pattern.match(line) for line in str(reply or "").splitlines())


def classify(reply, entry, ids, parsed_ids):
    """(returned, confirmed_absent, unverified) for ``ids`` from one family reply.

    parsed_ids: the identities the family's parser returned from the reply.
    """
    reply = despin(reply)
    whole = complete(reply) and understood(reply, entry)
    returned, absent, unverified = [], [], []
    for identity in ids:
        if str(identity) in parsed_ids:
            returned.append(identity)
        elif whole and not mentioned(reply, entry["prefix"], identity):
            absent.append(identity)
        else:
            unverified.append(identity)
    return returned, absent, unverified
