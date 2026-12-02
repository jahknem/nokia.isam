# -*- coding: utf-8 -*-

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.utils.network_template import (
    NetworkTemplate,
)


def _cli_number(value):
    """A threshold the way the device prints it: a whole number without the ".0" tail
    (the flat read prints "lower-optical-th -28" while the parse makes it the float
    -28.0, ISAM-LAB-01 2026-12-02 live); real fractions keep their decimals. A
    value that is not a number is rendered as given."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(number)) if number == int(number) else str(value)


def _tca_setval(data):
    """The whole tca-thresh line (a callable setval, as in rm_templates/vlans.py): the
    device validates the line whole, and the thresholds print as the device prints them."""
    line = "configure ani ont %stca-thresh %s" % ("no " if data.get("tca_thresh") is False else "", data["ont_idx"])
    if data.get("tca_thresh") is False:
        return line
    for field, cli in (("lower_optical_th", "lower-optical-th"), ("upper_optical_th", "upper-optical-th"),
                       ("rssi_profile", "rssi-profile")):
        if data.get(field) is not None:
            line += " %s %s" % (cli, _cli_number(data[field]))
    return line


class Ani_ontsTemplate(NetworkTemplate):
    def __init__(self, lines=None, module=None):
        super(Ani_ontsTemplate, self).__init__(lines=lines, tmplt=self, module=module)

    PARSERS = [
        {
            "name": "tca_thresh",
            "getval": re.compile(
                r"^configure\s+ani\s+ont\s+(?P<negate>no\s+)?tca-thresh\s+(?P<ont_idx>\S+?)"
                r"(?:\s+(?P<no_lower>no\s+lower-optical-th)|\s+lower-optical-th\s+(?P<lower_optical_th>[-+]?\d+(?:\.\d+)?))?"
                r"(?:\s+(?P<no_upper>no\s+upper-optical-th)|\s+upper-optical-th\s+(?P<upper_optical_th>[-+]?\d+(?:\.\d+)?))?"
                r"(?:\s+(?P<no_rssi>no\s+rssi-profile)|\s+rssi-profile\s+(?P<rssi_profile>\d+))?$"
            ),
            "setval": _tca_setval,
            "shared": True,
            "result": {
                "{{ ont_idx }}": {
                    "ont_idx": "{{ ont_idx }}",
                    "tca_thresh": "{{ False if negate is defined else True }}",
                    "lower_optical_th": "{{ '' if lower_optical_th is not defined else lower_optical_th|float }}",
                    "upper_optical_th": "{{ '' if upper_optical_th is not defined else upper_optical_th|float }}",
                    "rssi_profile": "{{ '' if rssi_profile is not defined else rssi_profile|int }}",
                }
            },
        },
    ]
