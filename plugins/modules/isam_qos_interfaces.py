#!/usr/bin/python
# -*- coding: utf-8 -*-

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
---
module: isam_qos_interfaces
short_description: Manages Nokia ISAM QoS interface attributes.
description:
  - Manages an initial safe subset of C(configure qos interface).
  - Covers live-observed interface profile bindings, queue profile bindings,
    upstream bandwidth profile/sharing bindings, and simple queue priority and weight fields.
  - The full Nokia QoS interface grammar is large; unsupported fields are intentionally not rendered.
version_added: 1.0.0
author: Jan Kühnemund (@jahknem)
options:
  config:
    description: QoS interface configuration entries.
    type: list
    elements: dict
    suboptions:
      name:
        description: QoS interface identifier.
        type: str
        required: true
      scheduler_node:
        description: Scheduler node profile reference.
        type: str
      ingress_profile:
        description: Ingress QoS profile reference.
        type: str
      cac_profile:
        description: CAC profile reference.
        type: str
      ext_cac:
        description: Extended CAC setting.
        type: str
      ds_queue_sharing:
        description: Downstream queue sharing setting.
        type: bool
      us_queue_sharing:
        description: Upstream queue sharing setting.
        type: bool
      ds_num_queue:
        description: Downstream queue count.
        type: str
      ds_num_rem_queue:
        description: Downstream remote queue count.
        type: str
      us_num_queue:
        description: Upstream queue count.
        type: str
      queue_stats_on:
        description: Queue statistics collection setting.
        type: bool
      autoschedule:
        description: Autoschedule setting.
        type: bool
      oper_weight:
        description: Operational weight.
        type: int
      oper_rate:
        description: Operational rate.
        type: int
      us_vlanport_queue:
        description: Upstream VLAN port queue setting.
        type: bool
      dsfld_shaper_prof:
        description: DS field shaper profile reference.
        type: str
      bandwidth_profile:
        description: Bandwidth profile reference.
        type: str
      bandwidth_sharing:
        description: Bandwidth sharing setting.
        type: str
      aggr_usq_profile:
        description: Aggregate upstream queue profile reference.
        type: str
      aggr_dsq_profile:
        description: Aggregate downstream queue profile reference.
        type: str
      gem_sharing:
        description: GEM sharing setting.
        type: str
      scheduler_mode:
        description: 'Scheduler mode of the interface (C(scheduler-mode)): C(subscriber-hierarchy) (device default), C(service-hierarchy) or C(service-flat).'
        type: str
      mc_scheduler_node:
        description: Multicast scheduler node reference.
        type: str
      bc_scheduler_node:
        description: Broadcast scheduler node reference.
        type: str
      ds_schedule_tag:
        description: Downstream schedule tag.
        type: str
      queue:
        description: Downstream queue entries.
        type: list
        elements: dict
        suboptions:
          id:
            description: Queue identifier.
            type: int
            required: true
          priority:
            description: Queue priority.
            type: int
          weight:
            description: Queue weight.
            type: int
          oper_weight:
            description: Queue operational weight.
            type: int
          queue_profile:
            description: Queue profile reference.
            type: str
          shaper_profile:
            description: Shaper profile reference.
            type: str
      upstream_queue:
        description: Upstream queue entries.
        type: list
        elements: dict
        suboptions:
          id:
            description: Queue identifier.
            type: int
            required: true
          priority:
            description: Queue priority.
            type: int
          weight:
            description: Queue weight.
            type: int
          bandwidth_profile:
            description: Bandwidth profile reference.
            type: str
          ext_bw:
            description: Extended bandwidth setting.
            type: str
          bandwidth_sharing:
            description: Bandwidth sharing setting.
            type: str
          queue_profile:
            description: Queue profile reference.
            type: str
          shaper_profile:
            description: Shaper profile reference.
            type: str
      ds_rem_queue:
        description: Downstream remote queue entries.
        type: list
        elements: dict
        suboptions:
          id:
            description: Queue identifier.
            type: int
            required: true
          priority:
            description: Queue priority.
            type: int
          weight:
            description: Queue weight.
            type: int
  running_config:
    description:
      - 'Device-native running configuration for parsed state.'
      - 'With I(state) C(merged), C(replaced), C(overridden) or C(deleted), the current configuration to render against instead of reading the device (offline preview): this CLI text, or the canonical resource JSON as returned by C(gathered) (validated against the I(config) options).'
      - 'Offline, no command is sent and nothing is read from the device; the result holds the C(commands) that would be sent and C(before) (the supplied configuration), with C(changed) false.'
    type: str
  state:
    description:
    - The state the configuration should be left in.
    - With C(gathered) and I(config), only the instances named in I(config) are read from the device, selected by C(name) (targeted gathering). Other fields are ignored and absent instances are not returned; an instance with only default values is read with C(flat detail) and returned with its identity only, and C(read_outcomes) reports each named instance present or confirmed absent where the device allows it. Without I(config) the whole resource is read.
    - With C(merged), C(replaced) or C(deleted) and I(config), the current configuration is likewise read only for the named instances.
    - C(deleted) resets the named settings, or every setting for an interface named by C(name) alone. Values the device shows for an unset setting (C(none), C(not-applicable)) are not reset. An interface with downstream queues (e.g. an ONT UNI) keeps its C(scheduler_node), with a warning, also with C(replaced) and C(overridden) when the request omits it; the device requires one while queues exist and the queues themselves cannot be removed.
    - The device changes upstream-queue parameters only while no bridge VLAN uses the queue (C(QOS MGT error 41)); change them before attaching VLANs on the UNI.
    - C(not-applicable) is a detail-output placeholder, not a settable value. It is never sent, and unset C(none)/C(not-applicable) top-level or queue settings do not generate resets. Explicit C(none) still clears a configured profile that supports that value.
    - Provision upstream-queue bandwidth profiles before calling C(nokia.isam.isam_bridges) to attach VLANs (C(VLAN MGT error 277)). Separate module calls are executed in playbook order; this module does not reorder other tasks or create missing profiles implicitly.
    type: str
    default: merged
    choices: [merged, replaced, overridden, deleted, gathered, rendered, parsed]
