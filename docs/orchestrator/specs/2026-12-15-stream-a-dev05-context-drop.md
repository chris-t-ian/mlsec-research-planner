# Stream A: why dev-05's expected papers miss the judge context (offline analysis, 2026-12-15)

Base: main (worktree mlsec-planner-A, branch stream-a, fast-forwarded to main first).
Tier: free (offline analysis, ranking code). No paid run, no network. Read docs/autonomy.md first.

## Finding
Dev eval runs/eval/20261215-143923 (main checkout; gitignored, read it from
/Users/chris/Desktop/Weiterbildung/MLsec-research-planner/runs/eval/20261215-143923/):
dev-05 (expected_ids any_of arxiv:2403.06634, arxiv:2403.09539; acceptable already_done)
got partially_done x2 and no_prior_work_found x1. In all 3 runs `expected_in_literature` is
true but `expected_in_context` is []. So the papers are found and then dropped before the
judge. dev-01 had the same pattern before targeted search.

## Questions to answer (report, no behaviour change)
1. Where are they dropped: dedupe/merge, `build_judge_context` paper ranking
   (`planner.judge_paper_ranking`), the `judge_max_papers` cut (30), passage selection
   (`judge_max_passages_per_paper`), or because they are external-only (no local-KB chunks,
   only abstract; is the abstract present)? Use whatever the run stored (records, events,
   checkpoints if kept, the LLM replay cache is not populated for this run) and, where data
   is missing, rebuild offline from the merged literature with the real ranking code and
   fakes. If the merged literature list is not recoverable from stored data, say so and
   name the smallest free logging change that would make the next eval record it.
2. Their rank and score among the merged papers under the current ranking; what rank
   cutoff would keep them.
3. Whether targeted search could help (it only searches local-KB chunks of the first two
   closest_work papers; are these papers in the local KB at all? check index metadata or
   data/papers.yaml read-only).
4. Options, each with expected effect and tier: ranking-code change (free), parameter in
   docs/autonomy.md section 3 range (guardrailed: needs replay evidence, T1-T8, freeze
   Dec 18), worker/judge prompt (section 4), or ground-truth question (Chris).

Write the analysis to docs/proposals/2026-12-15-dev05-context-drop.md. Code changes only
for analysis scripts if needed (scripts/, with offline tests); no change to ranking or
settings in this task.

## Do not touch
contracts.py, prompts/, config/, benchmarks/ (read dev.yaml only; never test*.yaml or
planted_o3_heldout.yaml), app/, tools/sources/, CLAUDE.md, docs/autonomy.md,
docs/handoff.md, .claude/. No `just ingest`, no index rebuild, no network, no paid calls.

## Planned stop
After the proposal file (and any script commit) with `uv run just test` green: report
commit range, the drop point, and the options.
