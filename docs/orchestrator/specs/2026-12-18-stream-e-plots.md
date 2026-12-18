# Spec: Eval E, result plots (stream E2), 2026-12-18

Goal: one command turns stored eval outputs into static figures for the README and the live
walkthrough. Free, offline. matplotlib is in the `eval` dependency group (main a43b090).

## Inputs (all already on disk; values come ONLY from these files, never typed in)
- Novelty eval run dirs from `scripts/run_eval.py`: `summary.json` (`overall.<metric>` with
  estimate/low/high/n_items/n_runs; `per_item`; `runs`) plus per-run records `<item>__r<n>.json`.
  Examples: `runs/eval/20261215-143923` (before targeted search) and `runs/eval/20261215-175631`
  (after).
- Critic O3 replay JSON written by `scripts/replay_critic_o3.py --out X.md` (X.json next to it), if
  such a file exists; build the plot from the script's JSON schema (read the script), test it with
  a synthetic fixture.
- NEVER open `benchmarks/novelty/test*.yaml` or `benchmarks/novelty/critics/planted_o3_heldout.yaml`.

## Figures (SVG + PNG, 150 dpi, headless Agg backend, colour-blind-safe palette, readable B/W)
1. Overall metrics with 95 % CI error bars (verdict accuracy, expected-paper retrieval, citation,
   design reached); n items / n runs in the labels.
2. Per item x metric heatmap with values written in the cells.
3. Cost per run (strip/box) with the mean and its CI.
4. Before/after comparison of two run dirs (`--compare DIR_A DIR_B --labels A B`): grouped bars
   with CIs per metric.
5. Critic recall / hedged false positives / control from a replay JSON (`--critic FILE`).
Titles and labels must never contain the word "novel"; verdict names exactly as the project uses.

## Build
- `scripts/plot_eval.py` (CLI: `--run-dir DIR [--compare A B --labels ...] [--critic FILE]
  [--out DIR]`, default out `<run-dir>/figures/`). Data extraction as pure functions in
  `src/mlsec_planner/benchmark/plot_data.py` (no matplotlib import there); matplotlib imported only
  in the script.
- Tests `tests/test_plot_data.py` (pure extraction on synthetic summaries) and
  `tests/test_plot_eval_script.py` (`pytest.importorskip("matplotlib")`, renders into tmp_path,
  checks files exist and SVG has no external references). No real run dirs in tests.
- Missing metric or empty CI (fewer than 2 items): draw the point without error bars and note it;
  never fabricate.

## Rules
- Edit only the files named above plus `docs/decisions/stream-E2.md` (decision log, one line each).
- Do not touch pyproject.toml, uv.lock, config/, contracts.py, app/, agent/, benchmarks/, README.
- Never read, print or source `.env`. No network.
- Targeted tests while working; `uv run just test` once at the end (another agent shares the
  machine). Commit on your worktree branch.
- Run the script on `runs/eval/20261215-175631` and the compare mode on the two Dec 15 dirs; list
  the produced files in the report. Report in at most 15 lines.
