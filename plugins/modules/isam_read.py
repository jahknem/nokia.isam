#!/usr/bin/python
# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Several isolated reads on one MSAN, each with its own outcome."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
---
module: isam_read
short_description: Read several configuration families and operational subsets of one ISAM, each with its own outcome
description:
  - Runs a list of reads on one MSAN and returns one result per read, in request order.
  - A read is a whole configuration family, a whole operational subset, or only some
    instances of one instance list of a configuration family (targeted gathering, the
    same read the family module does with C(state=gathered) and C(config)).
  - Every read is isolated. A read that fails, or a family the MSAN does not support,
    becomes a result with C(status=error) and the next read runs; the module itself
    only fails when it cannot run at all.
  - Two reads in a row that fail on the transport - the MSAN did not answer (a command
    timeout, a lost connection) - declare it unanswering for the call, and the reads
    remaining in it are not attempted (C(status=error) with C(error=not_attempted)) and
    leave what they name unverified. One timeout alone never stops the reads; an error
    the MSAN answers (e.g. C(invalid token)) is an answer and resets the count.
  - A targeted read says which named instances were found (C(returned_ids)), which
    the device confirmed absent (C(confirmed_absent_ids)) and which stay unverified
    (C(unverified_ids)). Only a confirmed absence establishes that an instance does
    not exist.
  - Known credential fields are removed from the data (fields the family marks
    C(no_log) and common credential names). Warnings are reduced to stable categories;
    the device's own text is never returned.
  - This module never writes configuration.
  - A missing dependency is not absence by itself. For a dependency gap, this module
    can read an authoritative section of the object's containment lineage by exact
    identity, using the shared relation model. Only a confirmed absent owner proves
    the dependent entry absent. Present, conflicting, failed or ambiguous evidence
    leaves it unverified. Proof reads are reused within this batch, never across runs.
version_added: "1.0.0"
author: Jan Kühnemund (@jahknem)
options:
  reads:
    description: The reads to run, in order.
    type: list
    elements: dict
    required: true
    suboptions:
      kind:
        description:
          - C(configuration) reads a configuration family (the names of
            O(nokia.isam.isam_facts#module:gather_network_resources) plus
            C(pppoe_client_interface), C(pppoe_client_ppp_profile) and C(pppoel2_statistics)).
          - C(operational) reads an operational subset (the names of
            O(nokia.isam.isam_facts#module:gather_subset)).
        type: str
        choices: [configuration, operational]
        default: configuration
      resource:
        description: The family or subset to read.
        type: str
        required: true
      section:
        description:
          - The instance list the O(reads[].ids) belong to, as the family names it in
            its targeted gathering (C(config) when the family's config is itself the list,
            for example C(interfaces) or C(slots) for C(equipment_onts)).
          - Required with O(reads[].ids); leave out to read the whole family.
        type: str
      ids:
        description:
          - The instances to read. A string per instance for a single identity field, a
            mapping of every identity field for a composite identity.
          - Without ids the whole family is read.
        type: list
        elements: raw
      sections:
        description:
          - Read only these sections of a configuration family, every instance of each, in the manner of
            C(gather_subset) of the network facts modules. A name adds a section, C(all) adds every one, a
            name with an initial C(!) removes it; only exclusions start from C(all). Only the CLI nodes of the
            selected sections are read and only those sections are returned.
          - Available for the families that name their sections. C(isam_equipment) offers C(shelves),
            C(slots), C(appliques), C(protection_groups), C(diagnostics_sfp), C(protection_elements),
            C(racks), C(external_link_assigns), C(external_link_hosts), C(envbox), C(isam) and C(fan_tray);
            C(equipment_onts) offers C(interfaces), C(slots), C(sw_ctrls), C(loops) and C(pm_collects).
          - Not combined with O(reads[].ids) or O(reads[].section).
        type: list
        elements: str
        version_added: "1.2.0"
      meta:
        description: Caller data returned unchanged with the read's result.
        type: dict
"""

EXAMPLES = """
- name: Read the ONT status, all PON interfaces and two ONTs
  nokia.isam.isam_read:
    reads:
      - kind: operational
        resource: ont_status
      - resource: pon_interfaces
      - resource: equipment_onts
        section: interfaces
        ids: [1/1/8/5/1, 1/1/8/5/2]
      - resource: isam_equipment
        sections: ["!diagnostics_sfp"]
  register: device

- name: Name every ONT the device confirmed absent
  ansible.builtin.debug:
    msg: "{{ device.reads[2].confirmed_absent_ids }}"
"""

RETURN = """
status:
  description: C(ok) when every read is C(ok), C(error) when every read failed, else C(partial).
  returned: always
  type: str
reads:
  description: One result per read, in request order; the request's fields are echoed.
  returned: always
  type: list
  elements: dict
  contains:
    status:
      description: C(ok), C(partial) (read with warnings) or C(error).
      type: str
    data:
      description: The family's facts (redacted); for a targeted read only the named instances.
      type: raw
    returned_ids:
      description: Named instances present in C(data).
      type: list
    confirmed_absent_ids:
      description: Named instances the device reported as not existing.
      type: list
    unverified_ids:
      description: Named instances neither found nor confirmed absent.
      type: list
    dependency_gaps:
      description: >-
        Unverified instances whose read named a missing object they depend on
        (C(lower-interface), C(interface-index)): a list of C(id) and
        C(dependency_gap). Present only when there is one.
      type: list
    absence_evidence:
      description: >-
        Dependency gaps resolved by independent owner evidence: a list of C(id) and
        C(owner), naming the absent object's C(kind), C(identity), C(resource),
        C(section) and exact selector C(id), and C(resolved_at). Only present for resolved
        gaps. An owner counts as absent only if nothing in the batch shows it, one of its
        children or a sibling below it present. Auxiliary proof reads do not add results
        or widen the requested configuration data; C(collected_at) stays the time of the
        read itself.
      type: list
    warnings:
      description: >-
        Warning categories: C(unsupported_resource), C(unmatched_configuration),
        C(empty_response), C(collection_warning).
      type: list
    parse:
      description: >-
        Parse outcome of a targeted read, when the family reports one: a string, or a
        mapping per section when the read covers several (see read_outcomes).
      type: raw
    error:
      description:
        - For C(status=error), C(invalid_request), C(unsupported_resource), C(read_failed)
          or C(not_attempted) - the read was not sent because the MSAN had already failed
          two reads in a row on the transport (it did not answer).
      type: str
    error_detail:
      description:
        - For C(error=invalid_request), what is wrong with the request. For a failed
          read, the short reason of the failure — the first line of the exception,
          stripped, at most 200 characters. For C(error=not_attempted), that the MSAN
          did not answer the previous reads.
      type: str
    collected_at:
      description: UTC time the read finished.
      type: str
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base import (
    get_resource_connection,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.read import read_all


def main():
    module = AnsibleModule(
        argument_spec=dict(
            reads=dict(type="list", elements="dict", required=True, options=dict(
                kind=dict(type="str", choices=["configuration", "operational"], default="configuration"),
                resource=dict(type="str", required=True),
                section=dict(type="str"),
                ids=dict(type="list", elements="raw"),
                sections=dict(type="list", elements="str"),
                meta=dict(type="dict"),
            )),
        ),
        supports_check_mode=True,
    )
    # One connection for every read; each read sees it through its own params.
    module._connection = get_resource_connection(module)
    results, status = read_all(module, module.params["reads"])
    module.exit_json(changed=False, status=status, reads=results)


if __name__ == "__main__":
    main()
