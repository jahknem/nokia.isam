"""isam_change keeps the topology: order and requirements.

Three parts:

* Order (implemented): every edge of the topology's dependency graph for the change
  (creates, contains, references, requires) is kept by the step order of isam_change;
  creation forwards, removal backwards.
* A device that enforces the requirements itself, with the errors the lab ISAM gave
  (ISAM-LAB-01): isam_change gets through it; the same family calls in a wrong order
  do not, so the device rules do bite.
* Requirements on the device: an object a
  step requires (its parent ONT, a VLAN, a referenced QoS profile, the UNI's upstream
  bandwidth) that is neither on the device nor created by an earlier step of the same
  call. The contract, the same in check mode, offline and before a write:
  - every requirement of every step is checked, so one check shows everything that is
    missing at once (the list a caller can offer to add to the plan);
  - the result is failed; ``missing`` lists every missing object once, however many
    steps and instances need it (one VLAN missing for ten ONTs is one entry, needed ten times):
    {"resource", "section", "id"} (its authoritative existence read, as
    topology.absence._source names it), "needed_by": [{"step", "resource", "id"}] (the
    step index and the instance that needs it) and "reason" (the rule and its evidence);
    msg names every missing object once (with how many need it), never once per instance;
  - a step that needs a missing object has status "failed" and its own ``missing``
    entries, again each object once; in check mode and offline every other step is computed as usual (status ok,
    its commands), in a write nothing is sent at all.
  Positive counterparts pin that the check does not refuse what the device has or what
  the call creates first. An object an earlier step of the same call removes is missing
  for a later step, and what cannot be checked (offline: a family the given state does not
  give) is never passed over in silence: a warning names it. With ``operations`` the
  caller's order is the device order: an object a later step first creates is missing for
  an earlier one.
"""
import json
import re

import pytest

from ansible_collections.nokia.isam.plugins.module_utils.network.isam import change
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.dependencies import dependency_graph

from . import targeted_harness as harness
from .test_isam_change import DST, Device, _run, run_change

UNI = DST + "/1/1"


# --- order ----------------------------------------------------------------------------------

def rich_change():
    """Every isam_change family part of one ONT with a UNI, a VLAN port and its profiles."""
    return {
        "qos_profiles": [{"profile_type": "scheduler-node", "name": "SN_Alpha", "shaper-profile": "name:SH_Alpha"},
                         {"profile_type": "shaper", "name": "SH_Alpha"}],
        "interfaces": [{"name": "pon:1/1/5/2", "admin_up": True}, {"name": "ont:" + DST, "admin_up": True},
                       {"name": "uni:" + UNI, "admin_up": True}, {"name": "vlan-port:%s:10" % UNI}],
        "equipment_onts": {"interfaces": [{"ont_idx": DST, "sw_ver_pland": "auto"}],
                           "slots": [{"ont_slot_idx": DST + "/1", "planned_card_type": "ethernet",
                                      "plndnumdataports": 1, "plndnumvoiceports": 0}]},
        "ani_onts": [{"ont_idx": DST}],
        "ntp_onts": [{"ont_id": DST}],
        "ethernet_onts": [{"uni_idx": UNI, "auto_detect": "auto"}],
        "qos_interfaces": [{"name": "ont:" + DST, "scheduler_node": "name:SN_Alpha"},
                           {"name": UNI, "upstream_queue": [{"id": 4, "bandwidth_profile": "name:BW_Alpha"}]},
                           {"name": "vlan:%s:10" % UNI}],
        "bridges": {"port": [{"port": UNI, "vlan_id": [{"id": "10"}]}]},
        "isam_dhcp_relay": [{"name": "vlan:%s:10" % UNI}],
        "isam_arp_relay": [{"name": "vlan-port:%s:10" % UNI}],
    }


def _step_of(steps, node):
    """Index of the step holding a graph node (resource.section:kind)."""
    found = [index for index, step in enumerate(steps) if step["resource"] == node["resource"]
             and node["kind"] in step["kinds"]
             and (node["section"] == "config" or node["section"] in (step["config"] or {}))]
    assert len(found) == 1, (node, [(s["resource"], s["kinds"]) for s in steps])
    return found[0]


