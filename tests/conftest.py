"""Shared test fixtures, including the Stage 6 repo-pollution guard.

The guard exists because of two real incidents in this repo's history: a test
run silently added rows to the production `data/evidence.db`, and another
silently appended records to production `data/*.json`. Both suites were green
throughout -- the count assertions used `>=` and tolerated the drift -- so
"tests pass" proved nothing about write-path isolation.

Implemented as session hooks rather than a session fixture so that the
baseline is taken before collection (a fixture runs at the first test's
setup, i.e. after every test module has been imported, which would bake any
import-time write into the baseline) and so a violation is reported against
the session instead of against whichever test happened to run last.

Known limitation: two-point snapshotting cannot see a file that is created
and deleted, or modified and restored byte-for-byte, within the run. Catching
that would need an open()/os.replace audit hook.
"""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Real, non-throwaway state a test must never mutate. Walked recursively:
# the earlier flat-glob version missed nested paths, stray `.tmp` files from
# an interrupted atomic write, and anything that is not .json/.db.
_GUARDED_TREES = ("data", "fixtures", "projects", "web")

_IGNORED_DIR_NAMES = {"__pycache__"}


def _snapshot() -> dict[str, str]:
    """Content hashes of every guarded file, plus a marker per directory.

    Hashes rather than mtimes: a test that rewrites a file with identical
    content is harmless, and mtime alone would cry wolf about it. Directories
    are recorded too so that creating an empty one (a junk project scaffold)
    is still caught.
    """
    snap: dict[str, str] = {}
    for tree in _GUARDED_TREES:
        base = ROOT / tree
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if any(part in _IGNORED_DIR_NAMES for part in path.parts):
                continue
            key = str(path.relative_to(ROOT))
            if path.is_dir():
                snap[key + "/"] = "<dir>"
            elif path.is_file():
                snap[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snap


def _describe(before: dict[str, str], after: dict[str, str]) -> str | None:
    changed = sorted(k for k in before.keys() & after.keys() if before[k] != after[k])
    created = sorted(after.keys() - before.keys())
    deleted = sorted(before.keys() - after.keys())
    if not (changed or created or deleted):
        return None

    lines = ["The test suite mutated real project data. Tests must write only to tmp_path."]
    if changed:
        lines.append(f"  modified: {', '.join(changed)}")
    if created:
        lines.append(f"  created:  {', '.join(created)}")
    if deleted:
        lines.append(f"  deleted:  {', '.join(deleted)}")
    lines.append(
        "  Fix the test, not this guard: point DB_PATH at tmp_path (see the "
        "isolated_db fixture) or patch the module's ROOT."
    )
    return "\n".join(lines)


def pytest_sessionstart(session):
    # Under xdist each worker would snapshot concurrently and see the other
    # workers' writes, so only the controller performs the check.
    if hasattr(session.config, "workerinput"):
        return
    session.config._data_snapshot_before = _snapshot()


def pytest_sessionfinish(session, exitstatus):
    before = getattr(session.config, "_data_snapshot_before", None)
    if before is None:
        return
    report = _describe(before, _snapshot())
    if report is None:
        return

    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.section("PRODUCTION DATA POLLUTION", sep="=", red=True, bold=True)
        reporter.write_line(report)
    session.exitstatus = 1
