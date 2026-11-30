"""Write verification: the request compared with the configuration read back after a write.

Real modules and parsers against a simulated device: it holds configuration lines and
applies each sent command through a test-supplied function, so a test decides whether
the device takes a command, ignores it, or stores something else. Unlike the other
module tests these runs are not in check mode: verification exists only for writes.
"""
import importlib
import sys

import pytest
from ansible.module_utils import basic

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.write_verification import WriteVerification
from ansible_collections.nokia.isam.tests.unit.modules.utils import AnsibleExitJson
from .isam_module import set_module_args
from .test_ont_full_entry import CONFIGS, ONT, UNI

MODULE_UTILS = "ansible_collections.nokia.isam.plugins.module_utils.network.isam."


def appended(text, command):
    """The device takes the command: it shows up in the configuration as sent."""
    return (text + "\n" + command).strip()


def ignored(text, command):
    """The device accepts the command and changes nothing."""
    return text


class Device(object):
    def __init__(self, text, apply, whole=False):
        self.text, self.apply, self.sent, self.whole = text, apply, [], whole

    def get(self, command, *args, **kwargs):
        if self.whole:
            return self.text + "\n"
        # Only the lines of the addressed node, like 'info configure <path> flat'.
        words = command.split()
        path = " ".join(word for word in words[1:] if word not in ("flat", "detail"))
        return "\n".join(line for line in self.text.splitlines() if line == path or line.startswith(path + " ")) + "\n"

    get_config = get

    def edit_config(self, candidate=None, **kwargs):
        for command in candidate or []:
            self.sent.append(command)
            self.text = self.apply(self.text, command)


def write(monkeypatch, family, config, state="merged", device=None, check_mode=False, running_config=None):
    """Run nokia.isam.isam_<family> for real against device; the module result."""
    importlib.import_module(MODULE_UTILS + "facts.facts")
    name = family if family.startswith("isam_") else "isam_" + family
    module = importlib.import_module("ansible_collections.nokia.isam.plugins.modules." + name)

    def exit_json(self, **result):
        raise AnsibleExitJson(result)

    def fail_json(self, **result):
        result["failed"] = True
        raise AnsibleExitJson(result)

    for name, loaded in tuple(sys.modules.items()):
        if name.startswith("ansible_collections.") and hasattr(loaded, "get_resource_connection"):
            monkeypatch.setattr(loaded, "get_resource_connection", lambda *a, **kw: device)
    monkeypatch.setattr(basic.AnsibleModule, "exit_json", exit_json)
    monkeypatch.setattr(basic.AnsibleModule, "fail_json", fail_json)
    monkeypatch.setattr(basic.AnsibleModule, "warn", lambda self, message: None)
    args = {"state": state, "config": config, "_ansible_check_mode": check_mode}
    if running_config is not None:
        args["running_config"] = running_config
    set_module_args(args, True)
    with pytest.raises(AnsibleExitJson) as raised:
        module.main()
    return raised.value.args[0]


NTP = [{"ont_id": ONT, "client_state": "on"}]
# Creating the entry: its bare line, then the setting.
NTP_COMMANDS = ["configure ntp ont %s" % ONT, "configure ntp ont %s client-state on" % ONT]


def test_a_write_the_device_took_is_verified(monkeypatch):
    device = Device("", appended)
    result = write(monkeypatch, "ntp_onts", NTP, device=device)
    assert device.sent == NTP_COMMANDS
    assert result["changed"] and result["commands"] == device.sent
    assert result["verification"] == {"verified": True, "remaining_commands": []}


def test_a_write_the_device_ignored_names_what_is_still_missing(monkeypatch):
    # Nothing took effect: what remains is exactly what was sent.
    result = write(monkeypatch, "ntp_onts", NTP, device=Device("", ignored))
    assert result["verification"] == {"verified": False, "remaining_commands": result["commands"]}
    assert not result.get("failed")  # verification reports; it never fails the write


def test_a_value_the_device_stored_differently_is_a_difference(monkeypatch):
    def rounded(text, command):
        return appended(text, command.replace("-28", "-27"))

    config = [{"ont_idx": ONT, "lower_optical_th": "-28.0"}]
    result = write(monkeypatch, "ani_onts", config, device=Device("", rounded))
    assert result["verification"]["verified"] is False
    remaining = result["verification"]["remaining_commands"]
    assert len(remaining) == 1 and "lower-optical-th -28" in remaining[0]


def test_a_full_ont_created_from_its_gathered_form_is_verified(monkeypatch):
    # The whole ONT interface and slot, as the caller creates a moved ONT: admin-state goes
    # alone, the masked password is not rendered; read back, nothing is left to send.
    gathered = write(monkeypatch, "equipment_onts", None, "gathered", Device(CONFIGS["equipment_onts"], ignored))["gathered"]
    result = write(monkeypatch, "equipment_onts", gathered, device=Device("", appended))
    assert result["commands"]
    assert result["verification"] == {"verified": True, "remaining_commands": []}


