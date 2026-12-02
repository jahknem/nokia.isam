#!/usr/bin/python
# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Several resource families on one MSAN in one call, in the device's order."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
---
module: isam_change
short_description: Change several resource families of one ISAM in one call, in the order the device needs
description:
  - The resource-module contract for several families at once. O(state) says what to do,
    O(config) names the content that matters, per family exactly as that family's module
    takes it as C(config) (for example O(config) C(interfaces) as for M(nokia.isam.isam_interfaces)).
    Each family's part is handled by that family's own code with that state, as if its
    module had been called with it.
  - The order across families comes from the collection's topology catalog. C(merged) and
    C(replaced) run in creation order (an ONT before its slot, a UNI before its bridge port),
    C(deleted) in the reverse. A family with parts on several levels runs once per level
    (C(interfaces) at ONT, UNI and VLAN-port level); each run is one step of the result.
    A change the catalog cannot place is refused, not guessed.
  - Several operations run in one call with O(operations), in the order given (for example
    the removal of named fields, then the new values). Use either O(operations) or
    O(state) with O(config).
  - In check mode every instance any step names is read once per family (families compared
    against the whole family, such as C(qos_profiles), whole), then every step is computed
    against that read. Nothing is written, so the commands are those of the family modules
    called one by one.
  - With O(running_config) the same computation runs against the given state instead of a
    read, without any device access, and nothing is sent. Computed locally with the same
    collection version, it gives what check mode gives on a device holding that state.
  - A write runs every step through its family's own write path, as the family module does,
    against the device as it is after the previous steps (the device creates some objects
    itself; an ONT brings its ANI and NTP entries), sending what is needed to reach the
    requested state, with the family's write verification. After a failed step the later
    steps are not run.
  - The device rules the collection's topology catalog declares are checked before anything
    is computed. One is known today; an ONT serial number is unique within its PON (live,
    the device answers such a command with GPON MGT error 225). An entry naming a value
    another ONT of the same PON already has refuses the call, naming that ONT, instead of
    letting the command fail on the device; check mode and a write read the family once
    whole for the check, offline the given state is checked.
  - What the steps require on the device (relations requirements — a created entry's parent
    ONT, the VLAN a bridge port joins, the QoS profiles the entries name, the UNI's
    upstream bandwidth entry) is checked for every step at once before anything is
    computed, in check mode, offline and before a write. Required objects are read by
    exact identity; step order decides what the call itself provides — an object a step
    up to the needing one (or that step itself) brings counts as present, one an earlier
    step removes and one a later step first brings (and the device lacks) is missing;
    with C(operations) the caller's step order is the device order, while C(state) with
    C(config) orders the parts so the creator comes first. The result is then failed
    with a C(missing) list
    naming every missing object once (its existence
    read, the instances that need it and the rule's evidence), the needing steps failed,
    the other steps computed as usual in check mode and offline, and nothing sent at all
    before a write. Offline a family the given state does not give says nothing; a step
    whose own parent object lives in such a family is refused by name. What went unchecked
    (offline a family the state does not give, on the device a read that failed) is named
    in C(warnings), never passed over in silence.
  - Supported families are C(ani_onts), C(bridges), C(equipment_onts), C(ethernet_onts),
    C(interfaces), C(isam_arp_relay), C(isam_dhcp_relay), C(isam_equipment), C(ntp_onts),
    C(pon_interfaces), C(qos_interfaces) and C(qos_profiles).
  - Not offered are C(overridden) (it creates and removes within one family, which needs
    both orders in one operation), C(rendered) (use O(running_config) with the state the
    target has, for example C([]) for none), and C(gathered)/C(parsed) (use
    M(nokia.isam.isam_read)).
version_added: "1.4.0"
author: Jan Kühnemund (@jahknem)
options:
  state:
    description:
      - What to do with O(config), as in the family modules.
      - Default C(merged) when O(config) is given. Not with O(operations).
    type: str
    choices: [merged, replaced, deleted]
  config:
    description:
      - Per family (the resource name, for example C(equipment_onts)), that family's C(config).
      - Not with O(operations).
    type: dict
  operations:
    description:
      - Several operations, run in this order. Each is a O(operations[].state) with a
        O(operations[].config) as above.
    type: list
    elements: dict
    suboptions:
      state:
        description: What to do with this operation's O(operations[].config).
        type: str
        choices: [merged, replaced, deleted]
        required: true
      config:
        description: Per family, that family's C(config).
        type: dict
        required: true
  running_config:
    description:
      - Compute offline against this state instead of reading the device; nothing is read
        or sent.
      - Per family, its current configuration as C(gathered) of its module returns it (a
        list or a mapping; C([]) or C({}) for none). Every family any operation names must
        be given.
      - Not available for C(isam_arp_relay) and C(isam_dhcp_relay); those families have no
        offline action states (their modules take I(running_config) for C(parsed) only),
        so a call naming one of them with O(running_config) is refused before anything is
        computed.
    type: dict
notes:
  - Supports check mode.
  - The configuration is customer data; consider C(no_log) on the task. Values the family
    argspecs mark C(no_log) are masked in the result.
"""

EXAMPLES = """
- name: Show what moving an ONT would send (check mode)
  nokia.isam.isam_change:
    operations:
      - state: merged
        config:
          equipment_onts:
            interfaces:
              - ont_idx: 1/1/5/2/9
                sernum: ALCL:00000001
                sw_ver_pland: auto
          interfaces:
            - name: "ont:1/1/5/2/9"
              admin_up: true
      - state: deleted
        config:
          equipment_onts:
            interfaces:
              - ont_idx: 1/1/5/1/9
  check_mode: true
  register: checked

- name: The same offline, against a stored state (no device access)
  nokia.isam.isam_change:
    operations: "{{ same_operations }}"
    running_config:
      equipment_onts: "{{ stored.equipment_onts }}"
      interfaces: "{{ stored.interfaces }}"

- name: Write it
  nokia.isam.isam_change:
    operations: "{{ same_operations }}"
"""

RETURN = """
changed:
  description: >-
    In check mode whether any step has commands; offline (O(running_config)) false; a write,
    whether anything was sent.
  returned: always
  type: bool
steps:
  description: One entry per step, in execution order.
  returned: always
  type: list
  elements: dict
  contains:
    operation:
      description: Index of the operation the step belongs to (0 for O(state) with O(config)).
      type: int
    state:
      description: The step's state.
      type: str
    resource:
      description: The family.
      type: str
    kinds:
      description: The kinds of object the step addresses (for example C(ont), C(uni)).
      type: list
    status:
      description: >-
        C(ok), C(failed) or C(not_run). A step that needs a C(missing) object is failed
        in check mode and offline as well as before a write.
      type: str
    missing:
      description: >-
        For a step that needs missing objects, its own C(missing) entries (each object
        once), in the shape of the result-level C(missing).
      type: list
    commands:
      description: >-
        Check mode and offline, the commands the step would send; a write, the commands it
        sent.
      type: list
    verification:
      description: After a write, the family's write verification (C(verified), C(remaining_commands)).
      type: dict
    accepted:
      description: For a failed write, the commands the device accepted before the failure.
      type: list
    failed_command:
      description: For a failed write, the command whose outcome is unknown.
      type: str
    pending:
      description: For a failed write, the commands not sent.
      type: list
    warnings:
      description: The family's warnings.
      type: list
reads:
  description: >-
    Check mode and a write, what was read before computing, per family (C(instances) by
    section, or C(all)); a write does not list the reads its steps' family modules did
    for themselves. The read of a unique-field device rule counts as one read of the
    rule's family, whole, and carries a C(reason). Requirement checks read the required
    objects by exact identity, one read per family and section, and also carry a
    C(reason). Empty offline (O(running_config)).
  returned: always
  type: list
missing:
  description: >-
    When the call is refused because the device lacks what the steps require: every
    missing object once, however many steps and instances need it. Each entry is the
    object's authoritative existence read (C(resource), C(section), C(id)), the
    C(needed_by) instances (step index, resource and identity of each instance that
    needs it) and the C(reason) (the rule and its evidence). The result is failed, the
    needing steps failed with their own C(missing), nothing was sent.
  returned: failure because of a missing requirement
  type: list
  elements: dict
warnings:
  description: >-
    When the requirements check could not judge everything; one entry per unchecked
    thing, naming it (offline, a family C(running_config) does not give; on the
    device, a read that failed) and how many instances or objects it leaves
    unjudged. What went unchecked is said, never passed over in silence.
  returned: when a requirement could not be checked
  type: list
  elements: str
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base import (
    get_resource_connection,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.change import ChangeError, run

STATES = ["merged", "replaced", "deleted"]


def main():
    module = AnsibleModule(
        argument_spec=dict(
            state=dict(type="str", choices=STATES),
            config=dict(type="dict"),
            operations=dict(type="list", elements="dict", options=dict(
                state=dict(type="str", choices=STATES, required=True),
                config=dict(type="dict", required=True),
            )),
            running_config=dict(type="dict"),
        ),
        mutually_exclusive=[["operations", "config"], ["operations", "state"]],
        required_one_of=[["operations", "config"]],
        supports_check_mode=True,
    )
    try:
        if module.params.get("running_config") is None:
            # One connection for every step; each step sees it through its own params.
            module._connection = get_resource_connection(module)
        result = run(module)
    except ChangeError as exc:
        module.fail_json(msg=str(exc), changed=False)
    if result.pop("failed", False):
        module.fail_json(**result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
