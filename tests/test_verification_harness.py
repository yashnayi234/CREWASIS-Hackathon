"""Stage 6 verification harness: provenance tracing + offline rehearsal.

Three things this file proves that the rest of the suite did not:

1. **Raw-source tracing** -- for `relevance` and `engagement_rate`, across
   every project rather than just the hand-verified Hostage Tape one: the
   value the product reports resolves back to a provenance record carrying
   the same number, and `engagement_rate` is additionally re-derived from
   its own raw inputs so a fabricated value cannot pass by being faithfully
   copied. The driver panel's two on-screen numbers are traced as well:
   `evidence_count` against the `evidence_ids` actually cited (each of which
   must resolve to a real record), and `weight` re-derived as the mean
   relevance of those records. Scope honestly stated: the simulation outputs
   and the confidence components are also rendered on screen and are still
   NOT traced here.

2. **Extraction tamper-detection** -- a project's `drivers.json` must still
   match the `drivers_extraction_log.json` written alongside it, and its
   `evidence_count` values must stay inside the range the project's real
   evidence can support. This is what catches a hand-edited driver file.

3. **Offline rehearsal** (spec section 16) -- the whole read path is exercised
   with the network physically blocked at the socket layer, which is the only
   way to actually prove AGENTS.md rule 3/4 rather than assert it in prose.

Note the temp-DB pattern throughout: `*.db` files are gitignored, so a test
must never depend on one existing, and must never write to a real one (see
the session guard in conftest.py).
"""

import ast
import asyncio
import json
import shutil
import socket
from os import PathLike
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import main
from api.contracts import Confidence
from api.evidence_store import connect, provenance_for_post, provenance_for_signal
from scripts.load_real_data_to_db import sync_db

ROOT = Path(__file__).resolve().parent.parent


def _real_projects() -> list[str | None]:
    """Every project holding real data. `None` means the root Hostage Tape
    dataset, which predates project namespacing and still lives in data/."""
    projects: list[str | None] = [None]
    projects.extend(
        sorted(p.name for p in (ROOT / "projects").iterdir()
               if (p / "data" / "evidence.json").exists())
    )
    return projects


def _paths_for(project: str | None) -> tuple[Path, Path]:
    base = ROOT / "data" if project is None else ROOT / "projects" / project / "data"
    return base / "evidence.json", base / "competitor_posts.json"


def _load(path: Path) -> list[dict]:
    return json.loads(path.read_text()) if path.exists() else []


@pytest.fixture
def synced_db(tmp_path):
    """Builds throwaway DBs from real JSON, one per project, on demand."""
    def _build(project: str | None):
        db = tmp_path / f"{project or 'root'}.db"
        sync_db(db, project=project)
        return connect(db)
    return _build


# ---------------------------------------------------------------------------
# 1. Raw-source tracing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("project", _real_projects())
def test_every_evidence_record_traces_to_a_matching_provenance_record(project, synced_db):
    evidence_path, _ = _paths_for(project)
    records = _load(evidence_path)
    if not records:
        # A freshly created project scaffolds an empty evidence.json. That is
        # a correct empty project, not a failure -- asserting non-empty here
        # meant creating a project through the product turned this red.
        pytest.skip(f"{project or 'root'} has no evidence collected yet")

    conn = synced_db(project)
    for rec in records:
        prov = provenance_for_signal(conn, rec["evidence_id"])
        assert prov.source_id == rec["evidence_id"]
        # The number actually shown must equal the number on file -- a
        # provenance row that merely exists proves nothing.
        assert prov.value == rec["relevance"], (
            f"{rec['evidence_id']}: provenance reports {prov.value}, "
            f"source record says {rec['relevance']}"
        )
        assert prov.source_type == rec["type"]


@pytest.mark.parametrize("project", _real_projects())
def test_every_observation_traces_to_a_matching_provenance_record(project, synced_db):
    _, posts_path = _paths_for(project)
    posts = _load(posts_path)
    if not posts:
        pytest.skip(f"{project or 'root'} has no collected competitor posts")

    conn = synced_db(project)
    for post in posts:
        prov = provenance_for_post(conn, post["competitor"], post["platform"], post["post_id"])
        assert prov.value == pytest.approx(post["engagement_rate"]), (
            f"{post['post_id']}: provenance reports {prov.value}, "
            f"source record says {post['engagement_rate']}"
        )
        assert prov.source_url == post["source_url"]