"""

EXAMPLES = """
- nokia.isam.isam_qos_interfaces:
    config:
      - name: 1/1/8/28
        cac_profile: name:FD_Default
        queue:
          - id: 0
            shaper_profile: name:qssShaperDN920Mbps
    state: merged

- name: Read only the named instances (targeted gathering)
  nokia.isam.isam_qos_interfaces:
    config:
      - name: 1/1/5/1/3/1/1
    state: gathered
"""

RETURN = """
# BEGIN read_outcomes (synced from plugins/doc_fragments/read_outcomes.py; do not edit)
read_outcomes:
  description:
    - Sanitized per-instance read outcomes for a targeted read (I(state) is C(gathered)
      and I(config) names instances).
    - Each outcome names the config section that addressed the instance (for example
      C(config)) and the selector -- the instance identity, a composite identity
      recorded joined by C(/). Instances in different sections that share an identity
      value are different instances and are reported separately.
    - Each outcome records the command axis (C(ok), C(rejected) or C(failed)) and the
      instance-existence axis (C(present), C(confirmed_absent) or C(unknown)).
    - Only C(confirmed_absent) is evidence the instance is gone -- the device's explicit
      "instance does not exist" about that instance, or a header-only reply to its
      C(flat detail) read (which prints every existing instance, also one with defaults
      only). C(unknown) (an invalid-token rejection, a missing dependency, another
      instance's line, a setting whose reads never show it, or a failed read) is never
      treated as absence; keep, do not remove, configuration for C(unknown) instances.
    - When one instance is addressed by several reads, it is reported C(confirmed_absent)
      only if every read confirmed absence; a single present read proves presence; a
      failed read is reported as C(failed); anything less is C(unknown).
    - The parse axis (C(failed) or C(unverified)) is reported at resource level under
      C(parse); C(failed) means the family parser could not process the reply,
      C(unverified) that no parser records its coverage of the reply (a read never claims
      a complete parse).
    - A named instance the device rejected (C(invalid token)) is missing from C(gathered)
      exactly like an absent one; the module also warns, naming the rejected selectors.
    - The output is sanitized to stable enums, the section, the selector, and an error
      class; raw device text is never recorded. A failed targeted read fails the module
      carrying this same sanitized result.
  version_added: 1.0.0
  returned: when I(state) is C(gathered) and the read is targeted
  type: dict
# END read_outcomes
# BEGIN resource_returns (generated by tools/sync_resource_return_docs.py; do not edit)
before:
  description:
  - The configuration before the module ran, in the format of I(config).
  - With C(deleted) and I(running_config) (offline preview) it is the supplied configuration.
  returned: when I(state) is C(merged), C(replaced), C(overridden) or C(deleted)
  type: list
after:
  description:
  - The configuration read back from the device after the commands were sent, in the format of I(config).
    In check mode nothing is sent, so it shows the unchanged configuration.
  returned: when I(state) is C(merged), C(replaced), C(overridden) or C(deleted), commands were generated
    and no I(running_config) was given
  type: list
verification:
  description:
  - After a write, whether the configuration read back (I(after)) matches the request. The module compares
    the request with I(after) as it compared it with I(before) and lists what it would still send.
  - C(verified) is true when no command is left, false when C(remaining_commands) lists commands still
    needed, and null with a C(message) when the comparison could not be made. The module never fails because
    of it; use C(failed_when) for that.
  returned: when I(state) is C(merged), C(replaced), C(overridden) or C(deleted) and commands were sent
    (not in check mode, no I(running_config))
  type: dict
  sample:
    verified: true
    remaining_commands: []
commands:
  description:
  - 'The commands sent to the device (in check mode: that would be sent).'
  - With C(deleted) and I(running_config) (offline preview of the removal) they are rendered only, never
    sent.
  returned: when I(state) is C(merged), C(replaced), C(overridden) or C(deleted)
  type: list
  elements: str
rendered:
  description:
  - The commands rendered from I(config) in device-native format, without a device (offline).
  returned: when I(state) is C(rendered)
  type: list
  elements: str
gathered:
  description:
  - The configuration read from the device, in the format of I(config).
  returned: when I(state) is C(gathered)
  type: list
parsed:
  description:
  - The I(running_config) text parsed into the format of I(config), without a device.
  returned: when I(state) is C(parsed)
  type: list
# END resource_returns
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.qos_interfaces.qos_interfaces import Qos_interfacesArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.qos_interfaces.qos_interfaces import Qos_interfaces


def main():
    module = AnsibleModule(
        argument_spec=Qos_interfacesArgs.argument_spec,
        required_if=[
            ["state", "merged", ["config"]],
            ["state", "replaced", ["config"]],
            ["state", "overridden", ["config"]],
            ["state", "rendered", ["config"]],
            ["state", "parsed", ["running_config"]],
        ],
        supports_check_mode=True,
    )

    result = Qos_interfaces(module).execute_module()
    module.exit_json(**result)


if __name__ == "__main__":
    main()
