"""repomap: remember what the test suite runs, then ask what a change will touch without running anything.

  repomap record   [--package src/pkg] [--tests tests] [--python PY] [--json]
        Trace the whole suite once and save the memory to .repomap/memory.json (lines per test,
        call graph, value summaries, and the commit + file hashes it was recorded at), plus each test's
        calls in order with short argument/return values in .repomap/calls.json (--steps N caps rows per
        test, default 500, 0 = off; --no-values; --repr-len N). Values come from your tests and can hold
        fixture secrets: .repomap/ is local data, don't commit it.
        --part-size N records big suites in parts of about N tests (whole test files), each saved as it ends
        (--parts-dir, default .repomap/parts); the same command again resumes after a crash. --jobs J runs J parts
        side by side.
  repomap impact   [TARGET ...] [--diff [REV]] [--graph [--level L] [--cutoff C]] [--json]
        TARGET is a function name (or part of one) or FILE:LINE (pkg/mod.py:42). With --diff (or no target),
        uses your uncommitted changes against the recorded commit. Reads only the memory file.
        Prints the changed functions, their callers grouped by module, the tests that run them,
        a pytest command for those tests, and anything the memory can't vouch for.
  repomap refresh  [--diff [REV]] [--json]
        Re-trace only the tests that run code in the changed files (plus changed test files) and
        merge them into the memory, so the next lookup is current without a full re-record.
  repomap graph    update [--no-full] [--max-share 0.2] [--max-commits 50] [--json]
        Bring the memory and the code graph (.repomap/graph.db) up to date: a full re-trace when
        dependencies or test setup changed or the map is too old, else re-trace only the tests that run
        changed files; then re-read changed files' source.
  repomap graph    show [KEY] [--level line|function|class|module|file] [--json]
        What the graph holds and how stale it is, or one dot's arrows in and out.
  repomap graph    metrics [KEY] [--since "12 months ago" | --all] [--sort reach] [--json]
        Per function: references, dependents, reach (code run underneath it), tests, runtime calls,
        commits that changed it, and its pace (slow, ordinary or fast).
  repomap graph    landmarks [--json]     the functions to keep labelled (ranked by reach; .repomap/landmarks.toml)
  repomap graph    groups [--json]        functions grouped by how much they call each other
  repomap status   [--json]
        What the memory covers and which package files have changed since it was recorded.
  repomap call     MODULE:EXPRESSION [--json]
        Trace one function call with values you choose, e.g. "taskboard.forms:parse_due('next week', date.today())",
        and save it in .repomap/runs.json so the Flow view can follow it next to the tests. Runs never count as tests.
  repomap trace    [--steps 2000] [--json] -- CMD
        Trace a Python command (python script.py ARGS, python -m MODULE ARGS, or an installed Python command) and
        save it in .repomap/runs.json, like 'call'.
  repomap serve    [--port 8765] [--open] [--export FILE.html]
        Open the map in a browser at a localhost link: modules and functions coloured by how many tests
        run them, a function's callers, callees and recorded values, and the impact of your uncommitted
        changes or of any functions you pick. --export writes the same page as one self-contained file.
  repomap query       fn|callers|tests|gaps [ARG] [--public] [--limit N] [--basic] [--json]
        Ask the memory what the suite actually did: value summaries for a function, who calls it,
        which tests run FILE:LINE, or arguments never seen empty / zero / negative.

Run from the repo root. Needs Python 3.12+ in the interpreter that runs the tests.
"""
import argparse, ast, difflib, hashlib, itertools, json, os, re, shlex, shutil, subprocess, sys, tempfile, time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import callstore, lang, lines

HERE = Path(__file__).resolve().parent
PLUGIN = lang.python.PLUGIN  # only the pytest plugin goes on the traced interpreter's path
MEM = Path(".repomap/memory.json")
CALLS = Path(".repomap/calls.json")  # per-test call order and values; kept apart so memory.json stays small


# ---------- helpers ----------

def git(*a, check=True):
    return subprocess.run(["git", *a], capture_output=True, text=True, check=check).stdout


def file_hash(p):
    try:
        return hashlib.sha1(Path(p).read_bytes(), usedforsecurity=False).hexdigest()[:12]
    except OSError:
        return None


