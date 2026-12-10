# Spec 2026-12-10 stream-a: O3 review fixes (FIX FIRST) + e2e/bake-off source default

Worktree mlsec-planner-A, on top of 3696314.

## Commit 1: O3 review fixes
1. report_markdown.py:155-159: the D36 marker (overclaim._is_marker) must not be listed under
   "Critic findings"; it appears once, under "## Warnings". Test.
2. Shipped-template test: render overclaim_prompt against PromptFiles() (real shipped
   critic_overclaim.md + critic_overclaim_user.md), like test_prompts_and_factories.py:67.
   Prompt build / token count errors in overclaim.py:208 are caught and become the
   "overclaiming check failed" marker; critic_node never raises from O3. Test.
3. overclaim.py:156: the verbatim guard also requires a non-empty normalised claim
   (20+ hyphens or `$` must be dropped). Test.
Do not change the carrier (marker finding); it is flagged to Chris.

## Commit 2: S2 out of e2e/bake-off (Chris 2026-12-10)
scripts/run_planner_e2e.py and scripts/run_bakeoff.py: default --sources = local_kb,arxiv,openalex;
semantic_scholar still selectable explicitly; "all" keeps meaning all four. Update help text and
module docstrings; tests for the default if the scripts have tests.

Acceptance: `uv run just test` green, offline, no test weakened. Do not touch contracts.py,
prompts, settings.yaml, config.py, sources, experiments. No paid calls. Report <= 10 lines.
