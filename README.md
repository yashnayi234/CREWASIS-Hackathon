# MARLOWE

**The Frontline Agent.** Every consumer who calls. Every email they send. Ranked, decided, acted on.

Built for the CREWASIS Hackathon 2026 (Sep 14 to Sep 25).

---

## The problem

CREWASIS reads what consumers say in public. Reviews, TikTok, forums, packs. Hazra ranks it, Winston answers questions about it.

But the highest-intent consumer signal a brand owns never reaches the platform. It arrives by phone and by email, straight from the consumer to the care team. A parent calls about a formula reaction. A customer emails asking whether a claim on the label applies to them. That contact gets handled by a BPO agent, tagged with a six-option dropdown, and filed. R&D never sees it. Regulatory never sees it. Insights never sees it.

Three things are true about that channel at once:

1. It is the cleanest signal in the category. Nobody calls a 1-800 number to farm engagement.
2. It is proprietary. No social listening vendor can buy it, scrape it, or reconstruct it.
3. Nobody who has it can read it. Zendesk and Sprinklr store the transcript. Neither knows what "sensitive tummy" means in pediatric nutrition.

Voice-and-email-to-the-brand is the fourth modality Hazra is missing, and it is the only one a competitor cannot replicate.

## What MARLOWE does

MARLOWE answers the call and the email, extracts a structured record from it, clusters those records into category themes, ranks them against the public signal CREWASIS already has, proposes the next action with evidence attached, and executes the approved ones through tools.

Then it measures whether the action worked and writes the result back.

The demo story, running on synthetic pediatric nutrition data:

```
call in  ->  structured contact  ->  cluster (340 contacts / 30 days)
         ->  cross-ref: "sensitive tummy" reviews +47% YoY
         ->  3 ranked actions with evidence
         ->  human approves 2, rejects 1, edits 1
         ->  R&D brief drafted, Regulatory task opened, consumer email queued
         ->  30d later: contact volume on that theme measured
```

## Agents

Named to fit the platform. Hazra reads. Winston answers. Marlowe listens.

### Marlowe (intake)

Handles the live call or the inbound email. Resolves routine contacts on its own. In the same pass it extracts a typed record:

```python
class Contact(BaseModel):
    sku: str | None
    need_state: NeedState          # sensitive_tummy | calm_digestion | reflux | ...
    symptom: list[str]
    claim_referenced: str | None   # the on-pack claim the consumer invoked
    lot_code: str | None
    sentiment: float
    adverse_event: bool            # hard flag, never inferred loosely
    confidence: float
    transcript_span: tuple[int, int]   # evidence pointer, always populated
```

Regulated fields are never guessed. If Marlowe cannot fill `lot_code` or is unsure about `adverse_event`, it asks the consumer or escalates. No confident nulls.

### Hazra+ (ranking)

Embeds contacts, clusters them with HDBSCAN, scores each cluster:

```
score = volume × velocity × severity × evidence_strength
```

Four terms, all visible in the UI, no hidden weights. Clusters are then joined against the public signal already in CREWASIS so a care-line spike and a review-trend spike show up as one theme instead of two.

### Winston (decision)

Takes the ranked themes and proposes next actions. Each action carries a rationale, an owner, an impact estimate, and a list of contact IDs you can click through to the actual transcript span. Not "here is the insight." Three concrete things somebody could do on Monday.

### Executor

Runs approved actions through approved tools. Every tool is mocked in this prototype and every call is logged to the trace.

```
send_consumer_email      create_formulation_brief
open_regulatory_task     update_reply_policy
escalate_to_human        notify_team
```

### Outcome agent

Fires 30 days after an executed action and measures whether contact volume on that theme moved. Writes the result back as a labeled outcome.

This is the part that compounds. Every handled contact improves the ranking. Every approval and every rejection is a training label. A year in, the system knows which recommendations this specific brand acts on and which it ignores.

## Human control

Routing is by risk, not by model confidence alone. Confidence gets a vote, not a veto.

| Tier | Examples | Behavior |
|---|---|---|
| Auto-execute | Routine consumer replies, internal notifications, tagging | Runs, logged, reversible |
| Approve first | Claims, formulation, retailer-facing, public statements | Queued with a diff view and an edit box |
| Human only | Adverse events, anything Marlowe flags as regulated | Agent drafts. Agent never sends. |

The approval queue is a first-class screen, not a modal. It shows what the agent wants to do, what evidence it used, what it is unsure about, and what it chose not to do. Rejections are captured with a reason and fed back to the outcome agent.

Every run produces a trace: which agent acted, which tool it called, which evidence it read, what confidence it had, why it picked that action over the alternatives. The trace panel replays the run step by step.

## Architecture

```
┌─────────────┐
│ voice / email│  Twilio SIP + Realtime API, IMAP poller
└──────┬──────┘
       │
┌──────▼──────┐
│   MARLOWE   │  intake, structured extraction, live resolution
└──────┬──────┘
       │
┌──────▼──────┐
│   HAZRA+    │  embed -> cluster -> score -> join public signal
└──────┬──────┘
       │
┌──────▼──────┐
│   WINSTON   │  ranked actions + rationale + evidence links
└──────┬──────┘
       │
┌──────▼──────┐
│  APPROVAL   │  LangGraph interrupt(). Blocks until a human resolves it.
└──────┬──────┘
       │
┌──────▼──────┐
│  EXECUTOR   │  mocked tool calls, all traced
└──────┬──────┘
       │
┌──────▼──────┐
│   OUTCOME   │  30d measurement, written back as a label
└─────────────┘
```

