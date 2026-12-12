"""calls.json, read and written one test at a time.

calls.json holds every test's calls in order with their values: about 150 KB a test on SQLAlchemy, so 4.5 GB for its
29,000 tests. Loading that whole to change one test (refresh, 'flow run --steps') or to fill graph.db would need tens
of GB of memory. So the file is written with one test per line:

  {
  "tests/test_a.py::test_one": {"steps": 3, ...},
  "tests/test_a.py::test_two": {"steps": 9, ...}
  }

It is still one JSON object, so anything that reads it whole still can. But it can also be read a line at a time:
'StoredCalls' finds a test's line without parsing the others, and 'save' writes from any stream of (test, run) pairs.
A calls.json written whole on one line (before this) is read whole, as before.
"""
import json, os
from pathlib import Path

DECODER = json.JSONDecoder()


def parse_line(line):
    """(test, run) from one 'NAME: RUN,' line."""
    text = line.decode("utf-8").rstrip().rstrip(",")
    test, end = DECODER.raw_decode(text)
    while text[end] in " :":
        end += 1
    run, _ = DECODER.raw_decode(text, end)
    return test, run


def test_of_line(line):
    """Only the test's name from a 'NAME: RUN,' line: the run is not parsed."""
    return DECODER.raw_decode(line.decode("utf-8"))[0]


class StoredCalls:
    """A calls.json file, read lazily: 'get' and 'in' look one test up, 'items' streams every test."""

    def __init__(self, path):
        self.path = Path(path)
        self.whole = None  # the parsed file, for one written on a single line
        self.offsets = None  # test -> where its line starts
        if not self.path.exists():
            self.whole = {}
            return
        with open(self.path, "rb") as stored:
            if stored.readline() != b"{\n":
                stored.seek(0)
                self.whole = json.loads(stored.read() or b"{}")

    def index(self):
        if self.offsets is None:
            self.offsets = {}
            with open(self.path, "rb") as stored:
                offset = len(stored.readline())
                for line in stored:
                    if line.startswith(b'"'):
                        self.offsets[test_of_line(line)] = offset
                    offset += len(line)
        return self.offsets

    def get(self, test, default=None):
        if self.whole is not None:
            return self.whole.get(test, default)
        offset = self.index().get(test)
        if offset is None:
            return default
        with open(self.path, "rb") as stored:
            stored.seek(offset)
            return parse_line(stored.readline())[1]

    def __contains__(self, test):
        return test in (self.whole if self.whole is not None else self.index())

    def __len__(self):
        return len(self.whole if self.whole is not None else self.index())

    def __iter__(self):
        return iter(self.keys())

    def keys(self):
        return list(self.whole if self.whole is not None else self.index())

    def items(self):
        """Every (test, run), read one line at a time."""
        if self.whole is not None:
            yield from self.whole.items()
            return
        with open(self.path, "rb") as stored:
            stored.readline()
            for line in stored:
                if line.startswith(b'"'):
                    yield parse_line(line)


class Writer:
    """Writes a calls.json one test at a time, to a temporary file that replaces path when closed."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.temporary = self.path.with_name(self.path.name + ".tmp")
        self.file = open(self.temporary, "w", encoding="utf-8")
        self.file.write("{\n")
        self.count = 0

    def add(self, test, run):
        self.file.write((",\n" if self.count else "") + json.dumps(test) + ": " +
                        json.dumps(run, separators=(",", ":")))
        self.count += 1

    def close(self):
        self.file.write("\n}\n")
        self.file.close()
        os.replace(self.temporary, self.path)


def save(path, pairs):
    """Write (test, run) pairs, or a dict of them, to path one line each; a test listed twice keeps its first run, so
    list replacements first. pairs may stream from the file being replaced: it is read to the end before the new file
    takes its place."""
    pairs = pairs.items() if hasattr(pairs, "items") else pairs
    writer = Writer(path)
    seen = set()
    for test, run in pairs:
        if test in seen:
            continue
        seen.add(test)
        writer.add(test, run)
    writer.close()