@pytest.mark.parametrize("project", _real_projects())
def test_every_observation_engagement_rate_is_recomputable_from_its_own_inputs(project):
    """Provenance equality only proves the DB echoes the JSON. It cannot tell
    you the JSON value was ever real.

    AGENTS.md rule 2 cites a concrete incident: a post recorded with a
    guessed date produced a mathematically impossible 70.9% engagement rate.
    A number like that would sync faithfully and pass every tracing check
    above with a green tick, so re-derive it from its own raw inputs against
    the frozen spec section 10 formula. tests/test_real_data.py does this for
    the root dataset only; this extends it to every project.
    """
    _, posts_path = _paths_for(project)
    posts = _load(posts_path)
    if not posts:
        pytest.skip(f"{project or 'root'} has no collected competitor posts")

    for post in posts:
        raw = post["raw_engagement"]
        audience = post["audience_size_observed_at_collection"]
        assert audience > 0, f"{post['post_id']}: audience size must be positive"
        expected = (raw["likes"] + raw["comments"] + raw["shares"]) / audience
        assert post["engagement_rate"] == pytest.approx(expected, rel=1e-6), (
            f"{post['post_id']}: stored engagement_rate {post['engagement_rate']} "
            f"does not match (likes+comments+shares)/audience = {expected}"
        )


# ---------------------------------------------------------------------------
# 2. Extraction tamper-detection
# ---------------------------------------------------------------------------

def _projects_with_drivers() -> list[str]:
    return sorted(
        p.name for p in (ROOT / "projects").iterdir()
        if (p / "data" / "drivers.json").exists()
    )


@pytest.mark.parametrize("project", _projects_with_drivers())
def test_extracted_drivers_still_match_their_extraction_log(project):
    """drivers.json is what the pipeline reads; the log is the record of what
    extraction actually produced. If they diverge, the file was edited by
    something other than the extractor and its numbers are no longer sourced."""
    base = ROOT / "projects" / project / "data"
    log_path = base / "drivers_extraction_log.json"
    if not log_path.exists():
        pytest.skip(f"{project} predates extraction logging")

    drivers = json.loads((base / "drivers.json").read_text())
    log = json.loads(log_path.read_text())
    assert drivers == log["drivers_kept"], (
        f"{project}: drivers.json no longer matches drivers_extraction_log.json"
    )


@pytest.mark.parametrize("project", _projects_with_drivers())
def test_driver_evidence_counts_stay_within_what_the_evidence_can_support(project):
    """`evidence_count` is rendered on the dashboard as a claim about how many
    real records back a driver. It cannot exceed the records that exist, and a
    zero-citation driver should never have been kept.

    Bounds only. The actual per-id tracing is the test below.
    """
    base = ROOT / "projects" / project / "data"
    drivers = json.loads((base / "drivers.json").read_text())
    available = len(_load(base / "evidence.json"))

    # Tighter bound than `available` where the log records it: evidence added
    # AFTER extraction silently raises `available` and loosens the check,
    # while evidence_considered is what the extractor actually saw.
    log_path = base / "drivers_extraction_log.json"
    ceiling = available
    if log_path.exists():
        considered = json.loads(log_path.read_text()).get("evidence_considered")
        if isinstance(considered, int):
            assert considered == available, (
                f"{project}: drivers were extracted from {considered} evidence "
                f"record(s) but the project now has {available} -- the drivers "
                "are stale relative to the evidence they claim to summarise"
            )
            ceiling = considered

    for d in drivers:
        count = d["evidence_count"]
        assert isinstance(count, int) and not isinstance(count, bool)
        assert 1 <= count <= ceiling, (
            f"{project}: driver '{d['name']}' claims {count} supporting "
            f"records but only {ceiling} were available to it"
        )
        assert 0.0 <= d["weight"] <= 1.0