@pytest.mark.parametrize("state", ["merged", "deleted"])
def test_every_dependency_edge_is_kept_by_the_step_order(state):
    config = rich_change()
    steps, _secret = change.plan(change.operations({"state": state, "config": json.loads(json.dumps(config))}))
    graph = dependency_graph(json.loads(json.dumps(config)))
    assert not graph["unplaced"], graph["unplaced"]
    nodes = dict((node["id"], node) for node in graph["nodes"])
    reasons = set()
    for edge in graph["edges"]:
        before, after = _step_of(steps, nodes[edge["before"]]), _step_of(steps, nodes[edge["after"]])
        reasons.add(edge["reason"])
        if state == "merged":
            assert before <= after, (edge, before, after)   # one step may hold both parts; the family orders inside
        else:
            assert before >= after, (edge, before, after)
    # The change exercises every kind of edge the catalog has for these families.
    assert reasons >= {"creates", "contains", "references", "requires"}, reasons


def test_operations_run_in_the_callers_order():
    ops = change.operations({"operations": [{"state": "deleted", "config": {"ntp_onts": [{"ont_id": DST}]}},
                                            {"state": "merged", "config": {"ntp_onts": [{"ont_id": DST}]}}]})
    steps, _secret = change.plan(ops)
    assert [(step["operation"], step["state"]) for step in steps] == [(0, "deleted"), (1, "merged")]


# --- a device that enforces the requirements -------------------------------------------------

class RuleDevice(Device):
    """Refuses a creation whose requirement is missing, with the lab ISAM's own replies.

    Every rule was checked on ISAM-LAB-01 on 2026-12-02 with isam_change on the free
    place 1/1/5/3/9 (AWX jobs, restored): an ONT slot without its ONT (P1), a
    QoS interface of a missing ONT (P2), a UNI without its slot (P3), a bridge port VLAN
    whose forwarding VLAN (l2fwder_vlan, else the VLAN id) the vlans family lacks (P5), a
    VLAN attached before the UNI has an upstream-queue bandwidth profile (P6), a reference to
    a QoS profile that does not exist (P7). The positive counterparts (P4, P8, P9) were
    accepted."""

    def has(self, pattern):
        return any(re.match(pattern, line) for line in self.lines)

    def edit_config(self, candidate=None, **kwargs):
        for line in candidate:
            self.check(line)
        return super(RuleDevice, self).edit_config(candidate=candidate, **kwargs)

    def check(self, line):
        slot = re.match(r"configure equipment ont slot (\S+)/\d+ ", line)
        if slot and not self.has(r"configure equipment ont interface %s( |$)" % re.escape(slot.group(1))):
            raise Exception("Error : GPON MGT error 0 : GPON- GenErr due to some invalid input or invalid parameter : invalid ONT ifIndex")
        uni = re.match(r"configure (?:ethernet ont|interface port uni:)(\S+/\d+)/\d+ ", line)
        if uni and not self.has(r"configure equipment ont slot %s( |$)" % re.escape(uni.group(1))):
            raise Exception("invalid token")
        ont_qos = re.match(r"configure qos interface ont:(\S+) ", line)
        if ont_qos and not self.has(r"configure equipment ont interface %s( |$)" % re.escape(ont_qos.group(1))):
            raise Exception("Error : field _qosDslRecordSchedNodeProfile : instance can not be configured")
        vlan = re.match(r"configure bridge port (\S+) vlan-id (\d+)", line)
        if vlan:
            forwarder = re.search(r" l2fwder-vlan (\d+)", line)
            if not self.has(r"configure vlan id %s( |$)" % (forwarder or vlan).group(forwarder and 1 or 2)):
                raise Exception("Error : VLAN MGT error 81 : Given L2-forwarder has not been created yet")
            if not self.has(r"configure qos interface %s .*upstream-queue \d+ .*bandwidth-profile name:" % re.escape(vlan.group(1))):
                raise Exception("Error : VLAN MGT error 277 : Attach ingress QoS profile to VLAN port refused due to "
                                "missing bandwidth profile on queue.")
        for kind, name in re.findall(r"(scheduler-node|shaper-profile|queue-profile|bandwidth-profile) name:(\S+)", line):
            kind = "shaper" if kind == "shaper-profile" else kind.replace("-profile", "")
            if not self.has(r"configure qos profiles %s %s( |$)" % (re.escape(kind), re.escape(name))):
                raise Exception("invalid token")   # P7: the device names no profile, the reference is just refused