def functions(src, path=""):
    """[(start, end, qualname)] for every function in a source file, sorted so the innermost wins last. 'path' says
    which language the file is in: a .ts or .js file is read by the TypeScript reader, anything else as Python."""
    if lang.for_file(path) is lang.javascript:
        return lang.javascript.functions(src, path)
    out = []
    def walk(node, prefix):
        for n in ast.iter_child_nodes(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = f"{prefix}{n.name}"
                out.append((min([n.lineno] + [d.lineno for d in n.decorator_list]), n.end_lineno, q))
                walk(n, q + ".<locals>.")
            elif isinstance(n, ast.ClassDef):
                walk(n, f"{prefix}{n.name}.")
    try:
        walk(ast.parse(src), "")
    except SyntaxError:
        pass
    return sorted(out, key=lambda x: (x[0], -x[1]))


# a target like 'pkg/mod.py:42' or 'shopkit/cart.ts:12': a file and a line in it
FILE_AND_LINE = re.compile(r"(.+\.(?:py|[cm]?[jt]sx?)):(\d+)$")

# changed files in the test folders that are tests to run again (not data files or snapshots)
TEST_FILE_SUFFIXES = (".py", *lang.javascript.SOURCE_SUFFIXES)


def func_at(fs, line):
    best = None
    for s, e, q in fs:
        if s <= line <= e:
            best = q
    return best


def module(key):
    """The module a key is in, the way people write it: 'pkg.mod' for 'pkg/mod.py', 'shopkit/cart' for
    'shopkit/cart.ts' (JS modules are named by their path)."""
    file = key.split(":", 1)[0]
    if lang.for_file(file) is lang.javascript:
        return re.sub(r"\.[a-z]+$", "", file)
    return re.sub(r"(/__init__)?\.py$", "", file).replace("/", ".")


def package_prefix(package):
    """The folder that holds the package, as it starts every recorded path: 'src/' for src/pkg, and '' for a package
    at the top of the repo (Path('pkg').parent is '.', and './' would not match paths like 'pkg/x.py')."""
    parent = Path(package).parent.as_posix()
    return "" if parent == "." else parent + "/"


def load():
    if not MEM.exists():
        sys.exit("No memory yet. Run: repomap record")
    m = json.loads(MEM.read_text())
    if m.get("prefix") == "./":  # recorded before package_prefix: a top-level package
        m["prefix"] = ""
    return lines.make_compact(m)  # saved before line sets: a "lines" list per test


def save(m):
    MEM.parent.mkdir(exist_ok=True)
    lines.drop_unused_sets(m)
    MEM.write_text(json.dumps(m, separators=(",", ":")))


def test_paths(m):
    """The test paths a recording ran: one path (stored as a string, as before) or several."""
    return [m["tests"]] if isinstance(m["tests"], str) else list(m["tests"])


def selection(m):
    """The pytest arguments that pick the recorded tests: the test paths, then -k if one was given."""
    return [*test_paths(m), *(["-k", m["keyword"]] if m.get("keyword") else [])]


def trace(m, test_args, out, plugin=None, extra_env=None, progress=None):
    """Run the tests under the tracer and return what it wrote to out. With progress (a label such as 'Recording'),
    show how many tests have finished while it runs."""
    cmd, env = traced_pytest(m, test_args, out, plugin, extra_env)
    returncode, stdout, stderr = run_showing_progress(cmd, env, Path(out).parent / "progress", label=progress)
    if not Path(out).exists():
        sys.exit(f"Tracing failed:\n{stdout[-2000:]}\n{stderr[-2000:]}")
    return {**json.loads(Path(out).read_text()), "exit": returncode, "output": stdout + stderr}


def traced_pytest(m, test_args, out, plugin=None, extra_env=None):
    """The command and environment that run test_args under the tracer, which writes what it saw to out. The
    recording's language adapter builds them (pytest with the 'repomap_trace' plugin for Python)."""
    return lang.for_recording(m).traced_test_command(m, test_args, out, plugin, extra_env)


def collect_tests(python, test_args, pytest_args=(), package=None):
    """Ask pytest which tests it finds, without running any ('pytest --collect-only'), and which files collecting them
    imported. Stops, before any tracing, when pytest isn't installed, can't collect the tests, or finds none.
    Returns {'tests': [test ids], 'imported': [absolute file paths], 'rootdir': pytest's root folder}."""

    # Give pytest the same import path the traced run will have, so a test that imports here imports there too:
    # the package's parent folder ('src' for src/mypkg), or, with no package chosen yet, both usual layouts.
    if package:
        import_path = [str(Path(package).parent)]
    elif Path("src").is_dir():
        import_path = ["src", "."]
    else:
        import_path = ["."]

    with tempfile.TemporaryDirectory() as scratch_folder:
        # Our small pytest plugin ('repomap_collect') writes what pytest collected to this file.
        collected_file = Path(scratch_folder) / "collected.json"
        env = {**os.environ, "REPOMAP_COLLECT_OUT": str(collected_file),
               "PYTHONPATH": os.pathsep.join([*import_path, str(PLUGIN), os.environ.get("PYTHONPATH", "")])}

        # The same flags as the traced run, plus '--collect-only': pytest finds and imports the tests, runs none.
        command = [python, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-p", "no:randomly",
                   "-o", "addopts=", *lang.python.project_addopts(), "-p", "repomap_collect", *pytest_args, *test_args]
        collection = subprocess.run(command, env=env, capture_output=True, text=True)
        pytest_output = collection.stdout + collection.stderr

        # 1. pytest isn't installed in the interpreter that runs the tests.
        if "No module named pytest" in pytest_output:
            sys.exit(f"pytest isn't installed in {python}, which runs your tests. Install it there:\n"
                     f"  {shlex.quote(python)} -m pip install pytest\n"
                     "Or point --python at the interpreter your tests use (default: ./.venv or ./venv if there is "
                     "one, else the Python repomap is installed in).")

        collected = json.loads(collected_file.read_text()) if collected_file.exists() else None

    # How to name the tests in messages, and how to repeat the collection by hand.
    test_args_text = " ".join(map(shlex.quote, test_args))
    where = test_args_text or "this folder"

    # 2. pytest ran but couldn't collect the tests: an import error, a missing path, a bad option.
    #    (Exit code 5 only means 'no tests', handled next.)
    if collected is None or collection.returncode not in (0, 5):
        error_lines = [line for line in pytest_output.splitlines()
                       if line.startswith(("E  ", "ERROR", "INTERNALERROR"))]
        shown = (error_lines or pytest_output.splitlines())[-12:]
        sys.exit(f"pytest couldn't collect the tests in {where}, so nothing was recorded:\n"
                 + "\n".join(f"  {line}" for line in shown)
                 + f"\nSee the whole error: {shlex.quote(python)} -m pytest --collect-only -q {test_args_text}".rstrip()
                 + wrong_folder_hint(package))

    # 3. pytest found nothing to run.
    if not collected["tests"]:
        sys.exit(f"pytest found no tests in {where} (from {collected['rootdir']}). Run repomap from your project's "
                 "root folder (where you run pytest), or pass --tests." + wrong_folder_hint(package))

    return collected


def test_roots(collected):
    """The top folders (or files) the collected tests live in, from this folder: ['tests'] for tests/unit/test_a.py
    and tests/test_b.py."""
    this_folder = Path.cwd().resolve()
    roots = set()

    for test_id in collected["tests"]:
        # A test id is 'path/to/test_file.py::test_name', with the path from pytest's root folder.
        test_file = (Path(collected["rootdir"]) / test_id.split("::", 1)[0]).resolve()

        try:
            path_parts = test_file.relative_to(this_folder).parts
        except ValueError:  # outside this folder: keep the whole path
            path_parts = (str(test_file),)

        roots.add(path_parts[0])

    return sorted(roots)


PROGRESS_EVERY_SECONDS = 30  # how often a progress line is printed when stderr is not a terminal


def duration(seconds):
    """'45s', '4m 10s' or '1h 05m': short enough for a progress line."""
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"


def progress_line(label, done, total, elapsed):
    """'Recording: 1,234 of 3,709 tests (33%), 4m 10s so far, about 8m 20s left'."""
    line = f"{label}: {done:,} of {total:,} tests"
    if total:
        line += f" ({100 * done // total}%)"
    line += f", {duration(elapsed)} so far"
    if 0 < done < total:
        line += f", about {duration(elapsed / done * (total - done))} left"
    return line


def run_showing_progress(cmd, env, progress_path, label=None):
    """Run pytest and return (exit code, stdout, stderr). With a label, the traced run writes 'done total' to
    progress_path and a progress line goes to stderr: rewritten in place on a terminal, every
    PROGRESS_EVERY_SECONDS otherwise (a log file or CI), with a last line when the run ends."""
    if not label:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr
    progress_path = Path(progress_path)
    progress_path.unlink(missing_ok=True)
    on_terminal = sys.stderr.isatty()
    started, shown_at, shown = time.monotonic(), time.monotonic(), ""

    def current_line():
        try:
            done, total = map(int, progress_path.read_text().split())
        except (OSError, ValueError):
            return None  # not collected yet
        return progress_line(label, done, total, time.monotonic() - started)

    with tempfile.TemporaryFile("w+") as out_file, tempfile.TemporaryFile("w+") as err_file:
        process = subprocess.Popen(cmd, env={**env, "REPOMAP_PROGRESS": str(progress_path)},
                                   stdout=out_file, stderr=err_file, text=True)
        while process.poll() is None:
            time.sleep(0.5)
            line = current_line()
            if line and on_terminal:
                sys.stderr.write("\r" + line.ljust(len(shown)))
                shown = line
            elif line and time.monotonic() - shown_at >= PROGRESS_EVERY_SECONDS:
                sys.stderr.write(line + "\n")
                shown_at = time.monotonic()
            sys.stderr.flush()
        line = current_line()
        if on_terminal and shown:
            sys.stderr.write("\r" + " " * len(shown) + "\r")
        elif line and not on_terminal:
            sys.stderr.write(line + "\n")  # where the log ends up: how many ran and how long it took
        sys.stderr.flush()
        progress_path.unlink(missing_ok=True)
        out_file.seek(0)
        err_file.seek(0)
        return process.returncode, out_file.read(), err_file.read()


def check_source(m):
    """Stop if a changed package file doesn't parse: tracing it can only lose what the recording has."""
    adapter = lang.for_recording(m)
    for path in package_files(m):
        if file_hash(path) != m["hashes"].get(path):
            error = adapter.parse_error(path)
            if error:
                line, message = error
                where = f":{line}" if line else ""
                sys.exit(f"Not refreshed: {path}{where} is not valid {adapter.LABEL} ({message}). "
                         f"The recording is unchanged.")


def check_ran(raw, m=None):
    """Stop if the test runner could not run the tests (an import or collection error, a crash, bad usage). Failing
    tests are fine: they ran, so what they did is recorded."""
    why = lang.for_recording(m or {}).could_not_run(raw["exit"], raw.get("output", ""), m)
    if why is not None:
        sys.exit("Not refreshed: the tests could not run. The recording is unchanged.\n" + "\n".join(why))


def worktree_snapshot(keep=True):
    """A git tree of the working tree as it is now (tracked + untracked, minus ignored), kept alive by
    refs/repomap/memory. The memory remembers this tree, so later diffs are against exactly what was traced."""
    with tempfile.TemporaryDirectory() as td:
        env = {**os.environ, "GIT_INDEX_FILE": f"{td}/index"}
        run = lambda *a: subprocess.run(["git", *a], env=env, capture_output=True, text=True)  # noqa: E731
        if run("rev-parse", "--git-dir").returncode:
            return None
        run("read-tree", "HEAD")
        run("add", "-A", "--", ".", ":(exclude).repomap", ":(exclude,glob)**/__pycache__/**")  # not the memory itself
        tree = run("write-tree").stdout.strip()
    head = git("rev-parse", "HEAD", check=False).strip()
    commit = subprocess.run(["git", "commit-tree", tree, *(["-p", head] if head else []), "-m", "repomap memory"],
                            capture_output=True, text=True, env={**os.environ, "GIT_AUTHOR_NAME": "repomap",
                            "GIT_AUTHOR_EMAIL": "repomap@localhost", "GIT_COMMITTER_NAME": "repomap",
                            "GIT_COMMITTER_EMAIL": "repomap@localhost"}).stdout.strip()
    if commit and keep:
        git("update-ref", "refs/repomap/memory", commit, check=False)
    return commit or None


def package_files(m):
    """The package's own source files, as the recording's language adapter finds them."""
    return lang.for_recording(m).source_files(m["package"])


COMPILED_SUFFIXES = (".so", ".pyd")


def compiled_twin(path):
    """The compiled extension built from this .py file, if one sits next to it ('_row_cy.cpython-313-x86_64-linux-gnu.so'
    beside '_row_cy.py', as Cython builds SQLAlchemy). Python imports the compiled copy, so the tests never run this
    file's lines, and an edit to it changes nothing until the extension is rebuilt."""
    path = Path(path)
    if path.suffix != ".py" or not path.parent.is_dir():
        return None
    for other in sorted(path.parent.iterdir()):
        if other.suffix in COMPILED_SUFFIXES and other.name.split(".")[0] == path.stem:
            return other.name
    return None


def compiled_files(m, keys=None):
    """{file as recorded ('pkg/x.py'): its compiled twin} for the package files that have one; with keys, only the
    files those function keys are in."""
    wanted = None if keys is None else {key.split(":", 1)[0] for key in keys}
    found = {}
    for path in package_files(m):
        rel = path[len(m.get("prefix", "")):]
        if wanted is not None and rel not in wanted:
            continue
        twin = compiled_twin(path)
        if twin:
            found[rel] = twin
    return found


def print_compiled(compiled):
    """The note impact and record print about compiled files."""
    if compiled:
        print("\nCompiled: the tests run the compiled copy of these files, not the .py, so their functions show no "
              "tests here.\nAn edit to one changes nothing until you rebuild it.")
        for rel, twin in sorted(compiled.items()):
            print(f"  {rel}  (runs as {twin})")


# ---------- record ----------

def guess_package():
    package = lang.python.guess_package()
    if package is None:
        sys.exit("Pass --package (e.g. src/mypkg).")
    return package


def guess_python():
    """The repo's own virtualenv if it has one (the tests need its packages), else this interpreter."""
    return lang.python.guess_interpreter()


def load_calls():
    """The recorded call order, read a test at a time (see callstore.py): get(test), 'in', items()."""
    try:
        return callstore.StoredCalls(CALLS)
    except (OSError, ValueError):
        return {}


def save_calls(calls):
    """Write calls.json from a dict or a stream of (test, run) pairs, one test per line. A finished file written
    elsewhere (record in parts) is moved into place."""
    if isinstance(calls, callstore.StoredCalls) and calls.whole is None and calls.path.resolve() != CALLS.resolve():
        CALLS.parent.mkdir(exist_ok=True)
        shutil.move(calls.path, CALLS)
        return
    callstore.save(CALLS, calls)


# Folder names whose files are never the project's own package.
NOT_CODE = {"node_modules", "site-packages", "__pycache__", "build", "dist", "venv", "env"}


def is_not_project_code(folder):
    """Folders whose files are never the project's own package: hidden ones, virtualenvs, builds, node_modules."""
    return folder.name.startswith(".") or folder.name in NOT_CODE or (folder / "pyvenv.cfg").exists()


def packages_the_tests_import(collected):
    """The package folders in this project that collecting the tests imported, most-imported first, as relative
    paths ('src/mypkg'). Not a guess from folder names: these are the files pytest loaded. Test files, conftest.py,
    test packages and anything in a virtualenv are left out."""
    this_folder = Path.cwd().resolve()
    test_files = {(Path(collected["rootdir"]) / test_id.split("::", 1)[0]).resolve()
                  for test_id in collected["tests"]}
    files_per_package = defaultdict(int)

    for imported in collected["imported"]:
        file = Path(imported).resolve()

        # Only files inside this project: not the standard library or installed packages.
        try:
            relative = file.relative_to(this_folder)
        except ValueError:
            continue

        # Not the tests themselves, and nothing inside a virtualenv, build or hidden folder.
        folders_on_the_way = [this_folder.joinpath(*relative.parts[:depth]) for depth in range(1, len(relative.parts))]
        if file in test_files or file.name == "conftest.py" or any(map(is_not_project_code, folders_on_the_way)):
            continue

        # A loose module (no __init__.py beside it) is not a package folder --package could take.
        package_folder = file.parent
        if not (package_folder / "__init__.py").exists():
            continue

        # Climb to the top package: src/mypkg/sub/x.py counts for src/mypkg.
        while package_folder.parent != this_folder and (package_folder.parent / "__init__.py").exists():
            package_folder = package_folder.parent

        # A tests/ folder with an __init__.py is a package too, but it holds the tests, not the code.
        if any(test_file.is_relative_to(package_folder) for test_file in test_files):
            continue

        files_per_package[package_folder.relative_to(this_folder).as_posix()] += 1

    return sorted(files_per_package, key=lambda package: (-files_per_package[package], package))


def package_folders_here(root=Path(".")):
    """Folders that hold a package (an __init__.py), for the messages: src/<pkg>, else top-level folders; when this
    folder has none, the ones a folder or two down (a repo that keeps its Python project in cli/, say)."""

    def packages_in(folder):
        if not folder.is_dir():
            return []
        return sorted(child.relative_to(root).as_posix() for child in folder.iterdir()
                      if child.is_dir() and not is_not_project_code(child) and child.name not in ("tests", "test")
                      and (child / "__init__.py").exists())

    # src layout first, then flat layout.
    packages_here = packages_in(root / "src") or packages_in(root)
    if packages_here:
        return packages_here, []

    # None here: look one folder down, in both layouts (cli/src/repomap, lib/mypkg).
    subfolders = sorted(child for child in root.iterdir() if child.is_dir() and not is_not_project_code(child))
    packages_deeper = [package for subfolder in subfolders
                       for package in packages_in(subfolder / "src") + packages_in(subfolder)]
    return [], packages_deeper


def split_project_folder(path):
    """'cli/src/repomap' -> ('cli', 'src/repomap'); 'lib/mypkg' -> ('lib', 'mypkg'): where to cd, and the
    --package to pass from there."""
    project, _, package = path.rpartition("/src/")
    if project:
        return project, "src/" + package
    return str(Path(path).parent), Path(path).name


def what_package_means():
    """What --package takes, with this folder's package folders as ready-to-run commands."""
    packages_here, packages_deeper = package_folders_here()

    lines = ["--package takes the folder that holds your code: the one with __init__.py, for example",
             "  src/mypkg   (src layout)", "  mypkg       (flat layout)"]

    if packages_here:
        lines += ["Package folders here:", *(f"  repomap record --package {package}" for package in packages_here[:5])]
    elif packages_deeper:
        lines += ["This folder has no package; these are further down. Run repomap from their project folder "
                  "(the one you run pytest from):",
                  *(f"  cd {project} && repomap record --package {package}"
                    for project, package in map(split_project_folder, packages_deeper[:5]))]

    return "\n".join(lines)


def wrong_folder_hint(package):
    """When no --package was given and this folder has no package but one further down does, the likely cause of a
    failed collection: repomap was run from the repo's root instead of its Python project's folder."""
    packages_here, packages_deeper = package_folders_here()
    if package or packages_here or not packages_deeper:
        return ""

    return "\n\nThis folder has no package of its own. Did you mean to run repomap from its Python project?\n" + \
        "\n".join(f"  cd {project} && repomap record --package {name}"
                   for project, name in map(split_project_folder, packages_deeper[:5]))


def choose_package(collected):
    """The package the tests import, said out loud. Stops with the choices when they import none or several."""
    imported_packages = packages_the_tests_import(collected)

    # Exactly one: use it, and say so (on stderr, so --json output stays clean).
    if len(imported_packages) == 1:
        print(f"Using --package {imported_packages[0]} (the package your tests import).", file=sys.stderr)
        return imported_packages[0]

    # Several: the person picks.
    if imported_packages:
        sys.exit("Your tests import more than one package from this folder. Pick one:\n" +
                 "\n".join(f"  repomap record --package {package}" for package in imported_packages[:5]))

    # None: the tests import the package only inside test functions, or from somewhere else (an installed copy).
    sys.exit("Your tests don't import a package from this folder (at least not when pytest collects them). "
             "Pass --package.\n" + what_package_means())


def check_package(package):
    """Stop if the package folder is missing, or is the project folder itself (that would trace the virtualenv and
    the tests as if they were the project's code)."""
    if not Path(package).is_dir():
        sys.exit(f"No folder at {package}.\n" + what_package_means())

    if Path(package).resolve() == Path.cwd().resolve():
        sys.exit("--package can't be the project folder itself: that would trace your virtualenv and tests as if "
                 "they were your code.\n" + what_package_means())


def check_python(python):
    """Stop early, with a plain message, if the interpreter is older than 3.12 (the tracer uses sys.monitoring)."""
    found = subprocess.run([python, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                           capture_output=True, text=True)
    version = found.stdout.strip()
    if found.returncode != 0 or not version:
        sys.exit(f"Could not run {python}: {(found.stderr or '').strip()[-300:]}")
    major, minor = map(int, version.split("."))
    if (major, minor) < (3, 12):
        sys.exit(f"repomap records with sys.monitoring, which needs Python 3.12 or newer; {python} is {version}. "
                 "Point --python at a 3.12+ interpreter that has the project's test dependencies.")


def build_graph(m):
    """Build .repomap/graph.db from the new recording, so flow, the editor and 'impact --graph' work right away."""
    from . import graph
    db = graph.build(m["package"], m, load_calls())
    with db:
        graph.set_meta(db, commit=m.get("commit") or "", built=str(time.time()))
    return graph.summary(db)


def plan_javascript_record(a):
    """The package folder and test paths for recording a JavaScript/TypeScript project. Stops, saying what to do,
    for options that only work with pytest and when the package can't be found."""
    adapter = lang.javascript
    for option, given in (("-k", getattr(a, "keyword", None)), ("--pytest-args", getattr(a, "pytest_args", None)),
                          ("--part-size", getattr(a, "part_size", None))):
        if given:
            sys.exit(f"{option} only works with Python projects for now.")
    runner = adapter.runner_named(a.runner)
    runner.entry(Path("."))  # stops early, with what to do, when the runner isn't installed

    package = (a.package or "").rstrip("/") or adapter.guess_package()
    if not package:
        sys.exit("Pass --package: the folder with your code, e.g. src/mylib (or src).")
    if not Path(package).is_dir() or not adapter.source_files(package):
        sys.exit(f"--package {package} has no JavaScript or TypeScript files.")

    paths = [a.tests] if isinstance(a.tests, str) else list(a.tests or [])
    return package, paths


def record(a):
    language = getattr(a, "language", None) or lang.detect()
    if language == lang.javascript.NAME:
        # the runner from package.json; a recording names it, so refresh and impact use the same one
        a.runner = lang.javascript.detect_runner() or lang.javascript.DEFAULT_RUNNER
        package, paths = plan_javascript_record(a)
        a.package = package
        a.python = lang.javascript.guess_interpreter()
        return record_planned(a, language, package, paths)

    check_python(a.python)

    # A package given on the command line is checked now; otherwise it comes from what the tests import (below).
    package = (a.package or "").rstrip("/") or None
    if package:
        check_package(package)

    # Which tests: the ones asked for, else tests/ when there is one, else whatever pytest's own settings find.
    paths = [a.tests] if isinstance(a.tests, str) else list(a.tests or [])
    if not paths and Path("tests").is_dir():
        paths = ["tests"]

    # Before tracing anything, ask pytest which tests it finds. This stops right away, with pytest's own error,
    # when pytest is missing, the tests can't be imported, or there are none.
    pytest_args = getattr(a, "pytest_args", None) or []
    pytest_args = shlex.split(pytest_args) if isinstance(pytest_args, str) else list(pytest_args)
    keyword = ["-k", a.keyword] if getattr(a, "keyword", None) else []
    collected = collect_tests(a.python, [*paths, *keyword], pytest_args, package)

    # pytest found the tests by its own settings: remember their folders, so refresh runs the same tests.
    if not paths:
        paths = test_roots(collected)

    # No --package: use the package the tests imported while pytest collected them.
    if not package:
        package = choose_package(collected)
        check_package(package)
    a.package = package
    return record_planned(a, lang.python.NAME, package, paths)


def record_planned(a, language, package, paths):
    """Record once the language, package and test paths are known: trace the tests and save the memory."""
    m = dict(language=language, package=a.package.rstrip("/"), tests=paths[0] if len(paths) == 1 else paths,
             python=a.python,
             commit=worktree_snapshot(),
             trace_opts=dict(steps=getattr(a, "steps", 500), values=not getattr(a, "no_values", False),
                             subprocesses=not getattr(a, "no_subprocesses", False),
                             repr_len=getattr(a, "repr_len", 300), trust_repr=getattr(a, "trust_repr", None) or []))
    if getattr(a, "steps_for", None):  # caps raised for single tests with 'flow run --steps'
        m["trace_opts"]["steps_for"] = a.steps_for
    if getattr(a, "runner", None):  # JS only: the test runner, so refresh runs the tests the same way
        m["runner"] = a.runner
    if getattr(a, "hide_tests", False):
        m["hide_tests"] = True
    if getattr(a, "pytest_args", None):  # kept, so refresh and graph update run the tests the same way
        m["pytest_args"] = shlex.split(a.pytest_args) if isinstance(a.pytest_args, str) else list(a.pytest_args)
    part_size = getattr(a, "part_size", None)
    if part_size:  # kept, so a full re-trace from 'graph update' runs in parts too
        m["parts"] = dict(size=part_size, jobs=getattr(a, "jobs", 1) or 1)
    t0 = time.time()
    parts_folder = None
    with tempfile.TemporaryDirectory() as td:
        if getattr(a, "keyword", None):
            m["keyword"] = a.keyword
        if part_size:
            from . import parts
            raw, parts_folder = parts.record_in_parts(sys.modules[__name__], m, selection(m), part_size,
                                                      m["parts"]["jobs"], getattr(a, "parts_dir", None))
        else:
            raw = trace(m, selection(m), Path(td) / "map.json", progress="Recording")
    if getattr(a, "keep", False):  # replacing a recording that works: only by one that ran
        check_ran(raw, m)
    if "line_sets" not in raw:  # one traced run: its lines are 'file:LINE' strings (parts come already compact)
        table = lines.SetTable()
        raw["tests"], raw["line_sets"] = lines.compact_tests(raw["tests"], table), table.line_sets
    m.update(prefix=package_prefix(m["package"]), tests_map=raw["tests"], line_sets=raw["line_sets"],
             functions=raw["functions"],
             edges=raw["edges"], hashes={f: file_hash(f) for f in package_files(m)}, recorded=time.time())
    m.update(full_commit=m["commit"], full_recorded=m["recorded"])  # the graph's recompute rules count from here
    save(m)
    save_calls(raw.get("calls", {}))
    if parts_folder is not None:  # everything is in the memory now: the saved parts are no longer needed
        shutil.rmtree(parts_folder, ignore_errors=True)
    res = dict(tests=len(raw["tests"]), functions=len(raw["functions"]), edges=len(raw["edges"]),
               seconds=round(time.time() - t0, 1), memory=str(MEM), commit=m["commit"])
    if "parts" in raw:
        res["parts"] = raw["parts"]
    if not getattr(a, "quiet", False) and not getattr(a, "no_graph", False):  # 'graph update' builds it itself
        res["graph"] = build_graph(m)
    if getattr(a, "json", False):
        print(json.dumps(res, indent=1))
    elif not getattr(a, "quiet", False):
        print(f"Recorded {res['tests']} tests, {res['functions']} functions, {res['edges']} call edges "
              f"in {res['seconds']:.0f}s -> {MEM}" + (" and .repomap/graph.db" if "graph" in res else ""))
        print_compiled(compiled_files(m))

    # Each recorded test keeps the line sets it ran in the package. If no test has any, the recording is empty.
    if not any(info.get("sets") for info in raw["tests"].values()):
        print(no_package_code_warning(m["package"], res["tests"]), file=sys.stderr)

    return res


def no_package_code_warning(package, tests_recorded):
    """The tests ran but none of them ran a line of the package: the recording is empty, most likely because
    --package names another folder than the code the tests import."""
    return (f"\nWARNING: {tests_recorded} tests ran, but none of them ran code in {package}. Lenses, impact and "
            f"flow will show nothing.\nIs {package} the folder with the code your tests import? Leave "
            "--package out and repomap uses the package the tests import.")


# ---------- working out what changed ----------

def old_source(m, path):
    """The file as it was when the memory was last recorded or refreshed, or the current file if unknown."""
    if m.get("commit"):
        # './' makes git read the path from where repomap runs, not from the top of the repository
        src = subprocess.run(["git", "show", f"{m['commit']}:./{path}"], capture_output=True, text=True)
        if src.returncode == 0:
            return src.stdout
    return Path(path).read_text() if Path(path).exists() else ""


def is_changed_test_file(m, path):
    """Whether a changed file (repo-relative path) is one of the recorded tests' files rather than package code.
    A file under a recorded test path counts, unless that test path holds the package itself: SymPy keeps its tests
    in sympy/*/tests/ and has no tests/ folder, so the recording's test path is 'sympy', and every package file would
    otherwise count as a test file (an edit then picked only the edited file's own tests, and refresh none). Inside
    the package, only test code counts: a tests/, test/ or testing/ folder, test_*.py, *_test.py, conftest.py, or a
    JavaScript *.test.* / *.spec.* file."""
    from .graph import is_test_code
    test_roots = tuple(p.split("::", 1)[0] for p in test_paths(m))
    if not path.startswith(test_roots):
        return False
    package = m["package"].rstrip("/")
    if not (path == package or path.startswith(package + "/")):
        return True
    name = path.rsplit("/", 1)[-1]
    return is_test_code(path) or ".test." in name or ".spec." in name


def changed_targets(m, rev):
    """{key "rel/file.py:Qual"} touched by the diff between the memory's snapshot (or REV) and the working tree,
    plus changed test files. Uses the recorded version of each file to find the functions."""
    base = rev or m.get("commit") or "HEAD"
    now = worktree_snapshot(keep=False) or "HEAD"  # includes untracked files, like the memory's snapshot
    # '--relative': paths from where repomap runs, as the memory spells them, also for a project in a subfolder of
    # its git repository (a monorepo's apps/web)
    diff = git("diff", "-U0", "--no-renames", "--relative", base, now, "--", m["package"],
               *(p.split("::", 1)[0] for p in test_paths(m)))
    keys, test_files, cur = set(), set(), None
    fs_cache = {}
    for l in diff.splitlines():
        if l.startswith("--- "):
            cur = None if l == "--- /dev/null" else l[6:]
        elif l.startswith("+++ ") and cur is None:
            cur = l[6:]
        elif l.startswith("@@") and cur:
            if is_changed_test_file(m, cur):
                test_files.add(cur)
                continue
            if not lang.for_recording(m).is_source(Path(cur)) or not cur.startswith(m["package"]):
                continue
            mm = re.match(r"@@ -(\d+)(?:,(\d+))?", l)
            start, n = int(mm[1]), int(mm[2] or 1)
            fs = fs_cache.setdefault(cur, functions(old_source(m, cur), cur))
            rel = cur[len(m["prefix"]):]
            hit = False
            for ln in (range(start, start + n) if n else range(start, start + 2)):
                q = func_at(fs, ln)
                if q:
                    keys.add(f"{rel}:{q}")
                    hit = True
            if not hit:
                keys.add(f"{rel}:<module level>")
    return keys, test_files


def in_source(m, name):
    """Functions no test ran (so not in the memory) whose name is name, read from the package's source: code that
    only runs in other processes, like a function Spark runs as a UDF."""
    found = []
    for path in package_files(m):
        text = Path(path).read_text(errors="replace")
        if name.split(".")[-1] in text:
            rel = path[len(m["prefix"]):]
            found += [f"{rel}:{q}" for _, _, q in functions(text, path) if q == name or q.endswith("." + name)]
    return found


def resolve(m, targets, unmatched=None):
    """Function names, partial names or path.py:LINE -> memory keys. Names that match nothing go to unmatched."""
    keys = set()
    for t in targets:
        mm = FILE_AND_LINE.match(t)
        if mm:
            path = mm[1] if mm[1].startswith(m["prefix"]) else m["prefix"] + mm[1]
            q = func_at(functions(old_source(m, path), path), int(mm[2]))
            keys.add(f"{path[len(m['prefix']):]}:{q or '<module level>'}")
            continue
        found = [k for k in m["functions"] if k.endswith(":" + t) or k.endswith("." + t)] or \
                [k for k in m["functions"] if t in k] or in_source(m, t)
        if not found:
            if unmatched is None:
                print(f"  (nothing in memory matches {t!r})")
            else:
                unmatched.append(t)
        keys.update(found)
    return keys


# ---------- impact ----------

def lines_index(m):
    """Which tests ran which lines of each file (see lines.LineIndex)."""
    return lines.LineIndex(m)


def tests_for(m, keys, by_file):
    out = defaultdict(set)
    cache = {}
    for k in keys:
        rel, q = k.split(":", 1)
        path = m["prefix"] + rel
        fs = cache.setdefault(rel, functions(old_source(m, path), path))
        if q in ("<module level>", "<new file>"):
            out[k] = by_file.tests_in_file(rel)  # anything that runs code in the file
            continue
        out[k] = by_file.tests_running(rel, [(s, e) for s, e, qq in fs if qq == q])
    return out


def hiding_tests(m, hide_tests=None):
    """Whether to leave in-package test code out of callers: the command's choice, else 'record --hide-tests'."""
    return m.get("hide_tests", False) if hide_tests is None else hide_tests


def callers_of(m, keys, depth=2, hide_tests=None):
    from .graph import is_test_code
    hide = hiding_tests(m, hide_tests)
    up = defaultdict(set)
    for caller, callee in m["edges"]:
        if caller != "<test>" and caller != callee and not (hide and is_test_code(caller)):
            up[callee].add(caller)
    seen, frontier, layers = set(keys), set(keys), []
    for _ in range(depth):
        nxt = {c for k in frontier for c in up.get(k, ())} - seen
        if not nxt:
            break
        layers.append(nxt)
        seen |= nxt
        frontier = nxt
    return layers


def compute_impact(m, targets=(), diff=None, use_diff=True, depth=2, hide_tests=None):
    """The impact of named targets, or of the working-tree diff against the memory's snapshot (or REV)."""
    t0 = time.time()
    unmatched = []
    if targets:
        keys, test_files = resolve(m, targets, unmatched), set()
        source = "named targets"
    else:
        keys, test_files = changed_targets(m, diff)
        source = f"changes since {(diff or m.get('commit') or 'HEAD')[:10]}"
    by_file = lines_index(m)
    per_key = tests_for(m, keys, by_file)
    # functions Spark runs in its worker processes (udf(f), rdd.map(f)): the tracer never sees them there, so add
    # the tests of the code that hands them to Spark or calls the UDF
    from .workers import worker_functions
    shipped = worker_functions(m, {k for k in keys if not k.endswith(">")})
    for key, users in shipped.items():
        per_key[key] = set(per_key.get(key, ())).union(*tests_for(m, users, by_file).values())
    tests = set().union(*per_key.values()) if per_key else set()
    for tf in test_files:
        tests |= {t for t in m["tests_map"] if t.startswith(tf)} or {tf}
    layers = callers_of(m, {k for k in keys if not k.endswith(">")}, depth, hide_tests)
    compiled = compiled_files(m, keys)
    unknown = sorted(k for k in keys if not per_key.get(k) and not k.endswith(">")
                     and k.split(":", 1)[0] not in compiled)  # compiled code is run, just not seen
    stale = sorted(f for f, h in m["hashes"].items() if file_hash(f) != h)
    return dict(source=source, changed=sorted(keys), changed_tests={k: len(v) for k, v in per_key.items()},
                test_files=sorted(test_files), callers=[sorted(l) for l in layers], tests=sorted(tests),
                untested=unknown, unmatched=unmatched, files_changed_since_record=stale,
                in_spark_workers={key: sorted(users) for key, users in shipped.items()}, compiled=compiled,
                seconds=round(time.time() - t0, 2))


def compute_graph_impact(memory, targets=(), diff=None, level="function", cutoff=None, hide_tests=None):
    """Impact from the code graph: tests (closest first), downstream code with confidence, public functions
    at risk, and changed or affected code no test runs. Targets may name functions no test runs, too."""
    from . import graph
    if not graph.DB.exists():
        sys.exit("No graph yet. Run: repomap graph update")
    db = graph.connect()
    started = time.time()
    unmatched = []
    if targets:
        dots = [key for (key,) in db.execute("SELECT key FROM dots WHERE kind = 'function'")]
        keys = set()
        for target in targets:
            if FILE_AND_LINE.match(target):
                keys |= resolve(memory, [target], unmatched)
                continue
            found = [key for key in dots if key.endswith(":" + target) or key.endswith("." + target)] or \
                [key for key in dots if target in key]
            keys.update(found) if found else unmatched.append(target)
        test_files, source = set(), "named targets"
    else:
        keys, test_files = changed_targets(memory, diff)
        source = f"changes since {(diff or memory.get('commit') or 'HEAD')[:10]}"
    res = graph.impact(db, keys, level=level, **({"cutoff": cutoff} if cutoff is not None else {}))
    if hiding_tests(memory, hide_tests):  # tests are still picked through test code; it is only not listed
        res["downstream"] = [dot for dot in res["downstream"] if not graph.is_test_code(dot["key"])]
        res["public"] = [key for key in res["public"] if not graph.is_test_code(key)]
        res["untested"] = [key for key in res["untested"] if not graph.is_test_code(key)]
    have = {test["test"] for test in res["tests"]}
    from .workers import worker_functions
    shipped = worker_functions(memory, keys)
    by_file = lines_index(memory)
    for key, users in sorted(shipped.items()):  # code Spark runs in its workers: the tests of the code that uses it
        for test in sorted(set().union(*tests_for(memory, users, by_file).values()) - have):
            res["tests"].append(dict(test=test, reason="uses it through Spark", depth=None, confidence=1.0))
            have.add(test)
    res["in_spark_workers"] = {key: sorted(users) for key, users in shipped.items()}
    res["compiled"] = compiled_files(memory, keys)
    res["untested"] = [key for key in res["untested"] if key.split(":", 1)[0] not in res["compiled"]]
    for test_file in sorted(test_files):  # an edited test file: run its tests
        res["tests"] += [dict(test=test, reason="test file changed", depth=None, confidence=1.0)
                         for test in sorted(memory["tests_map"]) if test.startswith(test_file) and test not in have]
    meta = dict(db.execute("SELECT key, value FROM meta"))
    stale = graph.changed_files(db, memory["package"])
    source_only = db.execute("SELECT COUNT(*) FROM dots WHERE kind = 'function' AND traced = 0").fetchone()[0]
    res.update(source=source, test_files=sorted(test_files), unmatched=unmatched,
               total_tests=len(memory["tests_map"]), graph_commit=meta.get("commit"), files_changed_since_graph=stale,
               seconds=round(time.time() - started, 2), source_only=source_only)
    return res


def show_graph_impact(memory, res):
    for target in res["unmatched"]:
        print(f"  (nothing in the graph matches {target!r})")
    print(f"Impact of {res['source']}  (graph at {(res['graph_commit'] or '?')[:10]}: {res['total_tests']} tests "
          f"traced, {res['source_only']} function(s) seen only in source; level {res['level']})\n")
    if not res["changed"] and not res["test_files"]:
        print("No changes to library or test code.")
        return
    print("Changed")
    for key in res["changed"]:
        print(f"  {key}")
    for test_file in res["test_files"]:
        print(f"  {test_file}  (test file)")
    sure = [test for test in res["tests"] if test["confidence"] == 1.0]
    print(f"\nTests to run  ({len(sure)} of {res['total_tests']} run changed code; closest first)")
    for test in res["tests"][:30]:
        tag = ("direct" if test["depth"] == 1 else f"{test['depth']} deep") if test["depth"] else (
            f"{test['confidence']:.2f}" if test["confidence"] < 1 else "runs it")
        print(f"  {tag:>8}  {test['test']}" + ("  (depends on it)" if test["confidence"] < 1 else ""))
    if len(res["tests"]) > 30:
        print(f"            … {len(res['tests']) - 30} more")
    if res["downstream"]:
        print("\nCode that may now behave differently")
        for dot in res["downstream"][:30]:
            note = "  seen only in source" if dot["source"] == "static" else ""
            print(f"  {dot['confidence']:.2f}  {dot['key']}   via {dot['via']}{note}")
    if res["public"]:
        print("\nPublic functions at risk  (what users of the package call)")
        print("  " + ", ".join(res["public"]))
    if res["untested"]:
        print("\nNo test covers")
        for key in res["untested"]:
            print(f"  {key}")
    print_compiled(res["compiled"])
    if res["files_changed_since_graph"]:
        print(f"\n{len(res['files_changed_since_graph'])} package files changed since the graph was built; "
              "run 'repomap graph update'.")
    selected = [test["test"] for test in sure] or [test["test"] for test in res["tests"]]
    if selected:
        print(f"\nRun them:\n  {lang.for_recording(memory).run_command(memory, selected)}")


def impact(a):
    m = load()
    if a.graph:
        res = compute_graph_impact(m, a.targets if not a.diff_given else (), a.diff, a.level, a.cutoff, a.hide_tests)
        print(json.dumps(res, indent=1)) if a.json else show_graph_impact(m, res)
        return
    res = compute_impact(m, a.targets if not a.diff_given else (), a.diff, depth=a.depth, hide_tests=a.hide_tests)
    keys, test_files, tests, unknown, stale = (set(res["changed"]), res["test_files"], set(res["tests"]),
                                               res["untested"], res["files_changed_since_record"])
    layers, source = [set(l) for l in res["callers"]], res["source"]
    per_key = {k: range(n) for k, n in res["changed_tests"].items()}
    if a.json:
        print(json.dumps(res, indent=1))
        return
    for t in res["unmatched"]:
        print(f"  (nothing in memory matches {t!r})")
    print(f"Impact of {source}  ({len(m['tests_map'])} tests in memory, looked up in {res['seconds']}s)\n")
    if not keys and not test_files:
        print("No changes to library or test code.")
        return
    print("Changed:")
    for k in sorted(keys):
        print(f"  {k}  ({len(per_key.get(k, ()))} tests)")
    for tf in sorted(test_files):
        print(f"  {tf}  (test file)")
    if res["in_spark_workers"]:
        print("\nRuns in Spark's worker processes, where tests aren't traced; counted with the tests of the code "
              "that uses it there:")
        for key, users in res["in_spark_workers"].items():
            print(f"  {key.split(':', 1)[1]}  <- {', '.join(user.split(':', 1)[1] for user in users) or 'module code'}")
    if layers:
        print("\nCallers (pieces that depend on it):")
        for i, l in enumerate(layers, 1):
            by_mod = defaultdict(list)
            for k in l:
                by_mod[module(k)].append(k.split(":", 1)[1])
            for mod in sorted(by_mod):
                names = sorted(by_mod[mod])
                more = f" … +{len(names) - 6}" if len(names) > 6 else ""
                print(f"  {'  ' * (i - 1)}{'direct' if i == 1 else f'level {i}'}  {mod}: {', '.join(names[:6])}{more}")
    by_tf = defaultdict(int)
    for t in tests:
        by_tf[t.split("::", 1)[0]] += 1
    print(f"\nTests that run it: {len(tests)} of {len(m['tests_map'])}")
    for tf, n in sorted(by_tf.items(), key=lambda x: -x[1])[:15]:
        print(f"  {n:4d}  {tf}")
    if len(by_tf) > 15:
        print(f"        … {len(by_tf) - 15} more files")
    if unknown:
        print("\nNo test in memory runs these, so the memory can't say what depends on them:")
        for k in unknown:
            print(f"  {k}")
    print_compiled(res["compiled"])
    if stale:
        print(f"\n{len(stale)} library files changed since recording; run `repomap refresh` to update.")
    if tests:
        print(f"\nRun them:\n  {lang.for_recording(m).run_command(m, sorted(tests))}")


# ---------- refresh ----------

WHOLE_FILE = ("<module level>", "<new file>")


def line_map(old, new):
    """{old line number: new line number} for the lines an edit left as they were."""
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    return {i + 1 + k: j + 1 + k for i, j, size in matcher.get_matching_blocks() for k in range(size)}


def owns(key, changed):
    """Whether a traced key is one of the changed functions, or code nested inside one."""
    return key in changed or any(key.startswith(k + ".<locals>.") for k in changed)


def refresh(a):
    t0 = time.time()
    m = load()
    check_source(m)
    keys, test_files = changed_targets(m, a.diff)
    files = {k.split(":", 1)[0] for k in keys}
    by_file = lines_index(m)
    # Only the tests that ran a changed function are re-traced (the same tests 'impact' picks). A change outside any
    # function (module or class level, a new file) still re-traces every test that ran the file, and so does
    # --file-level. The other tests that ran a changed file keep what they recorded, with their line numbers moved past
    # the edit.
    whole = {k.split(":", 1)[0] for k in keys if k.split(":", 1)[1] in WHOLE_FILE}
    if getattr(a, "file_level", False):
        whole = set(files)
    function_keys = {k for k in keys if k.split(":", 1)[0] not in whole}
    rerun = {t for f in whole for t in by_file.tests_in_file(f)}
    for selected in tests_for(m, function_keys, by_file).values():
        rerun |= selected
    gone = {t for t in test_files if not Path(t).exists()}
    # a changed test file is run whole: the recorded names in it may be gone
    rerun = {t for t in rerun if t.split("::", 1)[0] not in test_files}
    run_files = {t for t in test_files - gone if t.endswith(TEST_FILE_SUFFIXES)}
    targets = sorted({t.split("::", 1)[0] for t in rerun} | run_files) if a.by_file else sorted(rerun | run_files)
    if not targets and not gone:
        res = dict(retraced=0, tests=len(m["tests_map"]), changed_files=[], seconds=round(time.time() - t0, 1))
        if getattr(a, "json", False):
            print(json.dumps(res, indent=1))
        elif not getattr(a, "quiet", False):
            print("Nothing to refresh.")
        return res
    raw = {"tests": {}, "functions": {}, "edges": [], "exit": 0}
    with tempfile.TemporaryDirectory() as td:
        args = targets
        by_file = sorted({t.split("::", 1)[0] for t in targets})
        if len(" ".join(args)) > 100_000:  # very long node-id lists: fall back to whole test files
            args = by_file
        keyword = ["-k", m["keyword"]] if m.get("keyword") else []  # in whole test files, only the tests recorded
        if args:
            raw = trace(m, args + keyword, Path(td) / "map.json", progress="Refreshing")
        if raw["exit"] == 4 and args != by_file:  # a recorded test no longer exists (its parameters changed, say)
            args, raw = by_file, trace(m, by_file + keyword, Path(td) / "map2.json", progress="Refreshing")
    check_ran(raw, m)
    # re-traced tests are replaced whole; everyone else keeps their lines, moved to where they are now in each
    # changed file (a line the edit replaced is dropped: no kept test ran a changed function, so it can only be
    # one the edit rewrote without changing what runs)
    for t in list(m["tests_map"]):
        if t in raw["tests"] or any(t.startswith(tf) for tf in test_files) or \
                (args == by_file and t in rerun):
            m["tests_map"].pop(t, None)
    moved = {f: line_map(old_source(m, m["prefix"] + f), Path(m["prefix"] + f).read_text())
             for f in files - whole if Path(m["prefix"] + f).exists()}
    table = lines.SetTable(m["line_sets"])
    renumbered = {}  # a set in a moved file -> the same lines where they are now
    for number, (f, ranges) in enumerate(list(table.line_sets)):
        if f in moved:
            renumbered[number] = table.add(f, lines.to_ranges(moved[f][line] for line in lines.numbers_of(ranges)
                                                                if line in moved[f]))
    for v in m["tests_map"].values():
        if any(number in renumbered for number in v["sets"]):
            v["sets"] = sorted({renumbered.get(number, number) for number in v["sets"]})
    m["tests_map"].update(lines.compact_tests(raw["tests"], table))
    m["line_sets"] = table.line_sets
    new_calls = raw.get("calls", {})
    save_calls(itertools.chain(new_calls.items(), ((test, run) for test, run in load_calls().items()
                                                   if test in m["tests_map"] and test not in raw["tests"])))
    touched = {m["prefix"] + f for f in files}
    # calls to or from a changed function are only known from the re-traced tests, which ran every one of them
    m["edges"] = [e for e in m["edges"] if not any(x.split(":", 1)[0] in whole or owns(x, function_keys) for x in e)]
    m["edges"] = sorted({tuple(e) for e in m["edges"]} | {tuple(e) for e in raw["edges"]})
    for k, v in raw["functions"].items():
        m["functions"][k] = v
    for k, v in m["functions"].items():  # functions below an edit in a changed file moved down or up
        f = k.split(":", 1)[0]
        if k not in raw["functions"] and f in moved and v.get("first") in moved[f]:
            v["first"] = moved[f][v["first"]]
    m["hashes"].update({f: file_hash(f) for f in package_files(m)})
    m["commit"] = worktree_snapshot() or m.get("commit")
    save(m)
    res = dict(retraced=len(raw["tests"]), tests=len(m["tests_map"]), changed_files=sorted(touched),
               seconds=round(time.time() - t0, 1))
    if getattr(a, "json", False):
        print(json.dumps(res, indent=1))
    elif not getattr(a, "quiet", False):
        print(f"Re-traced {res['retraced']} tests (of {res['tests']}) that run what changed in {len(touched)} files "
              f"in {res['seconds']:.0f}s; memory updated.")
    return res


def status(a):
    m = load()
    stale = sorted(f for f, h in m["hashes"].items() if file_hash(f) != h)
    plan = recompute_plan(m)
    res = dict(tests=len(m["tests_map"]), functions=len(m["functions"]), edges=len(m["edges"]),
               language=m.get("language", lang.DEFAULT), package=m["package"], commit=m.get("commit"), recorded=m.get("recorded"), changed_files=stale,
               full_retrace_due=plan["full"], full_retrace_reasons=plan["reasons"])
    if getattr(a, "json", False):
        print(json.dumps(res, indent=1))
    elif not getattr(a, "quiet", False):
        print(f"Memory: {res['tests']} tests, {res['functions']} functions, recorded at "
              f"snapshot {(res['commit'] or '?')[:10]} (refs/repomap/memory)")
        print(f"Library files changed since: {len(stale)}" + ("".join(f"\n  {f}" for f in stale)))
        if plan["full"]:
            print("Full re-trace due: " + "; ".join(plan["reasons"]) + " (run 'repomap graph update')")
    return res


# ---------- graph ----------

GRAPH_LEVELS = ("line", "function", "class", "module", "file")


def since_full(memory):
    """(files changed since the last full trace, commits since it) - what the recompute rules look at."""
    base = memory.get("full_commit") or memory.get("commit")
    if not base:
        return [], None
    now = worktree_snapshot(keep=False) or "HEAD"
    files = [file for file in git("diff", "--name-only", "--no-renames", "--relative", base, now, check=False).splitlines()
             if file]
    count = git("rev-list", "--count", f"{base}..HEAD", check=False).strip()
    return files, int(count) if count.isdigit() else None


def recompute_plan(memory, args=None):
    from . import recompute
    files, commits = since_full(memory)
    return recompute.plan(files, memory["package"], len(package_files(memory)), commits,
                          max_share=getattr(args, "max_share", recompute.MAX_SHARE),
                          max_commits=getattr(args, "max_commits", recompute.MAX_COMMITS))


def graph_update(args):
    """Bring memory and graph up to date: a full re-trace if a recompute rule fires, else a refresh of the
    changed files' tests; then re-read changed files' source into graph.db (or build it if missing)."""
    from . import graph
    memory = load()
    check_source(memory)
    plan = recompute_plan(memory, args)
    stale = sorted(file for file, recorded_hash in memory["hashes"].items() if file_hash(file) != recorded_hash) or \
        [file for file in package_files(memory) if file not in memory["hashes"]]
    did = "nothing to re-trace"
    if plan["full"] and not args.no_full:
        opts = memory.get("trace_opts", {})
        record(argparse.Namespace(package=memory["package"], tests=test_paths(memory), keyword=memory.get("keyword"),
                                  python=memory["python"], quiet=True, keep=True,
                                  steps=opts.get("steps", 500), no_values=not opts.get("values", True),
                                  repr_len=opts.get("repr_len", 300), trust_repr=opts.get("trust_repr", []),
                                  hide_tests=memory.get("hide_tests", False), steps_for=opts.get("steps_for"),
                                  no_subprocesses=not opts.get("subprocesses", True),
                                  pytest_args=memory.get("pytest_args"),
                                  part_size=(memory.get("parts") or {}).get("size"),
                                  jobs=(memory.get("parts") or {}).get("jobs", 1)))
        did = "full re-trace (" + "; ".join(plan["reasons"]) + ")"
    elif stale:
        refreshed = refresh(argparse.Namespace(diff=None, by_file=False, quiet=True))
        did = f"re-traced {refreshed['retraced']} tests touching {len(stale)} changed files"
    memory = load()
    calls = load_calls()
    if graph.DB.exists():
        db = graph.connect()
        changed = graph.changed_files(db, memory["package"])
        graph.update_files(db, memory["package"], changed, memory, calls)
        read = f"re-read {len(changed)} changed files"
    else:
        db = graph.build(memory["package"], memory, calls)
        changed, read = None, "built from scratch"
    with db:
        graph.set_meta(db, commit=memory.get("commit") or "", built=str(time.time()))
    res = dict(retrace=did, source=read, full_due=plan["full"] and args.no_full, reasons=plan["reasons"],
               graph=graph.summary(db), db=str(graph.DB))
    if args.json:
        print(json.dumps(res, indent=1))
    else:
        print(f"Tests: {did}. Source: {read}.")
        if res["full_due"]:
            print("A full re-trace is due (" + "; ".join(plan["reasons"]) + "); run 'repomap graph update' without "
                  "--no-full or 'repomap record'.")
        stats = res["graph"]
        print(f"Graph: {stats['dots']} dots ({stats['traced']} run by tests), "
              f"{stats['effective_arrows']} arrows in use "
              f"({stats['runtime_arrows']} seen in tests, {stats['static_arrows']} read from source) -> {graph.DB}")
    return res


def graph_show(args):
    """Without KEY: what the graph holds and how stale it is. With KEY: that dot's arrows in and out."""
    from . import graph
    if not graph.DB.exists():
        sys.exit("No graph yet. Run: repomap graph update")
    db = graph.connect()
    memory = load()
    if not args.key:
        plan = recompute_plan(memory, args)
        meta = dict(db.execute("SELECT key, value FROM meta"))
        source_only = [key for (key,) in db.execute("SELECT key FROM dots WHERE kind = 'function' AND traced = 0 "
                                                     "ORDER BY key")]
        res = dict(graph.summary(db), language=meta.get("language", lang.DEFAULT), commit=meta.get("commit"),
                   built=float(meta.get("built") or 0),
                   changed_since_built=graph.changed_files(db, memory["package"]), full_due=plan["full"],
                   reasons=plan["reasons"], source_only=source_only)
        if args.json:
            print(json.dumps(res, indent=1))
            return res
        age = time.time() - res["built"]
        print(f"Graph at snapshot {(res['commit'] or '?')[:10]}, built {age / 3600:.1f}h ago: {res['dots']} dots, "
              f"{res['effective_arrows']} arrows in use, {res['call_rows']} call-order rows for {res['tests']} tests")
        print(f"Files changed since built: {len(res['changed_since_built'])}"
              + "".join(f"\n  {f}" for f in res["changed_since_built"]))
        print(f"Functions no test runs (static arrows only): {len(source_only)}"
              + "".join(f"\n  {key}" for key in source_only[:20]) + ("\n  ..." if len(source_only) > 20 else ""))
        print("Full re-trace due: " + ("; ".join(plan["reasons"]) if plan["full"] else "no"))
        return res
    arrows = graph.arrows(db, level=args.level)
    nodes = {dot for src, dst, *_ in arrows for dot in (src, dst)}
    matches = sorted(dot for dot in nodes if dot == args.key) or sorted(dot for dot in nodes if args.key in dot)
    if not matches:
        sys.exit(f"No dot matches {args.key!r} at level {args.level}.")
    res = {key: dict(callers=sorted({(src, kind, source) for src, dst, kind, source in arrows if dst == key}),
                     callees=sorted({(dst, kind, source) for src, dst, kind, source in arrows if src == key}))
           for key in matches[:10]}
    if args.json:
        print(json.dumps(res, indent=1))
        return res
    for key, neighbours in res.items():
        print(key)
        for label, rows in (("used by", neighbours["callers"]), ("uses", neighbours["callees"])):
            for other, kind, source in rows:
                print(f"  {label:8} {other}  ({kind}, {source})")
    return res


METRIC_SORTS = ("reach", "references", "dependents", "tests", "calls", "changes")


def graph_metrics(args):
    """Per-function numbers from the graph and git (see repomap.graphmetrics)."""
    from . import graph, graphmetrics
    if not graph.DB.exists():
        sys.exit("No graph yet. Run: repomap graph update")
    res = graphmetrics.metrics(graph.connect(), graphmetrics.load_memory(), since=None if args.all else args.since)
    rows = res["functions"]
    if args.key:
        rows = [row for row in rows if row["key"] == args.key] or [row for row in rows if args.key in row["key"]]
        if not rows:
            sys.exit(f"No function matches {args.key!r}.")
    rows.sort(key=lambda row: (-row[args.sort], row["key"]))
    res["functions"] = rows
    if args.json:
        print(json.dumps(res, indent=1))
        return res
    print(f"Git window: {res['since']} ({res['commits']} commits). Slow = unchanged with {res['slow_floor']}+ "
          f"dependents. Sorted by {args.sort}.")
    print(f"  {'reach':>5} {'refs':>5} {'deps':>5} {'tests':>5} {'calls':>7} {'chg':>4}  {'pace':8} function")
    for row in rows[:args.limit]:
        mark = "" if row["tested"] else "  (no test runs it)"
        print(f"  {row['reach']:>5} {row['references']:>5} {row['dependents']:>5} {row['tests']:>5} "
              f"{row['calls']:>7} {row['changes']:>4}  {row['pace']:8} {row['key']}{mark}")
    if len(rows) > args.limit:
        print(f"  ... {len(rows) - args.limit} more (--limit N, or --json for all)")
    return res


def graph_landmarks(args):
    from . import graph, graphmetrics, landmarks
    if not graph.DB.exists():
        sys.exit("No graph yet. Run: repomap graph update")
    rows = graphmetrics.metrics(graph.connect(), graphmetrics.load_memory())["functions"]
    res = landmarks.pick(rows, landmarks.load_config())
    if args.json:
        print(json.dumps(res, indent=1))
        return res
    print(f"Landmarks (by reach, entry points x{landmarks.ENTRY_BOOST}; override in {landmarks.CONFIG}):")
    for row in res:
        print(f"  {row['reach']:>5} reach  {row['why']:7} {row['key']}")
    return res


def graph_groups(args):
    from . import coupling, graph, graphmetrics
    if not graph.DB.exists():
        sys.exit("No graph yet. Run: repomap graph update")
    db = graph.connect()
    res, _ = coupling.groups(db, graphmetrics.metrics(db, graphmetrics.load_memory())["functions"])
    if args.json:
        print(json.dumps(res, indent=1))
        return res
    for group in res:
        print(f"{group['size']:>4}  around {group['name']}")
        for key in group["members"][:args.limit]:
            print(f"        {key}")
    return res


# ---------- serve ----------

def cell(fidx, key):
    """A traced or graph key -> its cell on the page: module code is the module cell, and nested code objects
    (genexprs, lambdas, inner functions) roll into the function that holds them, so calls made through a
    generator expression still connect caller and callee."""
    key = key.replace(":<module>", ":<module level>")
    while key not in fidx and ".<locals>." in key:
        key = key.rsplit(".<locals>.", 1)[0]
    return fidx.get(key)


def ui_data(m):
    """Everything the map page needs, indexed so the browser can work out impact by itself
    (same rules as `impact`: a function's tests are those that ran any line of it)."""
    from .graph import is_test_code
    tests = sorted(m["tests_map"])
    tix = {t: i for i, t in enumerate(tests)}
    by_file = lines_index(m)
    fns, fidx = [], {}
    for path in sorted(m["hashes"]):
        rel = path[len(m["prefix"]):]
        src = old_source(m, path)
        at_line = defaultdict(list)
        fidx[f"{rel}:<module level>"] = len(fns)
        fns.append([f"{rel}:<module level>", 0, 0, set()])
        for s_, e, q in functions(src, path):
            fidx[f"{rel}:{q}"] = len(fns)
            for n in range(s_, e + 1):
                at_line[n].append(len(fns))
            fns.append([f"{rel}:{q}", s_, e, set()])
        for t, numbers in by_file.runs_in_file(rel):
            fns[fidx[f"{rel}:<module level>"]][3].add(tix[t])
            for n in numbers:
                for i in at_line.get(n, ()):
                    fns[i][3].add(tix[t])
    vals = {}
    for k, f in m["functions"].items():
        if k in fidx:
            vals[fidx[k]] = {"calls": f["calls"], "args": f["args"], "returns": f["returns"], "raises": f["raises"]}
    edges = sorted({(caller_cell, callee_cell) for caller, callee in m["edges"]
                    for caller_cell, callee_cell in [(cell(fidx, caller), cell(fidx, callee))]
                    if caller_cell is not None and callee_cell is not None and caller_cell != callee_cell})
    stale = sorted(f for f, h in m["hashes"].items() if file_hash(f) != h)
    return dict(name=Path.cwd().name, package=m["package"], tests_dir=m["tests"], python=m["python"],
                commit=(m.get("commit") or "")[:10], recorded=m.get("recorded"),
                tests=[[t, m["tests_map"][t]["outcome"]] for t in tests],
                fns=[[k, s_, e, sorted(t)] for k, s_, e, t in fns], vals=vals, edges=edges, stale=stale,
                test_code=[i for i, (k, *_) in enumerate(fns) if is_test_code(k)], hide_tests=hiding_tests(m),
                compiled=compiled_files(m),
                graph=ui_graph(fidx))


def ui_graph(fidx):
    """What the code graph adds to the page, if .repomap/graph.db exists: the source-only arrows impact uses
    (for code no test runs), which functions are public, and the confidence weights, so the page can score
    a change the same way 'impact --graph' does."""
    from . import graph
    if not graph.DB.exists():
        return None
    db = graph.connect()

    static_edges = set()
    for src, dst, kind in db.execute("SELECT src, dst, kind FROM effective_arrows WHERE source = 'static' AND kind IN "
                                     "('calls', 'calls_by_name', 'inherits', 'renders')"):
        src_cell, dst_cell = cell(fidx, src), cell(fidx, dst)
        if src_cell is not None and dst_cell is not None and src_cell != dst_cell:
            static_edges.add((src_cell, dst_cell, kind))
    public = sorted(index for key, index in fidx.items() if graph.is_public(key))
    return dict(sedges=sorted(static_edges), public=public,
                step=graph.STEP, static=graph.STATIC_WEIGHT, guess=graph.GUESS_WEIGHT, cutoff=graph.CUTOFF)


def ui_readable(since="12 months ago"):
    """The readable Graph tab's layout and numbers (repomap.readable), or None without a code graph."""
    from . import graph, graphmetrics, readable
    if not graph.DB.exists():
        return None
    return readable.payload(graph.connect(), graphmetrics.load_memory(), since=since)


REPLAY_EMBED_ROWS = 20000  # an exported page carries every test's call order up to this many rows in total


def ui_replay(test=None):
    """Test replay: without test, the tests that have a recorded call order ([test, steps, truncated]), after the runs
    saved by 'repomap call'; with one, its calls in order (repomap.graph.test_calls) and whether the recording was cut
    short."""
    from . import graph, runs
    if test is not None and test.startswith(runs.PREFIXES):
        return runs.replay(test) or dict(test=test, steps=0, truncated=False, rows=[], call_seq=None, teardown_seq=None)
    if not graph.DB.exists():
        return (runs.listing() or None) if test is None else None
    db = graph.connect()
    if test is None:  # your own runs ('repomap call') first, newest first, then the recorded tests
        return runs.listing() + [[name, steps, bool(cut)] for name, steps, cut in
                                 db.execute("SELECT test, steps, truncated FROM test_runs WHERE steps > 0 ORDER BY test")]
    run = db.execute("SELECT steps, truncated, call_seq, teardown_seq FROM test_runs WHERE test = ?", (test,)).fetchone()
    return dict(test=test, steps=run[0] if run else 0, truncated=bool(run and run[1]), rows=graph.test_calls(db, test),
                call_seq=run[2] if run else None, teardown_seq=run[3] if run else None)


# tests listed per function in 'flow functions': the editor offers them in a pick list and follows the first. On SymPy
# a core function is in 11,000 tests' call orders, and listing them all made the output 67 MB, over the extension's
# buffer; called_in still counts them all.
TESTS_LISTED_PER_FUNCTION = 50


def flow_functions():
    """Every function in the code graph that some recorded test calls, for editors: where it is in the repo
    (path, first and last line), the tests whose call order includes it, fewest calls first (the first
    TESTS_LISTED_PER_FUNCTION of them), called_in, how many tests' call orders include it, and ran_by, how many
    tests ran any of its lines. ran_by is the count to show: call order keeps only each test's first calls (500 by
    default), so a function that runs late in long tests is in fewer call orders than tests that run it. Nested
    functions ('outer.<locals>.inner') are listed too; lambdas and comprehensions are not."""
    from . import graph
    if not graph.DB.exists():
        return None
    m = load()
    prefix = m["prefix"]
    db = graph.connect()
    steps = dict(db.execute("SELECT test, steps FROM test_runs WHERE steps > 0"))
    callers = {}
    for test, function in db.execute("SELECT DISTINCT test, function FROM test_calls"):
        if test in steps:
            callers.setdefault(function, set()).add(test)
    listed = []
    for key, file, start, end in db.execute("SELECT key, file, start, \"end\" FROM dots WHERE kind = 'function' "
                                            "ORDER BY file, start"):
        if key.rsplit(".", 1)[-1].startswith("<"):  # <lambda>, <genexpr>, <listcomp>: not a 'def' to put a lens on
            continue
        tests = sorted(callers.get(key, ()), key=lambda t: (steps[t], t))
        if tests:
            listed.append(dict(key=key, path=prefix + file, start=start, end=end,
                               tests=tests[:TESTS_LISTED_PER_FUNCTION], called_in=len(tests)))
    ran_by = tests_running_lines(m, listed)
    for entry in listed:
        entry["ran_by"] = max(len(ran_by[entry["key"]]), entry["called_in"])
    return listed


def tests_running_lines(m, entries):
    """{key: tests that ran any line from start to end} for the given functions, one pass over each file's lines."""
    by_file = lines_index(m)
    functions_in_file = defaultdict(list)
    for entry in entries:
        functions_in_file[entry["path"][len(m["prefix"]):]].append((entry["key"], entry["start"], entry["end"]))
    found = defaultdict(set)
    for path, functions in functions_in_file.items():
        for key, tests in by_file.tests_running_each(path, functions).items():
            found[key] |= tests
    return found


def raise_cap(test, steps):
    """'flow run TEST --steps N': re-run one test keeping its first N calls in order, and keep that cap for this test
    whenever it is traced again (refresh, a full re-trace from 'graph update')."""
    from . import graph
    m = load()
    if test not in m["tests_map"]:
        sys.exit(f"{test} is not in the recording. 'repomap flow tests' lists the recorded tests.")
    m.setdefault("trace_opts", {}).setdefault("steps_for", {})[test] = steps
    with tempfile.TemporaryDirectory() as td:
        raw = trace(m, [test], Path(td) / "map.json")
    run = raw.get("calls", {}).get(test)
    if run is None:
        sys.exit(f"Could not re-run {test}:\n" + "\n".join(raw["output"].splitlines()[-8:]))
    save(m)
    save_calls(itertools.chain([(test, run)], load_calls().items()))
    if graph.DB.exists():
        db = graph.connect()
        with db:
            graph.put_test_run(db, test, run)


def flow(a):
    """'repomap flow': the Flow view's data for editors. tests: recorded tests and their call counts; run TEST: that
    test's calls in order with the values; functions: where each recorded function is and which tests call it."""
    if a.action == "run" and not a.test:
        sys.exit("repomap flow run needs a test, e.g. tests/test_app.py::test_add_task")
    if a.steps is not None:
        if a.action != "run":
            sys.exit("--steps goes with 'repomap flow run TEST'")
        raise_cap(a.test, a.steps)
    result = {"tests": ui_replay, "functions": flow_functions}.get(a.action, lambda: ui_replay(a.test))()
    if result is None:
        sys.exit("No code graph yet. Run 'repomap record', then 'repomap graph update'.")
    if a.action == "run" and MEM.exists():  # values this long may have been cut
        result = dict(result, repr_len=json.loads(MEM.read_text()).get("trace_opts", {}).get("repr_len", 300))
    if a.json:
        print(json.dumps(result, separators=(",", ":")))
    elif a.action == "tests":
        for name, count, cut in result:
            print(f"{count:5} calls  {name}{'  (cut at the cap: flow run TEST --steps N keeps more)' if cut else ''}")
    elif a.action == "functions":
        for f in result:
            print(f"{f['path']}:{f['start']}  {f['key'].split(':', 1)[1]}  in {len(f['tests'])} tests, e.g. {f['tests'][0]}")
    else:
        for row in result["rows"]:
            phase = "setup " if result["call_seq"] is not None and row["seq"] < result["call_seq"] else ""
            if row.get("kind") == "step":  # a test action (click, type): a heading for the rows after it
                print(f"{row['seq'] + 1:4} {phase}{step_heading(row['info'])}")
                continue
            print(f"{row['seq'] + 1:4} {phase}{'  ' * row['depth']}{row['function'].split(':', 1)[1]}{step_note(row)}")
        if result["truncated"]:
            more = -(-result["steps"] // 1000) * 1000
            print(f"Cut short: the test made {result['steps']} calls and the recording kept the first "
                  f"{len(result['rows'])}. To keep them all: repomap flow run {shlex.quote(a.test)} --steps {more}")


def step_heading(info):
    """'type "SAVE10" into "Discount code"', 'click "Apply"': a test action as the test's reader would say it."""
    action = info.get("action", "step")
    text, target = info.get("text"), info.get("target")
    if text is not None and target is not None:
        return f'{action} {json.dumps(text)} into {json.dumps(target)}'
    if target is not None:
        return f"{action} {json.dumps(target)}"
    return f"{action} {json.dumps(text)}" if text is not None else action


def step_note(row):
    """What a React row adds after the function name: '  render 2: state 2: null -> {...}', '  skipped: memo, same
    props', '  effect'. Plain calls add nothing."""
    kind, info = row.get("kind"), row.get("info") or {}
    if kind == "step":
        return ""
    if kind == "render" and info.get("skipped"):
        return f"  skipped: {info['skipped']}"
    if kind == "render":
        why = "; ".join(info.get("why") or [])
        return f"  render {info.get('render', 1)}" + (f": {why}" if why else "")
    if kind == "effect":
        return "  effect"
    return ""


def unrecorded_memory():
    """What 'call' and 'trace' need to know about a project that has no recording yet: its language, and for Python
    the package and interpreter, for TypeScript/JavaScript the package and test runner."""
    if lang.detect() == lang.javascript.NAME:
        return dict(language=lang.javascript.NAME, package=lang.javascript.guess_package(), trace_opts={},
                    runner=lang.javascript.detect_runner() or lang.javascript.DEFAULT_RUNNER,
                    python=lang.javascript.guess_interpreter())
    return dict(package=guess_package(), python=guess_python(), trace_opts={})


def call(a):
    """'repomap call MODULE:EXPR': trace one function call with the values you give and save it as a run that the Flow
    view can follow (repomap.runs). Works before 'repomap record', and in a repo without tests."""
    from . import runs
    memory = json.loads(MEM.read_text()) if MEM.exists() else unrecorded_memory()
    if a.package:
        memory["package"] = a.package.rstrip("/")
    if a.test:
        if not MEM.exists():
            sys.exit("repomap call --from needs a recording. Run 'repomap record' first.")
        run = runs.call_from_test(a.test, a.function, a.nth, a.set, memory, load_calls(), trace)
    else:
        if not a.expression:
            sys.exit("repomap call needs MODULE:EXPRESSION, or --from TEST --function KEY")
        run = runs.call(a.expression, memory, trace)
    result = run["result"]
    if a.json:
        print(json.dumps(dict(name=run["name"], steps=run["steps"], truncated=run["truncated"], result=result)))
        return run
    outcome = f"raised {result['raised']}" if "raised" in result else f"returned {result['returned']['repr']}"
    print(f"{run['expr']} {outcome}")
    print(f"Recorded {run['steps']} calls{' (cut at the cap)' if run['truncated'] else ''} in {runs.RUNS}. "
          f"It is first in the Flow view's test list, as {run['name']}")
    return run


def callables_command(a):
    """'repomap callables FILE': the functions in a source file that 'repomap call' can call on their own, and the
    call to offer for each. The VS Code extension asks this for its 'run with values' lenses, so each language's
    rules live in the CLI (docs/typescript-design.md, D11). With --json it also gives every function's lines,
    [start, end, name], nested ones included. With --stdin the text comes from standard input (an
    editor's unsaved text); the file name still says the language."""
    adapter = lang.for_file(a.file)
    if not a.stdin and not Path(a.file).is_file():
        sys.exit(f"repomap callables: no file {a.file}")
    source = sys.stdin.read() if a.stdin else Path(a.file).read_text(errors="replace")
    found = adapter.callables(source, a.file)
    if a.json:
        # every function's lines too, nested ones included, so the editor can find any recorded function's code
        spans = [list(span) for span in functions(source, a.file)]
        print(json.dumps({"language": adapter.NAME, "file": a.file, "callables": found, "functions": spans}))
        return found
    for callable_ in found:
        name = f"{callable_['className']}.{callable_['name']}" if callable_.get("className") else callable_["name"]
        print(f"{callable_['start']:5}  {name}: {callable_['template']}")
    return found


def trace_command(a):
    """'repomap trace -- CMD': trace a Python command or script, or a Node program in a TypeScript/JavaScript
    project, and save it as a run for the Flow view (repomap.runs)."""
    import shlex
    from . import runs
    memory = json.loads(MEM.read_text()) if MEM.exists() else unrecorded_memory()
    if a.package:
        memory["package"] = a.package.rstrip("/")
    memory["trace_opts"] = {**memory.get("trace_opts", {}), "steps": a.steps}
    run = runs.command(a.command, memory, trace)
    result = run["result"]
    if a.json:
        print(json.dumps(dict(name=run["name"], steps=run["steps"], truncated=run["truncated"], result=result)))
        return run
    if result.get("output"):
        print(result["output"].rstrip())
    outcome = f"raised {result['raised']}" if "raised" in result else f"exited with {result['exit']}"
    print(f"\n{shlex.join(run['command'])} {outcome}. Recorded {run['steps']} calls"
          f"{f' (kept the first {a.steps}; raise --steps for more)' if run['truncated'] else ''} in {runs.RUNS}. "
          f"It is first in the Flow view's test list, as {run['name']}")
    return run


def ui_replay_all():
    """Every test's replay for an exported page, or None when that would make the page too big."""
    tests = ui_replay()
    if tests is None or sum(steps for _, steps, _ in tests) > REPLAY_EMBED_ROWS:
        return None
    return {name: ui_replay(name) for name, _, _ in tests}


D3_TAG = '<script src="/static/d3.min.js"></script>'
FLOW_JS_TAG = '<script src="/static/flow.js"></script>'
FLOW_CSS_TAG = '<link rel="stylesheet" href="/static/flow.css">'
STATIC_TYPES = {"d3.min.js": "text/javascript; charset=utf-8", "flow.js": "text/javascript; charset=utf-8",
                "flow.css": "text/css; charset=utf-8"}


def page_with(data, changes):
    """The page as one file: scripts and styles inlined, the data embedded, so it opens offline."""
    page = (HERE / "ui.html").read_text()
    page = page.replace(D3_TAG, "<script>" + (HERE / "static/d3.min.js").read_text() + "</script>")
    page = page.replace(FLOW_JS_TAG, "<script>" + (HERE / "static/flow.js").read_text() + "</script>")
    page = page.replace(FLOW_CSS_TAG, "<style>" + (HERE / "static/flow.css").read_text() + "</style>")
    blob = json.dumps({"data": data, "changes": changes}, separators=(",", ":")).replace("</", "<\\/")
    return page.replace('<script id="embedded" type="application/json"></script>',
                        f'<script id="embedded" type="application/json">{blob}</script>')


def serve(a):
    if a.export:
        m = load()
        res = compute_impact(m)
        data = ui_data(m)
        data["readable"] = ui_readable()
        data["replay"] = ui_replay_all()
        Path(a.export).write_text(page_with(data, res if res["changed"] or res["test_files"] else None))
        print(f"Wrote {a.export} ({Path(a.export).stat().st_size // 1024} KB)")
        return
    cache = {}

    def current():
        mt = MEM.stat().st_mtime  # a refresh in another terminal shows up on the next reload
        if cache.get("mt") != mt:
            m = load()
            cache.update(mt=mt, m=m, data=json.dumps(ui_data(m), separators=(",", ":")).encode())
        return cache

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == "/":
                    body, kind = (HERE / "ui.html").read_bytes(), "text/html; charset=utf-8"
                elif path == "/api/data":
                    body, kind = current()["data"], "application/json"
                elif path.startswith("/static/") and path[len("/static/"):] in STATIC_TYPES:
                    name = path[len("/static/"):]
                    body, kind = (HERE / "static" / name).read_bytes(), STATIC_TYPES[name]
                elif path == "/api/readable":
                    since = parse_qs(urlparse(self.path).query).get("since", ["12 months ago"])[0]
                    body = json.dumps(ui_readable(None if since == "all" else since)).encode()
                    kind = "application/json"
                elif path == "/api/replay":
                    test = parse_qs(urlparse(self.path).query).get("test", [None])[0]
                    body, kind = json.dumps(ui_replay(test)).encode(), "application/json"
                elif path == "/api/changes":
                    body, kind = json.dumps(compute_impact(current()["m"])).encode(), "application/json"
                else:
                    self.send_error(404)
                    return
            except Exception as e:  # keep serving; show the error in the page
                body, kind = json.dumps({"error": str(e)}).encode(), "application/json"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    load()
    for port in range(a.port, a.port + 20):
        try:
            srv = ThreadingHTTPServer((a.host, port), Handler)
            break
        except OSError:
            continue
    else:
        sys.exit(f"No free port from {a.port} to {a.port + 19}.")
    url = f"http://localhost:{port}"
    print(f"repomap map of {Path.cwd().name}: {url}   (Ctrl-C to stop)", flush=True)
    if a.open:
        import webbrowser
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("--package", default=None, help="the folder with your code, e.g. src/mypkg (default: the "
                   "package your tests import)")
    r.add_argument("--language", choices=sorted(lang.ADAPTERS), default=None,
                   help="the language the tests are in (default: javascript for a Vitest, Jest, Mocha or node:test project with package.json "
                        "and no Python project files, else python)")
    r.add_argument("--tests", nargs="+", default=None, metavar="PATH",
                   help="test folders, files or node ids to run (default: tests/ if there is one, else what pytest finds)")
    r.add_argument("-k", dest="keyword", metavar="EXPRESSION", help="only tests matching this pytest -k expression")
    r.add_argument("--python", default=None, help="interpreter with pytest (default: ./.venv if present, else this one)")
    r.add_argument("--steps", type=int, default=500,
                   help="call-order rows kept per test in .repomap/calls.json (0 = don't record call order)")
    r.add_argument("--no-values", action="store_true", help="don't store argument and return values per call")
    r.add_argument("--repr-len", type=int, default=300, help="characters kept of each stored value (default 300)")
    r.add_argument("--no-subprocesses", action="store_true", help="don't trace the Python processes the tests start "
                   "(Spark's workers, subprocesses): only the test process")
    r.add_argument("--trust-repr", action="append", default=[], metavar="PATTERN",
                   help="let classes matching 'module.Qual' (wildcards allowed, e.g. 'mypkg.*') show their own __repr__ "
                        "in stored values; others outside the standard library are stored as '<Type object at 0x...>'")
    r.add_argument("--hide-tests", action="store_true", help="leave test code inside the package (tests/ folders, "
                   "test_*.py) out of callers in impact and the page, by default")
    r.add_argument("--pytest-args", metavar="ARGS", help="extra options for pytest, as one quoted string "
                   "(for example --pytest-args='--nomemory -p no:xdist'); kept for refresh and graph update")
    r.add_argument("--no-graph", action="store_true", help="don't build .repomap/graph.db after recording "
                   "(flow, the editor and 'impact --graph' need it; 'repomap graph update' builds it later)")
    r.add_argument("--part-size", type=int, metavar="N", help="record in parts of about N tests (whole test files), "
                   "each saved as it finishes: running the same record again after a crash or restart resumes")
    r.add_argument("--jobs", type=int, default=1, metavar="J", help="with --part-size: parts run side by side")
    r.add_argument("--parts-dir", metavar="DIR", help="with --part-size: where finished parts are saved until the "
                   "end (default .repomap/parts); a folder that outlives the machine lets another one resume")
    r.add_argument("--json", action="store_true")
    i = sub.add_parser("impact")
    i.add_argument("targets", nargs="*")
    i.add_argument("--diff", nargs="?", const=None, default=False)
    i.add_argument("--depth", type=int, default=2)
    i.add_argument("--graph", action="store_true", help="use the code graph (.repomap/graph.db): ranked tests, "
                   "downstream code with confidence, public functions at risk, untested code")
    i.add_argument("--level", choices=("line", "function", "class", "module", "file"), default="function",
                   help="with --graph: roll the result up to this level")
    i.add_argument("--cutoff", type=float, default=None, help="with --graph: lowest confidence to report (0.3)")
    i.add_argument("--hide-tests", action=argparse.BooleanOptionalAction, default=None,
                   help="leave test code inside the package out of callers and downstream code (default: as recorded)")
    i.add_argument("--json", action="store_true")
    f = sub.add_parser("refresh")
    f.add_argument("--diff", nargs="?", const=None, default=None)
    f.add_argument("--by-file", action="store_true", help="re-run whole test files instead of single tests")
    f.add_argument("--file-level", action="store_true",
                   help="re-trace every test that ran a changed file, not only those that ran a changed function")
    f.add_argument("--json", action="store_true")
    sub.add_parser("status").add_argument("--json", action="store_true")
    q = sub.add_parser("query", help="value summaries, callers, tests for a line, or value gaps")
    q.add_argument("kind", choices=["fn", "callers", "tests", "gaps"])
    q.add_argument("arg", nargs="?", default="")
    q.add_argument("--public", action="store_true", help="gaps: drop private and nested functions")
    q.add_argument("--limit", type=int, default=None, help="gaps: keep the N most-called functions")
    q.add_argument("--basic", action="store_true", help="gaps: only the empty/zero/negative probes")
    q.add_argument("--json", action="store_true")
    g = sub.add_parser("graph", help="build, update or inspect the code graph in .repomap/graph.db")
    g.add_argument("action", choices=["update", "show", "metrics", "landmarks", "groups"])
    g.add_argument("key", nargs="?", default="", help="show: a dot (function, class or file) or part of its name")
    g.add_argument("--level", choices=GRAPH_LEVELS, default="function")
    g.add_argument("--no-full", action="store_true", help="update: never run a full re-trace, only report it")
    g.add_argument("--max-share", type=float, default=0.2, help="full re-trace past this share of changed files")
    g.add_argument("--max-commits", type=int, default=50, help="full re-trace past this many commits")
    g.add_argument("--since", default="12 months ago", help="metrics: git window, anything 'git log --since' takes")
    g.add_argument("--all", action="store_true", help="metrics: read all git history")
    g.add_argument("--sort", choices=METRIC_SORTS, default="reach", help="metrics: order of the table")
    g.add_argument("--limit", type=int, default=30, help="metrics: rows shown in the table")
    g.add_argument("--json", action="store_true")
    fl = sub.add_parser("flow", help="the Flow view's data for editors: recorded tests, one test's calls, functions")
    fl.add_argument("action", choices=["tests", "run", "functions"])
    fl.add_argument("test", nargs="?", default=None, help="run: the test to show")
    fl.add_argument("--steps", type=int, default=None, metavar="N", help="run: re-run the test keeping its first N "
                    "calls (the recording keeps 500 per test), and keep N for this test from now on")
    fl.add_argument("--json", action="store_true")
    c = sub.add_parser("call", help="trace one function call with values you give, to follow in the Flow view")
    c.add_argument("expression", nargs="?", help="MODULE:EXPRESSION, e.g. \"taskboard.forms:parse_due('next week', "
                   "date(2026, 11, 25))\"; in a TypeScript/JavaScript project FILE:EXPRESSION, e.g. "
                   "\"src/shop/money.ts:roundCents(1.005)\"")
    c.add_argument("--package", default=None, help="the package to trace (default: the recorded one, or a guess)")
    c.add_argument("--json", action="store_true")
    c.add_argument("--from", dest="test", metavar="TEST", help="re-run this recorded test up to a call of --function, "
                   "and use your values there instead of the test's")
    c.add_argument("--function", metavar="KEY", help="with --from: the function, e.g. taskboard/forms.py:parse_due "
                   "or shopkit/cart.ts:Cart.add")
    c.add_argument("--nth", type=int, default=1, help="with --from: which of its calls in that test (default 1)")
    c.add_argument("--set", action="append", default=[], metavar="NAME=EXPR", help="with --from: a value to use "
                   "instead of the test's; may be repeated. The others stay the test's own objects")
    t = sub.add_parser("trace", help="trace a Python command or script, or a Node program, to follow in the Flow view")
    t.add_argument("command", nargs=argparse.REMAINDER, help="after '--': python script.py ARGS, python -m MODULE "
                   "ARGS, or an installed Python command; in a TypeScript/JavaScript project node script.js ARGS or "
                   "npx tsx script.ts ARGS")
    t.add_argument("--steps", type=int, default=2000, help="calls kept, in order (default 2000)")
    t.add_argument("--package", default=None, help="the package to trace (default: the recorded one, or a guess)")
    t.add_argument("--json", action="store_true")
    k = sub.add_parser("callables", help="list the functions in a file that 'repomap call' can call, and the call "
                       "to offer for each")
    k.add_argument("file", help="a source file (.py, .ts, .js...)")
    k.add_argument("--stdin", action="store_true", help="read the file's text from standard input")
    k.add_argument("--json", action="store_true")
    v = sub.add_parser("serve")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--open", action="store_true", help="open the link in your browser")
    v.add_argument("--export", metavar="FILE", help="write a self-contained HTML file instead of serving")
    a = ap.parse_args()
    if a.cmd == "record":
        a.python = a.python or guess_python()
        record(a)
    elif a.cmd == "impact":
        a.diff_given = a.diff is not False
        a.diff = a.diff or None
        impact(a)
    elif a.cmd == "refresh":
        refresh(a)
    elif a.cmd == "serve":
        serve(a)
    elif a.cmd == "flow":
        flow(a)
    elif a.cmd == "call":
        call(a)
    elif a.cmd == "callables":
        callables_command(a)
    elif a.cmd == "trace":
        a.command = a.command[1:] if a.command[:1] == ["--"] else a.command
        trace_command(a)
    elif a.cmd == "graph":
        {"update": graph_update, "show": graph_show, "metrics": graph_metrics, "landmarks": graph_landmarks,
         "groups": graph_groups}[a.action](a)
    elif a.cmd == "query":
        from . import query
        query.show(query.run(load(), a.kind, a.arg, public=a.public, limit=a.limit, basic=a.basic), a.kind, a.json)
    else:
        status(a)


if __name__ == "__main__":
    main()
