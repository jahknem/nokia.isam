# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Several resource families on one MSAN in one call, in the device's order (isam_change).

The resource-module contract for several families at once: an operation is a ``state``
(merged, replaced, deleted) and a ``config`` naming, per family, exactly what that
family's module takes as ``config``. Each family's part is handled by that family's
config class with that state, as if its module had been called with it. What this adds:

* the order across families: ``topology.write_order.write_steps`` splits an operation
  into steps (a family with parts on several levels is one step per level), creation in
  write order, removal in its reverse; operations run in the order given;
* one read: before anything is computed, every instance any step names is read once per
  family (the targeted reads ``gathered`` uses; families outside TARGETED_WRITES, which
  their modules compare against the whole family, whole);
* check mode: every step is computed against that one read, offline (``running_config``,
  the path ``test_offline_action_equivalence.py`` pins to equal a device read). Nothing is
  written, so every step sees the same device state; the commands are those of the
  family modules called one by one;
* a write: the same computation first (the re-check). With ``expected_commands`` (per
  step, the command lines a caller approved) nothing is sent unless the re-check gives
  exactly those. Then step by step, each through its family's own execution path (fresh
  read of its instances, its own ``run_commands``, its write verification): the device
  creates objects itself (an ONT brings its ANI TCA entry, NTP ONT, queues), so a later
  step generally has less to send than the re-check showed. A step sends only commands
  within the approved ones of that step (``within``); anything beyond stops the write
  before that step sends anything. On a failure the later steps are not run.

No ``rendered``, ``overridden``, ``gathered`` or ``parsed`` here: the family modules
render offline and isam_read reads several families; ``overridden`` creates and removes
in one family at once, which needs both orders in one operation.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import shlex
import time
from copy import deepcopy

from ansible.module_utils.common.arg_spec import ArgumentSpecValidator

