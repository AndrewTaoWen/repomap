"""pytest plugin: record what each test executes in one package, plus value summaries.

Load with:  REPOMAP_ROOT=src/werkzeug REPOMAP_OUT=map.json python -m pytest -p repomap_trace ...
(the directory holding this file must be on PYTHONPATH).

Uses sys.monitoring (Python 3.12+). For each test it records the package lines executed, including
the lines run by class-, module- and session-scoped fixtures it uses (setup_class too): those run once,
inside whichever test needs them first, but every test that uses them depends on them. The same goes for package
code a test file runs when it is imported (an app built at the top of the file): it counts for every test in the
file. And what another plugin's 'pytest_runtest_setup' hook runs (SQLAlchemy sets up each test class there) counts
for every test in the class. Each line
event is disabled after its first hit and re-armed at the next test, so the cost is one callback per
distinct line per test. For every package function it keeps a bounded summary of argument and return
values: types seen and whether empty / zero / negative / None / bool values ever appeared, and for
strings which character classes appeared (non-ASCII, sign or radix prefix, quotes, control characters,
an empty field between separators).

Output JSON:
  tests:     {nodeid: {"outcome": pass|fail|skip, "lines": ["rel/file.py:123", ...]}}
  edges:     [[caller, callee], ...] with REPOMAP_EDGES=1; caller "<test>" for calls from test code
  functions: {"rel/file.py:Qual.name": {"first": line, "calls": n, "args": {name: summary},
              "returns": summary, "raises": {exc type: n}}}
  calls:     {nodeid: {"steps": n, "truncated": bool, "call_seq": n, "teardown_seq": n,
              "rows": [[seq, depth, parent_seq, function, args, ret, raised], ...]}}
             call_seq is the first row of the test body and teardown_seq the first row of teardown, so rows
             before call_seq ran in setup (fixtures, setup_method); either is null if that phase never began.
             Every package function call in the test, in order (setup, call and teardown together), except generator
             expressions: what they call is a row under the function that runs them. seq counts
             from 0, depth 1 means called from test code (or from code outside the package), parent_seq is the
             caller's row. args maps name -> {"type", "repr"}, ret is {"type", "repr"}, raised is the exception
             type that left the function, or null. self/cls keep only their type. At most REPOMAP_STEPS rows per
             test (default 500, 0 turns call order off), or the test's own cap in REPOMAP_STEPS_FOR (a JSON
             object of nodeid -> cap); "steps" counts every call, so it is larger than the rows kept when
             "truncated" is true. REPOMAP_VALUES=0 drops args/ret; REPOMAP_REPR sets the
             repr length (default 300). A value whose __repr__ is not from the standard library is stored as
             '<module.Qual object at 0x...>', since such a __repr__ can change state, unless REPOMAP_TRUST_REPR
             names its class. Values come from your tests, so they can hold fixture secrets: keep the output local.

With REPOMAP_WORKER_DIR, Python processes the tests start (Spark's workers, subprocesses) are traced too
(repomap_worker, started by sitecustomize.py): their lines, functions and edges count for the test that was running.
"""
import collections.abc, contextlib, contextvars, dataclasses, fnmatch, json, os, reprlib, sys, sysconfig, time
from collections import defaultdict

import pytest

mon = sys.monitoring
TOOL = 4  # free tool id: leaves debugger, coverage and profiler slots to the code under test
E = mon.events
ROOT = os.path.abspath(os.environ.get("REPOMAP_ROOT", "src"))
BASE = os.path.dirname(ROOT)
OUT = os.environ.get("REPOMAP_OUT", "repomap.json")
EDGES = os.environ.get("REPOMAP_EDGES") == "1"  # also record caller -> callee edges (slower)
SAMPLES = int(os.environ.get("REPOMAP_SAMPLES", "30"))  # calls per function per test that get value summaries
STEPS = int(os.environ.get("REPOMAP_STEPS", "500"))  # call-order rows kept per test; 0 = don't record call order
STEPS_FOR = json.loads(os.environ.get("REPOMAP_STEPS_FOR") or "{}")  # nodeid -> its own cap ('flow run --steps')
CALL_ORDER = bool(STEPS or any(STEPS_FOR.values()))
# The package function running in this context: (key, its call-order row or None, its depth or None). asyncio tasks,
# asyncio.to_thread and anyio's to_thread (Starlette's run_in_threadpool) copy the context when they hand work off,
# so a function that starts in a task or a worker thread can still tell which package function handed it over.
RUNNING = contextvars.ContextVar("repomap_running", default=None)
CALLER_SEARCH_DEPTH = 40  # frames looked through past library code for the package function or test that called
NOT_SAVED = object()


