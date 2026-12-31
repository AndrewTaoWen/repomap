"""Per-function numbers for the readable Graph tab, read from the code graph (.repomap/graph.db) and git.

Each unit is a function or a module's top-level code. Nested code (genexprs, lambdas, inner defs) folds into the
function that holds it, as on the map page.

  references   distinct places that refer to it directly: functions that call it (seen in tests or read from
               source) and tests that call it themselves (references_from_tests counts those tests alone)
  dependents   distinct functions that reach it through any chain of calls: what may break when it changes
  reach        distinct functions that run underneath it in the recorded tests (the call order in test_calls).
               Pipelines reach far, helpers reach little. Code no test runs falls back to the source arrows.
  tested       the tracer saw it run (module code runs at import, so it counts)
  tests        tests that run any line of it
  calls        how many times the traced suite called it
  changes      commits in the git window that edited its lines
  pace         slow (many dependents, unchanged in the window), fast (changed 2+ times) or ordinary
"""
import json, os, re, subprocess
from collections import defaultdict
from pathlib import Path

from . import graph

DEFAULT_SINCE = "12 months ago"
CALL_KINDS = ("calls", "calls_by_name")


def unit(key):
    """The unit a key counts towards: nested code objects fold into the function that holds them."""
    return key.split(".<locals>.", 1)[0] if ".<locals>." in key else key


def units(db):
    """key -> (kind, traced) for every function and module's top-level code, nested code left out."""
    return {key: (kind, bool(traced)) for key, kind, traced in db.execute(
        "SELECT key, kind, traced FROM dots WHERE kind IN ('function', 'module_level')") if "<locals>" not in key}