def without_port(port):
    def apply(text, command):
        if command.startswith("configure bridge no port %s" % port):
            return "\n".join(line for line in text.splitlines() if not line.startswith("configure bridge port %s " % port))
        return text
    return apply


def test_a_removed_instance_is_verified_absent(monkeypatch):
    result = write(monkeypatch, "bridges", {"port": [{"port": UNI}]}, "deleted", Device(CONFIGS["bridges"], without_port(UNI)))
    assert result["commands"] == ["configure bridge no port %s" % UNI]
    assert result["verification"] == {"verified": True, "remaining_commands": []}


def test_an_instance_still_there_after_its_removal_is_reported(monkeypatch):
    result = write(monkeypatch, "bridges", {"port": [{"port": UNI}]}, "deleted", Device(CONFIGS["bridges"], ignored))
    assert result["verification"] == {"verified": False, "remaining_commands": ["configure bridge no port %s" % UNI]}


def test_a_family_on_netcommon_resource_module_is_verified_too(monkeypatch):
    # isam_arp_relay keys its state by name (verification_have does the same to after).
    name = "%s:10" % UNI
    config, off = [{"name": name, "statistics": True}], "configure arp-relay no statistics %s" % name

    def switched(text, command):
        return command if command == "configure arp-relay statistics %s" % name else text

    taken = write(monkeypatch, "isam_arp_relay", config, device=Device(off, switched, whole=True))
    assert taken["commands"] and taken["verification"] == {"verified": True, "remaining_commands": []}
    lost = write(monkeypatch, "isam_arp_relay", config, device=Device(off, ignored, whole=True))
    assert lost["verification"] == {"verified": False, "remaining_commands": lost["commands"]}


def test_no_verification_without_a_write(monkeypatch):
    # Check mode sends nothing; an offline render never touches the device; a request
    # the device already satisfies sends nothing.
    checked = write(monkeypatch, "ntp_onts", NTP, device=Device("", appended), check_mode=True)
    assert checked["commands"] and "verification" not in checked
    offline = write(monkeypatch, "ntp_onts", NTP, device=None, running_config="configure ntp ont %s client-state off" % ONT)
    assert offline["commands"] and "verification" not in offline
    unchanged = write(monkeypatch, "ntp_onts", NTP, device=Device("configure ntp ont %s client-state on" % ONT, appended))
    assert not unchanged["changed"] and "verification" not in unchanged


def test_a_refused_comparison_is_reported_without_failing_the_write(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.ntp_onts.ntp_onts import Ntp_onts

    original = Ntp_onts.generate_commands
    calls = []

    def generate(self):
        calls.append(1)
        if len(calls) > 1:
            self._module.fail_json(msg="needs something")
        return original(self)

    monkeypatch.setattr(Ntp_onts, "generate_commands", generate)
    result = write(monkeypatch, "ntp_onts", NTP, device=Device("", appended))
    assert not result.get("failed")
    assert result["commands"] == NTP_COMMANDS
    assert result["verification"]["verified"] is None
    assert "needs something" in result["verification"]["message"]


def test_the_comparison_leaves_the_module_as_it_was():
    class Module(object):
        check_mode, params = False, {}

        def fail_json(self, **kwargs):
            raise AssertionError(kwargs)

    class Family(WriteVerification):
        state = "merged"

        def __init__(self):
            self._module, self.want, self.have, self.commands = Module(), {"a": 1}, {}, ["set a 1"]

        def generate_commands(self):
            self.extra = True
            if self.have.get("a") != self.want["a"]:
                self.commands.append("set a 1")

    family = Family()
    assert family.verify_write({"a": 1}) == {"verified": True, "remaining_commands": []}
    assert family.verify_write({"a": 2}) == {"verified": False, "remaining_commands": ["set a 1"]}
    assert family.commands == ["set a 1"] and family.have == {} and not hasattr(family, "extra")
    assert "fail_json" not in vars(family._module)


def test_every_module_with_verification_documents_it():
    import glob
    import inspect
    import os

    import yaml

    undocumented, checked = [], 0
    for path in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "../../../../../plugins/modules/isam_*.py"))):
        name = os.path.basename(path)[:-3]
        module = importlib.import_module("ansible_collections.nokia.isam.plugins.modules." + name)
        classes = [value for value in vars(module).values() if inspect.isclass(value) and ".config." in value.__module__]
        if any(issubclass(cls, WriteVerification) for cls in classes):
            checked += 1
            returns = yaml.safe_load(module.RETURN) or {}
            if (returns.get("verification") or {}).get("type") != "dict":
                undocumented.append(name)
    assert checked >= 45 and not undocumented
