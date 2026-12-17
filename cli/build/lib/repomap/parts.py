"""Record a big suite in parts: 'repomap record --part-size N'.

A whole-suite recording is one long pytest run. On a suite like SQLAlchemy's (29,000 tests, over an hour traced) a
crash, a restart of the machine or a closed laptop loses everything recorded so far, and the one process holds every
test's lines until the end. In parts, the tests are split by test file into parts of about N tests. Each part runs in
its own pytest process, and its result is saved (gzip-compressed) in the parts folder as soon as it ends. Running the
same 'record' again skips the parts already saved, so a recording that stopped picks up where it was. When every part
is saved they are merged into the memory, exactly as one run would have written it, and the parts folder is removed.

A part is whole test files, so class-, module- and session-scoped fixtures still run inside the part that uses them.
A file with more than N tests is a part by itself. '--jobs J' runs J parts side by side.
"""
import gzip, json, os, shutil, subprocess, sys, time
from pathlib import Path

from . import callstore, lines

PLAN = "plan.json"  # what the parts folder was made for, and the parts; a different recording starts over
RUNNING = Path(".repomap/parts-running")  # where parts being traced write, before they are packed into the folder


def part_name(number):
    return f"part-{number:04d}"


def collect(cli, memory, selection):
    """The node ids pytest would run for this selection, in its order, without running anything."""
    cmd, env = cli.traced_pytest(memory, [*selection, "--collect-only"], os.devnull)
    tracer = cmd.index("repomap_trace")
    del cmd[tracer - 1:tracer + 1]  # collecting needs no tracer: drop '-p repomap_trace'
    found = subprocess.run(cmd, env=env, capture_output=True, text=True)
    node_ids = [line.strip() for line in found.stdout.splitlines() if "::" in line and not line.startswith(" ")]
    if found.returncode not in (0, 5) or (found.returncode == 0 and not node_ids):
        sys.exit("Could not list the tests to split them into parts:\n" + (found.stdout + found.stderr)[-2000:])
    return node_ids


def split(node_ids, part_size, by_node_id=False):
    """Group the tests into parts of whole test files, about part_size tests each, in the order pytest runs them.
    Returns [{"args": what to pass pytest, "tests": how many}]. by_node_id: pass each part's node ids rather than
    its files (when the recording picked single tests, a whole file would run more)."""
    files = {}
    for node_id in node_ids:
        files.setdefault(node_id.split("::", 1)[0], []).append(node_id)
    parts, current, count = [], [], 0
    for test_file, tests in files.items():
        if current and count + len(tests) > part_size:
            parts.append((current, count))
            current, count = [], 0
        current.append(test_file)
        count += len(tests)
    if current:
        parts.append((current, count))
    return [{"args": [node for test_file in part_files for node in files[test_file]] if by_node_id else part_files,
             "tests": count} for part_files, count in parts]


def plan_parts(cli, memory, selection, part_size, folder):
    """The parts to record: the saved plan if the folder was started by this same recording (same code, tests and
    options), else a new plan, with any old parts removed."""
    fingerprint = {"tree": tree_of(cli, memory.get("commit")), "package": memory["package"], "selection": selection,
                   "pytest_args": memory.get("pytest_args", []), "trace_opts": memory.get("trace_opts", {}),
                   "part_size": part_size}
    plan_file = folder / PLAN
    if plan_file.exists():
        try:
            saved = json.loads(plan_file.read_text())
        except ValueError:
            saved = {}
        if saved.get("fingerprint") == fingerprint and fingerprint["tree"]:
            return saved["parts"]
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    by_node_id = any("::" in path for path in selection if not path.startswith("-"))
    keyword = selection[selection.index("-k"):selection.index("-k") + 2] if "-k" in selection else []
    parts = split(collect(cli, memory, selection), part_size, by_node_id)
    for part in parts:
        part["args"] = part["args"] + ([] if by_node_id else keyword)
    write_atomically(plan_file, json.dumps({"fingerprint": fingerprint, "parts": parts}).encode())
    return parts


def tree_of(cli, commit):
    """The git tree a snapshot commit holds: the same files give the same tree, whenever the snapshot was taken."""
    return cli.git("rev-parse", f"{commit}^{{tree}}", check=False).strip() if commit else ""


def write_atomically(path, data):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def saved_part(folder, number):
    return folder / f"{part_name(number)}.json.gz"


