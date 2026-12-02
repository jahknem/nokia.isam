# -*- coding: utf-8 -*-
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""A whole refresh in one module call, on one connection (isam_refresh).

The rounds of topology/refresh.py run here back to back: the context read, the
discovery rounds, the configuration reads and the reference rounds, then
``evaluate()``. Every discovery source is read once for the whole run (one
``show interface stack`` for every bridge-port and VLAN-port round of a card); reads
go through isam_read's isolated read path, so every targeted read follows the core
read contract. Only read commands are sent.

The freshness window of the evaluation is the run itself: discovery collected during
the run is fresh for as long as the run took, and nothing from before the run counts.

Several roots in one task (run_roots): the roots run back to back on one connection,
sharing the reply cache, so a command several roots need goes to the device once. A
cached reply costs no command; the discovery records are still produced per root and
round, so each root keeps its own freshness window and its own statistics.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import time
from datetime import datetime, timezone

from ansible_collections.ansible.netcommon.plugins.module_utils.network.common.rm_base.resource_module_base import (
    get_resource_connection,
)
from ansible_collections.nokia.isam.plugins.module_utils.network.isam import read as isam_read
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.read import read_all
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.relations import FAMILIES
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.targeted import TARGETED_GATHER
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import family_reads
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology import refresh
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.discovery import _validate_parent, result
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.identity import UnknownIdentity
from ansible_collections.nokia.isam.plugins.module_utils.network.isam.topology.source_reads import (
    ENUMERATIONS,
    _key,
    enumerate_request,
    plan_round,
    prepare,
    rule_reader,
)

# A refresh never loops forever: discovery has as many rounds as the object model is
# deep, reference rounds as long as definitions name further definitions.
MAX_ROUNDS = 20


class RefreshNotConverged(Exception):
    """Discovery or reference rounds still asked for more after MAX_ROUNDS."""


# Scoped discovery sources whose command is, verbatim, the targeted read of a configuration
# section the run reads for every child found ('info configure bridge port <UNI> flat
# detail': the UNI's bridge port and that bridge port's VLAN ports, and the bridges.port
# section of the bridge port; a test keeps the commands equal). With the run's reply cache
# (RunReads) the configuration read gets the discovery reply, so the scoped reads cost
# nothing extra: a card's bridge and VLAN ports come from them instead of the device-wide
# 'show interface stack' (69 s on ISAM-HOST-01, against 149 bridge-port reads the card's
# configuration reads make anyway).
REPEATED_SCOPED = {
    ("uni", "bridge_port"): "bridges.port",
    ("bridge_port", "vlan_port"): "bridges.port",
}


def repeated_scoped(sections):
    """The REPEATED_SCOPED pairs whose configuration section this refresh reads."""
    wanted = refresh.wanted_sections(sections)
    return frozenset(pair for pair, section in REPEATED_SCOPED.items() if wanted is None or section in wanted)


class RunReads(object):
    """The run's connection with one reply per read command: a command already answered in
    this run is answered from the run (discovery and configuration reads share the device's
    replies, like the discovery sources always did). Only successful replies of
    'info ...'/'show ...' commands are kept; an error reply is read again when asked again.
    The freshness window of a refresh is the run (module docstring), so a reply from earlier
    in the run is as fresh as the run."""

    def __init__(self, connection):
        self._connection = connection
        self._replies = {}
        self.sent = 0  # commands that actually went to the device (a cached reply costs none)

    def get(self, command, *args, **kwargs):
        if args or kwargs or not isinstance(command, str) or not command.startswith(("info ", "show ")):
            self.sent += 1
            return self._connection.get(command, *args, **kwargs)
        if command not in self._replies:
            self.sent += 1
            self._replies[command] = self._connection.get(command)
        return self._replies[command]

    def __getattr__(self, name):
        return getattr(self._connection, name)


class _Sources(dict):
    """The discovery source cache of one task, shared by all its roots: a command - or a
    command that failed - is read once for the whole task, never retried root after root
    (RunReads only caches successful replies). ``used`` names the commands the root being
    run read or took from the cache, so a root served from the cache still reports the
    sources it needed (``stats.source_reads``)."""

    def __init__(self):
        super(_Sources, self).__init__()
        self.used = set()

    def __getitem__(self, key):
        self.used.add(key)
        return dict.__getitem__(self, key)

    def __setitem__(self, key, value):
        self.used.add(key)
        dict.__setitem__(self, key, value)


