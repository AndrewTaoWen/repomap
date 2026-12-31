"""Runs you start yourself, recorded the same way a test is, so the Flow view can follow them: one function call with
values you choose ('repomap call'), or a whole Python command or script ('repomap trace').

  repomap call "taskboard.forms:parse_due('next week', date(2026, 11, 25))"
  repomap trace -- python scripts/import_tasks.py tasks.csv

The part before ':' is the module (or its file, 'taskboard/forms.py'); after it, any Python expression, evaluated with
that module's names in scope, plus its top package (so 'taskboard.store.TaskStore()' works from any module) and date,
datetime and timedelta. repomap writes a one-line test that evaluates it, traces that test with the pytest plugin, and
saves the calls in .repomap/runs.json under 'call::MODULE:EXPR'. Runs are kept apart from the test suite: they never
count as tests for impact, test picking, lenses or metrics, and recording or updating the graph leaves them alone.
Calling the same expression again replaces its run.

In a TypeScript/JavaScript project, 'repomap trace -- node script.js' (or '-- npx tsx script.ts') runs the Node program
with repomap's recorder loaded after the project's own loader, and saves it the same way.

'repomap trace -- CMD' runs a Python script ('python x.py ...', or just 'x.py ...'), a module ('python -m pkg ...') or an
installed Python command (a console script such as 'flask ...') inside one traced test, with sys.argv set to CMD, and
saves it under 'run::CMD' with its exit code and the last of its output.

In a TypeScript/JavaScript project the part before ':' is the source file ('src/shop/money.ts', or just 'money'), and
after it a JavaScript expression that can use that file's exports and the package index's. repomap writes a one-test
file into .repomap/call/ and runs it with the project's own test runner (Vitest, Jest, Mocha or node:test), so the
project's TypeScript settings apply (docs/typescript-design.md, D12).

'repomap call --from TEST --function KEY --set NAME=EXPR' works there too. The recorder swaps the arguments when the
test reaches that call, and each expression can use the call's own arguments ('qty=qty*5'). Unlike the Python version,
a closure or an async function can be called this way.

Like calls.json, runs.json holds the values that went in and came back. It is local data, don't commit it.
"""
import json, os, re, sys, tempfile, time
from pathlib import Path

RUNS = Path(".repomap/runs.json")
PREFIX = "call::"
COMMAND_PREFIX = "run::"
PREFIXES = (PREFIX, COMMAND_PREFIX)

# the module is imported while pytest collects the file, so its import-time code stays out of the recorded calls
TEST_FILE = '''import datetime as _datetime, importlib as _importlib, json as _json, reprlib as _reprlib, repomap_trace as _trace

_module = _importlib.import_module({module!r})
_package = _importlib.import_module({package!r})

def test_run():
    names = {{{package!r}: _package, **vars(_module)}}
    names.update(date=_datetime.date, datetime=_datetime.datetime, timedelta=_datetime.timedelta)
    short = _reprlib.Repr(maxstring=300, maxother=300, maxlist=20, maxdict=20, maxtuple=20, maxset=20).repr
    try:
        value = eval(compile({expr!r}, "<repomap call>", "eval"), names)
        with _trace.REC.paused():
            result = {{"returned": {{"type": type(value).__name__, "repr": short(value)}}}}
    except Exception as error:
        with _trace.REC.paused():
            result = {{"raised": f"{{type(error).__name__}}: {{error}}"[:300]}}
    with open({result_path!r}, "w") as out:
        _json.dump(result, out)
'''


COMMAND_FILE = '''import contextlib as _contextlib, io as _io, json as _json, os as _os, runpy as _runpy, sys as _sys, repomap_trace as _trace

def test_run():
    _sys.argv = {argv!r}
    output = _io.StringIO()
    try:
        with _contextlib.redirect_stdout(output), _contextlib.redirect_stderr(output):
            if {module!r}:
                _runpy.run_module({module!r}, run_name="__main__", alter_sys=True)
            else:
                _sys.path.insert(0, _os.path.dirname(_os.path.abspath({script!r})))
                _runpy.run_path({script!r}, run_name="__main__")
        result = {{"exit": 0}}
    except SystemExit as stop:
        if isinstance(stop.code, str):
            output.write(stop.code + "\\n")
        result = {{"exit": stop.code if isinstance(stop.code, int) else (1 if stop.code else 0)}}
    except Exception as error:
        with _trace.REC.paused():
            result = {{"raised": f"{{type(error).__name__}}: {{error}}"[:300]}}
    result["output"] = output.getvalue()[-2000:]
    with open({result_path!r}, "w") as out:
        _json.dump(result, out)
'''