def is_test_code(code):
    return is_test_file(code.co_filename)
VALUES = os.environ.get("REPOMAP_VALUES", "1") != "0"  # store a short repr of each call's arguments and result
REPR_LEN = int(os.environ.get("REPOMAP_REPR", "300"))
# classes whose own __repr__ may run, as fnmatch patterns on 'module.Qual' (record --trust-repr), comma-separated
TRUSTED = [p for p in os.environ.get("REPOMAP_TRUST_REPR", "").split(",") if p]
# where processes the tests start (Spark workers, subprocesses) leave what they ran (see repomap_worker); '' = off
WORKER_DIR = os.environ.get("REPOMAP_WORKER_DIR", "")
# 'done total' goes here about once a second for the CLI; taken out of the environment so that a pytest the tests
# start in a subprocess doesn't write over it
PROGRESS_FILE = os.environ.pop("REPOMAP_PROGRESS", "")
CO_OPTIMIZED = 0x1  # set on a function's code, not on a module's or a class body's
STDLIB_MODULES = set(sys.stdlib_module_names) | {"builtins"}
STDLIB_DIR = sysconfig.get_paths()["stdlib"] + os.sep


# test code, as 'repomap' counts it everywhere (graph.is_test_code): a file in a tests/, test/ or testing/ folder, or
# named test_*.py, *_test.py or conftest.py, inside the repo but not in a virtualenv. SQLAlchemy keeps its tests in
# test/, so checking for '/tests/' alone gave its recording no arrows from tests.
TEST_DIRS = {"tests", "test", "testing"}
REPO_DIR = os.getcwd() + os.sep
_test_files = {}


def is_test_file(filename):
    found = _test_files.get(filename)
    if found is None:
        found = False
        if filename.startswith(REPO_DIR) and "site-packages" not in filename:
            parts = filename[len(REPO_DIR):].split(os.sep)
            name = parts[-1]
            found = bool(TEST_DIRS & set(parts[:-1])) or name.startswith("test_") or name.endswith("_test.py") \
                or name == "conftest.py"
        _test_files[filename] = found
    return found


def type_name(value):
    """'int' for builtins, 'module.Qual' for everything else."""
    cls = type(value)
    return cls.__qualname__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__qualname__}"


def repr_is_safe(value):
    """Whether asking this value for its text form can only describe it. A __repr__ written outside the standard
    library can do anything: PySpark's RDD.__repr__ builds the Java side of the RDD, which changed what 11 of its
    tests read. Those values are recorded as '<module.Qual object at 0x...>' unless their class is trusted."""
    cls = type(value)
    if cls.__module__ == "builtins":
        return True
    name = f"{cls.__module__}.{cls.__qualname__}"
    if any(fnmatch.fnmatchcase(name, pattern) for pattern in TRUSTED):
        return True
    owner = next((c for c in cls.__mro__ if "__repr__" in c.__dict__), object)
    if owner is object or owner.__module__.split(".")[0] in STDLIB_MODULES:
        return True  # the default '<X object at 0x...>', or a standard-library class (datetime, Decimal, Path, Enum)
    code = getattr(owner.__dict__["__repr__"], "__code__", None)
    # written by the standard library for this class: a namedtuple's or a dataclass's (its fields are checked apart)
    return bool(code and code.co_filename.startswith(STDLIB_DIR))


