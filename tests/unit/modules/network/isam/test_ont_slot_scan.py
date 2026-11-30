"""ONT -> ONT slot, scoped: every slot of the documented range read on its own.

'Gpon::OntSlotId range [1...14]' (CLI reference 6.14). A slot answers with its line or
"instance does not exist" (read-only ISAM-HOST-01 2026-11-29); the scan is exhaustive.
"""
import pytest
from ansible.module_utils.connection import ConnectionError

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import discovery, source_reads
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import attach_discovery
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.graph import build_graph

ONT = "1/1/3/1/1"
END = "#" + "-" * 80
ALARM = "26/11/29 23:45:15 major alarm cleared for ont 1/1/7/15/14 (service affecting) : x"


def slot_line(slot):
    return "configure equipment ont slot %s planned-card-type ethernet plndnumdataports 1 plndnumvoiceports 0\n%s" % (
        slot, END)


def scan(answers, sources=None):
    sent = []

    class Conn(object):
        def get(self, command):
            sent.append(command)
            slot = command.split()[5]
            answer = answers.get(int(slot.rsplit("/", 1)[1]), "Error : instance does not exist")
            if isinstance(answer, Exception):
                raise answer
            return answer(slot) if callable(answer) else answer
    request = source_reads.prepare("ont", ONT, "ont_slot", scoped=True)
    return source_reads.enumerate_request({} if sources is None else sources, Conn, request, False), sent


def test_every_slot_of_the_range_is_read_and_the_present_ones_are_the_children():
    item, sent = scan({1: slot_line, 14: slot_line})
    assert item["status"] == "ok" and item["read_scope"] == "scoped"
    assert item["children"] == sorted([ONT + "/1", ONT + "/14"])
    assert sent == ["info configure equipment ont slot %s/%d flat detail" % (ONT, n) for n in range(1, 15)]


@pytest.mark.parametrize("absent", ["Error : instance does not exist", "Error : The specified instance does not exist",
                                    ConnectionError("Error : instance does not exist"), "echo \"x\"\n" + END])
def test_absence_is_the_explicit_error_or_a_complete_header_only_reply(absent):
    item, _sent = scan({1: slot_line, 2: absent})
    assert item["status"] == "ok" and item["children"] == [ONT + "/1"]


def test_an_alarm_after_the_terminator_keeps_a_slot_present():
    item, _sent = scan({1: lambda slot: slot_line(slot) + "\n" + ALARM})
    assert item["children"] == [ONT + "/1"]


@pytest.mark.parametrize("answer,error", [
    ("invalid token", "enumeration_source_unsupported"),
    (ConnectionError("connection reset"), "connection_error (ConnectionError)"),
    ("configure equipment ont slot %s/1 planned-card-type ethernet" % ONT, "source_not_understood"),   # no terminator
    ("configure equipment ont slot %s/9 planned-card-type ethernet\n%s" % (ONT, END), "source_not_understood"),
    ("garbled\n" + END, "source_not_understood"),
])
def test_anything_else_is_an_error_never_a_missing_slot(answer, error):
    item, _sent = scan({1: slot_line, 3: answer})
    assert (item["status"], item["error"], item["children"]) == ("error", error, [])


def test_the_scan_attaches_as_the_scoped_source_and_counts_fourteen_reads():
    item, _sent = scan({1: slot_line})
    graph = build_graph({"equipment_onts": {"interfaces": [{"ont_idx": ONT}]}}, "M")
    assert any(d["child_kind"] == "ont_slot" for d in attach_discovery(graph, [item])["discovery"])
    assert source_reads.scoped_reads([("ont", ONT, "ont_slot")]) == 14
    # 2 ONTs fit in 32 scoped reads, 3 do not: then the whole node is read for all of them.
    assert source_reads.scoped_allowed([("ont", "1/1/3/1/%d" % n, "ont_slot") for n in (1, 2)])
    assert not source_reads.scoped_allowed([("ont", "1/1/3/1/%d" % n, "ont_slot") for n in (1, 2, 3)])
    assert discovery.adapter_for("ont", "ont_slot")["command"] == "info configure equipment ont slot flat detail"


def test_uni_and_pon_scoped_decisions_are_unchanged():
    unis = [("uni", "1/1/5/1/3/1/%d" % n, "bridge_port") for n in range(1, 33)]
    assert source_reads.scoped_allowed(unis) and not source_reads.scoped_allowed(unis + [("uni", "1/1/5/1/4/1/1",
                                                                                            "bridge_port")])
    # A UNI's bridge port and that bridge port's VLAN ports share one read.
    assert source_reads.scoped_reads([("uni", "1/1/5/1/3/1/1", "bridge_port"),
                                      ("bridge_port", ("uni", "1/1/5/1/3/1/1"), "vlan_port")]) == 1
