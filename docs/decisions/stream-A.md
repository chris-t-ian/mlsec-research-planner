# Stream A decision log

Decisions taken autonomously in Stream A (graph, `src/mlsec_planner/agent/`). One entry per
decision: date, question, options, choice, reason. Decisions Chris made himself are in the
session prompts, not here.

## Notes for other streams

- **Stream D (UI), 2026-12-09:** never resume Gate 1 with `Command(resume=None)`: LangGraph
  1.2.24 treats `None` as "no resume value" and fails inside `pregel/_loop.py`
  (`UnboundLocalError`) before the node runs. Send a `Gate1Decision` or its dict.

## Decisions

### D1: Judge confidence cap
- Date: 2026-12-09
- Question: The contract validator rejects "no_prior_work_found + failed source + high" but does not lower it; who lowers?
- Options: (1) node applies exactly the validator's rule; (2) catch the ValidationError and retry with "medium".
- Choice: (1) `_effective_confidence` mirrors decision 1 only, no other caps; `judgement.confidence` keeps the LLM's value.
- Reason: catching a ValidationError would hide unrelated contract violations; no new rule is introduced.

### D2: Judge on an empty JudgeContext
- Date: 2026-12-09
- Question: Call the judge LLM when no paper was retrieved?
- Options: (1) call it as usual; (2) build a "no prior work" judgement in code.
- Choice: (1).
- Reason: `NoveltyAssessment.judgement` is "as returned by the LLM"; records never fake LLM output.

### D3: Judge retry refused or failed after a first answer
- Date: 2026-12-09
- Question: The single judge retry is refused by the budget guard or fails; what is kept?
- Options: (1) keep the first answer if its references are valid, with its failed quotes; (2) drop it.
- Choice: (1), `judge_retries=0`, status from the guard (BUDGET_EXHAUSTED / FAILED) so the run ends in a partial report.
- Reason: decision 7 drops answers only for invalid references; a quote failure is recorded, not fatal.

### D4: Judge retry message
- Date: 2026-12-09
- Question: How does the retry name the problems?
- Options: (1) second single-shot call: first user message + `judge_retry.md` with the problems; (2) multi-turn with the rejected answer.
- Choice: (1); the problems (they quote the judge's output, which may echo retrieved text) are spotlighted.
- Reason: `guarded_call` is (system, user); spotlighting rule for anything derived from untrusted text.

### D5: Judge retry budget accounting
- Date: 2026-12-09
- Question: The retry's guard must count the first attempt's spend, which is not yet in state.
- Options: (1) pass a state view with the first call's LLMCalls appended; (2) add a parameter to `guarded_call`.
- Choice: (1).
- Reason: keeps the documented `guarded_call` signature; same arithmetic.
