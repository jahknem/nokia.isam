# -*- coding: utf-8 -*-
"""The collection's NetworkTemplate: the same results as netcommon's, without its
quadratic parse() (dict_merge deep-copies the whole result per line) and without
compiling every result template again per line."""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import random
import time
from copy import deepcopy
from pathlib import Path

import pytest

from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.network_template import (
    NetworkTemplate as NetcommonNetworkTemplate,
)
from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.utils import JinjaTemplate, dict_merge
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.utils.network_template import (
    CompiledJinjaTemplate,
    NetworkTemplate,
    merge_into,
)


def _norm(value):
    """Lists sorted: dict_merge's list union goes through a set (no stable order)."""
    if isinstance(value, dict):
        return dict((k, _norm(v)) for k, v in value.items())
    if isinstance(value, list):
        return sorted((_norm(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True, default=str))
    return value


def _value(rng, depth):
    kind = rng.choice(["str", "int", "none", "bool", "dict", "list", "dictlist"] if depth else ["str", "int", "none", "bool"])
    if kind == "str":
        return rng.choice(["a", "b", "c"])
    if kind == "int":
        return rng.choice([1, 2])
    if kind == "none":
        return None
    if kind == "bool":
        return rng.choice([True, False])
    if kind == "dict":
        return _dict(rng, depth - 1)
    if kind == "list":
        return [rng.choice(["x", "y", "z"]) for _ in range(rng.randint(0, 3))]
    return [{"k": rng.choice(["x", "y"])} for _ in range(rng.randint(1, 2))]  # unhashable items


def _dict(rng, depth):
    return dict((rng.choice("pqrst"), _value(rng, depth)) for _ in range(rng.randint(0, 4)))


def _outcome(function, *args):
    """The normalized result, or the exception type (dict_merge raises on some type mixes)."""
    try:
        return "ok", _norm(function(*args))
    except Exception as exc:  # noqa: BLE001 - the same exception type is the contract
        return "raised", type(exc).__name__


def test_merge_into_equals_dict_merge_on_random_nested_data():
    rng = random.Random(20261130)
    raised = 0
    for _ in range(5000):
        base, other = _dict(rng, 3), _dict(rng, 3)
        expected = _outcome(dict_merge, base, other)
        assert _outcome(merge_into, deepcopy(base), deepcopy(other)) == expected, (base, other)
        raised += expected[0] == "raised"
    assert 0 < raised < 2500  # both kinds of outcome were exercised


def test_merge_into_accumulates_like_repeated_dict_merge():
    rng = random.Random(7)
    expected, merged, rounds = {}, {}, 0
    while rounds < 300:
        res = _dict(rng, 3)
        try:
            candidate = dict_merge(expected, res)
        except Exception:  # noqa: BLE001 - a type mix netcommon cannot merge either
            continue
        expected = candidate
        merge_into(merged, deepcopy(res))
        rounds += 1
        assert _norm(merged) == _norm(expected)


TEMPLATES = [
    "plain text", "{{ name }}", "{{ name }} {{ value }}", "{{ 'no x' if value is none else 'x ' + value }}",
    "{{ count }}", "{{ flag }}", "{{ items }}", "{{ missing }}", "{{ '' }}", "{{ value | default('d') }}",
    "{% if value %}on{% endif %}",
]
VARIABLES = [{"name": "n1", "value": "v", "count": "3", "flag": "True", "items": "[1, 2]"},
             {"name": "n2", "value": None, "count": "x", "flag": "no", "items": "a"}, {}]


@pytest.mark.parametrize("fail_on_undefined", [False, True])
def test_compiled_jinja_template_renders_as_netcommon(fail_on_undefined):
    ours, theirs = CompiledJinjaTemplate(), JinjaTemplate()
    for _ in range(2):  # the second round renders from the compiled cache
        for template in TEMPLATES:
            for variables in VARIABLES:
                outcome = []
                for render in (ours, theirs):
                    try:
                        outcome.append(("ok", render(template, variables, fail_on_undefined=fail_on_undefined)))
                    except Exception as exc:  # noqa: BLE001 - the same exception type is the contract
                        outcome.append(("raised", type(exc).__name__))
                assert outcome[0] == outcome[1], (template, variables, outcome)


def test_every_template_uses_the_collection_network_template():
    root = Path(__file__).resolve().parents[5] / "plugins"
    direct = [str(path.relative_to(root)) for path in root.rglob("*.py")
              if "rm_base.network_template import" in path.read_text() and path.name != "network_template.py"]
    assert direct == []


class _Template(object):
    PARSERS = [
        {"name": "port", "getval": r"^port (?P<name>\S+) admin (?P<admin>\S+)$",
         "result": {"{{ name }}": {"name": "{{ name }}", "admin": "{{ admin }}"}}},
        {"name": "user", "getval": r"^port (?P<name>\S+) user (?P<user>\S+)$",
         "result": {"{{ name }}": {"name": "{{ name }}", "user": "{{ user }}"}}},
    ]


def _lines(count):
    lines = []
    for index in range(count):
        lines.append("port p%d admin up" % index)
        lines.append("port p%d user u%d" % (index, index))
    return lines


class _SharedTemplate(object):
    PARSERS = [
        {"name": "scope", "shared": True, "getval": r"^scope (?P<scope>\S+)$",
         "result": {"scopes": {"{{ scope }}": {"scope": "{{ scope }}"}}}},
        {"name": "member", "getval": r"^  member (?P<member>\S+)$",
         "result": {"scopes": {"{{ scope }}": {"scope": "{{ scope }}", "members": ["{{ member }}"]}}}},
    ]


def test_parse_equals_netcommon_parse_and_is_linear():
    lines = _lines(400)
    ours = NetworkTemplate(lines=lines, tmplt=_Template())
    theirs = NetcommonNetworkTemplate(lines=lines, tmplt=_Template())
    assert ours.parse() == theirs.parse()
    started = time.time()
    NetworkTemplate(lines=_lines(4000), tmplt=_Template()).parse()
    assert time.time() - started < 60  # netcommon's parse needs minutes here (about 1 s here)


def test_parse_leaves_the_parser_results_unchanged_and_shares_like_netcommon():
    template = _SharedTemplate()
    pristine = deepcopy(template.PARSERS)
    lines = ["scope a", "  member x", "  member y", "scope b", "  member z", "scope a", "  member w"]
    ours = NetworkTemplate(lines=lines, tmplt=template).parse()
    assert template.PARSERS == pristine
    assert _norm(ours) == _norm(NetcommonNetworkTemplate(lines=lines, tmplt=_SharedTemplate()).parse())
    assert sorted(ours["scopes"]["a"]["members"]) == ["w", "x", "y"]



def test_the_template_class_falls_back_to_netcommon_before_the_jinja_template_rename():
    """The ansible package bundles netcommon 8.2.0, which has only 'Template'; Python code
    that imports the collection directly (the caller's local render, tools) can resolve to it."""
    from types import SimpleNamespace

    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.utils.network_template import (
        jinja_template_class,
    )

    class Legacy(object):
        pass

    class Renamed(object):
        pass

    assert jinja_template_class(SimpleNamespace(Template=Legacy)) is Legacy
    assert jinja_template_class(SimpleNamespace(JinjaTemplate=Renamed, Template=Renamed)) is Renamed
    assert jinja_template_class(SimpleNamespace(JinjaTemplate=Renamed, Template=Legacy)) is Renamed
