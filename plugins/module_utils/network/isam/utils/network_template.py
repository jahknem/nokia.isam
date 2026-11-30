# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""netcommon's NetworkTemplate with a linear parse().

netcommon's parse() merges every parsed line into the whole result with dict_merge,
which deep-copies the accumulated result each time: quadratic in the number of lines.
A whole 'info configure interface port detail flat' read of an FX MSAN (7647 lines)
took about 300 s of CPU in the module for that alone. This parse() merges in place
with exactly dict_merge's rules, so the result is the same.

netcommon's JinjaTemplate also compiles every result template again for every parsed
line (from_string); the templates here are compiled once and rendered the same way.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import ast
import re
from copy import deepcopy
from itertools import chain

try:
    from collections.abc import Mapping
except ImportError:  # pragma: no cover - Python 2
    from collections import Mapping

from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.network_template import (
    NetworkTemplate as _NetcommonNetworkTemplate,
)
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common import utils as netcommon_utils
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.utils import (
    dict_merge,
    sort_list,
)


def jinja_template_class(utils):
    """netcommon's template class: 'JinjaTemplate', or 'Template' before the rename
    (netcommon 8.2.0, bundled with the ansible package, which code importing the
    collection directly rather than through ansible-playbook can resolve to)."""
    return getattr(utils, "JinjaTemplate", None) or utils.Template


JinjaTemplate = jinja_template_class(netcommon_utils)

try:
    from jinja2.exceptions import UndefinedError
except ImportError:  # pragma: no cover - netcommon's JinjaTemplate already requires jinja2
    UndefinedError = Exception


def merge_into(base, other):
    """dict_merge(base, other) written into base (which the caller owns), returned.

    The rules are dict_merge's: a key of other replaces base's unless both are dicts
    (merged) or lists (set union, or appended unique items when unhashable); a None in
    other replaces; an equal scalar (sort_list) keeps base's value; keys only in other
    are added.
    """
    for key, value in list(base.items()):
        if key not in other:
            continue
        item = other.get(key)
        if isinstance(value, dict):
            if item is None:
                base[key] = None
            elif isinstance(item, Mapping):
                merge_into(value, item)
            else:
                base[key] = item
        elif isinstance(value, list):
            if item is None:
                base[key] = None
            else:
                try:
                    base[key] = list(set(chain(value, item)))
                except TypeError:
                    value.extend([i for i in item if i not in value])
        elif item is not None:
            if sort_list(value) != sort_list(item):
                base[key] = item
        else:
            base[key] = None
    for key in other:
        if key not in base:
            base[key] = other.get(key)
    return base


class CompiledJinjaTemplate(JinjaTemplate):  # type: ignore[valid-type,misc]  # chosen at import (8.2.0 fallback)
    """netcommon's JinjaTemplate with each template string compiled once."""

    def __init__(self):
        super(CompiledJinjaTemplate, self).__init__()
        self._compiled = {}

    def __call__(self, value, variables=None, fail_on_undefined=True):
        variables = variables or {}

        if not self.contains_vars(value):
            return value

        compiled = self._compiled.get(value)
        if compiled is None:
            compiled = self._compiled[value] = self.env.from_string(value)
        try:
            value = compiled.render(variables)
        except UndefinedError:
            if not fail_on_undefined:
                return None
            raise

        if value:
            try:
                return ast.literal_eval(value)
            except Exception:
                return str(value)
        else:
            return None


class NetworkTemplate(_NetcommonNetworkTemplate):
    """NetworkTemplate whose parse() is linear in the number of lines and whose
    templates are compiled once."""

    def __init__(self, *args, **kwargs):
        super(NetworkTemplate, self).__init__(*args, **kwargs)
        self._template = CompiledJinjaTemplate()

    def parse(self):
        """parse (netcommon's, with the result merged in place)"""
        result = {}
        shared = {}
        for line in self._lines:
            for parser in self._tmplt.PARSERS:
                cap = re.match(parser["getval"], line)
                if cap:
                    capdict = cap.groupdict()
                    capdict = dict((k, v) for k, v in capdict.items() if v is not None)
                    if parser.get("shared"):
                        shared = capdict
                    vals = dict_merge(capdict, shared)
                    res = self._deepformat(deepcopy(parser["result"]), vals)
                    merge_into(result, res)
                    break
        return result
