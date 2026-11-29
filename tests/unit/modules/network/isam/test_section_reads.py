"""Reading only some sections of a node-read family (isam_equipment).

isam_read ``sections`` and isam_equipment ``sections`` select whole sections the way
gather_subset does (names, ``all``, ``!name``) and send only their CLI nodes. The whole read
stays the default.
"""
import importlib

import pytest
from ansible.module_utils import basic
from ansible.module_utils.connection import ConnectionError

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.isam_equipment.isam_equipment import (
    Isam_equipmentArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts import node_reads
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.isam_equipment.isam_equipment import (
    Isam_equipmentFacts,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.read import normalize

from . import targeted_harness as harness
from .isam_module import set_module_args
from .test_isam_read import run_read
from .test_node_reads import END, FIXTURE, Conn, node_replies


def device(**override):
    replies = node_replies(FIXTURE)
    replies[node_reads.whole_command("isam_equipment")] = FIXTURE
    replies.update(override)
    return Conn(replies)


def equipment_read(monkeypatch, conn, **read):
    request = dict({"resource": "isam_equipment"}, **read)
    return run_read(monkeypatch, [request], conn)["reads"][0]


def test_the_sections_of_the_registry_are_the_module_options_and_nodes():
    sections = node_reads.section_names("isam_equipment")
    config_options = set(Isam_equipmentArgs.argument_spec["config"]["options"])
    assert set(sections) == config_options
    assert set(node_reads.SECTION_NODES["isam_equipment"].values()) == set(node_reads.EQUIPMENT_NODES)


def test_a_selected_section_reads_only_its_node(monkeypatch):
    conn = device()
    read = equipment_read(monkeypatch, conn, sections=["slots"])
    assert conn.sent == [node_reads.node_command("isam_equipment", "slot")]
    assert read["status"] == "ok" and read["sections"] == ["slots"] and read["ids"] == []
    assert list(read["data"]) == ["slots"]
    whole = equipment_read(monkeypatch, device())
    assert read["data"]["slots"] == whole["data"]["slots"] and read["data"]["slots"]


def test_excluding_a_section_reads_every_other_node(monkeypatch):
    conn = device()
    read = equipment_read(monkeypatch, conn, sections=["!diagnostics_sfp"])
    skipped = node_reads.node_command("isam_equipment", "diagnostics sfp")
    assert skipped not in conn.sent and len(conn.sent) == len(node_reads.EQUIPMENT_NODES) - 1
    assert "diagnostics_sfp" not in read["data"] and {"shelves", "slots"} <= set(read["data"])


@pytest.mark.parametrize("requested,expected", [
    (None, None), ([], None), (["all"], list(node_reads.section_names("isam_equipment"))),
    (["slots", "shelves"], ["shelves", "slots"]),  # registry order, not request order
    (["all", "!slots", "!fan_tray"], [n for n in node_reads.section_names("isam_equipment")
                                      if n not in ("slots", "fan_tray")]),
    (["!racks"], [n for n in node_reads.section_names("isam_equipment")
                                                if n != "racks"]),
    (["slots", "slots"], ["slots"]),
])
def test_sections_are_resolved_like_gather_subset(requested, expected):
    resolved = node_reads.resolve_sections("isam_equipment", requested)
    assert resolved == expected


@pytest.mark.parametrize("requested", [["nonsense"], ["!nonsense"], ["!all"], ["slots", "!slots"],
                                       ["!slots", "slots"], ["slot"], "slots", [1], 5, {"slots": 1}])
def test_a_bad_selection_is_refused(requested):
    with pytest.raises(ValueError):
        node_reads.resolve_sections("isam_equipment", requested)


def test_the_default_still_reads_every_node_and_returns_every_section(monkeypatch):
    conn = device()
    read = equipment_read(monkeypatch, conn)
    assert conn.sent == [node_reads.node_command("isam_equipment", n) for n in node_reads.EQUIPMENT_NODES]
    assert {"shelves", "slots"} <= set(read["data"])


def test_a_failing_node_falls_back_to_the_whole_read_and_keeps_only_the_section(monkeypatch):
    slot = node_reads.node_command("isam_equipment", "slot")
    conn = device(**{slot: ConnectionError("invalid token")})
    read = equipment_read(monkeypatch, conn, sections=["slots"])
    assert conn.sent == [slot, node_reads.whole_command("isam_equipment")]
    assert read["status"] == "ok" and list(read["data"]) == ["slots"] and read["data"]["slots"]


def test_a_section_of_nothing_is_an_empty_section(monkeypatch):
    rack = node_reads.node_command("isam_equipment", "rack")
    read = equipment_read(monkeypatch, device(**{rack: "#" + "-" * 79}), sections=["racks"])
    assert read["status"] == "ok" and read["data"] == {"racks": []}


@pytest.mark.parametrize("read", [
    {"resource": "isam_equipment", "sections": ["nonsense"]},
    {"resource": "isam_equipment", "sections": ["slots"], "section": "slots", "ids": ["lt:1/1/1"]},
    {"resource": "isam_equipment", "sections": ["slots"], "section": "slots"},
    {"resource": "vlans", "sections": ["config"]},  # no named sections
    {"kind": "operational", "resource": "ont_status", "sections": ["slots"]},
])
def test_other_selections_are_refused(read):
    with pytest.raises(Exception):
        normalize(read)


def test_a_section_without_ids_is_still_refused():
    with pytest.raises(Exception, match="section without ids"):
        normalize({"resource": "isam_equipment", "section": "slots"})


def test_a_named_section_cannot_be_mixed_with_named_instances():
    module = type("M", (), {"params": {"state": "gathered", "sections": ["slots"],
                                       "config": {"slots": [{"id": "lt:1/1/1"}]}}})()
    with pytest.raises(ValueError, match="cannot be combined"):
        Isam_equipmentFacts(module).get_config(Conn({}))


def test_the_module_accepts_sections_only_to_gather(monkeypatch):
    module = importlib.import_module("ansible_collections.nokia.isam.plugins.modules.isam_equipment")

    def fail_json(self, **result):
        raise harness._ModuleDone(dict(result, failed=True))

    monkeypatch.setattr(basic.AnsibleModule, "fail_json", fail_json)
    set_module_args({"state": "merged", "config": {"slots": [{"id": "lt:1/1/1"}]}, "sections": ["slots"]}, True)
    with pytest.raises(harness._ModuleDone) as done:
        module.main()
    assert "only valid with state=gathered" in done.value.result["msg"]


def test_the_whole_read_failing_too_stays_an_error(monkeypatch):
    slot = node_reads.node_command("isam_equipment", "slot")
    whole = node_reads.whole_command("isam_equipment")
    conn = device(**{slot: ConnectionError("invalid token"), whole: ConnectionError("invalid token")})
    read = equipment_read(monkeypatch, conn, sections=["slots"])
    assert read["status"] == "error" and "data" not in read


def test_a_non_list_selection_is_a_refused_request_not_a_crash():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.read import ReadRequestError
    for bad in (5, "slots", {"slots": 1}):
        with pytest.raises(ReadRequestError):
            normalize({"resource": "isam_equipment", "sections": bad})


# --- equipment_onts: the same selection, its own nodes ------------------------------------

from pathlib import Path  # noqa: E402

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.equipment_onts.equipment_onts import (  # noqa: E402
    Equipment_ontsArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.equipment_onts.equipment_onts import (  # noqa: E402
    Equipment_ontsFacts,
)

ONT_FIXTURE = (Path(__file__).parents[4] / "fixtures/equipment_onts/r6.2.04m/output.txt").read_text()


def ont_device(**override):
    replies = {node_reads.whole_command("equipment_onts"): ONT_FIXTURE + "\n" + END}
    for node, command in node_reads.NODE_READS["equipment_onts"].items():
        prefix = "configure equipment ont %s " % node
        replies[command] = "\n".join([line for line in ONT_FIXTURE.splitlines() if line.startswith(prefix)] + [END])
    replies.update(override)
    return Conn(replies)


def ont_read(monkeypatch, conn, **read):
    return run_read(monkeypatch, [dict({"resource": "equipment_onts"}, **read)], conn)["reads"][0]


def test_the_equipment_onts_sections_are_its_config_options_and_nodes():
    sections = node_reads.section_names("equipment_onts")
    assert set(sections) == set(Equipment_ontsArgs.argument_spec["config"]["options"])
    assert set(node_reads.SECTION_NODES["equipment_onts"].values()) <= set(node_reads.EQUIPMENT_ONT_NODES)
    assert Equipment_ontsArgs.argument_spec["sections"] == {"type": "list", "elements": "str"}


def test_ont_slots_alone_read_only_the_slot_node_and_equal_the_whole_read(monkeypatch):
    conn = ont_device()
    read = ont_read(monkeypatch, conn, sections=["slots"])
    assert conn.sent == [node_reads.node_command("equipment_onts", "slot")]
    whole = ont_read(monkeypatch, ont_device())
    assert read["status"] == "ok" and list(read["data"]) == ["slots"]
    assert read["data"]["slots"] == whole["data"]["slots"] and read["data"]["slots"]


def test_every_ont_section_but_interfaces_skips_the_interface_node(monkeypatch):
    conn = ont_device()
    read = ont_read(monkeypatch, conn, sections=["!interfaces"])
    assert node_reads.node_command("equipment_onts", "interface") not in conn.sent
    assert "interfaces" not in read["data"] and "slots" in read["data"]


def test_the_default_ont_read_is_still_the_one_whole_read(monkeypatch):
    conn = ont_device()
    ont_read(monkeypatch, conn)
    assert conn.sent == [node_reads.whole_command("equipment_onts")]


def test_a_failing_ont_node_falls_back_and_keeps_only_the_section(monkeypatch):
    slot = node_reads.node_command("equipment_onts", "slot")
    conn = ont_device(**{slot: ConnectionError("invalid token")})
    read = ont_read(monkeypatch, conn, sections=["slots"])
    assert conn.sent == [slot, node_reads.whole_command("equipment_onts")]
    assert list(read["data"]) == ["slots"] and read["data"]["slots"]


def test_ont_sections_cannot_be_mixed_with_named_instances():
    module = type("M", (), {"params": {"state": "gathered", "sections": ["slots"],
                                       "config": {"interfaces": [{"ont_idx": "1/1/1/1/1"}]}}})()
    with pytest.raises(ValueError, match="cannot be combined"):
        Equipment_ontsFacts(module).get_config(Conn({}))


@pytest.mark.parametrize("name,family", [("isam_equipment", "isam_equipment"),
                                         ("isam_equipment_onts", "equipment_onts")])
def test_both_modules_refuse_sections_outside_gathered_and_bad_selections(monkeypatch, name, family):
    module = importlib.import_module("ansible_collections.nokia.isam.plugins.modules." + name)

    def fail_json(self, **result):
        raise harness._ModuleDone(dict(result, failed=True))

    monkeypatch.setattr(basic.AnsibleModule, "fail_json", fail_json)
    first = node_reads.section_names(family)[0]
    for args, message in (({"state": "deleted", "sections": [first]}, "only valid with state=gathered"),
                          ({"state": "gathered", "sections": ["nonsense"]}, "unknown")):
        set_module_args(args, True)
        with pytest.raises(harness._ModuleDone) as done:
            module.main()
        assert message in done.value.result["msg"]