def _utc(seconds):
    """ISO-8601 UTC with "Z", the form discovery timestamps use."""
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parsed(module, resource, section, reply):
    """(identities the family's parser returns from ``reply``, redacted section items)."""
    registry, _legacy = isam_read._registries()
    if resource not in registry:
        return set(), []
    proxy = isam_read._ReadModule(module, {"state": "gathered", "config": None, "running_config": None},
                                  isam_read.family_argspec(resource))
    facts = {"ansible_network_resources": {}}
    registry[resource](proxy).populate_facts(None, facts, data=reply)
    data = isam_read.redact(facts["ansible_network_resources"].get(resource), isam_read.family_spec(resource))
    field = TARGETED_GATHER[resource][section]
    items = [item for item in isam_read._section_items(data, section)
             if isinstance(item, dict) and item.get(field) not in (None, "")]
    return {str(item[field]) for item in items}, items


def _family_read(module, connection, sources, read, entry):
    """isam_read-shaped result of one family read, or None when the family read failed
    (then every id is read targeted)."""
    command = entry["command"]
    if command not in sources:
        try:
            sources[command] = (connection().get(command), isam_read._now())
        except Exception as exc:
            sources[command] = exc
    cached = sources[command]
    if isinstance(cached, Exception):
        return None
    reply, read_at = cached
    reply = family_reads.despin(reply)  # spinner residue would hide an instance line from parser and prefix
    resource, section, ids = read["resource"], read["section"], read["ids"]
    try:
        parsed_ids, items = _parsed(module, resource, section, reply)
    except Exception:
        return None
    returned, absent, unverified = family_reads.classify(reply, entry, ids, parsed_ids)
    field = TARGETED_GATHER[resource][section]
    keep = {str(identity) for identity in returned}
    return dict(read, status="ok", read="family", command=command, collected_at=read_at, warnings=[],
                data=isam_read._nest(section, [item for item in items if str(item[field]) in keep]),
                returned_ids=returned, confirmed_absent_ids=absent, unverified_ids=unverified)


def configuration_results(module, connection, sources, reads):
    """The results of the configuration reads: a family read where FAMILY_READS says it
    is cheaper, targeted reads (isam_read) for the rest and for every instance a family
    read left unverified. Sections no read can show (relations observable: False) are
    not read; the evaluation names them as not observable."""
    results, targeted, stats = [], [], {"family_reads": 0, "targeted_reads": 0, "not_read": 0}
    for read in reads:
        spec = FAMILIES[read["resource"]]["sections"][read["section"]]
        if spec.get("observable", True) is False:
            stats["not_read"] += 1
            continue
        entry = family_reads.family_read_for(read["resource"], read["section"], read["ids"])
        found = _family_read(module, connection, sources, read, entry) if entry else None
        if found is None:
            targeted.append(read)
            continue
        stats["family_reads"] += 1
        results.append(found)
        if found["unverified_ids"]:
            objects = (read.get("meta") or {}).get("objects") or {}
            targeted.append(dict(read, ids=list(found["unverified_ids"]),
                                 meta=dict(read.get("meta") or {},
                                           objects={value: objects[value] for value in found["unverified_ids"]
                                                    if value in objects})))
    if targeted:
        more, _status = read_all(module, targeted)
        results += more
        stats["targeted_reads"] = len(targeted)
    return results, stats


def run(module, root, sections=None, allow_broad_read=False, data=False, enumeration="source"):
    """The refresh outcome of ``root`` (kind, identity) plus run statistics.

    ``sections``: a partial refresh (see refresh.wanted_sections). ``data``: keep the
    configuration read results in the outcome (``reads``), credentials removed.
    ``enumeration``: 'source' (default, every relation from its declared source), 'probed'
    or 'auto' (docs/probed-enumeration.md).
    """
    outcomes, _stats = run_roots(module, [root], sections=sections, allow_broad_read=allow_broad_read,
                                 data=data, enumeration=enumeration)
    return outcomes[0]


def run_roots(module, roots, sections=None, allow_broad_read=False, data=False, enumeration="source"):
    """The refresh outcome of every root, in the given order, on one connection.

    Every root is checked before any command (a decodable identity, no root twice, at
    least one root; ValueError/UnknownIdentity otherwise). The roots share the run's
    reply cache (RunReads), the discovery ``sources`` cache and the family-read cache,
    so a command several roots need - or one that failed - goes to the device once for
    the whole task. Each outcome is exactly what ``run()`` returns for that root alone,
    its own ``stats`` counting what that root used (a root served from the cache
    reports the reads it took). The freshness window is the whole task: a reply read
    for an earlier root stays as fresh as the task. Returns ``(outcomes, task_stats)``:
    the outcomes and the statistics of the whole task (total ``seconds`` and the
    ``commands_sent`` to the device, which count each shared command once).
    """
    if enumeration not in ENUMERATIONS:
        raise ValueError("enumeration must be one of %s" % ", ".join(ENUMERATIONS))
    refresh.wanted_sections(sections)  # unknown names fail before any read
    pairs = [tuple(root) for root in roots or ()]
    if not pairs:
        raise ValueError("at least one root is required")
    if len(set(pairs)) != len(pairs):
        raise ValueError("a root must not be given twice")
    for pair in pairs:
        _validate_parent(*pair)  # so does an invalid root (UnknownIdentity)
    started = time.time()
    # The reads (isam_read's path, which takes module._connection) and the discovery sources
    # share one connection and its replies (RunReads) - for every root of this task.
    own = getattr(module, "_connection", None) or get_resource_connection(module)
    shared = RunReads(own)
    module._connection = shared
    sources, family_sources = _Sources(), {}
    try:
        outcomes = [_run(module, pair, sections, data, enumeration, shared, allow_broad_read,
                         started, sources, family_sources) for pair in pairs]
        finished = time.time()
    finally:
        module._connection = own
    return outcomes, {"seconds": round(finished - started, 1), "commands_sent": shared.sent}


