"""Runs at the start of every Python process whose PYTHONPATH holds this folder (Python imports 'sitecustomize' at
startup). During 'repomap record', a process the tests start (a Spark worker, a subprocess) starts the tracer here
(repomap_worker); the test process itself is traced by the pytest plugin. Then the project's own sitecustomize, if it
has one, runs as it would have."""
import importlib.machinery, importlib.util, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))

if os.environ.get("REPOMAP_WORKER_DIR") and os.environ.get("REPOMAP_DRIVER_PID") not in (None, "", str(os.getpid())):
    try:
        import repomap_worker
        repomap_worker.start()
    except Exception:  # never break the process being traced
        pass

_other = importlib.machinery.PathFinder.find_spec(
    "sitecustomize", [p for p in sys.path if os.path.abspath(p or ".") != HERE])
if _other is not None and _other.loader is not None:
    _module = importlib.util.module_from_spec(_other)
    sys.modules["sitecustomize"] = _module
    _other.loader.exec_module(_module)
