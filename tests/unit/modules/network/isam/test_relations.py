"""relations/<family>.py is the one place a family declares what it relates to."""
import ast
from pathlib import Path

from ansible_collections.nokia.isam.plugins.module_utils.network.isam import relations
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.facts.facts import FACT_RESOURCE_SUBSETS
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.relations import FAMILIES
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import export_catalog
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import decode

FILES = {path.stem: path for path in Path(relations.__file__).parent.glob("*.py") if path.name != "__init__.py"}
FAMILY_KEYS = {"sections", "targeted_writes", "read_scope", "source", "settings", "profile_references", "reference_fields"}
SECTION_KEYS = {"identity", "object", "scope", "creates", "create_defaults", "created_with", "references", "requires", "refuses", "read_only",
                "kinds", "observable", "unique"}
# The scopes isam_change can tell apart on a read: a declared scope it cannot check would be
# a rule nobody enforces.
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.change import UNIQUE_SCOPES  # noqa: E402


def test_every_family_file_is_loaded_and_every_facts_family_has_one():
    # A file missing from the import list would not ship and would silently not count.
    assert set(FILES) == set(FAMILIES)
    # isam_dhcp_server is the legacy alias of dhcp_server (same facts class).
    assert set(FACT_RESOURCE_SUBSETS) - set(FAMILIES) == {"isam_dhcp_server"}


def test_family_files_are_pure_data():
    for name, path in FILES.items():
        tree = ast.parse(path.read_text())
        imports = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
        assert all(isinstance(node, ast.ImportFrom) and node.module == "__future__" for node in imports), name
        assert not [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.ClassDef))], name


def _check_need(need, kinds, where):
    """An instance requirement has exactly one of its forms (relations README)."""
    if need is None:
        return
    forms = [form for form in ("ancestor", "from", "references") if form in need]
    assert len(forms) == 1, where
    if forms == ["ancestor"]:
        assert set(need) == {"ancestor"} and need["ancestor"] in kinds, where
    elif forms == ["references"]:
        assert need == {"references": True}, where
    else:
        assert set(need) <= {"from", "value", "else", "have", "gate"} and need["from"], where
        assert need.get("gate") in (None,) + tuple(kinds), where
        assert all(isinstance(value, str) and value for value in (need.get("have") or {}).values()), where


def test_format_is_closed_and_every_section_is_placed():
    kinds = set(export_catalog()["objects"])
    created = set(export_catalog()["creates"])
    for name, family in FAMILIES.items():
        assert set(family) <= FAMILY_KEYS and "sections" in family, name
        for section, spec in family["sections"].items():
            where = "%s.%s" % (name, section)
            assert set(spec) <= SECTION_KEYS and "identity" in spec, where
            # Object-owned (addresses an object) or explicitly device-wide / a shared definition.
            assert "object" in spec or spec.get("scope") in ("device_global", "shared_profile"), where
            assert spec.get("scope") in (None, "device_global", "shared_profile"), where
            if spec.get("creates"):
                assert spec["object"] in kinds, where
            # values a created object gets by itself: only where a command creates it
            assert not spec.get("create_defaults") or spec.get("creates"), where
            if "kinds" in spec:
                assert "object" in spec and spec["kinds"] and set(spec["kinds"]) <= kinds, where
            assert spec.get("observable", False) is False, where  # only ever stated to say "not observable"
            for entry in spec.get("created_with", ()):
                assert {"prefix", "object", "default"} <= set(entry) <= {"prefix", "object", "default", "default_if", "created_by"}, where
                assert entry["object"] in kinds, where
                # a condition names a field of the default; created_by only for kinds no section creates
                assert set(entry.get("default_if") or {}) <= set(entry["default"] or {}), where
                assert not entry.get("created_by") or entry["object"] not in created, where
                assert entry["default"] is None or isinstance(entry["default"], dict), where
            for need in spec.get("requires", ()):
                assert set(need) <= {"section", "kind", "for", "evidence", "need"} and need["evidence"], where
                assert all(need.get(key) in (None,) + tuple(kinds) for key in ("kind", "for")), where
                # Without a target section only the parent of an instance can be required.
                assert "section" in need or (need.get("need") or {}).get("ancestor"), where
                _check_need(need.get("need"), kinds, where)
            for entry in spec.get("unique", ()):
                assert set(entry) == {"field", "scope", "evidence"} and entry["evidence"], where
                assert entry["scope"] in UNIQUE_SCOPES, where
            for kind, options in spec.get("refuses", {}).items():
                # "user_port": a bare port address (DSL line or LAG, which refuse the same).
                assert (kind in kinds or kind == "user_port") and options and all(options.values()), where
            for target in list(spec.get("references", {}).values()) + [need["section"] for need in spec.get("requires", ()) if "section" in need]:
                resource, target_section = target.split(".", 1)
                assert target_section in FAMILIES[resource]["sections"], (where, target)
        if "profile_references" in family:
            assert FAMILIES[family["profile_references"]]["reference_fields"], name


