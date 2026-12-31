"""The Python adapter: tests run under pytest with the 'repomap_trace' plugin, and the project's code is .py files.

Each function here answers one question that depends on the language. The CLI calls them through
'repomap.lang.for_recording(memory)', so a second language only has to answer the same questions.
"""
import ast, configparser, json, os, shlex, sys, tomllib
from pathlib import Path

NAME = "python"
LABEL = "Python"  # how messages name the language

# only the pytest plugin goes on the traced interpreter's path
PLUGIN = Path(__file__).resolve().parents[1] / "_plugin"

# pytest exit codes that mean the tests ran: 0 all passed, 1 some failed, 5 nothing to run
RAN_EXIT_CODES = (0, 1, 5)


def source_files(package):
    """Every file of the package's own code, sorted, as paths relative to where repomap runs."""
    return sorted(str(path) for path in Path(package).rglob("*.py"))


def is_source(path):
    """Whether a file is Python source."""
    return Path(path).suffix == ".py"


def parse_error(path):
    """Why the file at 'path' isn't valid Python, as (line number or None, message), or None when it parses."""
    try:
        compile(Path(path).read_bytes(), path, "exec")
    except (SyntaxError, ValueError) as error:
        return getattr(error, "lineno", None), str(getattr(error, "msg", error))

    return None


# Options in a project's pytest 'addopts' that repomap leaves out: they run the tests in other processes (xdist), stop
# early, pick a subset from the last run, or add another tracer (coverage). Each maps to whether it takes a value.
DROPPED_OPTIONS = {"-n": True, "--numprocesses": True, "--maxprocesses": True, "--dist": True, "--tx": True,
                   "-d": False, "--looponfail": False, "-f": False, "--forked": False,
                   "-x": False, "--exitfirst": False, "--maxfail": True, "--lf": False, "--last-failed": False,
                   "--ff": False, "--failed-first": False, "--nf": False, "--new-first": False, "--sw": False,
                   "--stepwise": False, "--pdb": False, "--trace": False, "--count": True,
                   "--cov": None, "--cov-report": True, "--cov-config": True, "--cov-fail-under": True,
                   "--cov-append": False, "--cov-branch": False, "--no-cov": False, "--no-cov-on-fail": False}
DROPPED_PLUGINS = ("xdist", "randomly", "pytest_cov", "cov")


def pytest_config_file(folder=Path(".")):
    """The file pytest takes its settings from when run in 'folder', found the way pytest finds it: in each folder
    from here up, pytest.ini (even empty), .pytest.ini, then pyproject.toml, tox.ini or setup.cfg that have a pytest
    section. None when there is none."""
    def has_pytest_section(path):
        if path.name == "pyproject.toml":
            tool = tomllib.loads(path.read_text()).get("tool", {})
            return "pytest" in tool
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(path)
        return parser.has_section("pytest" if path.name == "tox.ini" else "tool:pytest")

    for here in [folder.resolve(), *folder.resolve().parents]:
        for name in ("pytest.ini", ".pytest.ini"):
            if (here / name).is_file():
                return here / name
        for name in ("pyproject.toml", "tox.ini", "setup.cfg"):
            try:
                if (here / name).is_file() and has_pytest_section(here / name):
                    return here / name
            except (OSError, ValueError, configparser.Error):
                continue  # a file pytest couldn't read either
    return None


def project_addopts(folder=Path(".")):
    """The project's own pytest 'addopts', as a list of arguments, without DROPPED_OPTIONS. repomap runs pytest with
    '-o addopts=' (so xdist's '-n 4' can't split the run into worker processes) and passes these back, so the
    project's settings still hold: SymPy's '-m "not slow and not tooslow"' keeps its slow tests out, which ran
    without it for hours under the tracer."""
    path = pytest_config_file(folder)
    if path is None:
        return []
    try:
        if path.name == "pyproject.toml":
            tool = tomllib.loads(path.read_text()).get("tool", {}).get("pytest", {})
            raw = tool.get("ini_options", tool).get("addopts", "")
        else:
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(path)
            section = "tool:pytest" if path.name == "setup.cfg" else "pytest"
            raw = parser.get(section, "addopts", fallback="")
        words = raw if isinstance(raw, list) else shlex.split(raw)
    except (OSError, ValueError, configparser.Error, AttributeError):
        return []
    return without_dropped_options(words)


def without_dropped_options(words):
    """'words' without the options in DROPPED_OPTIONS (and their values) and '-p' for the plugins repomap turns off."""
    kept, index = [], 0
    while index < len(words):
        word = words[index]
        name, has_inline_value, _ = word.partition("=")
        if word == "-p" and index + 1 < len(words) and words[index + 1].removeprefix("no:").startswith(DROPPED_PLUGINS):
            index += 2
            continue
        if word.startswith("-n") and not word.startswith("--") and len(word) > 2:  # '-n4', '-nauto'
            index += 1
            continue
        if name in DROPPED_OPTIONS:
            takes_value = DROPPED_OPTIONS.get(name)
            next_is_value = index + 1 < len(words) and not words[index + 1].startswith("-")
            if not has_inline_value and (takes_value or (takes_value is None and next_is_value)):
                index += 1  # its value too
            index += 1
            continue
        kept.append(word)
        index += 1
    return kept


