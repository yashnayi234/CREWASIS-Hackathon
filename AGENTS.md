# Agent instructions — CREWASIS Evidence Layer, Engineer 1 (Evidence Acquisition)

Full spec: `CREWASIS_Evidence_Layer_Technical_Build_Spec_V2.docx` (OneDrive/Hackathon_Team_6).
This repo covers Engineer 1's side only: M1, M5, M6, M10, and the shared contract
in `api/contracts.py`. Engineer 2 (Decision Intelligence) owns M2/M3/M4/M7/M8 in
their own tree and consumes the JSON this side produces.

**Task board: `TASKS.md`. Milestone & Tracking Log: `MILESTONES.md`.** There is no live channel between different
agent tools working this repo (e.g. Antigravity's Agent Manager and a
Claude Code loop) — `TASKS.md` plus git commits is the coordination
layer, and `MILESTONES.md` is the executive tracking and handoff log. Check them before picking work, check off what you finish with a
one-line note, and don't take an item marked blocked-on-human-decision.

## Read this before you change anything: the four failure modes that actually happen here

*(Added 2026-09-22, handoff pass. This is not a lecture — every item below is a real
incident in this repo, with the commit that caused or caught it. The pattern worth
internalising is at the bottom: **almost none of these were caught by a failing test.**
They were caught by a reviewer reading output, or by someone checking `git status` after
a green run. Budget review time accordingly.)*

**1. Confident, specific, ungrounded text.** This is the dominant failure mode, and it is
dangerous precisely because the output *looks* rigorous.
- `MILESTONES.md` §3's first four rows cited commit hashes `561cf22`, `a0e1c0d`,
  `85f5e27`, `11804f3`. **None of them exist in this repo's history**, and the
  accompanying milestone-gate timestamps predated the repo's first commit. The events
  were real; the citations were invented under narrative pressure. Corrected in `4ab1144`.
- `web/index.html` shipped a **fully-populated fake Hostage Tape dashboard** in static
  markup (`+4.4%`, `[-7.3%, +16.0%]`, `Evidence: 90.5`, invented calibration peers
  `Liquid I.V., Whoop`). Deleting the *JavaScript* fallback in `b42da00` made this worse,
  not better: the fabricated numbers stayed on screen underneath a new banner reading
  "Nothing is displayed rather than showing placeholder numbers".
- A malformed `drivers.json` made `get_causal_drivers` fall back to hardcoded mouth-tape
  keyword matching, so a **breakfast cereal** rendered `DTC Pricing Resistance
  ($1.00/strip vs generic kinesiology tape)` at weight 0.9 — weighted from Magic Spoon's
  own real relevance values, so it looked sourced. Fixed in `b42da00`.
- `renderCausalDrivers` rendered `d.evidence_count || 2` as **"Evidence: 2 Signals"** — a
  count nothing had measured. Fixed in `b42da00`.
- Three dashboard strings asserted *"N of 3 peers show positive velocity **on the focal
  theme**"* for peers measured by a **theme-agnostic** review-cadence signal with zero
  focal-theme observations. The counter's meaning was changed without changing the
  sentence reporting it. Caught in review before shipping, `a4df09c`.

**2. An imputed constant silently deciding an outcome.** Hard rule 2 below is the rule;
these are what violating it costs.
- `calculate_simulation_inputs` falls back to `audience_relevance = 0.65` when no
  `demand_driver` is present. Under whole-corpus scoring that effectively never fired;
  action-scoped scoring (`87f14fc`) made it routine, and it **set the sign of a headline
  number** — ridge-wallet's single-citation candidate displayed **+0.2% in green**, where
  the same candidate with that term at 0 gives **−6.3% in red**.
- `renderCompetitorLandscape` read a field name that does not exist on
  `CompetitorObservation` (`audience_size` rather than `audience_size_observed_at_collection`),
  and because the guard tested truthiness rather than `undefined` it never threw — it
  silently rendered a hardcoded **`'85,000'`** for every synthetic peer on every run.
  Live for weeks, found in `e899ad0`.

