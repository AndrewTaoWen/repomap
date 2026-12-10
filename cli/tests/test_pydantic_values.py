"""Since the tracer stopped calling __repr__ methods written outside the standard library (they can change what a
test sees), every pydantic model showed as '<Item object at 0x...>'. On FastAPI that is most of what flows through
a request. A model only holds its fields, so the tracer now reads them straight from the instance and shows
'Item(name='Foo', price=3.5)', still without calling any of the model's own code."""
import sys

import pytest

from conftest import CLI

pydantic = pytest.importorskip("pydantic")
sys.path.insert(0, str(CLI / "src" / "repomap" / "_plugin"))
import repomap_trace  # noqa: E402


class Tag(pydantic.BaseModel):
    label: str


class Item(pydantic.BaseModel):
    name: str
    price: float = 3.5
    token: str = pydantic.Field("hidden", repr=False)
    tags: list[Tag] = []


class Loud(pydantic.BaseModel):
    """A model whose own repr has a side effect: the tracer must not call it."""
    calls: list = []

    def __repr__(self):
        Loud.called = True
        return "loud"


def shown(value):
    return repomap_trace.short(value)["repr"]


def test_a_model_is_shown_by_its_fields():
    """A model reads like its constructor call, nested models included."""
    assert shown(Item(name="Foo", tags=[Tag(label="new")])) == "Item(name='Foo', price=3.5, tags=[Tag(label='new')])"


def test_a_field_marked_repr_false_stays_hidden():
    """Field(repr=False) keeps a field out of pydantic's own repr, so it stays out here too."""
    assert "hidden" not in shown(Item(name="Foo")) and "token" not in shown(Item(name="Foo"))


def test_models_inside_lists_and_dicts_are_shown_too():
    """A list or dict of models shows each model by its fields."""
    assert shown([Item(name="A")]) == "[Item(name='A', price=3.5, tags=[])]"
    assert shown({"item": Tag(label="x")}) == "{'item': Tag(label='x')}"


def test_the_models_own_repr_is_never_called():
    """A model with its own __repr__ is still shown by its fields, and that __repr__ doesn't run."""
    Loud.called = False
    assert shown(Loud(calls=[1])) == "Loud(calls=[1])" and Loud.called is False


def test_other_classes_with_their_own_repr_stay_opaque():
    """A plain class whose __repr__ is written outside the standard library is still not asked for its text."""
    class Account:
        def __repr__(self):
            return "Account(balance=...)"
    assert shown(Account()).startswith("<") and "object at 0x" in shown(Account())
