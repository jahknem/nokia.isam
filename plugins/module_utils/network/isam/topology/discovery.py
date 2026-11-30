"""Fresh child-enumeration results for the semantic graph.

This module never executes commands.  A facts adapter supplies the response for
one collection-owned discovery command; the adapter records the command, scope,
outcome and timestamp.  A successful enumeration is evidence only for that one
direct-neighbor relation, never for the whole recursive subtree.

The ISAM has no scoped "list the children of X" command for PON->ONT or
ONT->slot.  The smallest source that contains those children is device-wide
(``show equipment ont interface``) or family-wide (``info configure equipment
ont flat``).  Discovery therefore reads that whole source and filters by the
parent identity, and records ``read_scope`` honestly so callers know the read
also touched siblings.  This is the documented enumeration method, not a hidden
fallback to a wider read than requested.

Unknown/unsupported enumeration is a gap, not an empty child list.  A successful
empty filter is different: it is confirmed absence of children for that parent
within the enumerated source.
"""

from datetime import datetime, timezone
import math
import re

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.node_reads import (
    detail_command,
    node_command,
    scoped_command,
    whole_command,
)

from . import SCHEMA_VERSION, export_catalog
from .graph import node_key
from .family_reads import SPINNER, despin, without_trailing_alarms
from .identity import DEPTHS, UnknownIdentity, _vlan_suffix, decode, numeric, parent_of

DISCOVERY_VERSION = 1
# Probed results (docs/probed-enumeration.md) carry version 2: read_scope 'probed' and the
# field 'bound' ('rule': the upper bound of the children comes from a rule, every child was
# confirmed by its own read). Every other result stays version 1, byte for byte.
PROBED_DISCOVERY_VERSION = 2
DISCOVERY_VERSIONS = (DISCOVERY_VERSION, PROBED_DISCOVERY_VERSION)

# relation -> (command template, read_scope).  read_scope is the true breadth of
# the source read: "device" (whole MSAN) or "family" (whole resource family).
# There is no "scoped" enumeration command for these relations on this platform.
# PON -> ONT reads the ONT status table, not the 'show equipment ont interface' index: the
# index omits configured ONTs without equipment data (ISAM-HOST-01, read-only 2026-11-29: 1279
# rows for 1281 configured ONTs; the status table and the configuration both had 1281).
# One PON's ONTs come from the scoped form (SCOPED_SOURCES, ~0.5 s per PON against 27 s
# for the whole table on ISAM-HOST-01). ONT -> ONT slot reads only the 'equipment ont slot'
# node (9.9 s) instead of the whole 'equipment ont' family (64.7 s, same slot lines).
# The node in its 'flat detail' form (ONT_SLOT_SOURCE): the same cost (9.8 s against 9.7 s
# on ISAM-HOST-01, read-only 2026-11-30), the same 1280 slots, and for every ONT the same
# children and every slot the same probe-rule fields (planned card type, data ports); it
# is the equipment_onts.slots family read (topology/family_reads.py), so a refresh reads
# the node once for both (isam_refresh's run shares replies).
ONT_SLOT_SOURCE = detail_command(node_command("equipment_onts", "slot"))
ENUMERATION = {
    ("pon", "ont"): (whole_command("ont_status"), "device"),
    ("ont", "ont_slot"): (ONT_SLOT_SOURCE, "family"),
}

# Validation provenance for the ENUMERATION adapters (both live-verified on
# ISAM-LAB-01). See SOURCES evidence below for the convention.
ENUMERATION_EVIDENCE = {
    ("pon", "ont"): "live_verified",
    ("ont", "ont_slot"): "live_verified",
}


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def result(kind, identity, child_kind, status, children=(), command=None,
           collected_at=None, error=None, source="collection", read_scope=None,
           unconfirmed=None, bound=None, rule_drift=None):
    """One direct-neighbor enumeration result, JSON-compatible and fail-closed.

    Optional fields, present only when given: ``unconfirmed`` (a failed probed relation:
    the expected children no read confirmed), ``bound`` ('rule' on probed results) and
    ``rule_drift`` (a whole-source read disagreed with the rule)."""
    if kind in ("bridge_port", "vlan_port") and isinstance(identity, (tuple, list)):
        identity = tuple(identity)
    _validate_parent(kind, identity)
    # A child source existing somewhere is not evidence that any parent can
    # enumerate it. Reject invalid relations even when their result is empty.
    from . import export_catalog
    if child_kind not in export_catalog()["objects"].get(kind, {}).get("children", []):
        raise UnknownIdentity("Unsupported discovery relation: %s -> %s" % (kind, child_kind))
    if status not in ("ok", "unsupported", "error"):
        raise ValueError("Discovery status must be ok, unsupported or error")
    if status != "ok" and children:
        raise ValueError("A failed enumeration cannot report children")
    if status == "ok" and not command:
        raise ValueError("A successful enumeration must name its read command")
    if status == "ok" and read_scope not in ("device", "family", "scoped", "probed"):
        raise ValueError("A successful enumeration must record its read scope")
    probed = read_scope == "probed"
    if probed != (bound == "rule") and (status == "ok" or bound is not None):
        raise ValueError("A probed enumeration is bound by its rule, and only a probed one")
    if unconfirmed is not None and (status == "ok" or not probed):
        raise ValueError("Only a failed probed enumeration names unconfirmed children")
    if status != "ok" and not error:
        raise ValueError("A failed enumeration must report its reason")
    identities = []
    for child in children:
        if child_kind in ("vlan_port", "bridge_port"):
            # These identities are tuples: (port kind, port identity[, vlan]).
            child_identity = tuple(child) if isinstance(child, (tuple, list)) else child
            expected = 3 if child_kind == "vlan_port" else 2
            if not isinstance(child_identity, tuple) or len(child_identity) != expected:
                raise UnknownIdentity("%s child identity has the wrong shape" % child_kind)
        else:
            child_identity = child[1] if isinstance(child, (tuple, list)) and len(child) == 2 else child
            if not isinstance(child_identity, str):
                raise UnknownIdentity("Child identities must be strings")
        try:
            decoded = decode(child_kind, child_identity)
        except UnknownIdentity:
            raise UnknownIdentity("Child does not match the declared %s identity" % child_kind)
        if parent_of(*decoded) != (kind, identity):
            raise UnknownIdentity("Child %s does not belong to %s %s" % (child_identity, kind, identity))
        identities.append(child_identity)
    record = {
        "schema_version": SCHEMA_VERSION,
        "discovery_version": PROBED_DISCOVERY_VERSION if probed else DISCOVERY_VERSION,
        "parent": node_key(kind, identity),
        "child_kind": child_kind,
        "status": status,
        "children": sorted(set(identities)),
        "command": command,
        "read_scope": read_scope,
        "collected_at": collected_at or utc_now(),
        "error": error,
        "source": source,
    }
    if bound is not None:
        record["bound"] = bound
    if unconfirmed is not None:
        record["unconfirmed"] = sorted(set(unconfirmed))
    if rule_drift is not None:
        if not isinstance(rule_drift, dict) or set(rule_drift) != {"expected", "found"}:
            raise ValueError("rule_drift names the expected and the found count")
        record["rule_drift"] = {"expected": int(rule_drift["expected"]), "found": int(rule_drift["found"])}
    return record


