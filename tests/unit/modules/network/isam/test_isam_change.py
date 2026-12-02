"""isam_change: several families of one MSAN in one call, in the device's order.

The reference is what a caller does without it: one family module call per write step
(topology write order), each reading the device itself. In check mode isam_change must
give exactly those commands, step by step, from one read.
"""
import importlib
import json
import sys

import pytest
from ansible.module_utils import basic
from ansible.module_utils.common.parameters import remove_values

from ansible_collections.nokia.isam.plugins.module_utils.network.isam import change
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.write_order import write_steps

from . import targeted_harness as harness
from .isam_module import set_module_args

SRC, DST = "1/1/5/1/3", "1/1/5/2/3"
MODULES = {
    "ani_onts": "isam_ani_onts", "bridges": "isam_bridges", "equipment_onts": "isam_equipment_onts",
    "ethernet_onts": "isam_ethernet_onts", "interfaces": "isam_interfaces", "ntp_onts": "isam_ntp_onts",
    "qos_interfaces": "isam_qos_interfaces",
}


def ont_lines(ont):
    """The flat configuration of one ONT with one UNI (synthetic values)."""
    uni = ont + "/1/1"
    return [
        "configure equipment ont interface %s sw-ver-pland auto admin-state up" % ont,
        "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % ont,
        "configure ani ont tca-thresh %s lower-optical-th -28" % ont,
        "configure ntp ont %s client-state on" % ont,
        "configure ethernet ont %s auto-detect auto admin-state up" % uni,
        "configure interface port uni:%s admin-up" % uni,
        "configure bridge port %s max-unicast-mac 5 pvid 99" % uni,
        "configure bridge port %s vlan-id 99" % uni,
        "configure qos interface %s scheduler-node name:A" % uni,
    ]


def identities(ont):
    uni = ont + "/1/1"
    return {
        "equipment_onts": {"interfaces": [{"ont_idx": ont}], "slots": [{"ont_slot_idx": ont + "/1"}]},
        "ani_onts": [{"ont_idx": ont}],
        "ntp_onts": [{"ont_id": ont}],
        "ethernet_onts": [{"uni_idx": uni}],
        "interfaces": [{"name": "uni:" + uni}],
        "bridges": {"port": [{"port": uni}]},
        "qos_interfaces": [{"name": uni}],
    }


class Device(harness.Device):
    """harness.Device that also takes writes: each accepted line becomes configuration
    (``effects`` adds what the device creates by itself); ``refuse`` rejects a line."""

    def __init__(self, lines, effects=None, refuse=None):
        super(Device, self).__init__(list(lines))
        self.writes, self.effects, self.refuse = [], effects or {}, refuse

    def edit_config(self, candidate=None, **kwargs):
        for line in candidate:
            if self.refuse and self.refuse in line:
                raise Exception("Error : invalid token")
            self.writes.append(line)
            self.lines.append(line)
            for marker, created in self.effects.items():
                if marker in line:
                    self.lines.extend(created)
        return {"response": [""] * len(candidate)}


def _run(monkeypatch, module_name, args, device, check_mode):
    module = importlib.import_module("ansible_collections.nokia.isam.plugins.modules." + module_name)
    importlib.import_module("ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts")

    # As the real exit_json/fail_json: the values marked no_log are masked in the result.
    def exit_json(self, **result):
        raise harness._ModuleDone(remove_values(result, self.no_log_values))

    def fail_json(self, **result):
        raise harness._ModuleDone(remove_values(dict(result, failed=True), self.no_log_values))

    with monkeypatch.context() as patch:
        for name, loaded in tuple(sys.modules.items()):
            if name.startswith("ansible_collections.") and hasattr(loaded, "get_resource_connection"):
                patch.setattr(loaded, "get_resource_connection", lambda *a, **kw: device)
        patch.setattr(basic.AnsibleModule, "exit_json", exit_json)
        patch.setattr(basic.AnsibleModule, "fail_json", fail_json)
        set_module_args(dict(args, _ansible_check_mode=check_mode), True)
        with pytest.raises(harness._ModuleDone) as result:
            module.main()
        return result.value.result


