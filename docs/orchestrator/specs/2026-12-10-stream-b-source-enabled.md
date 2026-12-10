# Spec 2026-12-10 stream-b: per-source enabled flag, semantic_scholar disabled (Chris decision)

Worktree mlsec-planner-B at main 208021d.
Chris 2026-12-10: "disable semantic_scholar in settings.yaml (not only script defaults) until an
API key exists." Shared files config.py / settings.yaml: approved for this change only.

## Goal
1. config.py: `enabled: bool = True` on every source config (LocalKB, arXiv, S2, OpenAlex).
2. settings.yaml: `semantic_scholar: enabled: false` with comment
   "# Chris 2026-12-10: disabled until SEMANTIC_SCHOLAR_API_KEY exists". No other value changes.
3. factory.build_source_clients / build_infra: disabled sources are not built (no client, no
   limiter, no cache traffic). An explicit request for a disabled source (e.g. sources=[S2]) ->
   typed config error with a friendly message, not a silent drop.
4. Report every consumer outside tools/sources that assumes all four sources (agent wiring,
   worker tool list, "no prior work found in N sources" count, scripts' "all", record script,
   tests). Do not edit agent/ or scripts/; list them with file:line for a stream-a follow-up.
   If disabling S2 breaks the graph without an agent change: STOP and report.

Acceptance: `uv run just test` green, offline, no test weakened. Tests: disabled source not
built; explicit request -> error; default settings build 3 sources. Do not touch contracts.py,
prompts, agent/, experiments, scripts. One commit, D-row in stream-B.md, report <= 10 lines.