def parse_ont_status(output, pon, command=None, read_scope="device"):
    """Children of one PON from the ONT status table (``show equipment ont status pon``,
    device-wide or narrowed to the PON).

    Every configured ONT has a row, also an admin-down or offline one, and one that never
    came up. Rows for other PONs are filtered out. The footer count must match the parsed
    rows, every row must name an ONT of the PON in its own pon column, or the source is
    not understood (never an empty child list).
    """
    if not numeric(pon, DEPTHS["pon"]):
        raise UnknownIdentity("Expected a four-component PON identity")
    from ansible_collections.nokia.isam.plugins.module_utils.tables import parse_status_table

    output = _despin(output)
    if not isinstance(output, str) or not any(
            re.search(r"\bpon\s*\|\s*ont\b", line) for line in output.splitlines()):
        raise UnknownIdentity("ONT status table has no recognized header")
    counts = list(re.finditer(r"(?m)^\s*pon count\s*:\s*(\d+)\s*$", output))
    if len(counts) != 1:
        raise UnknownIdentity("ONT status table has no single count footer")
    # Text after the footer is not the table: the device prints asynchronous alarm messages
    # there ("... major alarm occurred for ont ...", ISAM-HOST-01 2026-11-29), and a raw
    # transport may keep the prompt. A message inside the table still fails the row check.
    rows = parse_status_table(output[:counts[0].end()])
    if int(counts[0].group(1)) != len(rows):
        raise UnknownIdentity("ONT status table count does not match parsed rows")
    children = []
    for row in rows:
        identity = row.get("ont")
        try:
            decode("ont", identity)
        except UnknownIdentity:
            raise UnknownIdentity("ONT status table row is not a valid ONT identity: %s" % identity)
        if row.get("pon") != parent_of("ont", identity)[1]:
            raise UnknownIdentity("ONT status table row names another PON than its ONT: %s" % identity)
        if parent_of("ont", identity) == ("pon", pon):
            children.append(identity)
    if read_scope == "scoped" and len(children) != len(rows):
        raise UnknownIdentity("Scoped ONT status table lists ONTs of another PON")
    return result("pon", pon, "ont", "ok", children,
                  command=command or whole_command("ont_status"), read_scope=read_scope)


def parse_ont_slots(output, ont):
    """Children of one ONT from the family-wide ONT_SLOT_SOURCE (``... ont slot flat detail``).

    Only slot lines under the requested ONT are kept; slots of other ONTs in the
    family-wide source are filtered out.  A non-slot line is ignored (the source
    also contains interface/sw-ctrl/loop/pm-collect nodes).
    """
    if not numeric(ont, DEPTHS["ont"]):
        raise UnknownIdentity("Expected a five-component ONT identity")
    children = {identity for identity in _config_identities(
        output, "configure equipment ont slot ", "ont_slot", "configure equipment ont ")
                if parent_of("ont_slot", identity) == ("ont", ont)}
    return result("ont", ont, "ont_slot", "ok", sorted(children),
                  command=ONT_SLOT_SOURCE, read_scope="family")


