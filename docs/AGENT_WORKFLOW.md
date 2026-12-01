# Agent workflow

Code: `backend/app/agents/` (`graph.py` nodes, `tools.py` evidence gathering, `llm.py`
providers, `service.py` threading and checkpoints, `evaluate.py` offline measurement).

## Graph

```
START → triage → diagnosis → data_analysis → planner → critic ─┬─ proceed → scheduler → human_review ─┬─ approve/reject → finalize → END
                    ▲                                          │                                      │
                    └────────────────── revise ────────────────┘                                      │
                    └──────────────────────────── revise with engineer feedback ─────────────────────┘
```

| Node | What it does | Evidence it uses |
|---|---|---|
| Triage | Reads the alert and machine context, sets priority | Alert, machine, latest predictions |
| Diagnosis | Ranks five fault modes; queries the knowledge base for each | Hybrid retrieval over manuals, fault codes, repair history |
| Data analysis | Scores each fault mode against the sensor pattern of the last 60 readings | Load-compensated residual trends; step-vs-ramp shape |
| Planner | Creates the draft work order: procedure steps parsed from the cited manual section, safety sections, parts with stock, citations | Manual sections, parts table |
| Critic | Blocking checks: confidence ≥ `agents.min_confidence`, telemetry support, ≥ 3 procedure steps, every citation resolves to a stored passage, the narrative cites only retrieved sources, lockout/tagout present. Advisory: lead over runner-up, parts in stock | The draft and the database |
| Scheduler | Picks the earliest technician with the matching skill on shift | Technicians, shifts, open work |
| Engineer review | `interrupt()`: the run pauses until an engineer approves, rejects or revises | — |
| Finalize | Records the outcome; approval releases the work order | — |

Hypothesis confidence = 0.65 × telemetry score + 0.35 × retrieval score. If blocking
checks fail the critic sends the run back to diagnosis, up to `agents.max_revisions`
times; after that the draft goes to the engineer marked **low confidence** rather than
being retried forever.

## Engineer feedback

Revising with feedback re-enters diagnosis. Phrases such as "not imbalance" exclude a
fault mode (the negation must be in the same clause); naming a fault mode adds 0.25 to
its score. The revision count and feedback are stored on the execution.

## State and persistence

- Every node writes an `agent_messages` row (input summary, decision, evidence), visible
  on the investigation page.
- LangGraph checkpoints go to `backend/data/agent_checkpoints.db` (SqliteSaver), so a run
  paused for review survives an API restart. Tests use an in-memory saver.
- Runs execute on a thread pool; alerts at the severities in
  `agents.auto_trigger_severities` start a run automatically, one per alert.

## Language model

`llm.py` exposes one interface with two providers:

- **demo** (default): no model call. The narrative is a template filled from the
  hypotheses and retrieved passages, and the UI labels it "Demo mode".
- **anthropic**: Claude via the Anthropic SDK, JSON-schema structured output, refusal and
  `max_tokens` checks; the narrative may cite only passage ids it was given (enforced by
  the critic). Document and telemetry text is wrapped as untrusted data. Billed per token
  and **not exercised during the build**.

Diagnosis and planning are deterministic in both modes; the model only writes the
narrative. That keeps the evaluated part of the workflow independent of the provider.

## Measurement

`python -m app.agents.evaluate` (results in `backend/data/diagnosis_evaluation.json`):
2,657 simulated fault cases, 99.9% top-1 fault identification from telemetry alone.
The simulator and the heuristics were developed together, so this is a consistency
check, not a claim about real machines.
