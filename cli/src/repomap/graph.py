"""The code graph: one SQLite file (.repomap/graph.db) that merges what the tests ran with what the source says.

Two layers of arrows share one set of dots:
  runtime  call edges the tracer saw while the suite ran (memory.json "edges"). The source of truth.
  static   calls, imports and subclasses read from the source (repomap.static). A fallback: a static call arrow
           counts only when no test ever ran its caller. imports/inherits have no runtime twin, so they always count,
           and so do renders (a React component's JSX uses another component: '<LineItem />' in CartPage).

Tables
  dots(key, kind, parent, file, start, end, traced)       module | module_level | class | function; parent links
                                                          give roll-ups to class, module and file
  arrows(src, dst, kind, source, file)                    file = the file the arrow was read from (src's file)
  tests(test, outcome)
  covers(test, function, lines)                           lines = JSON list of line numbers that test ran there
  test_runs(test, steps, truncated, call_seq, teardown_seq)  call order per test, capped (see repomap_trace);
                                                          rows before call_seq ran in setup, from teardown_seq on in teardown
  test_calls(test, seq, depth, parent_seq, function, args, ret, raised, kind, info)   a view over call_rows,
                                                          which stores each distinct test, function and value once in
                                                          strings. kind is 'call', or for React 'render' or 'effect';
                                                          info is that row's JSON details (render count, why, state)
  files(file, hash)                                       what the static layer was built from
  meta(key, value)                                        commit, built time, package, language
View
  effective_arrows                                        the arrows impact walks: runtime + static fallback

Values in test_calls come from the test suite and can contain fixture secrets. graph.db is local data.
"""
import hashlib, json, re, sqlite3, time
from pathlib import Path

from . import lang, lines

