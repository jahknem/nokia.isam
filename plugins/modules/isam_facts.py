#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright 2022 Red Hat
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""
The module file for isam_facts
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type


DOCUMENTATION = """
---
module: isam_facts
short_description: Get facts about isam devices.
version_added: "1.0.0"
description:
  - Collects facts from network devices running the isam operating
    system. This module places the facts gathered in the fact tree keyed by the
    respective resource name. Operational subsets and configuration resources
    are opt-in so a default invocation does not contact the device.
options:
  gather_subset:
    description:
      - Selects read-only operational facts to gather. Use C(!all) followed
        by one or more operational subsets for a focused query. C(all)
        gathers every operational subset. Values can be excluded with an
        initial C(M(!)).
      - C(ont_serials) returns an MSAN-wide ONT serial index under
        C(ansible_net_ont_serials). It issues C(show equipment ont interface),
        which is markedly cheaper than expanding the whole
        C(info configure equipment ont flat) tree, so prefer it when only
        C(ont-idx) to C(sernum) bindings are needed. A device that does not
        implement the command reports a warning; callers that depend on the
        index for a safety decision must treat a missing index as a failure
        rather than as "no ONTs configured".
      - The C(ont_serials) index lists only ONTs with equipment data. A configured ONT
        that has never come up can be missing although it has a serial number. To check
        whether a serial is in use, or to list every configured ONT, use C(ont_status)
        (C(show equipment ont status pon)), which has one row per configured ONT.
      - The C(config_tree) subset reads the whole flat configuration and returns it as
        a nested, lossless tree under C(ansible_net_config_tree); see
        C(config_tree_detail) and C(docs/resource-topology.md).
    required: false
    default: ['!all']
    version_added: "2.2"
  gather_network_resources:
    description:
      - Selects configuration/resource facts such as interfaces and vlans.
        Operational status, counters, alarms, and sessions belong in
        C(gather_subset) instead.
        Can specify a list of values to include a larger subset. Values
        can also be used with an initial C(M(!)) to specify that a
        specific subset should not be collected.
    required: false
    version_added: "2.9"
  gather_configuration:
    description:
      - Read the complete flat configuration once and pass it to each selected
        resource parser. This avoids one device request per resource.
    required: false
    default: false
    type: bool
    version_added: "1.0.0"
  config_tree_detail:
    description:
      - With the C(config_tree) subset, read C(info configure detail flat) instead of
        C(info configure flat). Detail also prints unset defaults, so the tree is
        complete but several times larger. Use it to survey the full configurable
        surface; the default (non-detail) is the configured content.
      - The root tree masks secret values and strips C(encrypted:) credentials from
        paths, attributes and stored CLI lines. Only device-masked placeholders such
        as C(plain:******) are retained. Leaves contain C(attrs), C(lines), C(node)
        and C(source); this view is lossless except for credential redaction.
        C(source) is C(grammar), C(resource) (resource-backed CLI metadata), or
        C(heuristic). Unknown syntax retains its redacted CLI lines even when
        the inferred nesting is approximate.
    required: false
    default: false
    type: bool
    version_added: "1.4.0"
"""

EXAMPLES = """
# Gather all facts
- isam_facts:
    gather_network_resources: all

# Collect only the interfaces facts
- isam_facts:
    gather_network_resources:
      - interfaces

# Gather operational DHCP relay information
- isam_facts:
    gather_subset:
      - "!all"
      - dhcp_relay

# Do not collect interfaces facts
- isam_facts:
    gather_network_resources:
      - "!interfaces"

# Collect interfaces and minimal default facts
- isam_facts:
    gather_network_resources: interfaces

# Read one complete configuration and reuse it for multiple resource parsers
- isam_facts:
    gather_configuration: true
    gather_network_resources:
      - interfaces
      - pon_interfaces
      - equipment_onts

# Read the whole configuration as a nested, lossless tree (ansible_net_config_tree).
# Schema-less: every line is kept, including parts no resource family models yet.
- isam_facts:
    gather_subset:
      - "!all"
      - config_tree

# The same, including unset defaults (full configurable surface; much larger)
- isam_facts:
    gather_subset:
      - "!all"
      - config_tree
    config_tree_detail: true
"""

RETURN = """
ansible_facts:
  description: Facts collected from the device.
  returned: always
  type: dict
warnings:
  description: Warnings emitted while collecting facts.
  returned: when warnings are present
  type: list
  elements: str
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.facts.facts import FactsArgs
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts import Facts


def main():
    """
    Main entry point for module execution

    :returns: ansible_facts
    """
    # FactsArgs.argument_spec is the released 0.3.x facts surface and stays frozen
    # (test_patch_compatibility); isam_facts options are added at the module entry
    # and recorded in api_baseline.json (test_api_baseline).
    argument_spec = dict(FactsArgs.argument_spec, config_tree_detail=dict(default=False, type="bool"))
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=True)
    warnings = []

    result = Facts(module).get_facts()

    ansible_facts, additional_warnings = result
    warnings.extend(additional_warnings)

    module.exit_json(ansible_facts=ansible_facts, warnings=warnings)


if __name__ == '__main__':
    main()