**3. Tests passing while a write path polluted production data. Three separate times.**
`2148862`, `6486dea`, and `1bb89c1` each had a full green suite coexisting with live
writes into the real `data/evidence.db` or `data/competitor_posts.json`. In the
`1bb89c1` case, **191 tests were green** while every single run appended a
`run-rec-001-<timestamp>` row to production. `tests/conftest.py`'s pollution guard now
catches this class automatically — but note its two limits: it is **two-point**, so a
create-then-delete inside one session is invisible to it, and it **only runs under
pytest**, so an ad-hoc `TestClient` call from a REPL or a one-off script still writes
straight to production. A row was added to production exactly that way during a later pass.

**4. A causal claim read off a single non-deterministic sample.** This repo asserted that
de-biasing the review collector "brought the `barrier_driver` back", built a narrative on
a 2→2→1→1→0 drift, and filed a task item about it. A controlled A/B via
`scripts/extraction_stability.py` (`afcad3d`) then found `barrier_driver` present in
**4/4 runs in both arms, p = 1.00** — and driver counts ranging **3–7 on identical input
(sd 2.06)**. The drift was run-to-run variance. The collection defect was real; the causal
link was not. Retracted in `c9f011f`. Before filing a finding about LLM extraction
behaviour, run `scripts/extraction_stability.py` — it exists for this.

**The through-line.** In every case above, review caught it and tests did not. So:
- Never write a commit hash, timestamp, or test count you did not obtain from a command
  run in the same session. `git log -1 --format=%H`, `pytest -q`. Not memory, not inference.
- When you remove a fabrication, check what the removal *reveals*. A page whose markup
  already contains the answer does not go blank when you stop writing to it.
- "The tests pass" is a statement about the tests. Check `git status` and the pollution
  guard's output too.
- n=1 is not a finding. Say "observed once" or measure it.

## Hard rules (do not relax these to make something pass)

**(Update 2026-09-22, documentation-accuracy audit): several of these rules stopped being
honour-system rules as of `1bb89c1`.** A rule with a test behind it is a different kind of
rule from one that only lives in this file, so each is now annotated with what actually
enforces it. Every enforcement claim below was verified by running the named test.

1. **`api/contracts.py` is frozen.** It was built verbatim from spec section 6.
   Do not add, rename, or change the type of a field without the human stopping
   to re-confirm it with Engineer 2 in the same sitting — this is the #1 cause
   of Day-4 integration breaks per the spec itself. Adding a genuinely new field
   is a two-person decision, not a unilateral agent edit.
   *Still honour-system — no test guards the file itself.* But the rule is holding:
   `git log --oneline -- api/contracts.py` returns exactly one commit, `8bc853c`
   (the original scaffold), so the file has genuinely never been modified. Partial
   indirect cover comes from `tests/test_contracts.py` (spec worked examples) and
   `tests/test_dashboard_integration.py`, which asserts `api/contracts.py` still carries
   every field the dashboard renderers read.
2. **No imputed values.** If a metric can't be collected, leave it absent /
   null. Never fabricate a number to fill a gap (spec section 7).
   *Partly enforced.* `tests/test_verification_harness.py` traces four on-screen numbers
   back to raw sources: `relevance` and `engagement_rate` (`1bb89c1`, with
   `engagement_rate` re-derived from its own raw inputs, not merely echo-checked), and the
   driver panel's `evidence_count` and `weight` (`b42da00`, via persisted `evidence_ids`).
   `tests/test_dashboard_integration.py::test_index_html_ships_no_prepopulated_analysis_values`
   stops `web/index.html` from shipping fabricated values again.
   **Not covered**: the simulation outputs (`expected`, `range_80`, `downside`) and the
   four confidence components are on screen and still untraced (see `MILESTONES.md` §5
   item 3). Keep applying this rule by hand there.
3. **M6 collection stays manual-assisted, not automated scraping.** `api/collection.py`
   is a helper a human uses while hand-copying public post data — it computes
   `engagement_rate` and validates the record. Do not build a scraper/bot against
   Instagram/TikTok/etc.; the spec's own kill criteria assumes collection is
   manual and a platform blocking automated access is an expected risk, not a
   bug to route around.
   *Honour-system.* No test can distinguish a permitted public-JSON fetch from a
   prohibited social-platform scraper. Note the accepted narrower exception already in
   use under `scripts/`: public Shopify `/products.json` endpoints and the public
   Stamped.io / Judge.me / Loox review APIs. That exception is not a general green light.
