"""isam_change: the check shows exactly what the write sends.

The write runs every step against the device as it is after the previous steps; when a step
creates an object, the device creates entries with it by itself (relations "created_with", with
their default values) and gives the created object default values the creating command need
not name (relations "create_defaults"). The check and the offline computation see the device
before anything is written, so they must take the same into account: an operator approves the
commands the check shows, and the write must not send other ones.

LabDevice behaves as ISAM-LAB-01 did in the live write of 2026-12-03 (a full and a shortened
command set for two scratch ONTs ended in the same 57 configuration lines):
  * creating an ONT creates its ANI TCA entry and NTP entry (no values), its ont: interface
    (link-updown-trap; admin-up once the ONT is admin-up) and its ont: QoS entry, and gives the
    ONT subslocid WILDCARD, fec-up disable and planned-us-rate nominal-line-rate;
  * creating the ONT slot creates the UNI's uni: interface, admin-up when the ONT is admin-up;
  * a VLAN joining a bridge port creates its vlan-port: interface, admin-up;
  * "configure bridge port <port> max-unicast-mac 5" creates the bridge port.
The UNI's QoS entry the slot brings (scheduler node, CAC profile, queues 0-3) comes from a
per-card default that is not recorded; LabDevice does not model it, the check never assumes it.
"""
import json
import re

import pytest

from .test_isam_change import MODULES, Device, NoDevice, _run, run_change

SRC, DST = "1/1/5/1/7", "1/1/5/2/7"
# What every device here has already: the profiles and the VLAN the ONT names.
SHARED = ["configure qos profiles scheduler-node A priority 1 weight 10",
          "configure qos profiles scheduler-node NGLT_Default priority 2 weight 10",
          "configure qos profiles bandwidth B committed-info-rate 10000",
          "configure vlan id 99 mode residential-bridge name V99"]
ONT_DEFAULTS = (("subslocid", "WILDCARD"), ("fec-up", "disable"), ("planned-us-rate", "nominal-line-rate"))


def lines(ont, admin="up", ani="", ntp="", ont_extra=""):
    """A provisioned ONT with one UNI and one VLAN as the device shows it (flat)."""
    uni = ont + "/1/1"
    up = "admin-up " if admin == "up" else ""
    return [
        "configure equipment ont interface %s sw-ver-pland disabled sernum ALCL:F0000007 subslocid WILDCARD fec-up disable "
        "sw-dnload-version disabled planned-us-rate nominal-line-rate%s" % (ont, ont_extra),
        "configure equipment ont interface %s admin-state %s" % (ont, admin),
        ("configure ani ont tca-thresh %s %s" % (ont, ani)).strip(),
        "configure interface port ont:%s %slink-updown-trap" % (ont, up),
        ("configure ntp ont %s %s" % (ont, ntp)).strip(),
        "configure qos interface ont:%s scheduler-node name:A" % ont,
        "configure equipment ont slot %s/1 planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0" % ont,
        'configure ethernet ont %s cust-info "Y1" auto-detect auto admin-state up' % uni,
        "configure interface port uni:%s %suser Y1" % (uni, up),
        "configure qos interface %s scheduler-node name:NGLT_Default" % uni,
        "configure qos interface %s upstream-queue 0 bandwidth-profile name:B bandwidth-sharing uni-sharing" % uni,
        "configure bridge port %s max-unicast-mac 5" % uni,
        "configure bridge port %s vlan-id 99" % uni,
        "configure bridge port %s pvid 99" % uni,
        "configure interface port vlan-port:%s:99 admin-up" % uni,
    ]


def identities(ont):
    uni = ont + "/1/1"
    return {
        "equipment_onts": {"interfaces": [{"ont_idx": ont}], "slots": [{"ont_slot_idx": ont + "/1"}]},
        "ani_onts": [{"ont_idx": ont}],
        "ntp_onts": [{"ont_id": ont}],
        "ethernet_onts": [{"uni_idx": uni}],
        "interfaces": [{"name": "ont:" + ont}, {"name": "uni:" + uni}, {"name": "vlan-port:%s:99" % uni}],
        "bridges": {"port": [{"port": uni}]},
        "qos_interfaces": [{"name": "ont:" + ont}, {"name": uni}],
    }


class WholeReads(object):
    """The whole equipment_onts read answers empty, not "instance does not exist": the call
    reads the family whole for the serial-once-per-PON rule."""

    def __contains__(self, command):
        return command.startswith("info configure equipment ont") and not re.search(r"\d+/\d+", command)


def device(device_lines=()):
    """A Device holding these lines whose whole-family reads answer empty."""
    out = Device(SHARED + list(device_lines))
    out.full = WholeReads()  # Device keeps full as a list
    return out


