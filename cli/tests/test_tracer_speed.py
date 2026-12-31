"""The tracer runs on every call of the package's code. On SymPy, which makes millions of tiny calls, working out
'is this the package's code?' and the function's key on each call (hashing the code object, os.path.relpath) made
recording 30 to 40 times slower than a plain run. Both are now worked out once per code object."""
from test_tracer_memory import private_tracer_module

repomap_trace = private_tracer_module()


def code_in_file(filename):
    """The code object of a small function, compiled as if it lived in 'filename'."""
    module_code = compile("def add_one(number):\n    return number + 1\n", filename, "exec")
    return next(constant for constant in module_code.co_consts if hasattr(constant, "co_qualname"))


def test_the_key_is_worked_out_once_per_code_object(monkeypatch, tmp_path):
    """Asking for a function's key again doesn't run os.path.relpath again."""
    monkeypatch.setattr(repomap_trace, "ROOT", str(tmp_path / "pkg"))
    monkeypatch.setattr(repomap_trace, "BASE", str(tmp_path))
    relpath_calls = []
    real_relpath = repomap_trace.os.path.relpath
    monkeypatch.setattr(repomap_trace.os.path, "relpath",
                        lambda *args: relpath_calls.append(args) or real_relpath(*args))
    recorder = repomap_trace.Recorder()
    code = code_in_file(str(tmp_path / "pkg" / "numbers.py"))

    keys = [recorder.key(code) for _ in range(3)]

    assert keys == ["pkg/numbers.py:add_one"] * 3
    assert len(relpath_calls) == 1
    assert recorder.is_mine(code)


def test_equal_code_in_another_library_is_not_the_packages(monkeypatch, tmp_path):
    """Two code objects with the same contents compare equal even when they come from different files. The cache
    goes by the object itself, so the other library's copy isn't counted as the package's."""
    monkeypatch.setattr(repomap_trace, "ROOT", str(tmp_path / "pkg"))
    monkeypatch.setattr(repomap_trace, "BASE", str(tmp_path))
    recorder = repomap_trace.Recorder()
    package_code = code_in_file(str(tmp_path / "pkg" / "numbers.py"))
    library_code = code_in_file(str(tmp_path / "site-packages" / "other" / "numbers.py"))
    assert package_code.co_code == library_code.co_code  # same contents, different files

    assert recorder.is_mine(package_code)
    assert not recorder.is_mine(library_code)
    assert recorder.is_mine(package_code)  # the other one's answer didn't overwrite this one


def test_calls_in_a_test_are_counted_by_function(monkeypatch, tmp_path):
    """Every call is counted, in the recording and in the running test's count that caps stored values."""
    monkeypatch.setattr(repomap_trace, "ROOT", str(tmp_path / "pkg"))
    monkeypatch.setattr(repomap_trace, "BASE", str(tmp_path))
    recorder = repomap_trace.Recorder()
    code = code_in_file(str(tmp_path / "pkg" / "numbers.py"))

    for _ in range(5):
        recorder.on_start(code, 0)

    stored = recorder.funcs["pkg/numbers.py:add_one"]
    assert stored["calls"] == 5
    assert recorder.calls["pkg/numbers.py:add_one"] == 5
