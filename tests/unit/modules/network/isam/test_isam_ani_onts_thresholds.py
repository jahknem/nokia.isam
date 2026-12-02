"""isam_ani_onts: thresholds of an existing tca-thresh entry are compared."""
from .module_runner import run_module

from ansible_collections.nokia.isam.plugins.module_utils.network.isam.rm_templates.ani_onts import (
    Ani_ontsTemplate,
)

ONT = "1/1/6/1/1"
# Created with every ONT (lab ISAM, 2026-11-27): the whole read shows the
# bare entry; thresholds appear once set.
BARE = "configure ani ont tca-thresh %s\n" % ONT
SET = "configure ani ont tca-thresh %s lower-optical-th -28\n" % ONT
SET_BOTH = "configure ani ont tca-thresh %s lower-optical-th -30 upper-optical-th -8\n" % ONT




def test_merged_sets_a_threshold_on_an_existing_entry(monkeypatch):
    result = run_module(monkeypatch, "isam_ani_onts",
                        {"state": "merged", "config": [{"ont_idx": ONT, "lower_optical_th": "-28"}]}, BARE)
    assert result["commands"] == ["configure ani ont tca-thresh %s lower-optical-th -28" % ONT]


def test_merged_with_the_set_value_is_idempotent(monkeypatch):
    result = run_module(monkeypatch, "isam_ani_onts",
                        {"state": "merged", "config": [{"ont_idx": ONT, "lower_optical_th": "-28.0"}]}, SET)
    assert result["commands"] == []


def test_replaced_resets_an_unrequested_threshold(monkeypatch):
    result = run_module(monkeypatch, "isam_ani_onts",
                        {"state": "replaced", "config": [{"ont_idx": ONT}]}, SET_BOTH)
    # back to the defaults together: upper must never be below lower (GPON MGT error 238)
    assert result["commands"] == ["configure ani ont tca-thresh %s no lower-optical-th no upper-optical-th" % ONT]


def test_merged_creates_a_missing_entry(monkeypatch):
    result = run_module(monkeypatch, "isam_ani_onts", {"state": "merged", "config": [{"ont_idx": ONT}]}, "")
    assert result["commands"] == ["configure ani ont tca-thresh %s" % ONT]


def test_deleted_resets_the_entry_instead_of_removing_it(monkeypatch):
    # Lab: "no tca-thresh" leaves the entry (it lives as long as its ONT).
    result = run_module(monkeypatch, "isam_ani_onts", {"state": "deleted", "config": [{"ont_idx": ONT}]}, SET)
    assert result["commands"] == ["configure ani ont tca-thresh %s no lower-optical-th" % ONT]


def test_deleted_of_an_entry_at_its_defaults_sends_nothing(monkeypatch):
    result = run_module(monkeypatch, "isam_ani_onts", {"state": "deleted", "config": [{"ont_idx": ONT}]}, BARE)
    assert result["commands"] == []


def test_overridden_resets_unrequested_entries(monkeypatch):
    other = "configure ani ont tca-thresh 1/1/6/1/2 upper-optical-th -8\n"
    result = run_module(monkeypatch, "isam_ani_onts", {"state": "overridden", "config": [{"ont_idx": ONT}]}, BARE + other)
    assert result["commands"] == ["configure ani ont tca-thresh 1/1/6/1/2 no upper-optical-th"]


# --- the way the device prints a threshold -------------------------------------------------
# The flat read prints "lower-optical-th -28"; the parse keeps the number as a float, so
# a value read as -28 came back rendered "-28.0" (live, ISAM-LAB-01 2026-12-02). The
# template renders whole numbers as the device prints them; real fractions (-25.5) keep
# their decimals.

def _parse(line):
    return Ani_ontsTemplate(lines=[line]).parse()[ONT]


def test_render_prints_a_whole_threshold_as_the_device_does():
    render = Ani_ontsTemplate().render
    assert render({"ont_idx": ONT, "tca_thresh": True, "lower_optical_th": -28.0, "upper_optical_th": -8.0},
                  "tca_thresh") == "configure ani ont tca-thresh %s lower-optical-th -28 upper-optical-th -8" % ONT
    assert render({"ont_idx": ONT, "tca_thresh": True, "lower_optical_th": -25.5, "rssi_profile": 12},
                  "tca_thresh") == "configure ani ont tca-thresh %s lower-optical-th -25.5 rssi-profile 12" % ONT
    assert render({"ont_idx": ONT, "tca_thresh": True, "lower_optical_th": "-28.0"},
                  "tca_thresh") == "configure ani ont tca-thresh %s lower-optical-th -28" % ONT


def test_rendered_state_prints_whole_thresholds_without_the_zero_tail(monkeypatch):
    result = run_module(monkeypatch, "isam_ani_onts",
                        {"state": "rendered", "config": [{"ont_idx": ONT, "lower_optical_th": "-28.0",
                                                          "upper_optical_th": "-25.5"}]}, "")
    assert result["rendered"] == ["configure ani ont tca-thresh %s lower-optical-th -28 upper-optical-th -25.5" % ONT]


def test_a_threshold_survives_parse_render_parse():
    parsed = _parse("configure ani ont tca-thresh %s lower-optical-th -28 upper-optical-th -25.5 rssi-profile 12" % ONT)
    assert parsed["lower_optical_th"] == -28.0  # the parse is a number (test_device_fixtures pins the float form)
    rendered = Ani_ontsTemplate().render(dict(parsed), "tca_thresh")
    assert rendered == "configure ani ont tca-thresh %s lower-optical-th -28 upper-optical-th -25.5 rssi-profile 12" % ONT
    assert _parse(rendered) == parsed
