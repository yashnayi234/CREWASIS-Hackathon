# Task board — Engineer 1 (Evidence Acquisition)

## Evidence Audit dashboard integration — 2026-09-24

- [x] Add an opt-in audit button to saved Ridge Wallet recommendation cards in
  real mode, with loading/error states and a claim-centric inline audit panel.
- [x] Add `POST /audits/recommendation`, reusing the existing audit controller,
  planner and log writer. Check saved ID/fingerprint before running; cap at four
  steps and prevent overlapping audits within one API process.
- [x] Show source traceability and missing original URLs explicitly. Ignore late
  responses after portfolio/mode/refresh changes. Reject incomplete reports as
  errors without displaying fallback verdicts. Keep the CLI fallback intact.
- [x] Verify **36 new tests pass** (22 API, 14 dashboard interaction/render tests),
  and review integration without changing agent, scoring or recommendation logic.
- [x] Real-browser verification: actual missing-Claude-CLI error; loading and
  complete report layout with an explicitly labeled controlled test planner.
- [x] Final full-suite run in the separate copy: **563 passed, 4 skipped**, no
  assertion failures, but **exit 1** from the same pre-existing Windows project
  cleanup/pollution guard issue documented below. This is not a clean full suite.
- [ ] Successful live-model audit remains unverified until Claude CLI is
  installed/authenticated and model access is available. No test result is
  represented as a live assessment.

Only `api/main.py`, `web/app.js`, `web/style.css`, two new test files and these
three documentation files change in this integration. The existing offline
dashboard paths remain offline; the user-approved audit POST is opt-in and live.

## Evidence Audit Agent — 2026-09-24 implementation

- [x] Add a bounded, claim-centric audit of a saved recommendation in
  `scripts/evidence_audit_agent.py` and read-only adapters in
  `scripts/evidence_audit_tools.py`. Default Ridge target is saved recommendation
  index 1. The planner chooses investigations from previous results; 3–5 step
  cap, early stopping, explicit incomplete reports, unique JSON/Markdown logs.
- [x] Expose each material claim's support, counterevidence, traceability,
  limitations and status, plus a separate Source Traceability Summary. Unknown
  URLs/dates remain explicit; counts are derived from saved records. Reconcile
  upstream-ID/URL aliases and case-insensitive confirmed competitor names.
- [x] Add audit tests and verify Ridge score parity without database writes.
  Latest full-suite run in a separate working copy: **527 passed, 4 skipped**,
  but **exit 1** from the existing production-data pollution guard. This is NOT
  a clean suite result. All 72 new audit tests passed; no assertion failures.
- [ ] Resolve the **pre-existing Windows test cleanup failure**, separately from
  this feature: `tests/test_project_endpoints.py` leaves three temporary
  brand/cereal/beverage project DB directories when cleanup cannot remove open
  SQLite files. Baseline rerun with BOTH new audit test modules excluded reproduced
  it: **455 passed, 4 skipped**, exit 1 from the same guard. Existing tests and
  application logic were not edited to hide this finding. Only the working copy
  was used for these full-suite runs; no generated test project is copied back.
- [ ] Verify a live planner run after Claude CLI is installed/authenticated.
  CLI is currently absent from PATH and the usual local install locations. The
  missing-CLI run was exercised and saved as **incomplete**, not a successful
  audit. Controlled test planners establish branching/validation behavior only.

Existing dashboard, frozen contracts/formulas, collected datasets, and generated
recommendations are unchanged by this addition. No commit was made.

---

# OPEN WORK — the single authoritative list (reconciled 2026-09-22, handoff pass)

**This section is the one place open work is tracked.** `MILESTONES.md` §5 used to carry a
second, partly-overlapping list of 8 items; it now points here and keeps only a strategic
summary. If you add an item, add it here.

**Why TASKS.md owns it**: `MILESTONES.md` is an executive/handoff narrative organised by
*what happened*, and its §5 items were written as roadmap prose, not as work you can pick
up. This file is a board organised by *what to do next*, `AGENTS.md` already names it as
the place to check before picking work, and `docs-committer.md` already instructs agents to
check items off here. One list, in the file the process already points at.

**State at handoff** (all figures from commands run in this session, not carried forward):
- `./.venv/Scripts/python.exe -m pytest -q` → **455 passed, 4 skipped**, exit 0.
  The 4 skips are legitimate (ridge-wallet and magic-spoon have zero collected competitor
  posts, so two per-project observation tests skip for each).
- `HEAD` = `41a7786`. Gates 1–4 HIT, Gate 5 **not met**, Gate 6 queued (`MILESTONES.md` §1).
- Multi-product GUI stages 1, 2, 3, 5 complete; stage 4 live-demonstrated on the free CLI
  backend only; stage 6 partially closed. See `MILESTONES.md` §6.

**Size key**: **S** ≈ under half a day · **M** ≈ half a day to two days · **L** ≈ multi-day
· **?** = cannot be sized until a human decides something.

---

## A. Product gaps blocking customer value

