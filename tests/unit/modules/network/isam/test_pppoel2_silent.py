"""PPPoE L2 statistics is a switch without attributes (live write, ISAM-LAB-01 2026-11-30).

On: the targeted read prints the header only (also with detail); the whole read lists the port.
Off: "instance does not exist". Only the explicit error proves absence in a targeted read.
"""
import pytest

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import absence_policy
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.family_reads import family_read_for

from .module_runner import run_module

VP = "vlan-port:1/1/5/10/1/1/1:10"


def read(monkeypatch, device):
    return run_module(monkeypatch, "isam_read", {"reads": [{"resource": "pppoel2_statistics", "section": "config",
                                                            "ids": [VP]}]}, device)["reads"][0]


def test_enabled_statistics_answer_with_the_header_only_and_are_present(monkeypatch):
    r = read(monkeypatch, lambda command: command + "\n#--------------------\n")
    assert (r["returned_ids"], r["confirmed_absent_ids"], r["unverified_ids"]) == ([VP], [], [])


@pytest.mark.parametrize("answer", ["Error : instance does not exist", "Error : The specified instance does not exist"])
def test_disabled_statistics_are_absent_only_by_the_explicit_error(monkeypatch, answer):
    r = read(monkeypatch, lambda command: answer)
    assert (r["returned_ids"], r["confirmed_absent_ids"]) == ([], [VP])


def test_the_whole_read_lists_enabled_ports_so_a_family_read_is_allowed():
    # Live: the whole read lists an enabled port and nothing for a disabled one.
    assert absence_policy("pppoel2_statistics", "config") == "silent"
    entry = family_read_for("pppoel2_statistics", "config", ["vlan-port:1/1/1/1/1/1/1:%d" % n for n in range(4)])
    assert entry is not None and entry["lists_silent"]