def run_change(monkeypatch, args, device, check_mode=True):
    return _run(monkeypatch, "isam_change", args, device, check_mode)


def source_config(monkeypatch):
    """The source ONT's configuration as the family modules gather it."""
    device = Device(ont_lines(SRC))
    config = {}
    for resource, named in identities(SRC).items():
        result = _run(monkeypatch, MODULES[resource], {"state": "gathered", "config": named}, device, True)
        assert not result.get("failed"), result
        config[resource] = result["gathered"]
    return config


def move(monkeypatch):
    """The operations of moving the ONT SRC to DST: create the target, remove the source."""
    target = json.loads(json.dumps(source_config(monkeypatch)).replace(SRC, DST))
    return [{"state": "merged", "config": target}, {"state": "deleted", "config": identities(SRC)}]


def reference(monkeypatch, ops, lines):
    """One family module call per write step, each on its own fresh read (check mode)."""
    device = Device(lines)
    steps = []
    for op in ops:
        for step in write_steps(json.loads(json.dumps(op["config"])), "create" if op["state"] != "deleted" else "delete")["steps"]:
            result = _run(monkeypatch, MODULES[step["resource"]], {"state": op["state"], "config": step["config"]}, device, True)
            assert not result.get("failed"), (step, result)
            steps.append((step["resource"], result.get("commands") or []))
    return steps, device


def test_check_mode_gives_the_commands_of_the_family_modules_step_by_step(monkeypatch):
    ops = move(monkeypatch)
    expected, _ = reference(monkeypatch, ops, ont_lines(SRC))
    device = Device(ont_lines(SRC))
    result = run_change(monkeypatch, {"operations": ops}, device)
    assert not result.get("failed"), result
    assert [(step["resource"], step["commands"]) for step in result["steps"]] == expected
    assert all(step["status"] == "ok" for step in result["steps"])
    assert result["changed"] is True
    assert device.writes == []
    # The commands are real: the target is created and the source removed.
    commands = [line for step in result["steps"] for line in step["commands"]]
    assert any(DST in line for line in commands) and any(SRC in line for line in commands)


def test_every_instance_is_read_once(monkeypatch):
    ops = move(monkeypatch)
    _, ref_device = reference(monkeypatch, ops, ont_lines(SRC))
    device = Device(ont_lines(SRC))
    run_change(monkeypatch, {"operations": ops}, device)
    assert len(device.commands) == len(set(device.commands)), device.commands
    assert len(device.commands) < len(ref_device.commands)
    assert set(device.commands) <= set(ref_device.commands)


def test_one_operation_with_state_and_config(monkeypatch):
    result = run_change(monkeypatch, {"state": "deleted", "config": identities(SRC)}, Device(ont_lines(SRC)))
    assert not result.get("failed"), result
    assert {step["operation"] for step in result["steps"]} == {0}
    assert {step["state"] for step in result["steps"]} == {"deleted"}


@pytest.mark.parametrize("args, message", [
    ({"config": {"vlans": [{"id": "10"}]}}, "unsupported families vlans"),
    ({"config": {"ani_onts": []}}, "empty config for ani_onts"),
    ({"config": {"ani_onts": [{"ont_idx": SRC, "no_such_field": 1}]}}, "ani_onts:"),
    ({"config": {"ani_onts": [{"ont_idx": SRC}]}, "expected_commands": [["x"], ["y"]]}, "names 2 steps, this change has 1"),
])
def test_a_request_is_refused_before_anything_is_read(monkeypatch, args, message):
    device = Device(ont_lines(SRC))
    result = run_change(monkeypatch, args, device, check_mode=False)
    assert result.get("failed") and message in result["msg"], result
    assert device.commands == [] and device.writes == []


