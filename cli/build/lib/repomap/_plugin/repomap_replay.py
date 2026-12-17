"""pytest plugin for 'repomap call --from': re-runs one recorded test up to one call of a function, replaces the
arguments you chose, and keeps the test's own objects for the rest (a store, an open client, self). Only what that call
does is recorded; then the test is stopped, and its fixtures clean up as usual.

Loaded after repomap_trace, with REPOMAP_REPLAY = {"test", "key", "phase", "nth", "set": {name: expression}, "package",
"out"}. The function is found by its code (every function object with that file and qualified name, so aliases and
decorators don't matter) and its code is swapped for a stub that counts the calls.
"""
import datetime, gc, importlib, inspect, json, os, reprlib, types

import pytest

import repomap_trace

SPEC = json.loads(os.environ["REPOMAP_REPLAY"])
REC = repomap_trace.REC
STUB = "def _(*args, **kwargs): return __repomap_replay__(args, kwargs)"
short = reprlib.Repr(maxstring=300, maxother=300, maxlist=20, maxdict=20, maxtuple=20, maxset=20).repr


class Stop(BaseException):
    """The chosen call is over: leave the test."""


class Refused(Exception):
    pass


def write(**result):
    with open(SPEC["out"], "w") as out:
        json.dump(result, out)


def find_functions():
    path, _, _ = SPEC["key"].partition(":")
    parts = path.removesuffix(".py").split("/")
    importlib.import_module(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    found = [f for f in gc.get_objects() if type(f) is types.FunctionType and REC.is_mine(f.__code__)
             and REC.key(f.__code__) == SPEC["key"]]
    if not found:
        raise Refused(f"no function {SPEC['key']} any more")
    for f in found:
        code = f.__code__
        if code.co_freevars:
            raise Refused("it uses super() or a variable from an enclosing function, so its values can't be replaced")
        if code.co_flags & (inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR):
            raise Refused("it is a generator or an async function, which only starts running later")
    return found


class Replay:
    def __init__(self):
        self.count = 0
        self.done = False
        self.swapped = []

    def install(self):
        for f in find_functions():
            real = types.FunctionType(f.__code__, f.__globals__, f.__name__, f.__defaults__)
            real.__kwdefaults__ = f.__kwdefaults__
            # the stub finds its handler in its globals; each function gets its own name there
            name = f"__repomap_replay_{len(self.swapped)}__"
            f.__globals__[name] = lambda args, kwargs, real=real: self.hit(real, args, kwargs)
            made = {}
            exec(STUB.replace("__repomap_replay__", name), made)
            self.swapped.append((f, f.__code__, name))
            f.__code__ = made["_"].__code__

    def remove(self):
        for f, code, name in self.swapped:
            f.__code__ = code
            f.__globals__.pop(name, None)
        self.swapped = []

    def hit(self, real, args, kwargs):
        phase = "cleanup" if REC.phase_seq["teardown"] is not None else "test" if REC.phase_seq["call"] is not None else "setup"
        if self.done or phase != SPEC["phase"]:
            return real(*args, **kwargs)
        self.count += 1
        if self.count != SPEC["nth"]:
            return real(*args, **kwargs)
        self.done = True
        try:
            bound = self.bind(real, args, kwargs)
        except Refused as error:
            REC.rows = None
            write(refused=str(error))
            raise Stop from None
        REC.rows, REC.steps, REC.stack, REC.suspended = [], 0, [], {}  # record from here
        try:
            value = real(*bound.args, **bound.kwargs)
            with REC.paused():
                result = {"returned": {"type": type(value).__name__, "repr": short(value)}}
        except Exception as error:
            with REC.paused():
                result = {"raised": f"{type(error).__name__}: {error}"[:300]}
        finally:
            rows, steps = REC.rows, REC.steps
            REC.rows = None  # and stop here
        write(**result, run={"steps": steps, "truncated": steps > repomap_trace.STEPS, "rows": rows or [], "call_seq": 0,
                             "teardown_seq": None})
        raise Stop

    def bind(self, real, args, kwargs):
        try:
            bound = inspect.signature(real).bind(*args, **kwargs)
        except TypeError as error:
            raise Refused(str(error)) from None
        bound.apply_defaults()
        package = SPEC["package"]
        names = {package: importlib.import_module(package), **real.__globals__, "date": datetime.date,
                 "datetime": datetime.datetime, "timedelta": datetime.timedelta}
        for name, expression in SPEC["set"].items():
            if name not in bound.arguments:
                raise Refused(f"{name} is not one of its parameters ({', '.join(bound.arguments)})")
            try:
                bound.arguments[name] = eval(compile(expression, "<repomap call>", "eval"), dict(names))
            except Exception as error:
                raise Refused(f"{name}={expression}: {type(error).__name__}: {error}") from None
        return bound


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    replay = Replay()
    try:
        replay.install()
    except Exception as error:
        write(refused=str(error) if isinstance(error, Refused) else f"{type(error).__name__}: {error}")
        replay.remove()
    try:
        yield
    finally:
        replay.remove()
