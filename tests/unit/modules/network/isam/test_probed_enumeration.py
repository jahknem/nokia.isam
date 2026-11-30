"""Probed enumeration, wired: result contract, attach, the round plan, the runs.

Design: docs/probed-enumeration.md. The pure parts (rules, reply classification) are in
test_probes.py.
"""
import pytest
from ansible.module_utils.connection import ConnectionError

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import discovery, source_reads
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import (
    attach_discovery,
    coverage,
    result,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.graph import build_graph, node_key
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity

from .module_runner import run_module
from .test_probes import port_table

CARD = "lt:1/1/5"
PONS = ["1/1/5/%d" % n for n in range(1, 17)]
SLOT = "1/1/5/1/3/1"
PON_TEMPLATE = "show interface port pon:%s"


def probed_ok(children=PONS, **extra):
    return result("card", CARD, "pon", "ok", children, command=PON_TEMPLATE, read_scope="probed", bound="rule",
                  **extra)


class Device(object):
    """Answers by exact command, else by the longest matching prefix, else raises."""

    def __init__(self, replies):
        self.replies, self.sent = replies, []

    def get(self, command):
        self.sent.append(command)
        answer = self.replies.get(command)
        if answer is None:
            prefixes = [p for p in self.replies if command.startswith(p)]
            answer = self.replies[max(prefixes, key=len)] if prefixes else ConnectionError("unexpected " + command)
        if isinstance(answer, Exception):
            raise answer
        return answer


def every_pon(**override):
    replies = dict((PON_TEMPLATE % pon, port_table("pon:" + pon)) for pon in PONS)
    replies.update(override)
    return Device(replies)


# --- result contract --------------------------------------------------------------------------

def test_a_record_without_probing_is_version_1_with_exactly_todays_fields():
    item = result("card", CARD, "pon", "ok", PONS, command="show interface port", read_scope="device")
    assert item["discovery_version"] == 1
    assert sorted(item) == sorted(["schema_version", "discovery_version", "parent", "child_kind", "status",
                                   "children", "command", "read_scope", "collected_at", "error", "source"])


def test_a_probed_record_is_version_2_and_rule_bound():
    item = probed_ok()
    assert (item["discovery_version"], item["read_scope"], item["bound"]) == (2, "probed", "rule")


@pytest.mark.parametrize("kwargs", [
    dict(status="ok", read_scope="probed"),                         # probed without bound
    dict(status="ok", read_scope="device", bound="rule"),           # bound without probing
    dict(status="ok", read_scope="probed", bound="rule", unconfirmed=["1/1/5/1"]),
    dict(status="error", read_scope="device", error="x", unconfirmed=["1/1/5/1"]),
    dict(status="ok", read_scope="device", rule_drift={"expected": 16}),
])
def test_inconsistent_records_are_refused(kwargs):
    status = kwargs.pop("status")
    children = PONS if status == "ok" else []
    with pytest.raises(ValueError):
        result("card", CARD, "pon", status, children, command=PON_TEMPLATE, **kwargs)


def test_a_failed_probed_record_names_the_unconfirmed_children_and_no_children():
    item = result("card", CARD, "pon", "error", command=PON_TEMPLATE, read_scope="probed",
                  error="expected_child_missing", unconfirmed=["1/1/5/9"])
    assert item["children"] == [] and item["unconfirmed"] == ["1/1/5/9"] and item["discovery_version"] == 2


# --- attach and coverage ----------------------------------------------------------------------

def card_graph():
    return build_graph({"isam_equipment": {"slots": [{"id": CARD}]}}, "M")


def test_a_probed_record_attaches_and_coverage_names_its_bound():
    graph = attach_discovery(card_graph(), [probed_ok()])
    assert node_key("pon", "1/1/5/16") in {n["key"] for n in graph["nodes"]}
    stored = next(d for d in graph["discovery"] if d["child_kind"] == "pon")
    assert stored["bound"] == "rule" and stored["discovery_version"] == 2
    entry = next(e for e in coverage(graph, "card", CARD)["ok"] if e["child_kind"] == "pon")
    assert (entry["read_scope"], entry["bound"]) == ("probed", "rule")


def test_a_forged_probed_record_is_refused():
    with pytest.raises(UnknownIdentity):
        result("card", CARD, "pon", "ok", ["1/1/6/1"], command=PON_TEMPLATE, read_scope="probed", bound="rule")
    for mutation in ({"discovery_version": 1}, {"command": "show interface port xdsl-line:%s"}):
        with pytest.raises(ValueError):
            attach_discovery(card_graph(), [dict(probed_ok(), **mutation)])


def test_a_version_1_record_with_rule_drift_attaches_and_keeps_it():
    item = result("card", CARD, "pon", "ok", PONS[:15], command="show interface port", read_scope="device",
                  rule_drift={"expected": 16, "found": 15})
    stored = next(d for d in attach_discovery(card_graph(), [item])["discovery"] if d["child_kind"] == "pon")
    assert stored["rule_drift"] == {"expected": 16, "found": 15} and stored["discovery_version"] == 1


# --- probing one relation ---------------------------------------------------------------------

def probe(device, rule=PONS, fallback=False, allow_broad_read=True, sources=None):
    request = source_reads.prepare("card", CARD, "pon", rule=rule, probe=True, fallback=fallback)
    return source_reads.enumerate_request({} if sources is None else sources, lambda: device, request,
                                          allow_broad_read)


def test_every_expected_child_confirmed_is_ok_with_one_read_each():
    device = every_pon()
    item = probe(device)
    assert item["status"] == "ok" and item["children"] == sorted(PONS) and item["read_scope"] == "probed"
    assert sorted(device.sent) == sorted(PON_TEMPLATE % pon for pon in PONS)


@pytest.mark.parametrize("answer", ["Error : The specified instance does not exist", "invalid token",
                                    ConnectionError("invalid token"), port_table()])
def test_one_child_not_confirmed_is_an_error_never_fewer_children(answer):
    item = probe(every_pon(**{PON_TEMPLATE % "1/1/5/9": answer}))
    assert (item["status"], item["error"], item["unconfirmed"], item["children"]) == (
        "error", "expected_child_missing", ["1/1/5/9"], [])


def test_a_transport_error_or_an_unknown_reply_is_an_error_of_its_own():
    item = probe(every_pon(**{PON_TEMPLATE % "1/1/5/9": ConnectionError("connection reset")}))
    assert item["status"] == "error" and item["error"].startswith("connection_error")
    item = probe(every_pon(**{PON_TEMPLATE % "1/1/5/9": "garbled"}))
    assert (item["status"], item["error"]) == ("error", "source_not_understood")


def test_auto_reads_the_whole_source_after_an_unconfirmed_child_and_records_that_read():
    table = discovery_port_table(PONS[:15])
    device = every_pon(**{PON_TEMPLATE % "1/1/5/16": "invalid token", "show interface port": table})
    item = probe(device, fallback=True)
    assert item["status"] == "ok" and item["read_scope"] == "device" and item["command"] == "show interface port"
    assert item["children"] == sorted(PONS[:15]) and item["discovery_version"] == 1
    assert item["rule_drift"] == {"expected": 16, "found": 15}


def test_auto_without_broad_permission_keeps_the_probed_error():
    device = every_pon(**{PON_TEMPLATE % "1/1/5/16": "invalid token"})
    item = probe(device, fallback=True, allow_broad_read=False)
    assert (item["status"], item["error"], item["unconfirmed"]) == ("error", "expected_child_missing", ["1/1/5/16"])
    assert "show interface port" not in device.sent


def test_a_whole_source_read_with_a_rule_reports_drift_only_when_they_differ():
    sources = {}
    request = source_reads.prepare("card", CARD, "pon", rule=PONS)
    item = source_reads.enumerate_request(sources, lambda: Device({"show interface port": discovery_port_table(PONS)}),
                                          request, True)
    assert "rule_drift" not in item and item["discovery_version"] == 1


def discovery_port_table(pons):
    from .test_topology_discovery import port_table as table
    return table(["pon:" + pon for pon in pons])


# --- the round plan ---------------------------------------------------------------------------

def rules_of(mapping):
    return lambda kind, identity, child_kind: mapping.get((kind, identity, child_kind))


def test_source_mode_probes_nothing_and_decides_scoped_reads_as_before():
    triples = [("card", CARD, "pon")] + [("uni", SLOT + "/%d" % n, "bridge_port") for n in range(1, 3)]
    scoped, rules, probed = source_reads.plan_round(triples, {}, "source", rules_of({("card", CARD, "pon"): PONS}))
    assert scoped is source_reads.scoped_allowed(triples) and not probed and rules == {("card", CARD, "pon"): PONS}


def test_the_budget_counts_scoped_reads_first_then_the_smallest_probed_relations():
    unis = [("uni", "1/1/5/1/%d/1/1" % n, "bridge_port") for n in range(1, 31)]  # 30 scoped reads
    cards = [("card", "lt:1/1/%d" % c, "pon") for c in (5, 6, 7)]                # 16 probes each
    rule = dict((t, ["%s/%d" % (t[1][3:], n) for n in range(1, 17)]) for t in cards)
    scoped, _rules, probed = source_reads.plan_round(unis + cards, {}, "probed", rules_of(rule))
    # 64 - 30 = 34 reads: the three cards' 48 probes share one port table and do not fit,
    # so the table is read once for all of them (never two probed and one from the table).
    assert scoped and probed == set()
    _scoped, _rules, probed = source_reads.plan_round(unis[:10] + cards, {}, "probed", rules_of(rule))
    assert probed == {source_reads._key(t) for t in cards}  # 64 - 10 = 54 >= 48


def test_a_whole_source_already_read_this_run_is_reused_not_probed():
    sources = {"show interface port": ("table", "ok", "2026-11-29T00:00:00Z")}
    _scoped, _rules, probed = source_reads.plan_round([("card", CARD, "pon")], sources, "auto",
                                                      rules_of({("card", CARD, "pon"): PONS}))
    assert not probed


def test_the_slot_line_comes_from_the_run_or_a_slot_probe_and_never_in_source_mode():
    node = "info configure equipment ont slot flat detail"
    line = "configure equipment ont slot %s planned-card-type ethernet plndnumdataports 2\n#------" % SLOT
    sources = {node: (line, "ok", "2026-11-29T00:00:00Z")}
    rule_for = source_reads.rule_reader(sources, lambda: Device({}), "source", {})
    assert rule_for("ont_slot", SLOT, "uni") == [SLOT + "/1", SLOT + "/2"]
    device = Device({source_reads.SLOT_LINE_COMMAND % SLOT: line})
    assert source_reads.rule_reader({}, lambda: device, "source", {})("ont_slot", SLOT, "uni") is None
    assert device.sent == []
    assert source_reads.rule_reader({}, lambda: device, "probed", {})("ont_slot", SLOT, "uni") == [
        SLOT + "/1", SLOT + "/2"]
    missing = Device({source_reads.SLOT_LINE_COMMAND % SLOT: "Error : instance does not exist"})
    assert source_reads.rule_reader({}, lambda: missing, "probed", {})("ont_slot", SLOT, "uni") is None


def test_the_card_rule_needs_the_planned_type():
    rule_for = source_reads.rule_reader({}, lambda: Device({}), "probed", {CARD: "fglt-b"})
    assert rule_for("card", CARD, "pon") == PONS
    assert source_reads.rule_reader({}, lambda: Device({}), "probed", {})("card", CARD, "pon") is None


# --- the modules ------------------------------------------------------------------------------

def answer_by_prefix(replies, default="echo x\n#------------\n"):
    def answer(command):
        matches = [p for p in replies if command.startswith(p)]
        return replies[max(matches, key=len)] if matches else default
    return answer


GPON_CONTEXT = {"info configure equipment slot lt:1/1/5": "configure equipment slot lt:1/1/5 planned-type fglt-b "
                                                          "unlock\n#------------\n"}


def card_refresh(monkeypatch, enumeration, extra=None):
    replies = dict(GPON_CONTEXT)
    replies.update(dict((PON_TEMPLATE % pon, port_table("pon:" + pon)) for pon in PONS))
    replies["show interface port"] = discovery_port_table(PONS)
    replies.update(extra or {})
    result = run_module(monkeypatch, "isam_refresh", {"kind": "card", "identity": CARD, "allow_broad_read": True,
                                                      "enumeration": enumeration}, answer_by_prefix(replies))
    return result, result["_sent"]


def test_a_probed_card_refresh_reads_its_pons_one_by_one_and_never_the_port_table(monkeypatch):
    result, sent = card_refresh(monkeypatch, "probed")
    pons = next(d for d in result["refresh"]["discovery"] if d["child_kind"] == "pon")
    assert pons["status"] == "ok" and pons["read_scope"] == "probed" and pons["children"] == sorted(PONS)
    assert "show interface port" not in sent
    assert result["refresh"]["stats"]["probes"] == 16 and result["refresh"]["stats"]["probed_relations"] == 1


def test_the_default_card_refresh_is_unchanged_and_reports_no_drift(monkeypatch):
    result, sent = card_refresh(monkeypatch, "source")
    pons = next(d for d in result["refresh"]["discovery"] if d["child_kind"] == "pon")
    assert pons["read_scope"] == "device" and pons["discovery_version"] == 1 and "bound" not in pons
    assert not [c for c in sent if c.startswith("show interface port pon:")]
    assert "rule_drift" not in result["refresh"]


def test_a_source_refresh_that_disagrees_with_the_rule_reports_drift(monkeypatch):
    result, _sent = card_refresh(monkeypatch, "source", {"show interface port": discovery_port_table(PONS[:15])})
    assert result["refresh"]["rule_drift"] == [{"parent": node_key("card", CARD), "child_kind": "pon",
                                                "expected": 16, "found": 15}]


def test_the_discovery_module_probes_a_card_with_its_planned_type_only(monkeypatch):
    replies = dict((PON_TEMPLATE % pon, port_table("pon:" + pon)) for pon in PONS)
    args = {"kind": "card", "identity": CARD, "child_kind": "pon", "enumeration": "probed", "planned_type": "fglt-b"}
    result = run_module(monkeypatch, "isam_topology_discovery", args, answer_by_prefix(replies))
    assert result["discovery"]["read_scope"] == "probed" and result["discovery"]["children"] == sorted(PONS)
    del args["planned_type"]
    result = run_module(monkeypatch, "isam_topology_discovery", dict(args, allow_broad_read=True),
                        answer_by_prefix({"show interface port": discovery_port_table(PONS)}))
    assert result["discovery"]["read_scope"] == "device"


# --- review follow-ups ------------------------------------------------------------------------

def test_a_probed_record_is_dated_by_its_oldest_probe(monkeypatch):
    stamps = iter("2026-11-29T10:00:%02dZ" % n for n in range(16))
    monkeypatch.setattr(source_reads, "utc_now", lambda: next(stamps))
    assert probe(every_pon())["collected_at"] == "2026-11-29T10:00:00Z"


def test_a_probe_read_this_run_is_reused_not_sent_again():
    sources = {PON_TEMPLATE % "1/1/5/1": (port_table("pon:1/1/5/1"), "ok", "2026-11-29T00:00:00Z")}
    device = every_pon()
    probe(device, sources=sources)
    assert PON_TEMPLATE % "1/1/5/1" not in device.sent and len(device.sent) == 15


def test_rule_drift_compares_identities_not_only_counts():
    shifted = PONS[1:] + ["1/1/5/17"]  # 16 ports, one of them not the rule's
    request = source_reads.prepare("card", CARD, "pon", rule=PONS)
    item = source_reads.enumerate_request({}, lambda: Device({"show interface port": discovery_port_table(shifted)}),
                                          request, True)
    assert item["rule_drift"] == {"expected": 16, "found": 16}


def test_slot_line_reads_count_against_the_budget_and_stop_at_it():
    slots = ["1/1/5/1/%d/1" % n for n in range(1, 41)]
    replies = dict((source_reads.SLOT_LINE_COMMAND % s,
                    "configure equipment ont slot %s planned-card-type ethernet plndnumdataports 1\n#----" % s)
                   for s in slots)
    device = Device(replies)
    rule_for = source_reads.rule_reader({}, lambda: device, "probed", {})
    triples = [("ont_slot", s, "uni") for s in slots]
    _scoped, rules, probed = source_reads.plan_round(triples, {}, "probed", rule_for)
    # 40 slot reads + 40 probes > 64: the reads are counted; the 40 UNI relations share one
    # whole source, which then serves them all, so none is probed.
    assert rule_for.slot_reads == 40 and len(rules) == 40 and probed == set()
    extra = "1/1/5/2/1/1"
    device.replies[source_reads.SLOT_LINE_COMMAND % extra] = (
        "configure equipment ont slot %s planned-card-type ethernet plndnumdataports 1\n#----" % extra)
    capped = source_reads.rule_reader({}, lambda: device, "probed", {})
    assert capped("ont_slot", extra, "uni") == [extra + "/1"]  # readable: a rule below the cap
    capped = source_reads.rule_reader({}, lambda: device, "probed", {})
    capped.slot_reads = source_reads.PROBE_BUDGET
    sent = len(device.sent)
    assert capped("ont_slot", extra, "uni") is None and len(device.sent) == sent  # at the cap: no read, no rule


def test_default_statistics_are_unchanged_and_probing_adds_its_own(monkeypatch):
    source, _sent = card_refresh(monkeypatch, "source")
    assert "probes" not in source["refresh"]["stats"] and "probed_relations" not in source["refresh"]["stats"]


def test_the_top_level_planned_type_applies_to_batch_requests_and_conflicts_fail(monkeypatch):
    replies = dict((PON_TEMPLATE % pon, port_table("pon:" + pon)) for pon in PONS)
    args = {"requests": [{"kind": "card", "identity": CARD, "child_kind": "pon"}], "enumeration": "probed",
            "planned_type": "fglt-b"}
    result = run_module(monkeypatch, "isam_topology_discovery", args, answer_by_prefix(replies))
    assert result["discoveries"][0]["read_scope"] == "probed"
    args["requests"].append({"kind": "card", "identity": CARD, "child_kind": "pon", "planned_type": "nelt-b"})
    result = run_module(monkeypatch, "isam_topology_discovery", args, answer_by_prefix(replies))
    assert result.get("failed") and "conflicting planned_type" in result["msg"]


def test_a_whole_source_is_probed_for_all_its_relations_or_none():
    # 3 cards x 16 PONs share 'show interface port'; 48 fits in 64.
    cards = [("card", "lt:1/1/%d" % c, "pon") for c in (5, 6, 7)]
    rule = dict((t, ["%s/%d" % (t[1][3:], n) for n in range(1, 17)]) for t in cards)
    _scoped, _rules, probed = source_reads.plan_round(cards, {}, "probed", rules_of(rule))
    assert probed == {source_reads._key(t) for t in cards}
    # 5 cards = 80 probes > 64: the port table is read once for all of them.
    cards = [("card", "lt:1/1/%d" % c, "pon") for c in range(1, 6)]
    rule = dict((t, ["%s/%d" % (t[1][3:], n) for n in range(1, 17)]) for t in cards)
    _scoped, _rules, probed = source_reads.plan_round(cards, {}, "probed", rules_of(rule))
    assert probed == set()


def test_a_large_source_does_not_block_a_small_one():
    # 70 UNIs (ethernet ont flat) do not fit; the card's 16 PONs (port table) still do.
    unis = [("ont_slot", "1/1/5/1/%d/1" % n, "uni") for n in range(1, 71)]
    pons = [("card", CARD, "pon")]
    rule = dict((t, [t[1] + "/1"]) for t in unis)
    rule[pons[0]] = PONS
    _scoped, _rules, probed = source_reads.plan_round(unis + pons, {}, "probed", rules_of(rule))
    assert probed == {source_reads._key(pons[0])}
