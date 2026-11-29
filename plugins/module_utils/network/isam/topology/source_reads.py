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


def scoped_allowed(requests):
    """Whether the scoped sources are cheaper for this set of (kind, identity, child kind)
    requests: up to SCOPED_MAX_PARENTS distinct scoped parents, UNI and PON addresses
    together (discovery.SCOPED_SOURCES)."""
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import (
        SCOPED_MAX_PARENTS, SCOPED_SOURCES,
    )
    addresses = set()
    for kind, identity, child_kind in requests:
        if (kind, child_kind) in SCOPED_SOURCES:
            if kind == "bridge_port":
                port_kind, address = decode("bridge_port", identity)[1] if isinstance(identity, str) else tuple(identity)
                if port_kind != "uni":
                    continue
                identity = address
            addresses.add(identity)
    return len(addresses) <= SCOPED_MAX_PARENTS


def prepare(kind, identity, child_kind, scoped=True):
    """(kind, parent identity, child kind, adapter) of one request; raises UnknownIdentity.

    ``scoped``: use a scoped source where one applies (see scoped_allowed).

    A bridge-port parent is given as "<port kind>:<port identity>" (module parameter)
    or as the (port kind, port identity) pair the planner uses.
    """
    if kind == "bridge_port" and isinstance(identity, (list, tuple)):
        identity = "%s:%s" % tuple(identity)
    _validate_parent(kind, identity)
    if kind == "bridge_port":
        identity = decode("bridge_port", identity)[1]
    return kind, identity, child_kind, adapter_for(kind, child_kind, identity if scoped else None)


def enumerate_request(sources, connection, request, allow_broad_read):
    """The discovery record of one prepared request.

    ``sources`` caches each command's reply for this call: (response, status, read at)
    or the exception its read raised, so every request on one source sees the same reply
    and the source is read once. A record's ``collected_at`` is the time the source was
    read, not the time it was parsed. Raises UnknownIdentity for a source not understood.
    """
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