# --- Source-driven enumeration -------------------------------------------------
# Each child kind is enumerated from one whole source (the ISAM has no scoped
# "list children" command).  A source declares its command, true read_scope, and
# how to extract child identities from the response.  Discovery filters those
# identities by the requested parent.  read_scope is recorded honestly.
#
# kind: "table" (parse_status_table, identity in a column) or "config" (flat
# configure lines, identity is the token after a fixed CLI prefix).
SOURCES = {
    "uni": {
        "parents": ("ont_slot",),
        "command": whole_command("ethernet_onts"),
        "read_scope": "family",
        "kind": "config",
        "prefix": "configure ethernet ont ",
    },
    # The ports of a card come from the operational port table, which lists every port
    # the card has, also those with default values only. Flat configuration omits these:
    # 2026-11-26, production MSAN A NDLT-F 16 of 48 xdsl lines in 'info configure xdsl line
    # flat', production MSAN B 47 of 48 lines and 0 of 48 bonding groups in 'interface port'
    # (port table and config agreed for pon, ethernet-line and la-group on 4 devices).
    "pon": {
        "parents": ("card",),
        "command": whole_command("interface_status"),
        "read_scope": "device",
        "kind": "port_table",
        "port_prefix": "pon:",
    },
    "xdsl_line": {
        "parents": ("card",),
        "command": whole_command("interface_status"),
        "read_scope": "device",
        "kind": "port_table",
        "port_prefix": "xdsl-line:",
    },
    "ethernet_port": {
        "parents": ("card",),
        "command": whole_command("interface_status"),
        "read_scope": "device",
        "kind": "port_table",
        "port_prefix": "ethernet-line:",
        # ethernet-line:X is the EFM facet of xdsl-line:X on a DSL card, not a port.
        "facet_of": "xdsl-line:",
    },
    "cage": {
        "parents": ("card",),
        "command": "info configure interface cage flat",
        "read_scope": "family",
        "kind": "config",
        "prefix": "configure interface cage ",
    },
    "bonding_group": {
        "parents": ("card",),
        "command": whole_command("interface_status"),
        "read_scope": "device",
        "kind": "port_table",
        "port_prefix": "bonding:",
    },
    "lag": {
        "parents": ("card",),
        "command": whole_command("interface_status"),
        "read_scope": "device",
        "kind": "port_table",
        "port_prefix": "la-group:",
    },
    "rack": {
        "parents": ("msan",),
        "commands": (node_command("isam_equipment", "rack"), node_command("isam_equipment", "shelf"),),
        "read_scope": "family",
        "kind": "equipment_racks",
        "prefix": "configure equipment rack ",
        "family_prefix": "configure equipment ",
    },
    "shelf": {
        "parents": ("rack",),
        "commands": (node_command("isam_equipment", "shelf"),),
        "read_scope": "family",
        "kind": "config",
        "prefix": "configure equipment shelf ",
        "family_prefix": "configure equipment ",
    },
    "card": {
        "parents": ("msan", "shelf"),
        "commands": (node_command("isam_equipment", "slot"),),
        "read_scope": "family",
        "kind": "config",
        "prefix": "configure equipment slot ",
        "family_prefix": "configure equipment ",
    },
    "applique": {
        "parents": ("msan",),
        "commands": (node_command("isam_equipment", "applique"),),
        "read_scope": "family",
        "kind": "config",
        "prefix": "configure equipment applique ",
        "family_prefix": "configure equipment ",
    },
    "channel_pair": {
        "parents": ("card",),
        "command": "info configure channel-pair interface flat",
        "read_scope": "family",
        "kind": "config",
        "prefix": "configure channel-pair interface ",
        "family_prefix": "configure channel-pair ",
    },
    # Physical cage inventory, including empty cages. Live-verified on
    # ISAM-LAB-01: header "transceiver-inventory table", identity column
    # "index", footer "transceiver-inventory count : N".
    "transceiver": {
        "parents": ("card", "applique"),
        "command": "show equipment transceiver-inventory",
        "read_scope": "device",
        "kind": "table",
        "column": "index",
        "count_label": "transceiver-inventory count",
    },
    "uplink": {
        "parents": ("card", "applique"),
        "command": "show port",
        "read_scope": "device",
        "kind": "ihub_optical_ports",
    },
    # Bridge ports and VLAN ports are interface-stack layers. The device's own
    # stack table gives typed higher/lower pairs, so attachment is evidenced,
    # not guessed: bridge-port:X stacks on la-group:X / ethernet-line:X / uni:X,
    # and vlan-port:X:V stacks on bridge-port:X (same address). Live-verified
    # across the whole lab device (1103 rows, matching footer).
    "bridge_port": {
        "parents": ("uni", "xdsl_line", "ethernet_port", "lag"),
        "command": "show interface stack",
        "read_scope": "device",
        "kind": "stack_bridge",
    },
    "vlan_port": {
        "parents": ("bridge_port",),
        "command": "show interface stack",
        "read_scope": "device",
        "kind": "stack_vlans",
    },
}

# Validation provenance per source. Every adapter here was exercised read-only
# on ISAM-LAB-01 except the channel-pair source, which the non-NGPON2 lab
# firmware rejects (documented-only; needs an NGPON2-capable device). A new
# adapter MUST be listed as documented until it is live-verified. This is
# metadata about adapter validation, not about a particular read: a fresh
# successful read is real evidence regardless of prior verification.
_LIVE_VERIFIED_SOURCES = {
    "uni", "pon", "xdsl_line", "ethernet_port", "cage", "bonding_group", "lag",
    "rack", "shelf", "card", "applique", "transceiver", "bridge_port", "vlan_port", "uplink",
}
for _name, _source in SOURCES.items():
    _source["evidence"] = "live_verified" if _name in _LIVE_VERIFIED_SOURCES else "documented"

# A source read from several CLI nodes (facts/node_reads.py): 'commands' are read one by
# one (each cached per run like any command) and joined by combine_flat_replies; 'command'
# is their joined text, the source's name in results, evidence and coverage.
for _source in SOURCES.values():
    if "commands" in _source:
        _source["command"] = "; ".join(_source["commands"])


