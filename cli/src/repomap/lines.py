"""How the memory keeps the lines each test ran, compactly.

The tracer reports every test's lines as a list of 'file.py:LINE' strings. On SQLAlchemy a test runs about 6,000
package lines, so 29,000 tests would be 175 million strings: a 6 GB memory.json that no command could load. But tests
run the same lines in a file over and over (every test of a class runs the same setup), and the lines that run come
in runs (12, 13, 14, ...). So the memory keeps:

  "line_sets": [["pkg/file.py", "12-14,20,31-40"], ...]   each distinct set of lines run in one file, once
  "tests_map": {test: {"outcome": "pass", "sets": [0, 7, ...]}}   the sets a test ran, by their place in line_sets

On SQLAlchemy's test/orm/test_query.py this takes the lines from 136 MB to 3 MB. Commands look things up a file at a
time and a set at a time (does a set touch lines 40 to 60?), so they never spell out every line of every test.
A memory saved in the old shape (a "lines" list per test) is converted when it is loaded.
"""
import bisect
from collections import defaultdict


def to_ranges(numbers):
    """'12-14,20' for the line numbers 12, 13, 14 and 20 (in any order, repeats allowed)."""
    numbers = sorted(set(numbers))
    if not numbers:
        return ""
    pieces, start, previous = [], numbers[0], numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        pieces.append(f"{start}-{previous}" if previous > start else str(start))
        start = previous = number
    pieces.append(f"{start}-{previous}" if previous > start else str(start))
    return ",".join(pieces)


def spans_of(ranges):
    """[(first, last), ...] for '12-14,20': [(12, 14), (20, 20)]."""
    spans = []
    for piece in ranges.split(",") if ranges else ():
        first, _, last = piece.partition("-")
        spans.append((int(first), int(last or first)))
    return spans


def numbers_of(ranges):
    """Every line number in '12-14,20': [12, 13, 14, 20]."""
    return [number for first, last in spans_of(ranges) for number in range(first, last + 1)]


def by_file(references):
    """{'pkg/file.py': [line, ...]} for 'pkg/file.py:LINE' strings."""
    grouped = defaultdict(list)
    for reference in references:
        path, _, line = reference.rpartition(":")
        grouped[path].append(int(line))
    return grouped


class SetTable:
    """The memory's line_sets with a lookup from (file, ranges) to its number, so a set seen again is stored once."""

    def __init__(self, line_sets=()):
        self.line_sets = [list(entry) for entry in line_sets]
        self.number = {tuple(entry): position for position, entry in enumerate(self.line_sets)}

    def add(self, path, ranges):
        key = (path, ranges)
        if key not in self.number:
            self.number[key] = len(self.line_sets)
            self.line_sets.append([path, ranges])
        return self.number[key]

    def add_lines(self, references):
        """The set numbers for a test's 'file:LINE' strings, adding new sets as needed."""
        return sorted(self.add(path, to_ranges(numbers)) for path, numbers in by_file(references).items())


def compact_tests(raw_tests, table):
    """The tracer's {test: {"outcome", "lines": [...]}} as {test: {"outcome", "sets": [...]}}, sets added to table."""
    return {test: {"outcome": info.get("outcome", "pass"), "sets": table.add_lines(info.get("lines", ()))}
            for test, info in raw_tests.items()}


def make_compact(memory):
    """Convert a memory saved with a "lines" list per test, in place. Returns the memory."""
    tests = memory.get("tests_map") or {}
    if "line_sets" in memory and not any("lines" in info for info in tests.values()):
        return memory
    table = SetTable(memory.get("line_sets", ()))
    for info in tests.values():
        if "lines" in info:
            info["sets"] = table.add_lines(info.pop("lines"))
        info.setdefault("sets", [])
    memory["line_sets"] = table.line_sets
    return memory


def drop_unused_sets(memory):
    """Renumber line_sets to only the sets some test still uses (refresh replaces tests and leaves old sets)."""
    used = sorted({number for info in memory["tests_map"].values() for number in info["sets"]})
    if len(used) == len(memory["line_sets"]):
        return
    new_number = {old: new for new, old in enumerate(used)}
    memory["line_sets"] = [memory["line_sets"][old] for old in used]
    for info in memory["tests_map"].values():
        info["sets"] = sorted(new_number[number] for number in info["sets"])


def lines_of(memory, test):
    """The test's lines as 'file.py:LINE' strings, sorted like the tracer's output."""
    references = []
    for number in memory["tests_map"][test]["sets"]:
        path, ranges = memory["line_sets"][number]
        references += [f"{path}:{line}" for line in numbers_of(ranges)]
    return sorted(references)


class LineIndex:
    """Which tests ran which lines, a file at a time: built from the sets, without spelling out every line."""

    def __init__(self, memory):
        self.memory = memory
        self.sets_in_file = defaultdict(list)  # 'pkg/file.py' -> numbers of its sets
        for number, (path, _) in enumerate(memory["line_sets"]):
            self.sets_in_file[path].append(number)
        self.tests_of_set = defaultdict(list)  # set number -> tests that ran it
        for test, info in memory["tests_map"].items():
            for number in info["sets"]:
                self.tests_of_set[number].append(test)
        self.spans = {}

    def spans_of_set(self, number):
        if number not in self.spans:
            self.spans[number] = spans_of(self.memory["line_sets"][number][1])
        return self.spans[number]

    def tests_in_file(self, path):
        """Every test that ran any line of the file."""
        return {test for number in self.sets_in_file.get(path, ()) for test in self.tests_of_set[number]}

    def tests_running(self, path, line_spans):
        """Every test that ran a line of the file inside any of line_spans ([(start, end), ...], inclusive)."""
        found = set()
        for number in self.sets_in_file.get(path, ()):
            if any(start <= last and first <= end for first, last in self.spans_of_set(number)
                   for start, end in line_spans):
                found.update(self.tests_of_set[number])
        return found

    def tests_running_each(self, path, functions):
        """{name: tests that ran a line from start to end} for many (name, start, end) of one file, in one pass over
        the file's sets. Asking tests_running once per function goes over every set again for each function: on
        SymPy (25,000 functions, 11 million set-function checks) that took three minutes."""
        found = {name: set() for name, _, _ in functions}
        by_start = sorted(functions, key=lambda function: function[1])
        starts = [start for _, start, _ in by_start]
        # furthest end among the functions up to each one, to stop looking back once none of them reaches a span
        furthest_end, furthest = [], 0
        for _, _, end in by_start:
            furthest = max(furthest, end)
            furthest_end.append(furthest)

        for number in self.sets_in_file.get(path, ()):
            hit = set()
            for first, last in self.spans_of_set(number):
                # functions that start at or before the span's last line and end at or after its first line
                index = bisect.bisect_right(starts, last) - 1
                while index >= 0 and furthest_end[index] >= first:
                    if by_start[index][2] >= first:
                        hit.add(index)
                    index -= 1
            tests = self.tests_of_set[number]
            for index in hit:
                found[by_start[index][0]].update(tests)
        return found

    def runs_in_file(self, path):
        """[(test, [line numbers]), ...]: what each set of the file ran and who ran it, one entry per set and test
        sharing the line list, for callers that need the lines themselves."""
        for number in self.sets_in_file.get(path, ()):
            numbers = numbers_of(self.memory["line_sets"][number][1])
            for test in self.tests_of_set[number]:
                yield test, numbers

    def get(self, path, default=()):
        """[(test, line), ...] for the file, as the old index gave it. Spells out every line: prefer the methods above
        on big recordings."""
        pairs = [(test, line) for test, numbers in self.runs_in_file(path) for line in numbers]
        return pairs or default