The whole thing is one LangGraph graph with checkpointing. The approval gate is a native `interrupt()`, so state survives the wait and a human can resolve it hours later without the run falling over.

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Voice | OpenAI Realtime API, Twilio SIP for a real number | Fastest path to a call that actually connects on stage |
| Fallback voice | LiveKit Agents + Deepgram + ElevenLabs | Swap in if Realtime latency is bad on conference wifi |
| Orchestration | LangGraph | Checkpointing and `interrupt()` give the approval gate for free |
| Extraction | Pydantic structured outputs | The contact schema is the core artifact. Strict types or nothing. |
| Store | Supabase Postgres + pgvector | Contacts, clusters, evidence links, trace events, outcomes |
| Clustering | sentence-transformers + HDBSCAN | Density-based, no k to guess |
| Scoring | Plain Python function | Judges trust arithmetic they can read off a slide |
| API | FastAPI | Thin |
| Console | Next.js on Vercel | Three panes: live contacts, signal board, approvals + trace |
| Styling | CREWASIS palette, Geist | `#7D66EC` `#1A1825` `#75FCDE`. Looks like it already ships. |

Nothing here touches CREWASIS production systems, source, prompts, ranking logic, or client data. Every integration is mocked. Every row of data is synthetic.

## Repo layout

```
marlowe/
├── agents/
│   ├── marlowe.py          intake + extraction
│   ├── hazra_plus.py       clustering + scoring
│   ├── winston.py          action proposal
│   ├── executor.py         mocked tools
│   └── outcome.py          30d measurement
├── graph/
│   ├── build.py            LangGraph assembly
│   ├── state.py            shared state schema
│   └── gates.py            risk tiering + interrupt logic
├── schemas/
│   └── contact.py          the Pydantic models
├── data/
│   ├── generate.py         synthetic contact generator
│   └── seed/               500 pre-generated contacts, 8 themes
├── api/                    FastAPI
├── console/                Next.js
└── docs/
    ├── DEMO.md             the 10-minute run sheet
    └── ARCHITECTURE.md
```

## Running it

```bash
git clone <repo> && cd marlowe
cp .env.example .env          # fill in your own keys

# backend
uv sync
uv run python data/generate.py --seed 42 --n 500
uv run uvicorn api.main:app --reload

# console
cd console && pnpm install && pnpm dev
```

Open `localhost:3000`. Without Twilio configured, the call step replays a recorded transcript through the same graph, so the demo works offline.

Secrets live in `.env` and nowhere else. No keys in the repo, no keys in the deck, no keys in a screenshot.

## Data

500 synthetic contacts across 8 pediatric nutrition themes, generated with a fixed seed so clustering is reproducible between runs. Transcripts are LLM-generated from theme templates with varied phrasing, caller mood, and detail completeness. Roughly 6% carry an adverse-event flag so the human-only path fires during the demo without being staged.

No real consumer data, no client data, no scraped reviews. The public-signal numbers in the cross-reference view come from the CREWASIS overview deck.

## Demo run sheet

Ten minutes, one continuous story. Full version in `docs/DEMO.md`.

1. Live call to Marlowe. Parent reports an infant reacting to a new formula. The structured record fills in on screen as the call happens, adverse-event flag raised.
2. Signal board. That contact joins a cluster of 340 over 30 days, ranked second, public review trend overlaid.
3. Winston proposes three actions. Expand the evidence panel, click through to real transcript spans.
4. Approval queue. Approve two, reject one with a reason, edit the third before approving.
5. Executor fires. Mock Slack to R&D, mock task to Regulatory, consumer email drafted and held.
6. Trace replay. Whole run, agent by agent, tool by tool.

A recorded backup of step 1 ships in the repo. Conference wifi is not a demo strategy.

## Cut order

Eight days, so the descope order is decided up front:

1. Outcome agent becomes a static mock screen
2. Live telephony becomes the recorded call
3. Clustering becomes hand-assigned clusters over the same seed data

The approval queue and the trace panel never get cut. They are the answer to "how do humans stay in control" and "make agent behavior traceable," and those are the two things the brief asks for most directly.

## If CREWASIS builds this

Pilot with one existing client's care inbox. Email only, no voice, 90 days, zero consumer-facing sends. Shadow mode: agents propose, humans do everything.

Measure one number. Time from first consumer contact on an emerging issue to a decision being made by the brand team. That is the gap MARLOWE exists to close, and it is measurable from day one without changing anyone's workflow.

Voice comes after the email loop earns trust. Adverse-event handling stays human-only until Legal says otherwise, and probably after that too.

## Team

<!-- names, roles -->

## Notes

Prototype built for the CREWASIS Hackathon 2026. Not production code. Not affiliated with CREWASIS beyond the hackathon. All integrations mocked, all data synthetic.
