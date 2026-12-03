# Relations

One file per resource family, named after the family's facts name. It is the only
place that says what the family relates to. The topology catalog
(`topology.export_catalog()`), the graph of an MSAN and the write order are derived
from these files; `targeted.py` names the same instance lists and identities
(`test_relations.py` keeps both in step).

The files are pure data without imports, so tools outside Ansible can read them.
A new file must be added to the import list in `__init__.py`; a test fails otherwise.

```python
RELATIONS = {
    # Family level, all optional except "sections":
    "targeted_writes": True,        # merged/replaced/deleted compare only the named instances
    "read_scope": "whole_node",     # no single-instance read on the device
    "source": "ihub",               # whole-source IHUB read, no targeted gathering
    "settings": ("ageing_time",),   # device-wide settings outside the instance lists
    "profile_references": "qos_profiles",   # options of this family name QoS profiles
    "sections": {
        # One entry per instance list: "config" when the config itself is the list,
        # otherwise the key in the config (dotted for nested keys).
        "interfaces": {
            "identity": "ont_idx",      # field, or list of fields
            "object": "ont",            # address decoder in topology/identity.py
            "creates": True,            # this command creates the object
            "create_defaults": {...},   # values the device sets on a created object itself
        },
    },
}
```

A section names an `"object"` or a `"scope"`:

| Key | Meaning |
| --- | --- |
| `"object"` | The instances address a device object. The value is the address decoder; one decoder can yield several kinds (`interface`: `pon:`, `ont:`, `uni:`, `vlan-port:` ...). |
| `"scope": "device_global"` | Device-wide instances without a physical owner. |
| `"scope": "shared_profile"` | Named definitions other configuration refers to. |
| `"kinds": [kind, ...]` | With `"object"`: the only object kinds the section applies to, where the decoder could address more (e.g. PPPoE per `vlan_port`, not on a `pon:`/`ont:`/`uni:` interface). Without it every kind the decoder yields applies. |
| `"observable": False` | The device accepts the configuration but shows it in no read: no read can show it present or absent, so `isam_refresh` does not read it and names every instance as the gap `not_observable`. |

Relations to other things:

| Key | Meaning |
| --- | --- |
| `"creates": True` | The command creates the object. Every other family addressing that kind configures an existing object and is written after it. At most one section per kind. |
| `"create_defaults": {field: value}` | On a section with `"creates": True`: the values the device gives an object it creates when the creating command does not name them (the live device shows them in its detail read although nothing set them). A wanted value equal to its `create_default` is left out of the creating line when the instance is created (absent from have) - on the write, the check and the offline computation alike; the device brings the value with the object. On an existing object these values are ordinary: a differing one is still set, a named equal one is not reset. |
| `"created_with": [{"prefix", "object", "default", "default_if"?, "created_by"?}]` | The device creates the entry itself with the named object (and removes it with it). An entry applies to the instances addressing that object; `prefix` is their address prefix where they have one. Only an entry equal to `default` may be left out of a change set; any other was customized. `"default": None`: the default is not recorded (e.g. card-specific), so no entry counts as default. |
| `"default_if": {field: {"object", "field", "value"}}` | Inside a `"created_with"` entry: a field of its `default` the device sets only under a condition - the creating step creates an instance of object kind `"object"` (the entry's own object or one of its topology ancestors) whose own config entry in the creating section carries `"field"` equal to `"value"` (e.g. the `ont:` interfaces' `admin_up` follows the ONT's `admin_state`). The condition is not met, or the object is not created by the call: that field is not assumed. |
| `"created_by": {"parent_created": True}` | Inside a `"created_with"` entry whose object kind no section `"creates"`: the object exists with its direct topology parent - it comes up once an earlier step of the call creates that parent (the UNI exists with its ONT slot; the parent rule is `topology/identity.parent_of`). |
| `"created_by": {"join": {"section", "port", "vlan"}}` | Inside a `"created_with"` entry whose object kind no section `"creates"`: the object exists with every value another section attaches - an earlier merged/replaced step of the call writes an entry of `"section"` whose `"port"` field names the port and whose `"vlan"` rule (a `"requires" "need"` of the `"from"` form: `"from"`, `"value"`, `"else"`) derives the attached values from that entry. The VLAN joining a bridge port brings its `vlan-port:` interface and its `vlan:` QoS entry. |
| `"references": {option: "family.section"}` | The option names an instance of that section. |
| `"requires": [{"section", "kind", "for", "evidence", "need"}]` | That section must be written first and removed last: optionally only its instances addressing object kind `kind`, and only for this section's instances addressing kind `for`. The evidence is data: it is shown on the edge of the dependency graph. An entry with a `"need"` states which concrete object an instance of this section requires (below); `isam_change` checks those requirements against the device before anything is computed. An entry without a `"need"` is a pure ordering rule: it keeps its place in the step order and is never an existence check. |
| `"unique": [{"field", "scope", "evidence"}]` | A field the device takes once per `scope` instance (`"pon"`: the PON the instance addresses, the first four tokens of an ONT index). `isam_change` reads the family once before writing and refuses an entry whose value another instance of the same scope has (on the device, or created by an earlier entry of the same call), instead of letting the device fail the command. |
| `"read_only": {kind: [option]}` | Options the device shows in the configuration of that kind but refuses to set there; the module never sends them. |
| `"refuses": {kind: {option: reason}}` | Options the device never accepts on instances addressing that kind of object (conditional refusals are not listed). `"user_port"` stands for a bare port address where all its candidate objects refuse the same. The module refuses them before writing, so check mode reports them. |

A family without instance lists has `"sections": {}`: one device-wide settings block.

An instance requirement (`"need"` in a `"requires"` entry) states the concrete
object an instance needs on the device, as `isam_change` derives it from the
entry itself. Like every rule here it is data, never family knowledge in the
consumer; the requirement is checked in check mode, offline and before a write.
A need of the `from` form *without* `have` whose `section` is another family's
section is also a dependency of a refreshed subtree: `isam_refresh` reads the
objects it derives (the VLANs a bridge port joins) by exact identity, like the
profiles the configuration names. Both consumers apply the derivation in one
place (`topology/needs.py`).
Step order decides what the call itself provides: an object a step up to the
needing one (or that step itself — a family orders its parts inside a step)
brings counts as present, what an earlier step removes is missing for a later
step, and what only a later step brings is missing unless the device has it
already (with `operations` the caller's step order is the device order):

| `"need"` key | Meaning |
| --- | --- |
| `{"ancestor": kind}` | The instance requires its parent of object kind `kind` (found through the topology's identity rules): an ONT slot needs its ONT. The required object's existence read is the section that creates that kind. |
| `{"from": option, "value": option?, "else": option?}` | The required object is named by the entry's `option` (each element of a list option names one); where an element is a mapping, `value` names the object when the element carries it, else `else`. The required object lives in the entry's `section`. |
| `{"from": ..., "have": {list_option: option}}` | Same derivation, and what satisfies it: the required entry must carry every `list_option` with one element carrying `option` (a plain entry without it is not enough). |
| `{"references": True}` | Every option of the family's `profile_references` rules that names a QoS profile is a requirement of the instance carrying it, the profile chains of created profiles included. |
| `gate: kind` (next to `from`) | The rule is checked only where the instance's ancestor of that kind is confirmed on the device (a live rule verified on provisioned objects only); the call creating the ancestor does not open it: a fresh provisioning writes the entries in order and the device judges the attachment itself. |

State the evidence in a comment above the entry: the command syntax of the device
help, the document section, or the live check with device and date. An entry
without evidence does not belong here; what cannot be placed is refused by the
consumers, never guessed.
