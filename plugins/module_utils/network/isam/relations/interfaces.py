# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Relations of the interfaces family. Format: relations/README.md."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

RELATIONS = {
    "targeted_writes": True,
    "sections": {
        "config": {
            "identity": "name",
            "object": "interface",
            # The device creates these entries itself: ont: with the ONT, uni: with the ONT slot,
            # vlan-port: when a VLAN joins a bridge port (live write ISAM-LAB-01 2026-11-25,
            # scratch ONT 1/1/6/7/10). A differing entry was customized. Live read 2026-11-25: 359
            # of 359 port VLANs have their vlan-port: entry, none exists without one.
            "created_with": [
                # admin-up follows the ONT's admin state (down at creation, up with it): "default_if"
                # keeps it out of the assumed defaults unless the creating step brings an admin-up
                # ONT. Live write ISAM-LAB-01 2026-12-03, scratch ONTs 1/1/5/10/30 and /31:
                # a full and a shortened command set ended in identical configuration.
                {"prefix": "ont:", "object": "ont", "default": {"admin_up": True, "link_updown_trap": True},
                 "default_if": {"admin_up": {"object": "ont", "field": "admin_state", "value": "up"}}},
                # The UNI has no creating command: it exists with the ONT slot ("created_by"
                # "parent_created"; the equipment_onts relations say the same for the ethernet
                # entry). Its interface is admin-up with the ONT (live write ISAM-LAB-01
                # 2026-12-03, scratch ONTs 1/1/5/10/30 and /31: the uni: interface was admin-up
                # without 'admin-up' being sent once the ONT was admin-up; the full and the
                # shortened command set ended in the same configuration, 57 of 57 lines).
                {"prefix": "uni:", "object": "uni", "default": {"admin_up": True},
                 "default_if": {"admin_up": {"object": "ont", "field": "admin_state", "value": "up"}},
                 "created_by": {"parent_created": True}},
                {
                    "prefix": "vlan-port:", "object": "vlan_port",
                    "default": {"admin_up": True, "link_updown_trap": False, "severity": "no-value"},
                    # The interface exists with each VLAN the call joins to the bridge port; the
                    # join is written in bridges.port's vlan_id entries ("created_by" "join").
                    "created_by": {"join": {"section": "bridges.port", "port": "port",
                                            "vlan": {"from": "vlan_id", "else": "id"}}},
                },
            ],
        },
    },
}
