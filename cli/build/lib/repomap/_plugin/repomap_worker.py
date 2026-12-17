"""The tracer inside Python processes the tests start: Spark's Python workers (which run UDFs and rdd.map functions),
subprocess and multiprocessing children. Started by sitecustomize.py in this folder, which every Python process on
the recording's PYTHONPATH runs at startup; Spark passes that PYTHONPATH and the REPOMAP_* settings on to its workers.

A child records the package lines it runs, its functions' calls and value summaries, and the calls between them,
the same way the pytest plugin does (repomap_trace.Recorder). It does not know which test is running, so the plugin
writes the running test's id to REPOMAP_WORKER_DIR/current, and a child reads it when it starts running package
code. What it saw goes to REPOMAP_WORKER_DIR/<pid>-<n>.json when a Spark task ends, when the process exits, and before
a fork; the plugin adds those files to the tests at the end of the run.

Call order (Flow) stays the test process's own: a child's calls run in another process at their own pace.
"""
import atexit, importlib.abc, importlib.util, json, os, sys, types

DIR = os.environ.get("REPOMAP_WORKER_DIR", "")
WORKER = None


def current_test():
    """The test the plugin says is running, or '' between tests."""
    try:
        with open(os.path.join(DIR, "current"), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def load_tracer():
    """repomap_trace without importing pytest: its hooks are not used here, and pytest takes a while to import."""
    stub = None
    if "pytest" not in sys.modules:
        stub = types.ModuleType("pytest")
        stub.hookimpl = lambda *args, **kwargs: (lambda function: function)
        sys.modules["pytest"] = stub
    try:
        import repomap_trace
    finally:
        if stub is not None and sys.modules.get("pytest") is stub:
            del sys.modules["pytest"]  # the code under test gets the real pytest if it imports it
    return repomap_trace


class WrapAfterImport(importlib.abc.MetaPathFinder):
    """Calls wrap(module) once a module has run, e.g. to flush after each Spark task (pyspark.worker.main)."""

    def __init__(self, name, wrap):
        self.name, self.wrap = name, wrap

    def find_spec(self, name, path, target=None):
        if name != self.name:
            return None
        sys.meta_path.remove(self)  # find the real module
        try:
            spec = importlib.util.find_spec(name)
        finally:
            sys.meta_path.insert(0, self)
        if spec is None or spec.loader is None or not hasattr(spec.loader, "exec_module"):
            return spec
        real, wrap = spec.loader, self.wrap

        class Loader(importlib.abc.Loader):
            def create_module(self, spec_):
                return real.create_module(spec_)

            def exec_module(self, module):
                real.exec_module(module)
                wrap(module)

        spec.loader = Loader()
        return spec


TASK_WRAPPER = """
def main(*args, **kwargs):
    try:
        return real_main(*args, **kwargs)
    finally:
        flush()
"""


def after_each_task(module):
    # Flush after each task, so a reused worker credits each test with its
    # own lines. The wrapper is compiled into a namespace named after the
    # wrapped module, with the name 'main': PySpark's worker logging walks
    # the stack and skips frames from 'pyspark.*' modules to find the
    # user's function, so a frame from 'repomap_worker' would show up there.
    real_main = getattr(module, "main", None)
    if callable(real_main):
        namespace = {"__name__": module.__name__, "real_main": real_main,
                     "flush": WORKER.flush}
        exec(compile(TASK_WRAPPER, "<repomap task wrapper>", "exec"), namespace)
        module.main = namespace["main"]


def start():
    global WORKER
    if WORKER is not None or not DIR or sys.version_info < (3, 12):
        return
    trace = load_tracer()

    class Worker(trace.Recorder):
        def __init__(self):
            super().__init__()
            self.lines, self.test, self.files = set(), None, 0

        # only is_mine and on_line are overridden: on_start reads the traced call's frame two levels up, so it must
        # stay the callback itself
        def is_mine(self, code):
            # a module's own code runs again in every child that imports it: the test process counts it, so a
            # child leaves it out (else every test starting a worker would seem to run every def line)
            return code.co_name != "<module>" and super().is_mine(code)

        def on_line(self, code, line):
            if self.test is None and self.is_mine(code):
                self.test = current_test()  # read while the code runs, so inside the test that set it going
            return super().on_line(code, line)

        def reset(self):
            self.lines, self.funcs, self.edges, self.test = set(), {}, set(), None
            self.calls.clear()
            trace.mon.restart_events()  # lines seen in this batch fire again in the next one

        def flush(self):
            if self.lines or self.funcs:
                self.files += 1
                path = os.path.join(DIR, f"{os.getpid()}-{self.files}.json")
                try:
                    with open(path + ".tmp", "w", encoding="utf-8") as fh:
                        json.dump({"test": self.test or "", "lines": sorted(self.lines), "functions": self.funcs,
                                   "edges": sorted(self.edges)}, fh, default=dict)
                    os.replace(path + ".tmp", path)
                except OSError:
                    pass
            self.reset()

    WORKER = Worker()
    WORKER.start()
    atexit.register(WORKER.flush)
    os.register_at_fork(before=WORKER.flush, after_in_child=lambda: setattr(WORKER, "files", 0))
    exit_now = os._exit

    def _exit(code):  # Spark's forked workers and multiprocessing children leave with os._exit, skipping atexit
        WORKER.flush()
        exit_now(code)
    os._exit = _exit
    sys.meta_path.insert(0, WrapAfterImport("pyspark.worker", after_each_task))
