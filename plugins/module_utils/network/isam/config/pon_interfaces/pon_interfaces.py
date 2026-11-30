# -*- coding: utf-8 -*-

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from ansible.module_utils.six import iteritems
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.utils.utils import dict_merge
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.resource_module import IsamResourceModule
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts import Facts
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.rm_templates.pon_interfaces import (
    NAME_DEPENDENT_DEFAULTS,
    PON_DEFAULTS,
    Pon_interfacesTemplate,
    pon_default,
)


# A value equal to its device default is the same as unset. Otherwise the targeted
# 'flat detail' comparison read (which prints every default) makes replaced/overridden
# "reset" defaults that a config taken from a plain read leaves out -- including a
# restricted-field change that bounces the PON through admin-state down/up.
# admin_state, label and the nested PM settings are deliberately not covered.
DEFAULTED_FIELDS = tuple(PON_DEFAULTS) + tuple(NAME_DEPENDENT_DEFAULTS)


def _without_defaults(entry, keep=()):
    """entry without values equal to their device default (fields in keep excepted)."""
    out = dict(entry)
    for field in DEFAULTED_FIELDS:
        value = out.get(field)
        if value is not None and field not in keep and str(value) == str(pon_default(field, out.get("name"))):
            out.pop(field)
    # tc-layer: 'no pm-collect' (detail) parses to pm-enable without TCA, the default
    tc_layer = out.get("tc_layer")
    if isinstance(tc_layer, dict) and "tc_layer" not in keep and tc_layer.get("pm_collect") in (None, "pm-enable") \
            and not tc_layer.get("tca_enable"):
        rest = dict((k, v) for k, v in tc_layer.items() if k not in ("pm_collect", "tca_enable"))
        if rest:
            out["tc_layer"] = rest
        else:
            out.pop("tc_layer")
    return out


def _has_values(value):
    """Whether value holds anything but None (recursively; Ansible's unset options)."""
    if isinstance(value, dict):
        return any(_has_values(item) for item in value.values())
    if isinstance(value, list):
        return bool(value)
    return value is not None


def _without_named(have, named):
    """have without the fields named (not None) in named; a named nested section loses
    only its named fields, and is dropped when nothing is left or it was given empty."""
    out = dict(have)
    for key, value in named.items():
        if key == "name" or key not in out or value is None:
            continue
        if isinstance(value, dict) and isinstance(out[key], dict) and _has_values(value):
            rest = _without_named(out[key], value)
            if rest:
                out[key] = rest
            else:
                out.pop(key)
        else:
            out.pop(key)
    return out


