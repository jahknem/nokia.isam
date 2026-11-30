# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Reading discovery sources: one reply per command per run, shared by every request.

Used by isam_topology_discovery (one call, several requests) and isam_refresh (one
whole refresh). ``sources`` caches each command's reply for the caller's run, so a
device-wide table (``show interface stack``) is read once however many parents are
enumerated from it.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts_base import (
    _dependency_gap,
    _is_absent_error,
    _is_instance_absent,
    _is_unsupported_node,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.read_outcomes import error_class
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import (
    adapter_for,
    combine_flat_replies,
    probed_adapter,
    _validate_parent,
    enumerate_children,
    parse_ont_slots,
    parse_ont_status,
    result,
    utc_now,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import (
    UnknownIdentity,
    decode,
)


def read_scoped(connection, command):
    """Return (response, status) of a single-instance source: 'ok', 'none' (the device
    says the instance does not exist: no children), 'dependency' (a missing lower
    interface: unknown) or 'unsupported'."""
    try:
        response = connection.get(command)
    except Exception as exc:
        response = str(exc)
        if not (_is_unsupported_node(response) or _is_absent_error(response)):
            raise
    if _is_unsupported_node(response):
        return "", "unsupported"
    if _dependency_gap(response):
        return "", "dependency"
    if _is_instance_absent(response):
        return "", "none"
    return response, "ok"


def read_source(connection, command):
    """Return (response, status). status is 'ok', 'unsupported' or 'absent'.

    A device/family-wide enumeration source that answers 'invalid token' is
    unsupported, NOT an empty child list. An absent-instance error likewise must
    not be reported as confirmed absence of children. Only a clean reply (even a
    header-only table) is 'ok'.
    """
    try:
        response = connection.get(command)
    except Exception as exc:
        text = str(exc)
        if _is_unsupported_node(text):
            return "", "unsupported"
        if _is_absent_error(text):
            return "", "absent"
        raise
    if _is_unsupported_node(response):
        return "", "unsupported"
    if _is_absent_error(response):
        return "", "absent"
    # Enumeration consumes whole-source replies, not single-instance replies.
    # Keep the header so a recognized empty source is distinguishable from a
    # blank/truncated/garbled transport response.
    return response, "ok"


KINDS = ["msan", "rack", "shelf", "pon", "ont", "ont_slot", "card", "applique", "uni",
         "xdsl_line", "ethernet_port", "bonding_group", "lag", "bridge_port"]
CHILD_KINDS = ["rack", "shelf", "card", "applique", "ont", "ont_slot", "uni", "pon", "xdsl_line",
               "ethernet_port", "cage", "bonding_group", "lag", "channel_pair", "transceiver",
               "bridge_port", "vlan_port", "uplink"]


def scoped_allowed(requests, repeated=()):
    """Whether the scoped sources are cheaper for this set of (kind, identity, child kind)
    requests: at most SCOPED_MAX_PARENTS scoped reads, one per distinct UNI or PON address
    and a source's 'reads' per ONT (discovery.SCOPED_SOURCES).

    ``repeated``: (kind, child kind) pairs whose scoped reads the caller makes anyway later in
    the same run, with the same command, through a reply cache (refresh_run: the bridge-port
    configuration reads). They cost nothing extra, so they do not count -- for at most
    REPEATED_MAX_PARENTS of them: a UNI without a bridge port costs its scoped read with no
    configuration read to share it, so beyond that the usual limit applies to all."""
    return scoped_reads(requests, free_repeated(requests, repeated)) <= _scoped_limit()


def free_repeated(requests, repeated):
    """``repeated``, or () when more than REPEATED_MAX_PARENTS of these requests' scoped reads
    would count as free (see scoped_allowed)."""
    if repeated and scoped_reads(requests) - scoped_reads(requests, repeated) > REPEATED_MAX_PARENTS:
        return ()
    return repeated


# The scoped reads of a round that count as free because the run repeats them (scoped_allowed).
# A UNI without a bridge port gets no bridges.port read, so its scoped read is extra (about
# 0.17 s): at most this many keep the worst case near 44 s, against the device-wide stack the
# scoped reads replace (69 s on ISAM-HOST-01, card refresh of 149 UNIs, every one with a bridge
# port).
REPEATED_MAX_PARENTS = 256


def _scoped_limit():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SCOPED_MAX_PARENTS
    return SCOPED_MAX_PARENTS


def scoped_reads(requests, repeated=()):
    """The single-instance reads the scoped sources would cost for these requests, without
    those of ``repeated`` (see scoped_allowed)."""
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SCOPED_SOURCES

    addresses = {}
    for kind, identity, child_kind in requests:
        source = SCOPED_SOURCES.get((kind, child_kind))
        if source is None or (kind, child_kind) in repeated:
            continue
        if kind == "bridge_port":
            port_kind, address = decode("bridge_port", identity)[1] if isinstance(identity, str) else tuple(identity)
            if port_kind != "uni":
                continue
            identity = address
        key = (kind if kind == "ont" else "address", identity)
        addresses[key] = max(addresses.get(key, 0), int(source.get("reads", 1)))
    return sum(addresses.values())


# Single-instance reads one round may spend when probing is on (docs/probed-enumeration.md):
# the scoped reads, planned exactly as with probing off, then the probes.
PROBE_BUDGET = 64

ENUMERATIONS = ("source", "auto", "probed")


def prepare(kind, identity, child_kind, scoped=True, rule=None, probe=False, fallback=False):
    """(kind, parent identity, child kind, adapter) of one request; raises UnknownIdentity.

    ``scoped``: use a scoped source where one applies (see scoped_allowed).
    ``rule``: the children a rule expects (topology/probes.py), or None. With ``probe``
    the relation is read by probing them; otherwise a whole-source result is compared with
    the rule (rule_drift). ``fallback``: a probed relation left unconfirmed reads its
    whole source (enumeration 'auto').

    A bridge-port parent is given as "<port kind>:<port identity>" (module parameter)
    or as the (port kind, port identity) pair the planner uses.
    """
    if kind == "bridge_port" and isinstance(identity, (list, tuple)):
        identity = "%s:%s" % tuple(identity)
    _validate_parent(kind, identity)
    if kind == "bridge_port":
        identity = decode("bridge_port", identity)[1]
    adapter = dict(adapter_for(kind, child_kind, identity if scoped else None))
    if probe:
        if not rule:
            raise UnknownIdentity("A probed relation needs the children its rule expects")
        whole = adapter
        adapter = dict(probed_adapter(kind, child_kind) or {})
        if not adapter:
            raise UnknownIdentity("No probed source for %s -> %s" % (kind, child_kind))
        if fallback:
            adapter["fallback"] = whole
    if rule:
        adapter["rule"] = list(rule)
    return kind, identity, child_kind, adapter


def plan_round(requests, sources, enumeration, rule_for, repeated=()):
    """The plan of one discovery round: (scoped, {(kind, identity, child kind): rule}).

    ``scoped`` is exactly the decision with probing off (scoped_allowed, with ``repeated``). With enumeration
    'auto' or 'probed', the relations to probe are the ones with a rule (``rule_for(kind,
    identity, child_kind)`` returns the expected children, or None) whose whole source is
    not already in ``sources``, smallest first, within PROBE_BUDGET reads less the scoped
    reads, all relations of one whole source or none of them. Every relation with a rule is
    in ``rules`` (for rule_drift); ``probed`` names the ones to probe.
    """
    triples = [(r[0], r[1], r[2]) for r in requests]
    scoped = scoped_allowed(triples, repeated)
    rules, probed = {}, set()
    slot_reads_before = getattr(rule_for, "slot_reads", 0)
    for triple in triples:
        rule = rule_for(*triple)
        if rule:
            rules[_key(triple)] = rule
    if enumeration == "source" or not rules:
        return scoped, rules, probed
    used = scoped_reads(triples, free_repeated(triples, repeated)) if scoped else 0
    # The slot-line reads this round made to find its UNI rules are reads of the budget too.
    budget = PROBE_BUDGET - used - (getattr(rule_for, "slot_reads", 0) - slot_reads_before)
    # Relations are probed per whole source, all or none: if one relation of a source must
    # read the whole source anyway, that read serves every relation of it, and probing the
    # others is wasted (ISAM-HOST-01 card refresh: 64 UNIs probed, then 'ethernet ont flat' read
    # for the rest). Whole sources go smallest total first.
    groups = {}
    for triple in triples:
        key = _key(triple)
        rule = rules.get(key)
        if not rule:
            continue
        whole = adapter_for(triple[0], triple[2])
        commands = tuple(whole.get("commands") or (whole["command"],))
        if any(command in sources for command in commands):
            continue  # the whole source is already read this run: reuse it
        groups.setdefault(commands, []).append((key, len(rule)))
    for _total, _commands, members in sorted((sum(cost for _k, cost in members), commands, members)
                                             for commands, members in groups.items()):
        if _total <= budget:
            probed.update(key for key, _cost in members)
            budget -= _total
    return scoped, rules, probed


SLOT_LINE_COMMAND = "info configure equipment ont slot %s flat detail"


def rule_reader(sources, connection, enumeration, planned_types):
    """``rule_for(kind, identity, child_kind)`` -> the expected children, or None.

    ``planned_types``: card -> planned type (the refresh context, or the module's request).
    An ONT slot's line comes from the run's 'equipment ont slot' node read when it is in
    ``sources``; with probing on, otherwise from a slot-line read (cached in ``sources``).
    A missing, unreadable or incomplete slot line is no rule.
    """
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.node_reads import node_command
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.probes import (
        expected_card_ports,
        expected_unis,
        slot_line_fields,
    )

    def text_of(command):
        cached = sources.get(command)
        return cached[0] if isinstance(cached, tuple) and cached[1] == "ok" else None

    def rule_for(kind, identity, child_kind):
        if kind == "card":
            return expected_card_ports(identity, (planned_types or {}).get(identity), child_kind)
        if (kind, child_kind) != ("ont_slot", "uni"):
            return None
        fields = slot_line_fields(text_of(node_command("equipment_onts", "slot")), identity)
        if fields is None and enumeration != "source":
            command = SLOT_LINE_COMMAND % identity
            if command not in sources:
                # Slot-line reads count against the round's budget (plan_round); past it a
                # slot has no rule and its UNIs come from the whole source.
                if rule_for.slot_reads >= PROBE_BUDGET:
                    return None
                rule_for.slot_reads += 1
                try:
                    sources[command] = (connection().get(command), "ok", utc_now())
                except Exception as exc:
                    sources[command] = exc
            fields = slot_line_fields(text_of(command), identity)
        return expected_unis(identity, *fields) if fields else None

    rule_for.slot_reads = 0
    return rule_for


def _key(triple):
    kind, identity, child_kind = triple
    return kind, identity if isinstance(identity, str) else tuple(identity), child_kind


def enumerate_ont_slot_scan(sources, connection, kind, identity, child_kind, adapter):
    """The record of one ONT's slots, read slot by slot over the documented range.

    Not read_scoped: there "instance does not exist" means no children for the whole
    parent; here it is the absence of one slot. Present: the slot's own line and the
    terminator (trailing alarm messages dropped). Absent: the explicit error, or a complete
    reply with the header only ('flat detail' prints every existing slot). Anything else
    (a rejection, a transport error, an unrecognised reply) makes the relation an error.
    """
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts_base import _strip_echo
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import (
        ONT_SLOT_RANGE,
        _FLAT_TERMINATOR,
        _despin,
    )
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.family_reads import (
        without_trailing_alarms,
    )

    def failed(error):
        return result(kind, identity, child_kind, "error", command=adapter["command"], read_scope="scoped",
                      error=error)

    present, stamps = [], []
    for number in ONT_SLOT_RANGE:
        slot = "%s/%d" % (identity, number)
        command = "info configure equipment ont slot %s flat detail" % slot
        if command not in sources:
            try:
                sources[command] = (connection().get(command), "ok", utc_now())
            except Exception as exc:  # the device's answer may arrive as an exception text
                sources[command] = exc
        cached = sources[command]
        text = str(cached) if isinstance(cached, Exception) else cached[0]
        stamps.append(utc_now() if isinstance(cached, Exception) else cached[2])
        if _is_instance_absent(text) and not _dependency_gap(text):
            continue
        if _is_unsupported_node(text):
            return failed("enumeration_source_unsupported")
        if isinstance(cached, Exception):
            return failed("%s (%s)" % (error_class(cached), type(cached).__name__))
        lines = without_trailing_alarms(line.strip() for line in _strip_echo(command, _despin(text).splitlines())
                                        if line.strip())
        prefix = "configure equipment ont slot %s" % slot
        body = [line for line in lines if not line.startswith(("#", "echo "))]
        if not lines or not _FLAT_TERMINATOR.fullmatch(lines[-1]):
            return failed("source_not_understood")
        if not body:
            continue  # header only: 'flat detail' prints every existing slot, so none here
        if any(line != prefix and not line.startswith(prefix + " ") for line in body):
            return failed("source_not_understood")
        present.append(slot)
    return result(kind, identity, child_kind, "ok", present, command=adapter["command"],
                  collected_at=min(stamps), read_scope="scoped")


def enumerate_probed(sources, connection, kind, identity, child_kind, adapter):
    """The record of one probed relation: every expected child read on its own."""
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.probes import (
        classify,
        probe_command,
    )
    confirmed, unconfirmed, stamps = [], [], []
    for child in adapter["rule"]:
        command = probe_command(child_kind, child)
        if command not in sources:
            try:
                sources[command] = (connection().get(command), "ok", utc_now())
            except Exception as exc:  # the device's answer may arrive as an exception text
                sources[command] = exc
        cached = sources[command]
        if isinstance(cached, Exception):
            text, stamp = str(cached), utc_now()
        else:
            text, stamp = cached[0], cached[2]
        try:
            outcome = classify(child_kind, child, text)
        except UnknownIdentity:
            error = ("%s (%s)" % (error_class(cached), type(cached).__name__) if isinstance(cached, Exception)
                     else "source_not_understood")
            return result(kind, identity, child_kind, "error", command=adapter["command"], read_scope="probed",
                          error=error)
        stamps.append(stamp)
        (confirmed if outcome == "confirmed" else unconfirmed).append(child)
    if unconfirmed:
        return result(kind, identity, child_kind, "error", command=adapter["command"], read_scope="probed",
                      error="expected_child_missing", unconfirmed=unconfirmed)
    return result(kind, identity, child_kind, "ok", confirmed, command=adapter["command"],
                  collected_at=min(stamps), read_scope="probed", bound="rule")


def enumerate_request(sources, connection, request, allow_broad_read):
    """The discovery record of one prepared request.

    ``sources`` caches each command's reply for this call: (response, status, read at)
    or the exception its read raised, so every request on one source sees the same reply
    and the source is read once. A record's ``collected_at`` is the time the source was
    read, not the time it was parsed. Raises UnknownIdentity for a source not understood.
    """
    kind, identity, child_kind, adapter = request
    if adapter.get("kind") == "ont_slot_scan":
        return enumerate_ont_slot_scan(sources, connection, kind, identity, child_kind, adapter)
    if adapter.get("read_scope") == "probed":
        found = enumerate_probed(sources, connection, kind, identity, child_kind, adapter)
        whole = adapter.get("fallback")
        if found.get("error") == "expected_child_missing" and whole is not None and (
                allow_broad_read or whole["read_scope"] not in ("device", "family")):
            # enumeration 'auto': the unconfirmed relation reads its whole source; the
            # record is that read's (scope, command, time), compared with the rule.
            return enumerate_request(sources, connection,
                                     (kind, identity, child_kind, dict(whole, rule=adapter["rule"])),
                                     allow_broad_read)
        return found
    found = _enumerate_source(sources, connection, request, allow_broad_read)
    rule = adapter.get("rule")
    if rule and found["status"] == "ok" and set(found["children"]) != set(rule):
        found["rule_drift"] = {"expected": len(rule), "found": len(found["children"])}
    return found


def _enumerate_source(sources, connection, request, allow_broad_read):
    """The record of one relation read from its declared (whole or scoped) source."""
    kind, identity, child_kind, adapter = request
    command, read_scope = adapter["command"], adapter["read_scope"]
    if read_scope in ("device", "family") and not allow_broad_read:
        return result(kind, identity, child_kind, "unsupported", command=command, read_scope=read_scope,
                      error="broad_enumeration_requires_allow_broad_read")
    reader = read_scoped if read_scope == "scoped" else read_source
    for part in adapter.get("commands") or (command,):
        if part not in sources:
            try:
                response, status = reader(connection(), part)
                sources[part] = (response, status, utc_now())
            except Exception as exc:
                sources[part] = exc
    if "commands" in adapter:
        # Several node reads (discovery.combine_flat_replies): an error or a non-ok part
        # stands for the whole source; collected_at is the oldest part's read time.
        parts = [sources[part] for part in adapter["commands"]]
        failed = [part for part in parts if isinstance(part, Exception)]
        not_ok = [part for part in parts if not isinstance(part, Exception) and part[1] != "ok"]
        read = failed[0] if failed else not_ok[0] if not_ok else (
            combine_flat_replies([part[0] for part in parts]), "ok", min(part[2] for part in parts))
    else:
        read = sources[command]
    if isinstance(read, Exception):
        # The exception text may echo device output (configuration); report only a
        # stable error class and the exception type, as ihub_config does.
        return result(kind, identity, child_kind, "error", command=command, read_scope=read_scope,
                      error="%s (%s)" % (error_class(read), type(read).__name__))
    response, read_status, read_at = read
    if read_status == "none":
        # A scoped single-instance read: the device says the instance does not exist.
        return result(kind, identity, child_kind, "ok", [], command=command, collected_at=read_at,
                      read_scope=read_scope)
    if read_status != "ok":
        return result(kind, identity, child_kind, "unsupported", command=command, collected_at=read_at,
                      read_scope=read_scope, error="enumeration_source_%s" % read_status)
    try:
        if (kind, child_kind) == ("pon", "ont"):
            found = parse_ont_status(response, identity, command, read_scope)
        elif (kind, child_kind) == ("ont", "ont_slot"):
            found = parse_ont_slots(response, identity)
        else:
            found = enumerate_children(kind, identity, child_kind, response,
                                       scoped=read_scope == "scoped")
        found["collected_at"] = read_at
        return found
    except UnknownIdentity:
        raise
    except Exception as exc:
        return result(kind, identity, child_kind, "error", command=command, read_scope=read_scope,
                      error="%s (%s)" % (error_class(exc), type(exc).__name__))