# Scoped sources: one instance read instead of a device-wide table, where the address
# alone names the parent. A UNI address (7 parts) is unambiguous, so its bridge port
# and that bridge port's VLAN ports come from 'info configure bridge port <uni> flat
# detail' instead of 'show interface stack' (the stack took 7.5 of 15.4 s of an ONT
# refresh on the lab, 111 KB; production MSANs carry far more rows). Bare line/LAG
# addresses stay on the stack: an Ethernet port and its LAG share the address, and only
# the stack's typed lower layer tells which one carries the bridge port.
# Evidence (read-only, ISAM-LAB-01 2026-11-28): the whole device's stack and its
# 'flat detail' bridge configuration list the same 139 bridge ports and the same 359
# VLAN ports (one per 'vlan-id' entry). Absence follows the targeted-read contract of
# a 'flat detail' single read: header only or "instance does not exist" is none; a
# missing lower interface is a gap.
# Up to this many scoped reads (one per UNI or PON, 'reads' per parent where a source
# declares it: 14 per ONT for its slots) in one discovery call the scoped
# reads are used (about 0.23 s per UNI on the lab, 0.5 s per PON on ISAM-HOST-01); beyond it
# the device-wide reads (the stack: 7.5 s on the lab with 1103 rows, 69 s on ISAM-HOST-01;
# the ONT status table: 27 s on ISAM-HOST-01) are cheaper. A bridge port's VLAN ports reuse
# its scoped reply (same command), so the cost is one read per UNI.
SCOPED_MAX_PARENTS = 32

SCOPED_SOURCES = {  # type: dict
    ("uni", "bridge_port"): {"command": "info configure bridge port %s flat detail", "read_scope": "scoped",
                             "kind": "bridge_config", "evidence": "live_verified"},
    ("bridge_port", "vlan_port"): {"command": "info configure bridge port %s flat detail", "read_scope": "scoped",
                                   "kind": "bridge_config", "evidence": "live_verified", "port_kinds": ("uni",)},
    # One PON's rows of the ONT status table, with their own 'pon count' footer (read-only
    # ISAM-HOST-01 2026-11-29: 0.45-0.62 s per PON; 1/1/6/13 listed the two ONTs the index
    # omits). A PON alone names its parent, so the device-wide table is not needed.
    ("pon", "ont"): {"command": scoped_command("ont_status", "%s"), "read_scope": "scoped",
                     "kind": "ont_status_table", "evidence": "live_verified"},
    # One ONT's slots, read slot by slot over the whole documented range ('Gpon::OntSlotId
    # range [1...14]', CLI reference 6.14, ONT Card Configuration Command): every slot
    # answers with its line (planned-card-type is mandatory, so it always prints) or
    # "instance does not exist" (read-only ISAM-HOST-01 2026-11-29, about 0.07 s per slot).
    # Exhaustive over the identity space, so absence is proven, not taken from a rule. It
    # costs ONT_SLOT_RANGE reads per ONT against one node read (9.9 s on ISAM-HOST-01).
    # Live equivalence (read-only, ISAM-HOST-01 2026-11-30): 12 ONTs, scanned children equal to
    # the node's, including ONTs that never came up and the .../100 placeholders.
    ("ont", "ont_slot"): {"command": "info configure equipment ont slot %s/1-14 flat detail", "read_scope": "scoped",
                          "kind": "ont_slot_scan", "evidence": "live_verified", "reads": 14},
}
ONT_SLOT_RANGE = range(1, 15)


def _scoped_source(kind, child_kind, identity):
    """The scoped source of one parent, with its command, or None."""
    source = SCOPED_SOURCES.get((kind, child_kind))
    if source is None or identity is None:
        return None
    if kind == "bridge_port":
        port_kind, address = decode("bridge_port", identity)[1] if isinstance(identity, str) else tuple(identity)
        if port_kind not in source["port_kinds"]:
            return None
    else:
        address = identity
    scoped = dict(source)  # type: dict
    scoped["command"] = str(source["command"]) % (address,)
    return scoped


def probed_adapter(kind, child_kind):
    """The probed source of a relation (topology/probes.py), or None: the per-child read
    template and read_scope 'probed'. Whether a rule applies to a parent is decided by
    the caller with the context; this is only the source's name."""
    from .probes import CARD_PORT_KINDS, PROBE_COMMAND, PORT_PREFIX

    if (kind == "card" and child_kind in CARD_PORT_KINDS) or (kind, child_kind) == ("ont_slot", "uni"):
        return {"command": PROBE_COMMAND % (PORT_PREFIX[child_kind] + "%s"), "read_scope": "probed",
                "kind": "probed", "evidence": "rule_probed"}
    return None


def _validate_parent(kind, identity):
    if kind == "msan":
        if identity == "":
            return
    elif kind in DEPTHS or kind in ("card", "applique", "bridge_port"):
        decode(kind, identity)
        return
    raise UnknownIdentity("Unsupported discovery parent identity: %s" % kind)


def adapter_for(kind, child_kind, identity=None):
    """The exact relation capability; never promote a child-only match.

    With the parent's identity, a scoped source (SCOPED_SOURCES) is preferred where it
    applies; its command names that parent."""
    scoped = _scoped_source(kind, child_kind, identity)
    if scoped is not None:
        return scoped
    if (kind, child_kind) in ENUMERATION:
        command, read_scope = ENUMERATION[(kind, child_kind)]
        return {"command": command, "read_scope": read_scope}
    source = SOURCES.get(child_kind)
    if source is not None and kind in source["parents"]:
        return source
    raise UnknownIdentity("No enumeration adapter for %s -> %s" % (kind, child_kind))


def evidence_for(kind, child_kind, identity=None):
    """Validation provenance of a relation's adapter, or None if unimplemented.

    "live_verified" means exercised read-only on a reference device;
    "documented" means derived from the CLI reference but not yet live-verified.
    """
    scoped = _scoped_source(kind, child_kind, identity)
    if scoped is not None:
        return scoped.get("evidence", "documented")
    if (kind, child_kind) in ENUMERATION:
        return ENUMERATION_EVIDENCE.get((kind, child_kind), "documented")
    source = SOURCES.get(child_kind)
    if source is not None and kind in source["parents"]:
        return source.get("evidence", "documented")
    return None