def contents(value):
    """The values a container's or a dataclass's own repr would show, or None for anything else."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [getattr(value, f.name, None) for f in dataclasses.fields(value) if f.repr]
    if isinstance(value, collections.abc.Mapping):
        return [part for item in list(value.items())[:200] for part in item]
    if isinstance(value, (list, tuple, set, frozenset, collections.abc.Set, collections.abc.Sequence)) \
            and not isinstance(value, (str, bytes, bytearray, memoryview, range)):
        return list(value)[:200]
    return None


def safe_all_the_way(value, depth=4):
    """repr_is_safe for the value and everything its repr would show, a few levels deep."""
    if not repr_is_safe(value):
        return False
    inner = contents(value)
    if inner is None:
        return True
    return depth > 0 and all(safe_all_the_way(item, depth - 1) for item in inner)


def opaque(value):
    return f"<{type_name(value)} object at {id(value):#x}>"


def model_fields(value):
    """[(name, value)] of a pydantic model's fields, read straight from the instance, or None for anything else.
    Its own __repr__ is pydantic's, outside the standard library, so it is never called; but a model only holds
    its fields, so the page can show 'Item(name='Foo', price=3.5)' without running any of its code. Found by looking
    in the class dictionaries, never through getattr, which a class could hook."""
    cls = type(value)
    declared = None
    for klass in cls.__mro__:
        found = klass.__dict__.get("__pydantic_fields__")  # pydantic 2
        if found is None:
            found = klass.__dict__.get("__fields__")  # pydantic 1
            found = found if isinstance(found, dict) and "__fields_set__" in klass.__dict__ else None
        if isinstance(found, dict):
            declared = found
            break
    if declared is None:
        return None
    try:
        stored = object.__getattribute__(value, "__dict__")
    except AttributeError:
        return None
    return [(name, stored[name]) for name, info in declared.items()
            if name in stored and getattr(type(info), "__module__", "").startswith("pydantic")
            and getattr(info, "repr", True) is not False]  # a pydantic FieldInfo: Field(repr=False) hides it


class SafeRepr(reprlib.Repr):
    """reprlib.Repr that never calls a __repr__ it can't vouch for (repr_is_safe), at any depth of a collection."""

    def repr1(self, value, level):
        if not repr_is_safe(value):
            fields = model_fields(value)
            if fields is None:
                return opaque(value)
            if level <= 0:
                return f"{type(value).__name__}(...)"
            return f"{type(value).__name__}(" + ", ".join(
                f"{name}={self.repr1(field, level - 1)}" for name, field in fields) + ")"
        return super().repr1(value, level)

    def repr_instance(self, value, level):
        # not a builtin collection reprlib takes apart itself: its own repr will show what it holds, so check that
        if contents(value) is not None and not safe_all_the_way(value):
            return opaque(value)
        return super().repr_instance(value, level)


# reprlib cuts each piece on its own (a long string or object in the middle of a list); let every piece be as long
# as the whole value may be, and keep up to 20 items of a collection, so the cut happens once, at the end
_repr = SafeRepr(maxlevel=3, maxstring=REPR_LEN, maxother=REPR_LEN, maxlist=20, maxtuple=20, maxdict=20,
                 maxset=20, maxfrozenset=20, maxdeque=20, maxarray=20, maxlong=60)


def short(value):
    """{"type", "repr"} of a value, cut to REPR_LEN characters; a repr that fails is recorded as such."""
    try:
        text = _repr.repr(value)
    except Exception as error:
        text = f"<repr failed: {type(error).__name__}>"
    if len(text) > REPR_LEN:
        text = text[:REPR_LEN - 1] + "…"
    return {"type": type_name(value), "repr": text}


def summary():
    return {"types": defaultdict(int), "flags": defaultdict(int)}


SEPS = ",;:/=&@|"
QUOTES = "\"'"


def note_str(f, v):
    """Character classes of a non-empty string: what kind of text the tests actually fed in."""
    if not v.isascii():
        f["non_ascii"] += 1
        if any(c.isdigit() and not c.isascii() for c in v[:200]):
            f["non_ascii_digit"] += 1
    if v[0] in "+-":
        f["sign_prefix"] += 1
    if v[:2].lower() in ("0x", "0o", "0b"):
        f["radix_prefix"] += 1
    if any(c in QUOTES for c in v[:200]):
        f["quote"] += 1
    if any(ord(c) < 32 or ord(c) == 127 for c in v[:200]):
        f["control_char"] += 1
    # an empty field: a separator at either end, or two separators with nothing between them
    w = v[:200].replace(" ", "")
    if w and (w[0] in SEPS or w[-1] in SEPS or any(a in SEPS and b in SEPS for a, b in zip(w, w[1:]))):
        f["empty_field"] += 1


