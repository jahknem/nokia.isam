#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright 2022 Red Hat
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""
The module file for isam_ethernet_line
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = """
module: isam_ethernet_line
short_description: 'Manages ethernet line attributes of Nokia ISAM.'
description: |
  configure
    ethernet
      line
        (if-index)
        port-type
        [no] admin-up
        tca-line-threshold
          [no] enable
          [no] los
          [no] fcs
          [no] rx-octets
          [no] tx-octets
          [no] los-day
          [no] fcs-day
          [no] rx-octets-day
          [no] tx-octets-day
        mau
          (index)
          type
          power
          [no] speed-auto-sense
          [no] autonegotiate
          [no] cap100base-tfd
          [no] cap1000base-xfd
          [no] cap1000base-tfd
version_added: 1.0.0
author: Jan Kühnemund (@jahknem)
notes:
  - 'Tested against isam-release: R6.2.04m'
options:
  config:
    description: |
      This command allows the operator to configure the ethernet line.
      > configure ethernet line (if-index) [ port-type <ETHITF::PortType> ] [ [ no ] admin-up ]
    type: list
    elements: dict
    suboptions:
      if_index:
        type: str
        description: interface index of the port
        required: true
      port_type:
        type: str
        description:
        - optional parameter with default value "uni"
        - the whole network service model based on this interface.
        choices:
        - "uni"
        - "nni"
        - "hc-uni"
        - "uplink"
      admin_up:
        type: bool
        description:
        - optional parameter
        - admin status is up (read-only for voicefxs interface).
      tca_line_threshold:
        type: dict
        description: |
          This command allows the operator to configure the Threshold Crossing Alert (TCA) thresholds. The configuration is specific per ethernet line.
          > configure ethernet line (if-index) tca-line-threshold [ [ no ] enable ] [ no los | los <ETHITF::TcaThresholdLOS> ] [ no fcs | fcs <ETHITF::TcaThresholdFCS> ] [ no rx-octets | rx-octets <ETHITF::TcaThresholdMB> ] [ no tx-octets | tx-octets <ETHITF::TcaThresholdMB> ] [ no los-day | los-day <ETHITF::TcaThresholdLOS> ] [ no fcs-day | fcs-day <ETHITF::TcaThresholdFCS> ] [ no rx-octets-day | rx-octets-day <ETHITF::TcaThresholdMB> ] [ no tx-octets-day | tx-octets-day <ETHITF::TcaThresholdMB> ]
        suboptions:
          enable:
            type: bool
            description: |
              optional parameter
              enable the reporting of TCA's for this ethernet line
          los:
            type: int
            description: |
              optional parameter with default value: 0
              loss of signal error in 15 minute
          fcs:
            type: int
            description: |
              optional parameter with default value: 0
              frame check sequence error in 15 minute
              Format
              - the tca threshold value (frames), 0 - disable
          rx_octets:
            type: int
            description: |
              optional parameter with default value: 0
              receive octets in 15 minute (specify in MB)
              Format:
              - the tca threshold value (specify octets in MB), 0 - disable
          tx_octets:
            type: int
            description: |
              optional parameter with default value: 0
              transmit octets in 15 minute (specify in MB)
              Format:
              - the tca threshold value (specify octets in MB), 0 - disable
          los_day:
            type: int
            description: |
              optional parameter with default value: 0
              loss of signal error in 24 hour
              Format:
              - the tca threshold value (times), 0 - disable
          fcs_day:
            type: int
            description: |
              optional parameter with default value: 0
              frame check sequence error in 24 hour
              Format:
              - the tca threshold value (frames), 0 - disable
          rx_octets_day:
            type: int
            description: |
              optional parameter with default value: 0
              receive octets in 24 hour (specify in MB)
              Format:
              - the tca threshold value (specify octets in MB), 0 - disable
          tx_octets_day:
            type: int
            description: |
              optional parameter with default value: 0
              transmit octets in 24 hour (specify in MB)
              Format:
              - the tca threshold value (specify octets in MB), 0 - disable
      mau:
        type: list
        elements: dict
        description: |
          This command allows the operator to configure the MAU (Media Access Unit) parameters. The configuration is specific per ethernet line.
          > configure ethernet line (if-index) mau (index) [ type <Ether::MAUType> ] [ power <ETHITF::Power> ] [ [ no ] speed-auto-sense ] [ [ no ] autonegotiate ] [ [ no ] cap100base-tfd ] [ [ no ] cap1000base-xfd ] [ [ no ] cap1000base-tfd ]
        suboptions:
          index:
            type: int
            description: index of the MAU
          mau_type:
            description: |
              optional parameter
              the mau type
              - 10baset : UTP 10M
              - 100basetxhd : UTP 100M half duplex
              - 100basetxfd : UTP 100M full duplex
              - 100basefxhd : X fiber over PMT half
              - 100basefxhd : X fiber over PMT half duplex
              - 100basefxfd : X fiber over PMT full duplex
              - 1000basexhd : PCS/PMA,unknown PMD, half duplex
              - 1000basexfd : PCS/PMA,unknown PMD, full duplex
              - 1000baselxhd : fiber over long-wavelength laser half
              duplex
              - 1000baselxfd : fiber over long-wavelength laser full duplex
              - 1000basesxhd : fiber over short-wavelength laser half
              duplex
              - 1000basesxfd : fiber over short-wavelength laser full
              duplex
              - 1000basethd : UTP 1G half duplex
              - 1000basetfd : UTP 1G full duplex
              - 10gbasex : fiber 10G ethernet, PCS 8B/10B
              - 10gbaser : fiber 10G ethernet, PCS 64B/66B
              - 10gbaseer : fiber 10G ethernet extended reach, 30km
              - 10gbaselr : fiber 10G ethernet long reach, 10km
              - 10gbasesr : fiber 10G ethernet short reach, 300m
              - 100basebx10d : one single-mode fiber OLT long
              wavelength, 10km, 100 base
              - 100basebx10u : one single-mode fiber ONU, long
              wavelength, 10km, 100 base
              - 100baselx10 : two single-mode fibers over long
              wavelength, 10km, 100 base
              - 1000basebx10d : one single-mode fiber OLT over long
              wavelength, 10km, 1000 base
              - 1000basebx10u : one single-mode fiber ONU over long
              wavelength, 10km, 1000 base
              - 1000baselx10 : two single-mode fibers over long
              wavelength, 10km, 1000 base
              - 2500basex : single-mode fibers, 2.5G base
              - 10gbasetfd : UTP 10G full duplex
            type: str
            choices:
              - 10baset
              - 100basetxhd
              - 100basetxfd
              - 100basefxhd
              - 100basefxhd
              - 100basefxfd
              - 1000basexhd
              - 1000basexfd
              - 1000baselxhd
              - 1000baselxfd
              - 1000basesxhd
              - 1000basesxfd
              - 1000basethd
              - 1000basetfd
              - 10gbasex
              - 10gbaser
              - 10gbaseer
              - 10gbaselr
              - 10gbasesr
              - 100basebx10d
              - 100basebx10u
              - 100baselx10
              - 1000basebx10d
              - 1000basebx10u
              - 1000baselx10
              - 2500basex
              - 10gbasetfd
          power:
            description: |
              optional parameter
              the power mode of the MAU
              - up : power on
              - down : power off
            type: str
            choices:
              - up
              - down
          speed_auto_sense:
            type: bool
            description: |
              optional parameter
              enable autosensing  fiber speed on this port
          autonegotiate:
            type: bool
            description: |
              optional parameter
              enable auto-negotiation on this port
          cap100base_tfd:
            type: bool
            description: |
              optional parameter
              advertise 100M electrical
          cap1000base_xfd:
            type: bool
            description: |
              optional parameter
              advertise 1G optical
          cap1000base_tfd:
            type: bool
            description: |
              optional parameter
              advertise 1G electrical
  running_config:
    description:
      - 'Native C(info configure ethernet line flat) output to parse with I(state=parsed).'
      - 'With I(state) C(merged), C(replaced), C(overridden) or C(deleted), the current configuration to render against instead of reading the device (offline preview): this CLI text, or the canonical resource JSON as returned by C(gathered) (validated against the I(config) options).'
      - 'Offline, no command is sent and nothing is read from the device; the result holds the C(commands) that would be sent and C(before) (the supplied configuration), with C(changed) false.'
    type: str
  state:
    description:
    - The state of the configuration after module completion.
    - B(WARNING) - C(overridden) resets every line not listed in I(config), and C(deleted) resets every line
      named by its identity alone (every line without I(config)). The reset includes C(no admin-up), which
      takes those lines administratively down and drops their service. List every line that must stay up
      (with C(admin_up=true)), or name single attributes with C(deleted).
    - With C(gathered) and I(config), only the instances named in I(config) are read from the device, selected by C(if_index) (targeted gathering). Other fields are ignored and absent instances are not returned; an instance with only default values is read with C(flat detail) and returned with its identity only, and C(read_outcomes) reports each named instance present or confirmed absent where the device allows it. Without I(config) the whole resource is read.
    type: str
    choices:
    - merged
    - replaced
    - overridden
    - deleted
    - gathered
    - rendered
    - parsed
    default: merged
"""

EXAMPLES = """
- name: Configure an ethernet line
  nokia.isam.isam_ethernet_line:
    config:
      - if_index: 1/1/4/1
        port_type: uni
        admin_up: true
    state: merged

- name: Gather ethernet line facts
  nokia.isam.isam_ethernet_line:
    state: gathered

- name: Read only the named instances (targeted gathering)
  nokia.isam.isam_ethernet_line:
    config:
      - if_index: 1/1/4/1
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
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.ethernet_line.ethernet_line import (
    Ethernet_lineArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.config.ethernet_line.ethernet_line import (
    Ethernet_line,
)


def main():
    """
    Main entry point for module execution

    :returns: the result from module invocation
    """
    module = AnsibleModule(
        argument_spec=Ethernet_lineArgs.argument_spec,
        required_if=[
            ["state", "merged", ["config"]],
            ["state", "replaced", ["config"]],
            ["state", "overridden", ["config"]],
            ["state", "rendered", ["config"]],
            ["state", "parsed", ["running_config"]],
        ],
        supports_check_mode=True,
    )

    result = Ethernet_line(module).execute_module()
    module.exit_json(**result)


if __name__ == "__main__":
    main()