class Pon_interfaces(IsamResourceModule):
    """The isam_pon_interfaces config class."""

    COMPACT_COMMAND_SCOPES = (
        r"^(?P<scope>configure pon interface \S+) (?P<suffix>(?!tc-layer(?:\s|$)|tc-layer-threshold(?:\s|$)|mcast-tc-layer(?:\s|$)|phy-layer(?:\s|$)|fec-tc-layer(?:\s|$)|xg-tc-layer(?:\s|$)|otdr(?:\s|$)|utilization(?:\s|$)|deact-ont-tca(?:\s|$)|admin-state(?:\s|$)).+)$",
        r"^(?P<scope>configure pon interface \S+ tc-layer) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ tc-layer-threshold) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ mcast-tc-layer) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ phy-layer) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ fec-tc-layer) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ xg-tc-layer) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ otdr) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ utilization(?: threshold)?) (?P<suffix>.+)$",
        r"^(?P<scope>configure pon interface \S+ deact-ont-tca(?: threshold-(?:percent|number))?) (?P<suffix>.+)$",
    )

    def __init__(self, module):
        super(Pon_interfaces, self).__init__(
            empty_fact_val=[],
            facts_module=Facts(module),
            module=module,
            resource="pon_interfaces",
            tmplt=Pon_interfacesTemplate(),
        )
        self.parsers = [
            "interface.label",
            "interface.fec_dn",
            "interface.ber_calc_period",
            "interface.polling_period",
            "interface.sig_degrade_th",
            "interface.sig_fail_th",
            "interface.raman_reduct",
            "interface.closest_ont",
            "interface.diff_reach",
            "interface.pon_tag",
            "interface.pon_id",
            "interface.mcast_encrypt",
            "interface.auth_method",
            "interface.ponid_interval",
            "interface.ponid_odn",
            "interface.ponid_identifier",
            "interface.max_ranging_onts",
            "interface.tconts_per_frame",
            "interface.pon_speed",
            "interface.burst_overhead",
            "interface.onu_prov_mode",
            "interface.admin_state",
            "interface.tc_layer.pm_collect",
            "interface.tc_layer.tca_enable",
            "interface.tc_layer_threshold.error_frags_up",
            "interface.mcast_tc_layer.pm_collect",
            "interface.phy_layer.pm_collect",
            "interface.fec_tc_layer.pm_collect",
            "interface.xg_tc_layer.pm_collect",
            "interface.otdr.mode",
            "interface.utilization.pon_pmcollect",
            "interface.utilization.ont_pmcollect",
            "interface.utilization.ontbulk_pmcollect",
            "interface.deact_ont_tca.mode",
            "interface.deact_ont_tca.monitor_interval",
        ]
        self.parsers.extend(
            "interface.utilization.threshold.%s" % field
            for field in (
                "txmcutilhi", "txmcutilmd", "txmcutillo", "txtotutilhi", "txtotutilmd",
                "txtotutillo", "rxtotutilhi", "rxtotutilmd", "rxtotutillo", "dbacongperiodhi",
                "dbacongperiodmd", "dbacongperiodlo", "txucdropfrmhi", "txucdropfrmmd",
                "txucdropfrmlo", "txmcdropfrmhi", "txmcdropfrmmd", "txmcdropfrmlo",
                "txbcdropfrmhi", "txbcdropfrmmd", "txbcdropfrmlo", "rxtotdropfrmhi",
                "rxtotdropfrmmd", "rxtotdropfrmlo", "numtcint", "numtcintdba", "dbacongthresh",
            )
        )
        for section in ("threshold_percent", "threshold_number"):
            self.parsers.extend(
                "interface.deact_ont_tca.%s.%s" % (section, field)
                for field in ("high", "high_clr", "low", "low_clr")
            )

    def generate_commands(self):
        haved = {entry["name"]: _without_defaults(entry) for entry in self.have}
        wantd = {}
        for entry in self.want:
            wantd[entry["name"]] = _without_defaults(entry, self._kept_defaults(haved.get(entry["name"], {})))

        if self.state == "merged":
            wantd = dict_merge(haved, wantd)

        if self.state == "deleted":
            # PON interfaces are hardware resources, not removable objects: an entry with
            # its name alone changes nothing, and named fields reset only themselves (the
            # state contract). Without config every PON is reset.
            requested = self._module.params.get("config") or []
            if requested:
                for entry in requested:
                    have = haved.get(entry["name"])
                    if have and any(value is not None for key, value in entry.items() if key != "name"):
                        self._compare(want=_without_named(have, entry), have=have)
                return
            wantd = {}

        if self.state in ["overridden", "deleted"]:
            for k, have in iteritems(haved):
                if k not in wantd:
                    self._compare(want={}, have=have)

        for k, want in iteritems(wantd):
            self._compare(want=want, have=haved.pop(k, {}))

    def _kept_defaults(self, have):
        """Fields whose wanted default value is sent rather than treated as unset.

        rendered renders what was asked for; merged must still set an explicit default
        where the device holds another value; replaced/overridden reset to the default
        anyway (no <attr>).
        """
        if self.state == "rendered":
            return set(DEFAULTED_FIELDS) | {"tc_layer"}
        if self.state == "merged":
            return set(field for field in have if field in DEFAULTED_FIELDS or field == "tc_layer")
        return set()

    def addcmd(self, data, tmplt, negate=False):
        parser = self._tmplt.get_parser(tmplt)
        if negate and parser.get("remval"):
            command = self._tmplt._template(value=parser["remval"], variables=data, fail_on_undefined=False)
            if command:
                if isinstance(command, list):
                    self.commands.extend(command)
                else:
                    self.commands.append(command)
            return
        super(Pon_interfaces, self).addcmd(data, tmplt, negate)

    def _compare(self, want, have):
        restricted = ("fec_dn", "closest_ont", "diff_reach", "auth_method")
        restricted_change = any(
            want.get(field) is not None and want.get(field) != have.get(field)
            for field in restricted
        ) or (
            self.state in ["replaced", "overridden", "deleted"]
            and any(have.get(field) is not None and want.get(field) is None for field in restricted)
        )

        if restricted_change and have.get("admin_state") == "up":
            original_want_admin = want.get("admin_state")
            want = dict(want)
            have = dict(have)
            have["admin_state"] = "down"
            if original_want_admin != "down":
                want["admin_state"] = "up"
            self.addcmd({"name": have["name"], "admin_state": "down"}, "interface.admin_state")
            self.compare(
                parsers=[parser for parser in self.parsers if parser != "interface.admin_state"],
                want=want,
                have=have,
            )
            if original_want_admin != "down":
                self.addcmd({"name": have["name"], "admin_state": "up"}, "interface.admin_state")
            return

        if want.get("tc_layer", {}).get("pm_collect") is not None or have.get("tc_layer", {}).get("pm_collect") is not None:
            want = dict(want)
            want["tc_layer"] = dict(want.get("tc_layer", {}))
            want["tc_layer"].pop("tca_enable", None)
            if have.get("tc_layer", {}).get("tca_enable") is not None:
                have = dict(have)
                have["tc_layer"] = dict(have["tc_layer"])
                have["tc_layer"].pop("tca_enable", None)
        self.compare(parsers=self.parsers, want=want, have=have)