def note(s, v):
    t = type(v)
    s["types"][t.__qualname__ if t.__module__ == "builtins" else f"{t.__module__}.{t.__qualname__}"] += 1
    f = s["flags"]
    try:
        if v is None:
            f["none"] += 1
        elif isinstance(v, bool):
            f["true" if v else "false"] += 1
        elif isinstance(v, (int, float)):
            f["zero" if v == 0 else "negative" if v < 0 else "positive"] += 1
            if isinstance(v, float) and v != v:
                f["nan"] += 1
        elif isinstance(v, (str, bytes, list, tuple, dict, set, frozenset)):
            f["empty" if len(v) == 0 else "nonempty"] += 1
            if isinstance(v, (str, bytes)) and v and (v.strip() != v):
                f["edge_whitespace"] += 1
            if isinstance(v, str) and v:
                note_str(f, v)
    except Exception:
        f["unsummarisable"] += 1


def add_summary(into, more):
    for part in ("types", "flags"):
        for name, count in (more.get(part) or {}).items():
            into[part][name] += count


class Recorder:
    def __init__(self):
        self.tests = {}  # nodeid -> {"outcome", "lines"}: a set while the test runs, then a sorted tuple
        self.line_keys = {}  # (file, line) -> its "rel/file.py:line" key, made once
        self.funcs = {}
        self.lines = None
        self.calls = defaultdict(int)  # function key -> calls in the running test, for the cap on stored values
        # id(code) -> (code, is it the package's, its "rel/file.py:Qual" key). Looked up on every call, so it is keyed
        # by id: hashing a code object hashes its bytecode, and that plus os.path.relpath made SymPy's tests record
        # about 3 times slower. The code object is kept in the entry so its id can't be reused by another one.
        self.code_info = {}
        self.edges = set()
        self.shared = defaultdict(set)  # (fixture name, baseid) -> lines its setup ran
        self.uses = {}  # nodeid -> shared fixtures the test depends on
        # each test's call order goes to this file as the test ends, one JSON line per test, so the rows don't pile
        # up in memory; dump copies them into the output (a later line for the same test replaces an earlier one)
        self.calls_file = None
        self.rows = None  # call-order rows of the running test, or None outside tests
        self.steps = 0
        self.cap = STEPS  # the running test's cap on rows
        self.stack = []  # [code, seq, depth] of package frames currently running, innermost last
        self.suspended = {}  # id(generator frame) -> its stack entry, so a resumed generator continues its own row
        self.phase_seq = {"call": None, "teardown": None}  # row where the test body and teardown begin
        self.running_before = {}  # id(frame) -> RUNNING's value before that package frame started or resumed
        self.running_at_yield = {}  # id(frame) -> RUNNING's value for a paused generator or coroutine
        self.importing = False  # while pytest imports a test file: only lines inside functions are kept

    def info(self, code):
        """(code, is_mine, key) for a code object, worked out once. Keyed by the object itself (its id), not by what
        it compares equal to: an empty __init__.py in another library equals the package's own."""
        found = self.code_info.get(id(code))
        if found is None or found[0] is not code:
            is_package_code = code.co_filename.startswith(ROOT)
            key = f"{os.path.relpath(code.co_filename, BASE)}:{code.co_qualname}" if is_package_code else None
            found = self.code_info[id(code)] = (code, is_package_code, key)
        return found

    def is_mine(self, code):
        return self.info(code)[1]

    def key(self, code):
        key = self.info(code)[2]
        if key is None:  # not the package's code (a test, say): made each time, as these are rarely asked for
            key = f"{os.path.relpath(code.co_filename, BASE)}:{code.co_qualname}"
        return key

    def func(self, code):
        k = self.key(code)
        f = self.funcs.get(k)
        if f is None:
            f = self.funcs[k] = {"first": code.co_firstlineno, "calls": 0, "args": {}, "returns": summary(),
                                 "raises": defaultdict(int)}
        return f

    def on_line(self, code, line):
        if not self.is_mine(code):
            return mon.DISABLE
        # a test file's import also runs the package's own module and class bodies (imports, 'def' lines); every
        # test file that imports the package would get those, so only lines inside functions count for the import
        if self.lines is not None and not (self.importing and not code.co_flags & CO_OPTIMIZED):
            # one string per line of code, shared by every test that runs it: a fresh string per test made the
            # recording grow by about 0.8 MB per SQLAlchemy test, which ran out of memory on its 29,000 tests
            where = (code.co_filename, line)
            key = self.line_keys.get(where)
            if key is None:
                key = self.line_keys[where] = f"{os.path.relpath(code.co_filename, BASE)}:{line}"
            self.lines.add(key)
        return mon.DISABLE

    def on_start(self, code, offset):
        _, is_package_code, key = self.info(code)
        if not is_package_code:
            return mon.DISABLE
        f = self.func(code)
        f["calls"] += 1
        self.calls[key] += 1
        frame = sys._getframe(1)
        caller, handed_by = self.caller_of(frame)
        if EDGES and caller:
            self.edges.add((caller, key))
        names = code.co_varnames[:code.co_argcount + code.co_kwonlyargcount
                                  + bool(code.co_flags & 4) + bool(code.co_flags & 8)]
        # a generator expression is a new generator each time it is reached, so one in a loop would fill the recording;
        # it gets no row, and the calls it makes hang off the function that is running it
        if code.co_name != "<genexpr>":
            seq = depth = None
            if self.rows is not None:
                seq, depth = self.push(code, frame, names, handed_by)
            self.running_before[id(frame)] = RUNNING.get()
            RUNNING.set((key, seq, depth))
        if self.calls[key] > SAMPLES:
            return
        for n in names:
            if n in ("self", "cls"):
                continue
            note(f["args"].setdefault(n, summary()), frame.f_locals.get(n))

    def caller_of(self, frame):
        """Who called the package function running in 'frame': (caller key or None, hand-off or None).

        The caller is the nearest package function or test below it on this thread's stack, looking past library
        code (a decorator, a framework's dispatch). If there is none, or only a test further down (asyncio.run under
        a test, say), and the function was handed over through a task or a worker thread, the package function that
        handed it over is the caller, and the hand-off (its RUNNING value) is returned so the call-order row hangs
        off that function's row."""
        back = frame.f_back
        # a module or class body is run by an import or a class statement, not called: only its own caller counts
        search = CALLER_SEARCH_DEPTH if frame.f_code.co_flags & CO_OPTIMIZED else 1
        test_below = False
        for _ in range(search):
            if back is None:
                break
            code = back.f_code
            if self.is_mine(code):
                return self.key(code), None
            if is_test_code(code):
                if back is frame.f_back:
                    return "<test>", None
                test_below = True
                break
            if code.co_filename.startswith("<frozen importlib"):
                break  # imported, not called, by what is further down
            back = back.f_back
        if search == 1:
            return None, None
        handed_by = RUNNING.get()
        if handed_by is not None:
            return handed_by[0], handed_by
        return ("<test>" if test_below else None), None

    def restore_running(self, frame):
        """A package frame returned, raised or paused: RUNNING goes back to what it was before that frame ran."""
        before = self.running_before.pop(id(frame), NOT_SAVED)
        if before is not NOT_SAVED:
            RUNNING.set(before)

    # ---- call order ----

    def push(self, code, frame, names, handed_by=None):
        """Enter a package function: add its call-order row (while under the cap) and put it on the stack. A function
        handed over from another thread or task hangs off the row of the function that handed it over. Returns
        (row number or None, depth)."""
        seq = None
        if handed_by is not None:
            parent, depth = handed_by[1], (handed_by[2] or 0) + 1
        else:  # one deeper than the innermost running package function (in a task it started, not the stack's length)
            parent, depth = None, (self.stack[-1][2] + 1) if self.stack else 1
        if self.steps < self.cap:
            seq = len(self.rows)
            if handed_by is None:
                parent = next((entry[1] for entry in reversed(self.stack) if entry[1] is not None), None)
            args = None
            if VALUES:
                args = {}
                for name in names:
                    value = frame.f_locals.get(name)
                    args[name] = {"type": type_name(value), "repr": None} if name in ("self", "cls") else short(value)
            self.rows.append([seq, depth, parent, self.key(code), args, None, None])
        self.steps += 1
        self.stack.append([code, seq, depth])
        return seq, depth

    def pop(self, code, value=None, exc=None, keep=False, entry=False):
        """Leave the innermost frame running code. Frames above it that never reported an exit are dropped."""
        for depth in range(len(self.stack) - 1, -1, -1):
            if self.stack[depth][0] is code:
                popped = self.stack[depth]
                seq = popped[1]
                del self.stack[depth:]
                if seq is not None:
                    row = self.rows[seq]
                    if exc is not None:
                        row[6] = type(exc).__name__
                    elif VALUES and not keep:
                        row[5] = short(value)
                return popped if entry else seq
        return None

    def on_yield(self, code, offset, value):
        if not self.is_mine(code):
            return mon.DISABLE
        frame = sys._getframe(1)
        if id(frame) in self.running_before:  # paused: whatever resumes next is not running inside it
            self.running_at_yield[id(frame)] = RUNNING.get()
            self.restore_running(frame)
        if self.rows is not None:
            entry = self.pop(code, keep=True, entry=True)
            if entry is not None:
                self.suspended[id(frame)] = entry

    def on_resume(self, code, offset):
        if not self.is_mine(code):
            return mon.DISABLE
        frame = sys._getframe(1)
        running = self.running_at_yield.pop(id(frame), None)
        if running is not None:
            self.running_before[id(frame)] = RUNNING.get()
            RUNNING.set(running)
        if self.rows is None:
            return
        entry = self.suspended.pop(id(frame), None)
        if entry is not None:
            self.stack.append(entry)

    def on_unwind(self, code, offset, exc):
        if self.is_mine(code):
            self.restore_running(sys._getframe(1))
            self.running_at_yield.pop(id(sys._getframe(1)), None)
            if self.rows is not None:
                self.pop(code, exc=exc)

    def on_return(self, code, offset, value):
        if not self.is_mine(code):
            return mon.DISABLE
        self.restore_running(sys._getframe(1))
        if self.rows is not None:
            self.pop(code, value)
        if self.calls[self.key(code)] <= SAMPLES:
            note(self.func(code)["returns"], value)

    def on_raise(self, code, offset, exc):
        if self.is_mine(code) and self.calls[self.key(code)] <= SAMPLES:
            self.func(code)["raises"][type(exc).__name__] += 1

    def start(self):
        mon.use_tool_id(TOOL, "repomap")
        mon.register_callback(TOOL, E.LINE, self.on_line)
        mon.register_callback(TOOL, E.PY_START, self.on_start)
        mon.register_callback(TOOL, E.PY_RETURN, self.on_return)
        mon.register_callback(TOOL, E.RAISE, self.on_raise)
        # unwind, yield and resume keep RUNNING right even without call order
        mon.register_callback(TOOL, E.PY_UNWIND, self.on_unwind)
        mon.register_callback(TOOL, E.PY_YIELD, self.on_yield)
        mon.register_callback(TOOL, E.PY_RESUME, self.on_resume)
        events = E.LINE | E.PY_START | E.PY_RETURN | E.RAISE | E.PY_UNWIND | E.PY_YIELD | E.PY_RESUME
        mon.set_events(TOOL, events)

    def begin_test(self, nodeid=None):
        self.lines = set()
        self.calls.clear()
        self.cap = STEPS_FOR.get(nodeid, STEPS)
        if CALL_ORDER and self.cap:
            self.rows, self.steps, self.stack, self.suspended = [], 0, [], {}
        else:
            self.rows = None
        self.phase_seq = {"call": None, "teardown": None}
        self.running_before, self.running_at_yield = {}, {}
        RUNNING.set(None)
        mon.restart_events()

    def end_test(self, nodeid, outcome):
        t = self.tests.setdefault(nodeid, {"outcome": "pass", "lines": set()})
        t["lines"] = set(t["lines"]) | (self.lines or set())
        for key in self.uses.get(nodeid, ()):
            t["lines"] |= self.shared.get(key, set())
        if outcome != "pass" and t["outcome"] == "pass":  # setup/teardown failures count too
            t["outcome"] = outcome
        self.lines = None
        if self.rows is not None:
            # the same list keeps growing if teardown still runs after a failed call phase
            run = {"steps": self.steps, "truncated": self.steps > self.cap, "rows": self.rows,
                   "call_seq": self.phase_seq["call"], "teardown_seq": self.phase_seq["teardown"]}
            if self.calls_file is None:
                self.calls_file = open(OUT + ".calls.jsonl", "w", encoding="utf-8")
            # the test's name, a tab, then its run: JSON escapes tabs, so the first tab always ends the name
            self.calls_file.write(json.dumps(nodeid) + "\t" + json.dumps(run, default=dict) + "\n")

    def finish_test(self, nodeid):
        """Keep a finished test's lines as a sorted tuple of the shared keys: a third of the memory of a set."""
        t = self.tests.get(nodeid)
        if t is not None:
            t["lines"] = tuple(sorted(t["lines"]))

    @contextlib.contextmanager
    def paused(self):
        """Record no calls, e.g. while a result is printed: printing it can run the package's own __repr__ or __str__."""
        rows, self.rows = self.rows, None
        try:
            yield
        finally:
            self.rows = rows

    def mark_phase(self, phase):
        """Note the row where the test body ('call') or teardown begins."""
        if self.rows is not None and self.phase_seq[phase] is None:
            self.phase_seq[phase] = len(self.rows)

    def set_current(self, nodeid):
        """Tell traced child processes which test is running ('' between tests)."""
        if WORKER_DIR:
            path = os.path.join(WORKER_DIR, "current")
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                fh.write(nodeid)
            os.replace(path + ".tmp", path)

    def add_workers(self):
        """Add what traced child processes ran to the tests that were running then."""
        if not WORKER_DIR or not os.path.isdir(WORKER_DIR):
            return
        for name in sorted(os.listdir(WORKER_DIR)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(WORKER_DIR, name), encoding="utf-8") as fh:
                    seen = json.load(fh)
            except (OSError, ValueError):
                continue
            test = self.tests.get(seen.get("test"))
            if test is not None:
                test["lines"] = tuple(sorted(set(test["lines"]) | set(seen.get("lines", ()))))
            self.edges |= {tuple(edge) for edge in seen.get("edges", ())}
            for key, info in seen.get("functions", {}).items():
                mine = self.funcs.get(key)
                if mine is None:
                    mine = self.funcs[key] = {"first": info["first"], "calls": 0, "args": {}, "returns": summary(),
                                              "raises": defaultdict(int)}
                mine["calls"] += info.get("calls", 0)
                for arg, values in info.get("args", {}).items():
                    add_summary(mine["args"].setdefault(arg, summary()), values)
                add_summary(mine["returns"], info.get("returns", {}))
                for exc, count in info.get("raises", {}).items():
                    mine["raises"][exc] += count

    def dump(self):
        mon.set_events(TOOL, 0)
        mon.free_tool_id(TOOL)
        self.add_workers()
        # written piece by piece, so no second copy of every test's lines and calls is built in memory
        with open(OUT, "w") as fh:
            fh.write('{"root": ' + json.dumps(os.path.relpath(ROOT, BASE)) + ', "tests": {')
            for number, (nodeid, test) in enumerate(self.tests.items()):
                fh.write((", " if number else "") + json.dumps(nodeid) + ": " +
                         json.dumps({"outcome": test["outcome"], "lines": sorted(test["lines"])}))
            fh.write('}, "functions": ' + json.dumps(self.funcs, default=dict) +
                     ', "edges": ' + json.dumps(sorted(self.edges)) + ', "calls": {')
            self.copy_calls(fh)
            fh.write("}}")

    def copy_calls(self, fh):
        """Copy each test's last call-order line from the side file into the output's "calls" object."""
        if self.calls_file is None:
            return
        self.calls_file.close()
        path = self.calls_file.name
        last = {}  # the test's name as JSON -> where its last line starts
        with open(path, "rb") as side:
            offset = 0
            for raw in side:
                last[raw.split(b"\t", 1)[0]] = offset
                offset += len(raw)
            for number, offset in enumerate(last.values()):
                side.seek(offset)
                name, run = side.readline().rstrip(b"\n").split(b"\t", 1)
                fh.write((", " if number else "") + name.decode() + ": " + run.decode())
        os.remove(path)


