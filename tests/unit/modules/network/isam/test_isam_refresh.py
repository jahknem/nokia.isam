"""isam_refresh: a whole (or partial) refresh in one task, on one connection.

The planner and the evaluation are tested offline in test_topology_refresh.py; this
checks the run: which commands go to the device, that every discovery source is read
once for the whole run, partial refreshes, and that failures become named gaps.
"""
import json

from .module_runner import run_module
from .test_topology_discovery import port_table

EMPTY = "echo x\n#------------\n"  # header only: nothing configured
ONT = "1/1/5/1/3"


def stack(rows):
    width = 47
    return "\n".join(["=" * 95, "stack table", "=" * 95, "%-*s|%-*s" % (width, "higher", width, "lower"),
                      "-" * width + "+" + "-" * width]
                     + ["%-*s %-*s" % (width, higher, width, lower) for higher, lower in rows]
                     + ["-" * 95, "stack count : %d" % len(rows), "=" * 95])


def device(replies):
    def answer(command):
        for prefix, reply in replies.items():
            if command.startswith(prefix):
                return reply
        return EMPTY
    return answer


def refresh(monkeypatch, args, replies=None):
    result = run_module(monkeypatch, "isam_refresh", dict(args, allow_broad_read=True), device(replies or {}))
    return result, result["_sent"]


def test_a_missing_ont_is_absent_part_by_part_with_read_commands_only(monkeypatch):
    result, sent = refresh(monkeypatch, {"kind": "ont", "identity": ONT})
    outcome = result["refresh"]
    assert {s["status"] for s in outcome["sections"]} == {"absent"}, outcome["sections"]
    assert len(outcome["sections"]) == outcome["stats"]["ids_read"] == 8
    # The fake device has no planned card type: named, never assumed.
    assert [g["reason"] for g in outcome["gaps"]] == ["card_type_unknown"]
    assert not outcome["complete"]
    assert all(c.startswith(("info configure ", "show ")) for c in sent), sent
    # One ONT: its slots are read slot by slot over the documented range (14 reads),
    # instead of the whole 'equipment ont slot' node.
    assert outcome["stats"]["source_reads"] == 14
    assert all(c.startswith("info configure equipment ont slot %s/" % ONT) for c in sent if "ont slot" in c)


def test_every_discovery_source_is_read_once_for_the_whole_card(monkeypatch):
    ports = port_table(["xdsl-line:1/1/3/1", "xdsl-line:1/1/3/2", "ethernet-line:1/1/3/1", "ethernet-line:1/1/3/2"])
    rows = [("bridge-port:1/1/3/1", "ethernet-line:1/1/3/1"), ("vlan-port:1/1/3/1:99", "bridge-port:1/1/3/1")]
    result, sent = refresh(monkeypatch, {"kind": "card", "identity": "lt:1/1/3"},
                           {"show interface port": ports, "show interface stack": stack(rows)})
    outcome = result["refresh"]
    assert sent.count("show interface stack") == 1, sent  # bridge-port and VLAN-port rounds, both lines
    assert sent.count("show interface port") == 1, sent
    objects = json.loads(json.dumps(outcome["objects"]))  # as Ansible returns it
    assert ["bridge_port", ["xdsl_line", "1/1/3/1"]] in objects, objects
    assert ["vlan_port", ["xdsl_line", "1/1/3/1", "99"]] in objects, objects
    assert outcome["stats"]["discovery_rounds"] >= 2


