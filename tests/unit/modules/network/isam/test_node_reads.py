"""One registry of family reads (facts/node_reads.py) for facts and topology discovery."""
import ast
import re
from pathlib import Path

import pytest

from ansible.module_utils.connection import ConnectionError
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts import node_reads
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.operational import (
    Interface_statusFacts,
    Ont_serialsFacts,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import discovery, family_reads
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import (
    ENUMERATION,
    SOURCES,
    combine_flat_replies,
    enumerate_children,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.source_reads import (
    enumerate_request,
    prepare,
)

FIXTURE = (Path(__file__).parents[4] / "fixtures/equipment/r6.2.04m/output.txt").read_text()
END = "#" + "-" * 79


def node_replies(whole):
    """What each equipment node read answers, cut from a whole 'info configure equipment flat'."""
    replies = {}
    for node, command in node_reads.NODE_READS["isam_equipment"].items():
        prefix = "configure equipment %s " % node
        lines = [line for line in whole.splitlines() if line.startswith(prefix) or line.rstrip() == prefix.rstrip()]
        replies[command] = "\n".join(lines + [END])
    return replies


class Conn(object):
    def __init__(self, replies):
        self.replies, self.sent = replies, []

    def get(self, command):
        self.sent.append(command)
        answer = self.replies[command]
        if isinstance(answer, Exception):
            raise answer
        return answer


def _cli_node(command):
    words = command.split()
    if words[:2] != ["info", "configure"]:
        return None
    return " ".join(word for word in words[2:] if word not in ("flat", "detail") and "%" not in word)


def _registered_nodes():
    """CLI node paths owned by a registry entry -> the commands the registry has for them."""
    owned = {}
    for family, nodes in node_reads.NODE_READS.items():
        for command in nodes.values():
            owned.setdefault(_cli_node(command), set()).add(command)
        owned.setdefault(_cli_node(node_reads.WHOLE_READS[family]), set()).add(node_reads.WHOLE_READS[family])
    for command in node_reads.WHOLE_READS.values():
        if _cli_node(command):
            owned.setdefault(_cli_node(command), set()).add(command)
    return owned


def _discovery_commands():
    for name, source in SOURCES.items():
        for command in source.get("commands") or (source["command"],):
            yield "SOURCES[%s]" % name, command
    for relation, (command, _scope) in ENUMERATION.items():
        yield "ENUMERATION%s" % (relation,), command
    for key, entry in family_reads.FAMILY_READS.items():
        yield "FAMILY_READS%s" % (key,), entry["command"]


def test_discovery_and_refresh_reads_come_from_the_registry():
    """A raw command for a registered family would drift from the facts' reads again."""
    owned, registry = _registered_nodes(), set()
    for commands in owned.values():
        registry |= commands
    registry |= set(node_reads.WHOLE_READS.values())
    # The 'flat detail' form of a registry read (node_reads.detail_command) is the registry's too.
    registry |= {node_reads.detail_command(command) for command in set(registry) if command.endswith(" flat")}
    for where, command in _discovery_commands():
        node = _cli_node(command)
        if command in registry or node is None:
            continue
        # Not a registry command: it must not read a registered node or an ancestor of one
        # (a whole parent read would include the registered family again).
        clash = [path for path in owned if path == node or path.startswith(node + " ")]
        assert not clash, "%s reads %r; use facts/node_reads.py (%s)" % (where, command, clash)


def _registry_commands():
    commands = set(node_reads.WHOLE_READS.values())
    for nodes in node_reads.NODE_READS.values():
        commands |= set(nodes.values())
    # The 'flat detail' forms (node_reads.detail_command) must come from the registry too.
    return commands | {node_reads.detail_command(c) for c in commands if c.endswith(" flat")}


@pytest.mark.parametrize("module", [discovery, family_reads])
def test_no_registry_command_is_spelled_out(module):
    """By value a literal equals the registry today, but it would not follow a change."""
    tree = ast.parse(Path(module.__file__).read_text())
    literals = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    assert not literals & _registry_commands(), sorted(literals & _registry_commands())


def test_facts_classes_use_the_registry():
    assert Interface_statusFacts.command == node_reads.whole_command("interface_status")
    assert Ont_serialsFacts.command == node_reads.whole_command("ont_serials")
    for path in ("facts/isam_equipment/isam_equipment.py", "facts/ethernet_onts/ethernet_onts.py",
                 "facts/equipment_onts/equipment_onts.py"):
        source = (Path(node_reads.__file__).parents[1] / path).read_text()
        assert not re.search(r'"info configure (equipment|ethernet ont|equipment ont) flat"', source), path


def test_equipment_sources_read_only_their_nodes():
    assert SOURCES["card"]["commands"] == (node_reads.node_command("isam_equipment", "slot"),)
    assert SOURCES["shelf"]["commands"] == (node_reads.node_command("isam_equipment", "shelf"),)
    assert SOURCES["applique"]["commands"] == (node_reads.node_command("isam_equipment", "applique"),)
    # Racks also come from shelf identities (a default-only rack has no line of its own).
    assert SOURCES["rack"]["commands"] == (node_reads.node_command("isam_equipment", "rack"),
                                           node_reads.node_command("isam_equipment", "shelf"))
    assert SOURCES["rack"]["command"] == "; ".join(SOURCES["rack"]["commands"])


@pytest.mark.parametrize("relation", [("msan", "", "rack"), ("rack", "1", "shelf"), ("msan", "", "card"),
                                      ("shelf", "1/1", "card"), ("msan", "", "applique")])
def test_node_reads_find_the_same_children_as_the_whole_read(relation):
    kind, identity, child_kind = relation
    whole = enumerate_children(kind, identity, child_kind, FIXTURE + "\n" + END)
    found = enumerate_request({}, lambda: Conn(node_replies(FIXTURE)), prepare(kind, identity, child_kind), True)
    assert found["status"] == "ok" and found["children"] == whole["children"]
    assert found["command"] == SOURCES[child_kind]["command"]


def test_a_rack_without_its_own_line_is_found_from_the_shelf():
    replies = node_replies("configure equipment shelf 2/3 planned-type nfxs-b\n")
    found = enumerate_request({}, lambda: Conn(replies), prepare("msan", "", "rack"), True)
    assert found["status"] == "ok" and found["children"] == ["2"]


def test_one_reply_per_node_command_is_shared_by_rack_and_shelf():
    conn, sources = Conn(node_replies(FIXTURE)), {}
    enumerate_request(sources, lambda: conn, prepare("msan", "", "rack"), True)
    enumerate_request(sources, lambda: conn, prepare("rack", "1", "shelf"), True)
    assert conn.sent == [node_reads.node_command("isam_equipment", "rack"),
                         node_reads.node_command("isam_equipment", "shelf")]


def test_a_truncated_or_failing_part_never_confirms_absence():
    shelf = node_reads.node_command("isam_equipment", "shelf")
    truncated = dict(node_replies(FIXTURE), **{shelf: "configure equipment shelf 1/1 planned-type nfxs-b"})
    with pytest.raises(UnknownIdentity):
        enumerate_request({}, lambda: Conn(truncated), prepare("msan", "", "rack"), True)
    failing = dict(node_replies(FIXTURE), **{shelf: Exception("connection lost")})
    found = enumerate_request({}, lambda: Conn(failing), prepare("msan", "", "rack"), True)
    assert found["status"] == "error" and found["children"] == []
    unsupported = dict(node_replies(FIXTURE), **{shelf: "invalid token"})
    found = enumerate_request({}, lambda: Conn(unsupported), prepare("msan", "", "rack"), True)
    assert found["status"] == "unsupported" and found["children"] == []


def test_combine_needs_every_part_complete():
    assert combine_flat_replies(["a\n" + END, "b\n" + END]).splitlines() == ["a", "b", END]
    assert combine_flat_replies([END, END]).splitlines() == [END]
    for parts in (["a", "b\n" + END], ["", END], ["a\n" + END, ""]):
        with pytest.raises(UnknownIdentity):
            combine_flat_replies(parts)


# A complete but empty part with header delimiters (as the device prints them) must not
# make up for a part that was cut short (review of #43).
HEADER_PART = END + '\necho "Equipment Shelf"\n' + END + "\n" + END


@pytest.mark.parametrize("rack_reply", ["", "configure equipment rack 1 description Row-A"])
def test_a_header_in_another_part_never_completes_a_truncated_part(rack_reply):
    rack, shelf = (node_reads.node_command("isam_equipment", node) for node in ("rack", "shelf"))
    replies = dict(node_replies(FIXTURE), **{rack: rack_reply, shelf: HEADER_PART})
    with pytest.raises(UnknownIdentity):
        enumerate_request({}, lambda: Conn(replies), prepare("msan", "", "rack"), True)


def test_a_complete_part_with_header_delimiters_still_counts():
    rack, shelf = (node_reads.node_command("isam_equipment", node) for node in ("rack", "shelf"))
    replies = dict(node_replies(FIXTURE), **{rack: HEADER_PART, shelf: HEADER_PART})
    found = enumerate_request({}, lambda: Conn(replies), prepare("msan", "", "rack"), True)
    assert found["status"] == "ok" and found["children"] == []


def test_read_nodes_falls_back_to_the_whole_read():
    replies = dict(node_replies(FIXTURE))
    replies[node_reads.node_command("isam_equipment", "rack")] = ConnectionError("invalid token")
    replies[node_reads.whole_command("isam_equipment")] = "WHOLE"
    assert node_reads.read_nodes(Conn(replies), "isam_equipment") == "WHOLE"


def test_discovery_module_imports_no_raw_equipment_read():
    text = Path(discovery.__file__).read_text()
    assert '"info configure equipment flat"' not in text
