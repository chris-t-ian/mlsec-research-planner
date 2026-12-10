# Spec 2026-12-10 stream-a: models.critic role, source wiring error, O3 budget test

Worktree mlsec-planner-A at current main. Chris decisions 2026-12-10:
- "Q2: new role models.critic, same ID as judge for now; startup check that critic provider
  prefix differs from main/worker." Chris added `models.critic` to settings.yaml (69bcc43).
  config.py change approved by Chris for this.

## Goal
1. config.py ModelsConfig: `critic: str` (required; settings.yaml has it). The existing
   prices check covers it (every configured model ID has a price) - verify.
   Startup check (config validation or build_graph_deps, like missing prices): provider prefix
   (text before the first "/") of models.critic differs from models.main and from the worker
   model (the one workers actually use, incl. a bake-off worker override). Friendly ConfigError.
2. llm.py Role gains "critic"; O3 uses `structured_client(settings, "critic")` instead of the
   judge client (wiring.py:120-122). Update D36/D-new.
3. wiring.select_sources (wiring.py:70-72): pass `sources` through to clients_factory so an
   explicitly requested disabled source raises the stream-b SourceDisabledError (friendly),
   never an empty/smaller worker list. Scripts' "all" help text: "all enabled sources".
   scripts/record_source_fixtures.py (KeyError for disabled S2): skip disabled sources with a
   one-line notice, unless named explicitly (then the friendly error). Tests.
4. Test for the O3 "skipped_budget" path when guarded_node_call returns BUDGET_EXHAUSTED
   (overclaim.py:221); tokenizer-failure test asserts status "failed" directly.

Acceptance: `uv run just test` green, offline, no test weakened. Do not touch contracts.py,
prompts, settings.yaml, tools/sources, experiments. No paid calls. One or two commits,
D-number(s), report <= 10 lines.