def empty_device():
    return device()


def _head(line):
    """The node instance a line configures, for the entries LabDevice creates itself."""
    for size, prefix in ((4, "configure interface port "), (5, "configure ani ont tca-thresh "),
                         (4, "configure ntp ont "), (4, "configure qos interface ")):
        if line.startswith(prefix):
            tokens = line.split()
            if prefix == "configure qos interface " and len(tokens) > 4 and tokens[4] in ("queue", "upstream-queue"):
                return None
            return " ".join(tokens[:size])
    return None


class LabDevice(Device):
    """Device that creates entries and default values itself, as ISAM-LAB-01 did."""

    def __init__(self, lines=()):
        super(LabDevice, self).__init__(SHARED + list(lines))
        self.full = WholeReads()
        self.created = set()

    def _create(self, line):
        self.lines.append(line)
        self.created.add(_head(line))

    def _ont_up(self, ont):
        return "configure equipment ont interface %s admin-state up" % ont in self.lines

    def edit_config(self, candidate=None, **kwargs):
        for line in candidate:
            if line.startswith("configure ") and " no " not in line and _head(line) in self.created:
                # an entry the device created: the write sets values on that one node instance
                head = _head(line)
                old = next(item for item in self.lines if _head(item) == head)
                suffix = line[len(head):].split()
                kept = [token for token in old[len(head):].split() if token not in suffix]
                self.lines[self.lines.index(old)] = " ".join([head] + kept + suffix)
                self.writes.append(line)
                continue
            created = re.match(r"configure equipment ont interface (\S+) sw-ver-pland ", line)
            if created:
                # the device shows the defaults the creating line did not name
                missing = ["%s %s" % pair for pair in ONT_DEFAULTS if " %s " % pair[0] not in line + " "]
                super(LabDevice, self).edit_config([" ".join([line] + missing)])
                self.writes[-1] = line
            else:
                super(LabDevice, self).edit_config([line])
            if created:
                ont = created.group(1)
                self._create("configure ani ont tca-thresh %s" % ont)
                self._create("configure ntp ont %s" % ont)
                self._create("configure interface port ont:%s link-updown-trap" % ont)
                self._create("configure qos interface ont:%s" % ont)
            match = re.match(r"configure equipment ont interface (\S+) admin-state up$", line)
            if match:
                head = "configure interface port ont:%s" % match.group(1)
                old = next((item for item in self.lines if _head(item) == head), None)
                if old and "admin-up" not in old.split():
                    self.lines[self.lines.index(old)] = head + " admin-up" + old[len(head):]
            match = re.match(r"configure equipment ont slot ((\S+)/\d+) planned-card-type ", line)
            if match:
                self._create("configure interface port uni:%s/1%s" % (match.group(1), " admin-up" if self._ont_up(match.group(2)) else ""))
            match = re.match(r"configure bridge port (\S+) vlan-id (\d+)", line)
            if match:
                self._create("configure interface port vlan-port:%s:%s admin-up" % match.groups())
        return {"response": [""] * len(candidate)}


def gathered(monkeypatch, device_lines, ont):
    device = Device(device_lines)
    config = {}
    for resource, named in identities(ont).items():
        result = _run(monkeypatch, MODULES[resource], {"state": "gathered", "config": named}, device, True)
        assert not result.get("failed"), result
        config[resource] = result["gathered"]
    return config


def create(monkeypatch, **variant):
    """One merged operation creating DST as SRC is configured."""
    source = gathered(monkeypatch, lines(SRC, **variant), SRC)
    return [{"state": "merged", "config": json.loads(json.dumps(source).replace(SRC, DST))}]


def empty_state():
    """What the device holds for DST before the call: nothing, as each family gathers it."""
    return {resource: ({} if isinstance(named, dict) else []) for resource, named in identities(DST).items()}


def commands(result):
    return [(step["resource"], step["commands"]) for step in result["steps"]]


def sent(result):
    return [line for step in result["steps"] for line in step["commands"]]


VARIANTS = {
    "admin-up": {},
    "admin-down": {"admin": "down"},
    "non-default values": {"ani": "lower-optical-th -28", "ntp": "client-state on", "ont_extra": " fec-up enable subslocid S1"},
}


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_the_check_shows_exactly_what_the_write_sends(monkeypatch, variant):
    ops = create(monkeypatch, **VARIANTS[variant])
    checked = run_change(monkeypatch, {"operations": ops}, empty_device())
    assert not checked.get("failed"), checked
    lab = LabDevice()
    written = run_change(monkeypatch, {"operations": ops}, lab, check_mode=False)
    assert not written.get("failed"), written
    assert commands(checked) == commands(written)
    assert lab.writes == sent(written)
    offline = run_change(monkeypatch, {"operations": ops, "running_config": empty_state()}, NoDevice())
    assert not offline.get("failed"), offline
    assert commands(offline) == commands(checked)
    # The device now holds the target: nothing is left to do.
    again = run_change(monkeypatch, {"operations": ops}, lab)
    assert [step["commands"] for step in again["steps"]] == [[] for _ in again["steps"]], again["steps"]