def parse_command(argv):
    """CMD -> (module, script, argv as the program sees it). 'python -m pkg a' runs a module; 'python x.py a' or 'x.py a'
    a script; any other word an installed Python command found on PATH (its console script)."""
    import shutil
    words = list(argv)
    if words and re.fullmatch(r"python[\d.]*(\.exe)?", Path(words[0]).name):
        words = words[1:]
    if not words:
        sys.exit("repomap trace needs a command after '--', e.g. repomap trace -- python scripts/demo.py")
    if words[0] == "-m":
        if len(words) < 2:
            sys.exit("repomap trace: '-m' needs a module name")
        return words[1], "", [words[1], *words[2:]]
    script = words[0]
    if not script.endswith(".py") and not Path(script).is_file():
        found = shutil.which(script)
        try:
            first = Path(found).read_bytes()[:200] if found else b""
        except OSError:
            first = b""
        if not (first.startswith(b"#!") and b"python" in first.splitlines()[0]):
            sys.exit(f"repomap trace: {script!r} isn't a Python script or an installed Python command. "
                     f"Only Python runs can be traced.")
        script = found
    if not Path(script).is_file():
        sys.exit(f"repomap trace: no such script {script!r}")
    return "", script, [script, *words[1:]]


def parse(spec, package=None):
    """'module:expr' -> (module, expr). The module can be dotted ('taskboard.forms') or a file
    ('taskboard/forms.py', or 'src/taskboard/forms.py' from the repo root)."""
    module, sep, expr = spec.partition(":")
    module, expr = module.strip(), expr.strip()
    if not sep or not module or not expr:
        sys.exit("repomap call needs MODULE:EXPRESSION, e.g. \"taskboard.forms:parse_due('next week', "
                 "date(2026, 11, 25))\"")
    if module.endswith(".py"):
        base = str(Path(package).parent) + "/" if package else ""
        if base not in ("./", "") and module.startswith(base):
            module = module[len(base):]
        module = re.sub(r"(/__init__)?\.py$", "", module).replace("/", ".")
    try:
        compile(expr, "<repomap call>", "eval")
    except SyntaxError as error:
        sys.exit(f"repomap call: {expr!r} is not a Python expression ({error.msg})")
    return module, expr


def load():
    try:
        return json.loads(RUNS.read_text())
    except (OSError, ValueError):
        return {}


def save(runs):
    RUNS.parent.mkdir(exist_ok=True)
    RUNS.write_text(json.dumps(runs, separators=(",", ":")))


def _record(name, source, memory, trace, fail, write_test=None, refuse=None, **details):
    """Trace a one-test file and save the run as name. The file is written from source (a template that takes
    result_path) into a scratch folder, or by write_test(result_path), which returns the file it wrote. fail is what
    to say when the test never ran; the runner's own error lines are added to it. refuse(result) can stop with a
    message before anything is saved."""
    with tempfile.TemporaryDirectory() as folder:
        result_path = os.path.join(folder, "result.json")
        if write_test:
            test_file = write_test(result_path)
        else:
            test_file = Path(folder) / "test_repomap_run.py"
            test_file.write_text(source(result_path))

        try:
            # a runner whose own settings would skip a file in .repomap/call/ (Jest's 'roots') is told to take it
            extra_env = {"REPOMAP_CALL_FILE": str(Path(test_file).resolve())} if write_test else None
            raw = trace(memory, [str(test_file)], Path(folder) / "map.json", extra_env=extra_env)
        finally:
            if write_test:
                test_file.unlink(missing_ok=True)

        try:
            result = json.loads(Path(result_path).read_text())
        except (OSError, ValueError):  # the test never ran, e.g. the module failed to import
            why = [line.strip() for line in raw.get("output", "").splitlines() if "Error" in line][-4:]
            sys.exit("\n".join([fail, *why]) if write_test else fail)
    if refuse:
        refuse(result)

    # the run is the one test in the file (a runner that also ran other tests doesn't change which)
    calls = raw.get("calls", {})
    recorded = next((value for test, value in calls.items() if Path(test.split("::")[0]).name == Path(test_file).name),
                    next(iter(calls.values()), None)) or {"steps": 0, "truncated": False, "rows": []}
    run = dict(recorded, **details, result=result, made=time.time())
    runs = load()
    runs[name] = run
    save(runs)
    return dict(run, name=name)


