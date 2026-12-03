"""isam_change: several families of one MSAN in one call, in the device's order.

The reference is what a caller does without it: one family module call per write step
(topology write order), each reading the device itself - after the previous steps were
written, so it finds what the device created by itself with them (relations
"created_with"). In check mode isam_change must give exactly those commands, step by step,
from one read.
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
    "qos_interfaces": "isam_qos_interfaces", "isam_arp_relay": "isam_arp_relay",
    "isam_dhcp_relay": "isam_dhcp_relay", "isam_equipment": "isam_equipment",
    "pon_interfaces": "isam_pon_interfaces", "qos_profiles": "isam_qos_profiles",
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
    (``effects`` adds what the device creates by itself); ``refuse`` rejects a line.
    ``full`` answers whole-family reads that match no line as empty (their sections hold
    nothing) like the harness does for gathered; ``supersede`` prefixes let a written
    line replace the configuration line of the same node instance instead of appending
    it (the device keeps one flat line per node instance; attribute updates rewrite it)."""

    def __init__(self, lines, effects=None, refuse=None, full=(), supersede=()):
        super(Device, self).__init__(list(lines), full=list(full))
        self.writes, self.effects, self.refuse = [], effects or {}, refuse
        self.supersede = list(supersede)

    def edit_config(self, candidate=None, **kwargs):
        for line in candidate:
            if self.refuse and self.refuse in line:
                raise Exception("Error : invalid token")
            self.writes.append(line)
            for prefix in self.supersede:
                if line.startswith(prefix) and " no " not in line:
                    self.lines = [old for old in self.lines if not old.startswith(prefix)]
                    break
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


def created_by_the_device(ont):
    """What the device creates by itself while an ONT like ont_lines() is written: with the
    ONT its ANI TCA and NTP entries and its ont: interface, with the slot the UNI's uni:
    interface, with a VLAN joining the bridge port its vlan-port: interface (live write
    ISAM-LAB-01 2026-12-03; relations "created_with")."""
    uni = ont + "/1/1"
    return {
        "configure equipment ont interface %s sw-ver-pland" % ont: [
            "configure ani ont tca-thresh %s" % ont, "configure ntp ont %s" % ont,
            "configure interface port ont:%s admin-up link-updown-trap" % ont],
        "configure equipment ont slot %s/1 planned-card-type" % ont: ["configure interface port uni:%s admin-up" % uni],
        "configure bridge port %s vlan-id 99" % uni: ["configure interface port vlan-port:%s:99 admin-up" % uni],
    }


def reference(monkeypatch, ops, lines):
    """One family module call per write step, each on its own fresh read: the creating
    operations written one after another to a device that creates entries itself, as the
    write finds it; the removals in check mode."""
    device = Device(lines, effects=created_by_the_device(DST))
    steps = []
    for op in ops:
        for step in write_steps(json.loads(json.dumps(op["config"])), "create" if op["state"] != "deleted" else "delete")["steps"]:
            result = _run(monkeypatch, MODULES[step["resource"]], {"state": op["state"], "config": step["config"]}, device,
                          op["state"] == "deleted")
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
    ({"config": {"ani_onts": [{"ont_idx": SRC}]}, "running_config": {"ntp_onts": []}}, "running_config does not name ani_onts"),
    ({"config": {"ani_onts": [{"ont_idx": SRC}]}, "running_config": {"ani_onts": "configure ani ont"}}, "a list or a mapping"),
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
    # Creating the ONT makes the device create its ANI entry with the same value itself.
    ani = "configure ani ont tca-thresh %s lower-optical-th -28" % DST
    assert any(line.startswith("configure ani ont tca-thresh %s " % DST) for step in checked["steps"] for line in step["commands"])
    device = Device([], effects={"configure equipment ont interface %s" % DST: [ani]})
    result = run_change(monkeypatch, {"operations": ops}, device, check_mode=False)
    assert not result.get("failed"), result
    assert result["changed"] is True
    by_resource = dict((step["resource"], step) for step in result["steps"])
    assert by_resource["ani_onts"]["commands"] == []          # the device already had it
    assert not [line for line in device.writes if line.startswith("configure ani ")]
    assert all(step["status"] == "ok" for step in result["steps"])
    # Each step verified its write against the device read back.
    assert all(step["verification"]["verified"] for step in result["steps"] if step["commands"]), result["steps"]
    # The device now holds the target: a check finds nothing left to do.
    again = run_change(monkeypatch, {"operations": ops}, device)
    assert [step["commands"] for step in again["steps"]] == [[] for _ in again["steps"]], again["steps"]