4. **The demo must run fully offline.** No runtime code path in `api/` may
   require network access, an API key, or an external DB at demo time. Real
   collection can obviously use a browser; the *pipeline* may not.
   *Enforced (`1bb89c1`).* `tests/test_verification_harness.py` drives the full read path
   for every project holding real data with the network blocked at the socket layer
   (synchronous connects, every name-resolution entry point, UDP `sendto`, and asyncio's
   `create_connection`/`sock_connect`), and the blocker is self-checked with one
   parametrized case per patched entry point. `test_runtime_modules_do_not_import_network_libraries`
   is a structural AST backstop asserting nothing under `api/` or `intelligence/` imports a
   network library at all — re-verified by grep during this audit: zero such imports.
   **Not covered**: the dashboard JS is never executed by any test, and a subprocess
   shelling out to e.g. `curl` would not be caught.
5. **Formulas are frozen exactly as written in spec section 10.** In particular
   `engagement_rate = (likes + comments + shares) / audience_size_observed_at_collection`.
   Don't "improve" it — Engineer 2's velocity math depends on it matching bit-for-bit.
   *Enforced.* `tests/test_contracts.py` and `tests/test_collection.py` pin the spec's
   worked examples; `tests/test_verification_harness.py` re-derives every stored
   `engagement_rate` from its own raw inputs against this exact formula. The velocity
   median fix (`8be809c`) and the Monte Carlo `S`/`mu`/`sigma` chain (`64a419e`) each carry
   a regression test against the spec's worked numbers.

**Also now enforced by machine, and worth knowing before you write a test**: `tests/conftest.py`
(`1bb89c1`) SHA-256-snapshots every file under `data/`, `fixtures/`, `projects/` and `web/`
at session start and compares at session end, printing a `PRODUCTION DATA POLLUTION`
section and setting `session.exitstatus = 1` on any diff. It compares content rather than
`git status`, so it also catches writes to the gitignored `*.db` files. This repo had three
separate incidents of "tests green" coexisting with a live write into production data; that
class of bug is now caught automatically rather than by remembering to check `git status`.

## What "done" looks like for this module (run before every commit)

```
# Windows (this machine — use this one):
./.venv/Scripts/python.exe -m pytest -q

# POSIX equivalent:
source .venv/bin/activate && pytest -q
```

*(Update 2026-09-22, documentation-accuracy audit: this block previously gave only
`source .venv/bin/activate`, which does not exist in this checkout — the venv here is
`.venv/Scripts/`, and every recorded test run in `MILESTONES.md` since `27b9db8` was
actually done via `.venv/Scripts/python.exe`. Corrected so the documented command is the
one that works.)*

All tests must pass. `tests/test_contracts.py` encodes the exact worked examples
from spec section 6 — if one fails, the contract drifted from the document; fix
the code, not the test, unless the team re-agreed the contract together.

## Milestone gates (dates are fixed, from spec sections 15 and 17 — ~~today is
Day 1, Mon Sep 21, 2026~~)

*(Update 2026-09-22, documentation-accuracy audit: "today" has moved on — it is now
**Day 2, Tue Sep 22, 2026**. The gate dates below are fixed by the spec and are unchanged
and still correct; only the "today is" anchor was stale. Live gate status is tracked in
`MILESTONES.md` §1, not here: Gates 1–4 are HIT, Gate 5 (end-to-end provenance) is
materially closer but **not** met, Gate 6 is queued.)*

| When | Must be true | If not |
|---|---|---|
| Mon Sep 21, EOD | `fixtures/mock_input.json` + `fixtures/mock_competitors.json` exist, shape-valid (done — see below) | n/a |
| Tue Sep 22, EOD | A platform hasn't blocked/rate-limited collection | Substitute another public platform or peer, document the substitution |
| Wed Sep 23, morning | Every peer has reached 3 posts/window on the focal theme, OR is explicitly marked velocity-unavailable | Do not lower the threshold to force a number to appear |
| Wed Sep 23, EOD | Real collected data loads behind the same contract as the mocks | If not, demo stays on the mock dataset and the team says so plainly |
| Thu Sep 24 | Provenance survives end to end (every number on screen traces to a source_id/source_url) | — |
| Fri Sep 25 | No new features — fix and support only | — |

## Status as of this scaffold