def test_what_the_device_creates_itself_is_addressed_to_the_object_that_brings_it():
    catalog = export_catalog()
    bindings = {(b["resource"], b["section"]): b for b in catalog["bindings"]}
    samples = {"ont": "1/1/5/1/3", "uni": "1/1/5/1/3/1/1", "vlan_port": "1/1/5/1/3/1/1:10", "lag": "1/1/8/1",
               "pon": "1/1/5/1", "xdsl_line": "1/1/3/1"}
    seen = set()
    for entry in catalog["created_with"]:
        decoder = bindings[(entry["resource"], entry["section"])]["decoder"]
        # A bare port address is resolved from the object known at it, as in the graph of an MSAN.
        known = {(entry["object"], samples[entry["object"]])}
        kind = decode(decoder, (entry["prefix"] or "") + samples[entry["object"]], known)[0]
        assert kind == entry["object"], entry
        # Such an entry configures an existing object; the family creating the object is another one.
        assert catalog["creates"].get(kind) != {"resource": entry["resource"], "section": entry["section"]}
        seen.add((entry["resource"], entry["prefix"]))
    # Live write ISAM-LAB-01 2026-11-25: with the ONT, with the ONT slot (the UNI), with a VLAN on a
    # bridge port; one LAG per Ethernet port.
    assert seen == {("ntp_onts", None), ("ani_onts", None), ("interfaces", "ont:"), ("qos_interfaces", "ont:"),
                    ("ethernet_onts", None), ("interfaces", "uni:"), ("qos_interfaces", None), ("qos_interfaces", "pon:"),
                    ("interfaces", "vlan-port:"), ("qos_interfaces", "vlan:"), ("link_agg", None),
                    # Raw detail read ISAM-LAB-01 2026-11-26: loop and pm-collect entries exist with every ONT.
                    ("equipment_onts", None), ("trouble_shooting_pon", None),
                    # Raw detail read ISAM-LAB-01 2026-11-27: an xDSL ONT entry exists with every ONT.
                    ("xdsl_onts", None)}


def test_relations_and_the_targeted_registry_name_the_same_instance_lists():
    # targeted.py is the read registry, relations/ the topology source: both name
    # every instance list and its identity, and must not drift apart.
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import (
        TARGETED_GATHER, read_scope)
    relations = {resource: {section: spec["identity"] for section, spec in family["sections"].items()}
                 for resource, family in FAMILIES.items() if family.get("source") != "ihub"}
    relations = {resource: sections for resource, sections in relations.items() if sections}
    registry = {resource: {section: list(identity) if isinstance(identity, tuple) else identity
                           for section, identity in sections.items()}
                for resource, sections in TARGETED_GATHER.items()}
    relations = {resource: {section: list(identity) if isinstance(identity, tuple) else identity
                            for section, identity in sections.items()}
                 for resource, sections in relations.items()}
    assert relations == registry
    for resource, family in FAMILIES.items():
        if resource in TARGETED_GATHER:
            assert (family.get("read_scope") == "whole_node") == (read_scope(resource) == "whole_node"), resource