def test_a_partial_refresh_reads_only_its_sections_and_discovers_only_as_deep_as_needed(monkeypatch):
    # The ONT's own entry: no discovery at all, one configuration read.
    result, sent = refresh(monkeypatch, {"kind": "ont", "identity": ONT, "sections": ["equipment_onts.interfaces"]})
    outcome = result["refresh"]
    assert outcome["sections_requested"] == ["equipment_onts.interfaces"]
    assert [(s["resource"], s["section"], s["status"]) for s in outcome["sections"]] == [
        ("equipment_onts", "interfaces", "absent")]
    assert outcome["stats"]["discovery_requests"] == 0
    assert not [c for c in sent if c.startswith("show ") or "equipment ont flat" in c], sent
    # A UNI section: the ONT's slots and UNIs are enumerated, never bridge or VLAN ports.
    slots = "configure equipment ont slot %s/1 planned-card-type 10_100base plndnumdataports 1\n#----------\n" % ONT
    result, sent = refresh(monkeypatch, {"kind": "ont", "identity": ONT, "sections": ["uni_onts"]},
                           {"info configure equipment ont flat": slots, "info configure equipment ont slot": slots})
    kinds = {d["child_kind"] for d in result["refresh"]["discovery"]}
    assert "ont_slot" in kinds and kinds <= {"ont_slot", "uni"}, kinds
    assert "show interface stack" not in sent
    assert {s["resource"] for s in result["refresh"]["sections"]} <= {"uni_onts"}


def test_an_unknown_section_or_root_fails_before_any_command(monkeypatch):
    result, sent = refresh(monkeypatch, {"kind": "ont", "identity": ONT, "sections": ["no_such_family"]})
    assert result.get("failed") and sent == []
    result, sent = refresh(monkeypatch, {"kind": "ont", "identity": "not-an-ont"})
    assert result.get("failed") and sent == []


def test_a_source_not_understood_is_a_named_gap_not_a_failed_task(monkeypatch):
    # A port table whose footer count disagrees with its rows cannot list the card's lines.
    ports = port_table(["xdsl-line:1/1/3/1"], count=2)
    result, _sent = refresh(monkeypatch, {"kind": "card", "identity": "lt:1/1/3"}, {"show interface port": ports})
    assert not result.get("failed"), result.get("msg")
    outcome = result["refresh"]
    errors = [d for d in outcome["discovery"] if d["status"] == "error"]
    assert errors and {d["error"] for d in errors} == {"source_not_understood"}
    assert any(g.get("reason") == "discovery_error" for g in outcome["gaps"])
    assert not outcome["complete"]


