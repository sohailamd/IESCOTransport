from collections import defaultdict
from django import template

register = template.Library()


@register.filter
def hierarchical_offices(offices):
    """Order each parent before its children, with safe handling of orphan/cyclic data."""
    offices = sorted(offices, key=lambda office: (office.name.casefold(), office.code.casefold()))
    ids = {office.pk for office in offices}
    children = defaultdict(list)
    roots = []
    for office in offices:
        if office.parent_id in ids:
            children[office.parent_id].append(office)
        else:
            roots.append(office)
    result, visited = [], set()
    for root in roots + offices:
        pending = [(root, 0, [])]
        while pending:
            office, depth, parents = pending.pop()
            if office.pk in visited:
                continue
            visited.add(office.pk)
            trail = parents + [office.name]
            result.append({"office": office, "indent": "\u00a0" * (depth * 4),
                           "branch": "\u21b3 " if depth else "", "trail": " > ".join(trail)})
            pending.extend((child, depth + 1, trail) for child in reversed(children[office.pk]))
    return result


@register.filter
def lookup(mapping, key):
    return mapping.get(key, "")