@pytest.mark.parametrize("project", _projects_with_drivers())
def test_every_driver_cites_evidence_ids_that_really_exist(project):
    """Closes the tracing gap for the driver panel.

    `Evidence: N Signals` and `Weight: X%` are rendered next to a "click to
    inspect provenance" affordance, so N has to be more than a number: every
    id behind it must resolve to a real record in this project's evidence
    file, and the count must equal how many ids there actually are.

    Required, not optional, for extracted drivers: an extractor that stopped
    emitting `evidence_ids` would otherwise quietly revert the dashboard to
    an untraceable count, and `intelligence/drivers.py` treats the field as
    optional so nothing else would notice.
    """
    base = ROOT / "projects" / project / "data"
    drivers = json.loads((base / "drivers.json").read_text())
    real_ids = {e["evidence_id"] for e in _load(base / "evidence.json")}

    for d in drivers:
        ids = d.get("evidence_ids")
        assert isinstance(ids, list) and ids, (
            f"{project}: driver '{d['name']}' has no evidence_ids -- its "
            "evidence_count cannot be traced to any source record. Re-run "
            "scripts/extract_drivers.py."
        )
        unknown = [i for i in ids if i not in real_ids]
        assert not unknown, (
            f"{project}: driver '{d['name']}' cites evidence that does not "
            f"exist in this project: {unknown}"
        )
        # A repeated citation would inflate evidence_count while leaving
        # weight (a mean of the same value) looking perfectly normal.
        assert len(set(ids)) == len(ids), (
            f"{project}: driver '{d['name']}' cites the same record more than "
            f"once ({ids}), inflating its evidence_count"
        )
        assert len(ids) == d["evidence_count"], (
            f"{project}: driver '{d['name']}' claims evidence_count="
            f"{d['evidence_count']} but lists {len(ids)} id(s)"
        )


@pytest.mark.parametrize("project", _projects_with_drivers())
def test_driver_weight_is_the_mean_relevance_of_the_evidence_it_cites(project):
    """`Weight: X%` is the other number on the driver card. It is defined as
    the mean `relevance` of the cited records, so re-derive it -- otherwise a
    hand-edited weight would sail through every other check here."""
    base = ROOT / "projects" / project / "data"
    drivers = json.loads((base / "drivers.json").read_text())
    relevance = {e["evidence_id"]: e["relevance"] for e in _load(base / "evidence.json")}

    for d in drivers:
        ids = d.get("evidence_ids") or []
        if not ids or any(i not in relevance for i in ids):
            # A missing/unknown citation is already reported with a clear
            # message by the sibling test; re-raising it here as a KeyError
            # just buries that one in noise.
            continue
        expected = round(sum(relevance[i] for i in ids) / len(ids), 3)
        assert d["weight"] == pytest.approx(expected, abs=1e-3), (
            f"{project}: driver '{d['name']}' has weight {d['weight']} but the "
            f"mean relevance of {ids} is {expected}"
        )


# ---------------------------------------------------------------------------
# 3. Offline rehearsal (spec section 16)
# ---------------------------------------------------------------------------

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "", None, "0.0.0.0"}


def _is_loopback(address) -> bool:
    """asyncio's own event loop opens a loopback socketpair for its wakeup
    pipe (ProactorEventLoop does this on Windows), so blocking every socket
    outright fails the test harness itself rather than the code under test.
    Loopback is in-process plumbing; outbound is what rule 3/4 forbids.

    A non-tuple address is an AF_UNIX path -- also local, also allowed.
    """
    if isinstance(address, (str, bytes, PathLike)):
        return True
    if isinstance(address, (tuple, list)) and address:
        host = address[0]
        return host in _LOOPBACK or (
            isinstance(host, str) and host.startswith("127.")
        )
    return False


