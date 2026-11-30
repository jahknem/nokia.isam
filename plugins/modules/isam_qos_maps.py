#!/usr/bin/python
# -*- coding: utf-8 -*-

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
---
module: isam_qos_maps
version_added: 1.0.0
short_description: Manage QoS maps on Nokia ISAM devices
description:
- Manage QoS mapping tables on Nokia ISAM devices.
- Supports C(tc-map-dot1p), C(dscp-map-dot1p), C(up-ctrl-pkt), and C(dn-ctrl-pkt) sub-families.
author: Jan Kühnemund (@jahknem)
notes:
- Tested against read-only output from Nokia ISAM 6.2.04ng.
options:
  config:
    type: dict
    description: QoS maps configuration.
    suboptions:
      tc_map_dot1p:
        type: list
        elements: dict
        description: List of 802.1p to traffic-class mappings.
        suboptions:
          dot1p:
            type: int
            description: 802.1p priority value (0-7).
            required: true
          tc:
            type: int
            description: Traffic class index.
          dpcolor:
            type: str
            description:
            - Output discard precedence on the queue (C(dpcolor)).
            - Device values are C(green) or C(yellow).
          policer_color:
            type: str
            description:
            - Frame colour for trTCM (C(policer-color)).
            - Device values are C(green), C(yellow) or C(red).
      dscp_map_dot1p:
        type: list
        elements: dict
        description: List of DSCP to 802.1p mappings.
        suboptions:
          dscp:
            type: str
            description: DSCP value (numeric or name like C(CS0), C(EF), etc.).
            required: true
          dot1p:
            type: int
            description: 802.1p priority value.
      up_ctrl_pkt:
        type: list
        elements: dict
        description: List of upstream control-packet classifications.
        suboptions:
          protocol:
            type: str
            description: Protocol name (e.g. C(arp), C(dhcp), C(pppoe)).
            required: true
          dscp:
            type: int
            description: DSCP value.
          pbit:
            type: int
            description: Priority bit (802.1p).
          tc:
            type: int
            description: Traffic class.
      dn_ctrl_pkt:
        type: list
        elements: dict
        description: List of downstream control-packet classifications.
        suboptions:
          protocol:
            type: str
            description: Protocol name.
            required: true
          dscp:
            type: int
            description: DSCP value.
          pbit:
            type: int
            description: Priority bit (802.1p).
          tc:
            type: int
            description: Traffic class.
  running_config:
    description:
      - 'Output from C(info configure qos), used with state C(parsed).'
      - 'With I(state) C(merged), C(replaced), C(overridden) or C(deleted), the current configuration to render against instead of reading the device (offline preview): this CLI text, or the canonical resource JSON as returned by C(gathered) (validated against the I(config) options).'
      - 'Offline, no command is sent and nothing is read from the device; the result holds the C(commands) that would be sent and C(before) (the supplied configuration), with C(changed) false.'
    type: str
  state:
    description:
    - Desired resource state.
    - With C(gathered) and I(config), only the instances named in I(config) are read from the device, selected by C(tc_map_dot1p[].dot1p) and C(dscp_map_dot1p[].dscp) and C(up_ctrl_pkt[].protocol) and C(dn_ctrl_pkt[].protocol) (targeted gathering). Other fields are ignored and absent instances are not returned; an instance with only default values is read with C(flat detail) and returned with its identity only, and C(read_outcomes) reports each named instance present or confirmed absent where the device allows it. Without I(config) the whole resource is read.
    - C(replaced) makes the named entries exactly as given and removes the entries of a named map
      that are not given; maps not named are left alone. C(overridden) does the same (an empty list
      names a map and removes all its entries); maps not named are left alone.
    - With C(replaced) and C(overridden) a ctrl-pkt entry is set exactly as given; C(dscp), C(pbit) and C(tc)
      it omits return to the device default with the inline C(no) form (e.g. C(up-ctrl-pkt igmp no dscp tc 7)).
      Values equal to the device default (C(dscp) -1, C(pbit) 7, C(tc) -1) count as unset when comparing.
    - With C(deleted) and I(config), only the sections and instances named in I(config) are deleted or reset; other sections are left alone. Without I(config) everything is deleted. Naming an entry by its identity alone is enough.
    type: str
    default: merged
    choices: [merged, replaced, overridden, deleted, gathered, rendered, parsed]
"""

EXAMPLES = """
- name: Gather QoS maps
  nokia.isam.isam_qos_maps:
    state: gathered

- name: Read only the named instances (targeted gathering)
  nokia.isam.isam_qos_maps:
    state: gathered
    config:
      tc_map_dot1p:
        - dot1p: 5
      up_ctrl_pkt:
        - protocol: dhcp

- name: Render tc-map-dot1p entries
  nokia.isam.isam_qos_maps:
    state: rendered
    config:
      tc_map_dot1p:
        - dot1p: 0
          tc: 0
        - dot1p: 7
          tc: 7

- name: Render dscp-map-dot1p entries
  nokia.isam.isam_qos_maps:
    state: rendered
    config:
      dscp_map_dot1p:
        - dscp: CS0
          dot1p: 0
        - dscp: EF
          dot1p: 5

- name: Render control-packet entries
  nokia.isam.isam_qos_maps:
    state: rendered
    config:
      up_ctrl_pkt:
        - protocol: dhcp
          dscp: 46
          tc: 7
      dn_ctrl_pkt:
        - protocol: dhcp
          tc: 3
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
  type: dict
after:
  description:
  - The configuration read back from the device after the commands were sent, in the format of I(config).
    In check mode nothing is sent, so it shows the unchanged configuration.
  returned: when I(state) is C(merged), C(replaced), C(overridden) or C(deleted), commands were generated
    and no I(running_config) was given
  type: dict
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
  type: dict
parsed:
  description:
  - The I(running_config) text parsed into the format of I(config), without a device.
  returned: when I(state) is C(parsed)
  type: dict
# END resource_returns
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.qos_maps.qos_maps import (
    Qos_mapsArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.qos_maps.qos_maps import (
    Qos_maps,
)


def main():
    module = AnsibleModule(
        argument_spec=Qos_mapsArgs.argument_spec,
        required_if=[
            ["state", "merged", ["config"]],
            ["state", "replaced", ["config"]],
            ["state", "overridden", ["config"]],
            ["state", "rendered", ["config"]],
            ["state", "parsed", ["running_config"]],
        ],
        supports_check_mode=True,
    )
    result = Qos_maps(module).execute_module()
    module.exit_json(**result)


if __name__ == "__main__":
    main()