def run_parts(cli, memory, parts, folder, jobs=1, label="Recording"):
    """Trace every part that isn't saved yet, up to jobs at a time, saving each one as it ends. Prints one progress
    line for the whole recording. Stops, keeping what is saved, if a part's tests could not run."""
    total = sum(part["tests"] for part in parts)
    waiting = [number for number in range(len(parts)) if not saved_part(folder, number).exists()]
    shutil.rmtree(RUNNING, ignore_errors=True)
    done_before = sum(parts[number]["tests"] for number in range(len(parts)) if number not in waiting)
    if done_before:
        sys.stderr.write(f"Resuming: {len(parts) - len(waiting)} of {len(parts)} parts ({done_before:,} tests) "
                         "were already recorded.\n")
    running = {}  # part number -> (process, its folder, log file)
    started = shown_at = time.monotonic()
    finished_tests = done_before
    on_terminal = sys.stderr.isatty()
    shown = ""
    while waiting or running:
        while waiting and len(running) < max(1, jobs):
            number = waiting.pop(0)
            # the tracer writes next to the memory, not in the parts folder: that may be a network folder, which can
            # cut a file short (one that caps files at 500 MB truncated a 524 MB part); only the packed part goes there
            work = RUNNING / part_name(number)
            if work.exists():
                shutil.rmtree(work)  # left half done by a run that stopped
            work.mkdir(parents=True)
            cmd, env = cli.traced_pytest(memory, parts[number]["args"], work / "map.json")
            log = open(work / "output.log", "w")
            process = subprocess.Popen(cmd, env={**env, "REPOMAP_PROGRESS": str(work / "progress")},
                                       stdout=log, stderr=subprocess.STDOUT, text=True)
            running[number] = (process, work, log)
        time.sleep(0.5)
        for number, (process, work, log) in list(running.items()):
            if process.poll() is None:
                continue
            log.close()
            del running[number]
            if process.returncode not in (0, 1, 5) or not complete(work / "map.json"):
                for other, _, other_log in running.values():
                    other.kill()
                    other_log.close()
                output = (work / "output.log").read_text(errors="replace")
                sys.exit(f"Part {number + 1} of {len(parts)} could not run (pytest exit {process.returncode}); "
                         f"the {len(parts) - len(waiting) - len(running) - 1} parts saved so far are kept in "
                         f"{folder}, and running the same record again resumes.\n{output[-2000:]}")
            with open(work / "map.json", "rb") as raw, gzip.open(saved_part(folder, number).with_suffix(".tmp"),
                                                                 "wb", compresslevel=3) as packed:
                shutil.copyfileobj(raw, packed, 1 << 20)
            os.replace(saved_part(folder, number).with_suffix(".tmp"), saved_part(folder, number))
            shutil.rmtree(work)
            finished_tests += parts[number]["tests"]
        in_flight = sum(read_progress(work) for _, work, _ in running.values())
        line = cli.progress_line(label, finished_tests + in_flight - done_before, total - done_before,
                                 time.monotonic() - started)
        line += f" ({len(parts) - len(waiting) - len(running)} of {len(parts)} parts saved)"
        if on_terminal:
            sys.stderr.write("\r" + line.ljust(len(shown)))
            shown = line
        elif time.monotonic() - shown_at >= cli.PROGRESS_EVERY_SECONDS or not (waiting or running):
            sys.stderr.write(line + "\n")
            shown_at = time.monotonic()
        sys.stderr.flush()
    if on_terminal and shown:
        sys.stderr.write("\n")
    shutil.rmtree(RUNNING, ignore_errors=True)


def complete(path):
    """Whether the tracer finished writing its output: the file exists and ends the JSON object it began."""
    try:
        with open(path, "rb") as written:
            written.seek(max(0, path.stat().st_size - 2))
            return written.read() == b"}}"
    except OSError:
        return False


def read_progress(work):
    try:
        return int((work / "progress").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 0


def merge_function(into, more):
    """Add one part's value summary of a function to another's: counts add up."""
    into["calls"] = into.get("calls", 0) + more.get("calls", 0)
    for name, summary in (more.get("args") or {}).items():
        add_summary(into.setdefault("args", {}).setdefault(name, {"types": {}, "flags": {}}), summary)
    add_summary(into.setdefault("returns", {"types": {}, "flags": {}}), more.get("returns") or {})
    raises = into.setdefault("raises", {})
    for exception, count in (more.get("raises") or {}).items():
        raises[exception] = raises.get(exception, 0) + count


def add_summary(into, more):
    for part in ("types", "flags"):
        counts = into.setdefault(part, {})
        for name, count in (more.get(part) or {}).items():
            counts[name] = counts.get(name, 0) + count


def merge(folder, count):
    """Every saved part merged into one result, shaped like a single traced run's output."""
    tests, functions, edges = {}, {}, set()
    # written as it goes, never all in memory (see callstore.py), and next to the memory rather than in the parts
    # folder: that may be a network folder, which can refuse files of several GB
    merged_calls = Path(".repomap/calls.merging.json")
    calls = callstore.Writer(merged_calls)
    table = lines.SetTable()
    for number in range(count):
        with gzip.open(saved_part(folder, number), "rb") as packed:
            part = json.load(packed)
        tests.update(lines.compact_tests(part.pop("tests"), table))  # kept compact as it goes: see lines.py
        for key, info in part["functions"].items():
            if key in functions:
                merge_function(functions[key], info)
            else:
                functions[key] = info
        edges |= {tuple(edge) for edge in part["edges"]}
        for test, run in (part.get("calls") or {}).items():
            calls.add(test, run)
    calls.close()
    return {"tests": tests, "line_sets": table.line_sets, "functions": functions,
            "edges": sorted(list(edge) for edge in edges), "calls": callstore.StoredCalls(merged_calls),
            "exit": 0, "output": ""}


def record_in_parts(cli, memory, selection, part_size, jobs=1, folder=None):
    """Trace the selection part by part (resuming saved parts) and return the merged result."""
    folder = Path(folder or ".repomap/parts")
    parts = plan_parts(cli, memory, selection, part_size, folder)
    run_parts(cli, memory, parts, folder, jobs)
    raw = merge(folder, len(parts))
    raw["parts"] = len(parts)
    return raw, folder