def test_entries_and_values_the_device_creates_are_not_sent(monkeypatch):
    result = run_change(monkeypatch, {"operations": create(monkeypatch)}, empty_device())
    assert not result.get("failed"), result
    uni = DST + "/1/1"
    out = sent(result)
    assert not [line for line in out if line.startswith(("configure ani ont tca-thresh", "configure ntp ont"))], out
    assert not [line for line in out if line.startswith(("configure interface port ont:", "configure interface port vlan-port:"))], out
    assert "configure interface port uni:%s user Y1" % uni in out, out
    creating = [line for line in out if line.startswith("configure equipment ont interface %s sw-ver-pland" % DST)]
    assert len(creating) == 1, out
    for name, _value in ONT_DEFAULTS:
        assert " %s " % name not in creating[0] + " ", creating[0]
    # admin-state stays its own line: the device refuses it in the creating line ("invalid
    # token", live write ISAM-LAB-01 2026-12-03).
    assert "configure equipment ont interface %s admin-state up" % DST in out
    assert "admin-state" not in creating[0]
    # The bridge port is created by its first setting, not by a bare line of its own.
    assert "configure bridge port %s" % uni not in out, out
    assert "configure bridge port %s max-unicast-mac 5" % uni in out, out


def test_values_other_than_the_device_default_are_sent(monkeypatch):
    result = run_change(monkeypatch, {"operations": create(monkeypatch, **VARIANTS["non-default values"])}, empty_device())
    assert not result.get("failed"), result
    out = sent(result)
    assert "configure ani ont tca-thresh %s lower-optical-th -28" % DST in out, out
    assert "configure ntp ont %s client-state on" % DST in out, out
    creating = next(line for line in out if line.startswith("configure equipment ont interface %s sw-ver-pland" % DST))
    assert " fec-up enable" in creating and " subslocid S1" in creating, creating


def test_an_admin_down_ont_brings_its_interfaces_admin_down(monkeypatch):
    # admin-up of the ont: and uni: entries follows the ONT: the default holds for an admin-up ONT
    # only, so for an admin-down one the check assumes no admin-up.
    result = run_change(monkeypatch, {"operations": create(monkeypatch, admin="down")}, empty_device())
    assert not result.get("failed"), result
    out = sent(result)
    assert not [line for line in out if line.startswith("configure interface port ont:")], out
    assert not [line for line in out if " admin-up" in line and line.startswith("configure interface port uni:")], out


def test_the_uni_qos_from_a_card_default_is_always_sent(monkeypatch):
    result = run_change(monkeypatch, {"operations": create(monkeypatch)}, empty_device())
    uni = DST + "/1/1"
    assert not result.get("failed"), result
    assert "configure qos interface %s scheduler-node name:NGLT_Default" % uni in sent(result), sent(result)


def test_entries_of_an_object_the_call_does_not_create_are_sent(monkeypatch):
    # The ONT is on the device already, but its NTP entry is not: nothing in this call creates
    # the ONT, so nothing is assumed about its entries.
    result = run_change(monkeypatch, {"config": {"ntp_onts": [{"ont_id": DST}]}}, device(lines(DST)[:2]))
    assert not result.get("failed"), result
    assert sent(result) == ["configure ntp ont %s" % DST], result["steps"]


def test_an_existing_ont_gets_a_value_back_to_the_default(monkeypatch):
    # create_defaults apply to creation only: an ONT on the device with fec-up enable that
    # should have fec-up disable gets the command.
    holding = device([lines(DST)[0].replace("fec-up disable", "fec-up enable"), lines(DST)[1]])
    config = {"equipment_onts": {"interfaces": [{"ont_idx": DST, "fec_up": "disable"}]}}
    result = run_change(monkeypatch, {"config": config}, holding)
    assert not result.get("failed"), result
    assert [line for line in sent(result) if "fec-up disable" in line], result["steps"]


def test_the_relations_record_the_evidence():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.relations import FAMILIES

    interfaces = FAMILIES["equipment_onts"]["sections"]["interfaces"]
    assert interfaces["create_defaults"] == {"subslocid": "WILDCARD", "fec_up": "disable", "planned_us_rate": "nominal-line-rate"}
    uni = next(entry for entry in FAMILIES["interfaces"]["sections"]["config"]["created_with"] if entry["prefix"] == "uni:")
    assert uni["default"] == {"admin_up": True}