def traced_test_command(memory, test_args, out, plugin=None, extra_env=None):
    """The pytest command and environment that run 'test_args' under the tracer, which writes what it saw to 'out'.
    'plugin' names a second pytest plugin to load after the tracer (such as 'repomap_replay')."""
    options = memory.get("trace_opts", {})
    package = Path(memory["package"])

    # the package's parent folder lets the tests import it; the plugin folder lets pytest load the tracer
    python_path = os.pathsep.join([str(package.parent), str(PLUGIN), os.environ.get("PYTHONPATH", "")])

    # processes the tests start (Spark workers, subprocesses) trace themselves into this folder
    worker_dir = str((Path(out).parent / "workers").resolve()) if options.get("subprocesses", True) else ""

    env = {**os.environ, "PYTHONPATH": python_path,
           "REPOMAP_ROOT": str(package.resolve()), "REPOMAP_OUT": str(out), "REPOMAP_EDGES": "1",
           "REPOMAP_WORKER_DIR": worker_dir,
           "REPOMAP_STEPS": str(options.get("steps", 500)),
           "REPOMAP_VALUES": "1" if options.get("values", True) else "0",
           "REPOMAP_REPR": str(options.get("repr_len", 300)),
           "REPOMAP_TRUST_REPR": ",".join(options.get("trust_repr", [])),
           "REPOMAP_STEPS_FOR": json.dumps(options.get("steps_for") or {}),
           **(extra_env or {})}

    command = [memory["python"], "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
               "-o", "addopts=", *project_addopts(), "-p", "repomap_trace", *(["-p", plugin] if plugin else []),
               *memory.get("pytest_args", []), *test_args]
    return command, env


def could_not_run(exit_code, output, memory=None):
    """When the runner could not run the tests at all (an import or collection error, a crash, bad usage), the lines
    of its output that say why. None when the tests ran, even if some of them failed."""
    if exit_code in RAN_EXIT_CODES:
        return None

    reasons = [line for line in output.splitlines() if line.startswith(("E  ", "ERROR", "INTERNALERROR"))]
    return (reasons or output.splitlines())[-8:]


def run_command(memory, tests):
    """The command a person runs to run these tests themselves. Up to 40 tests are named one by one (a
    parametrized test once, without its '[case]'); past that, their test files are named instead."""
    if len(tests) >= 40:
        named = sorted({test.split("::", 1)[0] for test in tests})
    else:
        named = sorted({test.split("[")[0] for test in tests})

    more = " …" if len(named) > 40 else ""
    return f"{memory['python']} -m pytest -q " + " ".join(named[:40]) + more


def guess_package():
    """The one package folder under src/ (or at the top, outside tests/ and docs/), or None if there isn't exactly one."""
    candidates = list(Path("src").glob("*/__init__.py")) or [
        init for init in Path(".").glob("*/__init__.py") if init.parent.name not in ("tests", "docs")]
    return str(candidates[0].parent) if len(candidates) == 1 else None


def guess_interpreter():
    """The repo's own virtualenv if it has one (the tests need its packages), else the Python running repomap."""
    for folder in (".venv", "venv", ".env", "env"):
        for executable in (Path(folder) / "bin" / "python", Path(folder) / "Scripts" / "python.exe"):
            if executable.exists():
                return str(executable.absolute())

    return sys.executable


def extract_static(package, files=None):
    """The source layer of the code graph: dots and arrows read from the package's .py files (repomap.static)."""
    from .. import static

    return static.extract(package, files=files)


def callables(source, filename="<source>"):
    """The functions in a source text that 'repomap call' can call on their own, with the call to offer for each
    (decision D11: the editor asks the CLI instead of reading Python itself): top-level functions, and the methods of
    top-level classes. Each is {name, className?, line (0-based, the 'def'), start, end (1-based), args: [{name,
    default?, kind}], receiver ('self', 'cls' or ''), params, template}. Text that doesn't parse has none."""
    try:
        tree = ast.parse(source, filename)
    except SyntaxError:
        return []

    found = []
    for statement in tree.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(_callable(statement, source))
        elif isinstance(statement, ast.ClassDef):
            for member in statement.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found.append(_callable(member, source, statement.name))
    return found


def _callable(function, source, class_name=None):
    """One function or method as 'callables' lists it."""
    arguments = function.args
    segment = lambda node: ast.get_source_segment(source, node)  # noqa: E731

    # defaults line up with the last positional parameters; keyword-only ones have their own (None when required)
    positional = [(arg, "positional") for arg in arguments.posonlyargs] + [(arg, "any") for arg in arguments.args]
    defaults = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
    every = [(arg, kind, default) for (arg, kind), default in zip(positional, defaults)]
    every += [(arg, "keyword", default) for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults)]

    # a method's first parameter is what it is called on, unless it is a static method
    is_static = any(isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
                    for decorator in function.decorator_list)
    receiver = ""
    if class_name and not is_static and every and every[0][0].arg in ("self", "cls"):
        receiver = every.pop(0)[0].arg

    args, params = [], []
    for arg, kind, default in every:
        if default is not None:
            args.append({"name": arg.arg, "default": segment(default), "kind": kind})
            params.append(f"{arg.arg}={segment(default)}")
        else:
            args.append({"name": arg.arg, "kind": kind})
            params.append(f"{arg.arg}={arg.arg}" if kind == "keyword" else arg.arg)

    # the call offered: 'parse_due(text, today)', 'TaskStore().add(title, due=None)', or 'TaskStore()' for __init__
    joined = ", ".join(params)
    if class_name and function.name == "__init__":
        template = f"{class_name}({joined})"
    elif class_name:
        template = f"{class_name}().{function.name}({joined})"
    else:
        template = f"{function.name}({joined})"

    entry = {"name": function.name, "line": function.lineno - 1, "start": function.lineno, "end": function.end_lineno,
             "args": args, "receiver": receiver, "params": params, "template": template}
    if class_name:
        entry["className"] = class_name
    return entry
