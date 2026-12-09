"""Coupling groups: every function in exactly one group, the same graph gives the same groups, and functions that
call each other end up together."""
import json

from conftest import repomap
from repomap import coupling


def test_every_function_in_one_group_and_stable(shop):
    repomap(shop, "graph", "update")
    first = json.loads(repomap(shop, "graph", "groups", "--json"))
    second = json.loads(repomap(shop, "graph", "groups", "--json"))
    assert first == second
    members = [key for group in first for key in group["members"]]
    assert len(members) == len(set(members)) == 24


def test_callers_and_callees_group_together(shop):
    """total calls bulk_discount, apply_coupon and tax_for, so they share a group. Module code nobody calls stays
    with its own file."""
    repomap(shop, "graph", "update")
    groups = json.loads(repomap(shop, "graph", "groups", "--json"))
    group_of = {key: group["id"] for group in groups for key in group["members"]}
    total = group_of["shopkit/checkout.py:total"]
    assert {group_of[key] for key in ("shopkit/discounts.py:bulk_discount", "shopkit/discounts.py:apply_coupon",
                                      "shopkit/tax.py:tax_for")} == {total}
    alone = next(group for group in groups if group["members"] == ["shopkit/tax.py:<module>"])
    assert alone["name"] == "shopkit/tax.py"


def test_merge_is_order_independent():
    """Two triangles joined by one arrow split into the two triangles, whatever order the arrows come in."""
    arrows = [("a", "b"), ("b", "c"), ("a", "c"), ("x", "y"), ("y", "z"), ("x", "z"), ("c", "x")]
    forward = coupling.merge({arrow: 1.0 for arrow in arrows})
    backward = coupling.merge({arrow: 1.0 for arrow in reversed(arrows)})
    assert forward == backward
    assert len({forward[n] for n in "abc"}) == 1 and len({forward[n] for n in "xyz"}) == 1
    assert forward["a"] != forward["x"]


def reference_merge(edges):
    """The plain version of greedy modularity merging: rescan every pair after each merge. Slow, but obviously
    right, so the fast version must give exactly the same groups."""
    from collections import defaultdict
    total = sum(edges.values())
    if not total:
        return {}
    e, a = defaultdict(dict), defaultdict(float)
    for (x, y), w in edges.items():
        share = w / (2 * total)
        e[x][y] = e[x].get(y, 0) + share
        e[y][x] = e[y].get(x, 0) + share
        a[x] += share
        a[y] += share
    members = {node: [node] for node in a}
    while True:
        best = None
        for i in sorted(e):
            for j in sorted(e[i]):
                if i < j:
                    gain = round(2 * (e[i][j] - a[i] * a[j]), 12)
                    if gain > 1e-12 and (best is None or gain > best[0]):
                        best = (gain, i, j)
        if best is None:
            break
        _, i, j = best
        for k, share in e.pop(j).items():
            e[k].pop(j, None)
            if k != i:
                e[i][k] = e[i].get(k, 0) + share
                e[k][i] = e[k].get(i, 0) + share
        e[i].pop(i, None)
        a[i] += a.pop(j)
        members[i] += members.pop(j)
    return {node: community for community, nodes in members.items() for node in nodes}


def test_fast_merge_gives_the_same_groups_as_rescanning_every_pair():
    import random
    for seed in range(150):
        rng = random.Random(seed)
        size = rng.randint(4, 60)
        edges = {}
        for _ in range(rng.randint(3, 200)):
            x, y = sorted(rng.sample(range(size), 2))
            pair = (f"f{x:03d}", f"f{y:03d}")
            edges[pair] = edges.get(pair, 0) + rng.choice([1.0, 1.0, 2.0])
        assert coupling.merge(edges) == reference_merge(edges), f"seed {seed}"


def test_merge_handles_thousands_of_functions_quickly():
    """12,000 arrows between 4,000 functions: about 15 s when every pair was rescanned, well under 2 s now."""
    import random, time
    rng = random.Random(1)
    edges = {}
    for _ in range(12000):
        x, y = sorted(rng.sample(range(4000), 2))
        edges[(f"f{x:05d}", f"f{y:05d}")] = 1.0
    started = time.perf_counter()
    groups = coupling.merge(edges)
    assert time.perf_counter() - started < 2
    assert len(set(groups.values())) < 4000
