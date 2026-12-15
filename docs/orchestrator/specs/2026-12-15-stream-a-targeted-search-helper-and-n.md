# Stream A: targeted search uses the shared passage helper; N in the second-pass summary (2026-12-15)

Base: main at 91953b7 (worktree mlsec-planner-A, branch stream-a, fast-forwarded to main first).
Tier: free (plumbing). Read docs/autonomy.md first.

## Goal
1. Remove the copied local-KB mapping. Stream B merged a public helper:
   `from mlsec_planner.tools.sources.local_kb import chunk_to_passage`
   (field-for-field equivalent to `_passage` in src/mlsec_planner/agent/planner/targeted_search.py:83-99,
   confirmed by the reviewer). Replace `_passage` with the helper and drop the local
   `MAX_PASSAGE_CHARS` copy (targeted_search.py:47) if nothing else uses it. Remove the
   "if stream B changes that mapping, this copy must follow" note from the decision log or
   mark it resolved. Expected visible effect: cut chunks now log the INFO "chunk cut" line.
2. The UI (stream D) cannot render "No prior work found among N papers judged" for the second
   pass because `_summary` (targeted_search.py:179-187) carries no N. Add the number of papers
   judged, computed exactly as the judge step's label computes N (find it in nodes.py /
   contracts; do not invent a second counting rule), e.g. `"n_papers_judged": int`, to
   `_summary`, so both `first_assessment` and the second summary carry it. No contract change.

## Acceptance
- Existing targeted-search tests unchanged and green; one test that the summary's N equals the
  N in the judge label for the same assessment (incl. no_prior_work_found).
- `uv run just test` green in the worktree; no assertion loosened.
- Decision log entry in docs/decisions/stream-A.md.

## Do not touch
contracts.py, prompts/, config/, benchmarks/, app/, tools/sources/, CLAUDE.md,
docs/autonomy.md, docs/handoff.md, .claude/. No paid runs, no network.

## Planned stop
After the commit(s) with tests green: report commit range, test counts, the N source.
Stop and report if N is not derivable without a contract change.
