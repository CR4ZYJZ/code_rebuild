"""Dependency-first review batches and observed cross-package function pairs."""
from collections import Counter
from .focus import layers


def schedule(packages,crossings):
    links={(e["target_package"],e["source_package"]) for e in crossings}
    stages,cycles=layers(packages,links)
    return dict(stages=stages,cycles=cycles)


def coverage(crossings,baseline,candidate):
    # Group repeated static sites by function pair. Never infer a call from
    # adjacency in a flat trace, where siblings can run one after another.
    expected={(e["source"],e["target"]) for e in crossings}
    def inspect(rows):
        return [[(a,b) for a,b in row["direct"] if (a,b) in expected] for row in rows]
    before,after=inspect(baseline),inspect(candidate)
    counts=Counter(pair for calls in before for pair in calls)
    pairs=[dict(source=a,target=b,hits=counts[a,b]) for a,b in sorted(expected)]
    status="covered" if counts.keys()==expected and baseline else "unobserved"
    if before!=after:
        status="different"
    return dict(status=status,pairs=pairs,observed=len(counts),expected=len(expected))