# The device closes every flat 'info configure ... flat' reply with a delimiter
# line (tests/fixtures/bridges/targeted-present, equipment/slot-flat-detail),
# also when the family is empty. It is the flat counterpart of a table's count
# footer: without it a reply may be cut short, so it cannot confirm absence.
_FLAT_TERMINATOR = re.compile(r"#-{10,}")


def combine_flat_replies(replies):
    """One flat reply from the replies of several node reads (a source with 'commands').

    Every part must be complete on its own (end with the terminal delimiter); otherwise
    the source is refused here, before any line is used: a delimiter elsewhere in a
    complete part (a header) must never stand in for a part that was cut short. Each
    part's terminal delimiter is dropped and a single one ends the combined reply."""
    lines = []
    for reply in replies:
        part = without_trailing_alarms(line for line in str(reply or "").splitlines() if line.strip())
        if not part or not _FLAT_TERMINATOR.fullmatch(part[-1].strip()):
            raise UnknownIdentity("Enumeration source part has no terminal delimiter; the reply may be truncated")
        lines.extend(part[:-1])
    lines.append("#" + "-" * 79)
    return "\n".join(lines)


def _config_identities(output, prefix, child_kind, family_prefix=None):
    """Child identities from flat configure lines under a fixed CLI prefix.

    The reply must end with the device's terminal delimiter; a reply without it
    (truncated, comment/echo-only) is not a complete source. A line whose identity
    does not parse as the child kind is a malformed source (rejected), not silently
    skipped; lines under other prefixes of the same family are ignored.
    """
    if not isinstance(output, str) or not output.strip():
        raise UnknownIdentity("Enumeration source is blank; absence is not confirmed")
    output = "\n".join(without_trailing_alarms(line for line in output.splitlines() if line.strip()))
    if not output or not _FLAT_TERMINATOR.fullmatch(output.splitlines()[-1].strip()):
        raise UnknownIdentity("Enumeration source has no terminal delimiter; the reply may be truncated")
    family_prefix = family_prefix or prefix
    identities = set()
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "echo ")):
            continue
        if not line.startswith(family_prefix):
            raise UnknownIdentity("Enumeration source contains an unexpected line")
        if line == prefix.rstrip():
            raise UnknownIdentity("Enumeration source has a missing identity")
        if not line.startswith(prefix):
            continue
        tokens = line[len(prefix):].split()
        if not tokens:
            raise UnknownIdentity("Enumeration source has a missing identity")
        identity = tokens[0]
        try:
            decode(child_kind, identity)
        except UnknownIdentity:
            raise UnknownIdentity("%s line is not a valid %s identity: %s" % (prefix.strip(), child_kind, identity))
        identities.add(identity)
    return sorted(identities)


# Progress spinner the device draws while it builds a long reply: its frames are
# overwritten with cursor-back sequences, which the terminal plugin removes, so the
# characters stay in front of the row ('-\\|/ xdsl-line:1/1/2/1 ...').
_SPINNER = SPINNER


def _despin(output):
    """The reply without spinner residue at line starts (separator lines keep theirs)."""
    return despin(output)


# Port names of the operational port table: '<type>:<address>', or one of the
# single-word ports seen on the fleet (read-only captures 2026-11-26, 107 MSANs).
_PORT_NAME = re.compile(r"^[a-z][a-z0-9-]*:[^\s:\\|/-][^\s]*$")
_PORT_WORDS = frozenset(("slip", "sw-loopback"))


def _port_identities(output, source, child_kind):
    """Ports of one type from the operational port table, with a matching footer count."""
    from ansible_collections.nokia.isam.plugins.module_utils.tables import parse_status_table

    output = _despin(output)
    if not isinstance(output, str) or not any("port" in line and "|" in line for line in output.splitlines()):
        raise UnknownIdentity("Port table has no recognized header")
    rows = parse_status_table(output)
    counts = re.findall(r"(?m)^\s*port count\s*:\s*(\d+)\s*$", output)
    if len(counts) != 1 or int(counts[0]) != len(rows):
        raise UnknownIdentity("Port table count does not match parsed rows")
    names = {row.get("port") for row in rows}
    if None in names or "" in names:
        raise UnknownIdentity("Port table row has no port")
    # Every row must be a recognized port name, or the table is not understood: a
    # skipped row (e.g. spinner residue without a following space,
    # '/xdsl-line:1/1/3/2') would drop a port while the footer count still matches.
    unknown = [name for name in names if not _PORT_NAME.match(name) and name not in _PORT_WORDS]
    if unknown:
        raise UnknownIdentity("Port table has %d unrecognized port name(s)" % len(unknown))
    prefix, facet = source["port_prefix"], source.get("facet_of")
    identities = set()
    for name in names:
        if not name.startswith(prefix):
            continue
        identity = name[len(prefix):]
        if facet and facet + identity in names:
            continue
        decode(child_kind, identity)
        identities.add(identity)
    return sorted(identities)


def _table_identities(output, source, child_kind):
    """Identities from a recognized status table with a matching footer count.

    A blank/garbled reply or a missing/mismatched footer cannot confirm absence.
    An identity form the catalog does not decode rejects the whole source: a
    partially understood inventory is not a certificate.
    """
    from ansible_collections.nokia.isam.plugins.module_utils.tables import parse_status_table

    output = _despin(output)
    column = source["column"]
    if not isinstance(output, str) or not any(
            column in line and "|" in line for line in output.splitlines()):
        raise UnknownIdentity("Enumeration table has no recognized header")
    rows = parse_status_table(output)
    counts = re.findall(r"(?m)^\s*%s\s*:\s*(\d+)\s*$" % re.escape(source["count_label"]), output)
    if len(counts) != 1 or int(counts[0]) != len(rows):
        raise UnknownIdentity("Enumeration table count does not match parsed rows")
    identities = set()
    for row in rows:
        identity = row.get(column)
        if not identity:
            raise UnknownIdentity("Enumeration table row has no %s" % column)
        decode(child_kind, identity)
        identities.add(identity)
    return sorted(identities)