DB = Path(".repomap/graph.db")
CALL_KINDS = ("calls", "calls_by_name")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dots(key TEXT PRIMARY KEY, kind TEXT NOT NULL, parent TEXT, file TEXT NOT NULL,
                                start INT, "end" INT, traced INT NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS arrows(src TEXT NOT NULL, dst TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
                                  file TEXT NOT NULL, PRIMARY KEY(src, dst, kind, source));
CREATE INDEX IF NOT EXISTS arrows_dst ON arrows(dst);
CREATE INDEX IF NOT EXISTS arrows_file ON arrows(file);
CREATE TABLE IF NOT EXISTS tests(test TEXT PRIMARY KEY, outcome TEXT);
CREATE TABLE IF NOT EXISTS covers(test TEXT NOT NULL, function TEXT NOT NULL, lines TEXT NOT NULL,
                                  PRIMARY KEY(test, function));
CREATE INDEX IF NOT EXISTS covers_function ON covers(function);
CREATE TABLE IF NOT EXISTS test_runs(test TEXT PRIMARY KEY, steps INT NOT NULL, truncated INT NOT NULL,
                                     call_seq INT, teardown_seq INT);
CREATE TABLE IF NOT EXISTS strings(id INTEGER PRIMARY KEY, hash INT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS strings_hash ON strings(hash);
CREATE TABLE IF NOT EXISTS call_rows(test INT NOT NULL, seq INT NOT NULL, depth INT NOT NULL, parent_seq INT,
                                     function INT NOT NULL, args INT, ret INT, raised INT, info INT,
                                     PRIMARY KEY(test, seq)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS call_rows_function ON call_rows(function);
CREATE VIEW IF NOT EXISTS test_calls AS
  SELECT t.text AS test, c.seq, c.depth, c.parent_seq, f.text AS function, a.text AS args, r.text AS ret,
         x.text AS raised, COALESCE(json_extract(i.text, '$.kind'), 'call') AS kind, i.text AS info
    FROM call_rows c JOIN strings t ON t.id = c.test JOIN strings f ON f.id = c.function
    LEFT JOIN strings a ON a.id = c.args LEFT JOIN strings r ON r.id = c.ret LEFT JOIN strings x ON x.id = c.raised
    LEFT JOIN strings i ON i.id = c.info;
CREATE TABLE IF NOT EXISTS files(file TEXT PRIMARY KEY, hash TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE VIEW IF NOT EXISTS effective_arrows AS
  SELECT src, dst, kind, source FROM arrows WHERE source = 'runtime'
  UNION
  SELECT a.src, a.dst, a.kind, a.source FROM arrows a
   WHERE a.source = 'static'
     AND (a.kind NOT IN ('calls', 'calls_by_name')
          OR NOT EXISTS (SELECT 1 FROM dots d WHERE d.key = a.src AND d.traced = 1));
"""


def connect(path=DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    old = db.execute("SELECT type FROM sqlite_master WHERE name = 'test_calls'").fetchone()
    if old and old[0] == "table":  # a graph from before values were stored once: move its rows over
        db.execute("ALTER TABLE test_calls RENAME TO old_test_calls")
        db.execute("DROP INDEX IF EXISTS test_calls_function")
    columns = [row[1] for row in db.execute("PRAGMA table_info(call_rows)")]
    if columns and "info" not in columns:  # a graph from before React renders: add the column, rebuild the view
        db.execute("ALTER TABLE call_rows ADD COLUMN info INT")
        db.execute("DROP VIEW IF EXISTS test_calls")
    db.executescript(SCHEMA)
    if old and old[0] == "table":
        migrate_calls(db)
    have = {row[1] for row in db.execute("PRAGMA table_info(test_runs)")}
    for column in ("call_seq", "teardown_seq"):  # graphs built before setup and teardown were told apart
        if column not in have:
            db.execute(f"ALTER TABLE test_runs ADD COLUMN {column} INT")
    return db


def file_of(key):
    return key.split(":", 1)[0]


def _hash(path):
    return hashlib.sha1(Path(path).read_bytes(), usedforsecurity=False).hexdigest()[:12]


# ---------- building ----------

def put_static(db, extracted):
    """Write repomap.static's dots and arrows into the static layer."""
    # one key can name several defs (a property's getter and setter, a redefinition): keep one dot whose span
    # covers them all, so lines in any of them map to the key. Narrower dots inside the span still win.
    merged = {}
    for dot in extracted["dots"]:
        kept = merged.get(dot["key"])
        if kept is None:
            merged[dot["key"]] = dict(dot)
        else:
            kept["start"], kept["end"] = min(kept["start"], dot["start"]), max(kept["end"], dot["end"])
    db.executemany('INSERT OR REPLACE INTO dots(key, kind, parent, file, start, "end", traced) '
                   'VALUES(?, ?, ?, ?, ?, ?, COALESCE((SELECT traced FROM dots WHERE key = ?), 0))',
                   [(dot["key"], dot["kind"], dot["parent"], file_of(dot["key"]), dot["start"], dot["end"],
                     dot["key"]) for dot in merged.values()])
    db.executemany("INSERT OR IGNORE INTO arrows VALUES(?, ?, ?, 'static', ?)",
                   [(src, dst, kind, file_of(src)) for src, dst, kind in extracted["arrows"]])


def put_runtime(db, memory, calls):
    """Replace the runtime layer from the tracer's memory (memory.json) and call order (calls.json)."""
    for table in ("tests", "covers", "test_runs", "call_rows", "strings"):
        db.execute(f"DELETE FROM {table}")
    db.execute("DELETE FROM arrows WHERE source = 'runtime'")
    db.execute("UPDATE dots SET traced = 0")
    # functions the tracer saw but the source layer doesn't know (a file that no longer parses, say)
    spans = {}
    for key, info in memory.get("functions", {}).items():
        db.execute('INSERT OR IGNORE INTO dots(key, kind, parent, file, start, "end") VALUES(?, ?, ?, ?, ?, ?)',
                   (key, "module_level" if key.endswith(":<module>") else "function", file_of(key), file_of(key),
                    info.get("first"), info.get("first")))
        db.execute("UPDATE dots SET traced = 1 WHERE key = ?", (key,))
    for key, start, end in db.execute("SELECT key, start, \"end\" FROM dots WHERE kind IN ('function', 'class', "
                                      "'module_level')"):
        spans.setdefault(file_of(key), []).append((start or 0, end or 0, key))
    for file_spans in spans.values():
        file_spans.sort(key=lambda span: (span[0], -span[1]))
    edges = memory.get("edges", [])
    db.executemany("INSERT OR IGNORE INTO arrows VALUES(?, ?, 'calls', 'runtime', ?)",
                   [(caller, callee, file_of(caller)) for caller, callee in edges if ":" in caller])
    db.executemany("INSERT OR IGNORE INTO arrows VALUES(?, ?, 'test_calls', 'runtime', 'tests')",
                   [(caller, callee) for caller, callee in edges if ":" not in caller])
    memory = lines.make_compact(memory)
    line_sets = memory.get("line_sets", [])
    functions_of_set = {}  # a line set -> {function key: its lines in the set}, worked out once per set

    def by_function(number):
        if number not in functions_of_set:
            path, ranges = line_sets[number]
            found = {}
            for line in lines.numbers_of(ranges):
                found.setdefault(innermost(spans.get(path, ()), line) or f"{path}:<module>", []).append(line)
            functions_of_set[number] = found
        return functions_of_set[number]

    for test, info in memory.get("tests_map", {}).items():
        db.execute("INSERT OR REPLACE INTO tests VALUES(?, ?)", (test, info.get("outcome")))
        lines_by_function = {}
        for number in info.get("sets", []):
            for key, numbers in by_function(number).items():
                lines_by_function.setdefault(key, []).extend(numbers)
        db.executemany("INSERT OR REPLACE INTO covers VALUES(?, ?, ?)",
                       [(test, key, json.dumps(sorted(numbers))) for key, numbers in lines_by_function.items()])
    known = {}
    for test, run in calls.items():
        put_test_run(db, test, run, known)


def text_hash(text):
    """A stable 64-bit number for a string: strings are looked up by it, so the index doesn't hold every value twice."""
    return int.from_bytes(hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=8).digest(), "big",
                          signed=True)


def string_id(db, text):
    """The id of a stored string, or None."""
    found = db.execute("SELECT id FROM strings WHERE hash = ? AND text = ?", (text_hash(text), text)).fetchone()
    return found[0] if found else None


def string_ids(db, texts, known=None):
    """{text: id} in the strings table, adding the new ones. known: a cache kept across calls."""
    known = {} if known is None else known
    for text in set(texts):
        if text is None or text in known:
            continue
        found = string_id(db, text)
        known[text] = found if found is not None else \
            db.execute("INSERT INTO strings(hash, text) VALUES(?, ?)", (text_hash(text), text)).lastrowid
    return known


def put_test_run(db, test, run, known=None):
    """Store one test's call order (a calls.json entry), replacing what the graph had for it. Each distinct test name,
    function and value is stored once (strings); call_rows holds their ids."""
    found = string_id(db, test)
    if found is not None:
        db.execute("DELETE FROM call_rows WHERE test = ?", (found,))
    db.execute("INSERT OR REPLACE INTO test_runs VALUES(?, ?, ?, ?, ?)",
               (test, run["steps"], int(run["truncated"]), run.get("call_seq"), run.get("teardown_seq")))
    # a row may carry an 8th field: what kind of step it is (a React render or effect) and its details
    rows = [(seq, depth, parent, function, json.dumps(args) if args is not None else None,
             json.dumps(ret) if ret is not None else None, raised,
             json.dumps(info[0], sort_keys=True) if info and info[0] else None)
            for seq, depth, parent, function, args, ret, raised, *info in run["rows"]]
    ids = string_ids(db, [test] + [text for row in rows for text in row[3:]], known)
    db.executemany("INSERT OR REPLACE INTO call_rows VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   [(ids[test], seq, depth, parent, ids[function], ids.get(args), ids.get(ret), ids.get(raised),
                     ids.get(info)) for seq, depth, parent, function, args, ret, raised, info in rows])


def migrate_calls(db):
    """Move an older graph's test_calls table into call_rows and strings, then reclaim the space."""
    known = {}
    with db:
        rows = []
        for row in db.execute("SELECT test, seq, depth, parent_seq, function, args, ret, raised FROM old_test_calls "
                              "ORDER BY test, seq").fetchall():
            ids = string_ids(db, row[:1] + row[4:], known)
            rows.append((ids[row[0]], *row[1:4], ids[row[4]], ids.get(row[5]), ids.get(row[6]), ids.get(row[7])))
        db.executemany("INSERT OR REPLACE INTO call_rows VALUES(?, ?, ?, ?, ?, ?, ?, ?, NULL)", rows)
        db.execute("DROP TABLE old_test_calls")
    db.execute("VACUUM")


def innermost(spans, line):
    """The narrowest dot whose lines include line. spans are (start, end, key), sorted by start."""
    best = None
    for start, end, key in spans:
        if start > line:
            break
        if start <= line <= end:
            best = key
    return best


def build(package, memory, calls=None, path=DB, commit=None):
    """Build graph.db from scratch: static layer from the package source, runtime layer from the memory."""
    path = Path(path)
    if path.exists():
        path.unlink()
    db = connect(path)
    adapter = lang.for_recording(memory)
    with db:
        put_static(db, adapter.extract_static(package))
        record_files(db, package, adapter)
        put_runtime(db, memory, calls or {})
        # the language the tests are written in: a recording that doesn't say is Python
        set_meta(db, package=str(package), commit=commit or memory.get("commit") or "", built=str(time.time()),
                 language=memory.get("language", "python"))
    return db


def update_files(db, package, files, memory=None, calls=None):
    """Re-read the static layer of the given files (relative keys like 'pkg/mod.py'). Other files' symbols are
    re-parsed for name resolution, but only these files' dots and arrows are replaced. With memory, also reload the
    runtime layer (cheap: it is a copy of memory.json)."""
    files = set(files)

    # the recording says which language the package is in; without one, the graph built from it last time does
    adapter = lang.for_recording(memory) if memory is not None else lang.for_name(language_of(db))

    with db:
        for file in files:  # dots the new source no longer has go; traced ones stay until the runtime layer drops them
            db.execute("DELETE FROM arrows WHERE source = 'static' AND file = ?", (file,))
            db.execute("DELETE FROM dots WHERE file = ? AND traced = 0", (file,))
        put_static(db, adapter.extract_static(package, files=files))
        record_files(db, package, adapter)
        if memory is not None:
            put_runtime(db, memory, calls or {})
    return db


def language_of(db):
    """The language graph.db was built for. Graphs built before languages were recorded are Python."""
    row = db.execute("SELECT value FROM meta WHERE key = 'language'").fetchone()
    return row[0] if row else "python"


def source_hashes(package, adapter=lang.python):
    """Each source file of the package, keyed like 'pkg/mod.py', with a hash of its content."""
    base = Path(package).resolve().parent
    files = (Path(name) for name in adapter.source_files(Path(package).resolve()))
    return {path.relative_to(base).as_posix(): _hash(path) for path in files if "__pycache__" not in path.parts}


def record_files(db, package, adapter=lang.python):
    db.execute("DELETE FROM files")
    db.executemany("INSERT INTO files VALUES(?, ?)", sorted(source_hashes(package, adapter).items()))


def set_meta(db, **values):
    db.executemany("INSERT OR REPLACE INTO meta VALUES(?, ?)", list(values.items()))


def changed_files(db, package):
    """Files whose content differs from what the static layer was built from (added, edited or deleted)."""
    old = dict(db.execute("SELECT file, hash FROM files"))
    now = source_hashes(package, lang.for_name(language_of(db)))
    return sorted(file for file in old.keys() | now.keys() if old.get(file) != now.get(file))


# ---------- reading ----------

LEVELS = ("line", "function", "class", "module", "file")


def rollup(db, key, level):
    """The dot that stands for key at a zoom level. function: the outermost function around key (a genexpr or
    nested def rolls into the function that holds it); class: the nearest class; module/file: the file."""
    if level == "line":
        return key
    if level in ("module", "file"):
        return file_of(key)
    chain = []  # key, then its parent, its parent's parent ... up to the module
    current = key
    while current:
        row = db.execute("SELECT kind, parent FROM dots WHERE key = ?", (current,)).fetchone()
        if not row:
            break
        chain.append((current, row[0]))
        current = row[1]
    if level == "class":
        return next((dot for dot, kind in chain if kind == "class"), file_of(key))
    functions = [dot for dot, kind in chain if kind in ("function", "module_level")]
    return functions[-1] if functions else key


def arrows(db, effective=True, level="function"):
    """Arrows as (src, dst, kind, source), rolled up to a level (self-arrows from the roll-up dropped)."""
    table = "effective_arrows" if effective else "arrows"
    rows = db.execute(f"SELECT src, dst, kind, source FROM {table}").fetchall()
    if level == "line":
        return sorted(set(rows))
    cache = {}
    def up(key):
        if key not in cache:
            cache[key] = rollup(db, key, level) if ":" in key or level in ("module", "file") else key
        return cache[key]
    out = set()
    for src, dst, kind, source in rows:
        rolled_src, rolled_dst = up(src), up(dst)
        if rolled_src != rolled_dst:
            out.add((rolled_src, rolled_dst, kind, source))
    return sorted(out)


def test_calls(db, test):
    """One test's calls in order: [{seq, depth, parent_seq, function, args, ret, raised}], plus kind and info for
    React render and effect rows."""
    rows = db.execute("SELECT seq, depth, parent_seq, function, args, ret, raised, info FROM test_calls "
                      "WHERE test = ? ORDER BY seq", (test,))
    out = []
    for seq, depth, parent_seq, function, args, ret, raised, info in rows:
        row = dict(seq=seq, depth=depth, parent_seq=parent_seq, function=function,
                   args=json.loads(args) if args else None, ret=json.loads(ret) if ret else None, raised=raised)
        if info:
            details = json.loads(info)
            row["kind"] = details.pop("kind", "call")
            row["info"] = details
        out.append(row)
    return out


def summary(db):
    def count(sql):
        return db.execute(sql).fetchone()[0]
    return dict(dots=count("SELECT COUNT(*) FROM dots"), traced=count("SELECT COUNT(*) FROM dots WHERE traced = 1"),
                runtime_arrows=count("SELECT COUNT(*) FROM arrows WHERE source = 'runtime'"),
                static_arrows=count("SELECT COUNT(*) FROM arrows WHERE source = 'static'"),
                effective_arrows=count("SELECT COUNT(*) FROM effective_arrows"),
                tests=count("SELECT COUNT(*) FROM tests"), call_rows=count("SELECT COUNT(*) FROM test_calls"))


# ---------- impact ----------

STEP = 0.9          # confidence kept per arrow followed backwards
STATIC_WEIGHT = 0.5  # an arrow read only from source counts half
GUESS_WEIGHT = 0.8   # and a call linked only by a unique method name counts a little less again
CUTOFF = 0.3         # stop walking once confidence drops below this
WALK_KINDS = ("calls", "calls_by_name", "inherits", "renders")


TEST_DIRS = {"tests", "test", "testing"}


def is_test_code(key):
    """Code from the project's tests that sits inside the package (PySpark keeps its tests in pyspark/.../tests/):
    a folder named tests, test or testing, or a file named test_*.py, *_test.py or conftest.py."""
    parts = key.partition(":")[0].split("/")
    name = parts[-1]
    return bool(TEST_DIRS & set(parts[:-1])) or name.startswith("test_") or name.endswith("_test.py") \
        or name == "conftest.py"


def is_public(key):
    """A function a package user could call: no _private segment in its path or name, not nested, not module code."""
    path, _, qualname = key.partition(":")
    if not qualname or qualname.startswith("<") or "<locals>" in qualname:
        return False
    parts = [part for part in path[:-3].split("/") if part != "__init__"] + qualname.split(".")
    return not any(part.startswith("_") and not (part.startswith("__") and part.endswith("__")) for part in parts)


def expand(db, key):
    """A changed function and the code objects nested in it (genexprs, lambdas, inner defs), which the tracer
    reports under their own keys. A module-level change expands to everything in the file."""
    path, _, qualname = key.partition(":")
    if qualname in ("<module>", "<module level>", "<new file>"):
        return {dot for (dot,) in db.execute("SELECT key FROM dots WHERE file = ? AND kind != 'module'", (path,))} \
            | {f"{path}:<module>"}
    nested = {dot for (dot,) in db.execute("SELECT key FROM dots WHERE key LIKE ? ESCAPE '\\'",
                                           (key.replace("_", "\\_").replace("%", "\\%") + ".<locals>.%",))}
    return {key} | nested


def impact(db, changed, level="function", cutoff=CUTOFF, step=STEP, static_weight=STATIC_WEIGHT,
           guess_weight=GUESS_WEIGHT):
    """What a change to the given keys reaches, walking effective arrows backwards with falling confidence.

    Returns tests (every test that ran changed code, closest first, then tests that only ran downstream code),
    downstream (code that may now behave differently, with confidence, the next hop towards the change and
    whether the weakest arrow on the way was seen in tests or read from source), public (functions a package
    user calls that are changed or downstream), untested (changed or downstream functions no test runs)."""
    changed = {("%s:<module>" % key.split(":")[0]) if key.endswith(":<module level>") else key for key in changed}
    up = {}
    for src, dst, kind, source in db.execute(
            "SELECT src, dst, kind, source FROM effective_arrows WHERE kind IN (%s)" % ",".join("?" * len(WALK_KINDS)),
            WALK_KINDS):
        if source == "runtime":
            weight = step
        else:
            weight = step * static_weight * (guess_weight if kind == "calls_by_name" else 1)
        up.setdefault(dst, []).append((src, weight, source))
    seeds = {}
    for key in changed:
        for nested in expand(db, key):
            # a module-level change (a constant, say) reaches the file's functions without an arrow: count it
            # as one static step
            seeds[nested] = 1.0 if nested == key or not key.endswith(":<module>") else step * static_weight
    score = dict(seeds)
    via, kind_of = {}, {key: "changed" for key in seeds}
    frontier = sorted(seeds, key=lambda key: -seeds[key])
    while frontier:  # best-first: a dot's score is its strongest path to a change
        key = frontier.pop(0)
        for src, weight, source in up.get(key, ()):
            strength = score[key] * weight
            if strength >= cutoff and strength > score.get(src, 0):
                score[src], via[src] = strength, key
                kind_of[src] = "static" if source == "static" or kind_of.get(key) == "static" else "runtime"
                frontier.append(src)
        frontier.sort(key=lambda key: -score[key])
    direct = set(seeds)
    downstream = {key: strength for key, strength in score.items() if key not in direct and not key.startswith("<")}
    # tests: those that ran changed code are certain (the trace says so); then those that ran downstream code
    ran = {}
    for test, function in db.execute("SELECT test, function FROM covers"):
        if function in direct:
            ran.setdefault(test, set()).add(function)
    depth = {}
    if ran:
        for test, function, call_depth in db.execute("SELECT test, function, MIN(depth) FROM test_calls "
                                                     "GROUP BY test, function"):
            if function in direct and test in ran:
                depth[test] = min(depth.get(test, call_depth), call_depth)
    tests = [dict(test=test, reason="runs changed code", depth=depth.get(test), confidence=1.0)
             for test in sorted(ran, key=lambda test: (depth.get(test) is None, depth.get(test) or 0, test))]
    maybe = {}
    for test, function in db.execute("SELECT test, function FROM covers"):
        if test not in ran and function in downstream:
            maybe[test] = max(maybe.get(test, 0), downstream[function])
    tests += [dict(test=test, reason="runs code that depends on it", depth=None, confidence=round(strength, 3))
              for test, strength in sorted(maybe.items(), key=lambda item: (-item[1], item[0]))]
    traced = {key for (key,) in db.execute("SELECT DISTINCT function FROM covers")}
    kinds = dict(db.execute("SELECT key, kind FROM dots"))

    def zoom(key):
        return rollup(db, key, level) if level != "line" else key

    rolled_up = {}
    for key, strength in downstream.items():
        rolled = zoom(key)
        if rolled in {zoom(changed_key) for changed_key in changed}:
            continue
        if strength > rolled_up.get(rolled, (0,))[0]:
            rolled_up[rolled] = (strength, zoom(via[key]), kind_of[key])
    down = [dict(key=key, confidence=round(strength, 3), via=next_hop, source=src)
            for key, (strength, next_hop, src) in sorted(rolled_up.items(),
                                                          key=lambda item: (-item[1][0], item[0]))]
    reach = sorted(changed | set(downstream))
    public = sorted({zoom(key) for key in reach if kinds.get(key) == "function" and is_public(key)})
    untested = sorted({zoom(key) for key in reach if kinds.get(key) == "function" and key not in traced
                       and not any(nested in traced for nested in expand(db, key))})
    return dict(level=level, changed=sorted({zoom(key) for key in changed}), tests=tests, downstream=down,
                public=public, untested=untested, cutoff=cutoff)
