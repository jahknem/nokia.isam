# -*- coding: utf-8 -*-

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import shlex

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.common import (
    iter_cli_fields,
)
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common import utils
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts_base import (
    get_targeted_config,
    targeted_explicit,
    unwrap_response,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.node_reads import (  # noqa: F401  (EQUIPMENT_NODES: public)
    EQUIPMENT_NODES,
    SECTION_NODES,  # noqa: F401
    read_nodes,
    resolve_sections,
    whole_command,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.argspec.isam_equipment.isam_equipment import (
    Isam_equipmentArgs,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.rm_templates.isam_equipment import (
    EQUIPMENT_SECTIONS,
    EQUIPMENT_VALUE_FIELDS,
    Isam_equipmentTemplate,
)


# The whole resource, read node by node (facts/node_reads.py): 'info configure equipment
# flat' also renders the configuration of every ONT, which is the equipment_onts family and
# not parsed here; the device generates it slowly: on ISAM-HOST-01 (FX-8, GPON) that one
# command took 72.5 s for 516 KB, its equipment nodes 8.7 s. Measured 2026-11-29
# (read-only) on four device types (lab FX-8, ISAM-HOST-01, ISAM-HOST-01 7330 FTTN, ISAM-HOST-01
# FX-4): the node reads hold exactly the whole read's lines of these nodes, and the parsed
# facts are identical.
WHOLE_READ = whole_command("isam_equipment")


def read_equipment_nodes(connection, sections=None):
    """The resource (or only ``sections`` of it) from its nodes; the whole read if any node
    read fails."""
    return read_nodes(connection, "isam_equipment", sections)


class Isam_equipmentFacts(object):
    """The isam equipment facts class."""

    # Every attribute of the shelf/slot/applique commands is tokenized, so a value is
    # never mistaken for a flag (e.g. a capability profile named "unlock"). The
    # NetworkTemplate selects the modelled fields; 'no <attr>' (the default) produces
    # no value. board-40gkr4 takes a value (help: no board-40gkr4 | board-40gkr4 <x>).
    _BOOL_FIELDS = {"slot": ("unlock", "power-down"), "shelf": ("lock", "extended-lt-slots")}
    _VALUE_FIELDS = {
        "shelf": ("planned-type", "class", "mode", "description"),
        "slot": (
            "planned-type", "alarm-profile", "capab-profile", "board-40gkr4", "operational-mode", "dual-host-ip",
            "dual-host-loc",
        ),
        "applique": ("planned-type", "applique-profile"),
        "protection-group": ("admin-status", "eps-quenchfactor"),
    }

    def __init__(self, module, subspec="config", options="options"):
        self._module = module
        self.argument_spec = Isam_equipmentArgs.argument_spec

    _INSTANCE_FORMATS = {
        "shelves": "info configure equipment shelf %s flat",
        "slots": "info configure equipment slot %s flat detail",
        "appliques": "info configure equipment applique %s flat",
        "protection_groups": "info configure equipment protection-group %s flat",
        "diagnostics_sfp": "info configure equipment diagnostics sfp %s flat",
        "protection_elements": "info configure equipment protection-element %s flat",
        "racks": "info configure equipment rack %s flat",
        "external_link_assigns": "info configure equipment external-link-assign %s flat",
        "external_link_hosts": "info configure equipment external-link-host %s flat",
    }

    def _sections(self):
        """The sections asked for with the ``sections`` option, or None for the whole resource."""
        params = getattr(self._module, "params", None) or {}
        sections = params.get("sections")
        if not sections:
            return None
        sections = resolve_sections("isam_equipment", sections)
        if any(targeted_explicit(self._module, section) for section in self._INSTANCE_FORMATS):
            raise ValueError("'sections' reads whole sections; it cannot be combined with config naming instances")
        return sections

    def get_config(self, connection):
        """The whole resource, only the ``sections`` asked for, or only the instances named in
        config (targeted gathering)."""
        sections = self._sections()
        if sections is not None:
            return read_equipment_nodes(connection, sections)
        return get_targeted_config(self._module, connection, "isam_equipment", read_equipment_nodes,
                                   self._INSTANCE_FORMATS)

    def populate_facts(self, connection, ansible_facts, data=None):
        facts = {}

        if not data:
            data = self.get_config(connection)
        data = unwrap_response(data)

        data = self._flatten_config(data)
        parser = Isam_equipmentTemplate(lines=data, module=self._module)
        parsed = parser.parse()

        objs = {
            "shelves": list(parsed.get("shelves", {}).values()),
            "slots": list(parsed.get("slots", {}).values()),
            "appliques": list(parsed.get("appliques", {}).values()),
            "protection_groups": list(parsed.get("protection_groups", {}).values()),
            "diagnostics_sfp": list(parsed.get("diagnostics_sfp", {}).values()),
            "protection_elements": list(parsed.get("protection_elements", {}).values()),
            "racks": list(parsed.get("racks", {}).values()),
            "external_link_assigns": list(parsed.get("external_link_assigns", {}).values()),
            "external_link_hosts": list(parsed.get("external_link_hosts", {}).values()),
            "envbox": parsed.get("envbox", {}),
            "isam": parsed.get("isam", {}),
            "fan_tray": parsed.get("fan_tray", {}),
        }

        # Attributes at their device default are not reported, also when printed as a value.
        for section, field, _cli, default in EQUIPMENT_VALUE_FIELDS:
            for entry in objs[EQUIPMENT_SECTIONS[section]]:
                if entry.get(field) == default:
                    entry.pop(field)

        for group in objs["protection_groups"]:
            group["id"] = int(group["id"])
            if "eps_quenchfactor" in group:
                group["eps_quenchfactor"] = int(group["eps_quenchfactor"])
        for sfp in objs["diagnostics_sfp"]:
            if "rssi_prof_id" in sfp:
                sfp["rssi_prof_id"] = int(sfp["rssi_prof_id"])

        sections = self._sections()
        if sections is not None:
            # A node read failing falls back to the whole read: keep what was asked for.
            objs = dict((name, value) for name, value in objs.items() if name in sections)

        ansible_facts["ansible_network_resources"].pop("isam_equipment", None)
        params = utils.remove_empties(
            parser.validate_config(self.argument_spec, {"config": objs}, redact=True)
        )
        facts["isam_equipment"] = params.get("config", {})
        ansible_facts["ansible_network_resources"].update(facts)

        return ansible_facts

    def _flatten_config(self, config):
        flat_config = []
        if not config:
            return flat_config

        current = None
        in_equipment = False
        resources = ("shelf ", "slot ", "applique ", "protection-group ")
        fields = ("planned-type ", "unlock", "no unlock", "admin-status ", "eps-quenchfactor ", "no ")
        fields += tuple(
            name + " " for names in self._VALUE_FIELDS.values() for name in names
        ) + tuple(name for names in self._BOOL_FIELDS.values() for name in names)

        for raw_line in config.splitlines():
            line = raw_line.split("#", 1)[0].rstrip()
            stripped = line.strip()
            if not stripped or stripped.startswith("echo") or stripped.startswith("#"):
                continue

            if line.startswith((
                "configure equipment shelf ",
                "configure equipment slot ",
                "configure equipment applique ",
                "configure equipment protection-group ",
            )):
                flat_config.extend(self._split_packed_line(line))
                # A scoped hierarchical dump may start with its complete path.
                if len(line.split()) == 4:
                    in_equipment = True
                    current = line
                continue

            if line.startswith((
                "configure equipment diagnostics sfp ",
                "configure equipment protection-element ",
                "configure equipment rack ",
                "configure equipment external-link-assign ",
                "configure equipment external-link-host ",
                "configure equipment envbox",
                "configure equipment isam",
                "configure equipment fan-tray",
            )):
                flat_config.extend(self._split_subregion_line(line))
                continue

            if stripped in ("equipment", "configure equipment"):
                in_equipment = True
                current = None
                continue
            if stripped == "exit":
                current = None
                continue
            if stripped.startswith("configure "):
                in_equipment = False
                current = None
                continue
            if not in_equipment:
                continue

            if line == stripped and stripped.startswith(resources):
                current = "configure equipment " + stripped
                continue
            if current and stripped.startswith(fields):
                flat_config.extend(self._split_packed_line(current + " " + stripped))

        return flat_config

    def _split_packed_line(self, line):
        """Expand compact equipment properties into existing template commands."""
        tokens = line.split()
        if '"' in line:
            try:
                tokens = shlex.split(line)
            except ValueError:
                pass
        if len(tokens) < 5:
            return []
        resource = tokens[2]
        prefix = " ".join(tokens[:4])
        commands = []
        for negate, key, value in iter_cli_fields(
            tokens[4:],
            bool_fields=self._BOOL_FIELDS.get(resource, ()),
            value_fields=self._VALUE_FIELDS.get(resource, ()),
        ):
            suffix = ("no " if negate else "") + key
            if value is not None:
                suffix += " " + value
            commands.append(prefix + " " + suffix)
        return commands

    @staticmethod
    def _split_subregion_line(line):
        """Expand the newer equipment sub-regions into one command per attribute."""
        tokens = line.split()
        resource = tokens[2]
        if resource == "diagnostics":  # configure equipment diagnostics sfp <id>
            depth = 5
        elif resource in ("envbox", "isam", "fan-tray"):  # no identity
            depth = 3
        else:  # protection-element / rack / external-link-assign / external-link-host <id>
            depth = 4
        prefix = " ".join(tokens[:depth])
        value_fields = ("rssi-prof-id", "rssi-state", "redcy-ctrl-status", "description", "remote", "direction", "fanmode")
        commands = []
        for negate, key, value in iter_cli_fields(tokens[depth:], bool_fields=("enable-supervise",), value_fields=value_fields):
            suffix = ("no " if negate else "") + key
            if value is not None:
                suffix += " " + value
            commands.append(prefix + " " + suffix)
        return commands
