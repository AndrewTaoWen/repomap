"""pytest plugin for the check before recording: after pytest has collected the tests (none of them run), write the
test ids it found and the Python files that collecting them imported to REPOMAP_COLLECT_OUT. The files show which
package the tests use."""
import json
import os
import sys


def pytest_collection_finish(session):
    # Every module loaded so far, by its file. Collecting a test file imports what it imports, so this includes the
    # project's own package. Modules without a file (built into Python) are skipped.
    imported_files = sorted({os.path.abspath(module.__file__) for module in list(sys.modules.values())
                             if isinstance(getattr(module, "__file__", None), str)})

    # Test ids are 'path/to/test_file.py::test_name', with the path from pytest's root folder ('rootdir').
    with open(os.environ["REPOMAP_COLLECT_OUT"], "w") as out_file:
        json.dump({"tests": [item.nodeid for item in session.items], "imported": imported_files,
                   "rootdir": str(session.config.rootpath)}, out_file)
