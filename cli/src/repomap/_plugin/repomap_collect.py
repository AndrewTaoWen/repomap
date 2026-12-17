"""pytest plugin for the check before recording: after pytest has collected the tests (none of them run), write the
test ids it found and the Python files that collecting them imported to REPOMAP_COLLECT_OUT. The files show which
package the tests use."""
import json
import os
import sys


def pytest_collection_finish(session):
    imported = sorted({os.path.abspath(module.__file__) for module in list(sys.modules.values())
                       if isinstance(getattr(module, "__file__", None), str)})
    with open(os.environ["REPOMAP_COLLECT_OUT"], "w") as out:
        json.dump({"tests": [item.nodeid for item in session.items], "imported": imported,
                   "rootdir": str(session.config.rootpath)}, out)
