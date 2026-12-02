# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Relations of the equipment_onts family. Format: relations/README.md."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

RELATIONS = {
    "targeted_writes": True,
    "sections": {
        # 'configure equipment ont ( no interface (ont-idx) ) | ( interface (ont-idx) ... )' creates
        # the ONT, '( no slot ... ) | ( slot ... )' its slot. The UNIs of a slot have no creating
        # command: they exist with the slot.
        "interfaces": {
            "identity": "ont_idx", "object": "ont", "creates": True,
            # The device takes each ONT serial number once per PON: live write
            # ISAM-LAB-01 2026-12-02. A second ONT of a PON whose ONT already has the
            # serial, created with "... sernum <serial>", was answered "Error : GPON MGT
            # error 225 : Inconsistent ONT parameter configuration : Serial number
            # already exists"; the same serial under an ONT of another PON was accepted
            # (the ONT moved between PONs in the same session kept its serial).
            "unique": [
                {"field": "sernum", "scope": "pon",
                 "evidence": "live write ISAM-LAB-01 2026-12-02: creating an ONT with a sernum another "
                             "ONT of the same PON already has -> 'Error : GPON MGT error 225 : Inconsistent "
                             "ONT parameter configuration : Serial number already exists'; the same serial "
                             "under an ONT of another PON was accepted"},
            ],
        },
        "slots": {
            "identity": "ont_slot_idx", "object": "ont_slot", "creates": True,
            "requires": [
                {"section": "qos_interfaces.config", "kind": "ont",
                 "evidence": "live write ISAM-LAB-01 2026-11-25: ds-queue-sharing of the ONT can neither be "
                             "enabled nor disabled once an ONT card is provisioned (QOS MGT errors 58, 59)"},
            ],
        },
        "sw_ctrls": {"identity": "sw_ctrl_id", "scope": "device_global"},
        # Both exist with every ONT: 'info configure equipment ont loop|pm-collect <ont> flat
        # detail' prints the entry with its defaults ("no loop-detect no loop-portautoshut",
        # "no xg-pm-collect") for an ONT never configured there (ISAM-LAB-01, ONT 1/1/5/1/3,
        # 2026-11-26), while flat prints nothing. Defaults depend on the ONT, so not recorded.
        "loops": {"identity": "ont_idx", "object": "ont",
                  "created_with": [{"prefix": None, "object": "ont", "default": None}]},
        "pm_collects": {"identity": "ont_idx", "object": "ont",
                        "created_with": [{"prefix": None, "object": "ont", "default": None}]},
    },
}