def command(argv, memory, trace):
    """Trace a Python command and save it as a run, like call()."""
    import shlex
    if memory.get("language") == "javascript":
        return command_javascript(argv, memory)
    module, script, program_argv = parse_command(argv)
    name = COMMAND_PREFIX + shlex.join(argv)
    return _record(name, lambda result_path: COMMAND_FILE.format(argv=program_argv, module=module, script=script,
                                                                 result_path=result_path),
                   memory, trace, f"repomap trace: {shlex.join(argv)} did not start with {memory['python']}.",
                   command=list(argv))


def command_javascript(argv, memory):
    """command() for a TypeScript or JavaScript project: a Node program ('node x.js', 'npx tsx x.ts'), run with
    repomap's recorder loaded (_plugin/js/trace.mjs), saved as a run with its exit code and the last of its output."""
    import shlex, subprocess
    from .lang import javascript
    with tempfile.TemporaryDirectory() as folder:
        out, result_path = Path(folder) / "map.json", Path(folder) / "result.json"
        cmd, env = javascript.trace_command(argv, memory, out, result_path)
        finished = subprocess.run(cmd, env=env, capture_output=True, text=True)
        try:
            raw = json.loads(out.read_text())
            result = json.loads(result_path.read_text())
        except (OSError, ValueError):
            sys.exit(f"repomap trace: {shlex.join(argv)} did not start.\n{(finished.stdout + finished.stderr)[-2000:]}")

    result["output"] = (finished.stdout + finished.stderr)[-2000:]
    recorded = raw.get("calls", {}).get("program") or {"steps": 0, "truncated": False, "rows": []}
    name = COMMAND_PREFIX + shlex.join(argv)
    run = dict(recorded, command=list(argv), result=result, made=time.time())
    runs = load()
    runs[name] = run
    save(runs)
    return dict(run, name=name)


def call(spec, memory, trace):
    """Trace one call and save it as a run. memory gives the package, interpreter and trace options; trace is
    repomap.cli.trace. Returns the saved run with its name, the expression's result and how many calls it made."""
    if memory.get("language") == "javascript":
        return call_javascript(spec, memory, trace)
    module, expr = parse(spec, memory["package"])
    return _record(f"{PREFIX}{module}:{expr}",
                   lambda result_path: TEST_FILE.format(module=module, package=module.split(".")[0], expr=expr,
                                                        result_path=result_path),
                   memory, trace, f"repomap call: could not import {module} with {memory['python']}. Check the name, "
                   f"or pass --package if the code lives somewhere repomap didn't guess.", spec=spec, module=module,
                   expr=expr)


def call_javascript(spec, memory, trace):
    """call() for a TypeScript or JavaScript project: 'FILE:EXPRESSION', run as a one-test file in the project's own
    test runner (decision D12), with the file's exports in scope."""
    from .lang import javascript
    module_file, expression = javascript.parse_call(spec, memory.get("package"))
    module = module_file.as_posix()

    def refuse(result):
        if "invalid" in result:
            sys.exit(f"repomap call: {expression!r} is not a JavaScript expression ({result['invalid']})")

    return _record(f"{PREFIX}{module}:{expression}", None, memory, trace,
                   f"repomap call: {module} could not be loaded in the project's test runner.",
                   write_test=lambda result_path: javascript.call_test_file(memory, module_file, expression, result_path),
                   refuse=refuse, spec=spec, module=module, expr=expression)


