# Spec 2026-12-14 stream-a: dev-01 retrieval check (offline, free)

Decision Chris 2026-12-14 (after judge replay v1.3, docs/proposals/2026-12-14-judge-replay-v13.md):
look at retrieval before any judge prompt iteration.

## Question
dev-01 reaches already_done only 11/21 times; 9 of 10 partially_done answers name `target` as the
uncovered dimension (on Dec 11 the judge wrote "specific dataset/generator combination: TVAE on
Adult"). The Dec 10 check found that no retrieved passage of the expected paper arxiv:2508.21146
mentions Adult in 8 runs. Is the judge's `target` answer correct given what it is shown, and
where is the evidence lost?

## Steps (all offline, read-only)
1. Read the dev-01 entry of benchmarks/novelty/dev.yaml (idea text, expected/neighbour ids, notes).
   Never open benchmarks/novelty/test*.yaml.
2. For the 7 dev-01 contexts of the replay (list in docs/proposals/2026-12-11-judge-replay.md /
   2026-12-14-judge-replay-v13-table.md) and every other stored dev-01 run under
   /Users/chris/Desktop/Weiterbildung/MLsec-research-planner/runs/{bakeoff,e2e} (open sqlite with
   `mode=ro&immutable=1`; skip a db with a non-empty -wal, as scripts/check_saturation.py does):
   - every passage of the expected and neighbour papers in the merged literature: passage id,
     source (local_kb chunk / arXiv abstract / OpenAlex abstract ...), length, whether it mentions
     Adult (case-insensitive "adult"), TVAE, CTGAN, the generator/dataset terms of the idea;
   - which of them entered the judge context (planner.judge_max_passages_per_paper = 3,
     judge_max_papers = 30) and their rank within the paper and the paper's rank overall.
3. Local KB: is arxiv:2508.21146 in the local KB with full text? Do its chunks mention Adult?
   Query the existing index read-only. If opening the Chroma store could write to it, copy the
   store to a temp dir (scratch / tmp_path) and open the copy. No ingest, no index rebuild, no
   network, no fixture recording.
4. Counterfactual (no LLM): with judge_max_passages_per_paper 1..5 (section 3 range), would an
   Adult-mentioning passage of 2508.21146 reach the judge context? Use the real
   build_judge_context / passage selection code, as scripts/check_saturation.py reuses it.

## Output
`docs/proposals/2026-12-14-dev01-retrieval-check.md`: per run one row (expected paper retrieved?
which sources? any passage mentioning Adult retrieved? in judge context? rank), the KB finding,
the counterfactual table, and a conclusion that separates: (a) evidence not in any retrievable
text we have (then the judge's `target` is rule-conform), (b) retrieved but cut before the judge
(selection/ranking; a section 3 parameter or ranking code may fix it), (c) in the context but the
judge ignores it (prompt; section 4). Options, with what each costs and who decides (ingest and
KB content are Chris only; parameter changes need T4 acceptance with paid repeats, which need
Chris's go while section 5 is inactive).

## Files
New `scripts/check_dev01_retrieval.py` (or a general `--idea` option; your call, log it) and an
offline test with fake checkpoints. Reuse existing code; do not re-implement dedupe or ranking.
Do not touch: contracts.py, config/settings.yaml, prompts, agent/ node logic, benchmarks/,
tools/sources/, app/, the KB/index files.

## Acceptance
No network, no LLM, no key read. Deterministic output. `uv run just test` green. Decisions in
docs/decisions/stream-A.md.

## Planned stop
After the proposal and commits. Report max 15 lines: commits, test counts, the conclusion
(a/b/c with evidence), open questions.