def test_a_refresh_that_does_not_converge_fails_cleanly(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import refresh_run
    monkeypatch.setattr(refresh_run, "MAX_ROUNDS", 0)
    result, _sent = refresh(monkeypatch, {"kind": "ont", "identity": ONT})
    assert result.get("failed") and "did not converge" in result["msg"], result


def test_an_ont_refresh_reads_its_uni_bridge_port_scoped_not_the_device_stack(monkeypatch):
    # perf: 'show interface stack' took half of an ONT refresh on the lab
    uni = "1/1/5/1/3/1/1"
    seen = []

    def device(command):
        seen.append(command)
        if command == "show interface stack":
            raise AssertionError("the device-wide stack must not be read for one ONT")
        if command == "info configure bridge port %s flat detail" % uni:
            return "configure bridge port %s vlan-id 99\n#------------\n" % uni
        return "echo x\n#------------\n"
    result = run_module(monkeypatch, "isam_refresh", {"kind": "uni", "identity": uni}, device)
    objects = [tuple(o) if isinstance(o[1], str) else (o[0], tuple(o[1])) for o in result["refresh"]["objects"]]
    assert ("bridge_port", ("uni", uni)) in objects and ("vlan_port", ("uni", uni, "99")) in objects
    assert seen.count("info configure bridge port %s flat detail" % uni) >= 1


def _pon_with_unis(count, stack_rows=None):
    """A PON with ``count`` ONTs, each with one Ethernet UNI carrying a bridge port with VLAN 99.

    More UNIs than SCOPED_MAX_PARENTS, so before the run's reply cache the bridge and VLAN
    ports came from the device-wide stack."""
    from .test_topology_discovery import flat, slot_config, status_table

    pon = "1/1/5/1"
    onts = ["%s/%d" % (pon, n) for n in range(1, count + 1)]
    unis = ["%s/1/1" % ont for ont in onts]
    bridge = dict(("info configure bridge port %s flat detail" % uni,
                   flat("configure bridge port %s" % uni, "configure bridge port %s vlan-id 99" % uni)) for uni in unis)
    fixed = {
        "show equipment ont status pon %s" % pon: status_table(*onts),
        "info configure equipment ont slot flat detail": slot_config(*("%s/1" % ont for ont in onts)),
        "info configure ethernet ont flat": flat(*("configure ethernet ont %s admin-state up" % uni for uni in unis)),
        "show interface stack": stack(stack_rows or []),
    }
    sent = []

    def answer(command):
        sent.append(command)
        if command in bridge:
            return bridge[command]
        if command in fixed:
            return fixed[command]
        return EMPTY
    return pon, unis, answer, sent


def test_a_card_scale_refresh_takes_bridge_and_vlan_ports_from_the_bridge_reads_it_makes_anyway(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SCOPED_MAX_PARENTS

    pon, unis, answer, sent = _pon_with_unis(SCOPED_MAX_PARENTS + 8)
    result = run_module(monkeypatch, "isam_refresh", {"kind": "pon", "identity": pon, "allow_broad_read": True}, answer)
    outcome = result["refresh"]
    assert "show interface stack" not in sent
    # each UNI's bridge port read once: discovery's scoped read serves the bridges.port read
    for uni in unis:
        assert sent.count("info configure bridge port %s flat detail" % uni) == 1, uni
    objects = json.loads(json.dumps(outcome["objects"]))
    for uni in unis:
        assert ["bridge_port", ["uni", uni]] in objects and ["vlan_port", ["uni", uni, "99"]] in objects
    ports = [s for s in outcome["sections"] if (s["resource"], s["section"]) == ("bridges", "port")]
    assert len(ports) == len(unis) and {s["status"] for s in ports} == {"present"}, ports[:2]
    scopes = {d["read_scope"] for d in outcome["discovery"] if d["child_kind"] in ("bridge_port", "vlan_port")}
    assert scopes == {"scoped"}


def test_without_the_bridge_section_a_card_scale_refresh_keeps_the_device_wide_stack(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SCOPED_MAX_PARENTS

    pon, unis, answer, sent = _pon_with_unis(SCOPED_MAX_PARENTS + 8)
    run_module(monkeypatch, "isam_refresh", {"kind": "pon", "identity": pon, "allow_broad_read": True,
                                             "sections": ["isam_arp_relay"]}, answer)
    # the VLAN-port section needs bridge and VLAN ports, but nothing reads the bridge ports
    # one by one anyway: the one stack read is cheaper than 40 scoped reads
    assert sent.count("show interface stack") == 1
    assert not [c for c in sent if c.startswith("info configure bridge port ")]


def test_the_repeated_scoped_sources_are_the_bridges_port_read_verbatim(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import SCOPED_SOURCES
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.refresh_run import REPEATED_SCOPED
    from .test_topology_discovery import flat

    uni = "1/1/5/1/3/1/1"
    command = "info configure bridge port %s flat detail" % uni
    assert set(REPEATED_SCOPED.values()) == {"bridges.port"}
    assert {SCOPED_SOURCES[pair]["command"] % uni for pair in REPEATED_SCOPED} == {command}
    sent = []

    def answer(line):
        sent.append(line)
        if line == command:
            return flat("configure bridge port %s" % uni, "configure bridge port %s vlan-id 99" % uni)
        return EMPTY
    result = run_module(monkeypatch, "isam_refresh", {"kind": "uni", "identity": uni, "sections": ["bridges.port"]},
                        answer)
    assert not result.get("failed"), result.get("msg")
    # discovery (bridge port, its VLAN ports) and the bridges.port read: one command, sent once
    assert [line for line in sent if line.startswith("info configure bridge ")] == [command]
    ports = [s for s in result["refresh"]["sections"] if (s["resource"], s["section"]) == ("bridges", "port")]
    assert [s["status"] for s in ports] == ["present"]


def test_run_reads_keeps_successful_read_replies_only():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.refresh_run import RunReads

    calls = []

    class Connection(object):
        marker = "own"

        def get(self, command, *args, **kwargs):
            calls.append(command)
            if command.startswith("info configure missing"):
                raise ValueError("instance does not exist")
            return "reply %d" % len(calls)

    reads = RunReads(Connection())
    assert reads.get("info configure vlan id 10 flat") == reads.get("info configure vlan id 10 flat") == "reply 1"
    for _ in range(2):
        try:
            reads.get("info configure missing 1 flat")
        except ValueError:
            pass
    assert reads.get("environment mode batch") == "reply 4" and reads.get("environment mode batch") == "reply 5"
    assert reads.get("show x", prompt="?") == "reply 6"
    assert calls.count("info configure vlan id 10 flat") == 1 and calls.count("info configure missing 1 flat") == 2
    assert reads.marker == "own"


def test_repeated_scoped_reads_count_as_free_only_up_to_a_bound():
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import source_reads

    def requests(count):
        return [("uni", "1/1/5/1/%d/1/1" % n, "bridge_port") for n in range(1, count + 1)]
    repeated = {("uni", "bridge_port")}
    bound = source_reads.REPEATED_MAX_PARENTS
    assert source_reads.scoped_allowed(requests(bound), repeated)
    # past the bound a UNI without a bridge port could cost more than the stack: usual limit
    assert not source_reads.scoped_allowed(requests(bound + 1), repeated)
    assert not source_reads.scoped_allowed(requests(source_reads._scoped_limit() + 1))


def test_the_ont_slot_node_is_read_once_for_discovery_and_the_slots_family_read(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import ONT_SLOT_SOURCE
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.family_reads import FAMILY_READS

    entry = FAMILY_READS[("equipment_onts", "slots")]
    assert entry["command"] == ONT_SLOT_SOURCE  # one command, so the run's reply serves both
    pon, unis, answer, sent = _pon_with_unis(int(entry["min_ids"]) + 2)
    result = run_module(monkeypatch, "isam_refresh", {"kind": "pon", "identity": pon, "allow_broad_read": True}, answer)
    assert sent.count(ONT_SLOT_SOURCE) == 1
    assert not [c for c in sent if c.startswith("info configure equipment ont slot ") and c != ONT_SLOT_SOURCE]
    slots = [s for s in result["refresh"]["sections"] if (s["resource"], s["section"]) == ("equipment_onts", "slots")]
    assert len(slots) == len(unis) and {s["status"] for s in slots} == {"present"}, slots[:2]


# -- several roots in one task --------------------------------------------------
# A caller reading several PONs (or ONTs) at once gives them as ``roots``. The run is the
# same as one call per root, on one connection: each root's outcome is what a call with that
# root alone returns, and a command several roots need (the device-wide ONT slot and UNI
# reads above all, ~10 s and ~27 s on a 1280-ONT MSAN) goes to the device once.

def _two_pons(per_pon):
    from .test_topology_discovery import flat, slot_config, status_table

    pons = ["1/1/5/1", "1/1/5/2"]
    onts = dict((pon, ["%s/%d" % (pon, n) for n in range(1, per_pon + 1)]) for pon in pons)
    every = [ont for pon in pons for ont in onts[pon]]
    unis = ["%s/1/1" % ont for ont in every]
    replies = dict(("info configure bridge port %s flat detail" % uni,
                    flat("configure bridge port %s" % uni, "configure bridge port %s vlan-id 99" % uni)) for uni in unis)
    replies.update(("show equipment ont status pon %s" % pon, status_table(*onts[pon])) for pon in pons)
    replies["info configure equipment ont slot flat detail"] = slot_config(*("%s/1" % ont for ont in every))
    replies["info configure ethernet ont flat"] = flat(*("configure ethernet ont %s admin-state up" % uni for uni in unis))
    replies["show interface stack"] = stack([])
    return pons, replies


def _answering(replies):
    sent = []

    def answer(command):
        sent.append(command)
        return replies.get(command, EMPTY)
    return answer, sent


def _comparable(outcome):
    """An outcome without what depends on the run: its counters and every read time
    (``collected_at`` of the discovery records and reads stays in the outcome; two runs
    cannot have the same clock)."""
    def strip(value):
        if isinstance(value, dict):
            return dict((k, strip(v)) for k, v in value.items() if k != "collected_at")
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value
    return strip(json.loads(json.dumps(dict((k, v) for k, v in outcome.items() if k not in ("stats",)), sort_keys=True, default=str)))


def _multi(monkeypatch, roots, replies):
    answer, sent = _answering(replies)
    result = run_module(monkeypatch, "isam_refresh", {"roots": roots, "allow_broad_read": True}, answer)
    return result, sent


def _single(monkeypatch, root, replies):
    answer, sent = _answering(replies)
    result = run_module(monkeypatch, "isam_refresh", dict(root, allow_broad_read=True), answer)
    return result, sent


def test_several_roots_each_get_what_a_call_of_their_own_gets(monkeypatch):
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.family_reads import FAMILY_READS

    pons, replies = _two_pons(int(FAMILY_READS[("equipment_onts", "slots")]["min_ids"]) + 2)
    roots = [{"kind": "pon", "identity": pon} for pon in pons]
    result, _sent = _multi(monkeypatch, roots, replies)
    assert not result.get("failed"), result
    assert [r["root"] for r in result["refreshes"]] == [["pon", pon] for pon in pons]
    for root, outcome in zip(roots, result["refreshes"]):
        alone, _ = _single(monkeypatch, root, replies)
        assert _comparable(outcome) == _comparable(alone["refresh"]), root
    # Each root keeps to its own subtree.
    first = [o for o in result["refreshes"][0]["objects"] if o[0] == "ont"]
    assert first and all(o[1].startswith(pons[0] + "/") for o in first), first


def test_a_command_several_roots_need_goes_to_the_device_once(monkeypatch):
    from collections import Counter

    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.family_reads import FAMILY_READS

    pons, replies = _two_pons(int(FAMILY_READS[("equipment_onts", "slots")]["min_ids"]) + 2)
    roots = [{"kind": "pon", "identity": pon} for pon in pons]
    _result, sent = _multi(monkeypatch, roots, replies)
    alone = [Counter(_single(monkeypatch, root, replies)[1]) for root in roots]
    together = Counter(sent)
    # Never more often than the root that needs it most: shared commands are not repeated.
    assert all(n <= max(a[command] for a in alone) for command, n in together.items()), \
        [(c, n) for c, n in together.items() if n > max(a[c] for a in alone)]
    assert together["info configure equipment ont slot flat detail"] == 1
    assert together["info configure ethernet ont flat"] == 1
    # Nothing beyond what the single calls send.
    assert set(together) <= set(alone[0]) | set(alone[1])


def test_roots_are_checked_before_any_command(monkeypatch):
    for roots in ([{"kind": "pon", "identity": "1/1/5/1"}, {"kind": "pon", "identity": "1/1/5/1"}],   # twice
                  [{"kind": "pon", "identity": "1/1/5/1"}, {"kind": "pon", "identity": "not-an-index"}],
                  []):
        answer, sent = _answering({})
        result = run_module(monkeypatch, "isam_refresh", {"roots": roots, "allow_broad_read": True}, answer)
        assert result.get("failed"), (roots, result)
        assert sent == [], (roots, sent)


def test_roots_and_kind_identity_exclude_each_other(monkeypatch):
    answer, sent = _answering({})
    result = run_module(monkeypatch, "isam_refresh", {"roots": [{"kind": "pon", "identity": "1/1/5/1"}],
                                                      "kind": "pon", "identity": "1/1/5/2", "allow_broad_read": True}, answer)
    assert result.get("failed") and sent == [], result



def test_discovery_records_keep_their_read_time(monkeypatch):
    # The read time of each discovery record is part of the evidence (when was what
    # enumerated), in the single and the several-roots form.
    from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.family_reads import FAMILY_READS

    pons, replies = _two_pons(int(FAMILY_READS[("equipment_onts", "slots")]["min_ids"]) + 2)
    result, _ = _multi(monkeypatch, [{"kind": "pon", "identity": pons[0]}], replies)
    alone, _ = _single(monkeypatch, {"kind": "pon", "identity": pons[0]}, replies)
    for outcome in (result["refreshes"][0], alone["refresh"]):
        assert outcome["discovery"] and all(record.get("collected_at") for record in outcome["discovery"]), outcome["discovery"][:1]