def _run(module, root, sections, data, enumeration, shared, allow_broad_read, task_started, sources,
         family_sources):
    started = time.time()
    sources.used = set()  # per root: the sources this root reads or takes from the shared cache

    def connection():
        return shared

    repeated = repeated_scoped(sections)
    context_results, _status = read_all(module, refresh.context_reads(root))
    context = refresh.context_from(context_results)

    rule_for = rule_reader(sources, connection, enumeration,
                           context.get("cards") if context.get("read") else {})
    discovery, rounds, probes = [], 0, 0
    while True:
        requests, _unimplemented = refresh.discovery_requests(root, discovery, context, sections, repeated)
        if not requests:
            break
        rounds += 1
        if rounds > MAX_ROUNDS:
            raise RefreshNotConverged("discovery did not converge in %d rounds" % MAX_ROUNDS)
        triples = [(r["kind"], r["identity"], r["child_kind"]) for r in requests]
        scoped, rules, probed = plan_round(triples, sources, enumeration, rule_for, repeated)
        for request in requests:
            key = _key((request["kind"], request["identity"], request["child_kind"]))
            prepared = prepare(request["kind"], request["identity"], request["child_kind"], scoped,
                               rule=rules.get(key), probe=key in probed, fallback=enumeration == "auto")
            probes += len(rules[key]) if key in probed else 0
            try:
                found = enumerate_request(sources, connection, prepared, allow_broad_read)
            except UnknownIdentity:
                # A source reply not understood completely (no footer or terminator,
                # an unrecognized row): this relation is an error, the refresh goes on
                # and names the gap.
                kind, identity, child_kind, adapter = prepared
                found = result(kind, identity, child_kind, "error", command=adapter["command"],
                               read_scope=adapter["read_scope"], error="source_not_understood")
            discovery.append(found)

    objects = refresh.known_objects(root, discovery)
    reads, _needs = refresh.configuration_reads(objects, context, sections)
    results, read_stats = configuration_results(module, connection, family_sources, reads)
    results = context_results + results
    reference_rounds = 0
    while True:
        pending = refresh.pending_reference_reads(results)
        if not pending:
            break
        reference_rounds += 1
        if reference_rounds > MAX_ROUNDS:
            raise RefreshNotConverged("reference reads did not converge in %d rounds" % MAX_ROUNDS)
        more, _status = read_all(module, pending)
        results += more

    finished = time.time()
    outcome = refresh.evaluate(root, discovery, results, now=_utc(finished),
                               max_age_seconds=int(finished - task_started) + 5,
                               collected_since=_utc(task_started - 1), context=context, sections=sections)
    # The record's read time belongs to the run, not to the outcome: it is wall-clock and
    # differs between any two runs of one root (the run's length is in stats.seconds; the
    # freshness decision itself was made above, inside the run).
    outcome["discovery"] = [dict((key, value) for key, value in item.items() if key != "collected_at")
                            for item in discovery]
    drift = [dict(parent=item["parent"], child_kind=item["child_kind"], **item["rule_drift"])
             for item in discovery if item.get("rule_drift")]
    if drift:
        outcome["rule_drift"] = drift
    outcome["stats"] = {
        "seconds": round(finished - started, 1),
        "discovery_rounds": rounds,
        "discovery_requests": len(discovery),
        "source_reads": len(sources.used),
        "configuration_reads": len(reads),
        "family_reads": read_stats["family_reads"],
        "targeted_reads": read_stats["targeted_reads"],
        "sections_not_read": read_stats["not_read"],
        "reference_rounds": reference_rounds,
        "ids_read": sum(len(read.get("ids") or []) for read in reads),
    }
    if enumeration != "source":
        # Only with probing on, so a default run's statistics stay as before. 'probes' counts
        # the planned probes; repeated commands are read once (source_reads).
        outcome["stats"]["probed_relations"] = sum(1 for item in discovery if item.get("read_scope") == "probed")
        outcome["stats"]["probes"] = probes
    if data:
        outcome["reads"] = results
    return outcome