@pytest.fixture
def no_network(monkeypatch):
    """Block outbound access at the socket layer.

    Covers: synchronous connects (`socket.connect`/`connect_ex`/
    `create_connection`), every name-resolution entry point, connectionless
    sends (`sendto`/`sendmsg`), and asyncio's `create_connection`/
    `sock_connect`. That last pair matters specifically on Windows, where
    ProactorEventLoop reaches the network through `ConnectEx` on a raw
    fileno and so never touches `socket.socket.connect` at all -- patching
    only the sync entry points left async connections to a bare IP able to
    escape, which a probe confirmed really did put a SYN on the wire.

    Not covered, and deliberately out of scope: a subprocess shelling out to
    curl, and connections opened before this fixture installs.
    """
    real = {
        "connect": socket.socket.connect,
        "connect_ex": socket.socket.connect_ex,
        "sendto": socket.socket.sendto,
        "create_connection": socket.create_connection,
        "getaddrinfo": socket.getaddrinfo,
        "gethostbyname": socket.gethostbyname,
        "aio_create_connection": asyncio.base_events.BaseEventLoop.create_connection,
        "aio_sock_connect": asyncio.base_events.BaseEventLoop.sock_connect,
    }

    def fail(target):
        raise AssertionError(
            f"the offline read path attempted a network connection to {target!r} -- "
            "AGENTS.md rule 3/4 says api/ and intelligence/ must never touch "
            "the network at request time"
        )

    def guard_addr(fn_key, positional=0):
        def guarded(*args, **kwargs):
            address = args[positional]
            if not _is_loopback(address):
                fail(address)
            return real[fn_key](*args, **kwargs)
        return guarded

    def guarded_host(fn_key):
        def guarded(host, *a, **kw):
            if host not in _LOOPBACK and not (
                isinstance(host, str) and host.startswith("127.")
            ):
                fail(host)
            return real[fn_key](host, *a, **kw)
        return guarded

    async def guarded_aio_create_connection(self, protocol_factory, host=None, port=None, **kw):
        if host is not None and host not in _LOOPBACK and not (
            isinstance(host, str) and host.startswith("127.")
        ):
            fail(host)
        return await real["aio_create_connection"](self, protocol_factory, host, port, **kw)

    async def guarded_aio_sock_connect(self, sock, address):
        if not _is_loopback(address):
            fail(address)
        return await real["aio_sock_connect"](self, sock, address)

    # bound-method patches take (self, address, ...), so the address is arg 1
    monkeypatch.setattr(socket.socket, "connect", guard_addr("connect", 1))
    monkeypatch.setattr(socket.socket, "connect_ex", guard_addr("connect_ex", 1))
    # sendto is (self, data, address) or (self, data, flags, address)
    monkeypatch.setattr(
        socket.socket, "sendto",
        lambda self, data, *rest: (
            _is_loopback(rest[-1]) and real["sendto"](self, data, *rest)
        ) or fail(rest[-1] if rest else None),
    )
    monkeypatch.setattr(socket, "create_connection", guard_addr("create_connection", 0))
    monkeypatch.setattr(socket, "getaddrinfo", guarded_host("getaddrinfo"))
    monkeypatch.setattr(socket, "gethostbyname", guarded_host("gethostbyname"))
    monkeypatch.setattr(
        asyncio.base_events.BaseEventLoop, "create_connection",
        guarded_aio_create_connection,
    )
    monkeypatch.setattr(
        asyncio.base_events.BaseEventLoop, "sock_connect", guarded_aio_sock_connect,
    )


@pytest.fixture
def offline_client(tmp_path, monkeypatch):
    """A client whose whole data tree is a throwaway copy.

    `main.ROOT` is patched as well as `DB_PATH`, because non-default
    projects resolve their DB through `resolve_project_paths(root_dir=ROOT)`
    and `/analysis` WRITES an analysis_runs row. Isolating only DB_PATH
    would send those writes into the real projects/<slug>/data/evidence.db
    -- the pollution guard in conftest.py catches exactly that.
    """
    for tree in ("data", "fixtures", "projects"):
        src = ROOT / tree
        if src.exists():
            shutil.copytree(src, tmp_path / tree)

    # Rebuild every project's DB from its JSON rather than trusting the
    # copied one: *.db is gitignored, so a real one may be stale or absent
    # entirely on a fresh clone, and a 404 from stale state would look like
    # an offline failure.
    tmp_db = tmp_path / "data" / "evidence.db"
    sync_db(tmp_db)
    for project in _real_projects():
        if project is not None:
            sync_db(tmp_path / "projects" / project / "data" / "evidence.db",
                    project=project)

    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "DB_PATH", tmp_db)
    return TestClient(main.app)


@pytest.mark.parametrize(
    "attempt",
    [
        pytest.param(lambda: socket.create_connection(("example.com", 80)), id="create_connection"),
        pytest.param(lambda: socket.socket().connect(("93.184.216.34", 80)), id="socket.connect"),
        pytest.param(lambda: socket.socket().connect_ex(("93.184.216.34", 80)), id="connect_ex"),
        pytest.param(lambda: socket.getaddrinfo("example.com", 80), id="getaddrinfo"),
        pytest.param(lambda: socket.gethostbyname("example.com"), id="gethostbyname"),
        pytest.param(
            lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("192.0.2.1", 9999)),
            id="udp_sendto",
        ),
        pytest.param(
            lambda: asyncio.run(
                asyncio.get_event_loop_policy().new_event_loop().create_connection(
                    asyncio.Protocol, "93.184.216.34", 80
                )
            ),
            id="asyncio_bare_ip",
        ),
    ],
)
def test_the_blocker_actually_blocks(no_network, attempt):
    """Guards the guard, one case per patched entry point. A self-check that
    only covered `create_connection` would let three of the patches be
    deleted while every offline test below kept passing for the wrong
    reason -- and the asyncio bare-IP case is not hypothetical: before it
    was patched, a probe put a real SYN on the wire from this suite."""
    with pytest.raises(AssertionError, match="attempted a network connection"):
        attempt()