from ansible_collections.nokia.isam.plugins.module_utils.network.isam import read as read_utils
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config_grammar import CONFIG_GRAMMAR
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import (
    TARGETED_GATHER,
    TARGETED_WRITES,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.write_order import write_steps

# Ansible ships a module only the module_utils it finds imported by name: every family is
# imported here (and only these families are accepted).
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.ani_onts.ani_onts import Ani_ontsArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.arp_relay.arp_relay import Isam_arp_relayArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.bridges.bridges import BridgesArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.dhcp_relay.dhcp_relay import Isam_dhcp_relayArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.equipment_onts.equipment_onts import (
    Equipment_ontsArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.ethernet_onts.ethernet_onts import (
    Ethernet_ontsArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.interfaces.interfaces import InterfacesArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.isam_equipment.isam_equipment import (
    Isam_equipmentArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.ntp_onts.ntp_onts import Ntp_ontsArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.pon_interfaces.pon_interfaces import (
    Pon_interfacesArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.qos_interfaces.qos_interfaces import (
    Qos_interfacesArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.qos_profiles.qos_profiles import Qos_profilesArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.ani_onts.ani_onts import Ani_onts
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.arp_relay.arp_relay import Isam_arp_relay
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.bridges.bridges import Bridges
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.dhcp_relay.dhcp_relay import Isam_dhcp_relay
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.equipment_onts.equipment_onts import Equipment_onts
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.ethernet_onts.ethernet_onts import Ethernet_onts
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.interfaces.interfaces import Interfaces
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.isam_equipment.isam_equipment import Isam_equipment
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.ntp_onts.ntp_onts import Ntp_onts
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.pon_interfaces.pon_interfaces import Pon_interfaces
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.qos_interfaces.qos_interfaces import Qos_interfaces
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.qos_profiles.qos_profiles import Qos_profiles

# resource -> (config class, argspec class): the families an operation may name.
FAMILIES = {
    "ani_onts": (Ani_onts, Ani_ontsArgs),
    "bridges": (Bridges, BridgesArgs),
    "equipment_onts": (Equipment_onts, Equipment_ontsArgs),
    "ethernet_onts": (Ethernet_onts, Ethernet_ontsArgs),
    "interfaces": (Interfaces, InterfacesArgs),
    "isam_arp_relay": (Isam_arp_relay, Isam_arp_relayArgs),
    "isam_dhcp_relay": (Isam_dhcp_relay, Isam_dhcp_relayArgs),
    "isam_equipment": (Isam_equipment, Isam_equipmentArgs),
    "ntp_onts": (Ntp_onts, Ntp_ontsArgs),
    "pon_interfaces": (Pon_interfaces, Pon_interfacesArgs),
    "qos_interfaces": (Qos_interfaces, Qos_interfacesArgs),
    "qos_profiles": (Qos_profiles, Qos_profilesArgs),
}

STATES = ("merged", "replaced", "deleted")
_PHASE = {"merged": "create", "replaced": "create", "deleted": "delete"}


class ChangeError(ValueError):
    """A request the module refuses before reading or sending anything."""


class StepFailed(Exception):
    """A family's fail_json during one step: its message and partial-execution fields."""

    def __init__(self, fields):
        super(StepFailed, self).__init__(str(fields.get("msg") or "step failed"))
        self.fields = fields


class OutsideApproval(Exception):
    """A step would send commands that are not within the approved ones."""

    def __init__(self, commands):
        super(OutsideApproval, self).__init__("%d command(s) outside the approved ones" % len(commands))
        self.commands = commands


class _StepModule(object):
    """The real module, seen by one step with its own params (as read._ReadModule).

    Config classes take their request from ``module.params`` and report through
    ``fail_json``/``warn``; here fail_json ends the step (StepFailed, keeping the partial-
    execution fields), warnings are collected per step. Connection and socket are the
    real module's; check mode can be forced (the computations against the one read).
    """

    def __init__(self, module, params, argument_spec, check_mode=None):
        self.__dict__["_real"] = module
        self.params = params
        self.argument_spec = argument_spec
        self.step_warnings = []
        if check_mode is not None:
            self.check_mode = check_mode

    def __getattr__(self, name):
        return getattr(self.__dict__["_real"], name)

    def fail_json(self, **kwargs):
        raise StepFailed(kwargs)

    def warn(self, warning):
        self.step_warnings.append(str(warning))

    def exit_json(self, **kwargs):  # pragma: no cover - a step never exits the module
        raise AssertionError("a step must not exit the module")


def _validated(resource, params):
    """(params as AnsibleModule would give them to the family, no_log values) or ChangeError."""
    spec = FAMILIES[resource][1].argument_spec
    result = ArgumentSpecValidator(spec).validate(params)
    if result.error_messages:
        raise ChangeError("%s: %s" % (resource, "; ".join(result.error_messages)))
    return result.validated_parameters, set(getattr(result, "_no_log_values", ()) or ())


def operations(params):
    """The operations of a call: ``operations``, or ``state`` with ``config`` as one."""
    if params.get("operations"):
        ops = [{"state": op.get("state"), "config": op.get("config")} for op in params["operations"]]
    elif params.get("config") is not None:
        ops = [{"state": params.get("state") or "merged", "config": params["config"]}]
    else:
        raise ChangeError("Give config (with state) or operations")
    for index, op in enumerate(ops):
        if op["state"] not in STATES:
            raise ChangeError("operation %d: state must be one of %s" % (index, ", ".join(STATES)))
        config = op["config"]
        if not isinstance(config, dict) or not config:
            raise ChangeError("operation %d: config must name at least one family" % index)
        unknown = sorted(set(config) - set(FAMILIES))
        if unknown:
            raise ChangeError("operation %d: unsupported families %s (supported: %s)"
                              % (index, ", ".join(unknown), ", ".join(sorted(FAMILIES))))
        empty = sorted(name for name, value in config.items() if not value)
        if empty:
            raise ChangeError("operation %d: empty config for %s" % (index, ", ".join(empty)))
    return ops


def plan(ops):
    """(steps, no_log values). Steps in execution order: {operation, state, resource, kinds, config}.

    Every family part is validated with the family's argspec first; the order comes from
    write_steps (refused, never guessed, when the catalog cannot place something).
    """
    secret = set()
    steps = []
    for index, op in enumerate(ops):
        for resource, config in op["config"].items():
            _params, values = _validated(resource, {"config": config, "state": op["state"]})
            secret |= values
        try:
            ordered = write_steps(deepcopy(op["config"]), _PHASE[op["state"]])
        except ValueError as exc:
            raise ChangeError("operation %d: the write order cannot place this change: %s" % (index, exc))
        for step in ordered["steps"]:
            steps.append({"operation": index, "state": op["state"], "resource": step["resource"],
                          "kinds": [kind for kind in step.get("kinds") or [] if isinstance(kind, str)],
                          "config": step["config"]})
    return steps, secret


def _sections(resource):
    return TARGETED_GATHER.get(resource) or {}


def _identities(resource, config):
    """{section: [identity entry]} of the instances a step config names."""
    named = {}
    for section in _sections(resource):
        fields = read_utils._identity_fields(resource, section)
        for item in read_utils._section_items(config, section):
            if isinstance(item, dict) and all(item.get(name) not in (None, "") for name in fields):
                entry = dict((name, item[name]) for name in fields)
                if entry not in named.setdefault(section, []):
                    named[section].append(entry)
    return named


def _config_of(resource, named):
    """The module config naming ``named`` ({section: [identity entry]})."""
    sections = _sections(resource)
    if list(sections) == ["config"]:
        return list(named.get("config") or [])
    config = {}  # type: dict
    for section, entries in named.items():
        nested = read_utils._nest(section, entries)
        for key, value in nested.items():
            config.setdefault(key, {})
            if isinstance(value, list):
                config[key] = value
            else:
                config[key].update(value)
    return config


def read_requests(steps):
    """{resource: config naming every instance any step names, or None for the whole family}."""
    requests = {}
    for step in steps:
        resource = step["resource"]
        if resource not in TARGETED_WRITES:
            requests[resource] = None  # its module compares against the whole family
            continue
        named = requests.setdefault(resource, {})
        if named is None:
            continue
        for section, entries in _identities(resource, step["config"]).items():
            for entry in entries:
                if entry not in named.setdefault(section, []):
                    named[section].append(entry)
    return dict((resource, None if named is None else _config_of(resource, named))
                for resource, named in requests.items())


def gather(module, resource, config):
    """The family's configuration as its module reads it as ``have`` (unredacted)."""
    data, _warnings, _outcomes, _spec = read_utils._gather_config(module, resource, config)
    if data in (None, "", {}, []):
        data = read_utils._empty(resource)
    return data


def step_have(resource, data, config):
    """What the family module reads as ``have`` for this step: for a family on targeted
    writes only the instances the step names (read by identity), else the whole family."""
    if resource not in TARGETED_WRITES:
        return deepcopy(data)
    named = _identities(resource, config)
    sections = _sections(resource)
    if list(sections) == ["config"]:
        keep = named.get("config") or []
        fields = read_utils._identity_fields(resource, "config")
        return [deepcopy(item) for item in (data or []) if isinstance(item, dict)
                and dict((name, item.get(name)) for name in fields) in keep]
    have = read_utils._empty(resource)
    for section in sections:
        keep = named.get(section) or []
        fields = read_utils._identity_fields(resource, section)
        items = [deepcopy(item) for item in read_utils._section_items(data, section)
                 if isinstance(item, dict) and dict((name, item.get(name)) for name in fields) in keep]
        target = have
        parts = section.split(".")
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = items
    return have


def compute(module, step, have):
    """The commands of one step against ``have``, offline (check mode, no device)."""
    resource = step["resource"]
    params, _values = _validated(resource, {"config": step["config"], "state": step["state"],
                                            "running_config": json.dumps(have)})
    proxy = _StepModule(module, params, FAMILIES[resource][1].argument_spec, check_mode=True)
    result = FAMILIES[resource][0](proxy).execute_module()
    return {"commands": list(result.get("commands") or []),
            "warnings": list(result.get("warnings") or []) + proxy.step_warnings}


def write(module, step, allowed):
    """One step written through its family's own execution path, sending only commands
    within ``allowed``. Returns the step result; raises StepFailed or OutsideApproval."""
    resource = step["resource"]
    params, _values = _validated(resource, {"config": step["config"], "state": step["state"]})
    proxy = _StepModule(module, params, FAMILIES[resource][1].argument_spec, check_mode=False)
    family = FAMILIES[resource][0](proxy)  # reads the step's instances as they are now
    inner = family.run_commands

    def guarded():
        compact = getattr(family, "_compact", None)
        if compact:
            compact()  # the lines exactly as they would be sent
        outside = [command for command in family.commands if not within(command, allowed)]
        if outside:
            raise OutsideApproval(outside)
        inner()

    family.run_commands = guarded
    result = family.execute_module()
    out = {"commands": list(result.get("commands") or []), "changed": bool(result.get("changed")),
           "warnings": list(result.get("warnings") or []) + proxy.step_warnings}
    if "verification" in result:
        out["verification"] = result["verification"]
    return out


# --- within: is a command line covered by the approved lines? -----------------------------

def _tokens(line):
    try:
        return shlex.split(line, posix=False)
    except ValueError:
        return None


def _node(tokens):
    """(path tokens, clause tokens) of 'configure <node> <clauses>' by the CLI grammar, or None.

    The grammar node whose path matches the longest prefix; ('kw', x) must be the token,
    ('id',) and ('val',) take one token each.
    """
    if not tokens or tokens[0] != "configure":
        return None
    best = None
    for node in CONFIG_GRAMMAR.values():
        path = node["path"]
        if len(path) + 1 > len(tokens):
            continue
        ok = True
        for part, token in zip(path, tokens[1:]):
            if part[0] == "kw" and part[1] != token:
                ok = False
                break
        if ok and (best is None or len(path) > len(best[0]["path"])):
            best = (node, len(path) + 1)
    if best is None:
        return None
    return best[0], tokens[:best[1]], tokens[best[1]:]


def _clauses(node, tokens):
    """The clauses of a node line as a list of (negated, keyword, value), or None when a
    token is not an attribute of the node (a sub-node such as 'queue 0', or unknown)."""
    attrs = node["attrs"]
    clauses = []
    index = 0
    while index < len(tokens):
        negated = tokens[index] == "no"
        if negated:
            index += 1
        if index >= len(tokens) or tokens[index] not in attrs:
            return None
        keyword = tokens[index]
        index += 1
        value = None
        if attrs[keyword].get("value") and not negated:
            if index >= len(tokens):
                return None
            value = tokens[index]
            index += 1
        clauses.append((negated, keyword, value))
    return clauses


def within(line, allowed):
    """Whether ``line`` sends nothing beyond the ``allowed`` lines.

    Identical to an allowed line; or, for a line the CLI grammar can split, the same node
    (path and identity) as an allowed line and every clause of it present in that line
    (the device's own state made some clauses unnecessary). A line the grammar cannot
    split must be identical to an allowed one.
    """
    if line in allowed:
        return True
    tokens = _tokens(line)
    parsed = _node(tokens) if tokens else None
    if parsed is None:
        return False
    node, path, rest = parsed
    clauses = _clauses(node, rest)
    if clauses is None:
        return False
    for candidate in allowed:
        other_tokens = _tokens(candidate)
        other = _node(other_tokens) if other_tokens else None
        if other is None or other[0] is not node or other[1] != path:
            continue
        other_clauses = _clauses(node, other[2])
        if other_clauses is not None and all(clause in other_clauses for clause in clauses):
            return True
    return False


# --- the call ------------------------------------------------------------------------------

def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _summary(step, **fields):
    out = {"operation": step["operation"], "state": step["state"], "resource": step["resource"],
           "kinds": list(step["kinds"])}
    out.update(fields)
    return out


def run(module):
    """The result of one isam_change call (see the module docstring). Raises ChangeError for
    a request refused before anything is read; returns {"failed": True, ...} after that."""
    params = module.params
    ops = operations(params)
    steps, secret = plan(ops)
    module.no_log_values.update(secret)
    expected = params.get("expected_commands")
    if expected is not None:
        if not isinstance(expected, list) or not all(isinstance(lines, list) for lines in expected):
            raise ChangeError("expected_commands is a list with the command lines of every step")
        if len(expected) != len(steps):
            raise ChangeError("expected_commands names %d steps, this change has %d" % (len(expected), len(steps)))

    # One read per family, before anything is computed or sent.
    reads, data = [], {}
    for resource, config in sorted(read_requests(steps).items()):
        try:
            data[resource] = gather(module, resource, config)
        except Exception as exc:  # nothing has been sent: refuse the whole call
            return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % (resource, exc),
                    "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
        reads.append({"resource": resource, "instances": "all" if config is None else _identities(resource, config),
                      "collected_at": _now()})

    checked = []
    for step in steps:
        try:
            checked.append(compute(module, step, step_have(step["resource"], data[step["resource"]], step["config"])))
        except StepFailed as exc:
            return {"failed": True, "changed": False, "msg": "%s: %s" % (step["resource"], exc),
                    "steps": [_summary(s, status="not_run", commands=[]) for s in steps], "reads": reads}

    if module.check_mode:
        out = [_summary(step, status="ok", commands=result["commands"], warnings=result["warnings"])
               for step, result in zip(steps, checked)]
        return {"changed": any(result["commands"] for result in checked), "steps": out, "reads": reads}

    if expected is not None:
        differs = [index for index, (result, lines) in enumerate(zip(checked, expected)) if result["commands"] != lines]
        if differs:
            return {"failed": True, "changed": False, "differs": differs, "reads": reads,
                    "msg": "The device is no longer where the approval saw it: steps %s differ; nothing was sent"
                           % ", ".join(str(index) for index in differs),
                    "steps": [_summary(step, status="not_run", commands=result["commands"])
                              for step, result in zip(steps, checked)]}

    out, changed = [], False
    for index, step in enumerate(steps):
        allowed = expected[index] if expected is not None else checked[index]["commands"]
        if not allowed:
            # Nothing approved for this step, so nothing may be sent: not read, not run.
            out.append(_summary(step, status="ok", commands=[], changed=False))
            continue
        try:
            result = write(module, step, allowed)
        except OutsideApproval as exc:
            out.append(_summary(step, status="failed", commands=[], outside_approval=exc.commands))
            return _failed(steps, out, changed, reads, "%s: %s; this step sent nothing" % (step["resource"], exc))
        except StepFailed as exc:
            fields = dict((key, value) for key, value in exc.fields.items()
                          if key in ("commands", "accepted", "failed_command", "pending", "failure_phase", "completion_status"))
            changed = changed or bool(exc.fields.get("changed"))
            out.append(_summary(step, status="failed", msg=str(exc), **fields))
            return _failed(steps, out, changed, reads, "%s: %s" % (step["resource"], exc))
        changed = changed or result.pop("changed")
        out.append(_summary(step, status="ok", **result))
    return {"changed": changed, "steps": out, "reads": reads}


def _failed(steps, out, changed, reads, msg):
    out = out + [_summary(step, status="not_run", commands=[]) for step in steps[len(out):]]
    return {"failed": True, "changed": changed, "msg": msg, "steps": out, "reads": reads}