REC = Recorder()


def pytest_configure(config):
    if WORKER_DIR:
        os.makedirs(WORKER_DIR, exist_ok=True)
        for name in os.listdir(WORKER_DIR):  # left from an earlier run
            if name.endswith(".json"):
                os.remove(os.path.join(WORKER_DIR, name))
        os.environ["REPOMAP_DRIVER_PID"] = str(os.getpid())  # child processes trace themselves; this one doesn't
        REC.set_current("")
    REC.start()


def setup_scope(item):
    """The node id of the test's class, or of its file when it has none."""
    parent = item.getparent(pytest.Class) or item.getparent(pytest.Module)
    return parent.nodeid if parent is not None else item.nodeid


def credit_setup_hooks(item):
    """Make other plugins' 'pytest_runtest_setup' hooks keep the lines they run for the test's class.

    SQLAlchemy's pytest plugin sets up each test class (tables, mapped classes) from its own 'pytest_runtest_setup'
    hook, not from a fixture, when the first test of the class starts. That ran inside the first test only, so a bug
    in it picked one test of eight. What such a hook runs now counts for every test in the class (or in the file, for
    tests outside a class). pytest's own hooks are left alone: they run the fixtures, which are credited already."""
    for hook_impl in item.config.pluginmanager.hook.pytest_runtest_setup.get_hookimpls():
        function = hook_impl.function
        if getattr(function, "repomap_wrapped", False) or getattr(hook_impl, "hookwrapper", False) \
                or getattr(hook_impl, "wrapper", False) or hook_impl.plugin is sys.modules[__name__] \
                or getattr(function, "__module__", "").startswith("_pytest."):
            continue
        item_position = hook_impl.argnames.index("item") if "item" in hook_impl.argnames else None

        def wrapped(*args, original=function, item_position=item_position):
            if REC.lines is None or item_position is None:
                return original(*args)
            outer, REC.lines = REC.lines, set()
            mon.restart_events()  # lines the test already hit must fire again to be credited to the hook
            try:
                return original(*args)
            finally:
                REC.shared[("<setup hook>", setup_scope(args[item_position]))] |= REC.lines
                REC.lines = outer | REC.lines

        wrapped.repomap_wrapped = True
        hook_impl.function = wrapped


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    """Importing a test file can run package code: FastAPI's tests build their app and its routes at the top of the
    file. That runs once, before any test, but every test in the file depends on it, so it counts for each of them
    the way a module-scoped fixture does."""
    if not isinstance(collector, pytest.Module) or REC.lines is not None:
        yield
        return
    REC.lines, REC.importing = set(), True
    mon.restart_events()  # lines an earlier test file's import already hit must fire again for this one
    try:
        yield
    finally:
        REC.shared[("<import>", collector.nodeid)] |= REC.lines
        REC.lines, REC.importing = None, False


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    REC.begin_test(item.nodeid)
    REC.set_current(item.nodeid)
    credit_setup_hooks(item)  # each time: plugins in a folder's conftest.py are loaded while tests are collected
    info = getattr(item, "_fixtureinfo", None)
    keys = [("<setup hook>", setup_scope(item))]
    module = item.getparent(pytest.Module)
    if module is not None:
        keys.append(("<import>", module.nodeid))
    for name in getattr(item, "fixturenames", ()):
        defs = info.name2fixturedefs.get(name) if info else None
        if defs and defs[-1].scope != "function":
            keys.append((name, defs[-1].baseid))
    REC.uses[item.nodeid] = keys


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item):
    REC.mark_phase("call")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item):
    REC.mark_phase("teardown")


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    if fixturedef.scope == "function" or REC.lines is None:
        yield
        return
    outer, REC.lines = REC.lines, set()
    mon.restart_events()  # lines the test already hit must fire again to be credited to the fixture
    try:
        yield
    finally:
        REC.shared[(fixturedef.argname, fixturedef.baseid)] |= REC.lines
        REC.lines = outer | REC.lines