def closure(start, neighbours):
    """Everything reachable from start (start itself left out)."""
    seen, todo = set(), [start]
    while todo:
        for nxt in neighbours.get(todo.pop(), ()):
            if nxt not in seen and nxt != start:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def reach_counts(neighbours):
    """{node: len(closure(node, neighbours))} for every node at once. Nodes that reach each other (a cycle) share
    what they reach, so it works on those groups: each group's reach is a bit set built from the groups below it.
    PySpark has 25,000 functions, where one closure per function took seconds."""
    nodes = set(neighbours) | {n for targets in neighbours.values() for n in targets}
    # Tarjan's strongly connected components, without recursion; components come out callees first
    index, low, on_stack, stack, components, group_of = {}, {}, set(), [], [], {}
    counter = 0
    for root in sorted(nodes):
        if root in index:
            continue
        work = [(root, iter(sorted(neighbours.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, targets = work[-1]
            advanced = False
            for nxt in targets:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(neighbours.get(nxt, ())))))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                members = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    members.append(member)
                    if member == node:
                        break
                for member in members:
                    group_of[member] = len(components)
                components.append(members)
    bit = {node: 1 << number for number, node in enumerate(sorted(nodes))}
    own, below = [], []
    for number, members in enumerate(components):  # callees' groups always come before their callers'
        bits = 0
        for member in members:
            bits |= bit[member]
        under = 0
        for member in members:
            for nxt in neighbours.get(member, ()):
                other = group_of[nxt]
                if other != number:
                    under |= own[other] | below[other]
        own.append(bits)
        below.append(under)
    counts = {}
    for node in nodes:
        number = group_of[node]
        inside = own[number] & ~bit[node] if len(components[number]) > 1 else 0
        counts[node] = (inside | below[number]).bit_count()
    return counts


def call_maps(db):
    """(callers, callees) between units over the arrows impact uses: runtime calls, plus source calls for code no
    test ran."""
    callers, callees = defaultdict(set), defaultdict(set)
    for src, dst in db.execute("SELECT src, dst FROM effective_arrows WHERE kind IN (%s)"
                               % ",".join("?" * len(CALL_KINDS)), CALL_KINDS):
        src, dst = unit(src), unit(dst)
        if src != dst and ":" in src:
            callers[dst].add(src)
            callees[src].add(dst)
    return callers, callees


def traced_reach(db):
    """unit -> distinct units that ran underneath it, over every recorded test's call tree."""
    reach = defaultdict(set)
    rows_by_test = defaultdict(list)
    # step rows (a test's clicks and typing) are headings, not code: they are left out
    for test, seq, parent, function in db.execute("SELECT test, seq, parent_seq, function FROM test_calls "
                                                  "WHERE kind != 'step' "
                                                  "ORDER BY test, seq"):
        rows_by_test[test].append((seq, parent, unit(function)))
    for rows in rows_by_test.values():
        below = {}
        for seq, parent, function in reversed(rows):  # seq is pre-order, so children come after their parent
            mine = below.pop(seq, set())
            reach[function] |= mine - {function}
            if parent is not None:
                below.setdefault(parent, set()).update(mine | {function})
    return reach


def read_blobs(specs, cwd="."):
    """{'REV:PATH': text} for many file versions through one 'git cat-file --batch'; missing ones are left out."""
    if not specs:
        return {}
    out = subprocess.run(["git", "cat-file", "--batch"], cwd=cwd, input="\n".join(specs).encode() + b"\n",
                         capture_output=True).stdout
    texts, at = {}, 0
    for spec in specs:
        end = out.index(b"\n", at)
        header = out[at:end].split()
        at = end + 1
        if len(header) < 3 or header[1] != b"blob":  # "<spec> missing", or not a file
            continue
        size = int(header[2])
        texts[spec] = out[at:at + size].decode("utf-8", errors="replace")
        at += size + 1
    return texts


def git_changes(db, since=DEFAULT_SINCE, cwd="."):
    """(unit -> commits that edited it, commits looked at). since=None reads all history."""
    from .cli import functions
    meta = dict(db.execute("SELECT key, value FROM meta"))
    package = Path(cwd, meta.get("package") or ".").resolve()

    def git(*args):
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout

    top = git("rev-parse", "--show-toplevel").strip()
    if not top:
        return {}, 0
    base = os.path.relpath(package.parent, top)
    strip = "" if base == "." else base.rstrip("/") + "/"
    window = [f"--since={since}"] if since else []
    scope = os.path.relpath(package, top)
    # one 'git log -p' for every commit's hunks, then one 'git cat-file --batch' for every file version they touch:
    # two git processes in all, instead of two per commit and file (PySpark: 1,289 git runs)
    log = git("log", "--format=commit %H", "--no-renames", "-U0", *window, "--", scope)
    commits, hunks = [], {}  # hunks: sha -> path -> (old lines, new lines)
    old_path = new_path = None
    for line in log.splitlines():
        if re.fullmatch(r"commit [0-9a-f]{40,64}", line):
            commits.append(line[7:])
            hunks[commits[-1]] = defaultdict(lambda: ([], []))
            old_path = new_path = None
        elif line.startswith("--- "):
            old_path = line[6:] if line.startswith("--- a/") else None
        elif line.startswith("+++ "):
            new_path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@") and commits:
            old, new = line.split()[1:3]
            for side, spec, path in ((0, old[1:], old_path), (1, new[1:], new_path)):
                if path and path.endswith(".py") and path.startswith(strip):
                    start, _, count = spec.partition(",")
                    count = int(count) if count else 1
                    hunks[commits[-1]][path][side].extend(range(int(start), int(start) + max(count, 1)))
    wanted = sorted({f"{rev}:{path}" for sha, by_path in hunks.items() for path, (old_lines, new_lines) in by_path.items()
                     for rev, lines in ((f"{sha}^", old_lines), (sha, new_lines)) if lines})
    sources = read_blobs(wanted, cwd)
    changes = defaultdict(set)
    for sha, by_path in hunks.items():
        for path, (old_lines, new_lines) in by_path.items():
            rel = path[len(strip):]
            for rev, lines in ((f"{sha}^", old_lines), (sha, new_lines)):
                if not lines:
                    continue
                owner = {}  # line -> innermost function: spans are sorted so inner ones come later and win
                for start, end, qualname in functions(sources.get(f"{rev}:{path}", ""), path):
                    owner.update(dict.fromkeys(range(start, end + 1), qualname))
                for number in lines:
                    qualname = owner.get(number)
                    changes[unit(f"{rel}:{qualname}" if qualname else f"{rel}:<module>")].add(sha)
    return changes, len(commits)


def pace(dependents, changes, slow_floor):
    if changes >= 2:
        return "fast"
    if changes == 0 and dependents >= slow_floor:
        return "slow"
    return "ordinary"


def metrics(db, memory=None, since=DEFAULT_SINCE, cwd="."):
    """Every unit's numbers. memory (memory.json) adds runtime call counts; since=None reads all git history."""
    kinds = units(db)
    callers, callees = call_maps(db)
    references = defaultdict(set)
    for src, dst in db.execute("SELECT src, dst FROM arrows WHERE kind IN (%s)" % ",".join("?" * len(CALL_KINDS)),
                               CALL_KINDS):
        if ":" in src and unit(src) != unit(dst):
            references[unit(dst)].add(unit(src))
    from_tests = defaultdict(set)
    for test, function in db.execute("SELECT DISTINCT test, function FROM test_calls WHERE parent_seq IS NULL "
                                     "AND kind != 'step'"):
        references[unit(function)].add(test)
        from_tests[unit(function)].add(test)
    tests = defaultdict(set)
    for test, function in db.execute("SELECT test, function FROM covers"):
        tests[unit(function)].add(test)
    calls = defaultdict(int)
    for key, info in (memory or {}).get("functions", {}).items():
        calls[unit(key)] += info.get("calls", 0)
    reach = traced_reach(db)
    changes, commits = git_changes(db, since, cwd)
    dependents, source_reach = reach_counts(callers), reach_counts(callees)
    rows = []
    for key in sorted(kinds):
        kind, traced = kinds[key]
        downstream = len(reach.get(key, ())) if traced else source_reach.get(key, 0)
        rows.append(dict(key=key, kind=kind, tested=traced, references=len(references[key]),
                         references_from_tests=len(from_tests[key]),
                         dependents=dependents.get(key, 0), reach=downstream,
                         reach_from="tests" if traced else "source", tests=len(tests[key]), calls=calls[key],
                         changes=len(changes.get(key, ()))))
    with_dependents = sorted(row["dependents"] for row in rows if row["dependents"])
    slow_floor = max(3, with_dependents[3 * len(with_dependents) // 4]) if with_dependents else 3
    for row in rows:
        row["pace"] = pace(row["dependents"], row["changes"], slow_floor)
    return dict(since=since or "all history", commits=commits, slow_floor=slow_floor, functions=rows)


def load_memory(cwd="."):
    path = Path(cwd, ".repomap/memory.json")
    return json.loads(path.read_text()) if path.exists() else None
