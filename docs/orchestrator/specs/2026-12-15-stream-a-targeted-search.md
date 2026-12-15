# Spec 2026-12-15 stream-a: targeted in-paper search before a second judge pass (option 1)

Chris 2026-12-15: option 1 with target terms from the planner (a). Contracts v1.0.7
(PlanOut.target_terms) and planner.md (target_terms field + q3 query naming the targets,
4dc67d7) are on main. Evidence: docs/proposals/2026-12-15-dev01-targeted-search-vs-mmr.md
(offline ranks; paid replay: dev-01 21/21 already_done with #36/#19 added, trap #5 0/27).

Hard rules: no real LLM/network call (fakes only); no change to contracts.py, prompts,
settings.yaml, benchmarks, CLAUDE.md, docs/autonomy.md, docs/handoff.md, .claude/. If the
design needs a contract change (e.g. to keep two assessments for one plan), STOP and report
the smallest proposal. Never delete, skip or loosen a test. Never read benchmarks/novelty/test*.yaml
or planted_o3_heldout.yaml. Do not open data/index in tests (fake index).

1. Planner node: after PlanOut validation, keep only target_terms that occur in the idea
   text the plan was made from (casefold, whitespace collapsed, NFKC; whole-token match, so
   "Adult" matches "Adult?" but not "Adulthood"). Dropped terms: logging warning + one event via
   EventSink. This is the security guarantee that search arguments come from the user's idea,
   never from retrieved text (on a pivot the planner sees earlier results).
2. Trigger (after the judge, before routing on): the current plan's assessment is
   PARTIALLY_DONE, uncovered_dimension == "target", the filtered target_terms are not empty,
   and no targeted search ran for this plan yet. Otherwise unchanged routing.
3. Targeted search: papers = the first 2 entries of closest_work whose paper is in the local KB
   (external-only papers have no chunks: skip, say so in the event). Per paper and per term
   (max 4 terms): hybrid retrieval restricted to that paper (Chroma where arxiv_id + BM25
   predicate, reuse retrieval code; no LLM stage), keep top 2 chunks per query; dedupe; drop
   passages already in the judge context. Through the local_kb source/deps that exist (inject,
   no globals). No new passages -> no second judge pass.
4. Second judge pass: append the new passages (normal Passage, source local_kb, section set)
   to the judge context, budget guard for the judge phase first, then the real judge node once
   (its own single retry rule unchanged). The second result is the plan's assessment; keep the
   first visible for the report/trace if the contracts allow it without change (otherwise
   log both in the event and report). Quotes are checked as always.
5. Setting: planner.targeted_search_enabled: bool = True in config.py (code default); do not
   edit settings.yaml (the orchestrator adds the key on main). Off -> graph as today.
6. Events: one progress event per targeted search (terms, papers, chunks added) and one for
   the second judge pass, so the UI can show it; no UI change in this spec.

Tests (fake LLM + fake index): term filter (kept, dropped, word boundary, pivot plan uses its
own idea); trigger matrix (verdict x uncovered_dimension x terms x already-ran); search adds
only new chunks of the chosen papers, max counts respected; no new chunks -> single judge
pass; second pass result is the assessment; budget exhausted -> no second pass, writer path
as today; flag off -> unchanged graph; recorded-event content; architecture test green.

Done = uv run just test green; report <= 15 lines (commit range, files, tests, how the first
assessment is kept, open issues); decisions in docs/decisions/stream-A.md.