def test_values_a_family_marks_no_log_are_masked(monkeypatch):
    # isam_ntp_onts marks key no_log; isam_change takes the config as a plain dict and
    # must mask the same values as the family module would.
    secret = "S3cr3tKey9"
    args = {"config": {"ntp_onts": [{"ont_id": DST, "key": secret, "key_identifier": 2}]}}
    result = run_change(monkeypatch, args, Device([]))
    assert not result.get("failed"), result
    assert secret not in json.dumps(result)
    assert result["steps"][0]["commands"], result


def test_operations_and_config_exclude_each_other(monkeypatch):
    result = run_change(monkeypatch, {"config": identities(SRC), "operations": [{"state": "merged", "config": identities(SRC)}]},
                        Device([]))
    assert result.get("failed") and "mutually exclusive" in result["msg"]


# --- writes -------------------------------------------------------------------------------

def create_target(monkeypatch):
    ops = move(monkeypatch)
    return [ops[0]]


def test_a_write_sends_the_steps_against_the_device_as_it_is_after_the_previous_ones(monkeypatch):
    ops = create_target(monkeypatch)
    checked = run_change(monkeypatch, {"operations": ops}, Device([]))
    approved = [step["commands"] for step in checked["steps"]]
    # Creating the ONT makes the device create its ANI entry with the same value itself.
    ani = "configure ani ont tca-thresh %s lower-optical-th -28" % DST
    device = Device([], effects={"configure equipment ont interface %s" % DST: [ani]})
    result = run_change(monkeypatch, {"operations": ops, "expected_commands": approved}, device, check_mode=False)
    assert not result.get("failed"), result
    assert result["changed"] is True
    by_resource = dict((step["resource"], step) for step in result["steps"])
    assert any(ani in line for line in approved[[s["resource"] for s in checked["steps"]].index("ani_onts")])
    assert by_resource["ani_onts"]["commands"] == []          # the device already had it
    assert not [line for line in device.writes if line.startswith("configure ani ")]
    # Every sent line was approved for its step.
    for step, lines in zip(result["steps"], approved):
        assert all(change.within(line, lines) for line in step["commands"]), (step, lines)
    assert all(step["status"] == "ok" for step in result["steps"])


def test_a_device_changed_since_the_approval_gets_nothing(monkeypatch):
    ops = create_target(monkeypatch)
    checked = run_change(monkeypatch, {"operations": ops}, Device([]))
    approved = [step["commands"] for step in checked["steps"]]
    # Meanwhile someone configured the target UNI's Ethernet port differently.
    device = Device(["configure ethernet ont %s/1/1 auto-detect 1000baset-fd admin-state up" % DST])
    result = run_change(monkeypatch, {"operations": ops, "expected_commands": approved}, device, check_mode=False)
    assert result.get("failed") and "nothing was sent" in result["msg"], result
    assert result["differs"] and device.writes == []
    assert {step["status"] for step in result["steps"]} == {"not_run"}


def test_a_failed_step_stops_the_later_ones(monkeypatch):
    ops = create_target(monkeypatch)
    checked = run_change(monkeypatch, {"operations": ops}, Device([]))
    approved = [step["commands"] for step in checked["steps"]]
    device = Device([], refuse="configure ethernet ont")
    result = run_change(monkeypatch, {"operations": ops, "expected_commands": approved}, device, check_mode=False)
    assert result.get("failed"), result
    statuses = [step["status"] for step in result["steps"]]
    failed = statuses.index("failed")
    assert result["steps"][failed]["resource"] == "ethernet_onts"
    assert set(statuses[:failed]) == {"ok"} and set(statuses[failed + 1:]) == {"not_run"}
    assert result["changed"] is True
    assert result["steps"][failed]["failed_command"].startswith("configure ethernet ont")