def _stack_pairs(output):
    """Typed (higher, lower) pairs from the device interface-stack table.

    Requires the recognized header and a matching ``stack count`` footer; a
    blank/truncated/garbled reply cannot confirm absence.
    """
    from ansible_collections.nokia.isam.plugins.module_utils.tables import parse_status_table

    output = _despin(output)
    if not isinstance(output, str) or not any(
            "higher" in line and "lower" in line and "|" in line for line in output.splitlines()):
        raise UnknownIdentity("Interface stack table has no recognized header")
    rows = parse_status_table(output)
    counts = re.findall(r"(?m)^\s*stack count\s*:\s*(\d+)\s*$", output)
    if len(counts) != 1 or int(counts[0]) != len(rows):
        raise UnknownIdentity("Interface stack count does not match parsed rows")
    pairs = []
    for row in rows:
        higher, lower = row.get("higher"), row.get("lower")
        if not higher or not lower:
            raise UnknownIdentity("Interface stack row has no higher/lower identity")
        pairs.append((higher, lower))
    return pairs


# The lower-interface spelling of each bridge-port parent kind. An xDSL line's
# bridge port stacks on its ethernet-line (EFM) facet, not on xdsl-line: and
# never on bonding: (live stack evidence).
_STACK_LOWER = {"uni": "uni:", "xdsl_line": "ethernet-line:", "ethernet_port": "ethernet-line:", "lag": "la-group:"}


def _stack_bridge_children(pairs, kind, identity):
    lower_name = _STACK_LOWER[kind] + identity
    children = set()
    for higher, lower in pairs:
        if not higher.startswith("bridge-port:") or lower != lower_name:
            continue
        address = higher[len("bridge-port:"):]
        if address != identity:
            raise UnknownIdentity("Bridge port address does not match its lower interface")
        children.add((kind, identity))
    return sorted(children)


def _stack_vlan_children(pairs, identity):
    port_kind, port_address = identity
    lower_name = "bridge-port:" + port_address
    children = set()
    for higher, lower in pairs:
        if not higher.startswith("vlan-port:") or lower != lower_name:
            continue
        suffix = _vlan_suffix(higher[len("vlan-port:"):])
        if suffix is None:
            raise UnknownIdentity("VLAN port identity is not a supported form: %s" % higher)
        address, vlan = suffix
        if address != port_address:
            raise UnknownIdentity("VLAN port address does not match its bridge port")
        children.add((port_kind, port_address, vlan))
    return sorted(children)


def _bridge_config_children(output, kind, identity, child_kind, command):
    """The bridge port of a UNI, or its VLAN ports, from its own 'flat detail' read.

    The reply must end with the device's terminator and every line must belong to the
    addressed bridge port; a header-only reply means no bridge port (flat detail prints
    every existing instance). "Instance does not exist" is handled by the caller."""
    if kind == "bridge_port":
        port_kind, address = identity
    else:
        port_kind, address = kind, identity
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts_base import _strip_echo

    output = _despin(output)
    if not isinstance(output, str) or not output.strip():
        raise UnknownIdentity("Bridge port read is blank; absence is not confirmed")
    # The device echoes the command first, wrapped at the terminal width (live).
    lines = without_trailing_alarms(line.strip() for line in _strip_echo(command, output.splitlines()) if line.strip())
    if not lines:
        raise UnknownIdentity("Bridge port read has no reply after the echo")
    if not _FLAT_TERMINATOR.fullmatch(lines[-1]):
        raise UnknownIdentity("Bridge port read has no terminal delimiter; the reply may be truncated")
    prefix = "configure bridge port %s" % address
    exists, vlans = False, set()
    for line in lines:
        if line.startswith(("#", "echo ")):
            continue
        if line != prefix and not line.startswith(prefix + " "):
            raise UnknownIdentity("Bridge port read contains another instance's line")
        exists = True
        words = line[len(prefix):].split()
        if words[:1] == ["vlan-id"]:
            if len(words) < 2:
                raise UnknownIdentity("Bridge port VLAN line has no VLAN")
            suffix = _vlan_suffix("%s:%s" % (address, words[1]))
            if suffix is None or suffix[0] != address:
                raise UnknownIdentity("VLAN port identity is not a supported form: %s" % words[1])
            vlans.add((port_kind, address, suffix[1]))
    if child_kind == "bridge_port":
        return [(port_kind, address)] if exists else []
    return sorted(vlans)