def pytest_runtest_logreport(report):
    outcome = "fail" if report.failed else "skip" if report.skipped and report.when == "setup" else "pass"
    if report.when == "teardown" or report.failed:
        REC.end_test(report.nodeid, outcome)
        REC.lines = set() if report.when != "teardown" else None
        if report.when == "teardown":
            REC.rows = None
            REC.set_current("")
            REC.finish_test(report.nodeid)
    elif report.when == "setup" and report.skipped:
        REC.end_test(report.nodeid, "skip")
        REC.rows = None


class Progress:
    """Counts finished tests and writes 'done total' to PROGRESS_FILE, at most about once a second, so 'repomap
    record' can say how far a long recording has got."""

    def __init__(self, path):
        self.path, self.done, self.total, self.written_at = path, 0, 0, 0.0

    def write(self, force=False):
        if not self.path or not (force or time.monotonic() - self.written_at >= 1):
            return
        self.written_at = time.monotonic()
        with open(self.path + ".tmp", "w") as fh:
            fh.write(f"{self.done} {self.total}")
        os.replace(self.path + ".tmp", self.path)  # the CLI never reads half a line

    def test_finished(self):
        self.done += 1
        self.write()


PROGRESS = Progress(PROGRESS_FILE)


@pytest.hookimpl(trylast=True)  # after -k and other plugins have deselected tests
def pytest_collection_modifyitems(session, config, items):
    PROGRESS.total = len(items)
    PROGRESS.write(force=True)


@pytest.hookimpl(trylast=True)
def pytest_runtest_logfinish(nodeid, location):
    PROGRESS.test_finished()


def pytest_unconfigure(config):
    PROGRESS.write(force=True)
    REC.dump()
