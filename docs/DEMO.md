# Demo script: from fault to repair

About ten minutes. Needs the API with `requirements-runtime.txt`, the trained simulator
models (`python -m app.ml.pipeline all`) and the demo corpus loaded on the Knowledge Base
page. Accounts share `DEMO_USER_PASSWORD` from `backend/.env`.

1. **Operations manager** (`ops@meridian.example`) → **Live Monitoring**. Set speed to 1×,
   press **Start simulation**, pick **P-104**, choose **Accelerated bearing wear** at a
   moderate severity and press **Inject fault**. At 4× speed the machine fails in about a
   minute, which leaves little time to follow along.
2. **Alert Inbox**: within a few readings an excessive-vibration alert arrives with the
   sensor evidence; a "Critical failure risk" alert from the model follows.
3. **Agent Control Center**: an investigation has started on its own. Open it to watch
   triage, diagnosis, data analysis, planner, critic and scheduler fill in, each with
   its evidence and citations.
4. **Engineer** (`engineer@meridian.example`): the run waits for review. Read the ranked
   hypotheses, critic checks and draft work order. Approve, reject, or send it back with
   feedback such as "not imbalance, check the bearing".
5. **Technician** (`technician@meridian.example`) → **Work Orders**: open the approved
   order, press **Start**, tick the checklist (steps come from the cited manual section),
   then **Complete** with notes, cost and whether the diagnosis was correct. The machine
   returns to running, the bearing leaves spare-parts stock, and the repair is added to
   the knowledge base for future investigations.
6. **Maintenance Copilot**: ask "Why is P-104 flagged?" or "Which machines are at risk in
   the next 48 hours?". Answers stream with numbered sources.
7. **Analytics**: MTTR, costs, alert precision and agent accuracy now include the repair.

Press **Reset** on Live Monitoring to return the fleet to healthy.

Everything shown is simulated or replayed from public benchmarks, and the agents run in
demo mode (no language model) unless `LLM_PROVIDER=anthropic` is set.
