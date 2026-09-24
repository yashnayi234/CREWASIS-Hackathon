# CREWASIS Evidence Layer

Competitive analysis for small DTC businesses. A customer supplies their
brand and website; the system collects **real, public competitor data**,
analyses it, and produces **specific recommended actions with every number
traceable to the record it came from**.

The product's one distinguishing property is that it refuses to make things
up. Read [What keeps going wrong](#what-keeps-going-wrong) before changing
anything — that section is the most valuable thing in this repo for a new
team.

---

## Quick start

```bash
python -m venv .venv

# Windows
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m scripts.load_real_data_to_db
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m uvicorn api.main:app --port 8000

# macOS / Linux
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.load_real_data_to_db
.venv/bin/python -m pytest -q
.venv/bin/python -m uvicorn api.main:app --port 8000
```

Then open **http://127.0.0.1:8000**. Expect **455 passed, 4 skipped**.

Three projects ship with real collected data: `hostage-tape` (the original
hand-verified dataset), **`ridge-wallet` (the most complete generalized
example — start here)**, and `magic-spoon`.

---

## For teammates: running this on your own machine

Verified end to end on 2026-09-23 by cloning to a clean directory, building
a fresh virtualenv, installing from `requirements.txt`, running the suite,
and driving the dashboard. The notes below are what that test actually
surfaced, not what should happen in theory.

### Before anyone can clone: there is no remote

**This repo currently lives on one machine.** `git remote -v` is empty, so
there is nothing for a teammate to clone. Push it first:

```bash
git remote add origin "https://github.com/yashnayi234/CREWASIS-Hackathon"
git push -u origin main
```

The history contains no credentials — the LLM steps use a locally
logged-in Claude Code session rather than a stored key, and there is no
`.env` — so a private repo needs no scrubbing first.

### Do not skip the loader step

`*.db` is gitignored and no database is tracked, so **a fresh clone has no
database**. `connect()` self-creates the schema, so the app still starts —
but provenance lookups are empty and the suite reports:

```
454 passed, 5 skipped      <-- one MORE skip than expected
```

The extra skip prints its own fix: *"no production DB yet — run
scripts/load_real_data_to_db.py"*. Run it and you get **455 passed, 4
skipped**, matching everyone else. Nothing is broken in between; the
difference is just confusing if you are not expecting it.

### Windows vs macOS / Linux

Most commands in this repo's docs and history are written
`.venv/Scripts/python.exe`, which is **Windows-only**. On macOS or Linux
substitute `.venv/bin/python` throughout. Nothing else in the project is
platform-specific.

### What works immediately, and what needs more setup

| | |
|---|---|
| **Works on a fresh clone** | The whole dashboard, all three projects, recommendations, provenance click-through, and the full test suite. Every collected artefact is committed, so Ridge Wallet's evidence, drivers and recommendations are there without running any collection. |
| **Needs internet** | The `scripts/collect_*.py` collectors. No credentials required — they call public endpoints. |
| **Needs Claude Code** | Re-running `extract_drivers.py` or `generate_recommendations.py`. They default to `--backend cli`, which shells out to a locally logged-in Claude Code session (no API key, no metered spend). The metered `--backend api` alternative is **currently broken** — see TASKS.md item B1. |

You do not need Claude Code or internet access just to run and explore the
product — only to regenerate data.

---

## How the pipeline works

Four stages. Everything that touches the network lives in `scripts/`;
`api/` and `intelligence/` are **100% offline at request time**.

```
1. COLLECT   scripts/collect_shopify_signals.py    pricing + catalog
   (network) scripts/collect_reviews.py            review content
             scripts/collect_review_cadence.py     peer momentum

2. EXTRACT   scripts/extract_drivers.py            evidence -> causal drivers
   (LLM)     scripts/generate_recommendations.py   evidence -> candidate actions

3. SERVE     api/main.py                           reads files, never calls out
   (offline)

4. ANALYSE   intelligence/                         frozen Spec 10/11 formulas
   (offline)
```

Run the whole chain for one project:

```bash
P=ridge-wallet
./.venv/Scripts/python.exe -m scripts.collect_shopify_signals --project $P
./.venv/Scripts/python.exe -m scripts.collect_reviews         --project $P
./.venv/Scripts/python.exe -m scripts.collect_review_cadence  --project $P --save
./.venv/Scripts/python.exe -m scripts.extract_drivers         --project $P --save
./.venv/Scripts/python.exe -m scripts.generate_recommendations --project $P --save
```

The two LLM steps default to `--backend cli`, which uses a locally
logged-in Claude Code session — **no API key, no metered spend**. The
`--backend api` path exists but is **currently broken** (see TASKS.md).

---

## Current state

| Stage | Status |
|---|---|
| 1 — Intake GUI + project namespacing | Complete |
| 2 — Assisted peer discovery | Complete (human confirms; not autonomous) |
| 3 — Real-data collection | ~95% — TikTok/Instagram deliberately human-paced |
| 4 — Driver extraction + recommendations | ~90% — metered API path unexercised |
| 5 — Data-driven dashboard | Complete |
| 6 — Verification harness | ~75% — provenance traced for 4 fields, not all |

**455 tests passing, 4 skipped.** The 4 skips are legitimate: two projects
have no collected competitor posts.

### What genuinely works

A customer can be taken end to end: create a project, confirm competitors,
collect real pricing and review data from whichever platform each
competitor actually uses, extract causal drivers, and get ranked
recommended actions. Ridge Wallet produces three, ranked by how well each
is evidenced, each naming what competitors do and citing its sources.

### What does not work yet

- **No trend collection at all.** Recommendations are driven purely by
  competitor behaviour. `hostage-tape`'s trend records were hand-researched;
  no script reproduces them. This is the largest open product gap.
- **`magic-spoon` returns zero recommendations** — its peers have no
  `website_url`, so no competitor data was ever collected for it. Zero is
  the *honest* output, but it makes only one project demo-ready.
- **Nothing has been verified in a browser.** No Playwright here. The HTML
  and the data flowing into it are verified; pixels are not.

---

## The hard rules

Full text in **AGENTS.md**. The ones that will bite you:

1. **`api/contracts.py` is frozen.** One commit in its entire history.
2. **No imputed values.** Never substitute a plausible number for a missing
   one. "Unavailable" is a valid, expected output.
3. **No automated scraping** of logged-in platforms. Public APIs only.
4. **`api/` and `intelligence/` never touch the network at request time.**
   Enforced by `tests/test_verification_harness.py`.
5. **The Spec section 10/11 formulas are frozen.** You may change what is
   fed *into* them; you may not change the arithmetic.

`tests/conftest.py` fails the suite if any test mutates real data under
`data/`, `fixtures/`, `projects/` or `web/`. It exists because that
happened twice.

---

## What keeps going wrong

Every one of these shipped, was green in CI, and was caught by **code
review, not by tests**. Expect the same class of bug in whatever you add.

**Confident, specific, ungrounded text.** MILESTONES.md once cited four
commit hashes that did not exist. `index.html` shipped a fully-populated
fake dashboard (`+4.4%` lift, invented calibration assumptions) that
displayed whenever the API was down — *underneath a banner claiming nothing
was being shown*. Mouth-tape drivers rendered on a breakfast cereal when one
malformed field made the loader fall back to hardcoded Hostage Tape content.
Three dashboard strings asserted competitor momentum "on the focal theme"
for a peer with zero focal-theme observations.

**Imputed constants quietly deciding outcomes.** A hardcoded
`audience_relevance = 0.65` fallback flipped a recommendation's headline
number from −6.2% (red) to +0.2% (green). A `'85,000'` audience figure
displayed for every synthetic peer because the code read a field name that
does not exist on the contract.

**Selection bias mistaken for signal.** The review collector stored the
*highest-rated* reviews because that is the Judge.me API default. All three
of Ridge Wallet's review records contained zero negative sentiment. Driver
extraction then "found" no barriers — correctly reporting a corpus we had
biased ourselves.

**Causal claims from single non-deterministic samples.** Twice in one day a
result from one LLM run was reported as a demonstrated effect. Re-running
4× per arm showed the effect appeared equally in both. Use
`scripts/extraction_stability.py` before claiming an extraction result is
real — driver counts range 3–7 on identical input.

**Tests passing while production data was corrupted.** Every test run wrote
an `analysis_run` row into the production database for weeks. 191 tests were
green throughout.

The pattern: **the failure mode here is not code that crashes, it is code
that confidently says something untrue.** Tests do not catch that. Review
does.

---

## Where to look next

| Document | What it is |
|---|---|
| **TASKS.md** | The actionable list — open work, grouped and prioritised |
| **MILESTONES.md** | Decision log — what was built, why, and what was rejected |
| **AGENTS.md** | Hard rules and the multi-agent review workflow |
| `.claude/agents/*.md` | The code-reviewer / test-engineer / docs-committer personas |

The review workflow is not ceremony. Nearly every serious defect in this
project was found by a reviewer pass reading the diff, and several were
found *after* the same code had been declared finished.

---

## Evidence Audit / Recommendation Verification Agent

The optional agent audits **one existing saved recommendation**. Its goal is:
"Audit this recommendation and determine whether the evidence is sufficient to
act." It does not generate, rank, or replace recommendations. No dashboard,
contract, scoring formula, evidence, driver, velocity, simulation or recommendation
logic was changed to add it.

From the repository root on Windows:

```powershell
.\.venv\Scripts\python.exe -B -m scripts.evidence_audit_agent --project ridge-wallet --recommendation-index 1 --max-steps 4
```

On macOS/Linux use `.venv/bin/python`. `--recommendation-index` is a **1-based
position in the saved JSON**, not its position in the dashboard's sorted list.
The default Ridge target is its first saved recommendation: supplement the
premium-material story with durability/support messaging. The audit also examines
its rationale, competitor basis, and proposed mechanism. The exact saved object,
file location, index and SHA-256 content fingerprint are included in the report.

### Prerequisite and execution limits

A locally installed and authenticated **Claude CLI** is required for live planning.
The CLI's configured default model is used unless `--model` is supplied; applicable
account access/usage limits still apply. The planner gets a JSON snapshot and no
built-in tools or MCP servers. Its subprocess runs in an isolated temporary working
directory with settings/hooks and session persistence disabled. The flags follow
the [official Claude CLI reference](https://code.claude.com/docs/en/cli-reference).
Only the Python controller executes the allowlisted read-only audit tools.

The first step inspects saved data. Subsequent tool selection depends on the
previous findings: e.g. inspect a questionable catalog citation, check peer
coverage, or investigate missing comparable outcomes. This is not a fixed tool
sequence. Default budget: four investigations, including initial inspection;
`--max-steps` accepts 3, 4 or 5. It may stop early. There are at most as many planner
calls as the step budget. `--timeout` limits each call (90 seconds by default,
maximum 180). Tool errors, repeated identical investigations, malformed/ungrounded
planner responses, changing input files, and exhausted budgets without a final
assessment produce an explicitly **incomplete** audit. There is no canned-model
fallback. Missing Claude CLI produces a saved incomplete report and nonzero exit.

No network collection is performed by audit tools, and no original evidence or
database is written. Existing API/dashboard operation is unchanged and remains
offline. A saved audit can be read offline, but is a record of a past run, not a
new live agent run. Controlled planners used in tests are explicitly labeled as
tests; they are not evidence that live model access was verified.

### Claim-centric report and source traceability

Each unique run saves `agent_runs/<timestamp-and-unique-id>/audit.json` and
`audit.md`. The readable report is also printed. For each material claim it shows:

- Claim text and its exact motivating excerpt from the saved recommendation.
- Supporting and contradicting records, exact record excerpts, and explanations.
- Source traceability, coverage limitations, evidence gaps, and **Supported /
  Partially supported / Contradicted / Unverified** status.

The separate **Source Traceability Summary** shows inspected record count, URL
coverage, distinct identifiable sources, represented source types, unknown source
and capture dates, and stale-source count. Each record exposes platform, recorded
original URL (or **Missing original source URL**), URL scope, source date, capture
date, separately retained observation date, source type, known brand/competitor,
freshness, and claim-specific supporting/contradicting/mixed stance. Unassigned
records are shown as contextual/unassigned, not silently counted as support.

Metadata is read from explicit stored fields (and existing structured brand/platform
tags), not supplied by the model. `observed_at` does not establish publication or
capture date. Homepage URLs are never manufactured. Recorded URLs are **not
live-verified**, and an unspecified URL scope is not proof of item-level provenance.
Original URLs/namespaced upstream identifiers identify sources; internal evidence
IDs and platform names alone do not. Unidentified sources remain explicitly
unresolved. Multiple records with the same original URL count as one identifiable
source; independence is not implied. Competitor counts use known confirmed-peer
identities, exclude the focal brand, and can undercount unattributed aggregate text.

Freshness defaults to source publication age greater than **90 days**, an explicit
audit policy, not a scoring change. Use `--stale-days` to adjust it and `--as-of
YYYY-MM-DD` for a reproducible reference date. Unknown dates are never classified
as fresh; future source dates are flagged separately. A zero stale-source count
does not imply freshness when dates are missing.

Supporting/contradicting counts are distinct **saved evidence records**, not the
thousands of reviews mentioned in a summary. Mixed records may appear in both
counts, explicitly disclosed. Derived drivers and simulations never count as
independent evidence. The report includes total and supporting/contradicting
source and competitor counts, unresolved claims and limitations. Quote validation
checks textual grounding; semantic interpretation and completeness remain
model-assessed and should be reviewed before a consequential decision.

### Audit decision and Ridge demonstration

The final audit decision is separate from the existing scoring verdict:

- **Proceed:** materially supported, traceable, fresh evidence without unresolved
  coverage gaps. The controller blocks this when those checks fail.
- **Test first:** evidence supports a bounded experiment, but does not prove the
  predicted outcome. The report must identify the limitations.
- **Need more evidence:** important premises cannot be verified or the audit is
  incomplete.
- **Do not act yet:** grounded material counterevidence makes the target
  unjustified as written. Missing evidence alone is insufficient for this label.

A positive simulated lift alone cannot justify Proceed. The proposed next action
is verification or a bounded test, not a newly generated replacement recommendation.
The activity log preserves decision -> tool/inputs -> result -> next decision ->
final result, with planner identity, timestamps and input fingerprints.

For Ridge, show the claim cards and source summary first. Its current five saved
evidence records lack original-source URLs and explicit publication/capture dates;
their observation date is retained separately. A pricing claim also needs scrutiny:
the catalog record names Ridge Refresh Sets, while the saved rationale generalizes
to wallet price positioning. The agent must audit that distinction, not silently
repair the saved recommendation. The final verdict is not hardcoded.

### Audit from the dashboard

Restart the API server after installing this change, then reload the dashboard.
Select **Ridge Wallet** and **Real Market Data**, scroll to **Recommended Actions**,
and click **Audit this recommendation** on the first saved messaging recommendation.
The button also appears on the other saved Ridge recommendations. It is absent
from synthetic mode and other portfolios for this initial demo.

The panel shows a loading state, then the completed verdict, each material claim's
supporting/contradicting evidence and status, original-source traceability,
coverage limitations, missing evidence, a Source Traceability Summary, and the
proposed next action. Missing original URLs and unknown dates remain visible.
Recorded links are not live-verified. Full JSON/Markdown reports and the decision
activity log remain under `agent_runs/`; the CLI above remains available.

This opt-in action calls `POST /audits/recommendation?project=ridge-wallet` with
`recommendation_id` and `expected_fingerprint` from `GET /recommendations`.
The saved ID is assigned before ranking, and the fingerprint covers the raw saved
recommendation. A stale card is rejected rather than auditing a different target.
The handler reuses `AuditTools`, `ClaudePlanner`, `run_audit(max_steps=4)` and
`save_report`; it does not regenerate recommendations or change scoring.

Unlike the existing offline analysis reads, this explicit POST invokes the live
planner. The server must have Claude CLI installed, authenticated, on PATH and
able to access its configured model. Missing CLI/authentication/model access
returns an explicit error, never a fabricated completed verdict. Incomplete
investigations and invalid planner responses are also shown as errors; a valid
completed **Need more evidence** assessment is still rendered normally.

The demo permits one audit at a time per server process. Run one API worker for
this local workflow; the in-memory lock is not a distributed job queue. Ordinary
dashboard requests remain available while the audit runs. Browser timeout is
seven minutes, allowing for the existing planner's bounded calls. Changing
portfolio, dataset mode or refreshing discards late UI results, but does not
cancel a server audit already running. Its activity log is still saved.

API errors include 409 for a busy audit or changed input, 503 for unavailable
planner, 504 for planner timeout, 422 for an incomplete bounded investigation,
and 502 for invalid planner output/investigation failure. Errors expose a clear
message and, when a report was saved, its run ID. Open the dashboard from the same
origin as the API; cross-origin browser audit requests are rejected.

Verification: 22 isolated API tests and 14 Node-based dashboard tests pass.
A real-browser check exercised the missing-CLI error, loading state, and complete
claim/source-summary rendering using an explicitly labeled controlled test
planner. No successful live-model audit has been verified on this machine.