def enumerate_children(kind, identity, child_kind, output, scoped=True):
    """Enumerate one parent's children of one kind from a whole-source response.

    Returns a discovery result.  The source must be the one declared for the
    child kind; identities are filtered to those whose physical parent is the
    requested (kind, identity).  A successful empty filter is confirmed absence.
    """
    _validate_parent(kind, identity)
    if kind == "bridge_port" and isinstance(identity, str):
        identity = decode("bridge_port", identity)[1]
    source = adapter_for(kind, child_kind, identity if scoped else None)
    if source.get("kind") == "ont_status_table" or (kind, child_kind) == ("pon", "ont"):
        return parse_ont_status(output, identity, source["command"], source["read_scope"])
    if source["kind"] == "bridge_config":
        children = _bridge_config_children(output, kind, identity, child_kind, source["command"])
    elif source["kind"] == "table":
        identities = _table_identities(output, source, child_kind)
        children = [i for i in identities if parent_of(child_kind, i) == (kind, identity)]
    elif source["kind"] == "port_table":
        identities = _port_identities(output, source, child_kind)
        children = [i for i in identities if parent_of(child_kind, i) == (kind, identity)]
    elif source["kind"] == "ihub_optical_ports":
        from .ihub import optical_ports
        children = [i for i in optical_ports(output, owner=identity) if parent_of(child_kind, i) == (kind, identity)]
    elif source["kind"] in ("stack_bridge", "stack_vlans"):
        pairs = _stack_pairs(output)
        if source["kind"] == "stack_bridge":
            children = _stack_bridge_children(pairs, kind, identity)
        else:
            children = _stack_vlan_children(pairs, identity)
    elif source["kind"] in ("config", "equipment_racks"):
        identities = _config_identities(output, source["prefix"], child_kind, source.get("family_prefix"))
        if source["kind"] == "equipment_racks":
            # A shelf's canonical address proves its enclosing rack even when the
            # device omits a default-only rack configuration. No assumed rack 1.
            shelves = _config_identities(output, "configure equipment shelf ", "shelf", source["family_prefix"])
            identities = sorted(set(identities) | {parent_of("shelf", shelf)[1] for shelf in shelves})
        children = [i for i in identities if parent_of(child_kind, i) == (kind, identity)]
    else:
        raise UnknownIdentity("Unsupported source kind: %s" % source["kind"])
    return result(kind, identity, child_kind, "ok", children,
                  command=source["command"], read_scope=source["read_scope"])


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Discovery requires an explicit UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid discovery timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError("Discovery timestamp must include its timezone")
    return parsed.astimezone(timezone.utc)


def _freshness(now, max_age_seconds, collected_since):
    """Validated (now, maximum age, collected since) of the freshness rule."""
    if (not isinstance(max_age_seconds, (int, float)) or isinstance(max_age_seconds, bool)
            or not math.isfinite(max_age_seconds) or max_age_seconds < 0):
        raise ValueError("Discovery maximum age must be nonnegative")
    since = _timestamp(collected_since) if collected_since is not None else None
    return _timestamp(now or utc_now()), max_age_seconds, since


def _is_fresh(item, freshness):
    """Whether a discovery result is fresh evidence: not older than the maximum age,
    not more than 5 seconds in the future, and not collected before collected_since."""
    now, max_age_seconds, since = freshness
    collected = _timestamp(item["collected_at"])
    return ((now - collected).total_seconds() <= max_age_seconds
            and (collected - now).total_seconds() <= 5
            and (since is None or collected >= since))


def attach_discovery(graph, results, now=None, max_age_seconds=300, collected_since=None):
    """Attach fresh direct-neighbor evidence to an observed graph.

    Successful results replace the cached child set for exactly that relation;
    failed results leave the old observations visible but mark the relation
    stale.  The graph remains non-executable until every required relation in
    the selected subtree has a successful fresh result.  Owner resolution uses
    only evidence that is fresh by the rule coverage() applies (now,
    max_age_seconds, collected_since).
    """
    if graph.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported topology graph version")
    freshness = _freshness(now, max_age_seconds, collected_since)
    nodes = {node["key"]: dict(node) for node in graph["nodes"]}
    edges = {(edge["source"], edge["relation"], edge["target"]) for edge in graph["edges"]}
    evidence = {(item["parent"], item["child_kind"]): item for item in graph.get("discovery", [])}
    incoming = set()
    pending = list(results)
    while pending:
        ready = [item for item in pending if item.get("parent") in nodes]
        if not ready:
            raise ValueError("Discovery parent is not in the graph or this discovery batch")
        for item in ready:
            pending.remove(item)
            _attach_one(item, nodes, edges, evidence, incoming)
    gaps = _resolve_owners(nodes, edges, evidence, graph.get("gaps", []), freshness)
    graph = dict(graph)
    graph["gaps"] = gaps
    graph["nodes"] = sorted(nodes.values(), key=lambda node: node["key"])
    graph["edges"] = [{"source": source, "relation": relation, "target": target}
                      for source, relation, target in sorted(edges)]
    graph["discovery"] = [evidence[key] for key in sorted(evidence)]
    return graph


def _resolve_owners(nodes, edges, evidence, gaps, freshness):
    """Configuration whose owner was unknown or ambiguous, resolved by discovered objects.

    build_graph knows only the objects that configuration names: 'ethernet-line:X'
    is an xDSL line's EFM facet on a DSL card and an Ethernet port on an Ethernet
    card, and a line with only that entry cannot be told apart (on production MSAN A, 32 of
    48 NDLT-F lines). A fresh successful enumeration proves which object exists; the
    owner is attached only when the decoder then finds exactly one. Everything else
    stays a gap. Returns the remaining gaps.
    """
    known = {(edge_target["kind"], _hashable(edge_target["identity"]))
             for source, relation, target in edges if relation == "configures"
             for edge_target in (nodes[target],)}
    for item in evidence.values():
        # A stale result (an earlier batch) no longer proves the object exists, and
        # the 'configures' edge written below is permanent.
        if item.get("status") == "ok" and _is_fresh(item, freshness):
            known.update((item["child_kind"], _hashable(child)) for child in item.get("children", ()))
    decoders = {(b["resource"], b["section"]): b["decoder"] for b in export_catalog()["bindings"]}
    remaining = []
    for gap in gaps:
        node = nodes.get(gap.get("node")) if gap.get("reason") in ("unknown_owner", "ambiguous_owner") else None
        decoder = decoders.get((node.get("resource"), node.get("section"))) if node else None
        try:
            if decoder is None:
                raise UnknownIdentity("not resolvable")
            identity = node["identity"]
            owner = decode(decoder, tuple(identity) if isinstance(identity, list) else identity, known)
        except UnknownIdentity:
            remaining.append(gap)
            continue
        owner_key = node_key(*owner)
        if owner_key not in nodes:  # a discovered object (only discovered objects were added to known)
            remaining.append(gap)
            continue
        edges.difference_update({e for e in edges if e[0] == gap["node"] and e[1] == "candidate_owner"})
        edges.add((gap["node"], "configures", owner_key))
    return remaining


