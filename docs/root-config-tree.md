# Root config tree and gap report

## The tree

`plugins/module_utils/network/isam/config_tree.py` parses a whole flat
configuration (`info configure flat`, or `info configure detail flat`) into a
nested, lossless tree of the CLI path: every `configure` line is kept at the
leaf of its path (keywords and identities), together with its parsed attributes.

    - isam_facts:
        gather_subset: ["!all", "config_tree"]   # config_tree_detail: true for the detail read

The facts are `ansible_net_config_tree` (the tree) and
`ansible_net_config_tree_source` (the command, and the statement that the flat
root read is not the complete configuration: the iHub service domains are
separate reads). The subset is opt-in; `all` stays the operational fact set.

The tree is the schema-less root view; the resource families remain the typed
view of the parts they model. The path/attribute split works in three layers:

1. `config_grammar.py` -- nodes compiled from the CLI help by
   `tools/compile_config_grammar.py` give the exact path structure (keywords,
   identity slots) and the attribute keywords (`source: grammar`).
2. `config_tree_metadata.py` -- resource-backed metadata supplements missing
   grammar for security, profile and timing nodes (`source: resource`).
3. A learned fallback -- lines without a known node are split at the first
   identity token, and sub-nodes (`queue 0`, `tc-layer`, ...) are learned per
   node type across the whole input (`source: heuristic`, plus `+subnode`).

Secrets are masked in the tokens *before* any structuring: cleartext values
behind secret keywords, `encrypted:` credentials and known secrets wherever they
reappear are replaced by `<redacted>` in path keys, attributes and stored lines
alike. Only device-masked placeholders such as `plain:******` are kept. Leaves
carry `attrs`, `lines`, `node` and `source`; unknown syntax keeps its redacted
CLI lines even where the inferred nesting is approximate.

## The gap report

`tools/gap_report.py` compares the two views: which lines no resource family
claims (against the `RESOURCE_CONFIG_PREFIXES` ownership in `facts_base.py`),
and which attributes of the claimed lines are not options in the owning
family's argspec. Explicit CLI-name spellings that intentionally differ from
the stable option names are scoped per family/node in
`config_tree_metadata.OPTION_NAMES`; every target must exist in the argspec.

    PYTHONPATH=<collection tree> python tools/gap_report.py <capture.txt> [--json] [--top N]

It prints CLI keyword names and counts only -- values never leave the report.
Review before sharing: on unknown syntax a lowercase identity can still be
mistaken for a keyword. A family listed with unmodelled attributes is a real
gap in that family (or an attribute the family reads through a schema-less
dict); the report is the work list, not the model.

The tree and the report are guarded by
`tests/unit/modules/network/isam/test_config_tree.py`, which replays the
private lab captures when `ISAM_ROOT_CAPTURES` is set: the parse must be
lossless, no known secret may survive anywhere in the tree, and the capture's
gap report must show no gap beyond the known ones (counts only -- capture
content is never printed). The known gaps are a ratchet in
`tests/unit/modules/network/isam/config_tree_known_gaps.py`: CLI node and
attribute keywords only, never a value. A new gap fails the test; a gap a family
has since modelled may simply be removed from the list. On 2026-12-02 the lab
captures showed one unclaimed node (`mcast capacity`) and 160 unmodelled
attributes in 32 nodes (system, igmp/mcast, xstp, some bridge port attributes,
xdsl bonding): the work list for the families.