def test_full_read_path_serves_every_real_project_with_no_network(offline_client, no_network):
    """The demo-day rehearsal: pull the plug, then drive the read path for
    every project that holds real data.

    Projects come from the filesystem, not `GET /projects`: the throwaway
    registry only ever contains the default project, so iterating the API
    response silently reduced this to a one-project test.
    """
    assert offline_client.get("/projects").status_code == 200

    exercised = 0
    for project in _real_projects():
        slug = project or "hostage-tape"
        for path in (
            f"/recommendation?project={slug}",
            f"/evidence?source=real&project={slug}",
            f"/observations?source=real&project={slug}",
            f"/analysis?source=real&project={slug}",
            f"/peers?project={slug}",
        ):
            res = offline_client.get(path)
            assert res.status_code == 200, f"{path} -> {res.status_code} with no network"
        exercised += 1

    assert exercised >= 2, (
        f"offline rehearsal only covered {exercised} project(s); it is meant to "
        "prove the read path for every project holding real data"
    )

    # The decision output itself, the thing a customer actually reads.
    analysis = offline_client.get("/analysis?source=real").json()
    # Assert against the frozen contract rather than a hand-typed set: an
    # earlier version of this check allowed "medium", which this system
    # cannot emit, and would have gone red the first time real data produced
    # the legitimate "moderate".
    allowed = set(Confidence.model_fields["verdict"].annotation.__args__)
    assert analysis["confidence"]["verdict"] in allowed


@pytest.mark.parametrize("project", _real_projects())
def test_provenance_click_through_resolves_offline(project, offline_client, no_network):
    """Every provenance lookup the dashboard can issue must work unplugged --
    this is the click-through a customer uses to check a number's source."""
    evidence_path, _ = _paths_for(project)
    records = _load(evidence_path)
    if not records:
        pytest.skip(f"{project or 'root'} has no evidence yet")

    slug = project or "hostage-tape"
    for rec in records:
        res = offline_client.get(
            f"/provenance/signal/{rec['evidence_id']}?project={slug}"
        )
        assert res.status_code == 200, f"{rec['evidence_id']} unresolvable offline"
        assert res.json()["source_id"] == rec["evidence_id"]


def test_dashboard_static_assets_serve_offline(offline_client, no_network):
    """Serves the dashboard's files. Deliberately narrow: this asserts the
    assets are reachable, NOT that the rendered page shows real data. The JS
    is never executed by any test, and `loadFallbackData()` in web/app.js
    silently substitutes hardcoded numbers on any API failure -- see
    MILESTONES.md. Do not read a pass here as "the dashboard works offline".
    """
    for asset in ("/", "/app.js", "/style.css"):
        assert offline_client.get(asset).status_code == 200


def test_runtime_modules_do_not_import_network_libraries():
    """Structural backstop for rule 3/4: the offline tests above only prove
    the paths they exercise, but an unexercised branch could still dial out.
    Nothing under api/ or intelligence/ should import a network client at all.
    """
    banned = {
        "requests", "urllib.request", "urllib3", "httpx", "aiohttp",
        "socket", "http.client", "ftplib", "telnetlib", "smtplib",
    }
    offenders = []

    # rglob, not glob: a subpackage added later would silently drop out of
    # coverage otherwise.
    for path in [*(ROOT / "api").rglob("*.py"), *(ROOT / "intelligence").rglob("*.py")]:
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                # Both the module and each imported name: checking only
                # node.module missed `from urllib import request`, which is
                # the most natural spelling of the thing being banned.
                base = node.module or ""
                names = [base] + [f"{base}.{a.name}" if base else a.name
                                  for a in node.names]
            else:
                continue
            for name in names:
                if name in banned or any(name.startswith(f"{b}.") for b in banned):
                    offenders.append(f"{path.relative_to(ROOT)} imports {name}")

    assert not offenders, "runtime modules must stay offline: " + "; ".join(offenders)
