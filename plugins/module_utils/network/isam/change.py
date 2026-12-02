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
* check mode reads once: every instance any step names is read once per family (the
  targeted reads ``gathered`` uses; families outside TARGETED_WRITES, which their modules
  compare against the whole family, whole), then every step is computed against that read
  offline (``running_config``, the path ``test_offline_action_equivalence.py`` pins to
  equal a device read). Nothing is written, so every step sees the same device state; the
  commands are those of the family modules called one by one;
* offline (``running_config``, per family the current configuration as ``gathered``
  returns it): the same computation against the given state, without a device. A caller
  computing locally with the same collection version gets exactly what the check computes
  from the device holding that state. Refused before anything is computed for families
  without offline action states (``offline_capable``: isam_arp_relay, isam_dhcp_relay sit
  on netcommon's plain ResourceModule, which reads running_config for ``parsed`` only
  and the connection for the action states);
* a write runs every step through its family's own write path, as the family module
  does: it reads the step's instances as they are after the previous steps (the device
  creates objects itself; an ONT brings its ANI TCA entry, NTP ONT, queues), sends what
  is needed to reach the requested state, reads back and verifies. After a failed step
  the later steps are not run;
* the device rules the catalog declares (relations "unique": the device takes a field
  once per scope, e.g. an ONT serial once per PON) are checked before anything is
  computed, in every path: the family is read once whole (offline: the given state is
  the current one) and an entry whose value another instance of the same scope already
  holds is refused, naming that instance, instead of letting the command fail
  on the device.

No ``rendered``, ``overridden``, ``gathered`` or ``parsed`` here: isam_read reads several
families; ``overridden`` creates and removes in one family at once, which needs both
orders in one operation.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import time
from copy import deepcopy

from ansible.module_utils.common.arg_spec import ArgumentSpecValidator