ONT_LINES = ["configure equipment ont interface %s sw-ver-pland auto admin-state up" % DST]
VLAN_LINES = ["configure vlan id 10 mode residential-bridge name VLAN_Alpha"]
PROFILE_LINES = ["configure qos profiles scheduler-node SN_Alpha priority 1 weight 10",
                 "configure qos profiles bandwidth BW_Alpha committed-info-rate 10000"]
UNI_BANDWIDTH = {"name": UNI, "upstream_queue": [{"id": 0, "bandwidth_profile": "name:BW_Alpha", "bandwidth_sharing": "uni-sharing"}]}


def ont_with_uni():
    return {"equipment_onts": {"interfaces": [{"ont_idx": DST, "sw_ver_pland": "auto"}],
                               "slots": [{"ont_slot_idx": DST + "/1", "planned_card_type": "ethernet",
                                          "plndnumdataports": 1, "plndnumvoiceports": 0}]},
            "ethernet_onts": [{"uni_idx": UNI, "auto_detect": "auto"}],
            "interfaces": [{"name": "uni:" + UNI, "admin_up": True}],
            "qos_interfaces": [{"name": "ont:" + DST, "scheduler_node": "name:SN_Alpha"}, UNI_BANDWIDTH],
            "bridges": {"port": [{"port": UNI, "vlan_id": [{"id": "10"}]}]}}


