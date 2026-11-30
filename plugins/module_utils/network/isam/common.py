# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re

# Bridge VLAN sub-tree aliases. Both entries are confirmed by the device's own
# help listing for "configure bridge port <port> vlan-id <id>".
BRIDGE_VLAN_SCOPE_ALIASES = {"network": "l2fwder"}


def quote_cli_value(value):
    """Compatibility shim for families not yet on the attribute table: the shared
    quoting rule of attribute_table.quote_value (quotes and escapes per the CLI
    guide, so a bare '?' can no longer open the CLI help)."""
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.attribute_table import quote_value
    return quote_value(value)


def canonical_key(key):
    return key.replace("-", "_")


def changed_values(want, have):
    """Requested non-None attributes differing from have, recursively through dicts.

    Lists remain atomic values. Families with identity-keyed lists index them before
    comparing. Inputs are never modified; False and zero are explicit values.
    """
    result = {}
    for key, value in want.items():
        if value is None:
            continue
        current = have.get(key)
        if isinstance(value, dict):
            nested = changed_values(value, current if isinstance(current, dict) else {})
            if nested:
                result[key] = nested
        elif value != current:
            result[key] = value
    return result


def omitted_values(want, have):
    """Non-None attributes of have that want omits, recursively through dicts."""
    result = {}
    for key, value in have.items():
        if value is None:
            continue
        wanted = want.get(key)
        if isinstance(value, dict):
            nested = omitted_values(wanted if isinstance(wanted, dict) else {}, value)
            if nested:
                result[key] = nested
        elif wanted is None:
            result[key] = value
    return result


def normalize_resource_keys(data, aliases=None):
    """Return a copy of data with canonical resource keys added.

    Resource args may arrive using CLI spellings such as ``admin-up`` while
    templates compare against Python identifiers such as ``admin_up``. Keep the
    original keys intact for compatibility and add canonical aliases once at the
    resource boundary.
    """
    if not isinstance(data, dict):
        return data

    result = dict(data)
    for key, value in data.items():
        result.setdefault(canonical_key(key), value)

    for source, target in aliases or ():
        if source in result and target not in result:
            result[target] = result[source]

    return result


def normalize_bridge_vlan_alias(data, strict=False):
    """Resolve obsolete bridge VLAN spellings onto their canonical form.

    The ISAM CLI keeps two backwards-compatible aliases in the bridge VLAN
    sub-tree, confirmed by the device's own ``help configure bridge port
    <port> vlan-id <id>`` listing:

    * ``network-vlan`` is documented as an "obsolete parameter replaced by
      parameter l2fwder-vlan" and shares its ``<Network::StackedVlan>`` type.
    * the ``vlan-scope`` value ``network`` is documented as an "obsolete
      alternative replaced by l2fwder".

    Resource inputs, parsed legacy config and rendered commands therefore
    share one internal representation: ``l2fwder_vlan`` as ``str`` and
    ``vlan_scope`` as the canonical scope. When ``strict`` is true,
    conflicting ``network_vlan``/``l2fwder_vlan`` values are rejected instead
    of silently choosing one.
    """
    result = normalize_resource_keys(data)
    if not isinstance(result, dict):
        return result

    legacy_value = result.pop("network_vlan", None)
    canonical_value = result.get("l2fwder_vlan")
    if canonical_value is None:
        if legacy_value is not None:
            result["l2fwder_vlan"] = str(legacy_value)
    elif legacy_value is not None and strict:
        if str(canonical_value) != str(legacy_value):
            raise ValueError(
                "network_vlan is an alias of l2fwder_vlan; conflicting values "
                "were provided"
            )
    else:
        result["l2fwder_vlan"] = str(canonical_value)

    vlan_scope = result.get("vlan_scope")
    if vlan_scope in BRIDGE_VLAN_SCOPE_ALIASES:
        result["vlan_scope"] = BRIDGE_VLAN_SCOPE_ALIASES[vlan_scope]
    return result


def normalize_resource_list(data, aliases=None):
    return [normalize_resource_keys(entry, aliases=aliases) for entry in data or []]


