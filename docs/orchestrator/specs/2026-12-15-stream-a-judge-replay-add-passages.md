# Spec 2026-12-15 stream-a: judge replay with added passages (option 1 test)

Source: docs/proposals/2026-12-15-dev01-targeted-search-vs-mmr.md. Chris wants to know whether
the judge, given a targeted in-paper search result, quotes the real evidence (arxiv:2508.21146
#36:0 dataset table, #19:0 baselines) and not the trap (#5:0, Related Works about another
paper), and whether dev-04 / dev-03 keep their verdicts. Free plumbing; the paid replay needs
Chris's go.

Hard rules:
- No real LLM call. Run the script only with --dry-run.
- Never read benchmarks/novelty/test*.yaml or benchmarks/novelty/critic/planted_o3_heldout.yaml.
- Do not touch contracts.py, prompts, settings, model IDs, benchmarks/.
- Added passages reach the judge only through the existing judge_prompt spotlighting
  (messages.py); no new path for text into a prompt.
- Do not open data/index (Chroma or BM25). Passage text comes from data/processed/<id>.jsonl.

Deliver: a new option in scripts/replay_judge.py.

    --add-passages FILE   (YAML)

    # one entry per idea id; applies to every --context whose idea is that benchmark item
    - idea: dev-01
      paper: arxiv:2508.21146
      chunks: ["2508.21146:36:0", "2508.21146:19:0", "2508.21146:5:0"]

1. Loader: Pydantic model, unknown keys are a setup error; every chunk id must exist in
   data/processed/<paper>.jsonl (setup error otherwise, before the first call). Idea ids
   are resolved against --benchmark like the existing idea id per context.
2. Passage building: kind "chunk", source local_kb, passage_id in the local KB form
   (`arxiv:2508.21146#36:0`, same function as check_dev01_retrieval.chunk_passage_id or the
   local_kb source), text verbatim from the jsonl (contract max length applies; too long =
   setup error), section from the jsonl, score None.
3. Context change: append the passages to that context's JudgeContext after the existing
   ones; skip a passage whose id is already in the context (report it as "already present").
   If the paper is not in context.papers, add a PaperRef built from the jsonl metadata
   (title, year, authors as the contract allows). The added passages are NOT subject to
   judge_max_passages_per_paper (report the per-paper count after adding). The stored
   checkpoint stays read-only; the change is in memory only.
4. Report (Markdown + JSON, existing format extended): per run, the verdict and, for each
   quote, its passage id with a marker "added" for added passages; a per-config summary of
   how many runs cite each added passage id. Plus per context: passages added / already present.
5. --dry-run shows the added passages per context (ids, section, length) and the worst case
   (prompt length grows: the estimate must count the added text).

Tests (offline, fake LLM, fixture prompts): loader rejects unknown key, missing chunk id,
unknown idea; passages appended verbatim with section and correct id; duplicate skipped;
missing paper gets a PaperRef; quote attribution in the report marks added passages; the
worst case grows with the added text; --dry-run makes no call. Existing replay_judge tests
unchanged and green.

Done = uv run just test green; report in <= 15 lines (commit range, files, tests, the --dry-run
output for the dev-01 contexts used on Dec 14 plus dev-03/dev-04 with a sample
add-passages file kept in the scratchpad or runs/, not committed under benchmarks/), decisions
in docs/decisions/stream-A.md.