- [ ] **A1 — No trend collection exists at all. Recommendations are competitor-behaviour
      driven only, never trend-driven. (L)** *(opened 2026-09-22, handoff pass)*
      **What is missing.** `ridge-wallet` and `magic-spoon` have **zero** trend-source
      evidence records — verified this session by reading every `source` field in
      `projects/*/data/evidence.json`: ridge-wallet is `shopify_catalog_audit`,
      `trustpilot`, `review_platform_audit` ×3; magic-spoon is `trustpilot`,
      `hip2keto_review`, `thequalityedit_review`. Only `hostage-tape` has any
      (`data/evidence.json`'s `ev-real-001` `google_trends` and `ev-real-006`
      `exploding_topics`), and **those two were hand-researched by an agent — no script in
      `scripts/` reproduces them** (verified: `grep -l 'google_trends\|exploding_topics'
      scripts/*.py` returns nothing). So a new customer project can never get one.
      **Why it matters.** Every recommendation the product generates is grounded in what
      competitors are doing and what their reviewers say. Nothing in the pipeline observes
      whether the *category* is moving. `ev-real-001`'s Google Trends plateau is exactly
      the kind of signal that should contradict a "the moment is now" recommendation, and
      for two of three projects it does not exist.
      **Where.** New collector under `scripts/`, following the `collect_reviews.py` /
      `collect_review_cadence.py` convention (per-project, writes into that project's own
      `data/evidence.json`, hostage-tape's path untouched). Feeds `intelligence/drivers.py`
      via the existing extraction step, which already has `category_tailward` /
      `category_headwind` types waiting for it.
      **Constraint for whoever picks this up — read before designing.** Google Trends has
      **no free official API**, and scraping it would break `AGENTS.md` rule 3. Exploding
      Topics is paid. Do not route around either. **The viable path is to aggregate the
      dated reviews this repo already collects into a category-demand proxy** —
      `scripts/collect_review_cadence.py` already establishes both the mechanism (dated
      reviews off the Stamped.io / Judge.me APIs) and the honesty convention (every `basis`
      string states what the signal is not). Label the output **explicitly as a
      category-demand proxy, not search-interest data**, in `Evidence.content` and in
      anything the dashboard renders. Note the existing sampling problem in B7/B8 applies
      here too, and the two should be designed together.

- [ ] **A2 — `magic-spoon` returns zero recommendations, because none of its three peers
      has a `website_url`. Small data fix, disproportionate demo impact. (S)**
      *(opened 2026-09-22, handoff pass)*
      **What is broken.** Verified this session: `projects/magic-spoon/fixtures/peer_config.json`
      has `website_url: null` for all three peers (Three Wishes, Catalina Crunch,
      OffLimits), where `projects/ridge-wallet/fixtures/peer_config.json` has
      `ekster.com` / `trayvax.com` / `dangoproducts.com`. With no storefronts,
      `collect_shopify_signals.py` and `collect_reviews.py` have nothing to fetch, so
      magic-spoon has no competitor pricing, no competitor review content and no cadence
      file — and `projects/magic-spoon/data/recommendations.json` contains
      `"recommendations": []`.
      **Why it matters.** Magic Spoon is one of only three real projects and the only
      non-wallet, non-mouth-tape one, i.e. the one that demonstrates the product is not
      category-specific. It currently renders an empty Recommended Actions panel. Ridge
      Wallet with the same pipeline produces 3 ranked candidates citing 4 / 2 / 1 real
      records.
      **Where.** Add the three real `website_url`s to
      `projects/magic-spoon/fixtures/peer_config.json` (or via `POST /peers?project=magic-spoon`,
      which is the demonstrated path), then re-run `scripts/collect_shopify_signals.py`,
      `scripts/collect_reviews.py`, `scripts/extract_drivers.py` and
      `scripts/generate_recommendations.py` for the project.
      **Known obstacle, not a blocker**: magic-spoon's own storefront runs Okendo, for
      which no generic review extractor exists (`9925bd3` skipped it honestly). Its peers
      may or may not. If a peer is also Okendo, the collector will skip it with a log line
      — that is correct behaviour, and partial coverage still beats zero. Do **not** invent
      URLs; confirm each one.

- [ ] **A3 — Gate 5 is not met: the simulation outputs and the four confidence components
      are rendered on screen and are still untraced. (M)**
      *(carried over from `MILESTONES.md` §5 item 3, opened `1bb89c1`, narrowed `b42da00`)*
      **What is missing.** `tests/test_verification_harness.py` traces four on-screen
      numbers to raw sources: `relevance` and `engagement_rate` (`1bb89c1`, the latter
      re-derived from its own raw inputs, not merely echo-checked), plus the driver panel's
      `evidence_count` and `weight` (`b42da00`, via persisted `evidence_ids`). **Not
      traced**: `simulation.expected`, `simulation.range_80`, `simulation.downside`, and
      the four confidence components.
      **Why it matters.** This is the whole of the remaining Gate 5 (Thu Sep 24) work, and
      `AGENTS.md`'s "every number on screen traces to a `source_id`/`source_url`" bar is
      the product's central promise. The old blocker ("the data does not exist to trace
      with") is gone as of `b42da00`.
      **Where.** `tests/test_verification_harness.py`; re-derive the Monte Carlo and §11
      confidence math from its inputs inside the harness rather than asserting the DB
      echoes the JSON. `intelligence/simulation.py` is seed-pinned (seed=42, 10,000
      iterations) and deterministic, so this is tractable.

## B. Correctness / honesty bugs

- [ ] **B1 — `--backend api` is offered by argparse but crashes, and its injected-client
      path can never work as written. (S)** *(opened 2026-09-22, `70d6075`)*
      Detail below under "Ready to work now". Verified again this session:
      `scripts/generate_recommendations.py:222` does `DEFAULT_MODEL_BY_BACKEND[backend]`
      *before* the `else: raise ValueError` at :236, so an unknown backend gets a bare
      `KeyError`; and :229-230 calls `client.messages.create(...)` with **no tool
      definition** while :239 filters the response for `tool_use` blocks, which therefore
      never appear. Either pass and force the tool schema (matching `extract_drivers.py`),
      or drop `api` from the argparse choices. Distinguish this from D3: **this one is
      verified broken**, D3 is merely unexercised.

- [ ] **B2 — The zero-recommendation explanation is a frontend constant, not a derived
      one. (S–M)** *(opened 2026-09-22, `87f14fc`)*
      `web/app.js`'s empty-state sentence is hardcoded and would render the same confident
      diagnosis for a project whose candidates were all generated and then **rejected as
      hallucinated** — the opposite problem with the opposite fix. The generator already
      writes `rejected_or_adjusted` into `recommendations.json` (confirmed present as a
      top-level key in both projects' files this session); surface it and derive the
      sentence. Directly coupled to A2: fixing A2 changes which sentence is true.

- [ ] **B3 — `category_headwind` changes no number anywhere. (M, plus E2's decision)**
      *(opened 2026-09-22, `f5c1557`)*
      `calculate_simulation_inputs` derives `audience_relevance` from `demand_driver`
      weights only (`intelligence/simulation.py:64`, re-verified this session by grep —
      the explanatory comment block above it starts at :55). `barrier_driver` and
      `category_headwind` feed no
      simulation input at all, so retyping a barrier as a demand driver *raises* a
      confidence input while the reverse lowers nothing. Whether negative drivers should
      enter the simulation is E2, a human call; the code work once decided is M.

- [ ] **B4 — Ties in `max(risks, key=weight)` make the "highest value unresolved question"
      flip between runs. (S)** *(opened 2026-09-22, `f5c1557`)*
      Every review evidence record is written with a hardcoded `relevance=0.85` and driver
      `weight` is the mean `relevance` of cited records, so equal weights are the normal
      case. Ridge Wallet has a `barrier_driver` and a `category_headwind` both at 0.85
      right now. Needs a deterministic tiebreak; the hardcoded 0.85 is the deeper problem.

- [ ] **B5 — `max_plausible_lift` is threaded into `synthesize_confidence` but not
      `run_monte_carlo_simulation`. (S, near-trivial)** *(opened 2026-09-22, `87f14fc`)*
      Re-verified this session at `intelligence/recommendations.py:162-168`: the simulation
      call takes `inputs`/`evidence_list`/`iterations`/`seed` and no ceiling, while
      `synthesize_confidence` on the next line takes `max_plausible_lift=max_plausible_lift`.
      No effect today (both default to `DEFAULT_MAX_PLAUSIBLE_LIFT`), which is exactly why
      it should be fixed before someone passes a non-default and gets a confidence score
      and a distribution computed against two different ceilings with nothing failing.

- [ ] **B6 — `web/app.js` duplicates the driver polarity taxonomy with no shared source of
      truth and no test. (S)** *(opened 2026-09-22, `f5c1557`)*
      The latent bug points at *positive* types: the JS is an allowlist, so the next
      positive type added on the Python side silently renders as a RISK FACTOR.
      Minimum fix: a test asserting the JS positive set equals
      `VALID_DRIVER_TYPES - NEGATIVE_DRIVER_TYPES`.

- [ ] **B7 / B8 — Judge.me sampling: one root cause, two symptoms, fix them together. (M)**
      *(opened 2026-09-22, `af9525b` and `a4df09c`)*
      `scripts/collect_reviews.py` samples the store's **first listed product only**
      (`/products.json?limit=1`, re-verified this session at
      `scripts/collect_reviews.py:610-625`) and concluded Ekster's customers are 86%
      delighted; `scripts/collect_review_cadence.py` samples **5 arbitrary SKUs** of an
      18,628-review store and concluded Ekster is unmeasurable — which is what made Ridge
      Wallet's `competitive_support` denominator 1 and its headline **100%** a one-peer
      artifact. Fix: sample across many more SKUs weighted by review count, or find a
      store-wide Judge.me endpoint. The `low → moderate` verdict flip is robust down to
      0.5; the "100%" is not.

## C. Robustness / edge cases

- [ ] **C1 — Three smaller grounding/robustness gaps in `generate_recommendations.py`. (S)**
      *(opened 2026-09-22, `70d6075`)* Un-deduped hallucination log; silent
      `MAX_RECOMMENDATIONS` truncation; bare `KeyError` where the sibling raises
      `ValueError`. Detail below. (c) is the same line as B1's first half — fix once.

- [ ] **C2 — `scripts/extraction_stability.py` invites the over-reading it exists to
      prevent. (S)** *(opened 2026-09-22, `afcad3d`)* Prints bare percentages, so
      `--runs 1` prints "100%" with no `n/N`; renders a literal `None` row for an untyped
      driver; `driver_count.mean` is int-or-float depending on input.

- [ ] **C3 — Three remaining `onclick="app.showProvenance('${...}')"` interpolation sites.
      (S)** *(opened 2026-09-22, `e899ad0`; driver site fixed in `b42da00`)*
      Re-located this session — the three interpolated sites are `web/app.js:987`
      (`${meta.provenanceKey}`, **not** escaped at all), `:1300` and `:1469` (both
      `${this.escapeHtml(ev.evidence_id)}`). HTML entity-decodes attribute values before
      the handler body is parsed as JS, so `escapeHtml`'s `&#039;` becomes a literal quote
      and a value containing an apostrophe produces a `SyntaxError` and a silently dead
      click. Low exploitability (local offline dashboard; `"`/`<`/`>` remain escaped).
      Fix: `data-` attributes plus one delegated listener, matching the driver site.

- [ ] **C4 — Put the full VoC text in the provenance modal.** Folded into D1 — the same
      change, and it should be made once a browser can confirm it.

## D. Verification gaps

- [ ] **D1 — `.voc-card { max-height: 22rem }` may clip the non-causality caveat and the
      only affordance saying the full record is one click away. NEEDS A REAL BROWSER. (S
      to fix, blocked on D2)** *(opened 2026-09-22, `87f14fc`)*
      Confirmed present this session at `web/style.css:1357-1358`. The 7-line
      `-webkit-line-clamp` on `.voc-quote-text` (`web/style.css:1349-1350`) does solve the
      row-stretch problem it was added for; the **card** cap is the risk, and the element
      that goes first is `.voc-strategic-hook`, which carries the non-causality caveat.
      `overflow: hidden` gives no cue anything was cut. Check at 1280px and 1440px; if
      confirmed, **drop the card cap entirely** rather than raising it to a number that
      will be wrong for the next record length.

- [ ] **D2 — Nothing in `web/` has ever been seen rendered by an automated check. (M)**
      *(carried over from `MILESTONES.md` §5 item 5)* No Playwright or browser stack is
      installed here; verification has been a Node VM with a stubbed DOM plus static CSS
      reading. This blocks D1 and C4, and it is why the dashboard JS is the one part of
      the system no test executes. Installing a browser stack is the enabling work.

- [ ] **D3 — `scripts/extract_drivers.py --backend api` has never been run against the
      real Anthropic API. (?, blocked on a funded key)**
      *(carried over from `MILESTONES.md` §5 item 2)* The free `--backend cli` path is
      live-demonstrated twice end to end; `api` is verified only against an injectable fake
      client because no funded `ANTHROPIC_API_KEY` exists in this environment. Unexercised,
      **not** known-broken — unlike B1.

- [ ] **D4 — Stale docstring in `tests/test_dashboard_integration.py`. (S, one line)**
      *(opened 2026-09-22)* **Line corrected 2026-09-22, handoff pass: it is line 372, not
      "around 361" as this item previously said** (verified by grep this session). It still
      documents `renderCompetitorLandscape`'s synthetic branch as "currently always falls
      back to a hardcoded '85,000'". `e899ad0` fixed that — the fallback is now
      `'audience size not recorded'` (`web/app.js:1114`). The assertion is fine and nothing
      is failing; the comment describes a rule 2 violation as if it were still live.

## E. Decisions only a human can make

- [ ] **E1 — Should Opportunity `stage` be computed from real evidence, or kept as a
      stated hypothesis?** *(carried over from `MILESTONES.md` §5 item 1)*
      `synthesize_opportunity` (M4) echoes `recommendation.signal.trend_stage` unchanged
      rather than computing stage from durability/momentum/saturation as spec §10 requires,
      so real evidence never influences the displayed stage. Directly related: the input
      says `"accelerating"` while `ev-real-001` (Google Trends plateau) and `ev-real-005`
      (peer dormancy) say otherwise. Decide which, then the code work is M. **Coupled to
      A1**: computing stage honestly needs a trend signal, which does not exist yet.

- [ ] **E2 — Should negative drivers enter the simulation, and how?** See B3. This is a
      modelling call against spec §10, possibly needing spec interpretation.

- [ ] **E3 — Live re-extraction keeps retyping barriers as demand drivers, always in the
      flattering direction. Accept, or pin polarity harder in the prompt?**
      *(opened 2026-09-22, `b42da00`; detail below)* Magic Spoon's `ev-real-002` — "High
      per-box price premium raises the stakes of a first purchase", which reads as a price
      barrier — came back typed `demand_driver` and moved `audience_relevance` 0.82 → 0.85,
      `expected` −0.056 → −0.053, `opportunity_confidence` 59.8 → 61.0. No verdict moved.
      **Read this together with the retraction**: the *related* claim that de-biasing
      caused Ridge Wallet's `barrier_driver` drift was measured and withdrawn (`afcad3d`,
      4/4 in both arms, p = 1.00), so do not treat "always in the flattering direction" as
      established — it is an unmeasured impression across a handful of runs.
      `scripts/extraction_stability.py` exists to settle it; run it before deciding.
      Ridge Wallet also cites `ev-real-002` from two opposite-polarity drivers, and its
      `ev-real-001` (Shopify pricing audit) is cited by no driver at all — both verified
      this session by reading `projects/ridge-wallet/data/drivers.json`.

- [ ] **E4 — Migrate Hostage Tape off keyword-matched drivers onto the `drivers.json`
      path?** *(carried over from `MILESTONES.md` §5 item 2)* Deliberately left alone so
      far so its verified output cannot move. Someone has to decide whether the flagship
      example keeps a different code path from every other project forever.

- [ ] **E5 — Confirm what the real Engineer 2 teammate is building independently, and
      reconcile with `intelligence/` before this goes near a demo.**
      *(carried over from `MILESTONES.md` §5 item 8; standing question, unresolved since
      `980605b`)* `intelligence/` is Engineer 2's scope per `AGENTS.md`, built in this repo
      anyway. `TASKS.md` §"Explicitly not this repo's job" also says `web/` is Engineer 2's
      per spec §5, and a dashboard was built here too. Both may be fine; nobody has checked.

- [ ] **E6 — The documented subagent pipeline and the practised one disagree about the
      test-engineer step.** Detail below under "Blocked on a human decision". Two coherent
      options are written out there; picking one is the point.

- [ ] **E7 — Accept the standing HTTP review-API collectors as how collection is done, or
      rein them in.** Detail below (item under `9234294`). `scripts/collect_reviews.py` and
      `collect_review_cadence.py` make automated HTTP calls with a spoofed browser
      User-Agent against Stamped.io / Judge.me / Loox and regex-parse raw HTML. `AGENTS.md`
      rule 3 already records a narrow accepted exception for public Shopify/review APIs and
      says it "is not a general green light" — this needs the call made explicitly rather
      than by accretion. Related: `ev-real-003`/`004`/`011` carry verbatim **named**
      reviewer quotes ("Justin D.", "Jan Bond"); public content, but worth a glance before
      any lands in a pitch deck.

- [ ] **E8 — Adopt "concurrent passes must not mutate shared source" as a process rule.**
      *(opened 2026-09-22, process note, not a code defect)* A `test-engineer` and a
      `code-reviewer` ran concurrently; the test-engineer backed up `api/main.py` for
      mutation testing and its restore reverted edits made in the intervening window.
      Nothing was lost only because the mutating agent happened to notice. Checked this
      session: **the rule is still not written down anywhere** — `grep -n
      "concurrent\|worktree\|exclusiv" .claude/agents/*.md` returns nothing. Add it to
      `.claude/agents/test-engineer.md` alongside the two pollution-guard limits already
      recorded there: a pass that must mutate a file to test it works in a copy or a
      worktree, or runs exclusively.

## Closed during this reconciliation pass (2026-09-22)

- [x] **`intelligence/recommendations.py`'s docstring still carries the pre-review framing
      and the disproved "collect more evidence" advice** — **CLOSED, fixed in `41a7786`.**
      Verified with `git show 41a7786 -- intelligence/recommendations.py`: the docstring
      now names all four re-scoped §10 terms, describes the module as "an ACTION-SCOPED
      VARIANT of the section 10/11 pipeline that reuses the frozen arithmetic", and the
      "collect more evidence" sentence is gone. Comment-only, no behaviour change.
      Original entry preserved below under "Ready to work now", struck through.
- [x] **"Real collection status as of 2026-09-21 evening, needs a call"** — **CLOSED, the
      call was made and recorded.** The item's own point 3 states the decision ("maintain
      velocity as explicitly unavailable for real data rather than imputing dates or
      lowering thresholds"), and `MILESTONES.md` §1 Gate 3 records it as **HIT / COMPLETE**
      on that exact basis. Points 1, 2 and 4 are findings, not open questions. Preserved
      below for its collection-methodology detail, which is still the best record of it.

---

- [x] **The recommendation was an INPUT, not an output — the product could not tell a
      customer what to do. Closed by generate-then-validate (2026-09-22, `70d6075`,
      `87f14fc`).**
      **The structural finding.** The reported symptom was "the dashboard gives no
      actionable recommendations". The cause was not a missing panel. A project's
      `fixtures/mock_input.json` carried a **hand-written `action`**, and the whole
      analysis stack — drivers, Monte Carlo, confidence, verdict — existed to judge
      that one pre-supplied hypothesis. Nothing generated a recommendation, and
      nothing anywhere reads the action's wording. A project scaffolded with no
      recommendation text got the placeholder `"Evaluate growth opportunities for
      {brand}"` (`api/projects.py:80`, `api/main.py:147`), so for a brand-new customer
      the simulation ran against a sentence that is not a testable action. The
      "Actionable 30-Day Growth Execution Plan" panel was hardcoded for Hostage Tape
      and printed "Not yet generated" for everyone else.
      **What shipped.** `scripts/generate_recommendations.py` (`70d6075`) proposes
      concrete testable actions from a project's real evidence + drivers + peers, each
      with `competitor_basis`, `mechanism` and cited `evidence_ids`; grounding is the
      same contract as `extract_drivers.py` (hallucinated citations dropped,
      zero-citation candidates dropped, `evidence_count`/`confidence_basis` computed
      locally from real `relevance`, citations deduped). `intelligence/recommendations.py`
      (`87f14fc`) scores each candidate against ONLY the evidence it cites;
      `GET /recommendations` scores at request time and ranks; `web/app.js` renders it.
      Live via the free `cli` backend: ridge-wallet 3 candidates citing 4/2/1 records,
      magic-spoon 0 (its peers have no `website_url`, so there is nothing to ground an
      action in — an empty list, not a padded one).
      **Measured, re-derived in-process during the docs pass rather than read off the
      server**: expected lift **+0.057 / +0.034 / +0.002** for the 4- / 2- / 1-citation
      candidates, a 28× spread where whole-corpus scoring gave all three the same
      number.
      **The spec judgement, as corrected — do not re-state the original claim.** A
      `code-reviewer` pass ruled this is **not** a rule 5 violation: no formula was
      edited, `intelligence/simulation.py` and `intelligence/drivers.py` are
      unmodified, `tests/test_contracts.py`'s worked examples still pass. But it is
      **not "one term narrowed"** as first described — it re-scopes **four** §10 terms:
      `evidence_strength` and `audience_relevance` (intended) plus **`analog_count` and
      `driver_durability`, which came along silently and had not been reasoned about**.
      `competitive_support` is deliberately not scoped. Correct description: **"an
      action-scoped variant of the §10/11 pipeline that reuses the frozen arithmetic"**.
      **Six review fixes, two of which were the product saying something untrue.**
      (1) **An imputed constant was setting the SIGN of a headline number**:
      `calculate_simulation_inputs` falls back to `audience_relevance = 0.65` with no
      `demand_driver` present; that effectively never fired under whole-corpus scoring
      and fires routinely under action scoping. The single-citation candidate showed
      **+0.2% in green**; with that term at 0 the same candidate gives **−6.3% in red**
      (re-derived this session; the reviewer reported −6.2%). The shared fallback was
      NOT changed — project-level scoring uses it — but `score_action` returns
      `imputed_inputs` and both API and UI flag that card.
      (3) **The scoring note blamed the wrong constraint**: it said citation count was
      the cap and advised collecting more evidence. The real ceiling is
      `analog_count = 0`, which holds `outcome_certainty` at **40.0 for every action**
      (confirmed for all three ridge-wallet candidates) — so no action there can exceed
      a "moderate" verdict however much review evidence is collected. The old advice
      would have had a customer spend money on evidence that cannot move the number.
      `_scoring_note()` now computes the binding constraint per project.
      (2) Generation-time `evidence_ids`/`evidence_count` were splatted beside
      live-computed scores; now overwritten with what was actually scored, plus a new
      `evidence_missing` list in the UI. (4) Malformed `recommendations.json` returned a
      raw `KeyError`/`TypeError` 500, now a clean 400. (5) In mock mode the UI accused
      its own recommendations of citing nonexistent evidence — in a product sold on
      provenance — when the cause was an empty mock corpus; now distinguished.
      (6) `r.get("expected_lift") or -99` treated an exact `0.0` lift as missing,
      sorting a break-even action below a clearly negative one.
      **95 new tests** (360 → 455, per-file counts confirmed with `--collect-only`:
      31 / 49 / 15). Full suite **455 passed, 4 skipped**, exit 0, fresh run on the
      complete tree. `git diff -- api/contracts.py` empty; `intelligence/` gained no
      network import. One of the test-engineer's tests was rewritten in this pass
      because it pinned the *wrong* scoring-note text ("min(1, n/10)", "collect more
      evidence"); it now branches on `analog_count` and asserts the note does **not**
      give that advice when `outcome_analog` records are absent.
      **Follow-ups are open below, under "Ready to work now".**

- [x] **The review collector was applying positive selection -- and the claim that
      this explains the vanishing `barrier_driver` is RETRACTED (2026-09-22,
      `af9525b`, `f5c1557`, `65a3eb2`, `afcad3d`).**
      **Two findings. Do not merge them into one sentence.**
      **(A) Measured, and the reason the work happened.** `barrier_driver` counts
      went 2 -> 2 -> 1 -> 1 -> 0 across successive extraction runs, always in the
      flattering direction. The working hypothesis was LLM bias. It was not that:
      three direct measurements show the extractor was being *fed* a filtered
      corpus. (1) Judge.me's `reviews_for_widget` defaults to
      `sort_key: highest_rating` and `scripts/collect_reviews.py` never overrode
      it -- on ekster.com the default returned `{5-star: 30}`, forcing
      chronological returns `{5: 18, 4: 5, 3: 7}`. (2) Stamped.io returned **240
      consecutive 5-star reviews across 8 pages** for a store reporting an average
      of exactly 5.0; its negative reviews are not public at all, so there is no
      sampling fix for it, only disclosure. (3) All three of ridge-wallet's review
      evidence records contained **zero** negative-sentiment terms.
      **(B) Retracted.** This repo had claimed the drift was *caused* by that bias
      and that de-biasing "brought the barrier driver back". A controlled A/B via
      the new stability harness (4 runs per arm) found **`barrier_driver` in 4/4
      runs in BOTH arms, p = 1.00**. Barriers were always recoverable from the
      unchanged Trustpilot record; the "0 barriers" observation filed against
      `a4df09c` was **run-to-run variance**. The collection defect is real and
      worth fixing on its own terms; the causal link from it to the drift is not
      supported. Note `af9525b`'s own commit message overstates this and is
      corrected in `MILESTONES.md` §3's last row.
      **What shipped.** Block 1 (`af9525b`): chronological ordering pinned,
      `_spread_across_ratings()` takes one quote per rating band **worst-first**
      instead of the first N off a positively-ordered feed, quotes carry their
      rating, and `_sampling_disclosure()` states the sampling frame, the
      published-review distribution from the platform's own histogram, per-band
      sample counts and a mean comparison. Block 2 (`f5c1557`): `category_headwind`
      added to a taxonomy that was two-positive-of-three, plus
      `NEGATIVE_DRIVER_TYPES`; `synthesize_information_priority` now ranks across
      both negative types. Block 3 (`65a3eb2`): the **default CLI backend had never
      been told what the driver types mean** -- definitions existed only in the API
      backend's tool schema, and that schema was stale at three types; the prompt
      now defines all four, marks which count against, and carries the rules for
      reading a sampling disclosure. Block 3b (`afcad3d`,
      `scripts/extraction_stability.py`, NEW): treats each run as a rater, reports
      per-type and per-citation stability, `--compare-evidence` for controlled
      A/Bs, never writes `drivers.json`.
      **A/B results, scoped to what n=4 per arm can carry.** Solid:
      `barrier_driver` 4/4 both arms, p = 1.00 (above). **Not significant**:
      `category_headwind` 4/4 vs 1/4 and `category_tailward` 1/4 vs 4/4,
      **p = 0.143** -- the "macro inversion" is a hypothesis, not a result, and
      must not be cited as one. **Weak**: `ev-real-003` cited 4/4 vs 0/4,
      p = 0.0286, which is the best p obtainable at n=4 and does not survive
      Bonferroni across the ~6 comparisons made. Driver counts ranged **3-7 on
      identical input (sd 2.06)**. **Confounded**: the de-biased corpus was **+84%**
      larger, mostly interpretive prose the collector wrote; rewriting the
      disclosure facts-only cut it to **+65%**, but the confound is structural and
      no sample size fixes it.
      **Reviewer findings fixed**: stale `drivers.json` re-extracted, with
      `extracted_at` + an `evidence_fingerprint` so staleness is machine-detectable;
      interpretation moved out of `Evidence.content` into the prompt (**the
      guarantee is now advisory rather than literal** -- a real reduction in
      strength, not a neutral refactor); the duplicate-append regression re-fixed on
      a structural `_storefront_tag` with legacy fallbacks; `_as_rating` shared so
      the quote selector and the disclosure can no longer contradict each other
      about whether a platform exposes ratings; histogram keys coerced (a string key
      would have aborted collection for *every* storefront); stale records now
      announce themselves, which fired for real when ekster's Judge.me fetch
      intermittently failed mid-testing.
      **360 passed, 4 skipped** (up from 287), fresh `pytest -q` via
      `.venv/Scripts/python.exe` on the complete working tree immediately before
      committing; +73 tests. A 25-mutation harness was **reported** 25/25 caught by the
      test-engineer pass, including re-introducing the exact historical duplicate-append
      bug -- the harness was not committed and was not re-run here, so that one is a
      reported result, not a verified one. Likewise the A/B figures and the three
      collection measurements above come from the investigating pass; this
      documentation pass made no live API calls and did not re-measure them. The four
      commits split the work for reviewability and were **not** each independently
      executed. `api/contracts.py` untouched. Open items below.

- [x] **The verdict was structurally pinned to `low` for every customer, forever --
      unpinned via peer review cadence (2026-09-22, `a4df09c`).**
      **The finding is the point, and it came from a sensitivity probe, not from a
      feature request.** Spec §11's verdict rule fails any analysis with *any*
      component below 35. `competitive_support` was **0.0 for every project,
      including the flagship** -- it derives from peer social-post velocity, and
      social collection is deliberately human-paced per AGENTS.md rule 3, so no
      self-service customer was ever going to have one. Together those two facts
      meant no amount of evidence could ever move the headline verdict. Verified
      directly against a throwaway DB: hostage-tape sits at
      `[90.5, 40.0, 0.0, 83.2]`, and moving `competitive_support` 0.0 -> 0.35 flips
      `low` -> `moderate` with nothing else changing (0.30 still gives `low`, so the
      35 gate is exactly the binding constraint). More evidence moved expected lift
      (-7.4% at n=3 to +0.7% at n=10, saturating at 10 per §10's `min(1, n/10)`)
      and never moved the verdict once.
      **What shipped**: new `scripts/collect_review_cadence.py` derives peer
      commercial momentum from how fast each competitor accumulates public **dated**
      reviews, off the review APIs the repo already calls -- same 0-29/30-59 windows,
      same >=3-per-window minimum, same `(recent - prior) / prior` shape as the spec
      signal, with `MIN_POSTS_PER_WINDOW` now shared between both paths so they cannot
      drift. `intelligence/velocity.py` gained `load_review_cadence` and
      `compute_peer_review_cadence_velocity`; social velocity stays authoritative and
      cadence fills only peers with **zero** on-theme observations. Threaded through
      `intelligence/pipeline.py`, `api/projects.py` (new `cadence_file`) and
      `api/main.py`. Separately `scripts/collect_reviews.py` now writes **one evidence
      record per storefront** instead of one bundled record -- distinct sources, and
      §10 scores `evidence_strength` on the *number* of records, so three real
      storefronts bundled as one scored as a single signal while Hostage Tape's
      equivalent scored as four.
      **A `code-reviewer` pass caught this about to ship false statements** -- the
      most important part of the entry: (1) three dashboard strings asserted "N of 3
      peers show positive velocity **on the focal theme**" for a peer measured by
      theme-agnostic cadence with zero focal-theme observations (the counter's meaning
      changed without the sentence changing); (2) the denominator disclosure written
      into `competitor_evidence.patterns` was **never rendered anywhere** -- `patterns`
      has no UI, so the customer just saw `Peers: 100.0%`; (3) the per-storefront split
      appended unconditionally, so re-running the collector would have taken
      `evidence_strength` 42 -> 67 with zero new facts; (4) newest-first capped
      pagination truncates only the *prior* window, manufacturing acceleration out of a
      flat store. All fixed -- `velocityBreakdown()` in `web/app.js`, inline denominator
      rendering, replace-in-place preserving `evidence_id`, and a 60-day span
      requirement using new `oldest_review_date`/`sample_spans_days` fields.
      **Result, re-derived here rather than carried over** (baseline recomputed by
      running the pipeline against `HEAD`'s own `evidence.json`/`drivers.json`):
      Ridge Wallet `low` -> **MODERATE**, `[25.0, 40.0, 0.0, 61.0]` ->
      `[42.0, 40.0, 100.0, 61.0]`, expected lift -5.4% -> +6.9%, evidence records
      3 -> 5. First real customer project ever to produce anything but `low`. Magic
      Spoon has no cadence file and is byte-identical either way.
      **287 passed, 4 skipped** (up from 219), fresh `pytest -q` via
      `.venv/Scripts/python.exe` before and after the commit; 68 new tests.
      `api/contracts.py` untouched. Honest caveats and the two things deliberately not
      fixed are in `MILESTONES.md` §3's last row and as open items below.

- [x] **Stage 4 (partial): assisted category-adaptive driver extraction (2026-09-21,
      subagent pipeline):** `intelligence/drivers.py` gained a second driver-extraction path
      alongside the original hardcoded mouth-tape keyword matching (`extract_causal_drivers`,
      left byte-for-byte unchanged -- Hostage Tape has not been migrated to the new path,
      intentionally). New: `load_extracted_drivers()` loads+strictly-validates a project's
      `data/drivers.json`; `save_extracted_drivers()` validates-then-atomically-writes;
      `get_causal_drivers()` is the new pipeline entry point -- prefers a project's extracted
      drivers, falls back to keyword matching. `api/projects.py` gained a `drivers_file` path;
      `intelligence/pipeline.py` and `api/main.py`'s `get_analysis()` thread `drivers_path`
      through. Keeps the live `api/` pipeline 100% offline per AGENTS.md rule 4: extraction is
      an assisted pass at collection time (an agent reading real Evidence text), the live
      request path only ever loads a file written earlier and never calls an LLM at request
      time -- **the "agent does it manually" step is not yet a live LLM API call; that
      integration is still future work.** (Update 2026-09-22: this integration is now built,
      reviewed, and tested -- see the `27b9db8` entry below -- though not yet run against the
      real API.)
      Real demonstration, not just plumbing: 3 real evidence records for the "magic-spoon"
      project gathered via WebSearch (Trustpilot sentiment bifurcation, DTC price premium vs
      mainstream cereal, protein/macro-tracking health trend) saved to
      `projects/magic-spoon/data/evidence.json`; 4 drivers genuinely derived from that
      evidence's actual content (not copied/relabeled from Hostage Tape's categories) saved to
      the new `projects/magic-spoon/data/drivers.json`. Verified live against the running
      server: `/analysis?project=magic-spoon` returns the 4 cereal-specific drivers,
      `/analysis?project=hostage-tape` returns its original 4 mouth-tape drivers byte-for-byte
      unchanged.
      A `code-reviewer` subagent found 4 real validation bugs before this was considered done
      -- an unguarded `float()` conversion, `evidence_count`/`weight` silently accepting JSON
      booleans (bool is an int subclass in Python), unbounded weight values, and weight
      silently defaulting to 0.5 when absent (a violation of AGENTS.md rule 2, no imputed
      values). All 4 fixed and independently reproduced against pre-fix and post-fix code.
      `tests/test_driver_extraction.py` added by a `test-engineer` subagent (20 test
      functions): every validation edge case above, the save/load round trip, the
      atomic-write no-leftover-tmp-file guarantee, `get_causal_drivers`' preference order, and
      a regression test that Hostage Tape's and Magic Spoon's driver sets stay disjoint.
      Commits: `4b030ae` (mechanism + tests), `3b47bb2` (magic-spoon evidence + drivers demo
      data). 91/91 tests passing, confirmed by fresh `pytest -q` run.
      **Still open for Stage 4**: no new project has an extraction pass run automatically --
      an agent (or a live LLM call, once wired) has to read the evidence and write
      `drivers.json` by hand today; Hostage Tape itself was deliberately left on the old
      keyword-matching path rather than migrated, so it has no `drivers.json` of its own yet.
      (Update 2026-09-22: the live LLM call is now wired -- see the `27b9db8` entry below --
      though it still hasn't been run for real, since no `ANTHROPIC_API_KEY` is available in
      this environment, and Hostage Tape is still unmigrated.)

- [x] **Stage 4 hardening (part 2): removed hardcoded analog padding and keyword-matched
      simulation inputs (2026-09-21, subagent pipeline):** `intelligence/analogs.py`'s
      `get_analog_count()` previously added 4 hardcoded, category-independent DTC-wellness
      benchmarks (hydration/electrolytes, nasal strips, weighted blankets, blue-light glasses)
      to every project's analog count regardless of category, silently narrowing the
      spec-frozen sigma formula's (`sigma = L*U*(1+1/sqrt(n))`) uncertainty spread for every
      analysis. Now returns only the real count of `outcome_analog`-typed Evidence records,
      matching spec section 10 exactly. Deleted `DEFAULT_ANALOG_BENCHMARKS` and
      `compute_analog_prior_lift()` entirely -- confirmed unused anywhere in the repo, and its
      premise (a fitted prior lift from hardcoded benchmarks) directly contradicted spec's "no
      coefficient is fitted to analogs" rule.
      `intelligence/simulation.py`'s `audience_relevance` was a keyword check
      (`"recovery" in recommendation.action.lower()`) tied to Hostage Tape's specific wording
      -- now the mean weight of `demand_driver`-type entries in the project's actual
      (category-adaptive) driver set, falling back to 0.65 when none exist.
      `synthesize_information_priority()` had two hardcoded question strings specific to
      Hostage Tape's pricing situation -- now derives the question from the project's real
      highest-weight `barrier_driver`, with a generic fallback. Required threading a `drivers`
      parameter through `calculate_simulation_inputs()`, `synthesize_information_priority()`,
      and `intelligence/pipeline.py`'s call sites.
      Verified live: Hostage Tape's `/analysis` output changed as an intended, honest
      consequence -- `analog_count` 4->0 (clamped to 1), widening uncertainty
      (`outcome_certainty` 55.0->40.0); `audience_relevance` hardcoded-0.72->derived-0.91;
      `information_priority.question` now genuinely derived. Magic Spoon's output differs on
      every one of these fields (e.g. expected lift -0.053 vs Hostage Tape's +0.063), proof
      this isn't templated.
      `code-reviewer` subagent found no blocking issues, confirmed no orphaned references to
      the deleted functions, verified the empty-list/None fallback paths are safe, confirmed
      `api/contracts.py` untouched. It flagged one coverage gap (an existing test only
      exercised the 0.65 fallback branch) -- `test-engineer` subagent added 4 regression tests
      and fixed that gap directly.
      Commit: `5e0420b`. 95/95 tests passing, confirmed by fresh `pytest -q` run (up from 91).
      **This closes out the mechanism-level scope of Stage 4's original hardcoding concerns**:
      `drivers.py` (part 1, `4b030ae`), `analogs.py`, and `simulation.py` (part 2, `5e0420b`)
      are now all category-adaptive rather than hardcoded/keyword-matched. The one remaining
      Stage 4 item is unchanged from before: wiring a live LLM API call in place of the
      "agent reads evidence and writes the extraction file by hand" step.
      (Update 2026-09-22: this wiring is now built -- see the `27b9db8` entry below.)

- [x] **Stage 4: live LLM wiring built, reviewed, tested -- not yet live-demonstrated
      (2026-09-22, subagent pipeline):** New `scripts/extract_drivers.py` calls the real
      Anthropic Messages API (forced tool-use via `tool_choice`) to replace the "agent reads
      Evidence text, hand-writes `drivers.json`" step referenced in every Stage 4 entry above.
      Lives under `scripts/`, never imported by `api/` or `intelligence/` (AGENTS.md rule
      3/4: those stay 100% offline at runtime) -- it only writes `data/drivers.json`, read
      unchanged by `intelligence/drivers.py`'s existing `get_causal_drivers()`.
      **Anti-fabrication design** (the point of this whole script): the model proposes
      drivers with cited `evidence_id`s -- the tool schema never gives it an `evidence_count`
      or confidence field to fill in. The script then drops any cited `evidence_id` that
      doesn't actually exist in the project's real `evidence.json`, computes `evidence_count`
      as the number of citations that survive that check, computes `weight` as the mean
      `relevance` of the surviving cited Evidence records (a real field from collection time,
      never a model-stated confidence number), and drops a driver entirely if zero citations
      survive grounding. Every rejection is logged with its reason to
      `data/drivers_extraction_log.json` on `--save` runs.
      A `code-reviewer` subagent pass confirmed the anti-fabrication logic is correct as
      designed, confirmed the offline-runtime boundary holds, and confirmed no silent
      fallback when `ANTHROPIC_API_KEY` is missing (`main()` exits 1 with a clear message
      instead) -- but found two real crash bugs, both fixed: (1) `dtype not in
      VALID_DRIVER_TYPES` was checked before confirming `dtype` is a string, so an unhashable
      value (e.g. a list) crashed with `TypeError` against the set; (2) `tool_use.input`'s
      `"drivers"` key wasn't validated as a list before iterating, so `{"drivers": None}`
      crashed with `TypeError`. The identical bug shape was found pre-existing in
      `intelligence/drivers.py`'s `load_extracted_drivers()` (same unguarded `d["type"] not
      in VALID_DRIVER_TYPES`) -- a real crash risk on the live `/analysis` route against a
      malformed `drivers.json`, since only `ValueError` had a handler there, not `TypeError`.
      Both files fixed with `isinstance` guards. Also fixed on review: `main()`'s live API
      call is now wrapped in try/except (clean error + exit 1, no bare traceback); the
      extraction-log write is now atomic (tmp file + replace, matching `drivers_file`'s
      existing pattern); a non-list `supporting_evidence_ids` now gets its own specific
      rejection reason instead of being silently coerced to `[]` under a generic one.
      `test-engineer` subagent added `tests/test_extract_drivers.py` (22 tests) using an
      injectable `client` param on `extract_drivers_live()` so no real API key or network
      access is needed -- tests pass a stand-in client object instead of monkeypatching the
      network. One regression test also added to `tests/test_driver_extraction.py` for the
      `intelligence/drivers.py` fix. `requirements.txt` gained `anthropic`; `scripts/README.md`
      updated with a new row and policy notes marking this script as the active, ongoing
      Stage 4 mechanism -- not locked/concluded like `collect_shopify_signals.py` and
      `collect_reviews.py`.
      Commit: `27b9db8`. 132/132 tests passing, confirmed by a fresh `pytest -q` run via
      `.venv/Scripts/python.exe` (real prior count independently re-verified as 109 against
      the parent commit in a temporary worktree; +23 net = 22 new tests in
      `tests/test_extract_drivers.py` plus 1 new regression test in
      `tests/test_driver_extraction.py`). **Correction**: commit `27b9db8`'s own message
      states "up from 130," an unverified number that should not have been written -- the
      real, checked figure is 109 -> 132, corrected here.
      **Still open**: no `ANTHROPIC_API_KEY` is available in this environment, so this has
      NOT been run against the real Anthropic API yet -- everything above was verified with
      an injected fake client only. The live end-to-end proof (running it for real against
      e.g. `magic-spoon` or `ridge-wallet`) is still pending a real API key. Hostage Tape
      also remains unmigrated to the new `drivers.json` path, unchanged from before.
      (Update 2026-09-22: the live end-to-end proof is now done -- for free, via a new
      `--backend cli` path -- see the `e61ae35` entry below. The `ANTHROPIC_API_KEY`/`api`
      backend gap is unchanged.)

- [x] **Stage 4: free CLI backend, live Haiku-vs-Sonnet-5 A/B test, live end-to-end proof
      for two real projects (2026-09-22, direct):** Resolved the `27b9db8` item's "still
      open" gap -- not by getting a funded `ANTHROPIC_API_KEY`, but by adding a second, free
      backend. `scripts/extract_drivers.py` gained `--backend` (`cli`/`api`,
      `EXTRACTION_BACKEND` env var to override): `cli` (new default) shells out to the
      locally-authenticated `claude` CLI via `subprocess.run` (list-form argv, no
      `shell=True`) -- uses whatever Claude subscription is already logged in on this
      machine, no API key, no metered spend; `api` is the original metered-API path,
      unchanged. Both funnel through the exact same anti-fabrication grounding logic in
      `extract_drivers_live()` -- only how the raw model response is obtained differs. New:
      `_call_cli_backend()`, `_CliBackendClient`, `_parse_json_result_text()`
      (markdown-fence-tolerant JSON parsing), `CLI_SYSTEM_PROMPT`,
      `DEFAULT_MODEL_BY_BACKEND`. Every CLI failure path (non-zero exit, `is_error`,
      malformed envelope JSON, unparseable result text, `FileNotFoundError`,
      `TimeoutExpired`) raises a clear `RuntimeError`, never a silent/misleading result.
      **Live A/B test on real ridge-wallet evidence** (not mocked): Haiku 4.5 found only 1 of
      3 real driver themes (missed the support-quality and pricing drivers, produced a
      redundant pair instead); Sonnet 5 found all 3 with materially better reasoning. Since
      `--backend cli` has no per-token cost difference, `DEFAULT_MODEL_BY_BACKEND` now sets
      `claude-sonnet-5` for both backends.
      **Live extraction actually run and saved** via the free `cli` backend + Sonnet 5 for
      two real projects: `projects/ridge-wallet/data/drivers.json` and
      `projects/magic-spoon/data/drivers.json` now hold genuinely live-extracted content
      (previously hand-written by an agent earlier in the session), plus new
      `drivers_extraction_log.json` sidecars recording what was kept/rejected. Verified
      through the full pipeline: server started, `/analysis?source=real&project=ridge-wallet`
      and `?project=magic-spoon` hit directly, `weight`/`evidence_count` confirmed present and
      feeding the Monte Carlo simulation (both showed a "low" confidence verdict and slightly
      negative expected lift -- a legitimately different, more nuanced result than the earlier
      hand-written driver sets, since live extraction found 2 `barrier_drivers` vs 1
      `demand_driver` for each). Server stopped cleanly afterward.
      That regenerated fixture data broke 2 existing tests with hardcoded exact driver
      names/values from the old hand-written `magic-spoon/data/drivers.json` -- expected
      fallout, since live LLM extraction is legitimately non-deterministic even across
      repeated runs on the same evidence, not a regression. Both fixed to assert real
      invariants instead: `tests/test_driver_extraction.py::test_hostage_tape_unaffected_and_magic_spoon_gets_its_own_drivers`
      now checks name- and vocabulary-disjointness from Hostage Tape plus valid driver shape,
      not one run's exact wording; `tests/test_intelligence.py::test_real_data_hostage_tape_and_magic_spoon_driver_derived_values`
      now asserts `audience_relevance`/`question` are genuinely computed FROM whatever
      `ms_drivers` currently contains, not a hardcoded 0.85/driver-name from one prior run.
      Security hardening done directly (the `code-reviewer` subagent was blocked by an
      unrelated automated safety classifier this time): confirmed `subprocess.run` uses
      list-form argv with no `shell=True` anywhere (no shell-injection path via
      evidence-derived prompt content), confirmed every failure path raises a clear
      `RuntimeError` rather than a silent/misleading result; added one new defensive guard
      rejecting a `model` value starting with `-` before it reaches subprocess argv
      (defense-in-depth against a hypothetical future argument-injection path, since `model`
      is operator-controlled only today, not end-user-controlled).
      `tests/test_extract_drivers.py` gained 18 new tests (22 -> 40): `_parse_json_result_text`
      markdown-fence variants, `_call_cli_backend`'s failure branches via a monkeypatched
      `subprocess.run` (argv-content assertions, no real subprocess ever spawned),
      `_CliBackendClient`, backend selection in `extract_drivers_live()` (cli/api/invalid),
      and a regression test pinning the `DEFAULT_MODEL_BY_BACKEND` choice.
      Commit: `e61ae35` (feature+data), plus this doc update. 150/150 tests passing,
      confirmed by a fresh `pytest -q` run via `.venv/Scripts/python.exe` (up from 132).
      `api/contracts.py` untouched.
      **Still open**: the `--backend api` (metered production) path has never been run
      against the real Anthropic API -- no funded `ANTHROPIC_API_KEY` is available in this
      environment, so that path is only verified against an injectable fake client, same as
      before. Hostage Tape still remains unmigrated to the new `drivers.json` path.
      (Update 2026-09-22, `09c1d9f`, data-only, no code changes: re-ran this same mechanism
      on ridge-wallet after its evidence pool grew 2 -> 3 records via `9925bd3`'s live
      collector run -- proved richer collection compounds into richer extraction, surfacing
      a new competitive-gap driver and a new distinct-friction caveat. See `MILESTONES.md`
      §3, `09c1d9f` row, for full detail. 182/182 tests passing, unchanged since no code
      was touched.)

- [x] **Path-traversal fix (CWE-22) on the `project` query param (2026-09-21, subagent
      pipeline):** `resolve_project_paths()` in `api/projects.py` built filesystem paths
      directly from `?project=...` with no sanitization — `POST /peers?project=../../../../tmp/evil`
      reached an unguarded path join and could write a file anywhere on disk. Found by the
      `code-reviewer` subagent. Fixed: slug now validated against `^[a-z0-9]+(-[a-z0-9]+)*$`
      plus a defense-in-depth check that the resolved path is actually inside `projects/`,
      raising `ValueError`; `api/main.py` gained a global `ValueError` -> HTTP 400 handler so
      rejection is a clean 400, not a 500. Verified live by killing/restarting the server and
      sending the actual exploit payload via curl (400 returned, no file written outside
      `projects/`; legitimate `?project=hostage-tape` requests still return 200). Regression
      coverage from the `test-engineer` subagent: `tests/test_projects.py` (unit tests over a
      traversal/injection sweep + legitimate-slugs-still-work) and
      `tests/test_project_endpoints.py` (FastAPI-level GET/POST `/peers` traversal tests).
      Commits: `186981b` (fix + tests), `153686e` (magic-spoon peer data from the Stage 2 demo
      that prompted this review), `bebf825` (subagent pipeline docs). 66/66 tests passing,
      confirmed by fresh `pytest -q` run.
- [x] **Multi-agent review pipeline established (2026-09-21):** `.claude/agents/code-reviewer.md`,
      `.claude/agents/test-engineer.md`, `.claude/agents/docs-committer.md` added; orchestration
      model documented in `AGENTS.md`. Non-trivial diffs now go implementation -> code-reviewer
      -> test-engineer -> docs-committer before being considered done; first real run of the
      pipeline is the path-traversal fix directly above. Commit `bebf825`.

- [x] **Vision-alignment audit fixes (2026-09-21, Claude Code):** M7 velocity
      formula switched from mean to spec-frozen median (`intelligence/velocity.py`) --
      verified against spec §10's exact worked example (0.3125, rounds to 0.313
      at 3dp; a mean-based calc gives ~0.303). Regression test added
      (`test_velocity_uses_median_per_spec_worked_example`). All 7 instances of
      "proves/proving" removed from `web/index.html` and `web/app.js` per spec
      §10's explicit language rule ("do not say... proved this strategy
      works") -- reworded to "suggests/indicates/consistent with/supporting the
      case that". Regression test added (`test_dashboard_copy_avoids_causal_language`)
      so this can't silently reappear. 48/48 tests passing.
      **Not fixed, still open (judgment calls, not mechanical):** M4 Opportunity
      Window doesn't compute stage from real evidence (just echoes the input
      assumption); competitive_support isn't brand-fit-adjusted; no LLM/template
      explain layer exists; competitor-card/growth-plan text is static, not
      live-bound; real post volume (9) undershoots the §16 target (24-36) for
      reasons already documented; Engineer 2 coordination still unconfirmed.

**Milestone & Progress Log: `MILESTONES.md`** (executive gate tracking, inventory of deliverables, and Engineer 2 integration guide).

Shared coordination file. There is no live API between Claude Code and
Antigravity's Agent Manager — this file plus git commits *is* the
integration. Any agent (Antigravity's or Claude Code's loop) picks the
top unchecked item it's suited for, works it, runs `pytest -q`, checks it
off with a one-line note and commit hash, and moves on. If an item needs
`api/contracts.py` touched, stop and flag it in this file instead of
editing the contract unilaterally (see AGENTS.md rule 1).

## Locked example (spec §18, open decision #1 — resolved 2026-09-21)

- Brand: **Hostage Tape**. Category: sleep wellness / mouth tape (DTC).
- Recommendation: "Test nasal-breathing recovery messaging" (`fixtures/mock_input.json`).
- Peers (real, verifiable DTC competitors in this niche): **SomniFix**,
  **Dream Recovery**, **Solid8 Sleep**.
- `fixtures/mock_input.json`, `fixtures/mock_evidence.json`,
  `fixtures/mock_competitors.json` are populated by
  `scripts/generate_mock_data.py` — real brand/category/peer names, but
  every quantitative value (audience size, likes/comments/shares, dates)
  is randomly generated, not collected. Every synthetic record is tagged
  `source_type: "synthetic_placeholder"`, `collection_confidence: 0.0`,
  `source_url: "SYNTHETIC -- not yet collected"` so it can never be
  mistaken for a real collected number. `tests/test_mock_data.py` asserts
  this tagging plus the volume/window shape (27 posts, 24-36 target;
  somnifix + dream_recovery have real velocity data; solid8_sleep is
  deliberately short a window, per spec §9's "unavailable is a feature").

## Blocked on a human decision

*(2026-09-22, handoff pass: **this section is now detail, not the index.** The
authoritative, grouped, prioritised list of open work is "OPEN WORK" at the top of this
file; every item here appears there under group **E** with a pointer back. The bodies are
kept here in full because they carry the evidence — do not summarise them away.)*

- [ ] **The documented pipeline and the practised pipeline disagree about the
      test-engineer step (raised 2026-09-22 by the documentation-accuracy
      audit; flagged, deliberately NOT decided here).**
      `.claude/agents/docs-committer.md` states the rule twice — its
      `description` says "Use as the last step after code-reviewer and
      test-engineer have both signed off on a piece of work -- never before",
      and its body repeats "after implementation, a code-reviewer pass, and a
      test-engineer pass are all done". `AGENTS.md` §"Multi-agent orchestration
      model" states the same thing a third time. But several recent passes
      recorded in `MILESTONES.md` §3 had the implementation pass write its own
      tests with no separate `test-engineer` run, and were committed anyway —
      `e61ae35` is the clearest case (its own row says the `code-reviewer`
      subagent was blocked by a safety classifier and the security review was
      "done directly"), and `b42da00`'s row describes test corrections made
      inline rather than by a test-engineer pass. So the rule as written is
      being violated routinely, which is the worst of both worlds: it is
      neither followed nor amended.
      **This is a process call for a human, not an agent.** Two coherent
      options, either of which is fine, and picking one is the point:
      **(A) Amend the persona to match practice.** Proposed wording for
      `docs-committer.md`, replacing "never before":
      > Use as the last step after a code-reviewer pass and after test coverage
      > exists for the change. A separate `test-engineer` pass is the default
      > and is required whenever the implementation pass wrote no tests, wrote
      > only shape-only tests, or changed a formula, a write path, or a
      > provenance/tracing claim. It may be skipped when the implementation
      > pass wrote substantive tests *and* you have personally confirmed they
      > fail against the pre-change code — record in the commit message which
      > of the two routes was taken, and why.
      The "fail against pre-change code" clause is what keeps this from
      becoming a loophole; `e899ad0` already did exactly that check by hand
      (its row records confirming three new tests genuinely FAIL against
      `git show HEAD:web/app.js`), so this codifies a standard the repo has
      already met once rather than lowering the bar.
      **(B) Keep the rule and actually follow it** — i.e. treat the recent
      skipped passes as a lapse and reinstate a mandatory separate
      `test-engineer` run before every commit.
      If (A) is chosen, `AGENTS.md` §"Multi-agent orchestration model" needs
      the matching edit so all three statements of the rule stay in sync.

- [x] ~~**Real collection status as of 2026-09-21 evening, needs a call:**~~
      **CLOSED 2026-09-22 (handoff pass): the call was made and is recorded.** Point 3
      below states the decision itself, and `MILESTONES.md` §1 Gate 3 records it as
      **HIT / COMPLETE** on exactly that basis ("Per Spec §9, competitor velocity is
      legitimately `unavailable`"). Points 1, 2 and 4 are findings, not open questions.
      Kept in full below because it is still the best record of how the collection
      position was reached. The *methodology* question it raises separately — whether
      the standing HTTP review-API collectors are acceptable — is genuinely open and is
      tracked as **E7** in the authoritative list at the top of this file.
      *Original text:*
      1. **Instagram won't show post-level engagement (likes/comments)
         without login**, even for public posts — the profile grid is
         visible logged out, but clicking into any post prompts a login
         wall. Confirmed: no agent should log in. Instagram abandoned for
         unassisted agent collection.
      2. **SomniFix and Solid8 Sleep TikTok profiles examined via browser:**
         - @somnifix (18.8K followers): Account has been **dormant since June 7, 2025**.
           The pinned post with 12K likes / 156 comments / 1177 shares was confirmed
           published on **2024-05-08** (Snowflake ID `7366768814354369838`). The 5 most
           recent posts in the grid date from May 9, 2025 to June 7, 2025 (`7513226054262132010`,
           `7512476804851027243`, `7510256926723165486`, `7504312428587486506`,
           `7502464010319711534`). Zero posts in the 0-59 day windows for Sep 2026.
         - @solid8tape (86 followers): Account has only 2 posts, both from **November 2023**
           (`7307369498430999839` on 2023-11-30, `7301420999696846123` on 2023-11-14).
           Zero posts in 2024, 2025, or 2026.
         - @dream_recovery_ (2,458 followers): Account last posted in **April 2026**.
      3. **Strategic Insight & Decision Point on Velocity:**
         Across all 3 DTC competitor peers, **not a single peer has posted within the
         last 60 days (July 24 - September 21, 2026)**. Per spec §9 ("unavailable is a feature")
         and Rule 2 ("No imputed values"), competitor velocity for the focal theme is
         legitimately **unavailable**. This strongly corroborates `ev-real-001` (Google Trends),
         showing consumer interest and organic DTC social investment peaked in 2024-2025
         and has plateaued. Decision for team: maintain velocity as explicitly unavailable
         for real data rather than imputing dates or lowering thresholds.
      4. **Browser Environment Fixed:** Playwright macOS arm64 driver failure resolved by
         populating `~/Library/Caches/ms-playwright-go/1.57.0/` with the local driver files,
         bypassing the Azure CDN 404.

- [x] **Claude Code loop review resolved (2026-09-21 night):**
      1. **Dynamic derivation in `scripts/collect_shopify_signals.py` fixed:** `generate_and_save_evidence(summaries)`
         now strictly derives and formats every product title, price, and best-seller rank dynamically from the
         fetched `summaries` dictionary. Live run outputs: Hostage Tape #1 is '1 Year supply' ($199.95) and '3 Month 2.0'
         ($55.00); SomniFix is 'Mouth Strips' ($25.99) and 'Starter Pack' ($10.99); Solid8 Sleep is 'Better Sleep Bundle'
         ($42.00-$504.00); Dream Recovery is 'Beanies' ($30.00) and 'Blue Light Glasses' ($99.00).
      2. **Viral outlier removed:** Excluded the May 2024 SomniFix post (`7366768814354369838`) with the distorted
         70.9% engagement rate from `data/competitor_posts.json`. Dataset now contains 9 clean, non-outlier organic posts
         (SomniFix: 5 posts from May-June 2025; Solid8 Sleep: 2 posts from Nov 2023; Dream Recovery: 2 posts from Apr 2026)
         with realistic engagement rates (0.01% - 1.5%).
      3. **Headless review intelligence added (`scripts/collect_reviews.py`):** Added direct public review API calls
         (Stamped.io for SomniFix with 7,971 store reviews; Loox for Dream Recovery) without browser automation or
         screenshots, extracting verified consumer sentiment and driver frequencies dynamically into `ev-real-010` and `ev-real-011`.
      All 11 evidence records and 9 competitor posts verified against live endpoints and synced to SQLite (`data/evidence.db`).
      31/31 tests passing.

## Ready to work now

*(2026-09-22, handoff pass: **this section is now detail, not the index.** The
authoritative, grouped, prioritised list is "OPEN WORK" at the top of this file — it
carries the size estimates and the code locations, and it adds two large product gaps
(**A1** no trend collection, **A2** magic-spoon's zero recommendations) that were not
tracked anywhere before. Items below map to it as: `.voc-card` cap → **D1**;
`--backend api` → **B1**; recommendations.py docstring → **closed, `41a7786`**;
zero-recommendation explanation → **B2**; three grounding gaps → **C1**;
`max_plausible_lift` → **B5**; concurrent-pass hazard → **E8**; Judge.me first-product →
**B7/B8**; `category_headwind` → **B3** + **E2**; stability report → **C2**; `max(risks)`
ties → **B4**; polarity taxonomy → **B6**; 100% `competitive_support` → **B7/B8**; stale
test docstring → **D4**. The bodies here carry the evidence; do not summarise them away.)*

- [ ] **`.voc-card { max-height: 22rem }` may clip the non-causality caveat and the
      only affordance telling the user the full record is one click away — and
      `overflow: hidden` gives no cue that anything was cut (opened 2026-09-22,
      `87f14fc`). NEEDS A REAL BROWSER, which is why it is not fixed here.**
      The 7-line `-webkit-line-clamp` on `.voc-quote-text` does solve the problem it
      was added for (generalized review records run 1,200–1,800 chars and stretched
      every card in the row to the tallest). The **card** cap added alongside it is the
      risk: the reviewer's content budget puts a 4-column desktop card at **~22.6rem**,
      i.e. just over the cap, and the element that would go first is
      `.voc-strategic-hook` — which carries the non-causality caveat **and** the "click
      to inspect the full record" affordance. Losing the caveat is a correctness
      problem, not a cosmetic one.
      **Check at 1280px and 1440px.** If confirmed, **drop the `.voc-card` cap
      entirely** — the line clamp already prevents the row-stretch — rather than
      raising it to a number that will be wrong for the next record length.
      Note this is the same class as the still-open "no browser-based visual
      verification exists" limitation in `MILESTONES.md` §2 and §6 Stage 5; no
      Playwright or browser stack is installed in this environment.

- [ ] **`--backend api` is offered by argparse but crashes, and its injected-client
      path can never work as written (opened 2026-09-22, `70d6075`).**
      `scripts/generate_recommendations.py`'s argparse advertises
      `--backend {cli,api}`, but with no injected client the `api` branch falls through
      to `raise ValueError("backend 'api': pass an injectable client, or use --backend
      cli")` — so the flag exists only to produce a crash. Worse, the injected-client
      path itself is structurally broken: it calls
      `client.messages.create(model=..., messages=[...])` with **no tool definition**,
      then filters the response for `tool_use` blocks, which therefore never appear.
      This is inherited verbatim from `extract_drivers.py`, where the same filter is
      sound because a **forced** tool backs the call. Either pass the tool schema and
      force it (matching `extract_drivers.py`), or remove `api` from the argparse
      choices so the CLI stops advertising a path that cannot run. Same family as the
      long-standing "`--backend api` has never been exercised against the real API, no
      funded key" note on Stage 4 — but that one is *unverified*, this one is
      *verified broken*.

- [x] ~~**`intelligence/recommendations.py`'s own docstring still carries the
      pre-review framing, including the advice the review disproved (opened
      2026-09-22, `87f14fc`).**~~
      **CLOSED 2026-09-22 in `41a7786`** — verified by reading the commit diff this
      session, not from its message. The docstring now names all four re-scoped §10
      terms, calls the module "an ACTION-SCOPED VARIANT of the section 10/11 pipeline
      that reuses the frozen arithmetic", and the "collect more evidence" advice is
      gone. Comment-only, no behaviour change; 455 passed, 4 skipped. Original text
      preserved below.
      The shipped `_scoring_note()` in `api/main.py` was corrected (see fix #3 above)
      but the module docstring was not, so the source now contradicts the product. It
      says "**The only thing that changes is WHAT IS FED IN**" and lists **two**
      narrowed inputs, where the reviewer established **four** §10 terms are re-scoped
      (`evidence_strength`, `audience_relevance`, `analog_count`,
      `driver_durability`); and under "HONEST CONSEQUENCE" it still says "the correct
      response is to **collect more evidence**", which is precisely the false,
      actionable-sounding advice fix #3 removed from the UI — on a project with no
      `outcome_analog` records, collecting more review evidence cannot move the
      verdict. Left unedited deliberately: the code had already been through
      `code-reviewer` and `test-engineer`, and a docs-committer should not slip an
      unreviewed source edit into a commit. It is a two-paragraph rewrite, no
      behaviour change, and it should say "an action-scoped variant of the §10/11
      pipeline that reuses the frozen arithmetic".

- [ ] **The zero-recommendation explanation is a frontend constant, not a derived one
      (opened 2026-09-22, `87f14fc`).**
      `web/app.js`'s empty-state text ("Recommendations are derived from competitor
      pricing, competitor review content and peer momentum — none of which has been
      collected for this project yet") is hardcoded. It is **accurate for magic-spoon
      today** — its peers genuinely have no `website_url`, so there is no storefront to
      collect from — but it is not computed from any actual count, and it would render
      the same confident sentence for a project whose candidates were all generated and
      then **rejected as hallucinated**. Those are opposite diagnoses with opposite
      fixes. The generator already writes a `rejected` / `rejected_or_adjusted` list
      into `recommendations.json`; surface it (and the peer/evidence counts) and derive
      the sentence, rather than asserting the likelier cause.

- [ ] **Three smaller grounding/robustness gaps in `generate_recommendations.py`
      (opened 2026-09-22, `70d6075`).**
      (a) `_ground` dedupes the *kept* citations (`dict.fromkeys`) but not the
      **hallucination log** — `hallucinated = [e for e in cited if e not in valid]`
      keeps duplicates and non-string entries, so the rejection record can overstate
      how many distinct ids the model invented, which matters because that log is the
      evidence for how much to trust the model.
      (b) `MAX_RECOMMENDATIONS` truncation is **silent**: `return kept[:MAX_RECOMMENDATIONS]`
      discards well-grounded candidates past the 4th with no record anywhere that it
      happened. Log the drop, or record the count in the output file.
      (c) `generate_recommendations_live` raises a bare `KeyError` for an unknown
      backend (`DEFAULT_MODEL_BY_BACKEND[backend]`, before the explicit check below it),
      where the sibling `extract_drivers_live` raises a `ValueError`. Same function
      shape, different failure type — align them.

- [ ] **`max_plausible_lift` is threaded into `synthesize_confidence` but not
      `run_monte_carlo_simulation` (opened 2026-09-22, `87f14fc`).**
      `score_action` takes a `max_plausible_lift` parameter and passes it to
      `synthesize_confidence` only; `run_monte_carlo_simulation` is called without it.
      **No effect today** — both defaults are `DEFAULT_MAX_PLAUSIBLE_LIFT`, so the two
      always agree — which is exactly why it is worth fixing before someone passes a
      non-default value and gets a confidence score computed against one ceiling and a
      distribution computed against another, with nothing failing.

- [ ] **Workflow hazard: two subagent passes ran in parallel and collided on
      `api/main.py` (opened 2026-09-22, process note, not a code defect).**
      A `test-engineer` and a `code-reviewer` were running concurrently. The
      test-engineer **backed up `api/main.py`** to do mutation testing, and its restore
      reverted edits made to that same file in the intervening window. It detected and
      self-reported the collision, and all five fixes were re-applied atomically and
      each verified by `grep` rather than by trusting the edit tool's success message —
      so nothing was lost this time, but only because the mutating agent happened to
      notice. **Rule to adopt: concurrent passes must not mutate shared source.** A
      pass that needs to mutate a file to test it should work in a copy or a worktree,
      or must run exclusively. Worth adding to `.claude/agents/test-engineer.md`
      alongside the two pollution-guard limits already recorded there.

- [ ] **Judge.me is sampled from the store's FIRST listed product only, and landing on
      a representative one is luck (opened 2026-09-22, `af9525b`).**
      `fetch_judgeme_reviews_generic` resolves a product via `/products.json?limit=1`
      and queries reviews for that single `product_id`. For ekster that happened to be
      an **18,628-review** flagship (the `?limit=1` call and the product-id reuse are
      verified by reading `scripts/collect_reviews.py:611-623`). The investigating pass
      reported ekster's next three listed products as having **0** reviews each -- not
      re-verified here, since this documentation pass made no live API calls -- which if
      so means the same code against a differently-ordered catalogue returns an empty or
      near-empty sample and the whole storefront record gets built on it. Fixing the *ordering* bias (this pass) does not fix the *product-selection*
      bias, and the second one is capable of producing a far larger error than the
      first.
      **Coordinate with the `collect_review_cadence.py` item below -- same root cause,
      same API, and they should be fixed together rather than diverging.** That item
      samples 5 arbitrary SKUs and concluded Ekster was unmeasurable; this one samples 1
      and concluded Ekster's customers are 86% delighted. Either sample across many more
      SKUs weighted by review count, or find a store-wide Judge.me endpoint.

- [ ] **`category_headwind` changes no NUMBER anywhere -- the taxonomy is balanced, the
      simulation still is not (opened 2026-09-22, `f5c1557`).**
      `calculate_simulation_inputs` derives `audience_relevance` from the mean weight of
      **`demand_driver` entries only** (`intelligence/simulation.py:64`).
      `barrier_driver` and the new `category_headwind` feed no simulation input at all.
      So adding the type gave the analysis the *vocabulary* to name a macro negative and
      changed nothing about how the recommendation is priced: a project with four
      headwinds and one demand driver scores its `audience_relevance` off that single
      demand driver. **Say this plainly wherever the change is described** -- "balanced
      taxonomy" must not be read as "the model now weighs headwinds". It also means the
      asymmetry noted when Magic Spoon's barrier was retyped is unchanged: retyping a
      barrier as a demand driver still *raises* a confidence input, while the reverse
      lowers nothing. Deciding whether negative drivers should enter the simulation, and
      how, is a modelling call -- see "Blocked on a human decision" if it turns out to
      need spec interpretation.

- [ ] **The stability report invites exactly the over-reading it exists to prevent
      (opened 2026-09-22, `afcad3d`).**
      `scripts/extraction_stability.py` prints stability as a bare percentage, so
      `--runs 1` prints **"100%"** for every item it saw once, with no uncertainty shown
      and nothing on screen indicating n=1. A harness built to stop people reading
      trends off tiny samples should not itself present 1/1 the same way it presents
      40/40. Fixes, all small: print `n/N` alongside every percentage; `summarise()`
      renders a literal `None` row when a driver is missing its `type` (should be
      labelled as untyped, or counted separately); and `driver_count.mean` comes back as
      an `int` or a `float` depending on the input, which is inconsistent for anything
      consuming `--save`'s JSON.

- [ ] **Ties in `max(risks, key=weight)` make the "highest value unresolved question"
      flip between runs (opened 2026-09-22, `f5c1557`).**
      `synthesize_information_priority` picks the highest-weight driver across both
      negative types with a plain `max()`, which resolves ties by list order. Every
      review evidence record is written with a hardcoded `relevance=0.85`, and driver
      `weight` is the mean `relevance` of the records it cites, so **equal weights are
      the normal case, not an edge case**. Ridge Wallet has exactly this right now: a
      `barrier_driver` and a `category_headwind` both at 0.85 (verified by reading
      `projects/ridge-wallet/data/drivers.json`), so the single most prominent
      open-question field on the dashboard can change between two different sentences on
      a re-extraction that changed no data. Needs either a deterministic tiebreak or a
      weighting input with real spread -- the hardcoded 0.85 is arguably the deeper
      problem.

- [ ] **`web/app.js` duplicates the driver polarity taxonomy with no shared source of
      truth and no test (opened 2026-09-22, `f5c1557`).**
      Driver polarity is decided independently in two places: `intelligence/drivers.py`
      (`VALID_DRIVER_TYPES`, `NEGATIVE_DRIVER_TYPES`) and `web/app.js:813` *(line
      corrected 2026-09-22, handoff pass: this said `:709`, which is inside
      `loadRecommendations`'s error branch — the `isPos` line is 813, verified by grep
      this session)*, which reads
      `const isPos = d.type === 'demand_driver' || d.type === 'category_tailward' ||
      d.impact === 'positive'`. Nothing keeps the two in sync and no test asserts they
      agree.
      **Checked before filing, because the obvious guess was wrong**: `category_headwind`
      does **not** mis-render. The JS is a positive *allowlist*, so an unrecognised type
      falls through to the negative branch, and drivers from `drivers.json` carry no
      `impact` field -- the new type renders as a risk, which is correct, by luck rather
      than by design. **The latent bug points the other way**: the next *positive* type
      added on the Python side will silently render as a RISK FACTOR on the dashboard
      with nothing failing. Also note the label is built with
      `d.type.replace('_', ' ')` -- single-arg `replace` substitutes only the first
      match, so a future three-word type would keep an underscore in its displayed
      label.
      Minimum fix: a test asserting the JS copy's positive set is exactly
      `VALID_DRIVER_TYPES - NEGATIVE_DRIVER_TYPES`. Better: serve the taxonomy from the
      API so there is one source.

- [ ] **Ridge Wallet's 100% `competitive_support` rests on ONE measurable peer of
      three, and Ekster's exclusion may be a sampling artifact rather than a fact
      about Ekster (opened 2026-09-22, `a4df09c`).**
      `competitive_support` is a share of *computable* peers, so peers that cannot be
      measured drop out of the denominator entirely (correct per Spec §10). For
      ridge-wallet that leaves **Trayvax alone** carrying the number: Dango is on Loox,
      which exposes no review dates at all (a hard, honest exclusion), but **Ekster is
      excluded because it came back 0 recent / 1 prior, below the >=3-per-window
      minimum -- and that may simply be how it was sampled.** Judge.me is a *per-product*
      API, so the collector sampled 90 reviews from 5 arbitrary SKUs of a store with
      **18,628 reviews**. A store that size is very unlikely to genuinely have 1 review
      in 60 days; far more likely the 5 SKUs picked are slow movers. So the exclusion
      that produced a denominator of 1, and therefore the 100%, is probably an artifact
      of product selection rather than a measurement of Ekster.
      **What is and is not at risk**: a sensitivity check run at commit time shows the
      verdict stays `moderate` all the way down to `competitive_support` = 0.5 and only
      reverts to `low` at 0.35 -- so **the `low` -> `moderate` flip is robust; the
      headline "100%" is not.** 100% reads as unanimous competitive support and is
      actually one peer. The dashboard now prints the denominator inline
      (`Peers: 100.0% (1 of 3 peers measurable, via review cadence)`), which is the
      honest mitigation, not a fix.
      Fix would be: sample Judge.me across many more SKUs (or find a store-wide
      endpoint) so Ekster gets a representative sample, then re-run and see whether it
      becomes measurable. Until then treat the 100% as provisional.
      **Cross-reference (2026-09-22)**: `scripts/collect_reviews.py` has the *same* root
      cause with a different sample size -- it queries the store's first listed product
      only. See the Judge.me product-sampling item above; fix the two together, since a
      store-wide endpoint or a review-count-weighted SKU sample would close both.

- [x] ~~**The driver re-extraction deleted Ridge Wallet's only `barrier_driver`, so the
      analysis now carries no counter-evidence (opened 2026-09-22, `a4df09c`).**~~
      **CLOSED AS A MEASUREMENT ERROR, 2026-09-22 (`afcad3d`) -- the single-run
      observation below was real, but the conclusion drawn from it was not.** A
      controlled A/B (4 extraction runs per arm, de-biased vs pre-de-bias evidence)
      found **`barrier_driver` present in 4/4 runs in BOTH arms, p = 1.00**. Barriers
      were always recoverable from the unchanged Trustpilot record (`ev-real-002`), so
      the "0 barriers" run was **run-to-run variance**, not an effect of the data
      change this item attributed it to. Driver counts ranged **3-7 on identical input
      (sd 2.06)** -- that is the size of the noise this item was reading a trend into,
      and with n=1 per observation the "consistency" it cites below was not
      distinguishable from chance. No test had been run that could have distinguished
      it; `scripts/extraction_stability.py` now exists so the next such claim can be
      checked before it is filed. **Still true and NOT retracted**: the negative driver
      types feed no number at all while `demand_driver` weights feed
      `audience_relevance`, so a retyped barrier does not merely disappear -- it
      actively raises a confidence input. That asymmetry is a separate open item below.
      Current state, read from `projects/ridge-wallet/data/drivers.json` at close: 5
      drivers -- 2 `barrier_driver`, 1 `demand_driver`, 1 `category_tailward`, 1
      `category_headwind`. **Original text preserved below, because the pattern
      (reading a causal story off a single non-deterministic run) is the part worth
      remembering:**
      Re-running extraction on the 5-record pool went 3 drivers -> 2 and retyped the
      durability-complaint driver -- "premium-material construction can dent or fail
      under real-world use", a direct risk to the durability-messaging pivot being
      tested -- as a **`demand_driver`** reframed as "latent demand for reassurance on
      longevity". The underlying evidence did not change; only the framing did.
      Two real consequences: the analysis presents **no counter-evidence at all** for a
      recommendation it is now rating `moderate`, and because
      `synthesize_information_priority()` derives the "highest unresolved question"
      from the highest-weight `barrier_driver` (`5e0420b`), the dashboard's most
      prominent open-question field **falls back to generic text**.
      This is the third recorded instance of live re-extraction retyping a barrier as a
      demand driver (Magic Spoon's `ev-real-002` in `b42da00` was the previous one), and
      every instance has moved in the flattering direction. That consistency is why this
      is filed rather than accepted as LLM non-determinism. Note `demand_driver` weights
      also feed `audience_relevance`, so a retyped barrier does not merely disappear --
      it actively raises a confidence input.

- [ ] **Stale docstring in `tests/test_dashboard_integration.py` (opened 2026-09-22,
      found during the documentation-accuracy audit's verification).** **Line 372**
      *(corrected 2026-09-22, handoff pass: this said "around line 361"; grep this
      session puts the string at `tests/test_dashboard_integration.py:372`)*
      still documents `renderCompetitorLandscape`'s synthetic branch as
      "currently always falls back to a hardcoded '85,000'". `e899ad0` fixed that bug --
      the fallback is now `'audience size not recorded'` (`web/app.js:1114`). The
      assertion is fine; only the comment is
      wrong, so nothing is failing, but it describes a rule 2 violation as if it were
      still live. One-line fix. Tracked as **D4** at the top of this file.

- [x] Contract models (`api/contracts.py`) from spec §6 — 2026-09-21
- [x] M1 intake incl. evidence loader (`api/intake.py`) — 2026-09-21
- [x] M5 peer config validation (`api/peers.py`) — 2026-09-21
- [x] M6 collection helpers + frozen engagement_rate formula
      (`api/collection.py`) — 2026-09-21
- [x] M10 evidence store, SQLite (`api/evidence_store.py`) — 2026-09-21
- [x] M6 interactive data-entry CLI (`api/cli.py`) — 2026-09-21
- [x] Locked example + synthetic fixture generator (`scripts/generate_mock_data.py`) — 2026-09-21
- [x] **Real competitor post collection** — 2026-09-21: 9 clean, non-outlier real validated records saved
      in `data/competitor_posts.json` (SomniFix: 5 posts from May-June 2025; Solid8 Sleep: 2 posts
      from Nov 2023; Dream Recovery: 2 posts from Apr 2026). The 70.9% viral outlier post was removed.
      All publication dates confirmed via TikTok snowflake timestamps (first 32 bits = unix timestamp).
      None fall within 0-59 day window, correctly triggering velocity-unavailable per spec §9.
- [x] **Real evidence enrichment** — 2026-09-21: 11 real records saved in `data/evidence.json`:
      `ev-real-001` (Google Trends peak in early 2026), `ev-real-002` (SomniFix Trustpilot 4.5/5,
      74 reviews), `ev-real-003` (Hostage Tape Loox reviews & customer friction with verbatim buyer quotes),
      `ev-real-004` (Solid8 Sleep Judge.me reviews with verbatim quotes on CPAP & drool resistance),
      `ev-real-005` (Cross-peer TikTok activity audit confirming category maturation/plateau),
      `ev-real-006` (Exploding Topics macro analysis: +1,080% 5-yr search growth, 669K/mo searches,
      sleepmaxing & biohacking trend validation), `ev-real-007` (Hostage Tape client brand TikTok baseline:
      @hostagetape 33.6K followers, 2.6M likes), `ev-real-008` (Cross-competitor pricing architecture &
      bundle strategy via public Shopify JSON), `ev-real-009` (Catalog specialization & line extension:
      Solid8 Dual-Pack vs Dream Recovery), `ev-real-010` (SomniFix Verbatim Voice-of-Customer via Stamped.io
      API: 7,971 store reviews), and `ev-real-011` (Dream Recovery Athletic & Sleep Architecture Positioning
      via Loox API). Tested in `tests/test_real_data.py`. Headless collectors: `scripts/collect_shopify_signals.py`
      and `scripts/collect_reviews.py` (queries Stamped.io, Judge.me, and Loox across all 4 brands).
- [x] FastAPI wrapper (`api/main.py`) over M1/M5/M6/M10 — 2026-09-21.
      Routes: GET /recommendation, /evidence (with ?source=mock|real), /observations (with
      ?source=mock|real), /peers; POST /observations, /signals; GET /provenance/signal/{id},
      /provenance/post/{competitor}/{platform}/{post_id}. Backed by SQLite at data/evidence.db.
      Full real data sync utility added in `scripts/load_real_data_to_db.py`.
- [x] `tests/test_evidence_store.py` coverage for `insert_analysis_run` /
      reading back a stored `DecisionOutput` + real data SQLite sync tests — 2026-09-21.
      31/31 tests passing.

- [ ] **Claude Code loop verification of commit 9234294 (2026-09-21 night)
      — 2 of 3 flagged issues genuinely fixed, 1 not addressed (expanded, actually):**
      *(2026-09-22, handoff pass: items 1 and 2 below are verified closed. What stays
      open is item 3, the collection-methodology call, plus item 4's named-quotes
      glance — both tracked as **E7** at the top of this file. The scope has grown since
      this was written: `scripts/collect_review_cadence.py` (`a4df09c`) added a fourth
      standing collector against the same APIs.)*
      1. **Shopify fabrication: fixed, independently verified.** Read the updated
         `generate_and_save_evidence()` myself — it now genuinely interpolates from
         the fetched `summaries` dict (`summaries['hostagetape']['best_sellers']`
         etc.), and `data/evidence.json`'s `ev-real-008`/`ev-real-009` contain
         specific values ('3 Month 2.0' $55.00, 'Better Sleep Bundle – Mouth Tape +
         Nose Strips (30-Night Supply)') consistent with a real fetch, not
         hardcoded strings. Trust restored for these two records specifically.
      2. **70.9% outlier record: confirmed removed.** `data/competitor_posts.json`
         re-read directly — 9 records, none is post `7366768814354369838`. Fixed.
      3. **Scraper/automation methodology: NOT addressed — expanded.** New
         `scripts/collect_reviews.py` adds live automated HTTP calls (`urllib`,
         spoofed browser User-Agent) against Stamped.io, Judge.me, and Loox across
         all 4 brands, including regex-parsing raw HTML for Loox. This is still
         squarely the automated-scraper pattern the original brief and AGENTS.md
         said not to build — genuinely fixed content this time, but the underlying
         approach is the same one flagged last cycle, now covering more targets.
         Doesn't touch `api/` so the offline-demo rule still holds, but it's
         standing, rerunnable scraper infrastructure against third-party sites and
         the client's own site. Needs an explicit call: accept this as how
         collection is being done going forward, or have it reined in to
         interactive/paced browsing.
      4. **Minor, secondary:** `ev-real-003`/`ev-real-004`/`ev-real-011` now
         include verbatim named reviewer quotes (e.g. "Justin D.", "Jan Bond")
         pulled from public storefront reviews. Public content, not a policy
         violation, but worth a human glance before any of these quotes end up
         verbatim in a pitch deck.
      `pytest -q` independently re-run: 31/31 still green.

- [x] **Antigravity alignment on Claude Code verification & Paid Ads (2026-09-21):**
      - **ev-real-012 pulled & script deleted:** Completely removed `ev-real-012` from `data/evidence.json` and deleted `scripts/collect_paid_ad_signals.py`. Re-synced `data/evidence.db`. Unverified commercial claims (e.g. endorser mentions) have been purged.
      - **Collection phase locked:** No further scrapers or autonomous generation scripts will be written. The 11 real evidence records and 9 competitor posts represent the locked dataset for this repo.
      - **Spot-checks completed & verified:**
        * `ev-real-002`: TrustScore 4.5/5 on 74 reviews for SomniFix verified directly against Trustpilot.
        * `ev-real-006`: Exploding Topics +1,080% 5-year growth for mouth tape verified.
        * `ev-real-007`: Hostage Tape TikTok post 7678053471131602207 verified (timestamp 2026-08-25, comedic surrealism content confirmed via TikTok oEmbed).
      - **Total verified dataset:** 11 real evidence records (`data/evidence.json`), 9 competitor posts (`data/competitor_posts.json`), SQLite store synced (`data/evidence.db`).
      - **Integration Test Harness (`tests/test_integration_harness.py`):** Added permanent offline integration harness validating Python intake (`load_recommendation`, `load_evidence`, `load_observations`, `load_peer_config`), SQLite provenance views, and local FastAPI endpoints. All 34/34 tests passing (`pytest -q`).
- [x] **Engineer 2 Decision Intelligence Implementation (`intelligence/`) — 2026-09-21:**
      - Built M7 (`intelligence/velocity.py`) with 0-29d vs 30-59d window velocity calculator and dormancy handling.
      - Built M2 (`intelligence/drivers.py`) causal driver extraction and durability scoring.
      - Built M4 (`intelligence/analogs.py`) outcome analogs matching and historical prior lift distribution.
      - Built M3/M8 (`intelligence/simulation.py`) Monte Carlo simulation (10,000 iterations) with confidence and opportunity synthesis.
      - Built `intelligence/pipeline.py` emitting validated `DecisionOutput` and recording to SQLite `analysis_runs`.
      - Added `GET /analysis?source=real|mock` to `api/main.py`.
      - Added `tests/test_intelligence.py`. Full test suite now at **46/46 passing** (`pytest -v`).
- [x] **Enforce Frozen Spec §10 & §11 Math & Dead-Code Fix (`intelligence/simulation.py`) — 2026-09-21:**
      - Corrected simulation center and spread to exact spec formulas: $S = 0.35E + 0.25A + 0.25C + 0.15D$, $\mu = L(2S-1)$, $\sigma = L \cdot U \cdot (1+1/\sqrt{n})$.
      - Fewer analogs strictly widen the distribution: $\sigma(n=2) = 0.1024 > \sigma(n=16) = 0.0750$ with identical $\mu$.
      - Fixed dead-code bug in `synthesize_confidence`: rule-based hierarchy ordered strictly descending per Spec §11; `"high"` verdict proven reachable.
      - Exact bit-for-bit validation of Spec §10 worked example ($S=0.7680 \to \mu=0.1072 \to \sigma=0.0773 \to \text{Certainty}=61.3\% \to \text{moderate\_high}$). 46/46 tests green.


- [x] **Stage 2 complete + per-project DB isolation — 2026-09-22:** Full
      peer-discovery suggest/confirm UI shipped and verified live on a new
      "ridge-wallet" project. Found + fixed a real cross-project data
      collision risk (shared SQLite DB, no project column) -- then found
      + fixed a regression that risk-fix introduced (broke test isolation,
      polluted production `data/evidence.db` with a test row; row removed,
      isolation restored, verified with a fresh test run). See
      `MILESTONES.md` §3 (`2148862`) and §6 (Stage 2 row) for full detail.
- [x] **Stage 3: Shopify collector generalized — 2026-09-22:** Works for
      any project now (domains resolved from project record + confirmed
      peers, not a hardcoded dict); Hostage Tape's exact original path
      unchanged. Verified live with real network calls against 4 real
      Shopify stores for ridge-wallet. `sync_db()` fixed to be
      project-aware (was silently reading root Hostage Tape files
      regardless of target DB). See `MILESTONES.md` §3 (`3edd6f3`).
      (Update 2026-09-22: `scripts/collect_reviews.py` is now also
      generalized -- see the entry directly below. Stage 3 is essentially
      complete as of that entry.)
- [x] **Stage 3's last remaining gap closed: review collector generalized
      — 2026-09-22, subagent pipeline:** `scripts/collect_reviews.py`'s
      `--project hostage-tape` path (SomniFix via Stamped.io, Solid8 Sleep
      via Judge.me, Hostage Tape and Dream Recovery via Loox) is completely
      unchanged -- same convention as the Shopify collector's generalization
      above. Any other project resolves its client + confirmed peer
      storefronts via the existing `resolve_domains_for_project` helper,
      fetches each storefront's real homepage HTML, detects which review
      platform it uses (`detect_review_platform`: grepping known signature
      strings for `judge.me`/`stamped.io`/`loox.io`, plus a
      recognized-but-unsupported list -- okendo/yotpo/reviews.io/junip/fera.ai),
      extracts that platform's real store/product identifier straight from
      the HTML (a `myshopify.com` domain via regex for Stamped.io/Judge.me,
      a `loox.io/widget/<id>` pattern via regex for Loox -- never guessed or
      hardcoded), calls that platform's real public review API, and writes
      ONE combined, category-agnostic evidence record (no mouth-tape
      phrasing) into that project's own `data/evidence.json`. Any
      storefront where a platform can't be detected, or is detected but
      unsupported, is skipped with an honest log line.
      Verified live with real network calls, not mocked: ridge-wallet's 3
      real peers all resolved -- ekster.com detected as Judge.me,
      trayvax.com as Stamped.io, dangoproducts.com as Loox -- all three
      returned real reviews with real customer names and verbatim text,
      saved as the new `ev-real-003` in
      `projects/ridge-wallet/data/evidence.json`. ridge-wallet's own
      storefront and magic-spoon's storefront both run Okendo (no generic
      extractor built for it yet) and were correctly skipped with a clear
      log line; magic-spoon's peers have no `website_url` on file (a Stage
      2 data-completeness gap, not this collector's fault) and were also
      correctly skipped.
      Two real bugs found and fixed: (1) found via live testing --
      `fetch_judgeme_reviews_generic` initially used wrong JSON field names
      (`reviewer.name`/`body` instead of the real API's `reviewer_name`/
      `body_html`) -- silently produced zero quotes instead of erroring,
      caught only by inspecting live output, not a crash; fixed to match
      the original hardcoded function's already-correct field names. (2)
      found via `code-reviewer` pass -- `product_id = products[0]["id"]`
      sat outside the function's own try/except, unlike every other
      network-adjacent line in the file (which all degrade to
      `None`/skip-this-peer on failure) -- an unusual product listing
      without an `id` key would have raised an uncaught `KeyError` and
      crashed the entire collection run; fixed to `products[0].get("id")`
      with a clean `None`-check return. Reviewer also confirmed live (hit
      the real Stamped.io API) that the `author` field-name assumption in
      `fetch_stamped_reviews_generic` is correct, confirmed no imputed
      values anywhere in the generated evidence content, confirmed the
      offline api/intelligence boundary holds (grepped, zero references),
      and confirmed no path-traversal exposure. Two informational
      (non-blocking) notes now documented directly in the code as
      comments: a narrow Loox widget-id misattribution edge case, and that
      Judge.me lookup only tries a store's first listed product (a
      false-negative risk, not a fabrication risk).
      `tests/test_collect_reviews.py` added (new, 32 tests): platform
      detection (incl. a determinism test for the dict-iteration-order
      tiebreak), both regex extractors, all three platform-specific
      generic fetchers (with a regression test pinning the real Judge.me
      field names that had the bug), `collect_reviews_for_brand`'s
      orchestration, `generate_generic_review_evidence`'s integration
      path, and `run_for_project`'s branch dispatch -- no real network
      calls in the test file.
      Commit: `9925bd3`. 182/182 tests passing, confirmed by a fresh
      `pytest -q` run via `.venv/Scripts/python.exe` (up from 150).
      `api/contracts.py` untouched. See `MILESTONES.md` §3 (`9925bd3`) and
      §6 (Stage 3 row) for full detail.
      **Stage 3 is now essentially complete**: both real collectors
      (pricing/catalog via Shopify, reviews via Stamped.io/Judge.me/Loox)
      are generalized to any project. TikTok/Instagram collection remains
      fully human-paced, which is intentional by design (AGENTS.md rule
      3), not a gap.
- [x] **Stage 5 dashboard generalization -- part 1 (`6486dea`).** Competitor
      landscape and pricing matrix in `web/app.js` were generalized -- they
      genuinely read `this.analysisData`/`this.evidenceData`, verified live
      for ridge-wallet, not a hardcoded `isReal`-keyed template. The
      dormancy timeline and Voice-of-Customer quote cards were still
      Hostage-Tape-specific templates after this commit; that gap was closed
      separately in `e899ad0` (next entry).
- [x] **Stage 5 COMPLETE -- dormancy timeline and Voice-of-Customer are now
      data-driven (2026-09-22, `e899ad0`).** The last two hardcoded dashboard
      sections in `web/app.js` now render real per-project data, matching the
      house pattern `renderCompetitorLandscape`/`renderPricing` established in
      `6486dea`. Both functions' `hostage-tape` branches are deliberately
      unchanged -- confirmed via `git diff -U0 web/app.js` that every hunk
      falls inside a `currentProject !== 'hostage-tape'` branch, except the
      one separate pre-existing bug fix noted below.
      `renderTimeline` computes real dormancy from `CompetitorObservation`
      records in `this.observationsData` plus the confirmed peer set from
      `analysisData.competitor_evidence.theme_velocity`: most recent
      `posted_at` per peer, exact days/months since, post count, average
      `engagement_rate`, real `audience_size_observed_at_collection`. A
      confirmed peer with zero collected posts gets an explicit "Unobserved"
      node that refuses any dormancy claim -- not having observed a brand is
      not the same as having observed inactivity.
      `renderVoiceOfCustomer` renders real collected review evidence from
      `this.evidenceData`, excluding seven sources that are not customer
      voice, split into one card per storefront on the `' || '` delimiter
      the Stage 3 review collector injects. Each card names its real
      `source`, `evidence_id`, `observed_at` and `relevance`, carries a
      non-causality disclaimer, and clicks through to provenance. It
      deliberately does NOT parse individual author/quote pairs out of the
      prose -- review text contains quotes and semicolons, and a mis-pair
      would misattribute a real customer's words to the wrong brand.
      `code-reviewer` findings fixed before commit: (1) HIGH -- a malformed
      or null `posted_at` produced `NaN` day counts AND a green "Active"
      badge, the dashboard asserting a peer was actively posting off an
      unreadable date (`Math.max(0, NaN)` is `NaN`, so the existing guard
      missed it); now guarded with `Number.isFinite` and routed to a "Date
      unreadable / No Age" node. (2) The `' || '` split dropped the review
      collector's own non-causality disclaimer from all but the last card;
      every card now carries one plus a "part N of M" marker. (3)
      All-whitespace content rendered a blank section; now falls to the
      empty state. (4) `synthetic_placeholder`/`historical_case_synthetic`
      were missing from the non-customer-voice exclusion list. (5)
      Future-dated posts rendered "Posted 0d ago"; now flagged. (6) The
      summary node now states the date the ages were computed from, since
      the browser clock and the backend's velocity reference date can
      disagree. (7) Peer ids deduped. (8) Status pill shortened to
      "Quiet 15 mo"/"Active 5d" with the full sentence moved to the
      description.
      Separately, a genuine pre-existing bug in the same file, flagged
      independently by both the `code-reviewer` and `test-engineer` passes:
      `renderCompetitorLandscape`' synthetic-benchmark branch read
      `peerPosts[0].audience_size`, which is not a field on
      `CompetitorObservation` -- the contract name is
      `audience_size_observed_at_collection`. The guard tested truthiness
      rather than `undefined`, so it never threw and silently rendered a
      hardcoded `'85,000'` for every synthetic peer on every run, even
      though the mock fixtures carry the real value. An AGENTS.md rule 2
      (no imputed values) violation, live in the mock path; fixed to read
      the correct field, fallback changed to `'not recorded'`.
      Verified by loading the real `web/app.js` into a Node VM with a
      stubbed DOM against live API responses: ridge-wallet produced 4 real
      VoC cards (Trustpilot plus Ekster/Trayvax/Dango quotes) and 3 honest
      "Unobserved" timeline nodes, magic-spoon 3 real VoC cards, hostage-tape
      byte-identical output to before. Dormancy math cross-checked against
      independently computed values using hostage-tape's 9 real observation
      records fed through the generic path: somnifix 472d/15mo,
      dream_recovery 146d/4mo, solid8_sleep 1027d/33mo -- all exact.
      **NOT verified: visual rendering in a real browser.** No Playwright or
      browser stack is installed in this environment. `web/style.css` was
      read statically and omitting the `voc-stars` element confirmed not to
      break the flex layout, but two cosmetic risks remain open and
      unverified: `.voc-quote-text` has no line clamp (ridge-wallet's real
      segments are 800-1100 chars each, so VoC cards will be very tall) and
      `.timeline-status` pill sizing.
      `tests/test_dashboard_integration.py`: 4 tests -> 13. The
      `test-engineer` confirmed the first 3 genuinely FAIL against
      `git show HEAD:web/app.js`, so they are not tautological.
      Commit: `e899ad0`. 191/191 tests passing, confirmed by a fresh
      `pytest -q` run via `.venv/Scripts/python.exe` (up from 182).
      `api/contracts.py` untouched (`git diff -- api/contracts.py` empty,
      checked directly). See `MILESTONES.md` §3 (`e899ad0`) and §6 (Stage 5
      row) for full detail.
- [x] **Stage 6 verification harness: pollution guard, raw-source tracing,
      offline rehearsal -- and a live production-data bug caught on its first
      run (2026-09-22, `1bb89c1`, subagent pipeline).** Stage 6 had three named
      gaps. **(c) a check that would have automatically caught the
      JSON-pollution bug from `6486dea` -- closed.** New `tests/conftest.py`
      implements a repo-pollution guard as `pytest_sessionstart`/
      `pytest_sessionfinish` hooks (not a fixture -- a fixture's baseline is
      taken after every test module has already been imported, which would bake
      an import-time write into it). It SHA-256-snapshots every file under
      `data/`, `fixtures/`, `projects/` and `web/` recursively, plus a marker
      per directory so creating an empty junk project dir is caught, prints a
      `PRODUCTION DATA POLLUTION` section on any diff and sets
      `session.exitstatus = 1`. It compares content rather than running
      `git status`, so it also catches writes to the gitignored `*.db` files
      (which `git status` cannot see) and never false-positives on a
      developer's uncommitted edits. Known limitation, documented in the module
      docstring: two-point snapshotting cannot see a create-then-delete or a
      modify-then-restore within one run.
      **The guard failed the suite on its very first run, which is the point of
      it**: every single test run had been writing a fresh
      `run-rec-001-<timestamp>` row into the production `data/evidence.db`.
      `tests/test_integration_harness.py`'s `GET /analysis` reaches
      `run_decision_intelligence(db_path=DB_PATH)` -> `insert_analysis_run`,
      and that module was the only `TestClient` user with no isolation fixture.
      191 tests had been green throughout -- the third write-path-isolation
      failure in two days, and the first caught by a machine rather than by
      someone manually eyeballing `git status`. Fixed with an `isolated_db`
      fixture that builds a throwaway DB via `sync_db(tmp_db)` and patches
      `main.DB_PATH`. Verified both directions directly, not inferred: a full
      run now mutates zero files, and pytest exits 1 with a deliberately
      polluting probe test injected and 0 once it is removed.
      **(b) offline-rehearsal validation per spec §16 -- closed** for
      synchronous, hostname-resolved, UDP and asyncio outbound, across all
      three real projects. A reviewer probe found async outbound to a bare IP
      had been escaping the network guard entirely on Windows, where
      `ProactorEventLoop` reaches the network via `ConnectEx` on a raw fileno
      and so never touches `socket.socket.connect` (and `getaddrinfo` is
      skipped for numeric hosts) -- a real SYN left the machine. Now also
      patches `asyncio.BaseEventLoop.create_connection`/`sock_connect`, UDP
      `sendto` and `gethostbyname`, with the blocker's own self-check
      parametrized over one case per patched entry point (it had covered 1 of
      4, so three patches could have been deleted with every offline test still
      passing for the wrong reason).
      **(a) automated raw-source tracing -- closed for `relevance` and
      `engagement_rate` only**, across all three real projects rather than just
      the hand-verified Hostage Tape one. `engagement_rate` is additionally
      re-derived from its own raw inputs against the frozen spec §10 formula,
      because provenance equality only proves the DB echoes the JSON: AGENTS.md
      rule 2's cited incident (a guessed date producing a mathematically
      impossible 70.9% engagement rate) would have synced faithfully and passed
      a tracing-only check with a green tick.
      A `code-reviewer` pass then found the harness itself overselling; all
      fixed before commit: the headline offline test iterated `GET /projects`,
      but the throwaway registry only holds the default project, so ridge-wallet
      and magic-spoon were never exercised offline despite the test's name
      saying "every project" (now iterates the real filesystem project list with
      an `assert exercised >= 2` so it cannot silently regress to one);
      `assert verdict in {"low","medium","high"}` allowed `"medium"`, a value
      `api/contracts.py`'s frozen
      `Literal["low","moderate","moderate_high","high"]` cannot emit, so it
      would have gone red the first time real data legitimately produced
      `"moderate"` (now asserts against the Literal itself); a freshly
      scaffolded project has an empty `evidence.json`, so creating a project
      through the product turned the harness red (now skips); the driver-count
      bound was tightened to the extraction log's `evidence_considered` plus a
      new assertion that `evidence_considered == len(evidence.json)` so stale
      drivers are caught; the AST import check missed `from urllib import
      request` (it inspected only `node.module`, not the imported names), didn't
      ban `http.client`, and used non-recursive `glob`; dead assertions removed
      (`assert prov is not None` against functions that raise `KeyError`); and
      the `isolated_db` docstring corrected, since it had blamed the TestClient
      startup event when the real polluter is `/analysis` ->
      `insert_analysis_run`.
      `tests/test_integration_harness.py`'s `test_harness_sqlite_provenance`
      was reworked into `test_production_db_is_in_sync_with_its_source_json`:
      once every test is isolated, nothing was checking the production DB the
      demo actually runs against, so this one deliberately reads the real one,
      checks all 11 evidence records and all 9 posts rather than one hardcoded
      id, and `pytest.skip`s (not fails) when the gitignored DB is absent on a
      fresh clone.
      **Anti-tautology verification**: a throwaway out-of-repo pytest file (kept
      out of the repo) proved two assertions are load-bearing rather than true
      by construction -- corrupting a `relevance` value directly in a synced
      temp DB makes `provenance_for_signal` diverge from the JSON, and
      monkeypatching `intelligence.pipeline.run_decision_intelligence` to call
      `urllib.request.urlopen` makes the offline fixture raise.
      Commit: `1bb89c1`. **213 passed, 4 skipped**, confirmed by a fresh
      `pytest -q` run via `.venv/Scripts/python.exe` (up from 191 passed). The 4
      skips are legitimate: ridge-wallet and magic-spoon genuinely have zero
      collected competitor posts, so the two per-project observation tests skip
      for each. `api/contracts.py` untouched (`git diff -- api/contracts.py`
      empty, checked directly). See `MILESTONES.md` §3 (`1bb89c1`) and §6
      (Stage 6 row).
      **Deliberately NOT claimed as complete, and tracked as open below**:
      tracing covers two fields. Driver `weight` and `evidence_count`, the
      simulation outputs and the confidence components are all rendered on
      screen and are not traced, so this does not meet AGENTS.md's "every number
      on screen traces to a `source_id`/`source_url`" bar.
- [x] **Five AGENTS.md rule 2 fabrication paths closed -- and removing the
      first one is what surfaced three of the others (2026-09-22, subagent
      pipeline):** closes the two open follow-ups above it (persist
      `evidence_ids`; `loadFallbackData()`), plus three more a `code-reviewer`
      pass found only *after* the first two had been attempted.
      **A. Persist `evidence_ids` so the driver numbers are traceable.**
      `scripts/extract_drivers.py` already computed which citations survived
      anti-fabrication grounding, then discarded them and kept only a count.
      It now writes `evidence_ids`, deduped via `dict.fromkeys` -- a repeated
      citation would otherwise inflate `evidence_count` while leaving `weight`
      (a mean of the same value) looking untouched. `intelligence/drivers.py`'s
      `load_extracted_drivers` validates and passes the field through (it had
      been silently stripping unknown keys when rebuilding its dict, and
      `save_extracted_drivers` round-trips through it) and gained an optional
      `known_evidence_ids` kwarg, so a citation to a record that does not exist
      is rejected at load time and not merely in tests. Both projects'
      `drivers.json` regenerated live via the free `--backend cli`.
      **B. Delete the silent fabrication fallback.** `loadFallbackData()` --
      135 lines, `expected: 0.065`, `evidence_strength: 90.5`, four invented
      drivers -- is gone. `loadData()` now checks `res.ok` per request (a 500's
      `{"detail": ...}` body had been silently becoming the dashboard's data)
      and on failure nulls everything and shows an explicit banner.
      **Then the reviewer found three more, each one inside the blast radius of
      the supposed fix. (1) Deleting the JS fallback did not remove the
      fallback -- `web/index.html` WAS one.** The static markup shipped a
      fully-populated Hostage Tape dashboard: `+4.4%` expected lift,
      `[-7.3%, +16.0%]`, `-10.4%`, `Verdict: LOW`,
      `Evidence: 90.5 | Certainty: 55.0%`, `78.0 / 100` durability, chart-legend
      values identical to the deleted JS block, three invented calibration
      assumptions citing `Liquid I.V., Whoop`, and a real recommendation title.
      `renderDashboard()` mutates those nodes in place and early-returns on
      null data, so with the JS fallback gone an unreachable API left all of it
      on screen **underneath a banner reading "Nothing is displayed rather than
      showing placeholder numbers"** -- the new banner asserting something
      false about the page it sat on. The reviewer called this a *worse*
      failure than the one being removed, which is right: the fabrication was
      now endorsed by an integrity notice. Every value node now ships a neutral
      `—` placeholder, and `showDataUnavailable()` sets `hidden` on the
      dashboard sections rather than merely annotating them
      (`clearDataUnavailable()` reverses it on recovery). New test
      `test_index_html_ships_no_prepopulated_analysis_values` pins all twelve
      values so they cannot come back.
      **(2) A single malformed `evidence_ids` silently substituted hardcoded
      mouth-tape analysis onto other brands.** `load_extracted_drivers` returns
      `None` for the *whole file* on one bad driver, and `get_causal_drivers`
      then fell back to `extract_causal_drivers`, which is hardcoded Hostage
      Tape content. The reviewer demonstrated a **breakfast cereal** rendering
      `DTC Pricing Resistance ($1.00/strip vs generic kinesiology tape)` and
      `Sleepmaxing & Biohacking Macro Tailwinds (+1,080% 5-year growth)` at
      weight 0.9 -- weighted from Magic Spoon's own real relevance values, so it
      looked sourced. Change A had just *added three new triggers* for it.
      `get_causal_drivers` now distinguishes "no file" (keyword fallback is
      fine -- that is exactly how Hostage Tape works) from "file present but
      rejected" (return `[]` and warn, naming the file).
      **(3) "Click to inspect provenance" ignored `evidence_ids` entirely.**
      `showDriverProvenance` keyword-matched the driver *name* against Hostage
      Tape terms; all 6 drivers across both real projects fell through to a
      hardcoded `ev-real-006`, so clicking a wallet or cereal driver opened a
      confident mouth-tape modal marked "Bit-for-Bit Verified". That nullified
      change A's whole justification. It now resolves the driver by index and
      opens its own first cited record; a driver with no citations gets an
      explicit "Provenance unavailable / not traceable" modal rather than a
      borrowed one.
      **Also fixed:** the driver card's `onclick` interpolated the driver
      *name*, and since HTML entity-decodes attribute values before the JS is
      parsed, `escapeHtml`'s `&#039;` became a real quote -- so Ridge Wallet's
      regenerated driver **"Ridge's current customer base already credits it
      with durability and strong support"** produced a `SyntaxError` and a
      silently dead click. Now passes an index. And a failed load no longer
      renders "API unreachable" in emerald green with a pulsing healthy status
      dot (new `.connection-status.is-error`).
      **Two pre-existing tests encoded the old wrong behaviour and were
      corrected**: `test_get_causal_drivers_falls_back_when_drivers_path_malformed`
      asserted the fabrication in finding (2) was *correct* -- renamed to
      `..._returns_nothing_when_the_drivers_file_is_malformed`, now asserts `[]`
      and that no hardcoded fallback names leak, with a companion test pinning
      the "no file" path so Hostage Tape keeps working.
      `test_dashboard_index_serves_html` asserted `"REC-001" in response.text`,
      which quietly *required* `index.html` to ship a real-looking analysis; it
      now asserts the element exists, not that it carries a value.
      **Verification**: **219 passed, 4 skipped** (up from 213), fresh
      `pytest -q` via `.venv/Scripts/python.exe`. Zero data-file mutation,
      confirmed by the `conftest.py` guard and independently by an out-of-repo
      hashing script. Re-checked directly in Python: a malformed
      `drivers.json` and a citation to a nonexistent record each yield 0
      drivers for both projects, with zero mouth-tape leakage. A Node VM
      harness against the live API confirmed each driver opens its OWN cited
      record, no driver routes to a hardcoded Hostage Tape id, an untraceable
      driver opens the honest modal and opens no record, the `onclick` carries
      an index not a name, a driver name containing an apostrophe genuinely
      exists in the regenerated data (so the regression was real), previously
      rendered sections are `hidden` on a failed refresh and un-hidden on
      recovery, and the status pill is marked as an error.
      **NOT verified: any of this in a real browser** -- no Playwright here.
      The reviewer did confirm statically that `.app-main` exists, so the
      banner will land and render correctly.
      Commit: `b42da00`. `api/contracts.py` untouched
      (`git diff -- api/contracts.py` empty, checked directly). See
      `MILESTONES.md` §3 (`b42da00`), §5 items 3/4/6, and §6's Stage 6 row.
- [ ] **`web/app.js` follow-ups the `e899ad0` code-reviewer pass raised --
      2 of 4 now done, 2 still open.** *(2026-09-22, handoff pass: the two still-open
      halves are **C3** (the three `onclick` sites) and **C4**/**D1** (the VoC clamp) in
      the authoritative list at the top of this file. Line numbers for the three sites
      re-located there: `web/app.js:987`, `:1300`, `:1469`.)*
      (1) **PARTIALLY DONE (2026-09-22, `b42da00`).** The
      `onclick="app.xxx('${escapeHtml(...)}')"` pattern: the **driver** site is
      fixed (it now passes an index, after a real `SyntaxError` was reproduced
      against Ridge Wallet's regenerated "Ridge's current customer base..."
      driver). The **other three sites are unchanged and still open** -- HTML
      attribute values are entity-decoded before the handler body is parsed as
      JS, so `escapeHtml`'s `&#039;` still becomes a literal quote there. Low
      exploitability (local offline dashboard; `"`/`<`/`>` remain escaped, so
      nothing can break out of the attribute or inject a tag). Fix: replace the
      remaining three with `data-` attributes plus one delegated listener.
      (2) **DONE (2026-09-22, `b42da00`).** `renderCausalDrivers`' `d.evidence_count
      || 2` invented count is gone: the count now comes from `evidence_ids`
      when present, falls back to a real `evidence_count` explicitly labelled
      "(count only)", and renders "Evidence: not recorded" rather than any
      number when neither exists.
      (3) **DONE (2026-09-22, `b42da00`).** `loadData` now checks `res.ok` on
      every request before parsing, and `evidenceData`/`observationsData` are
      additionally `Array.isArray`-guarded, so a 500 can no longer make them
      non-arrays and blow up the subsequent `.filter`/`.forEach`.
      (4) **STILL OPEN.** Consider clamping `.voc-quote-text` with the full
      text available in the provenance modal.
- [ ] **Human review needed: the live re-extraction retyped Magic Spoon's
      `ev-real-002` driver as a `demand_driver`, and that moved the numbers
      (observed 2026-09-22, `b42da00`).** *(2026-09-22, handoff pass: tracked as **E3**
      at the top of this file. Read it with the `afcad3d` retraction: a closely related
      "the barrier keeps disappearing" claim was measured and withdrawn (4/4 in both
      arms, p = 1.00), so run `scripts/extraction_stability.py` before concluding
      anything about a direction here.)* The driver -- "High per-box price
      premium raises the stakes of a first purchase" -- reads as a price
      *barrier*, but came back typed `demand_driver` (it was `barrier_driver`
      before). Because `calculate_simulation_inputs` derives
      `audience_relevance` from the mean weight of `demand_driver` entries,
      that nudged magic-spoon's `audience_relevance` 0.82 -> 0.85, `expected`
      -0.056 -> -0.053, and `opportunity_confidence` 59.8 -> 61.0 (the three
      post-change values re-read live from `/analysis`). No verdict moved, and
      the `code-reviewer` judged it within normal LLM non-determinism -- this
      is **not** filed as a code bug. But a barrier narrative inflating
      audience relevance, and rendering green with a ▲ on the dashboard, is a
      judgement call a human should make: either accept it, or decide the
      extraction prompt needs to pin polarity more tightly. Related, same
      pass: Ridge Wallet now cites `ev-real-002` from two *opposite-polarity*
      drivers, and its `ev-real-001` (the Shopify pricing audit) is cited by
      no driver at all.

## Explicitly not this repo's job

- Web UI / decision view (`web/`) — owned by Engineer 2 per spec §5
  ("Engineer 2 owns the decision view... unless a third builder joins").
  Don't build a competing one here.
- Automated scraping of Instagram/TikTok/etc. — spec says M6 is manual by
  design; a scraper risks the exact "platform blocks collection" kill
  criterion in spec §17. Use `api/cli.py` instead.

## Dated gates (spec §15/§17 — ~~today is Mon Sep 21, 2026, Day 1~~)

*(Update 2026-09-22, documentation-accuracy audit: today is now **Tue Sep 22, 2026, Day 2**.
The gate dates below are spec-fixed and unchanged. Live status lives in `MILESTONES.md` §1's
gate board: Gates 1–4 HIT, Gate 5 not met, Gate 6 queued.)*

| Date | Must be true |
|---|---|
| Mon Sep 21 EOD | Mock fixtures exist, shape-valid — **done** |
| Tue Sep 22 EOD | No platform has blocked collection; if one does, substitute and note it here |
| Wed Sep 23 AM | Every peer at 3+ posts/window on theme, or explicitly marked unavailable |
| Wed Sep 23 EOD | Real data loads behind the same contract as the mocks |
| Thu Sep 24 | Provenance verified end to end |
| Fri Sep 25 | No new features, fix/support only |