def test_a_step_that_would_send_more_than_approved_sends_nothing(monkeypatch):
    uni = DST + "/1/1"
    ops = [{"state": "merged", "config": {"equipment_onts": {"interfaces": [{"ont_idx": DST, "sw_ver_pland": "auto"}],
                                                              "slots": [{"ont_slot_idx": DST + "/1", "planned_card_type": "ethernet",
                                                                         "plndnumdataports": 1, "plndnumvoiceports": 0}]}}},
           {"state": "replaced", "config": {"ethernet_onts": [{"uni_idx": uni, "auto_detect": "auto"}]}}]
    checked = run_change(monkeypatch, {"operations": ops}, Device([]))
    assert not checked.get("failed"), checked
    approved = [step["commands"] for step in checked["steps"]]
    assert approved[-1] == ["configure ethernet ont %s auto-detect auto" % uni]
    # Creating the slot makes the device give the UNI a customer info of its own; replaced
    # would now also remove it, which nobody approved.
    device = Device([], effects={"configure equipment ont slot %s/1" % DST: ['configure ethernet ont %s cust-info "AUTO"' % uni]})
    result = run_change(monkeypatch, {"operations": ops, "expected_commands": approved}, device, check_mode=False)
    assert result.get("failed") and "outside the approved" in result["msg"], result
    last = result["steps"][-1]
    assert last["status"] == "failed" and last["commands"] == []
    assert any("no cust-info" in line for line in last["outside_approval"]), last
    assert not [line for line in device.writes if line.startswith("configure ethernet ont")]
    # The ONT with its slot (one step: consecutive parts of one family) was written.
    assert [step["status"] for step in result["steps"][:-1]] == ["ok"]


def test_a_step_with_nothing_approved_is_neither_read_again_nor_run(monkeypatch):
    ops = create_target(monkeypatch)
    ntp = "configure ntp ont %s client-state on" % DST
    checked = run_change(monkeypatch, {"operations": ops}, Device([ntp]))   # the target's NTP is already there
    approved = [step["commands"] for step in checked["steps"]]
    index = [step["resource"] for step in checked["steps"]].index("ntp_onts")
    assert approved[index] == []
    device = Device([ntp])
    result = run_change(monkeypatch, {"operations": ops, "expected_commands": approved}, device, check_mode=False)
    assert not result.get("failed"), result
    assert result["steps"][index]["status"] == "ok" and result["steps"][index]["commands"] == []
    # Read once before computing, not again for the step.
    assert len([command for command in device.commands if "ntp ont" in command]) == 1, device.commands


# --- within -------------------------------------------------------------------------------

@pytest.mark.parametrize("line, allowed, expected", [
    ('configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-1"', ['configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-1" auto-detect auto'], True),
    ("configure ethernet ont 1/1/5/2/3/1/1 no cust-info", ["configure ethernet ont 1/1/5/2/3/1/1 no cust-info no admin-state"], True),
    ("configure interface port uni:1/1/5/2/3/1/1 user C-1", ["configure interface port uni:1/1/5/2/3/1/1 admin-up user C-1"], True),
    # Another value, another instance, another clause: not within.
    ('configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-2"', ['configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-1" auto-detect auto'], False),
    ('configure ethernet ont 1/1/5/2/4/1/1 cust-info "C-1"', ['configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-1"'], False),
    ("configure ethernet ont 1/1/5/2/3/1/1 lpt-mode disabled", ['configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-1"'], False),
    ("configure ethernet ont 1/1/5/2/3/1/1 no cust-info", ['configure ethernet ont 1/1/5/2/3/1/1 cust-info "C-1"'], False),
    # Lines the grammar cannot split (sub-nodes, removals of a node) must be identical.
    ("configure qos interface 1/1/5/2/3/1/1 queue 0 priority 6", ["configure qos interface 1/1/5/2/3/1/1 queue 0 priority 6 weight 34"], False),
    ("configure qos interface 1/1/5/2/3/1/1 queue 0 priority 6", ["configure qos interface 1/1/5/2/3/1/1 queue 0 priority 6"], True),
    ("configure equipment ont no interface 1/1/5/1/3", ["configure equipment ont no interface 1/1/5/1/3"], True),
    ("configure equipment ont no interface 1/1/5/1/4", ["configure equipment ont no interface 1/1/5/1/3"], False),
    ("configure ethernet ont 1/1/5/2/3/1/1 cust-info", ["configure ethernet ont 1/1/5/2/3/1/1 cust-info x"], False),
])
def test_within(line, allowed, expected):
    assert change.within(line, allowed) is expected
