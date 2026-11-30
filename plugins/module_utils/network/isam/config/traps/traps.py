# -*- coding: utf-8 -*-

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from copy import deepcopy

from ansible.module_utils.six import iteritems
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.utils.utils import dict_merge
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module import (
    ResourceModule,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts import (
    Facts,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.common import (
    canonical_key,
    covers_entry,
    warn_outdated_full_entry,
    requested_sections,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.rm_templates.traps import (
    Isam_trapsTemplate,
    TRAP_TYPE_NAMES,
    SHAPING_FIELDS,
)


class Isam_traps(ResourceModule):
    # (section, identity field, removal form; None: definitions are reset field by field)
    SECTIONS = (
        ("definitions", "name", None),
        ("managers", "address", "configure trap no manager %s"),
        ("v6managers", "ipv6address", "configure trap no v6manager %s"),
    )

    COMPACT_COMMAND_SCOPES = (
        r"^(?P<scope>configure trap manager \S+) (?P<suffix>.+)$",
        r"^(?P<scope>configure trap v6manager \S+) (?P<suffix>.+)$",
    )

    def __init__(self, module):
        super(Isam_traps, self).__init__(
            empty_fact_val={},
            facts_module=Facts(module),
            module=module,
            resource="isam_traps",
            tmplt=Isam_trapsTemplate(),
        )

    def execute_module(self):
        if self.state == "rendered":
            self._render_commands()
        elif self.state not in ["parsed", "gathered"]:
            self._generate_commands()
            self.run_commands()
        return self.result

    def _render_commands(self):
        for entry in (self.want or {}).get("definitions", []):
            self._render_definition(entry)
        for entry in (self.want or {}).get("managers", []):
            self._render_manager(entry)
        for entry in (self.want or {}).get("v6managers", []):
            self._render_v6manager(entry)

    def _render_definition(self, entry):
        name = entry.get("name")
        if not name:
            return
        if "priority" in entry and entry["priority"]:
            self.commands.append(
                "configure trap definition %s priority %s" % (name, entry["priority"])
            )
        else:
            self.commands.append("configure trap definition %s" % name)

    def _render_manager(self, entry):
        address = entry.get("address")
        if not address:
            return
        parts = ["configure trap manager %s" % address]
        if "priority" in entry and entry["priority"]:
            parts.append("priority %s" % entry["priority"])
        for cli_name in TRAP_TYPE_NAMES:
            field = canonical_key(cli_name)
            val = entry.get(field)
            if val is True:
                parts.append(cli_name)
            elif val is False:
                parts.append("no %s" % cli_name)
        for field, cli_name in SHAPING_FIELDS:
            val = entry.get(field)
            if val is not None and val != "":
                parts.append("%s %s" % (cli_name, val))
        self.commands.append(" ".join(parts))

    def _render_v6manager(self, entry):
        address = entry.get("ipv6address")
        if not address:
            return
        parts = ["configure trap v6manager %s" % address]
        if "priority" in entry and entry["priority"]:
            parts.append("priority %s" % entry["priority"])
        for cli_name in TRAP_TYPE_NAMES:
            field = canonical_key(cli_name)
            val = entry.get(field)
            if val is True:
                parts.append(cli_name)
            elif val is False:
                parts.append("no %s" % cli_name)
        for field, cli_name in SHAPING_FIELDS:
            val = entry.get(field)
            if val is not None and val != "":
                parts.append("%s %s" % (cli_name, val))
        self.commands.append(" ".join(parts))

    def _generate_commands(self):
        want = deepcopy(self.want) or {}
        have = deepcopy(self.have) or {}

        # deleted with config acts on the named sections only
        requested = requested_sections(self._module) if self.state == "deleted" else set()
        for section, key_field, no_prefix in self.SECTIONS:
            if requested and section not in requested:
                continue
            self._compare_section(want.get(section, []), have.get(section, []), section, key_field,
                                  no_prefix=no_prefix)

    def _compare_section(self, want_list, have_list, section, key_field, no_prefix=None):
        w_map = {e[key_field]: e for e in want_list if e.get(key_field)}
        h_map = {e[key_field]: e for e in have_list if e.get(key_field)}

        if self.state == "merged":
            w_map = dict_merge(h_map, w_map)

        if self.state == "deleted":
            if w_map:
                named = {}
                for key, want_entry in iteritems(w_map):
                    have_entry = h_map.get(key)
                    if have_entry and no_prefix and not covers_entry(want_entry, have_entry, [key_field]):
                        named[key] = (want_entry, have_entry)
                        warn_outdated_full_entry(self._module, "trap %s %s" % (section[:-1], key), want_entry,
                                                 have_entry, [key_field])
                # A manager named with some of its fields keeps the others: only the named
                # fields are reset (docs/development-style.md); its identity alone, or every
                # field it has, still removes it.
                for key, (want_entry, have_entry) in iteritems(named):
                    self._compare_entry(self._without_named(want_entry, have_entry, key_field), have_entry,
                                        section, key_field)
                h_map = {k: v for k, v in iteritems(h_map) if k in w_map and k not in named}
                w_map = {}
            else:
                h_map = dict(h_map)
                w_map = {}

        if self.state in ["overridden", "deleted"]:
            for key, have_entry in iteritems(h_map):
                if key not in w_map:
                    if no_prefix:
                        self.commands.append(no_prefix % key)
                    else:
                        self._remove_entry_fields(have_entry, section, key_field)

        if self.state == "replaced":
            # Reset trap-type bools in have entries that are omitted from
            # the matching want entry; priority and shaping fields are
            # already handled by _compare_entry below.
            for key, want_entry in iteritems(w_map):
                have_entry = h_map.get(key, {})
                if have_entry:
                    self._reset_omitted_trap_types(
                        want_entry, have_entry, section, key_field
                    )

        for key, want_entry in iteritems(w_map):
            have_entry = h_map.pop(key, {})
            self._compare_entry(want_entry, have_entry, section, key_field)

    @staticmethod
    def _without_named(want, have, key_field):
        """What a manager keeps when the named fields of ``want`` are reset: its other fields;
        a named trap type is switched off (its default), priority and shaping fields are
        left out, so the comparison sends their 'no' form."""
        trap_types = set(canonical_key(cli_name) for cli_name in TRAP_TYPE_NAMES)
        target = {}
        for field, value in iteritems(have):
            if field == key_field or want.get(field) is None:
                target[field] = value
            elif field in trap_types:
                target[field] = False
        return target

    def _reset_omitted_trap_types(self, want, have, section, key_field):
        """Set omitted trap-type bools in want to False so that
        _compare_manager_fields emits the appropriate 'no' commands.

        For 'replaced' state, trap-type bools that are True in have but
        absent from want should be reset to their default (disabled).
        Shaping fields and priority are already handled by
        _compare_manager_fields / _compare_definition_fields when the
        corresponding want value is None/absent.
        """
        if section not in ("managers", "v6managers"):
            return
        for cli_name in TRAP_TYPE_NAMES:
            field = canonical_key(cli_name)
            if field not in want and have.get(field) is True:
                want[field] = False

    def _remove_entry_fields(self, entry, section, key_field):
        if section == "definitions":
            name = entry.get(key_field)
            if entry.get("priority"):
                self.commands.append(
                    "configure trap definition %s no priority" % name
                )

    def _compare_entry(self, want, have, section, key_field):
        key = want.get(key_field)
        if not key:
            return

        if section == "definitions":
            self._compare_definition_fields(name=key, want=want, have=have)
        elif section == "managers":
            self._compare_manager_fields(address=key, want=want, have=have, prefix="manager", key_field="address")
        elif section == "v6managers":
            self._compare_manager_fields(address=key, want=want, have=have, prefix="v6manager", key_field="ipv6address")

    def _compare_definition_fields(self, name, want, have):
        w_prio = want.get("priority")
        h_prio = have.get("priority")
        if w_prio != h_prio:
            if w_prio:
                self.commands.append(
                    "configure trap definition %s priority %s" % (name, w_prio)
                )
            elif h_prio:
                self.commands.append(
                    "configure trap definition %s no priority" % name
                )

    def _compare_manager_fields(self, address, want, have, prefix, key_field):
        w_prio = want.get("priority")
        h_prio = have.get("priority")
        if w_prio != h_prio:
            if w_prio:
                self.commands.append(
                    "configure trap %s %s priority %s" % (prefix, address, w_prio)
                )
            elif h_prio:
                self.commands.append(
                    "configure trap %s %s no priority" % (prefix, address)
                )

        for cli_name in TRAP_TYPE_NAMES:
            field = canonical_key(cli_name)
            w_val = want.get(field)
            h_val = have.get(field)
            if w_val is True and h_val is not True:
                self.commands.append(
                    "configure trap %s %s %s" % (prefix, address, cli_name)
                )
            elif w_val is False and h_val is True:
                self.commands.append(
                    "configure trap %s %s no %s" % (prefix, address, cli_name)
                )

        for field, cli_name in SHAPING_FIELDS:
            w_val = want.get(field)
            h_val = have.get(field)
            if w_val is not None and w_val != "" and w_val != h_val:
                self.commands.append(
                    "configure trap %s %s %s %s" % (prefix, address, cli_name, w_val)
                )
            elif (w_val is None or w_val == "") and h_val is not None and h_val != "":
                self.commands.append(
                    "configure trap %s %s no %s" % (prefix, address, cli_name)
                )