def test_a_failed_step_stops_the_later_ones(monkeypatch):
    ops = create_target(monkeypatch)
    device = Device([], refuse="configure ethernet ont")
    result = run_change(monkeypatch, {"operations": ops}, device, check_mode=False)
    assert result.get("failed"), result
    statuses = [step["status"] for step in result["steps"]]
    failed = statuses.index("failed")
    assert result["steps"][failed]["resource"] == "ethernet_onts"
    assert set(statuses[:failed]) == {"ok"} and set(statuses[failed + 1:]) == {"not_run"}
    assert result["changed"] is True
    assert result["steps"][failed]["failed_command"].startswith("configure ethernet ont")
    assert not [line for line in device.writes if line.startswith(("configure interface port uni", "configure bridge"))]


# --- offline --------------------------------------------------------------------------------

class NoDevice(object):
    """Any device access fails the test."""

    def get(self, *args, **kwargs):
        raise AssertionError("offline read the device")

    def get_config(self, *args, **kwargs):
        raise AssertionError("offline read the device")

    def edit_config(self, *args, **kwargs):
        raise AssertionError("offline wrote to the device")


def stored(monkeypatch):
    """What a caller has stored for SRC and DST: the source as gathered, nothing at the target."""
    source = source_config(monkeypatch)
    return dict((resource, source[resource]) for resource in identities(SRC))


def test_offline_equals_check_mode_on_a_device_holding_that_state(monkeypatch):
    ops = move(monkeypatch)
    on_device = run_change(monkeypatch, {"operations": ops}, Device(ont_lines(SRC)))
    offline = run_change(monkeypatch, {"operations": ops, "running_config": stored(monkeypatch)}, NoDevice())
    assert not offline.get("failed"), offline
    assert [(s["resource"], s["commands"]) for s in offline["steps"]] == [(s["resource"], s["commands"]) for s in on_device["steps"]]
    assert offline["changed"] is False and offline["reads"] == []
    # Even when not in check mode: offline never writes.
    again = run_change(monkeypatch, {"operations": ops, "running_config": stored(monkeypatch)}, NoDevice(), check_mode=False)
    assert [s["commands"] for s in again["steps"]] == [s["commands"] for s in offline["steps"]]


def test_offline_masks_no_log_values_of_the_given_state(monkeypatch):
    secret = "St0redKey7"
    running = {"ntp_onts": [{"ont_id": DST, "key": secret, "key_identifier": 2}]}
    result = run_change(monkeypatch, {"state": "deleted", "config": {"ntp_onts": [{"ont_id": DST}]}, "running_config": running},
                        NoDevice())
    assert not result.get("failed"), result
    assert secret not in json.dumps(result)


def test_the_action_plugin_runs_isam_change_offline_without_the_connection(monkeypatch):
    from ansible_collections.nokia.isam.plugins.modules import isam_change
    from .test_offline_action_equivalence import _offline_action

    args = {"operations": [{"state": "deleted", "config": {"ani_onts": [{"ont_idx": SRC}]}}],
            "running_config": {"ani_onts": [{"ont_idx": SRC, "lower_optical_th": -28}]}}
    action = _offline_action(monkeypatch, isam_change, args, check_mode=False)
    result = action.run(task_vars={})
    assert not result.get("failed"), result
    assert result["steps"][0]["commands"] and result["changed"] is False