def parse_cli_fields(tokens, bool_fields=(), value_fields=None, none_for_negated_values=False):
    """Parse CLI token pairs into canonical resource keys.

    Handles compact ISAM syntax such as ``admin-up``, ``no admin-up`` and
    ``timer-b 500``. ``value_fields`` maps CLI field names to either ``str`` or
    ``int``. Unknown tokens are skipped, matching the existing parser behavior.
    """
    parsed = {}
    bool_field_set = set(bool_fields or ())
    value_field_map = value_fields or {}
    index = 0

    while index < len(tokens):
        token = tokens[index]
        negate = False
        if token == "no" and index + 1 < len(tokens):
            token = tokens[index + 1]
            negate = True
            index += 1

        if token in bool_field_set:
            parsed[canonical_key(token)] = not negate
        elif token in value_field_map and negate and none_for_negated_values:
            parsed[canonical_key(token)] = None
        elif token in value_field_map and index + 1 < len(tokens):
            value = _clean_cli_value(tokens[index + 1])
            parsed[canonical_key(token)] = _coerce_cli_value(value, value_field_map[token])
            index += 1
        index += 1

    return parsed


def _clean_cli_value(value):
    if isinstance(value, str):
        return value.strip('"')
    return value


def _coerce_cli_value(value, value_type):
    if value_type != "int":
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def parse_cli_key_values(
    tokens,
    bool_fields=(),
    int_fields=(),
    infer_numeric=False,
    bare_keys_as_true=False,
    negated_value=None,
):
    """Parse arbitrary CLI key/value tokens into canonical resource keys."""
    parsed = {}
    bool_field_set = set(bool_fields or ())
    int_field_set = {canonical_key(field) for field in int_fields or ()}
    index = 0

    while index < len(tokens):
        negate = tokens[index] == "no"
        key_index = index + 1 if negate else index
        if key_index >= len(tokens):
            break

        token = tokens[key_index]
        key = canonical_key(token)
        if key in bool_field_set:
            parsed[key] = not negate
            index = key_index + 1
        elif negate and negated_value is not None:
            parsed[key] = negated_value
            index = key_index + 1
        elif negate:
            index = key_index + 1
        elif key_index + 1 < len(tokens):
            value = _clean_cli_value(tokens[key_index + 1])
            if key in int_field_set or (infer_numeric and isinstance(value, str) and value.isdigit()):
                value = _coerce_cli_value(value, "int")
            parsed[key] = value
            index = key_index + 2
        elif bare_keys_as_true:
            parsed[key] = True
            index = key_index + 1
        else:
            index = key_index + 1

    return parsed


def iter_cli_fields(tokens, bool_fields=(), value_fields=(), negated_value_fields=()):
    """Yield ``(negate, key, value)`` triples from compact CLI field tokens."""
    bool_field_set = set(bool_fields or ())
    value_field_set = set(value_fields or ())
    negated_value_field_set = set(negated_value_fields or ())
    index = 0

    while index < len(tokens):
        token = tokens[index]
        negate = token == "no"
        key_index = index + 1 if negate else index
        if key_index >= len(tokens):
            break

        key = tokens[key_index]
        if negate and key in negated_value_field_set and key_index + 1 < len(tokens):
            yield True, key, tokens[key_index + 1]
            index = key_index + 2
        elif key in bool_field_set:
            yield negate, key, None
            index = key_index + 1
        elif key in value_field_set and key_index + 1 < len(tokens):
            yield negate, key, tokens[key_index + 1] if not negate else None
            index = key_index + (1 if negate else 2)
        else:
            index = key_index + 1