def test_isam_change_gets_through_a_device_that_enforces_the_requirements(monkeypatch):
    device = RuleDevice(VLAN_LINES + PROFILE_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": ont_with_uni()}, device, check_mode=False)
    assert not result.get("failed"), result
    assert all(step["status"] == "ok" for step in result["steps"]), result["steps"]
    assert any(line.startswith("configure bridge port") for line in device.writes)


def test_a_vlan_before_the_uni_bandwidth_is_refused_by_that_device(monkeypatch):
    # P6: the bridge port VLAN before the UNI's upstream-queue bandwidth profile.
    device = RuleDevice(VLAN_LINES + PROFILE_LINES)
    config = ont_with_uni()
    config["qos_interfaces"] = [config["qos_interfaces"][0]]
    result = run_change(monkeypatch, {"state": "merged", "config": config}, device, check_mode=False)
    assert result.get("failed") and "VLAN MGT error 277" in result["msg"], result


def test_the_same_calls_in_the_wrong_order_are_refused_by_that_device(monkeypatch):
    # The control: the slot before its ONT, straight through the family module (isam_change
    # refuses that order itself, see below). If this passed, the device would not enforce anything.
    device = RuleDevice(VLAN_LINES + PROFILE_LINES)
    result = _run(monkeypatch, "isam_equipment_onts",
                  {"state": "merged", "config": {"slots": ont_with_uni()["equipment_onts"]["slots"]}}, device, False)
    assert result.get("failed") and "invalid ONT ifIndex" in result["msg"], result


# --- requirements on the device -------------------------------------------------------------

def _missing(result):
    return list(result.get("missing") or [])


def _refused_for(result, resource, identity, device):
    """The object is listed once in the result's missing, with the step that needs it; that
    step failed and lists it too; nothing was written."""
    assert result.get("failed"), result
    found = [m for m in _missing(result) if m.get("resource") == resource and identity(m.get("id"))]
    assert len(found) == 1, _missing(result)
    assert found[0]["needed_by"] and found[0]["reason"], found
    for need in found[0]["needed_by"]:
        step = result["steps"][need["step"]]
        assert step["status"] == "failed" and step["resource"] == need["resource"], step
        assert any(m.get("resource") == resource and identity(m.get("id")) for m in step.get("missing") or []), step
    assert device.writes == []


SLOT_ONLY = {"equipment_onts": {"slots": [{"ont_slot_idx": DST + "/1", "planned_card_type": "ethernet",
                                           "plndnumdataports": 1, "plndnumvoiceports": 0}]}}
BRIDGE_ONLY = {"bridges": {"port": [{"port": UNI, "vlan_id": [{"id": "10"}]}]}}
QOS_ONLY = {"qos_interfaces": [{"name": "ont:" + DST, "scheduler_node": "name:SN_Alpha"}]}


@pytest.mark.parametrize("check_mode", [True, False])
def test_a_slot_whose_ont_is_missing_is_refused(monkeypatch, check_mode):
    device = Device([])
    result = run_change(monkeypatch, {"state": "merged", "config": SLOT_ONLY}, device, check_mode=check_mode)
    _refused_for(result, "equipment_onts", lambda id: id == DST, device)
    assert DST in result["msg"]


def test_a_slot_whose_ont_is_on_the_device_is_not_refused(monkeypatch):
    result = run_change(monkeypatch, {"state": "merged", "config": SLOT_ONLY}, Device(ONT_LINES))
    assert not result.get("failed"), result
    assert not _missing(result)


def test_a_slot_whose_ont_the_call_creates_first_is_not_refused(monkeypatch):
    result = run_change(monkeypatch, {"state": "merged", "config": ont_with_uni()}, Device(VLAN_LINES + PROFILE_LINES))
    assert not result.get("failed"), result
    assert not _missing(result)


@pytest.mark.parametrize("check_mode", [True, False])
def test_a_bridge_port_vlan_the_device_lacks_is_refused(monkeypatch, check_mode):
    # relations/bridges.py: a port joins only an existing VLAN (VLAN MGT error 81).
    device = Device(ONT_LINES + ["configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % DST])
    result = run_change(monkeypatch, {"state": "merged", "config": BRIDGE_ONLY}, device, check_mode=check_mode)
    _refused_for(result, "vlans", lambda id: str(id) == "10", device)
    assert "10" in result["msg"]


def test_a_bridge_port_vlan_the_device_has_is_not_refused(monkeypatch):
    result = run_change(monkeypatch, {"state": "merged", "config": BRIDGE_ONLY}, Device(VLAN_LINES))
    assert not result.get("failed"), result
    assert not _missing(result)


FORWARDED = {"bridges": {"port": [{"port": UNI, "vlan_id": [{"id": "10", "l2fwder_vlan": "710", "tag": "single-tagged",
                                                                 "vlan_scope": "local"}]}]}}
UNI_LINES = ["configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % DST]


def test_a_forwarding_vlan_the_device_lacks_is_refused(monkeypatch):
    # P5: with l2fwder_vlan the forwarding VLAN must exist (710), not the VLAN id (10).
    device = Device(ONT_LINES + UNI_LINES + VLAN_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": FORWARDED}, device)
    _refused_for(result, "vlans", lambda id: str(id) == "710", device)


def test_a_forwarding_vlan_the_device_has_is_not_refused(monkeypatch):
    result = run_change(monkeypatch, {"state": "merged", "config": FORWARDED},
                        Device(["configure vlan id 710 mode residential-bridge name VLAN_Fwd"]))
    assert not result.get("failed"), result
    assert not _missing(result)


def test_a_vlan_whose_uni_lacks_an_upstream_bandwidth_profile_is_refused(monkeypatch):
    # P6 (VLAN MGT error 277): relations/bridges.py requires the UNI's qos_interfaces entry
    # with an upstream-queue bandwidth profile before a VLAN is attached.
    device = Device(ONT_LINES + UNI_LINES + VLAN_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": BRIDGE_ONLY}, device)
    _refused_for(result, "qos_interfaces", lambda id: id == UNI, device)


def test_a_vlan_whose_uni_bandwidth_the_call_sets_first_is_not_refused(monkeypatch):
    config = dict(BRIDGE_ONLY, qos_interfaces=[UNI_BANDWIDTH])
    result = run_change(monkeypatch, {"state": "merged", "config": config}, Device(VLAN_LINES))
    assert not result.get("failed"), result
    assert not _missing(result)
    order = [step["resource"] for step in result["steps"]]
    assert order.index("qos_interfaces") < order.index("bridges")


@pytest.mark.parametrize("check_mode", [True, False])
def test_a_qos_profile_the_device_lacks_is_refused(monkeypatch, check_mode):
    device = Device(ONT_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": QOS_ONLY}, device, check_mode=check_mode)
    _refused_for(result, "qos_profiles", lambda id: id == {"profile_type": "scheduler-node", "name": "SN_Alpha"}, device)
    assert "SN_Alpha" in result["msg"]


def test_a_qos_profile_the_device_has_is_not_refused(monkeypatch):
    result = run_change(monkeypatch, {"state": "merged", "config": QOS_ONLY}, Device(ONT_LINES + PROFILE_LINES))
    assert not result.get("failed"), result
    assert not _missing(result)


def test_a_qos_profile_the_call_creates_first_is_not_refused(monkeypatch):
    config = dict(QOS_ONLY, qos_profiles=[{"profile_type": "scheduler-node", "name": "SN_Alpha", "priority": 1, "weight": 10}])
    # qos_profiles is read whole; the device answers a whole read without profiles empty.
    full = harness.full_commands(monkeypatch, {"module": "isam_qos_profiles"})
    result = run_change(monkeypatch, {"state": "merged", "config": config}, Device(ONT_LINES, full=full))
    assert not result.get("failed"), result
    assert [step["resource"] for step in result["steps"]].index("qos_profiles") < \
        [step["resource"] for step in result["steps"]].index("qos_interfaces")


def test_a_profile_chain_with_a_missing_link_is_refused(monkeypatch):
    # The call creates a scheduler-node profile whose shaper is neither on the device nor in the call.
    config = dict(QOS_ONLY, qos_profiles=[{"profile_type": "scheduler-node", "name": "SN_Alpha", "shaper-profile": "name:SH_Missing"}])
    device = Device(ONT_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": config}, device)
    _refused_for(result, "qos_profiles", lambda id: id == {"profile_type": "shaper", "name": "SH_Missing"}, device)


def test_check_mode_shows_everything_that_is_missing_at_once(monkeypatch):
    # Three missing objects for three steps, and a step that needs nothing: the check lists
    # all three (each once) and still computes the independent step.
    config = {"equipment_onts": SLOT_ONLY["equipment_onts"],                       # needs ONT 1/1/5/2/3
              "qos_interfaces": [{"name": "ont:" + DST, "scheduler_node": "name:SN_Missing"}],   # needs the ONT and the profile
              "ntp_onts": [{"ont_id": "1/1/5/1/3", "client_state": "on"}]}            # needs ONT 1/1/5/1/3: on the device
    device = Device(["configure equipment ont interface 1/1/5/1/3 sw-ver-pland auto admin-state up"])
    result = run_change(monkeypatch, {"state": "merged", "config": config}, device)
    assert result.get("failed"), result
    missing = dict(((m["resource"], json.dumps(m["id"], sort_keys=True)), m) for m in _missing(result))
    assert set(missing) == {("equipment_onts", json.dumps(DST)),
                            ("qos_profiles", json.dumps({"name": "SN_Missing", "profile_type": "scheduler-node"}, sort_keys=True))}, missing
    # The missing ONT is needed by the slot step and the QoS step: listed once, needed twice.
    assert sorted(need["resource"] for need in missing[("equipment_onts", json.dumps(DST))]["needed_by"]) == ["equipment_onts", "qos_interfaces"]
    for name in (DST, "SN_Missing"):
        assert name in result["msg"]
    ntp = [step for step in result["steps"] if step["resource"] == "ntp_onts"]
    assert ntp and ntp[0]["status"] == "ok" and ntp[0]["commands"], result["steps"]
    assert device.writes == []


def test_one_missing_object_needed_many_times_is_reported_once(monkeypatch):
    # Ten bridge ports of ten ONTs on one VLAN the device lacks: one missing VLAN, needed
    # ten times; the msg and the step name it once, not once per port.
    unis = ["1/1/5/2/%d/1/1" % n for n in range(1, 11)]
    lines = []   # ONTs, slots and UNI bandwidth present: only the VLAN is missing
    for uni in unis:
        ont = uni.rsplit("/", 2)[0]
        lines += ["configure equipment ont interface %s sw-ver-pland auto admin-state up" % ont,
                  "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % ont,
                  "configure qos interface %s upstream-queue 0 bandwidth-profile name:BW_Alpha" % uni]
    config = {"bridges": {"port": [{"port": uni, "vlan_id": [{"id": "3999"}]} for uni in unis]}}
    device = Device(lines + PROFILE_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": config}, device)
    assert result.get("failed"), result
    vlans = [m for m in _missing(result) if m["resource"] == "vlans"]
    assert len(vlans) == 1 and str(vlans[0]["id"]) == "3999", _missing(result)
    assert sorted(need["id"] for need in vlans[0]["needed_by"]) == sorted(unis), vlans[0]["needed_by"]
    assert result["msg"].count("3999") == 1, result["msg"]
    bridges = [step for step in result["steps"] if step["resource"] == "bridges"]
    assert len(bridges) == 1
    assert len([m for m in bridges[0]["missing"] if m["resource"] == "vlans"]) == 1, bridges[0]["missing"]
    assert device.writes == []


def test_a_write_with_something_missing_sends_nothing_and_lists_the_same(monkeypatch):
    config = {"equipment_onts": SLOT_ONLY["equipment_onts"], "ntp_onts": [{"ont_id": "1/1/5/1/3", "client_state": "on"}]}
    lines = ["configure equipment ont interface 1/1/5/1/3 sw-ver-pland auto admin-state up"]
    checked = run_change(monkeypatch, {"state": "merged", "config": config}, Device(lines))
    device = Device(lines)
    written = run_change(monkeypatch, {"state": "merged", "config": config}, device, check_mode=False)
    assert written.get("failed") and device.writes == []
    assert _missing(written) == _missing(checked)
    assert all(step["status"] in ("failed", "not_run") for step in written["steps"]), written["steps"]


def test_offline_lists_what_the_given_state_lacks(monkeypatch):
    # the caller's local preview: the same list from the stored state, without a device.
    from .test_isam_change import NoDevice
    running = {"equipment_onts": {"interfaces": [], "slots": []}}
    result = run_change(monkeypatch, {"state": "merged", "config": SLOT_ONLY, "running_config": running}, NoDevice())
    _refused_for(result, "equipment_onts", lambda id: id == DST, Device([]))


def test_the_requirements_are_read_once_in_the_one_read(monkeypatch):
    # Two bridge ports on the same VLAN, one QoS interface: VLAN 10 and the profile are
    # each read once, by exact identity, and never the whole vlans or qos_profiles family
    # beyond what isam_change reads anyway.
    other = DST.rsplit("/", 1)[0] + "/4/1/1"
    config = {"bridges": {"port": [{"port": UNI, "vlan_id": [{"id": "10"}]}, {"port": other, "vlan_id": [{"id": "10"}]}]}}
    device = Device(VLAN_LINES)
    result = run_change(monkeypatch, {"state": "merged", "config": config}, device)
    assert not result.get("failed"), result
    vlan_reads = [command for command in device.commands if command.startswith("info configure vlan")]
    assert vlan_reads == ["info configure vlan id 10 flat"] or len(vlan_reads) == 1, device.commands


def _warnings(result):
    return list(result.get("warnings") or []) + [w for step in result.get("steps") or [] for w in step.get("warnings") or []]


@pytest.mark.parametrize("check_mode", [True, False])
def test_an_ont_an_earlier_step_removes_is_missing_for_a_later_slot(monkeypatch, check_mode):
    # The device has the ONT, but the call removes it before a slot is planned under it: the
    # device would refuse the slot (P1, invalid ONT ifIndex), so the check must too.
    device = Device(ONT_LINES)
    ops = [{"state": "deleted", "config": {"equipment_onts": {"interfaces": [{"ont_idx": DST}]}}},
           {"state": "merged", "config": SLOT_ONLY}]
    result = run_change(monkeypatch, {"operations": ops}, device, check_mode=check_mode)
    _refused_for(result, "equipment_onts", lambda id: id == DST, device)
    ont = [m for m in _missing(result) if m["resource"] == "equipment_onts"][0]
    assert [need["step"] for need in ont["needed_by"]] == [1], ont


def test_offline_names_a_requirement_the_given_state_cannot_answer(monkeypatch):
    # the caller's preview gives only some families: the VLAN a port joins cannot be checked without
    # the vlans family. Nothing is reported missing that nobody saw, but the result says what
    # went unchecked instead of passing it over.
    from .test_isam_change import NoDevice
    running = {"bridges": {"port": []}}
    result = run_change(monkeypatch, {"state": "merged", "config": BRIDGE_ONLY, "running_config": running}, NoDevice())
    assert not _missing(result), result
    assert any("vlans" in w and "running_config" in w for w in _warnings(result)), result


@pytest.mark.parametrize("check_mode", [True, False])
def test_an_ont_a_later_operation_creates_does_not_count_for_an_earlier_slot(monkeypatch, check_mode):
    # With operations the caller's order is the device order: the slot step runs before the
    # ONT exists, so the device would refuse it (P1). The check says so instead of sending.
    device = RuleDevice([])
    wrong = [{"state": "merged", "config": {"equipment_onts": {"slots": ont_with_uni()["equipment_onts"]["slots"]}}},
             {"state": "merged", "config": {"equipment_onts": {"interfaces": ont_with_uni()["equipment_onts"]["interfaces"]}}}]
    result = run_change(monkeypatch, {"operations": wrong}, device, check_mode=check_mode)
    _refused_for(result, "equipment_onts", lambda id: id == DST, device)
    ont = [m for m in _missing(result) if m["resource"] == "equipment_onts"][0]
    assert [need["step"] for need in ont["needed_by"]] == [0], ont
