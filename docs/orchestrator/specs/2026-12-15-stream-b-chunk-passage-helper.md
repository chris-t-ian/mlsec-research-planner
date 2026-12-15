# Stream B: public helper for the local-KB chunk -> Passage mapping (2026-12-15)

Base: main (worktree mlsec-planner-B, branch stream-b, fast-forwarded to main first).
Tier: free (sources). Read docs/autonomy.md first.

## Goal
`src/mlsec_planner/agent/planner/targeted_search.py:83-99` (`_passage`) is a copy of the
passage mapping inside `LocalKBClient._to_response` (src/mlsec_planner/tools/sources/local_kb.py:220):
same id form `<paper_id>#<suffix>`, `sanitize_source_text`, MAX_PASSAGE_CHARS cut, section,
`Source.LOCAL_KB`, score. If one changes, the other silently diverges. Make the mapping one
public function in local_kb.py that both can use.

## What to do
1. Add a public function in local_kb.py, e.g.
   `chunk_to_passage(hit: ScoredChunk, paper_id: str) -> Passage | None`, returning None for
   empty text after sanitising. Behaviour must be byte-identical to today's
   `_to_response` mapping for every hit (same text cut, same id, same fields).
2. `_to_response` uses it. No other behaviour change in the client.
3. Export it where stream-a can import it without importing private names.
4. Tests (tests/sources/): equivalence of the helper with the previous mapping on normal,
   empty-after-sanitise, over-long and versioned-arxiv-id chunks; existing local KB tests
   unchanged and green.
5. Do NOT edit targeted_search.py (stream A switches to the helper in a follow-up). In your
   report, give the exact import line and say whether `_passage` in targeted_search.py is
   equivalent to your helper (compare field by field, incl. `.strip()` order and `rstrip()`).

## Acceptance
- `uv run just test` green in the worktree; no existing test loosened.
- Decision log entry in docs/decisions/stream-B.md.

## Do not touch
src/mlsec_planner/agent/**, contracts.py, prompts/, config/, benchmarks/, app/, CLAUDE.md,
docs/autonomy.md, docs/handoff.md, .claude/. No network, no fixture recording, no
`just ingest`, no index rebuild.

## Planned stop
After the commit(s) with tests green: report commit range, test counts, import line,
equivalence finding.