from ansible_collections.nokia.isam.plugins.module_utils.network.isam import read as read_utils
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import (
    TARGETED_GATHER,
    TARGETED_WRITES,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import export_catalog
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
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.resource_module import IsamResourceModule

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


def offline_capable(resource):
    """Whether the family computes action states against ``running_config`` offline.

    That is the offline path of ``IsamResourceModule`` (no connection, running_config as
    the current state); netcommon's plain ResourceModule reads running_config for
    ``parsed`` only and reads the connection for the action states, so families not on
    IsamResourceModule (isam_arp_relay, isam_dhcp_relay) cannot be computed offline.
    """
    return issubclass(FAMILIES[resource][0], IsamResourceModule)


class StepFailed(Exception):
    """A family's fail_json during one step: its message and partial-execution fields."""

    def __init__(self, fields):
        super(StepFailed, self).__init__(str(fields.get("msg") or "step failed"))
        self.fields = fields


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


def _kept_items(items, keep, fields):
    """The data items of the named identities, in the order the identities are named:
    the family module's targeted read reads one instance after another, in config
    order, and hands the entries in that order (a family that merges want onto have
    builds its commands in that order, so an offline have must carry it too)."""
    out = []
    for entry in keep:
        for item in items:
            if isinstance(item, dict) and dict((name, item.get(name)) for name in fields) == entry:
                out.append(deepcopy(item))
                break
    return out


def step_have(resource, data, config):
    """What the family module reads as ``have`` for this step: for a family on targeted
    writes only the instances the step names, in the order the step names them (read by
    identity), else the whole family."""
    if resource not in TARGETED_WRITES:
        return deepcopy(data)
    named = _identities(resource, config)
    sections = _sections(resource)
    if list(sections) == ["config"]:
        return _kept_items(data or [], named.get("config") or [], read_utils._identity_fields(resource, "config"))
    have = read_utils._empty(resource)
    for section in sections:
        items = _kept_items(read_utils._section_items(data, section), named.get(section) or [],
                            read_utils._identity_fields(resource, section))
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


def write(module, step):
    """One step through its family's own write path, exactly as its module runs it: read
    the step's instances, send what is needed, read back and verify. Raises StepFailed."""
    resource = step["resource"]
    params, _values = _validated(resource, {"config": step["config"], "state": step["state"]})
    proxy = _StepModule(module, params, FAMILIES[resource][1].argument_spec, check_mode=False)
    result = FAMILIES[resource][0](proxy).execute_module()
    out = {"commands": list(result.get("commands") or []), "changed": bool(result.get("changed")),
           "warnings": list(result.get("warnings") or []) + proxy.step_warnings}
    if "verification" in result:
        out["verification"] = result["verification"]
    return out


# --- the call ------------------------------------------------------------------------------

def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _summary(step, **fields):
    out = {"operation": step["operation"], "state": step["state"], "resource": step["resource"],
           "kinds": list(step["kinds"])}
    out.update(fields)
    return out


# --- what the device takes only once: the rules declared in the relations files -------------

def _pon_of(address):
    """The PON an ONT address stands on: the first four tokens ("1/1/5/1/9" -> "1/1/5/1");
    an address with fewer tokens is its own scope."""
    return "/".join(str(address).split("/")[:4])


UNIQUE_SCOPES = {"pon": _pon_of}  # the scopes whose instances a read can tell apart


def unique_rules():
    """The device rules the relations files declare (relations README: a field unique per
    scope), as the catalog exports them: data here, not knowledge of a family. A scope not
    in UNIQUE_SCOPES cannot be told apart on a read and is not checked (test_relations.py
    keeps the declared scopes and UNIQUE_SCOPES together)."""
    return [rule for rule in export_catalog()["unique"] if rule["scope"] in UNIQUE_SCOPES]


def _addressed(identity):
    return " ".join(str(value) for value in identity.values())


def _unique_preflight(module, steps, state_of=None):
    """The unique-field rules before anything is computed: (violation, read_error, reads).

    ``violation``: the first entry the device would refuse — its field value is already
    held by another instance of the same scope (a live one, or one an earlier entry of
    this call creates first), one no earlier step removes; the caller refuses the call
    instead of letting the command fail on the device. A moved
    ONT comes as a create before its delete (the write order), so moving an ONT to
    another PON with the same serial while its old instance still exists is such a
    violation; reusing a serial after deleting its instance (delete first) is not.
    ``state_of``: the current state already in hand (offline: the given running_config,
    so no read and no device); without it the family is read once whole (as ``gathered``
    reads it), because uniqueness holds against every instance of the scope, not only
    the ones named.
    ``read_error``: (resource, exception) of a failed read, for the caller's refusal.
    """
    reads = []
    for rule in unique_rules():
        wanted = [(index, item) for index, step in enumerate(steps)
                  if step["resource"] == rule["resource"] and step["state"] in ("merged", "replaced")
                  for item in read_utils._section_items(step["config"], rule["section"])
                  if isinstance(item, dict) and item.get(rule["field"]) is not None]
        if not wanted:
            continue
        if state_of is None:
            try:
                # the family whole, as gathered reads it: uniqueness holds against every
                # instance and an instance-narrowed read cannot show the other ones.
                data = gather(module, rule["resource"], None)
            except Exception as exc:
                return None, (rule["resource"], exc), reads
            reads.append({"resource": rule["resource"], "instances": "all", "collected_at": _now(),
                          "reason": "every instance of %s (device rule: %s is unique per %s)"
                                    % (rule["section"], rule["field"], rule["scope"])})
        else:
            data = state_of.get(rule["resource"]) or read_utils._empty(rule["resource"])
        fields = read_utils._identity_fields(rule["resource"], rule["section"])
        scope_of = UNIQUE_SCOPES[rule["scope"]]  # the scope of an address (single-field identity)
        live = [(dict((name, item.get(name)) for name in fields), item[rule["field"]])
                for item in read_utils._section_items(data, rule["section"])
                if isinstance(item, dict) and item.get(rule["field"]) is not None]
        for position, (index, item) in enumerate(wanted):
            identity = dict((name, item.get(name)) for name in fields)
            removed = [dict((name, gone.get(name)) for name in fields)
                       for step in steps[:index]
                       if step["resource"] == rule["resource"] and step["state"] == "deleted"
                       for gone in read_utils._section_items(step["config"], rule["section"])
                       if isinstance(gone, dict)]
            scope = scope_of(identity[fields[0]])
            # an entry of this call before this one has the value on its instance before
            # this entry reaches the device (the steps run in order): a second new ONT of
            # one PON with the same serial is the same conflict.
            taken = live + [(dict((name, other.get(name)) for name in fields), other[rule["field"]])
                            for _index, other in wanted[:position]]
            holder = next((held for held, value in taken
                           if value == item[rule["field"]] and held != identity and scope_of(held[fields[0]]) == scope
                           and not any(held == gone for gone in removed)), None)
            if holder is not None:
                return {"rule": rule, "step": index, "identity": identity,
                        "value": item[rule["field"]], "holder": holder}, None, reads
    return None, None, reads


def _unique_refused(steps, violation, reads):
    """The refused call: the step naming the violating entry failed, nothing else ran,
    nothing was sent; the message names the instance that already holds the value and
    carries the rule's evidence."""
    rule = violation["rule"]
    msg = ("%s: %s %s cannot be written at %s: instance %s of the same %s already has it "
           "(the device refuses it: %s)"
           % (rule["resource"], rule["field"], violation["value"], _addressed(violation["identity"]),
              _addressed(violation["holder"]), rule["scope"], rule["evidence"]))
    out = [_summary(step, status="failed", commands=[], msg=msg) if index == violation["step"]
           else _summary(step, status="not_run", commands=[])
           for index, step in enumerate(steps)]
    return {"failed": True, "changed": False, "msg": msg, "steps": out, "reads": reads}


def run(module):
    """The result of one isam_change call (see the module docstring). Raises ChangeError for
    a request refused before anything is read; returns {"failed": True, ...} after that."""
    steps, secret = plan(operations(module.params))
    module.no_log_values.update(secret)
    running = module.params.get("running_config")
    if running is not None:
        return _offline(module, steps, running)
    if module.check_mode:
        return _check(module, steps)
    return _write(module, steps)


def _computed(module, steps, state_of, reads):
    out = []
    for step in steps:
        try:
            result = compute(module, step, step_have(step["resource"], state_of[step["resource"]], step["config"]))
        except StepFailed as exc:
            return {"failed": True, "changed": False, "msg": "%s: %s" % (step["resource"], exc), "reads": reads,
                    "steps": out + [_summary(s, status="not_run", commands=[]) for s in steps[len(out):]]}
        out.append(_summary(step, status="ok", commands=result["commands"], warnings=result["warnings"]))
    return {"changed": any(step["commands"] for step in out), "steps": out, "reads": reads}


def _offline(module, steps, running):
    """Every step against the given state; never reads or writes the device."""
    unable = sorted({step["resource"] for step in steps if not offline_capable(step["resource"])})
    if unable:
        raise ChangeError("%s cannot be computed offline; check them on the device" % ", ".join(unable))
    if not isinstance(running, dict):
        raise ChangeError("running_config names, per family, its current configuration as gathered returns it")
    missing = sorted(set(step["resource"] for step in steps) - set(running))
    if missing:
        raise ChangeError("running_config does not name %s (give [] or {} for a family without configuration)"
                          % ", ".join(missing))
    unknown = sorted(set(running) - set(FAMILIES))
    if unknown:
        raise ChangeError("running_config names unsupported families %s" % ", ".join(unknown))
    state_of = {}
    for resource, data in running.items():
        if not isinstance(data, (list, dict)):
            raise ChangeError("running_config %s: the configuration as gathered returns it (a list or a mapping)" % resource)
        if data:
            _params, values = _validated(resource, {"config": data, "state": "merged"})
            module.no_log_values.update(values)
        state_of[resource] = data or read_utils._empty(resource)
    violation, _read_error, _reads = _unique_preflight(module, steps, state_of)
    if violation:
        return _unique_refused(steps, violation, [])  # the given state already shows the conflict
    result = _computed(module, steps, state_of, [])
    result["changed"] = False  # as the family modules offline: nothing was sent
    return result


def _check(module, steps):
    """One read per family, then every step against it (check mode)."""
    violation, read_error, reads = _unique_preflight(module, steps)
    if read_error:
        return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % read_error,
                "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
    if violation:
        return _unique_refused(steps, violation, reads)
    state_of = {}
    for resource, config in sorted(read_requests(steps).items()):
        try:
            state_of[resource] = gather(module, resource, config)
        except Exception as exc:  # nothing computed yet: refuse the whole call
            return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % (resource, exc),
                    "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
        reads.append({"resource": resource, "instances": "all" if config is None else _identities(resource, config),
                      "collected_at": _now()})
    return _computed(module, steps, state_of, reads)


def _write(module, steps):
    """Every step through its family's write path, in order; stop at the first failure."""
    violation, read_error, reads = _unique_preflight(module, steps)
    if read_error:
        return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % read_error,
                "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
    if violation:
        return _unique_refused(steps, violation, reads)  # nothing sent
    out, changed = [], False
    for step in steps:
        try:
            result = write(module, step)
        except StepFailed as exc:
            fields = dict((key, value) for key, value in exc.fields.items()
                          if key in ("commands", "accepted", "failed_command", "pending", "failure_phase", "completion_status"))
            changed = changed or bool(exc.fields.get("changed"))
            out.append(_summary(step, status="failed", msg=str(exc), **fields))
            out += [_summary(s, status="not_run", commands=[]) for s in steps[len(out):]]
            return {"failed": True, "changed": changed, "msg": "%s: %s" % (step["resource"], exc), "steps": out, "reads": reads}
        changed = changed or result.pop("changed")
        out.append(_summary(step, status="ok", **result))
    return {"changed": changed, "steps": out, "reads": reads}
