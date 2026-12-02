"""isam_change: equivalence with the family modules, per family and per state.

For every supported family and every state (merged, replaced, deleted), one
isam_change call in check mode gives, step by step, exactly what one family module
call per write step gives on the same device, and offline (running_config, every
family as its module gathers it) gives the same commands as check mode with no
device at all. A write gives the same commands per step and leaves the same
device as the family module calls. Device lines and values are synthetic
(AGENTS.md sanitization); the neighbour instance makes filtering by identity in
read_requests/step_have part of every case.
"""
import json

import pytest

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import TARGETED_WRITES
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.write_order import write_steps

from . import targeted_harness as harness
from .test_isam_change import MODULES, Device, NoDevice, _run, run_change

ONT, SIB = "1/1/5/1/3", "1/1/5/1/30"
UNI, SIB_UNI = ONT + "/1/1", SIB + "/1/1"
PON, PON_SIB = "1/1/5/3", "1/1/5/30"

# One case per supported family: the device lines of the target instance, the lines of
# a neighbour instance (same shape, only the identity differs), and, per state, the
# family's own config an isam_change operation names for that family. Every config
# differs from what the device holds, so every state has commands to compute.
CASES = {
    "ani_onts": {
        "lines": ["configure ani ont tca-thresh %s lower-optical-th -28" % ONT],
        "sibling": ["configure ani ont tca-thresh %s lower-optical-th -27" % SIB],
        "sibling_markers": [SIB],
        "merged": [{"ont_idx": ONT, "lower_optical_th": -27}],
        "replaced": [{"ont_idx": ONT, "lower_optical_th": -30}],
        "deleted": [{"ont_idx": ONT}],
    },
    "bridges": {
        "lines": ["configure bridge port %s max-unicast-mac 5 pvid 99" % UNI,
                  "configure bridge port %s vlan-id 99" % UNI],
        "sibling": ["configure bridge port %s max-unicast-mac 6 pvid 88" % SIB_UNI,
                    "configure bridge port %s vlan-id 88" % SIB_UNI],
        "sibling_markers": [SIB_UNI],
        "merged": {"port": [{"port": UNI, "max-unicast-mac": 7, "pvid": 99, "vlan_id": [{"id": "99"}]}]},
        "replaced": {"port": [{"port": UNI, "pvid": 99, "vlan_id": [{"id": "99"}]}]},
        "deleted": {"port": [{"port": UNI}]},
    },
    "equipment_onts": {
        "lines": ["configure equipment ont interface %s sw-ver-pland auto admin-state up" % ONT,
                  "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % ONT],
        "sibling": ["configure equipment ont interface %s sw-ver-pland auto admin-state up" % SIB,
                    "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % SIB],
        "sibling_markers": [SIB],
        "merged": {"interfaces": [{"ont_idx": ONT, "sw_ver_pland": "auto", "admin_state": "down"}],
                   "slots": [{"ont_slot_idx": ONT + "/1", "planned_card_type": "ethernet",
                              "plndnumdataports": 2, "plndnumvoiceports": 0}]},
        "replaced": {"interfaces": [{"ont_idx": ONT, "sw_ver_pland": "auto"}],
                     "slots": [{"ont_slot_idx": ONT + "/1", "planned_card_type": "ethernet"}]},
        "deleted": {"interfaces": [{"ont_idx": ONT}], "slots": [{"ont_slot_idx": ONT + "/1"}]},
    },
    "ethernet_onts": {
        "lines": ["configure ethernet ont %s auto-detect auto admin-state up" % UNI],
        "sibling": ["configure ethernet ont %s auto-detect auto admin-state down" % SIB_UNI],
        "sibling_markers": [SIB_UNI],
        "merged": [{"uni_idx": UNI, "auto_detect": "auto", "admin_state": "down"}],
        "replaced": [{"uni_idx": UNI, "auto_detect": "auto"}],
        "deleted": [{"uni_idx": UNI}],
    },
    # two levels of one family (UNI and ONT port) in one operation: several steps.
    "interfaces": {
        "lines": ["configure interface port uni:%s admin-up user CUST-1" % UNI,
                  "configure interface port ont:%s admin-up" % ONT],
        "sibling": ["configure interface port uni:%s admin-up" % SIB_UNI,
                    "configure interface port ont:%s admin-up" % SIB],
        "sibling_markers": [SIB, SIB_UNI],
        "merged": [{"name": "uni:" + UNI, "admin_up": True, "user": "CUST-2"},
                   {"name": "ont:" + ONT, "admin_up": True, "link_updown_trap": True}],
        "replaced": [{"name": "uni:" + UNI, "admin_up": True}],
        "deleted": [{"name": "uni:" + UNI}, {"name": "ont:" + ONT}],
    },
    "isam_arp_relay": {
        "lines": ["configure arp-relay statistics vlan-port:%s:10" % UNI],
        "sibling": ["configure arp-relay statistics vlan-port:%s:20" % SIB_UNI],
        "sibling_markers": [SIB_UNI],
        "merged": [{"name": "vlan-port:%s:10" % UNI, "statistics": False}],
        "replaced": [{"name": "vlan-port:%s:10" % UNI}],
        "deleted": [{"name": "vlan-port:%s:10" % UNI}],
    },
    "isam_dhcp_relay": {
        "lines": ["configure dhcp-relay port-stats vlan-port:%s:10" % UNI],
        "sibling": ["configure dhcp-relay port-stats vlan-port:%s:20" % SIB_UNI],
        "sibling_markers": [SIB_UNI],
        "merged": [{"name": "vlan-port:%s:10" % UNI, "port_stats": False, "v6_port_stats": True}],
        "replaced": [{"name": "vlan-port:%s:10" % UNI}],
        "deleted": [{"name": "vlan-port:%s:10" % UNI}],
    },
    # not in TARGETED_WRITES (read whole) and several sections in one operation.
    # merged creates a new shelf and edits the rack: re-planning an existing shelf or
    # slot is refused by the family itself (device rule: plan only unplanned equipment).
    "isam_equipment": {
        "lines": ["configure equipment shelf 1/1 planned-type ralt-a",
                  "configure equipment slot lt:1/1/5 planned-type fglt-b unlock",
                  "configure equipment rack 1 description Row-A"],
        "sibling": ["configure equipment shelf 1/2 planned-type ralt-b",
                    "configure equipment slot lt:1/1/30 planned-type fglt-b unlock",
                    "configure equipment rack 2 description Row-B"],
        "sibling_markers": ["1/2", "lt:1/1/30", "Row-B"],
        "merged": {"shelves": [{"id": "1/5", "planned_type": "ralt-c"}],
                   "slots": [{"id": "lt:1/1/5", "planned_type": "fglt-b", "unlock": True}],
                   "racks": [{"id": "1", "description": "Row-A2"}]},
        "replaced": {"shelves": [{"id": "1/1"}], "slots": [{"id": "lt:1/1/5", "planned_type": "fglt-b"}]},
        "deleted": {"shelves": [{"id": "1/1"}], "racks": [{"id": "1"}]},
    },
    "ntp_onts": {
        "lines": ["configure ntp ont %s client-state on" % ONT],
        "sibling": ["configure ntp ont %s client-state on" % SIB],
        "sibling_markers": [SIB],
        "merged": [{"ont_id": ONT, "client_state": "off"}],
        "replaced": [{"ont_id": ONT}],
        "deleted": [{"ont_id": ONT}],
    },
    "pon_interfaces": {
        # admin-state up and fec-dn disable are the device defaults (omitted in flat),
        # so the line names a configured attribute: replaced then has something to
        # reset. Identity-only deleted computes nothing here by the family's contract
        # (a PON is a hardware resource, see its config class) -- pinned as equality.
        "lines": ["configure pon interface %s pon-tag TEST-A" % PON],
        "sibling": ["configure pon interface %s pon-tag TEST-B" % PON_SIB],
        "sibling_markers": [PON_SIB],
        "merged": [{"name": PON, "admin_state": "down"}],
        "replaced": [{"name": PON, "admin_state": "up"}],
        "deleted": [{"name": PON}],
    },
    "qos_interfaces": {
        "lines": ["configure qos interface %s scheduler-node name:A" % UNI],
        "sibling": ["configure qos interface %s scheduler-node name:B" % SIB_UNI],
        "sibling_markers": [SIB_UNI],
        "merged": [{"name": UNI, "scheduler_node": "name:B"}],
        "replaced": [{"name": UNI, "scheduler_node": "name:C"}],
        "deleted": [{"name": UNI}],
    },
    # not in TARGETED_WRITES (read whole): profiles of two types, one to change, one new.
    "qos_profiles": {
        "lines": ["configure qos profiles queue SN_Alpha queue-type red:1:2:3",
                  "configure qos profiles shaper SN_Shape committed-info-rate 1000 excess-info-rate 2000"],
        "sibling": ["configure qos profiles queue SN_Beta queue-type red:4:5:6"],
        "sibling_markers": ["SN_Beta"],
        "merged": [{"profile_type": "queue", "name": "SN_Alpha", "queue-type": "red:9:9:9"},
                   {"profile_type": "rate-limit", "name": "SN_Rate", "total-rate": 80, "total-burst": 100}],
        "replaced": [{"profile_type": "shaper", "name": "SN_Shape", "committed-info-rate": 1500}],
        "deleted": [{"profile_type": "queue", "name": "SN_Alpha"}],
    },
}

FAMILY_STATES = [(family, state) for family in sorted(CASES) for state in ("merged", "replaced", "deleted")]

# isam_arp_relay and isam_dhcp_relay have no offline action states: their config classes
# sit on netcommon's plain ResourceModule (which only reads running_config for parsed),
# their facts classes always read the connection, and their argspecs even make config
# and running_config mutually exclusive (parsed only). isam_change refuses a call naming
# them with running_config before anything is computed (below); check mode is pinned for
# them as for every other family.
NO_OFFLINE_FAMILIES = ("isam_arp_relay", "isam_dhcp_relay")


def offline_params():
    return [pytest.param(family, state) for family, state in FAMILY_STATES if family not in NO_OFFLINE_FAMILIES]


def family_module(family):
    return MODULES[family]


def whole_reads(monkeypatch, family):
    """The whole-family read commands of the family module; on the fake device they
    answer empty when no line matches (the sections simply hold nothing)."""
    return harness.full_commands(monkeypatch, {"module": family_module(family)})


def steps_of(op):
    phase = "delete" if op["state"] == "deleted" else "create"
    return write_steps(json.loads(json.dumps(op["config"])), phase)["steps"]


def gathered_whole(monkeypatch, family, lines, full):
    """What the family module returns for ``state: gathered`` on this device."""
    result = harness.gathered(monkeypatch, {"module": family_module(family)}, None, Device(lines, full=full))
    assert not result.get("failed"), result
    return result["gathered"]


def reference_writes(monkeypatch, ops, lines, full=(), supersede=(), check_mode=True):
    """One family module call per write step on one device; (steps, device) with one
    entry per step: (resource, commands, verification)."""
    device = Device(lines, full=list(full), supersede=list(supersede))
    steps = []
    for op in ops:
        for step in steps_of(op):
            result = _run(monkeypatch, family_module(step["resource"]),
                          {"state": op["state"], "config": step["config"]}, device, check_mode)
            assert not result.get("failed"), (step, result)
            steps.append((step["resource"], result.get("commands") or [], result.get("verification")))
    return steps, device


@pytest.mark.parametrize("family,state", FAMILY_STATES, ids=["%s/%s" % fs for fs in FAMILY_STATES])
def test_check_mode_equals_the_family_modules_for_every_family_and_state(monkeypatch, family, state):
    """One isam_change call reads once and computes every step offline against that
    read; the steps and commands equal those of one family module call per write step."""
    case = CASES[family]
    full = whole_reads(monkeypatch, family)
    lines = case["lines"] + case["sibling"]
    ops = [{"state": state, "config": {family: case[state]}}]

    # reference: one family module call per write step, each reading the device itself.
    expected, _ = reference_writes(monkeypatch, ops, lines, full=full)

    device = Device(lines, full=full)
    result = run_change(monkeypatch, {"operations": ops}, device)
    assert not result.get("failed"), result
    assert all(step["status"] == "ok" for step in result["steps"])
    assert [(step["resource"], step["commands"]) for step in result["steps"]] == [
        (resource, commands) for resource, commands, _ in expected]
    assert device.writes == []
    # only the instances the steps name are read; the neighbour is never asked for.
    if family in TARGETED_WRITES:
        for marker in case["sibling_markers"]:
            assert not any(marker in command for command in device.commands), device.commands
    # no command touches the neighbour instance.
    for marker in case["sibling_markers"]:
        assert marker not in json.dumps([step["commands"] for step in result["steps"]])


@pytest.mark.parametrize("family,state", offline_params(),
                         ids=["%s/%s" % (f, s) for f, s in FAMILY_STATES if f not in NO_OFFLINE_FAMILIES])
def test_offline_equals_check_mode_for_every_family_and_state(monkeypatch, family, state):
    """Offline (running_config, the family as its module gathers it, with the neighbour
    in it) gives the same steps and commands as check mode, and no device access at all:
    step_have must filter by identity, in the order the step names the instances."""
    case = CASES[family]
    full = whole_reads(monkeypatch, family)
    lines = case["lines"] + case["sibling"]
    ops = [{"state": state, "config": {family: case[state]}}]

    on_device = run_change(monkeypatch, {"operations": ops}, Device(lines, full=full))
    assert not on_device.get("failed"), on_device
    running = {family: gathered_whole(monkeypatch, family, lines, full)}
    offline = run_change(monkeypatch, {"operations": ops, "running_config": running}, NoDevice())
    assert not offline.get("failed"), offline
    assert [(step["resource"], step["commands"]) for step in offline["steps"]] == [
        (step["resource"], step["commands"]) for step in on_device["steps"]]
    assert offline["changed"] is False and offline["reads"] == []
    for marker in case["sibling_markers"]:
        assert marker not in json.dumps([step["commands"] for step in offline["steps"]])


@pytest.mark.parametrize("family,state", [(f, s) for f in NO_OFFLINE_FAMILIES for s in ("merged", "replaced", "deleted")],
                         ids=["%s/%s" % (f, s) for f in NO_OFFLINE_FAMILIES for s in ("merged", "replaced", "deleted")])
def test_offline_refuses_a_family_without_offline_action_states(monkeypatch, family, state):
    """The whole call is refused before anything is computed, naming the family;
    nothing is read, nothing is sent (the fake device doubles as the witness)."""
    case = CASES[family]
    full = whole_reads(monkeypatch, family)
    lines = case["lines"] + case["sibling"]
    running = {family: gathered_whole(monkeypatch, family, lines, full)}
    device = Device(lines, full=full)
    result = run_change(monkeypatch, {"operations": [{"state": state, "config": {family: case[state]}}],
                                      "running_config": running}, device)
    assert result.get("failed"), result
    assert family in result["msg"] and "cannot be computed offline; check them on the device" in result["msg"], result
    assert result["changed"] is False
    assert not result.get("steps"), result  # refused before the steps are computed
    assert device.commands == [] and device.writes == []


def test_offline_refuses_the_whole_call_when_only_one_family_cannot_be_computed(monkeypatch):
    """A call naming an offline-capable family together with one that is not: the whole
    call is refused, so the offline-capable family is not computed against a state the
    caller would then doubt."""
    lines = CASES["ani_onts"]["lines"] + CASES["ani_onts"]["sibling"]
    running = {"ani_onts": gathered_whole(monkeypatch, "ani_onts", lines, whole_reads(monkeypatch, "ani_onts")),
               "isam_arp_relay": CASES["isam_arp_relay"]["merged"]}
    device = Device(lines)
    result = run_change(monkeypatch, {"operations": [{"state": "merged", "config": {
        "ani_onts": CASES["ani_onts"]["merged"], "isam_arp_relay": CASES["isam_arp_relay"]["merged"]}}],
        "running_config": running}, device)
    assert result.get("failed") and "isam_arp_relay cannot be computed offline" in result["msg"], result
    assert device.commands == [] and device.writes == []


def test_every_case_actually_has_commands_to_compute(monkeypatch):
    """Guards the equivalence tests above: a case whose every state computed nothing
    would make them pass vacuously. (An identity-only deleted may legitimately compute
    nothing where the family has no removable object and no identity-only reset: PON
    interfaces are hardware resources, see its config class.)"""
    for family, case in CASES.items():
        full = whole_reads(monkeypatch, family)
        commands = {}
        for state in ("merged", "replaced", "deleted"):
            ops = [{"state": state, "config": {family: case[state]}}]
            steps, _ = reference_writes(monkeypatch, ops, case["lines"] + case["sibling"], full=full)
            commands[state] = any(line for _resource, cmds, _v in steps for line in cmds)
        assert commands["merged"], family
        assert commands["deleted"] or commands["replaced"], (family, commands)


# --- write equivalence --------------------------------------------------------------------

WRITE_CASES = {
    # a QoS profile created next to existing ones (family read whole).
    "profile-created": {
        "ops": [{"state": "merged", "config": {"qos_profiles": [
            {"profile_type": "queue", "name": "SN_Gamma", "queue-type": "red:7:8:9"}]}}],
        "lines": ["configure qos profiles queue SN_Beta queue-type red:4:5:6",
                  "configure qos profiles queue SN_Alpha queue-type red:1:2:3"],
    },
    # an ONT removed (equipment_onts: shutdown prelude, verified by operational reads,
    # then the slot and interface removals); the fake device rewrites the flat line of
    # the node instance the shutdown updates (supersede), as the device keeps one line.
    "ont-removed": {
        "ops": [{"state": "deleted", "config": {"equipment_onts": {
            "interfaces": [{"ont_idx": ONT}], "slots": [{"ont_slot_idx": ONT + "/1"}]}}}],
        "lines": ["configure equipment ont interface %s sw-ver-pland auto admin-state up" % ONT,
                  "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % ONT,
                  "configure equipment ont interface %s sw-ver-pland auto admin-state up" % SIB,
                  "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % SIB],
        "supersede": ["configure equipment ont interface %s " % ONT, "configure equipment ont slot %s/1 " % ONT],
    },
    # a field changed on an existing UNI with replaced (a targeted-write family).
    "field-replaced": {
        "ops": [{"state": "replaced", "config": {"ethernet_onts": [
            {"uni_idx": UNI, "auto_detect": "auto", "admin_state": "up"}]}}],
        "lines": ["configure ethernet ont %s auto-detect auto admin-state down" % UNI,
                  "configure ethernet ont %s auto-detect auto admin-state down" % SIB_UNI],
        "supersede": ["configure ethernet ont %s " % UNI],
    },
}


@pytest.mark.parametrize("name", sorted(WRITE_CASES))
def test_a_write_sends_the_same_commands_and_leaves_the_same_device(monkeypatch, name):
    case = WRITE_CASES[name]
    lines = case["lines"]
    full = set()
    for op in case["ops"]:
        for step in steps_of(op):
            full |= whole_reads(monkeypatch, step["resource"])
    supersede = case.get("supersede", ())

    expected, ref_device = reference_writes(monkeypatch, case["ops"], lines, full=full, supersede=supersede,
                                            check_mode=False)
    device = Device(lines, full=list(full), supersede=list(supersede))
    result = run_change(monkeypatch, {"operations": case["ops"]}, device, check_mode=False)
    assert not result.get("failed"), result

    # the same commands per step, with the same verification of every step.
    assert [(step["resource"], step["commands"], step.get("verification")) for step in result["steps"]] == expected
    # the device was written the same way and holds the same configuration afterwards.
    assert device.writes == ref_device.writes
    assert device.lines == ref_device.lines


def test_write_ont_removal_shuts_the_ont_down_before_removing_it(monkeypatch):
    """The operational shutdown verification of equipment_onts runs unchanged inside a
    write step: the fake device confirms admin-state down only after the shutdown lines
    were sent, so the removals can only follow them."""
    case = WRITE_CASES["ont-removed"]
    device = Device(case["lines"], supersede=list(case["supersede"]))
    result = run_change(monkeypatch, {"operations": case["ops"]}, device, check_mode=False)
    assert not result.get("failed"), result
    shutdowns = [line for line in device.writes if "admin-state down" in line]
    removals = [line for line in device.writes if " no interface " in line or " no slot " in line]
    assert len(shutdowns) == 2 and len(removals) == 2, device.writes
    assert max(device.writes.index(line) for line in shutdowns) < min(device.writes.index(line) for line in removals)
    assert all(step["status"] == "ok" for step in result["steps"])