def compact_cli_commands(commands, scopes):
    """Combine adjacent commands that match an explicitly supported CLI scope.

    Each scope is a regular expression with named ``scope`` and ``suffix``
    groups. Resource modules define whether negated attributes are valid in
    that scope; this helper deliberately does not infer a scope from a shared
    text prefix.
    """
    compiled_scopes = []
    for rule in scopes:
        if isinstance(rule, tuple):
            scope, label = rule
        else:
            scope, label = rule, None
        compiled_scopes.append(
            (re.compile(scope) if isinstance(scope, str) else scope, label)
        )
    compacted = []
    previous_scope = None

    for command in commands:
        match = None
        label = None
        for compiled_scope, scope_label in compiled_scopes:
            candidate = compiled_scope.match(command)
            if candidate is not None:
                match = candidate
                label = scope_label
                break
        if match is None:
            compacted.append(command)
            previous_scope = None
            continue

        scope = (label, match.group("scope"))
        suffix = match.group("suffix")
        if scope == previous_scope:
            compacted[-1] += " " + suffix
        else:
            compacted.append(command)
            previous_scope = scope

    return compacted


_MASKED_SECRET = re.compile(r"^(?:plain:|encrypted:)?(?:\*+|VALUE_SPECIFIED_IN_NO_LOG_PARAMETER)$")


def is_masked_secret(value):
    """A device or Ansible-redacted secret, never a usable credential value."""
    return isinstance(value, str) and bool(_MASKED_SECRET.match(value))


def covers_entry(want, have, keys):
    """Whether a deletion request names a whole entry rather than single attributes.

    True when the request carries only the entry's identity, or names every
    attribute the device currently has (a full entry, e.g. as gathered). Removable
    objects are then removed as a whole; otherwise only the named attributes go.
    """
    keys = set(keys)
    named = {key for key, value in (want or {}).items() if key not in keys and value is not None}
    present = {key for key, value in (have or {}).items() if key not in keys and value not in (None, [], {})}
    return not named or present <= named


def warn_outdated_full_entry(module, what, want, have, keys):
    """Warn when a deletion request looks like a full entry read earlier but does not cover
    the instance (covers_entry false): it names at least two attributes, all with the values
    the device has, and the device has more. Such a request resets only the named attributes
    and the instance stays -- the caller probably meant to remove it (an entry gathered before
    the device gained an attribute). The warning names the extra attributes, never values."""
    keys = set(keys)
    named = dict((k, v) for k, v in (want or {}).items() if k not in keys and v is not None)
    present = dict((k, v) for k, v in (have or {}).items() if k not in keys and v not in (None, [], {}))
    extra = sorted(set(present) - set(named))
    if len(named) < 2 or not extra or any(present.get(k) != v for k, v in named.items()):
        return
    module.warn(
        "%s: the deletion names %d attributes with their current values but not %s, which "
        "the device also has; only the named attributes are reset and the instance stays. "
        "Give the identity alone to remove it." % (what, len(named), ", ".join(extra)))


def deleted_targets(wantd, haved, keys):
    """For state deleted: (target, have) per instance to reset.

    wantd/haved map an instance's identity to its entry. Without config (empty wantd)
    every instance is reset, otherwise only the named ones. The target is what the
    instance keeps: its identity keys, plus every attribute the request does not name.
    An identity alone names everything; a named sub-dict names only its given keys.
    Comparing want=target with have then resets exactly the named attributes.
    """
    keys = set(keys)
    for key, have in haved.items():
        if wantd and key not in wantd:
            continue
        want = wantd.get(key) or {}
        named = dict((k, v) for k, v in want.items() if k not in keys and v not in (None, [], {}))
        target = {}
        for k, v in have.items():
            if k in keys or (named and k not in named):
                target[k] = v
            elif named and isinstance(v, dict) and isinstance(named[k], dict):
                sub = [s for s, sv in named[k].items() if sv is not None]
                kept = dict((s, sv) for s, sv in v.items() if sub and s not in sub)
                if kept:
                    target[k] = kept
        yield target, have


def requested_sections(module):
    """Top-level sections named in a dict config.

    Ansible fills options the user did not give with None, so a section is named when
    it is present and not None -- also as an empty dict or list ('envbox: {}' asks to
    reset that section). For state deleted an empty result means 'no config, delete
    everything'; otherwise only the named sections may be touched: naming one entry of
    one list must never reset or remove the resource's other sections.
    """
    params = getattr(module, "params", None) or {}
    config = params.get("config")
    if not isinstance(config, dict):
        return set()
    return set(key for key, value in config.items() if value is not None)
