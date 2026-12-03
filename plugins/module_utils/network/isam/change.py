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
  on the device;
* what the steps require on the device (relations "requires" entries with a "need": a
  created entry's parent object, the object another entry refers to, the entry that must
  carry a setting, the profiles the entries name) is checked before anything is computed,
  in every path, for every step at once: required objects are read by exact identity (the
  read of ``reads`` carries the reason), an object a step up to the needing one (or that
  step itself) brings counts as present, one an earlier step removes and one a later step
  first brings (and the device lacks) is missing - with ``operations`` the caller's step
  order is the device order, while ``state``+``config`` orders the parts so the creator
  comes first; an object
  nowhere confirmed absent is not missing, and what is missing is reported once per object (``missing``: what
  needs it and the rule's evidence) with the needing steps failed and nothing sent.
  Offline the given state is the device; what cannot be checked (a family the state does
  not give, a read that failed) is named in ``warnings``, never passed over in silence;
  a step whose own parent object lives in a family the state does not give is refused
  by name.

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
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import export_catalog, identity
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.needs import derived_targets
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
    """The PON an ONT address stands on, as the topology's identity rules name it
    ("1/1/5/1/9" -> "1/1/5/1"); an address that is not an ONT is its own scope."""
    try:
        kind, identity_value = identity.decode("ont", str(address))
        return identity.parent_of(kind, identity_value)[1]
    except (identity.UnknownIdentity, TypeError, ValueError):
        return str(address)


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
                # Every further entry of this call that collides with the same holder for the
                # same value is reported with this one: the message names the holder once.
                others = [dict((name, other.get(name)) for name in fields)
                          for _index, other in wanted[position + 1:]
                          if other.get(rule["field"]) == item[rule["field"]]
                          and dict((name, other.get(name)) for name in fields) != identity
                          and scope_of(other[fields[0]]) == scope]
                return {"rule": rule, "step": index, "identity": identity,
                        "value": item[rule["field"]], "holder": holder, "others": others}, None, reads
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
    if violation.get("others"):
        msg += ("; %d more %s of this call take it too, likewise refused by that instance"
                % (len(violation["others"]), "entry" if len(violation["others"]) == 1 else "entries"))
    out = [_summary(step, status="failed", commands=[], msg=msg) if index == violation["step"]
           else _summary(step, status="not_run", commands=[])
           for index, step in enumerate(steps)]
    return {"failed": True, "changed": False, "msg": msg, "steps": out, "reads": reads}


# --- what the steps require on the device: the rules declared in the relations files ------------------

def _render_id(identity_value):
    """The identity of a required or needing object for messages and reasons: an address, or a
    profile named by its type and name."""
    if isinstance(identity_value, dict):
        return " ".join(str(identity_value[name]) for name in sorted(identity_value))
    return str(identity_value)


def _identity_key(resource, section, identity_value):
    """The selector of one instance by its identity value, or None when the value cannot be used."""
    try:
        fields = read_utils._identity_fields(resource, section)
        return read_utils._key(fields, read_utils._entry(fields, identity_value))
    except read_utils.ReadRequestError:
        return None


def _ancestor_chain(decoder, identity_value):
    """[(object kind, identity)] of the instance itself and its parents up to the root (the
    topology's identity rules); [] when the identity cannot be decoded: nothing is guessed."""
    out = []
    try:
        kind, current = identity.decode(decoder, identity_value)
    except (identity.UnknownIdentity, TypeError, ValueError):
        return []
    while kind and (kind, current) not in out:
        out.append((kind, current))
        parent = identity.parent_of(kind, current)
        if not parent:
            break
        kind, current = parent
    return out


def _chain_to(stop_kind, chain):
    """[(kind, identity)] from the instance's parent up to and including stop_kind; None when
    the chain does not reach it."""
    out = []
    for kind, current in chain[1:]:
        out.append((kind, current))
        if kind == stop_kind:
            return out
    return None


def _call_events(steps):
    """{(resource, section): {identity selector: [(step index, "create"|"remove")]}}, in step
    order: what the call itself brings about for an instance (a merged/replaced step brings the
    instances it names, a deleted step removes them). With ``operations`` the caller's step
    order is the device order."""
    events = {}
    for index, step in enumerate(steps):
        kind = "remove" if step["state"] == "deleted" else "create"
        resource = step["resource"]
        for section, entries in _identities(resource, step["config"]).items():
            fields = read_utils._identity_fields(resource, section)
            for entry in entries:
                log = events.setdefault((resource, section), {}).setdefault(read_utils._key(fields, entry), [])
                if (index, kind) not in log:
                    log.append((index, kind))
    return events


def _call_state(events, target, index):
    """What the call itself says about the required object for the given step: "create" (a step
    up to and including this one brings it and none removed it since: write_steps puts the
    creating step first, and a family orders its parts inside one step), "remove" (an earlier
    step removes it and no step up to this one recreates it: the device would refuse the
    instance), "late" (the call brings it only in a later step: with ``operations`` the caller's
    step order is the device order, so it is not there yet for this step - what the device has
    still decides), else None (the call says nothing: the device decides)."""
    log = events.get(target[:2], {}).get(_identity_key(target[0], target[1], target[2]), ())
    upto = [kind for i, kind in log if i <= index]
    if upto:
        return upto[-1]  # what the steps up to this one leave standing
    return "late" if "create" in [kind for i, kind in log if i > index] else None


def _carries(item, have):
    """Whether an entry carries every "have" rule: each a list field with one element carrying
    the required field (relations README: what satisfies an instance requirement)."""
    if not isinstance(item, dict):
        return False
    for list_field, required in have.items():
        values = item.get(list_field)
        if not isinstance(values, list) or not any(
                isinstance(element, dict) and element.get(required) not in (None, "") for element in values):
            return False
    return True


def _have_phrase(have):
    return " and ".join("a %s with a %s" % pair for pair in sorted(have.items()))


_REQUIREMENT_LABELS = {"ancestor": "a parent object", "attach-value": "an object an entry refers to",
                       "attach-have": "an entry that must carry a setting", "references": "a profile an entry names"}


def _requirements_wants(catalog, steps, events):
    """The requirements every creating step of the call puts on objects, as the relations
    "requires" entries declare them (every entry with a "need"). Each want: the required object,
    the instance needing it, and how a device or the given state can satisfy it."""
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.absence import _source
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.graph import _references

    decoders = dict(((binding["resource"], binding["section"]), binding["decoder"])
                    for binding in catalog["bindings"])
    profile_fields = catalog["profile_references"]
    rules = [rule for rule in catalog["requires"] if rule.get("need")]
    wants = []

    def add(index, resource, section, need_id, target, form, phrase, evidence, need, chain, chain_created):
        key = _identity_key(target[0], target[1], target[2])
        if key is None:
            return
        state = _call_state(events, target, index)
        wants.append({"step": index, "resource": resource, "section": section, "id": need_id,
                      "target": target, "target_key": "%s.%s:%s" % (target[0], target[1], key),
                      "object_kind": need.get("ancestor"), "form": form, "need": need, "chain": chain,
                      "chain_created": chain_created,
                      "created": state == "create", "removed": state == "remove",
                      "create_later": state == "late",
                      "reason": "%s.%s requires %s: %s" % (resource, section, phrase, evidence)})

    for index, step in enumerate(steps):
        if step["state"] == "deleted":
            continue  # a removal needs no requirements
        resource = step["resource"]
        for rule in rules:
            if rule["resource"] != resource:
                continue
            section, need = rule["section"], rule["need"]
            try:
                fields = read_utils._identity_fields(resource, section)
            except read_utils.ReadRequestError:
                continue
            decoder = decoders.get((resource, section))
            for item in read_utils._section_items(step["config"], section):
                if not isinstance(item, dict) or any(item.get(name) in (None, "") for name in fields):
                    continue
                identity_value = item[fields[0]] if len(fields) == 1 else dict((n, item[n]) for n in fields)
                chain = _ancestor_chain(decoder, identity_value) if len(fields) == 1 else []
                if rule.get("source_kind") and (not chain or chain[0][0] != rule["source_kind"]):
                    continue
                # the chain a step up to this one brings comes with it (write_steps keeps the
                # order, a family orders its parts inside a step); one a later step brings or
                # an earlier step removes does not
                chain_created = False
                for kind, current in chain[1:]:
                    source = _source(kind, current)
                    if source is not None and _call_state(
                            events, (source["resource"], source["section"], source["ids"][0]), index) == "create":
                        chain_created = True
                        break
                evidence = rule["evidence"]
                if "ancestor" in need:
                    ancestor = next((current for kind, current in chain if kind == need["ancestor"]), None)
                    if ancestor is None:
                        continue
                    source = _source(need["ancestor"], ancestor)
                    if source is None:
                        continue
                    target = (source["resource"], source["section"], source["ids"][0])
                    add(index, resource, section, identity_value, target, "ancestor",
                        "its %s %s" % (need["ancestor"], _render_id(target[2])), evidence, need, chain, False)
                elif "references" in need:
                    for profile_kind, name, _field in _references(item, profile_fields.get(resource) or {}):
                        if not profile_kind or not name:
                            continue
                        target = (rule["target_resource"], rule["target_section"],
                                  {"profile_type": profile_kind, "name": name})
                        add(index, resource, section, identity_value, target, "references",
                            "the %s profile %s it names" % (profile_kind, name), evidence, need, chain, False)
                else:
                    for target_id in derived_targets(need, item):
                        target = (rule["target_resource"], rule["target_section"], target_id)
                        if need.get("have"):
                            add(index, resource, section, identity_value, target, "attach-have",
                                "its %s %s with %s" % (rule["target_resource"], _render_id(target_id),
                                                       _have_phrase(need["have"])),
                                evidence, need, chain, chain_created)
                        else:
                            add(index, resource, section, identity_value, target, "attach-value",
                                "the %s %s of its entries" % (rule["target_resource"], _render_id(target_id)),
                                evidence, need, chain, chain_created)
    return wants


def _find_item(resource, section, items, key):
    """The data item of one instance selector, or None."""
    fields = read_utils._identity_fields(resource, section)
    for item in items:
        if isinstance(item, dict) and all(item.get(name) not in (None, "") for name in fields) \
                and read_utils._key(fields, item) == key:
            return item
    return None


class _Presence(object):
    """Presence of required objects and of current requiring instances: asked once per instance
    list, by exact identities (the answers of read_one: returned, confirmed absent, unverified),
    offline from the given state, where a family it does not give says nothing. An identity whose
    ask failed stays unknown: only a confirmed absence is ever reported as missing."""

    def __init__(self, module, state_of, reads):
        self._module = module
        self._state_of = state_of
        self._reads = reads
        self._present = {}     # (resource, section) -> {selector: its entry, when readable}
        self._absent = set()   # (resource, section, selector) confirmed absent
        self._asked = set()    # (resource, section, selector) asked at least once
        self._unchecked = {}   # (resource, section) -> (what failed, objects left unjudged)

    def _given_items(self, resource, section):
        data = self._state_of.get(resource) if self._state_of is not None else None
        for part in section.split("."):
            if not isinstance(data, dict) or part not in data:
                return None
            data = data[part]
        return data if isinstance(data, list) else None

    def given(self, resource, section):
        """Offline: whether the given state says anything about this instance list."""
        return self._state_of is None or self._given_items(resource, section) is not None

    def look_up(self, resource, section, identities, reason):
        """Ask for every identity not asked before; the read is recorded with its reason."""
        pending, keyed = [], {}
        for value in identities:
            key = _identity_key(resource, section, value)
            if key is None or (resource, section, key) in self._asked:
                continue
            self._asked.add((resource, section, key))
            keyed[key] = value
            pending.append(value)
        if not pending:
            return
        if self._state_of is not None:
            items = self._given_items(resource, section) or []
            for key in keyed:
                hit = _find_item(resource, section, items, key)
                if hit is None:
                    self._absent.add((resource, section, key))
                else:
                    self._present.setdefault((resource, section), {})[key] = hit
            return
        why = None
        try:
            out = read_utils.read_one(self._module, {"kind": "configuration", "resource": resource,
                                                     "section": section, "ids": pending})
        except Exception as exc:  # a broken requirement read alone never ends the call
            out = {"status": "error"}
            why = "the read failed (%s)" % exc
        self._reads.append({"resource": resource, "instances": {section: list(pending)},
                            "collected_at": _now(), "reason": reason})
        if out.get("status") not in ("ok", "partial"):
            # nothing was confirmed: the identities stay unknown, but never silently unchecked
            self._note_unchecked(resource, section,
                                 why or "the device answered status %s" % out.get("status"), pending)
            return
        items = read_utils._section_items(out.get("data"), section)
        for value in out.get("returned_ids") or []:
            key = _identity_key(resource, section, value)
            if key is not None:
                self._present.setdefault((resource, section), {})[key] = _find_item(resource, section, items, key)
        for value in out.get("confirmed_absent_ids") or []:
            key = _identity_key(resource, section, value)
            if key is not None:
                self._absent.add((resource, section, key))

    def present(self, resource, section, identity_value):
        key = _identity_key(resource, section, identity_value)
        return key is not None and key in self._present.get((resource, section), {})

    def item(self, resource, section, identity_value):
        key = _identity_key(resource, section, identity_value)
        return self._present.get((resource, section), {}).get(key)

    def absent(self, resource, section, identity_value):
        key = _identity_key(resource, section, identity_value)
        return key is not None and (resource, section, key) in self._absent

    def _note_unchecked(self, resource, section, why, identities):
        failed, before = self._unchecked.get((resource, section), (why, 0))
        self._unchecked[(resource, section)] = (why, before + len(identities))

    def unchecked(self):
        """[(what went unchecked, how many required objects it left unjudged)] of the failed
        existence reads: what they asked for is neither judged nor pretended."""
        return [(resource, section, why, n) for (resource, section), (why, n) in sorted(self._unchecked.items())]


def _gate_open(presence, want, state_of):
    """A requirement with a "gate" is checked only where the gate ancestor of the requiring
    instance is confirmed on the device (offline: in the given state): the chain up to the gate
    kind names the provisioning the rule was verified on, and the gate kind itself is what the
    device checks first (its own entry: an ONT the call creates does not open it either, since
    a fresh provisioning writes the entries in order and lets the device judge the attachment
    itself; relations README: gate)."""
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.absence import _source

    chain = _chain_to(want["need"]["gate"], want["chain"])
    if chain is None:
        return False  # not the chain the rule was verified on: nothing can be said
    gate_kind, gate_identity = chain[-1]
    source = _source(gate_kind, gate_identity)
    if source is None or not presence.given(source["resource"], source["section"]):
        return False
    presence.look_up(source["resource"], source["section"], [source["ids"][0]],
                     "requirements: the %s of the %s.%s entries (the rule is checked only where it exists)"
                     % (gate_kind, want["resource"], want["section"]))
    return presence.present(source["resource"], source["section"], source["ids"][0])


def _requirements_preflight(module, steps, state_of=None):
    """(missing, reads, refusal, warnings): what the steps that create or replace require on the
    device, against the device (offline: the given state), for every step at once.

    ``missing``: one entry per required object, however many steps and instances need it:
    {"resource", "section", "id"} (its authoritative existence read, as topology.absence names
    it), "needed_by" (the step index, the resource and the identity of the instance that needs
    it) and "reason" (the rule and its evidence). An object a step up to the needing one (or
    that step itself) brings counts as present, one an earlier step removes and nothing
    recreates before the needing step is missing, and one a later step first brings is
    missing unless the device has it already (with ``operations`` the caller's step order
    is the device order), one the device
    has and one nowhere confirmed absent is not missing; a rule whose gate is not confirmed open
    is not applied. Offline, a family the given state does not give says nothing: an ordinary
    requirement is not checked there (a ``warning`` names it, once per target section) and a
    step whose own parent object lives in such a family cannot be checked at all (``refusal``
    names it); nothing is read from a device. A requirement read that fails leaves its objects
    unjudged, never silently: a ``warning`` names it."""
    catalog = export_catalog()
    events = _call_events(steps)
    wants = _requirements_wants(catalog, steps, events)
    reads = []
    presence = _Presence(module, state_of, reads)

    if state_of is not None:
        unable = sorted("%s.%s needs its %s from %s, which running_config does not give"
                        % (want["resource"], want["section"], want["object_kind"], want["target"][0])
                        for want in wants
                        if want["form"] == "ancestor" and not want["created"]
                        and not presence.given(want["target"][0], want["target"][1]))
        if unable:
            return None, [], ("the requirements of this call cannot be checked offline: %s "
                              "(give the family in running_config, or check on the device)" % "; ".join(unable)), []

    # one read per instance list: the existence of every required object the call brings about
    # itself is not asked, and one an earlier step removes is known without asking
    round1 = {}
    unchecked = {}  # offline: (resource, section) -> how many instances need it unchecked
    for want in wants:
        if want["created"] or want["removed"]:
            continue
        if want["form"] in ("attach-value", "attach-have") and want["chain_created"]:
            continue  # a fresh provisioning brings its parents in order
        if not presence.given(want["target"][0], want["target"][1]):
            # offline: the state does not give that family; said once per section, not silence
            unchecked[want["target"][:2]] = unchecked.get(want["target"][:2], 0) + 1
            continue
        batch = (want["target"][0], want["target"][1])
        if want["target"][2] not in round1.setdefault(batch, []):
            round1[batch].append(want["target"][2])
    for (resource, section), ids in sorted(round1.items()):
        labels = sorted({_REQUIREMENT_LABELS[want["form"]] for want in wants
                         if want["target"][:2] == (resource, section)
                         and not want["created"] and not want["removed"] and not want["chain_created"]})
        presence.look_up(resource, section, ids,
                         "requirements: %s the steps require in %s.%s"
                         % ("; ".join(labels), resource, section))

    missing, index_of, needing = [], {}, {}

    def note(want, suffix=None):
        resource, section, identity_value = want["target"]
        entry = index_of.get(want["target_key"])
        if entry is None:
            entry = {"resource": resource, "section": section, "id": identity_value, "needed_by": [],
                     "reason": want["reason"] + (suffix or "")}
            index_of[want["target_key"]] = entry
            missing.append(entry)
        needed = {"step": want["step"], "resource": want["resource"], "id": want["id"]}
        if needed not in entry["needed_by"]:
            entry["needed_by"].append(needed)
        if entry not in needing.setdefault(want["step"], []):
            needing[want["step"]].append(entry)

    current_reason = ("requirements: the current entries of %s.%s (the rule is checked only for what "
                      "this call attaches anew)")
    for want in wants:
        if want["created"]:
            continue
        if want["removed"]:
            # the call itself removes the object before the needing step: the device would refuse
            note(want, "; an earlier step of the call removes it")
            continue
        target_resource, target_section, target_id = want["target"]
        if not presence.given(target_resource, target_section):
            continue  # offline: nothing can be stated about that family
        if want["form"] in ("attach-value", "attach-have") and want["chain_created"]:
            continue
        if want["form"] == "attach-have":
            presence.look_up(want["resource"], want["section"], [want["id"]],
                             current_reason % (want["resource"], want["section"]))
            if presence.present(want["resource"], want["section"], want["id"]):
                continue  # the device took this entry with the attachments it has
        elif want["form"] == "attach-value" and presence.absent(target_resource, target_section, target_id):
            presence.look_up(want["resource"], want["section"], [want["id"]],
                             current_reason % (want["resource"], want["section"]))
            current = presence.item(want["resource"], want["section"], want["id"])
            if current is not None and _render_id(target_id) in [_render_id(found)
                                                                 for found in derived_targets(want["need"], current)]:
                continue  # the device already carries this reference: the call attaches nothing new
        if presence.absent(target_resource, target_section, target_id):
            if want["form"] == "attach-have" and want["need"].get("gate") and not _gate_open(presence, want, state_of):
                continue
            note(want, "; the call creates it only in a later step" if want["create_later"] else None)
        elif want["form"] == "attach-have" and presence.present(target_resource, target_section, target_id) \
                and not _carries(presence.item(target_resource, target_section, target_id) or {},
                                 want["need"].get("have") or {}):
            note(want, "; the entry %s exists but carries no %s"
                 % (_render_id(target_id), _have_phrase(want["need"]["have"])))

    # what went unchecked is said, once per target section, never passed over in silence
    warnings = ["requirements not checked: %s.%s (not in running_config) needed by %d instance%s"
                % (resource, section, n, "" if n == 1 else "s")
                for (resource, section), n in sorted(unchecked.items())]
    warnings += ["requirements not checked: %s.%s (%s), %d required object%s could not be judged"
                 % (resource, section, why, n, "" if n == 1 else "s")
                 for resource, section, why, n in presence.unchecked()]
    return missing, reads, None, warnings


def _needing(missing):
    """{step index: [missing entries]} the missing list names."""
    out = {}
    for entry in missing:
        for need in entry["needed_by"]:
            if entry not in out.setdefault(need["step"], []):
                out[need["step"]].append(entry)
    return out


def _requirements_report(missing):
    """The message: every missing object named once, with how many instances need it."""
    return "requirements: %s" % "; ".join(
        "%s %s missing (needed by %d instance%s)"
        % (entry["resource"], _render_id(entry["id"]), len(entry["needed_by"]),
           "" if len(entry["needed_by"]) == 1 else "s")
        for entry in missing)


def _requirement_failed(steps, missing, reads, warnings=None):
    """The refused write: the steps needing a missing object failed, the others did not run,
    nothing was sent."""
    needing = _needing(missing)
    out = []
    for index, step in enumerate(steps):
        if index in needing:
            out.append(_summary(step, status="failed", commands=[], missing=needing[index],
                                msg="%s: %s" % (step["resource"], _requirements_report(needing[index]))))
        else:
            out.append(_summary(step, status="not_run", commands=[]))
    result = {"failed": True, "changed": False, "msg": _requirements_report(missing), "missing": missing,
              "steps": out, "reads": reads}
    if warnings:
        result["warnings"] = list(warnings)
    return result


def _refusal_result(refusal, steps, reads):
    return {"failed": True, "changed": False, "msg": refusal,
            "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}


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


# --- what the device created by itself while the call ran: relations "created_with" ------------------

def _object_chain(kind, identity_value):
    """[(kind, identity)]: the instance itself and its parents by the identity rules, up to
    (not including) the device itself."""
    out = [(kind, identity_value)]
    while True:
        parent = identity.parent_of(out[-1][0], out[-1][1])
        if not parent or parent[0] == "msan" or parent in out:
            return out
        out.append(parent)


def _section_list(data, section):
    """The instance list of a family state (dotted section; "config": the list itself), or None."""
    if data is None:
        return None
    if section == "config":
        return data if isinstance(data, list) else None
    for part in section.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data if isinstance(data, list) else None


def _creation_events(steps, upto, creates, decoders, state_of):
    """{(kind, identity): {"entry", "step"}}: the objects the merged/replaced steps below
    ``upto`` create (a relations section with "creates"), decoded from each entry's identity
    with the topology's rules; "entry" is the config entry bringing it about. An instance the
    state already holds is not created by the call (the step modifies it): nothing is then
    assumed about entries the device would have created with it back then."""
    events = {}
    for index, step in enumerate(steps[:upto]):
        if step["state"] == "deleted":
            continue
        for kind, creator in creates.items():
            if creator["resource"] != step["resource"]:
                continue
            try:
                fields = read_utils._identity_fields(creator["resource"], creator["section"])
            except read_utils.ReadRequestError:
                continue
            decoder = decoders.get((creator["resource"], creator["section"]))
            held = _section_list(state_of.get(creator["resource"]), creator["section"])
            for item in read_utils._section_items(step["config"], creator["section"]):
                if not isinstance(item, dict) or any(item.get(name) in (None, "") for name in fields):
                    continue
                value = item[fields[0]] if len(fields) == 1 else dict((name, item[name]) for name in fields)
                if any(isinstance(held_item, dict) and all(held_item.get(name) == item[name] for name in fields)
                       for held_item in (held or [])):
                    continue
                try:
                    made_kind, made_identity = identity.decode(decoder, value)
                except (identity.UnknownIdentity, TypeError, ValueError):
                    continue
                if made_kind == kind:
                    events[(kind, made_identity)] = {"entry": item, "step": index}
    return events


def _attach_rules(rows):
    """{"join" rules by target section} (relations README: "created_by" "join": the object
    comes up with every value an entry of that section attaches)."""
    rules = {}
    for row in rows:
        join = (row.get("created_by") or {}).get("join")
        if join:
            rules[tuple(join["section"].split(".", 1))] = join
    return rules


def _attach_events(steps, upto, rules):
    """{(resource, section): [(step index, entry)]}: entries the merged/replaced steps below
    ``upto`` write into a section some created_with entry attaches values from."""
    out = {}
    for index, step in enumerate(steps[:upto]):
        if step["state"] == "deleted":
            continue
        for (resource, section) in rules:
            if step["resource"] != resource:
                continue
            items = [item for item in read_utils._section_items(step["config"], section) if isinstance(item, dict)]
            if items:
                out.setdefault((resource, section), []).extend((index, item) for item in items)
    return out


def _attaches(join, identity_value, attached):
    """Whether one of the attached entries names this instance's port and derived value
    ("vlan" is a "requires" "need" of the "from" form)."""
    records = attached.get(tuple(join["section"].split(".", 1)), ())
    for _index, item in records:
        port = item.get(join["port"])
        if port is None or not isinstance(identity_value, tuple) or len(identity_value) != 3 \
                or str(port) != str(identity_value[1]):
            continue
        if any(str(identity_value[2]) == str(value) for value in derived_targets(join["vlan"], item)):
            return True
    return False


def _default_fields(row, kind, identity_value, created):
    """The fields of a "created_with" default the device really brings: a field with a
    "default_if" condition only when the creating step of the condition object in the
    instance's parent chain proves it (relations README: "default_if")."""
    values = deepcopy(row["default"])
    for name, need in (row.get("default_if") or {}).items():
        if name not in values:
            continue
        holder = next((created[(need["object"], current)] for k, current in _object_chain(kind, identity_value)
                       if k == need["object"] and (need["object"], current) in created), None)
        if holder is None or holder["entry"].get(need["field"]) != need["value"]:
            values.pop(name)
    return values


def _apply_created_with(live, steps, upto, catalog):
    """The entries the device has created by itself when step ``upto`` runs, into the state
    the computations read: a step below ``upto`` created the object they come with (relations
    "created_with"; a kind no section "creates" comes up as the entry's "created_by" says -
    with its topology parent, or with a value an earlier step attaches). Never invented
    values: an entry whose default is not recorded (None) is never assumed, and a conditional
    default field only counts when the creating step's config meets its condition. This is
    what the write finds on the device at that point - the check and the offline computation
    see the device before anything ran, so the state is carried forward here (family
    knowledge stays in the relations files, the catalog supplies it as data)."""
    decoders = {(binding["resource"], binding["section"]): binding["decoder"] for binding in catalog["bindings"]}
    rows = catalog["created_with"]
    created = _creation_events(steps, upto, catalog["creates"], decoders, live)
    attached = _attach_events(steps, upto, _attach_rules(rows))
    if not created and not attached:
        return
    for row in rows:
        if row["default"] is None:
            continue  # the values the device brings are not recorded: nothing may be assumed
        decoder = decoders.get((row["resource"], row["section"]))
        fields = row["identity"] if isinstance(row["identity"], list) else [row["identity"]]
        target = _section_list(live.get(row["resource"]), row["section"])
        if target is None:
            continue  # this call's state does not hold that instance list
        for step in steps:
            if step["state"] == "deleted" or step["resource"] != row["resource"]:
                continue
            for item in read_utils._section_items(step["config"], row["section"]):
                if not isinstance(item, dict) or any(item.get(name) in (None, "") for name in fields):
                    continue
                identity_value = item[fields[0]] if len(fields) == 1 else dict((name, item[name]) for name in fields)
                prefix = row["prefix"]
                if prefix is not None and not (isinstance(identity_value, str) and identity_value.startswith(prefix)):
                    continue
                try:
                    kind, instance = identity.decode(decoder, identity_value)
                except (identity.UnknownIdentity, TypeError, ValueError):
                    continue
                if kind != row["object"]:
                    continue
                record = created.get((kind, instance))
                if record is None:
                    by = row.get("created_by") or {}
                    if by.get("parent_created"):
                        record = next((created[parent] for parent in _object_chain(kind, instance)[1:]
                                       if parent in created), None)
                    if record is None and by.get("join") and _attaches(by["join"], instance, attached):
                        record = {}  # the object comes up with the attached value itself
                if record is None:
                    continue
                values = _default_fields(row, kind, instance, created)
                entry = (dict(((fields[0], identity_value),), **values) if len(fields) == 1
                         else dict(dict((name, item[name]) for name in fields), **values))
                key = read_utils._key(fields, dict((name, item.get(name)) for name in fields))
                if any(isinstance(held, dict) and all(held.get(name) is not None for name in fields)
                       and read_utils._key(fields, held) == key for held in target):
                    continue  # the device holds that instance already: its values win
                target.append(entry)


def _computed(module, steps, state_of, reads, missing=None, needing=None, warnings=None):
    # The write runs every step against the device as it is by then, the created entries included;
    # the check and the offline computation see the one state read before anything ran, so they
    # carry it forward the same way (relations "created_with": what the device creates itself).
    catalog = export_catalog()
    live = deepcopy(state_of)
    out = []
    for index, step in enumerate(steps):
        if needing and index in needing:
            out.append(_summary(step, status="failed", commands=[], missing=needing[index],
                                msg="%s: %s" % (step["resource"], _requirements_report(needing[index]))))
            continue
        _apply_created_with(live, steps, index, catalog)
        try:
            result = compute(module, step, step_have(step["resource"], live[step["resource"]], step["config"]))
        except StepFailed as exc:
            result = {"failed": True, "changed": False, "msg": "%s: %s" % (step["resource"], exc), "reads": reads,
                      "steps": out + [_summary(s, status="not_run", commands=[]) for s in steps[len(out):]]}
            if warnings:
                result["warnings"] = list(warnings)
            return result
        out.append(_summary(step, status="ok", commands=result["commands"], warnings=result["warnings"]))
    result = {"changed": any(step["commands"] for step in out), "steps": out, "reads": reads}
    if warnings:
        # what the requirements check could not judge: said, not passed over
        result["warnings"] = list(warnings)
    if missing:
        # every other step was computed as usual; the call is still refused: what it needs
        # on the device is missing
        result.update({"failed": True, "changed": False, "missing": missing,
                       "msg": _requirements_report(missing)})
    return result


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
    missing, _requirement_reads, refusal, warnings = _requirements_preflight(module, steps, state_of)
    if refusal:
        return _refusal_result(refusal, steps, [])
    result = _computed(module, steps, state_of, [], missing=missing or None,
                       needing=_needing(missing) if missing else None, warnings=warnings)
    result["changed"] = False  # as the family modules offline: nothing was sent
    return result


def _check(module, steps):
    """One read per family, then every step against it (check mode); the requirements of the
    steps come first: one check shows everything the device lacks at once, and the steps that
    do not need a missing object are computed as usual."""
    violation, read_error, reads = _unique_preflight(module, steps)
    if read_error:
        return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % read_error,
                "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
    if violation:
        return _unique_refused(steps, violation, reads)
    missing, requirement_reads, refusal, warnings = _requirements_preflight(module, steps)
    reads += requirement_reads
    if refusal:
        return _refusal_result(refusal, steps, reads)
    needing = _needing(missing) if missing else {}
    state_of = {}
    remaining = [step for index, step in enumerate(steps) if index not in needing]
    for resource, config in sorted(read_requests(remaining).items()):
        try:
            state_of[resource] = gather(module, resource, config)
        except Exception as exc:  # nothing computed yet: refuse the whole call
            return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % (resource, exc),
                    "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
        reads.append({"resource": resource, "instances": "all" if config is None else _identities(resource, config),
                      "collected_at": _now()})
    return _computed(module, steps, state_of, reads, missing=missing or None, needing=needing or None,
                     warnings=warnings)


def _write(module, steps):
    """Every step through its family's write path, in order; stop at the first failure.
    The requirements are checked before anything is sent: a call that needs an object neither
    the device nor a later step of the call provides is refused, nothing sent."""
    violation, read_error, reads = _unique_preflight(module, steps)
    if read_error:
        return {"failed": True, "changed": False, "msg": "Reading %s failed: %s" % read_error,
                "steps": [_summary(step, status="not_run", commands=[]) for step in steps], "reads": reads}
    if violation:
        return _unique_refused(steps, violation, reads)  # nothing sent
    missing, requirement_reads, refusal, warnings = _requirements_preflight(module, steps)
    reads += requirement_reads
    if refusal:
        return _refusal_result(refusal, steps, reads)
    if missing:
        return _requirement_failed(steps, missing, reads, warnings)  # nothing sent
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
            result = {"failed": True, "changed": changed, "msg": "%s: %s" % (step["resource"], exc), "steps": out,
                      "reads": reads}
            if warnings:
                result["warnings"] = list(warnings)
            return result
        changed = changed or result.pop("changed")
        out.append(_summary(step, status="ok", **result))
    result = {"changed": changed, "steps": out, "reads": reads}
    if warnings:
        result["warnings"] = list(warnings)  # what the requirement reads could not judge
    return result
