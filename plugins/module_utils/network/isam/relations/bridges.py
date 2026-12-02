# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Relations of the bridges family. Format: relations/README.md."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

RELATIONS = {
    "targeted_writes": True,
    "settings": ("ageing_time",),
    "sections": {
        # 'configure bridge ( no port (port) ) | ( port (port) ... )' creates the bridge port.
        "port": {
            "identity": "port", "object": "bridge_port", "creates": True,
            "requires": [
                # A port joins only an existing VLAN, and the VLAN it joins is the forwarding
                # VLAN when the vlan_id entry names one (P5, live ISAM-LAB-01 2026-12-02: a
                # port whose vlan_id entry names l2fwder_vlan 710 was refused with that
                # forwarding VLAN absent and accepted once it existed; the plain VLAN id 10
                # itself need not exist). An instance requirement: the concrete VLAN comes from
                # each entry's vlan_id - "need" says how.
                {"section": "vlans.config",
                 "need": {"from": "vlan_id", "value": "l2fwder_vlan", "else": "id"},
                 "evidence": "live writes ISAM-LAB-01 2026-11-25 and 2026-12-02: vlan-id of a VLAN the "
                             "vlans family lacks is refused with VLAN MGT error 81 (L2-forwarder not "
                             "created yet); with l2fwder_vlan set the forwarding VLAN must exist, the "
                             "plain id need not; live read: all 359 port VLANs resolve to a VLAN of the "
                             "vlans family"},
                # The upstream-queue bandwidth profile of the UNI must be set before a VLAN is
                # attached to its bridge port (P6, live ISAM-LAB-01: refused with VLAN MGT
                # error 277 until 'us-queue 10 bandwidth-profile ...' was set on the UNI's qos
                # interfaces entry). An instance requirement: the qos entry of the port's own
                # UNI ("need.from"); "have" is what satisfies it - the entry must carry an
                # upstream_queue with a bandwidth_profile, a plain entry without one is not
                # enough. "gate" says where the rule bites: only on a UNI whose ONT the device
                # has (the rule was verified on provisioned UNIs; on an unprovisioned one the
                # attach is refused by an earlier rule, and a fresh provisioning sequence
                # brings the qos entry with it). The rest of the evidence is ordering, not
                # existence.
                {"section": "qos_interfaces.config", "kind": "uni",
                 "need": {"from": "port", "have": {"upstream_queue": "bandwidth_profile"}, "gate": "ont"},
                 "evidence": "live writes ISAM-LAB-01 2026-11-19 and 2026-12-02: attaching a VLAN to a "
                             "UNI whose qos interfaces entry has no upstream_queue bandwidth profile is "
                             "refused with VLAN MGT error 277; accepted once 'us-queue 10 "
                             "bandwidth-profile ...' was set; removing the profile while the VLAN uses "
                             "the queue is refused with QOS MGT error 135; gem-sharing of the UNI cannot "
                             "change once VLAN ports are attached (error 125, ordering only)"},
            ],
        },
    },
}