def call_from_test(test, key, nth, sets, memory, calls, trace):
    """Re-run a recorded test up to its nth call of the function, replace the arguments in sets ("name=expression"), and
    save what that call does as a run. The arguments left alone are the test's own objects (_plugin/repomap_replay)."""
    is_javascript = memory.get("language") == "javascript"
    if not key or ":" not in key:
        sys.exit("repomap call --from needs --function KEY, e.g. " +
                 ("shopkit/cart.ts:Cart.add" if is_javascript else "taskboard/forms.py:parse_due"))
    chosen = {}
    for item in sets:
        name, sep, expr = item.partition("=")
        if not sep or not name.strip().isidentifier():
            sys.exit(f"repomap call: --set needs NAME=EXPRESSION, not {item!r}")
        # a JavaScript expression is checked by the recorder, when it is worked out
        if not is_javascript:
            try:
                compile(expr.strip(), "<repomap call>", "eval")
            except SyntaxError as error:
                sys.exit(f"repomap call: {name.strip()}={expr.strip()} is not a Python expression ({error.msg})")
        chosen[name.strip()] = expr.strip()
    recorded = calls.get(test)
    if recorded is None:
        sys.exit(f"repomap call: no recorded test {test}. See 'repomap flow tests'.")
    # a render React skipped (memo) has a row but ran nothing: it isn't a call to count
    seqs = [row[0] for row in recorded["rows"] if row[3] == key and not (row[7:] and (row[7] or {}).get("skipped"))]
    if not 1 <= nth <= len(seqs):
        sys.exit(f"repomap call: {test} has {len(seqs)} recorded calls of {key}, so there is no call {nth}.")
    # count within the part of the test the call is in: a shared fixture may run in this test now and not when recording
    call_seq, teardown_seq = recorded.get("call_seq"), recorded.get("teardown_seq")
    phase_of = lambda seq: ("setup" if call_seq is not None and seq < call_seq else  # noqa: E731
                            "cleanup" if teardown_seq is not None and seq >= teardown_seq else "test")
    seq = seqs[nth - 1]
    place = sum(1 for other in seqs if other <= seq and phase_of(other) == phase_of(seq))
    module = key.split(":")[0] if is_javascript else re.sub(r"(/__init__)?\.py$", "", key.split(":")[0]).replace("/", ".")
    short_name = key.split(":", 1)[1]
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "result.json")
        spec = dict(test=test, key=key, phase=phase_of(seq), nth=place, set=chosen, package=module.split(".")[0], out=out)
        raw = trace(memory, [test], Path(folder) / "map.json", plugin="repomap_replay",
                    extra_env={"REPOMAP_REPLAY": json.dumps(spec)})
        try:
            result = json.loads(Path(out).read_text())
        except (OSError, ValueError):
            error_line = (lambda line: "Error" in line and "ReplayStop" not in line) if is_javascript else \
                (lambda line: line.startswith(("E  ", "ERROR")))
            why = "\n".join(line.strip() for line in raw["output"].splitlines() if error_line(line))[-1000:]
            sys.exit(f"repomap call: {test} no longer reaches call {nth} of {short_name}." + (f"\n{why}" if why else ""))
    if "refused" in result:
        sys.exit(f"repomap call: can't call {short_name} from {test}: {result['refused']}.")
    expr = f"{short_name}({', '.join(f'{name}={value}' for name, value in chosen.items())})"
    name = f"{PREFIX}{module}:{expr} in {test}" + (f" (call {nth})" if nth > 1 else "")
    run = dict(result.pop("run"), result=result, made=time.time(), spec=dict(test=test, function=key, nth=nth, set=chosen),
               module=module, expr=expr)
    runs = load()
    runs[name] = run
    save(runs)
    return dict(run, name=name)


def replay(name):
    """A saved run in the shape the Flow view takes for a test, or None if there is no such run."""
    run = load().get(name)
    if run is None:
        return None
    rows = []
    for seq, depth, parent, function, args, ret, raised, *extra in run["rows"]:
        row = dict(seq=seq, depth=depth, parent_seq=parent, function=function, args=args, ret=ret, raised=raised)
        if extra and extra[0]:  # React: a render, effect or test action, as graph.test_calls gives them
            details = dict(extra[0])
            row["kind"] = details.pop("kind", "call")
            row["info"] = details
        rows.append(row)
    return dict(test=name, steps=run["steps"], truncated=bool(run["truncated"]), rows=rows,
                call_seq=run.get("call_seq"), teardown_seq=run.get("teardown_seq"), result=run.get("result"))


def listing():
    """[[name, steps, truncated]] for every saved run, newest first."""
    runs = sorted(load().items(), key=lambda item: -item[1].get("made", 0))
    return [[name, run["steps"], bool(run["truncated"])] for name, run in runs]
