"""Applying a relations "need" of the ``from`` form: the objects one entry requires.

relations/*.py is pure data; this is the one place that derives the concrete required
objects from an entry as its section's "need" rule says. Both consumers take it from
here: the isam_change requirements preflight (change.py) and the refresh's reference
closure (refresh.py), so a rule such as the VLANs a bridge port joins is applied
identically in both.
"""


def derived_targets(need, item):
    """The concrete objects one entry requires, as the relation's "need" rule says: the value of
    the "from" field (each element of a list), the "value" field of an element when it names one,
    else its "else" field."""
    value = item.get(need["from"]) if need.get("from") else None
    out = []
    for element in value if isinstance(value, list) else [value]:
        if element is None:
            continue
        if isinstance(element, dict):
            chosen = None
            if need.get("value") and element.get(need["value"]) not in (None, ""):
                chosen = element[need["value"]]
            elif need.get("else") and element.get(need["else"]) not in (None, ""):
                chosen = element[need["else"]]
        else:
            chosen = element
        if chosen not in (None, "") and chosen not in out:
            out.append(chosen)
    return out
