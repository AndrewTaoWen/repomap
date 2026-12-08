"""Stored values never run a __repr__ the tracer can't vouch for: one written outside the standard library can change
state (PySpark's RDD.__repr__ builds the RDD's Java side early), so recording would change what the tests do."""
import importlib, json, sys
from collections import OrderedDict, namedtuple
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import pytest

from conftest import CLI, git, repomap

sys.path.insert(0, str(CLI / "src" / "repomap" / "_plugin"))
import repomap_trace  # noqa: E402


class Noisy:
    """A class whose __repr__ changes the object, like a lazy handle that gets built when shown."""
    shown = 0

    def __repr__(self):
        Noisy.shown += 1
        return "Noisy()"


class Plain:
    """No __repr__ of its own: the default '<Plain object at 0x...>' is always safe."""


Point = namedtuple("Point", "x y")


@dataclass
class Holder:
    name: str
    inside: object = None
    hidden: object = field(default=None, repr=False)


@pytest.fixture(autouse=True)
def fresh_counter(monkeypatch):
    Noisy.shown = 0
    monkeypatch.setattr(repomap_trace, "TRUSTED", [])


def stored(value):
    return repomap_trace.short(value)["repr"]


def test_builtins_and_standard_library_values_are_shown_in_full():
    assert stored([1, "a", None]) == "[1, 'a', None]"
    assert stored(date(2026, 12, 8)) == "datetime.date(2026, 12, 8)"
    assert stored(Decimal("1.50")) == "Decimal('1.50')"
    assert stored(Point(1, 2)) == "Point(x=1, y=2)"


def test_an_object_with_its_own_repr_is_stored_without_calling_it():
    text = stored(Noisy())
    assert text.startswith("<test_safe_values.Noisy object at 0x")
    assert Noisy.shown == 0


def test_an_object_with_the_default_repr_keeps_it():
    assert stored(Plain()).startswith("<test_safe_values.Plain object at 0x")


def test_a_list_or_dict_holding_such_an_object_shows_the_rest():
    assert stored([1, Noisy()]).startswith("[1, <test_safe_values.Noisy object at 0x")
    assert stored({"k": Noisy()}).startswith("{'k': <test_safe_values.Noisy object at 0x")
    assert Noisy.shown == 0


def test_a_standard_library_container_holding_such_an_object_is_stored_opaque():
    """OrderedDict's own repr would call the item's repr, so the whole value is hidden instead."""
    assert stored(OrderedDict(k=Noisy())).startswith("<collections.OrderedDict object at 0x")
    assert Noisy.shown == 0


def test_a_dataclass_is_shown_unless_a_field_it_shows_is_unsafe():
    assert stored(Holder("a", 3)) == "Holder(name='a', inside=3)"
    assert stored(Holder("a", hidden=Noisy())) == "Holder(name='a', inside=None)"
    assert stored(Holder("a", Noisy())).startswith("<test_safe_values.Holder object at 0x")
    assert Noisy.shown == 0


def test_a_trusted_class_shows_its_own_repr(monkeypatch):
    monkeypatch.setattr(repomap_trace, "TRUSTED", ["test_safe_values.*"])
    assert stored(Noisy()) == "Noisy()"


def test_record_stores_trusted_patterns_and_hides_untrusted_reprs(tmp_path):
    repo = tmp_path / "repo"
    (repo / "lazypkg").mkdir(parents=True)
    (repo / "lazypkg" / "__init__.py").write_text(
        "class Handle:\n"
        "    def __init__(self):\n"
        "        self.built = False\n\n"
        "    def __repr__(self):\n"
        "        self.built = True  # showing it builds it, like RDD.__repr__ building _jrdd\n"
        "        return 'Handle()'\n\n\n"
        "def configure(handle):\n"
        "    return handle.built\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_handle.py").write_text(
        "from lazypkg import Handle, configure\n\n\n"
        "def test_configure_sees_an_unbuilt_handle():\n"
        "    assert configure(Handle()) is False\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    repomap(repo, "record", "--package", "lazypkg", "--python", sys.executable)
    memory = json.loads((repo / ".repomap" / "memory.json").read_text())
    assert memory["tests_map"]["tests/test_handle.py::test_configure_sees_an_unbuilt_handle"]["outcome"] == "pass"
    calls = json.loads((repo / ".repomap" / "calls.json").read_text())
    rows = calls["tests/test_handle.py::test_configure_sees_an_unbuilt_handle"]["rows"]
    configure = next(row for row in rows if row[3].endswith(":configure"))
    assert configure[4]["handle"]["repr"].startswith("<lazypkg.Handle object at 0x")

    repomap(repo, "record", "--package", "lazypkg", "--python", sys.executable, "--trust-repr", "lazypkg.*")
    memory = json.loads((repo / ".repomap" / "memory.json").read_text())
    assert memory["trace_opts"]["trust_repr"] == ["lazypkg.*"]
    assert memory["tests_map"]["tests/test_handle.py::test_configure_sees_an_unbuilt_handle"]["outcome"] == "fail"