def _hashable(identity):
    return tuple(identity) if isinstance(identity, list) else identity


def _attach_one(item, nodes, edges, evidence, incoming):
    if item.get("schema_version") != SCHEMA_VERSION or item.get("discovery_version") not in DISCOVERY_VERSIONS:
        raise ValueError("Unsupported discovery result version")
    parent = item["parent"]
    key = (parent, item["child_kind"])
    if key in incoming:
        raise ValueError("Duplicate discovery result for one direct-neighbor relation")
    incoming.add(key)
    _timestamp(item.get("collected_at"))
    parent_node = nodes[parent]
    checked = result(parent_node["kind"], parent_node["identity"], item["child_kind"], item["status"],
                     item["children"], item.get("command"), item["collected_at"], item.get("error"),
                     item.get("source", "collection"), item.get("read_scope"),
                     item.get("unconfirmed"), item.get("bound"), item.get("rule_drift"))
    if checked["discovery_version"] != item["discovery_version"]:
        raise ValueError("Discovery result version does not match its read scope")
    if item["status"] == "ok":
        adapters = [adapter_for(parent_node["kind"], item["child_kind"]),
                    adapter_for(parent_node["kind"], item["child_kind"], parent_node["identity"])]
        probed = probed_adapter(parent_node["kind"], item["child_kind"])
        if probed is not None:
            # The rule itself cannot be checked here (no context); the record says the
            # children are rule-bounded, and result() checked their shape and parent.
            adapters.append(probed)
        if not any(item["command"] == adapter["command"] and item["read_scope"] == adapter["read_scope"]
                   for adapter in adapters):
            raise ValueError("Discovery result does not match the declared enumeration source")
    evidence[key] = checked
    if item["status"] == "ok":
        # Retire only this direct-neighbor edge set. Detached observations
        # remain available for audit; this does not delete shared config or
        # another scope's observations.
        removed = {edge for edge in edges if edge[0] == parent and edge[1] == "contains"
                   and nodes[edge[2]]["kind"] == item["child_kind"]}
        edges.difference_update(removed)
        for identity in item["children"]:
            child_key = node_key(item["child_kind"], identity)
            nodes[child_key] = {"key": child_key, "kind": item["child_kind"], "identity": identity, "observed": True}
            edges.add((parent, "contains", child_key))


def coverage(graph, kind, identity, now=None, max_age_seconds=300, collected_since=None):
    """Recursive coverage certificate for one root, based only on fresh evidence.

    Returns a manifest with the relations that succeeded, failed or are missing.
    A missing/failed enumeration never becomes "no children".  Configuration
    read completeness is tracked separately by the caller; this certificate
    covers physical child discovery only.
    """
    if graph.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported topology graph version")
    freshness = _freshness(now, max_age_seconds, collected_since)
    nodes = {node["key"]: node for node in graph["nodes"]}
    root = node_key(kind, identity)
    if root not in nodes:
        raise ValueError("The requested root is not known")
    evidence = {(item["parent"], item["child_kind"]): item for item in graph.get("discovery", [])}
    children = {}
    for edge in graph["edges"]:
        if edge["relation"] == "contains":
            children.setdefault(edge["source"], set()).add(edge["target"])

    from . import export_catalog
    catalog = export_catalog()["objects"]
    required, ok, failed, missing, unimplemented = [], [], [], [], []
    seen = set()
    pending = [root]
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        node = nodes[key]
        spec = catalog.get(node["kind"])
        if spec is None:
            unimplemented.append({"parent": key, "reason": "unknown_object_kind"})
            continue
        for child_kind in spec.get("children", []):
            relation = {"parent": key, "child_kind": child_kind}
            required.append(relation)
            available = spec.get("discovery", {}).get(child_kind, "unimplemented")
            item = evidence.get((key, child_kind))
            if available != "implemented":
                unimplemented.append(dict(relation, reason="discovery_unimplemented"))
            elif item is None:
                missing.append(dict(relation, reason="discovery_missing"))
            elif item["status"] != "ok":
                failed.append(dict(relation, reason=item["status"], error=item.get("error")))
            elif not _is_fresh(item, freshness):
                missing.append(dict(relation, reason="discovery_stale"))
            else:
                entry = dict(relation, read_scope=item.get("read_scope"))
                if item.get("bound"):
                    entry["bound"] = item["bound"]
                ok.append(entry)
                for child in item["children"]:
                    pending.append(node_key(child_kind, child))
        # Cached children are traversed for reporting, but without fresh evidence
        # their own required relations remain missing above.
        for child in sorted(children.get(key, ())):
            if child not in seen:
                pending.append(child)
    # Informational: required relations whose adapter is documented-only (not
    # yet live-verified). A fresh successful read still counts as evidence; this
    # only flags that the capability itself rests on documentation, so a
    # completeness claim can carry that caveat. It does not block coverage.
    documented_only = [dict(r, evidence="documented") for r in required
                       if evidence_for(nodes[r["parent"]]["kind"], r["child_kind"]) == "documented"]
    return {
        "schema_version": SCHEMA_VERSION,
        "discovery_version": DISCOVERY_VERSION,
        "msan": graph["msan"],
        "root": root,
        "complete": not failed and not missing and not unimplemented,
        "required": required,
        "ok": ok,
        "failed": failed,
        "missing": missing,
        "unimplemented": unimplemented,
        "documented_only": documented_only,
        "nodes": sorted(seen),
    }
