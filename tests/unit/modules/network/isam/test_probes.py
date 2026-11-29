"""Probed enumeration, pure parts: expected children and the classification of one probe.

Answer forms from read-only probes on ISAM-HOST-01 and ISAM-LAB-01 (2026-11-29), rebuilt
synthetically (docs/probed-enumeration.md, "Evidence").
"""
import pytest

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import probes
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.cards import CARD_TYPES
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity

RULE = "=" * 120
SEP = "-" * 52 + "+" + "-" * 12 + "+" + "-" * 30


def port_table(*names, count=None):
    lines = [RULE, "port table", RULE,
             "port" + " " * 48 + "|admin-status|opr-status", SEP]
    lines += ["%-52s %-12s %s" % (name, "up", "down") for name in names]
    lines += [SEP, "port count : %d" % (len(names) if count is None else count), RULE]
    return "\n".join(lines)


# --- expected children ---------------------------------------------------------------------

@pytest.mark.parametrize("planned,kind,count", [
    ("fglt-b", "pon", 16), ("fglt-d", "pon", 16), ("ndlt-f", "xdsl_line", 48),
    ("ndlt-f", "bonding_group", 48), ("nelt-b", "ethernet_port", 36), ("nelt-b", "lag", 36),
])
def test_a_card_rule_expects_every_port_of_its_type(planned, kind, count):
    expected = probes.expected_card_ports("lt:1/1/5", planned, kind)
    assert expected == ["1/1/5/%d" % n for n in range(1, count + 1)]
    assert CARD_TYPES[planned]["children"][kind] == count


@pytest.mark.parametrize("card,planned,kind", [
    ("lt:1/1/5", "fglt-b", "xdsl_line"),     # not a child kind of the type
    ("lt:1/1/3", "ndlt-f", "ethernet_port"),  # ethernet-line facets are not children
    ("lt:1/1/1", "ndps-c", "pon"),           # vectoring: no ports
    ("lt:1/1/5", "unknown-type", "pon"),
    ("lt:1/1/5", None, "pon"),
    ("nt-a", "fant-f", "pon"), ("vlt:1/1/63", "fglt-b", "pon"), ("acu:1/1", "fglt-b", "pon"),
    ("lt:1/1/5", "fglt-b", "transceiver"),   # counted in the rules, not a port kind
    ("lt:1/1/5", "fglt-b", "cage"),
])
def test_no_rule_means_the_whole_source(card, planned, kind):
    assert probes.expected_card_ports(card, planned, kind) is None


SLOT = "1/1/1/1/1/1"


def test_an_ethernet_slot_expects_one_uni_per_data_port():
    line = "configure equipment ont slot %s planned-card-type ethernet plndnumdataports 4 plndnumvoiceports 0" % SLOT
    assert probes.slot_line_fields(line + "\n#----------", SLOT) == ("ethernet", 4)
    assert probes.expected_unis(SLOT, "ethernet", 4) == [SLOT + "/%d" % n for n in range(1, 5)]


@pytest.mark.parametrize("planned,ports", [("ethernet", 0), ("veip", 1), ("pots", 2), ("ethernet", None),
                                           ("ethernet", True)])
def test_other_slots_have_no_uni_rule(planned, ports):
    assert probes.expected_unis(SLOT, planned, ports) is None


def test_a_missing_or_incomplete_slot_line_has_no_fields():
    other = "configure equipment ont slot 1/1/1/1/2/1 planned-card-type ethernet plndnumdataports 1"
    assert probes.slot_line_fields(other, SLOT) is None
    assert probes.slot_line_fields("Error : instance does not exist", SLOT) is None
    assert probes.slot_line_fields("configure equipment ont slot %s planned-card-type ethernet" % SLOT, SLOT) is None
    assert probes.slot_line_fields(None, SLOT) is None


def test_the_probe_command_names_the_typed_port():
    assert probes.probe_command("pon", "1/1/5/1") == "show interface port pon:1/1/5/1"
    assert probes.probe_command("uni", SLOT + "/1") == "show interface port uni:%s/1" % SLOT
    assert probes.probe_command("bonding_group", "1/1/3/2") == "show interface port bonding:1/1/3/2"


# --- classification of one probe -----------------------------------------------------------

def test_one_row_naming_the_port_is_confirmed():
    assert probes.classify("pon", "1/1/5/1", port_table("pon:1/1/5/1")) == "confirmed"
    assert probes.classify("uni", SLOT + "/1", port_table("uni:%s/1" % SLOT)) == "confirmed"


@pytest.mark.parametrize("reply", [
    "Error : The specified instance does not exist",       # beyond the card (FLO), missing UNI
    "                    ^\ninvalid token",                 # beyond the card (lab), wrong type
    "Error : The specified interface index is invalid",    # xdsl-line on an Ethernet card
    port_table(),                                           # missing ONT: empty table
])
def test_every_not_there_form_is_not_confirmed(reply):
    assert probes.classify("pon", "1/1/5/17", reply) == "not_confirmed"


def test_not_there_as_exception_text_is_not_confirmed():
    # connection.get raises with the device text in the message (ConnectionError).
    assert probes.classify("xdsl_line", "1/1/3/49", str(Exception("invalid token"))) == "not_confirmed"


@pytest.mark.parametrize("reply", [
    "", "   ", None, "garbled", "connection reset by peer",
    port_table("pon:1/1/5/2"),                        # another port
    port_table("pon:1/1/5/1", "pon:1/1/5/2"),         # two rows
    port_table("pon:1/1/5/1", count=2),               # footer disagrees
    port_table("pon:1/1/5/1") + "\nport count : 1",   # two footers
    "\n".join(port_table("pon:1/1/5/1").splitlines()[4:]),  # header line cut off
    "\n".join(l for l in port_table("pon:1/1/5/1").splitlines() if "count" not in l),  # truncated
])
def test_anything_else_is_not_understood(reply):
    with pytest.raises(UnknownIdentity):
        probes.classify("pon", "1/1/5/1", reply)


def test_alarm_text_after_the_footer_and_spinner_residue_are_ignored():
    reply = port_table("pon:1/1/5/1").replace("pon:1/1/5/1", "-\\|/ pon:1/1/5/1", 1)
    reply += "\n\n26/11/29 19:05:00 major alarm occurred for ont 1/1/7/15/14 (service affecting)\nDEV:user>#"
    assert probes.classify("pon", "1/1/5/1", reply) == "confirmed"


def test_an_error_text_inside_a_table_is_not_a_not_there_answer():
    # A reply with a count footer is judged by its table, never by an error phrase in it.
    reply = port_table("pon:1/1/5/1").replace("port table", "port table invalid token", 1)
    assert probes.classify("pon", "1/1/5/1", reply) == "confirmed"
