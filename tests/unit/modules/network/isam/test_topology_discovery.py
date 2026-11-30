"""Fresh child-enumeration contracts: success, absence, failure and coverage."""
import json

import pytest

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import discovery

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import (
    attach_discovery,
    coverage,
    enumerate_children,
    parse_ont_status,
    parse_ont_slots,
    result,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.graph import build_graph, node_key
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity

PON = "1/1/5/1"
ONT = PON + "/3"
SLOT = ONT + "/1"


def status_table(*identities):
    """'show equipment ont status pon' (device-wide or one PON), synthetic, sanitized."""
    lines = [
        "=" * 110,
        "pon table",
        "=" * 110,
        "          |              |               |admin   |oper    |olt-rx-sig |ont-olt      |",
        "pon       |ont           |sernum         |status  |status  |level(dbm) |distance(km) |desc1",
        "----------+--------------+---------------+--------+--------+-----------+-------------+-----",
    ]
    for identity in identities:
        lines.append("%-10s %-14s XXXX:SANIT      up       down     invalid     invalid" % (identity.rsplit("/", 1)[0], identity))
    lines += ["-" * 110, "pon count : %d" % len(identities), "=" * 110]
    return "\n".join(lines)


# The device closes every flat configure reply with this delimiter (see
# tests/fixtures/bridges/targeted-present); a reply without it may be truncated.
TERMINATOR = "#" + "-" * 79


def flat(*lines):
    """A complete flat-config reply: the given lines plus the terminal delimiter."""
    return "\n".join([line.rstrip("\n") for line in lines] + [TERMINATOR])


def slot_config(*identities):
    return flat(*("configure equipment ont slot %s planned-card-type ethernet plndnumdataports 1" % i
                  for i in identities))


def test_successful_ont_enumeration_filters_device_wide_source_by_pon():
    # Source is device-wide: includes a sibling PON's ONT that must be filtered out.
    item = parse_ont_status(status_table(ONT, PON + "/1", "1/1/5/2/1"), PON)
    assert item["status"] == "ok"
    assert item["children"] == [PON + "/1", ONT]
    assert item["command"] == "show equipment ont status pon"
    assert item["read_scope"] == "device"
    assert item["parent"] == node_key("pon", PON)
    json.dumps(item)


def test_empty_ont_table_confirms_absence_not_failure():
    item = parse_ont_status(status_table(), PON)
    assert item["status"] == "ok" and item["children"] == []


def test_ont_table_with_only_other_pons_confirms_absence_for_this_pon():
    item = parse_ont_status(status_table("1/1/5/2/1"), PON)
    assert item["status"] == "ok" and item["children"] == []


def test_malformed_ont_identity_is_rejected_not_filtered():
    with pytest.raises(UnknownIdentity):
        parse_ont_status(status_table("not-an-ont"), PON)


def test_slot_enumeration_filters_family_wide_source_by_ont():
    item = parse_ont_slots(slot_config(SLOT, ONT + "/2", "1/1/5/2/1/1"), ONT)
    assert item["children"] == [SLOT, ONT + "/2"]
    assert item["read_scope"] == "family"
    assert item["command"] == "info configure equipment ont slot flat detail"


def test_slot_enumeration_ignores_non_slot_nodes():
    text = "configure equipment ont interface %s desc1 x\n" % ONT + slot_config(SLOT)
    item = parse_ont_slots(text, ONT)
    assert item["children"] == [SLOT]


def test_malformed_slot_identity_is_rejected():
    with pytest.raises(UnknownIdentity):
        parse_ont_slots(flat("configure equipment ont slot bad-id planned-card-type ethernet"), ONT)


def test_failed_enumeration_cannot_report_children():
    with pytest.raises(ValueError):
        result("pon", PON, "ont", "error", children=[ONT], error="timeout")
    with pytest.raises(ValueError):
        result("pon", PON, "ont", "ok")
    with pytest.raises(ValueError):
        result("pon", PON, "ont", "ok", command="show equipment ont status pon")  # missing read_scope
    item = result("pon", PON, "ont", "unsupported", error="command not supported")
    assert item["children"] == [] and item["status"] == "unsupported"


def test_child_must_belong_to_requested_parent():
    with pytest.raises(UnknownIdentity):
        result("pon", PON, "ont", "ok", children=["1/1/5/2/1"],
               command="show equipment ont status pon", read_scope="device")


def graph():
    return build_graph({
        "equipment_onts": {"interfaces": [{"ont_idx": ONT}], "slots": [{"ont_slot_idx": SLOT}]},
        "pon_interfaces": [{"name": PON}],
    }, "M")


def test_coverage_requires_fresh_evidence_for_every_relation():
    g = graph()
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is False
    assert {m["reason"] for m in manifest["missing"]} == {"discovery_missing"}
    # pon->ont, ont->ont_slot, ont_slot->uni (all implemented, none yet read)
    assert len(manifest["required"]) == 3
    assert manifest["unimplemented"] == []


def test_successful_discovery_certifies_only_the_enumerated_subtree():
    g = graph()
    g = attach_discovery(g, [
        parse_ont_status(status_table(ONT), PON),
        parse_ont_slots(slot_config(SLOT), ONT),
        enumerate_children("ont_slot", SLOT, "uni", TERMINATOR),
    ])
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is True
    assert manifest["failed"] == [] and manifest["missing"] == [] and manifest["unimplemented"] == []
    assert node_key("ont_slot", SLOT) in manifest["nodes"]
    assert all(r["read_scope"] in ("device", "family", "scoped") for r in manifest["ok"])


def test_failed_discovery_keeps_cached_children_visible_but_blocks_coverage():
    g = graph()
    g = attach_discovery(g, [
        parse_ont_status(status_table(ONT), PON),
        result("ont", ONT, "ont_slot", "error", error="timeout"),
    ])
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is False
    assert manifest["failed"][0]["reason"] == "error"
    assert node_key("ont_slot", SLOT) in manifest["nodes"]


def test_new_child_from_discovery_is_added_to_the_graph():
    g = graph()
    new_ont = PON + "/4"
    g = attach_discovery(g, [parse_ont_status(status_table(ONT, new_ont), PON)])
    assert node_key("ont", new_ont) in {n["key"] for n in g["nodes"]}
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is False  # new ONT still needs slot discovery


def test_duplicate_or_unknown_discovery_results_are_rejected():
    g = graph()
    item = parse_ont_status(status_table(ONT), PON)
    with pytest.raises(ValueError):
        attach_discovery(g, [item, item])
    bad = dict(item, parent=node_key("pon", "1/1/9/9"))
    with pytest.raises(ValueError):
        attach_discovery(g, [bad])


def test_unsupported_relation_is_not_silently_empty():
    g = graph()
    g = attach_discovery(g, [result("pon", PON, "ont", "unsupported", error="not supported")])
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is False
    assert manifest["failed"][0]["reason"] == "unsupported"


# --- Source-driven adapters (card children, slot -> UNI) -----------------------

def test_uni_enumeration_filters_family_source_by_slot():
    cfg = ("configure ethernet ont 1/1/5/1/3/1/1 admin-state up\n"
           "configure ethernet ont 1/1/5/1/3/2/1 admin-state up\n"
           "configure ethernet ont 1/1/5/1/6/1/1 admin-state up\n")
    item = enumerate_children("ont_slot", SLOT, "uni", flat(cfg))
    assert item["status"] == "ok" and item["read_scope"] == "family"
    assert item["children"] == [SLOT + "/1"]
    assert item["command"] == "info configure ethernet ont flat"


def port_table(names, count=None, spin=()):
    """'show interface port' as the module returns it (the prompt stripped), with the
    spinner residue the device leaves in front of rows built slowly."""
    rows = ["%s%-51s up           up        " % ("-\\|/ " if name in spin else "", name) for name in names]
    return "\n".join(["port table", "=" * 80, "port                                               |admin-status|opr-status",
                      "-" * 51 + "+" + "-" * 12 + "+" + "-" * 10] + rows
                     + ["-" * 80, "port count : %d" % (len(names) if count is None else count), "=" * 80])


DSL_AND_PON = ["slip", "sw-loopback", "pon:1/1/2/1", "pon:1/1/2/2", "bundle:1/1/2/1", "pon:1/1/3/1",
               "xdsl-line:1/1/3/1", "xdsl-channel:1/1/3/1", "bonding:1/1/3/1", "ethernet-line:1/1/3/1",
               "xdsl-line:1/1/4/1", "ethernet-line:1/1/8/1", "la-group:1/1/8/1", "ethernet-line:1/1/9/1",
               "bridge-port:1/1/3/1", "vlan-port:1/1/3/1:99"]


def test_card_children_filter_each_source_by_card():
    # The port table lists every port, also those with default values only (flat config
    # missed 32 of 48 xdsl lines on production MSAN A, 2026-11-26).
    table = port_table(DSL_AND_PON, spin={"slip", "pon:1/1/2/1", "xdsl-line:1/1/3/1"})
    assert enumerate_children("card", "lt:1/1/2", "pon", table)["children"] == ["1/1/2/1", "1/1/2/2"]
    assert enumerate_children("card", "lt:1/1/3", "xdsl_line", table)["children"] == ["1/1/3/1"]
    assert enumerate_children("card", "lt:1/1/8", "ethernet_port", table)["children"] == ["1/1/8/1"]
    # ethernet-line:1/1/3/1 is the EFM facet of xdsl-line:1/1/3/1, not an Ethernet port.
    assert enumerate_children("card", "lt:1/1/3", "ethernet_port", table)["children"] == []
    assert enumerate_children("card", "lt:1/1/3", "xdsl_line", table)["command"] == "show interface port"


def test_a_port_table_whose_count_differs_from_its_rows_is_rejected():
    with pytest.raises(UnknownIdentity):
        enumerate_children("card", "lt:1/1/3", "xdsl_line", port_table(DSL_AND_PON, count=len(DSL_AND_PON) + 1))


@pytest.mark.parametrize("child_kind", ["xdsl_line", "ethernet_port"])
def test_an_unrecognized_port_name_rejects_the_table(child_kind):
    # Review of #16: spinner residue without a following space ('/xdsl-line:...') is not
    # stripped; skipping the row lost xdsl line 2 and reported its EFM facet as an
    # Ethernet port, with the footer count still matching.
    names = ["xdsl-line:1/1/3/1", "/xdsl-line:1/1/3/2", "ethernet-line:1/1/3/1", "ethernet-line:1/1/3/2"]
    with pytest.raises(UnknownIdentity):
        enumerate_children("card", "lt:1/1/3", child_kind, port_table(names))


def test_spinner_residue_is_removed_but_separator_lines_are_kept():
    assert discovery._despin("-\\|/-\\ xdsl-line:1/1/2/1   up\n----+----\n-------\n") == \
        "xdsl-line:1/1/2/1   up\n----+----\n-------\n"


def test_cage_children_filter_by_card():
    cage_cfg = "configure interface cage lt:1/1/2:cage:1 description x\nconfigure interface cage lt:1/1/3:cage:1 description x\n"
    assert enumerate_children("card", "lt:1/1/2", "cage", flat(cage_cfg))["children"] == ["lt:1/1/2:cage:1"]


def test_recognized_empty_source_confirms_absence_for_card_child():
    item = enumerate_children("card", "lt:1/1/2", "pon", port_table(["slip", "sw-loopback"]))
    assert item["status"] == "ok" and item["children"] == []


def test_malformed_child_identity_in_source_is_rejected():
    with pytest.raises(UnknownIdentity):
        enumerate_children("card", "lt:1/1/2", "pon", port_table(["pon:bad-id"]))


def test_unknown_child_kind_has_no_source():
    with pytest.raises(UnknownIdentity):
        enumerate_children("card", "lt:1/1/2", "not_a_child", "")


def test_unimplemented_relation_is_a_capability_gap_not_missing_read(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SOURCES
    # A declared relation with no adapter is a capability gap, not an unread
    # source. Simulate one without tying the test to today's capability gaps.
    monkeypatch.delitem(SOURCES, "uplink")
    g = build_graph({"isam_equipment": {"slots": [{"id": "lt:1/1/2"}]}}, "M")
    manifest = coverage(g, "card", "lt:1/1/2")
    assert manifest["complete"] is False
    reasons = {u["child_kind"] for u in manifest["unimplemented"]}
    assert "uplink" in reasons
    # implemented-but-unread card children are 'missing', not 'unimplemented'
    assert {m["child_kind"] for m in manifest["missing"]} >= {"pon", "xdsl_line", "ethernet_port", "cage",
                                                              "transceiver", "channel_pair"}


@pytest.mark.parametrize("output", ["", "unexpected text", "Error: truncated", "configure pon interface ",
                                    flat("unexpected text"), flat("configure pon interface ")])
def test_invalid_source_is_not_confirmed_absence(output):
    with pytest.raises(UnknownIdentity):
        enumerate_children("card", "lt:1/1/2", "pon", output)


def test_table_requires_recognized_header_and_matching_footer_count():
    complete = status_table(ONT)
    for output in ("", "garbled response", complete.replace("pon count : 1", "pon count : 2"),
                   "\n".join(line for line in complete.splitlines() if "count" not in line),
                   complete.replace("1/1/5/1   ", "1/1/5/2   ", 1)):  # row's pon column names another PON
        with pytest.raises(UnknownIdentity):
            parse_ont_status(output, PON)


def test_the_status_table_lists_an_ont_the_index_omits():
    # ISAM-HOST-01 (2026-11-29): two configured ONTs that never came up were in the status table
    # and the configuration, not in 'show equipment ont interface'. Discovery reads the table.
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import adapter_for
    assert adapter_for("pon", "ont")["command"] == "show equipment ont status pon"
    scoped = adapter_for("pon", "ont", PON)
    assert scoped["command"] == "show equipment ont status pon " + PON and scoped["read_scope"] == "scoped"
    item = parse_ont_status(status_table(ONT, PON + "/7"), PON, scoped["command"], "scoped")
    assert item["children"] == [ONT, PON + "/7"] and item["read_scope"] == "scoped"


def test_a_scoped_status_table_with_another_pons_ont_is_not_understood():
    with pytest.raises(UnknownIdentity):
        parse_ont_status(status_table(ONT, "1/1/5/2/1"), PON, "show equipment ont status pon " + PON, "scoped")


def test_spinner_residue_in_the_status_table_is_removed():
    table = status_table(ONT).replace("1/1/5/1   ", "-\\|/ 1/1/5/1   ", 1)
    assert parse_ont_status(table, PON)["children"] == [ONT]


def test_invalid_relation_is_rejected_even_with_no_children():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import adapter_for
    with pytest.raises(UnknownIdentity):
        adapter_for("ont", "pon")
    with pytest.raises(UnknownIdentity):
        enumerate_children("ont", ONT, "pon", TERMINATOR)
    with pytest.raises(UnknownIdentity):
        result("ont", ONT, "pon", "ok", command="info configure pon interface flat", read_scope="family")


def test_equipment_hierarchy_uses_explicit_ids_and_implicit_rack_from_shelf():
    output = ("configure equipment shelf 2/3 planned-type nfxs-b\n"
              "configure equipment slot acu:2/3 unlock\n"
              "configure equipment slot nt-a planned-type nant-e\n"
              "configure equipment applique ntio-1 planned-type ncnc-d\n"
              "configure equipment slot lt:2/3/5 planned-type fglt-b\n"
              "configure equipment slot vlt:2/3/63 unlock\n"
              "configure equipment ont interface 2/3/5/1/1 admin-state down\n")
    output = flat(output)
    assert enumerate_children("msan", "", "rack", output)["children"] == ["2"]
    assert enumerate_children("rack", "2", "shelf", output)["children"] == ["2/3"]
    assert enumerate_children("msan", "", "card", output)["children"] == ["nt-a"]
    assert enumerate_children("msan", "", "applique", output)["children"] == ["ntio-1"]
    assert enumerate_children("shelf", "2/3", "card", output)["children"] == [
        "acu:2/3", "lt:2/3/5", "vlt:2/3/63"]
    assert enumerate_children("rack", "1", "shelf", output)["children"] == []


def test_bonding_and_lag_sources_do_not_confuse_underlying_ports():
    table = port_table(DSL_AND_PON + ["bonding:1/1/4/1"])
    assert enumerate_children("card", "lt:1/1/3", "bonding_group", table)["children"] == ["1/1/3/1"]
    assert enumerate_children("card", "lt:1/1/8", "lag", table)["children"] == ["1/1/8/1"]


def test_successful_reenumeration_retires_only_the_current_relation_edges():
    g = graph()
    snapshot = json.loads(json.dumps(g))
    g = attach_discovery(g, [parse_ont_status(status_table(), PON)])
    assert g != snapshot
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is True
    assert node_key("ont", ONT) not in manifest["nodes"]
    # The detached data is not destroyed, nor are other scopes' edges removed.
    assert node_key("ont", ONT) in {n["key"] for n in g["nodes"]}
    assert any(e["source"] == node_key("ont", ONT) for e in g["edges"])


def test_incremental_evidence_is_preserved_and_new_children_have_edges():
    g = build_graph({"pon_interfaces": [{"name": PON}]}, "M")
    g = attach_discovery(g, [parse_ont_status(status_table(ONT), PON)])
    g = attach_discovery(g, [parse_ont_slots(slot_config(SLOT), ONT)])
    assert len(g["discovery"]) == 2
    assert {"source": node_key("pon", PON), "relation": "contains", "target": node_key("ont", ONT)} in g["edges"]
    assert {"source": node_key("ont", ONT), "relation": "contains", "target": node_key("ont_slot", SLOT)} in g["edges"]
    manifest = coverage(g, "pon", PON)
    assert node_key("ont_slot", SLOT) in manifest["nodes"]
    assert any(m["parent"] == node_key("ont_slot", SLOT) for m in manifest["missing"])


def test_unordered_batch_handles_children_discovered_in_the_same_batch():
    g = build_graph({"pon_interfaces": [{"name": PON}]}, "M")
    g = attach_discovery(g, [parse_ont_slots(slot_config(SLOT), ONT), parse_ont_status(status_table(ONT), PON)])
    assert len(g["discovery"]) == 2


def test_stale_future_and_previous_job_evidence_never_certify_freshness():
    stamp = "2026-11-20T10:00:00Z"
    g = attach_discovery(graph(), [dict(parse_ont_status(status_table(), PON), collected_at=stamp)])
    assert coverage(g, "pon", PON, now="2026-11-20T10:01:00Z")["complete"] is True
    assert coverage(g, "pon", PON, now="2026-11-20T10:10:00Z")["complete"] is False
    assert coverage(g, "pon", PON, now="2026-11-20T09:00:00Z")["complete"] is False
    assert coverage(g, "pon", PON, now="2026-11-20T10:01:00Z", collected_since="2026-11-20T10:00:30Z")["complete"] is False


def test_discovery_record_cannot_fake_source_or_timestamp():
    item = parse_ont_status(status_table(), PON)
    for mutation in ({"command": "show something else"}, {"read_scope": "scoped"}, {"collected_at": "yesterday"},
                     {"collected_at": "2026-11-20T10:00:00"}, {"status": "maybe"}):
        with pytest.raises(ValueError):
            attach_discovery(graph(), [dict(item, **mutation)])


@pytest.mark.parametrize("output", ["configure equipment shelf", "configure equipment slot", "configure equipment applique"])
def test_incomplete_equipment_identity_cannot_confirm_absence(output):
    kind = output.split()[-1]
    child_kind = {"shelf": "shelf", "slot": "card", "applique": "applique"}[kind]
    parent_kind, identity = ("rack", "1") if child_kind == "shelf" else ("msan", "")
    with pytest.raises(UnknownIdentity):
        enumerate_children(parent_kind, identity, child_kind, flat(output))


# --- Channel pairs, transceiver inventory and UNI VLAN ports -------------------

UNI = SLOT + "/1"


def transceiver_table(*identities):
    # Format live-verified on ISAM-LAB-01 (header, index column, footer).
    lines = [
        "====================================================================================================",
        "transceiver-inventory table",
        "====================================================================================================",
        "index                 |inventory-status  |nokia-part-num|tx-wavelength|fiber-type   |rssi-sfptype   ",
        "----------------------+------------------+--------------+-------------+-------------+---------------",
    ]
    for identity in identities:
        lines.append("%-22s cage-empty         not-available  not-available not-available not-available  " % identity)
    lines.append("----------------------------------------------------------------------------------------------------")
    lines.append("transceiver-inventory count : %d" % len(identities))
    lines.append("====================================================================================================")
    return "\n".join(lines)


def test_channel_pair_enumeration_filters_family_source_by_card():
    cfg = ("configure channel-pair profiles wavelength-prof 1 name x upstream-channel-id 1 downstream-channel-id 1\n"
           "configure channel-pair interface 1/1/9/1 label pair-one\n"
           "configure channel-pair interface 1/1/9/2 label pair-two\n"
           "configure channel-pair interface 1/1/10/1 label other-card\n")
    item = enumerate_children("card", "lt:1/1/9", "channel_pair", flat(cfg))
    assert item["status"] == "ok" and item["read_scope"] == "family"
    assert item["children"] == ["1/1/9/1", "1/1/9/2"]
    assert item["command"] == "info configure channel-pair interface flat"


def test_transceiver_inventory_filters_by_card_and_applique():
    table = transceiver_table("lt:1/1/8:sfp:1", "lt:1/1/8:sfp:2", "lt:1/1/6:qsfp:1",
                              "nt-a:xfp:1", "nt-b:xfp:1", "ntio-1:sfp:6")
    item = enumerate_children("card", "lt:1/1/8", "transceiver", table)
    assert item["status"] == "ok" and item["read_scope"] == "device"
    assert item["children"] == ["lt:1/1/8:sfp:1", "lt:1/1/8:sfp:2"]
    assert enumerate_children("card", "nt-a", "transceiver", table)["children"] == ["nt-a:xfp:1"]
    assert enumerate_children("applique", "ntio-1", "transceiver", table)["children"] == ["ntio-1:sfp:6"]
    assert enumerate_children("card", "lt:1/1/2", "transceiver", table)["children"] == []


def test_empty_transceiver_inventory_confirms_absence():
    item = enumerate_children("card", "lt:1/1/8", "transceiver", transceiver_table())
    assert item["status"] == "ok" and item["children"] == []


@pytest.mark.parametrize("mutation", ["missing_footer", "wrong_count", "no_header", "undecodable_row"])
def test_transceiver_inventory_fail_closed(mutation):
    table = transceiver_table("lt:1/1/8:sfp:1")
    if mutation == "missing_footer":
        table = "\n".join(line for line in table.splitlines() if "count :" not in line)
    elif mutation == "wrong_count":
        table = table.replace("transceiver-inventory count : 1", "transceiver-inventory count : 2")
    elif mutation == "no_header":
        table = "garbled response"
    else:
        table = transceiver_table("lt:1/1/8:sfp:1", "nt:sfp:1")
    with pytest.raises(UnknownIdentity):
        enumerate_children("card", "lt:1/1/8", "transceiver", table)


def bridge_config(port, *vlans):
    """A UNI bridge port's 'flat detail' reply (format live, ISAM-LAB-01 2026-11-28)."""
    lines = ["configure bridge port %s no default-priority no mac-learn-off max-unicast-mac 5" % port,
             "configure bridge port %s vlan-tpid0 0 no tpid" % port]
    lines += ["configure bridge port %s vlan-id %s tag single-tagged no qos" % (port, vlan) for vlan in vlans]
    return flat(*lines)


def test_a_uni_bridge_port_and_its_vlan_ports_come_from_its_own_scoped_read():
    reply = bridge_config(UNI, "10", "99", "stacked:100:200")
    item = enumerate_children("uni", UNI, "bridge_port", reply)
    assert item["status"] == "ok" and item["read_scope"] == "scoped"
    assert item["command"] == "info configure bridge port %s flat detail" % UNI
    assert item["children"] == [("uni", UNI)]
    vlans = enumerate_children("bridge_port", ("uni", UNI), "vlan_port", reply)
    assert vlans["read_scope"] == "scoped" and vlans["command"] == item["command"]
    assert vlans["children"] == [("uni", UNI, "10"), ("uni", UNI, "99"), ("uni", UNI, "stacked:100:200")]
    # header only: no bridge port, no VLAN ports (flat detail prints every existing instance)
    assert enumerate_children("uni", UNI, "bridge_port", flat())["children"] == []
    assert enumerate_children("bridge_port", ("uni", UNI), "vlan_port", flat())["children"] == []


def test_the_scoped_bridge_read_drops_the_wrapped_command_echo():
    # live reply shape (ISAM-LAB-01 2026-11-28): the echo wraps mid-word
    command = "info configure bridge port %s flat detail" % UNI
    reply = "\n".join([command[:-5], command[-5:], bridge_config(UNI, "10", "99")])
    assert enumerate_children("uni", UNI, "bridge_port", reply)["children"] == [("uni", UNI)]
    assert enumerate_children("bridge_port", ("uni", UNI), "vlan_port", reply)["children"] == [
        ("uni", UNI, "10"), ("uni", UNI, "99")]
    # an echo of another command is not stripped and fails closed
    other = "\n".join(["info configure bridge port 1/1/5/1/1/1/2 flat detail", bridge_config(UNI, "10")])
    with pytest.raises(UnknownIdentity):
        enumerate_children("uni", UNI, "bridge_port", other)


@pytest.mark.parametrize("reply", [
    "configure bridge port %s max-unicast-mac 5" % UNI,                       # no terminator: may be truncated
    "",                                                                         # blank
    None,
])
def test_the_scoped_bridge_read_fails_closed_on_incomplete_replies(reply):
    with pytest.raises(UnknownIdentity):
        enumerate_children("uni", UNI, "bridge_port", reply)


def test_the_scoped_bridge_read_fails_closed_on_other_lines_and_bad_vlans():
    with pytest.raises(UnknownIdentity):
        enumerate_children("uni", UNI, "bridge_port", flat("configure bridge port 1/1/5/1/1/1/2 max-unicast-mac 5"))
    with pytest.raises(UnknownIdentity):
        enumerate_children("bridge_port", ("uni", UNI), "vlan_port", flat("configure bridge port %s vlan-id x9" % UNI))


def test_only_unambiguous_parents_use_the_scoped_source():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import adapter_for
    assert adapter_for("uni", "bridge_port", UNI)["read_scope"] == "scoped"
    assert adapter_for("bridge_port", "vlan_port", ("uni", UNI))["read_scope"] == "scoped"
    assert adapter_for("bridge_port", "vlan_port", "uni:%s" % UNI)["read_scope"] == "scoped"
    for kind, identity in (("lag", "1/1/8/1"), ("xdsl_line", "1/1/3/1"), ("ethernet_port", "1/1/8/1")):
        assert adapter_for(kind, "bridge_port", identity)["command"] == "show interface stack"
        assert adapter_for("bridge_port", "vlan_port", (kind, identity))["command"] == "show interface stack"
    # without the identity, the declared (device-wide) source, as before
    assert adapter_for("uni", "bridge_port")["command"] == "show interface stack"


def stack_table(*pairs):
    # Format live-verified on ISAM-LAB-01 (header, higher/lower columns,
    # "stack count : N" footer).
    lines = [
        "===============================================================================================",
        "stack table",
        "===============================================================================================",
        "higher                                         |lower                                          ",
        "-----------------------------------------------+-----------------------------------------------",
    ]
    for higher, lower in pairs:
        lines.append("%-47s %-47s" % (higher, lower))
    lines.append("-----------------------------------------------------------------------------------------------")
    lines.append("stack count : %d" % len(pairs))
    lines.append("===============================================================================================")
    return "\n".join(lines)


def edge_exists(g, source, relation, target):
    return {"source": node_key(*source), "relation": relation, "target": node_key(*target)} in g["edges"]


def test_bridge_port_enumeration_uses_the_typed_stack_lower_interface():
    table = stack_table(
        ("bridge-port:%s" % UNI, "uni:%s" % UNI),
        ("bridge-port:1/1/8/1", "la-group:1/1/8/1"),
        ("bridge-port:1/1/3/1", "ethernet-line:1/1/3/1"),
        ("vlan-port:%s:99" % UNI, "bridge-port:%s" % UNI),
        ("la-group:1/1/8/1", "ethernet-line:1/1/8/1"),
    )
    item = enumerate_children("lag", "1/1/8/1", "bridge_port", table)
    assert item["status"] == "ok" and item["read_scope"] == "device"
    assert item["children"] == [("lag", "1/1/8/1")]
    assert item["command"] == "show interface stack"
    # An xDSL line's bridge port stacks on its ethernet-line (EFM) facet.
    assert enumerate_children("xdsl_line", "1/1/3/1", "bridge_port", table)["children"] == [("xdsl_line", "1/1/3/1")]
    assert enumerate_children("ethernet_port", "1/1/8/1", "bridge_port", table)["children"] == []
    json.dumps(item)


def test_vlan_port_enumeration_filters_stack_by_bridge_port():
    table = stack_table(
        ("vlan-port:%s:99" % UNI, "bridge-port:%s" % UNI),
        ("vlan-port:%s:100" % UNI, "bridge-port:%s" % UNI),
        ("vlan-port:%s:stacked:100:200" % UNI, "bridge-port:%s" % UNI),
        ("vlan-port:1/1/8/1:20", "bridge-port:1/1/8/1"),
    )
    # A bridge port on a line or LAG keeps the stack (a bare address names several kinds).
    lag_item = enumerate_children("bridge_port", ("lag", "1/1/8/1"), "vlan_port", table)
    assert lag_item["status"] == "ok" and lag_item["read_scope"] == "device"
    assert lag_item["children"] == [("lag", "1/1/8/1", "20")]
    assert lag_item["parent"] == node_key("bridge_port", ("lag", "1/1/8/1"))


def test_empty_stack_confirms_absence_and_round_trips():
    empty = stack_table()
    assert enumerate_children("lag", "1/1/8/1", "bridge_port", empty)["children"] == []
    assert enumerate_children("bridge_port", ("lag", "1/1/8/1"), "vlan_port", empty)["children"] == []
    g = build_graph({"equipment_onts": {"interfaces": [{"ont_idx": ONT}], "slots": [{"ont_slot_idx": SLOT}]},
                     "ethernet_onts": [{"uni_idx": UNI}], "pon_interfaces": [{"name": PON}]}, "M")
    reply = bridge_config(UNI, "99")
    results = [enumerate_children("uni", UNI, "bridge_port", reply),
               enumerate_children("bridge_port", ("uni", UNI), "vlan_port", reply)]
    g = attach_discovery(g, [json.loads(json.dumps(r)) for r in results])
    assert edge_exists(g, ("uni", UNI), "contains", ("bridge_port", ("uni", UNI)))
    assert edge_exists(g, ("bridge_port", ("uni", UNI)), "contains", ("vlan_port", ("uni", UNI, "99")))


@pytest.mark.parametrize("mutation", ["missing_footer", "wrong_count", "no_header", "bridge_address_mismatch",
                                      "vlan_address_mismatch", "bad_vlan"])
def test_stack_source_fail_closed(mutation):
    if mutation == "missing_footer":
        table = "\n".join(l for l in stack_table(("bridge-port:%s" % UNI, "uni:%s" % UNI)).splitlines()
                          if "count :" not in l)
        relation = ("uni", UNI, "bridge_port")
    elif mutation == "wrong_count":
        table = stack_table(("bridge-port:%s" % UNI, "uni:%s" % UNI)).replace("stack count : 1", "stack count : 2")
        relation = ("uni", UNI, "bridge_port")
    elif mutation == "no_header":
        table = "garbled response"
        relation = ("uni", UNI, "bridge_port")
    elif mutation == "bridge_address_mismatch":
        table = stack_table(("bridge-port:1/1/8/2", "la-group:1/1/8/1"))
        relation = ("lag", "1/1/8/1", "bridge_port")
    elif mutation == "vlan_address_mismatch":
        table = stack_table(("vlan-port:1/1/8/2:99", "bridge-port:1/1/8/1"))
        relation = ("bridge_port", ("lag", "1/1/8/1"), "vlan_port")
    else:
        table = stack_table(("vlan-port:%s:4095" % UNI, "bridge-port:%s" % UNI))
        relation = ("bridge_port", ("uni", UNI), "vlan_port")
    with pytest.raises(UnknownIdentity):
        enumerate_children(*relation, table)


def test_bonding_groups_have_no_bridge_ports_and_vlan_ports_need_a_bridge_parent():
    # Live stack evidence: bonding lowers are no-interface; VLAN ports are not
    # direct children of the port any more.
    with pytest.raises(UnknownIdentity):
        enumerate_children("bonding_group", "1/1/3/1", "bridge_port", "")
    with pytest.raises(UnknownIdentity):
        enumerate_children("uni", UNI, "vlan_port", "")


def test_uni_subtree_coverage_includes_bridge_and_vlan_port_relations():
    g = build_graph({"equipment_onts": {"interfaces": [{"ont_idx": ONT}], "slots": [{"ont_slot_idx": SLOT}]},
                     "ethernet_onts": [{"uni_idx": UNI}], "pon_interfaces": [{"name": PON}]}, "M")
    g = attach_discovery(g, [
        parse_ont_status(status_table(ONT), PON),
        parse_ont_slots(slot_config(SLOT), ONT),
        enumerate_children("ont_slot", SLOT, "uni", flat("configure ethernet ont %s admin-state up" % UNI)),
    ])
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is False
    assert any(m["parent"] == node_key("uni", UNI) and m["child_kind"] == "bridge_port" for m in manifest["missing"])
    reply = bridge_config(UNI, "99")
    g = attach_discovery(g, [enumerate_children("uni", UNI, "bridge_port", reply),
                             enumerate_children("bridge_port", ("uni", UNI), "vlan_port", reply)])
    manifest = coverage(g, "pon", PON)
    assert manifest["complete"] is True
    assert node_key("vlan_port", ("uni", UNI, "99")) in manifest["nodes"]


def test_coverage_flags_documented_only_adapters_without_blocking():
    g = build_graph({"isam_equipment": {"slots": [{"id": "lt:1/1/2"}]}}, "M")
    manifest = coverage(g, "card", "lt:1/1/2")
    # channel-pair is implemented but documented-only; it is flagged, and the
    # rest of the card relations are live-verified.
    doc = {(d["parent"], d["child_kind"]) for d in manifest["documented_only"]}
    assert (node_key("card", "lt:1/1/2"), "channel_pair") in doc
    assert all(d["child_kind"] == "channel_pair" for d in manifest["documented_only"])
    # The flag is informational: it does not by itself make coverage incomplete.
    assert manifest["complete"] is False  # still false because reads are missing


# --- Flat replies must be complete --------------------------------------------

# Card -> cage is a flat-configuration source (card ports come from the port table).
CAGE_LINES = ["configure interface cage lt:1/1/5:cage:%d operational-mode gpon" % n for n in range(1, 9)]


@pytest.mark.parametrize("output", [
    "\n".join(CAGE_LINES[:3]),                          # truncated after 3 of 8 lines
    "\n".join(CAGE_LINES),                              # every line but no terminator
    "# comment only",
    'echo "interface"',
    TERMINATOR + "\n" + "\n".join(CAGE_LINES[:3]),     # header delimiter, body cut short
    "#-----",                                           # too short to be the delimiter
])
def test_flat_reply_without_terminal_delimiter_is_not_ok(output):
    with pytest.raises(UnknownIdentity, match="terminal delimiter"):
        enumerate_children("card", "lt:1/1/5", "cage", output)


def test_flat_reply_with_terminal_delimiter_enumerates_every_line():
    item = enumerate_children("card", "lt:1/1/5", "cage", flat(*CAGE_LINES) + "\n\n")
    assert item["status"] == "ok" and len(item["children"]) == 8


def test_ont_slot_reply_without_terminal_delimiter_cannot_confirm_absence():
    with pytest.raises(UnknownIdentity, match="terminal delimiter"):
        parse_ont_slots("configure equipment ont interface %s desc1 x" % ONT, ONT)
    with pytest.raises(UnknownIdentity, match="terminal delimiter"):
        parse_ont_slots("\n".join(slot_config(SLOT).splitlines()[:-1]), ONT)
    assert parse_ont_slots(flat("configure equipment ont interface %s desc1 x" % ONT), ONT)["children"] == []


def test_equipment_racks_require_the_terminal_delimiter():
    with pytest.raises(UnknownIdentity, match="terminal delimiter"):
        enumerate_children("msan", "", "rack", "configure equipment shelf 1/1 planned-type nfxs-b")


def _card_graph(card, entries):
    return build_graph({"isam_equipment": {"slots": [{"id": card, "planned_type": "x"}]}, "interfaces": entries}, "M")


def test_discovered_ports_resolve_configuration_whose_owner_configuration_alone_cannot_name():
    # A DSL line whose only entry is its EFM facet's admin-up (32 of 48 NDLT-F lines on
    # production MSAN A): configuration alone cannot tell an xDSL line from an Ethernet port.
    g = _card_graph("lt:1/1/3", [{"name": "ethernet-line:1/1/3/2", "admin_up": True}])
    facet = node_key("configuration", ("interfaces", "config", "ethernet-line:1/1/3/2"))
    assert [gap["reason"] for gap in g["gaps"] if gap.get("node") == facet] == ["unknown_owner"]
    table = port_table(DSL_AND_PON + ["xdsl-line:1/1/3/2", "ethernet-line:1/1/3/2"])
    g = attach_discovery(g, [enumerate_children("card", "lt:1/1/3", "xdsl_line", table)])
    assert {"source": facet, "relation": "configures", "target": node_key("xdsl_line", "1/1/3/2")} in g["edges"]
    assert not [gap for gap in g["gaps"] if gap.get("node") == facet]


def test_only_fresh_discovery_resolves_an_owner():
    # A stale stored result (an earlier batch) is not evidence that the object still
    # exists; the 'configures' edge would be permanent. Same rule as coverage().
    g = _card_graph("lt:1/1/3", [{"name": "ethernet-line:1/1/3/2", "admin_up": True}])
    facet = node_key("configuration", ("interfaces", "config", "ethernet-line:1/1/3/2"))
    table = port_table(DSL_AND_PON + ["xdsl-line:1/1/3/2", "ethernet-line:1/1/3/2"])
    stale = dict(enumerate_children("card", "lt:1/1/3", "xdsl_line", table), collected_at="2026-11-20T10:00:00Z")
    g = attach_discovery(g, [stale], now="2026-11-20T10:10:00Z")
    assert not [e for e in g["edges"] if e["source"] == facet and e["relation"] == "configures"]
    assert [gap["reason"] for gap in g["gaps"] if gap.get("node") == facet] == ["unknown_owner"]
    # A later batch with another fresh relation does not revive the stale result.
    other = dict(enumerate_children("card", "lt:1/1/3", "bonding_group", port_table(DSL_AND_PON)),
                 collected_at="2026-11-20T10:20:00Z")
    g = attach_discovery(g, [other], now="2026-11-20T10:20:30Z")
    assert not [e for e in g["edges"] if e["source"] == facet and e["relation"] == "configures"]
    # collected_since excludes a result collected before it, even within the maximum age.
    fresh = dict(stale, collected_at="2026-11-20T10:30:00Z")
    held = attach_discovery(g, [fresh], now="2026-11-20T10:30:10Z", collected_since="2026-11-20T10:30:05Z")
    assert not [e for e in held["edges"] if e["source"] == facet and e["relation"] == "configures"]
    g = attach_discovery(g, [fresh], now="2026-11-20T10:30:10Z")
    assert {"source": facet, "relation": "configures", "target": node_key("xdsl_line", "1/1/3/2")} in g["edges"]
    assert not [gap for gap in g["gaps"] if gap.get("node") == facet]


def test_on_an_ethernet_card_the_same_entry_belongs_to_the_ethernet_port():
    g = _card_graph("lt:1/1/8", [{"name": "ethernet-line:1/1/8/1", "admin_up": True}])
    g = attach_discovery(g, [enumerate_children("card", "lt:1/1/8", "ethernet_port", port_table(DSL_AND_PON))])
    facet = node_key("configuration", ("interfaces", "config", "ethernet-line:1/1/8/1"))
    assert {"source": facet, "relation": "configures", "target": node_key("ethernet_port", "1/1/8/1")} in g["edges"]


def test_a_bare_index_two_discovered_objects_share_stays_ambiguous():
    g = build_graph({"isam_equipment": {"slots": [{"id": "lt:1/1/3", "planned_type": "x"}]},
                     "efm_oam_interface": [{"name": "1/1/3/1", "admin_up": True}]}, "M")
    table = port_table(DSL_AND_PON)
    g = attach_discovery(g, [enumerate_children("card", "lt:1/1/3", "xdsl_line", table),
                             enumerate_children("card", "lt:1/1/3", "bonding_group", table)])
    node = node_key("configuration", ("efm_oam_interface", "config", "1/1/3/1"))
    assert [gap["reason"] for gap in g["gaps"] if gap.get("node") == node] in (["unknown_owner"], ["ambiguous_owner"])
    assert not [e for e in g["edges"] if e["source"] == node and e["relation"] == "configures"]


def test_many_uni_parents_use_the_device_stack_and_both_sources_attach():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SCOPED_MAX_PARENTS
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.source_reads import (
        prepare, scoped_allowed)
    few = [("uni", "1/1/5/1/%d/1/1" % n, "bridge_port") for n in range(1, SCOPED_MAX_PARENTS + 1)]
    assert scoped_allowed(few)
    many = few + [("uni", "1/1/5/2/1/1/1", "bridge_port")]
    assert not scoped_allowed(many)
    # VLAN-port requests of the same bridge ports count once per UNI address
    assert scoped_allowed(few + [("bridge_port", ("uni", i), "vlan_port") for _k, i, _c in few])
    assert prepare("uni", UNI, "bridge_port", scoped=False)[3]["command"] == "show interface stack"
    # a stack-based result for a UNI still attaches to the graph (both sources are declared)
    g = build_graph({"equipment_onts": {"interfaces": [{"ont_idx": ONT}], "slots": [{"ont_slot_idx": SLOT}]},
                     "ethernet_onts": [{"uni_idx": UNI}], "pon_interfaces": [{"name": PON}]}, "M")
    table = stack_table(("bridge-port:%s" % UNI, "uni:%s" % UNI), ("vlan-port:%s:99" % UNI, "bridge-port:%s" % UNI))
    results = [enumerate_children("uni", UNI, "bridge_port", table, scoped=False),
               enumerate_children("bridge_port", ("uni", UNI), "vlan_port", table, scoped=False)]
    assert results[0]["read_scope"] == "device"
    g = attach_discovery(g, [json.loads(json.dumps(r)) for r in results])
    assert edge_exists(g, ("bridge_port", ("uni", UNI)), "contains", ("vlan_port", ("uni", UNI, "99")))


def test_scoped_reads_map_device_answers_and_share_one_reply():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.source_reads import (
        enumerate_request, prepare, read_scoped)

    class Conn(object):
        def __init__(self, answer):
            self.answer, self.sent = answer, []

        def get(self, command):
            self.sent.append(command)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    command = "info configure bridge port %s flat detail" % UNI
    assert read_scoped(Conn("\nError : instance does not exist\n"), command) == ("", "none")
    assert read_scoped(Conn(Exception("Error : instance does not exist")), command) == ("", "none")
    assert read_scoped(Conn("Error : specified lower-interface does not exist"), command) == ("", "dependency")
    assert read_scoped(Conn(Exception("Error : specified lower-interface does not exist")), command)[1] == "dependency"
    assert read_scoped(Conn("invalid token"), command)[1] == "unsupported"
    with pytest.raises(Exception):
        read_scoped(Conn(Exception("connection lost")), command)
    # one device read serves the bridge port and its VLAN ports
    conn, sources = Conn(bridge_config(UNI, "99")), {}
    bridge = enumerate_request(sources, lambda: conn, prepare("uni", UNI, "bridge_port"), False)
    vlans = enumerate_request(sources, lambda: conn, prepare("bridge_port", ("uni", UNI), "vlan_port"), False)
    assert conn.sent == [command]
    assert bridge["children"] == [("uni", UNI)] and vlans["children"] == [("uni", UNI, "99")]
    # a missing UNI is not 'no bridge port'
    missing = enumerate_request({}, lambda: Conn("Error : specified lower-interface does not exist"),
                                prepare("uni", UNI, "bridge_port"), False)
    assert missing["status"] != "ok" and missing["children"] == []


def test_an_alarm_message_after_the_status_table_is_not_a_row():
    # The device prints asynchronous alarms into a reply (ISAM-HOST-01, after the footer).
    table = status_table(ONT) + "\n\n26/11/29 19:05:00 major alarm occurred for ont 1/1/7/15/14 (service affecting)\n"
    assert parse_ont_status(table, PON)["children"] == [ONT]
    inside = status_table(ONT).replace("-" * 110 + "\npon count", "26/11/29 19:05:00 major alarm occurred for ont 1/1/7/15/14\n"
                                       + "-" * 110 + "\npon count", 1)
    with pytest.raises(UnknownIdentity):
        parse_ont_status(inside, PON)