- `api/contracts.py` — Pydantic models for Recommendation, Evidence, CompetitorObservation,
  DecisionOutput, ProvenanceRecord. Matches spec section 6 exactly.
- `api/intake.py` (M1), `api/peers.py` (M5), `api/collection.py` (M6),
  `api/evidence_store.py` (M10, SQLite: signals / competitor_posts / analysis_runs).
- `fixtures/mock_input.json`, `fixtures/mock_competitors.json` — shape-correct,
  values are placeholders. ~~**The recommendation, category, and peer set are not
  yet locked** (spec section 18, open decision #1)~~ — once they are, regenerate
  these fixtures with the real chosen example, don't hand-edit around it.
  **(Update 2026-09-22, documentation-accuracy audit: this was stale and directly
  contradicted the other two docs.** Spec §18 open decision #1 was resolved on 2026-09-21
  in commit `22ec076` — brand **Hostage Tape**, recommendation *"Test nasal-breathing
  recovery messaging"* (`rec-001`), peers **SomniFix**, **Dream Recovery**, **Solid8
  Sleep**. See `TASKS.md` §"Locked example (spec §18, open decision #1 — resolved
  2026-09-21)" and `MILESTONES.md` §3's first row. The fixtures were regenerated with the
  locked example as this bullet instructs; `fixtures/peer_config.json` now holds exactly
  those three peers, confirmed by reading the file.)
- 11/11 tests passing (`pytest -q`) — *accurate as the scaffold-time figure; commit
  `8bc853c`'s own message records the same 11/11. The current count is **455 passed, 4
  skipped**, confirmed by a fresh run on 2026-09-22; `MILESTONES.md`'s header is the
  line to keep current, not this historical snapshot.*
  **(Update 2026-09-22, handoff pass: this line said "287 passed, 4 skipped" and was
  stale by 168 tests — `a4df09c`'s count, carried forward through `af9525b`..`87f14fc`.
  Corrected to a figure from a run made in this session. This is the third place in the
  repo where a count described as "current" had gone stale; if you touch it, re-run
  `./.venv/Scripts/python.exe -m pytest -q` rather than copying a number.)*

## Suggested loop for Claude Code / Antigravity agents

Good Ralph-loop target: pick one unimplemented piece (e.g. a CLI for M6 data
entry, or a FastAPI endpoint wrapping M1), write/extend the test first from a
spec worked example, then loop `pytest -q` until green. Don't loop on anything
that touches `contracts.py` without flagging it to the human first.

## Multi-agent orchestration model (added 2026-09-21, post-hackathon build)

As the project moved past the locked-example hackathon build into the general
multi-product architecture (see `MILESTONES.md` section 6; the once-cited
`~/.claude/plans/parallel-kindling-bunny.md` **no longer exists** — the `~/.claude/plans/`
directory is absent entirely, checked 2026-09-22, so use `MILESTONES.md` §6 as the
authoritative 6-stage breakdown), a specialized subagent pipeline
was set up under `.claude/agents/`:

- **`code-reviewer`** — read-only security/efficiency/bug review. Run this on
  any non-trivial diff before it's committed. Tuned to this repo's specific
  failure history (fabricated-but-plausible generated content, type
  mismatches between fallback branches and their callers, test-DB pollution).
- **`test-engineer`** — writes/extends pytest coverage, always re-runs the
  full suite itself rather than trusting a prior claim of "passing."
- **`docs-committer`** — the last step: updates `TASKS.md`/`MILESTONES.md` and
  makes the commit, only after the above two have signed off. Never writes a
  commit hash, timestamp, or test count it hasn't personally verified with a
  command run in the same session — `MILESTONES.md`'s own history has one
  incident of fabricated commit-hash citations, and this role exists partly
  to make sure that doesn't happen again.

**Orchestrator role** (whichever agent/session is driving): implement or
delegate implementation, then route the result through code-reviewer and
test-engineer before docs-committer ever touches it. Don't skip straight to
committing because a change looks small.

**Known limitation**: `.claude/agents/*.md` files are read at session start,
not hot-reloaded mid-session. If `subagent_type: code-reviewer` (etc.) isn't
in the available-agents list, these roles still work via
`subagent_type: general-purpose` with a prompt that says "read
`.claude/agents/<role>.md` first, then follow it" as step one — same
specialization, just invoked differently depending on whether the current
session started after these files existed.
