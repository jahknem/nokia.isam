"""isam_read: an MSAN that stops answering is not waited for read after read.

Observed 2026-12-03: an MSAN took the SSH session but answered no read; each of its 8 reads
waited for the command timeout (~60 s), over 9 minutes for one MSAN while every other MSAN of
the same run was done. Read again by hand the same day: every read ended in "command timeout
triggered" / "timed out".

One timeout alone can be a slow read (a large MSAN rendering its QoS). Two reads in a row that
fail on the transport (no answer, connection lost) mean the MSAN does not answer: the remaining
reads of this call are not attempted and say so ("not_attempted"), each still with its own
result. An error the device answers (e.g. "invalid token") is an answer and never stops the reads.
"""
import pytest

from . import targeted_harness as harness
from .test_isam_read import requests_of, run_read
from .test_targeted_gathered import CASES

TIMEOUT = "command timeout triggered, timeout value is 60 secs."
TRANSPORT = [TIMEOUT, "timed out", "Error : connection to the device was lost"]
FOUR = [{"resource": "vlans"}, {"kind": "operational", "resource": "ont_status"},
        {"resource": "isam_equipment"}, {"kind": "operational", "resource": "pon_status"}]


class Unanswered(object):
    """Takes every command and answers none of them."""

    def __init__(self, message):
        self.message, self.commands = message, []

    def get(self, command, *args, **kwargs):
        self.commands.append(command)
        raise Exception(self.message)


class SlowOnOnt(harness.Device):
    """Answers like the vlans case, but every command about ONTs runs into the timeout."""

    def get(self, command, *args, **kwargs):
        if " ont" in command:
            self.commands.append(command)
            raise Exception(TIMEOUT)
        return super(SlowOnOnt, self).get(command, *args, **kwargs)


def slow_on_ont(monkeypatch):
    case = CASES["vlans"]
    return SlowOnOnt(case["lines"], full=harness.full_commands(monkeypatch, case), answer=case.get("answer"))


@pytest.mark.parametrize("message", TRANSPORT)
def test_after_two_unanswered_reads_the_rest_is_not_attempted(monkeypatch, message):
    first_two = Unanswered(message)
    run_read(monkeypatch, FOUR[:2], first_two)
    device = Unanswered(message)
    result = run_read(monkeypatch, FOUR, device)
    assert not result.get("failed"), result
    assert device.commands == first_two.commands  # nothing sent for the third and fourth read
    reads = result["reads"]
    assert [item["status"] for item in reads] == ["error"] * 4
    assert [item["error"] for item in reads] == ["read_failed", "read_failed", "not_attempted", "not_attempted"]
    assert [item["resource"] for item in reads] == [read["resource"] for read in FOUR]
    assert result["status"] == "error"


def test_a_not_attempted_read_keeps_its_instances_unverified(monkeypatch):
    # like a read that failed: what it names is neither found nor confirmed absent
    targeted = requests_of("vlans", CASES["vlans"]["config"])[0]
    result = run_read(monkeypatch, FOUR[:2] + [targeted], Unanswered(TIMEOUT))
    third = result["reads"][2]
    assert third["error"] == "not_attempted", third
    assert third["unverified_ids"] == targeted["ids"], third
    assert not third.get("confirmed_absent_ids") and not third.get("returned_ids"), third


def test_one_slow_read_does_not_stop_the_others(monkeypatch):
    reads = [{"kind": "operational", "resource": "ont_status"}, {"resource": "vlans"}, {"resource": "vlans"}]
    result = run_read(monkeypatch, reads, slow_on_ont(monkeypatch))
    assert [item["status"] for item in result["reads"]] == ["error", "ok", "ok"], result["reads"]
    assert result["reads"][0]["error"] == "read_failed"


def test_an_answer_in_between_starts_the_count_again(monkeypatch):
    ont = {"kind": "operational", "resource": "ont_status"}
    reads = [ont, {"resource": "vlans"}, ont, {"resource": "vlans"}, ont]
    result = run_read(monkeypatch, reads, slow_on_ont(monkeypatch))
    assert [item.get("error") for item in result["reads"]] == ["read_failed", None, "read_failed", None, "read_failed"]


class _Rejecting(object):
    def __init__(self):
        self.commands = []

    def get(self, command, *args, **kwargs):
        self.commands.append(command)
        raise Exception("Error : invalid token")


def test_errors_the_device_answers_never_stop_the_reads(monkeypatch):
    device = _Rejecting()
    result = run_read(monkeypatch, FOUR, device)
    assert "not_attempted" not in [item.get("error") for item in result["reads"]], result["reads"]
    assert len(device.commands) >= len(FOUR)
