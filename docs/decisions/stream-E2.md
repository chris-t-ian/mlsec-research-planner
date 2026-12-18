# Stream E2 decision log (eval plots)

One line per decision: date, question, choice, reason. Spec: `docs/orchestrator/specs/2026-12-18-stream-e-plots.md`.

- 2026-12-18 Critic figure statistics: counts x/n per report and config (recall, hedged FP, control), no CI; orchestrator ruling.
- 2026-12-18 Critic counting rule: identical to `replay_critic_o3.render_markdown` (ok runs only; hedged FP = a finding that overlaps the appended sentence; control = any finding); non-ok runs shown as "N runs not ok, not counted".
- 2026-12-18 `--critic` takes one or more JSON files (one figure `critic_o3`, one row group per report x config); spec says FILE, several reports compare prompt versions side by side.
- 2026-12-18 Config label: the prefix `critic_overclaim.md:` is dropped (every shipped report uses it), any other prompt name is kept; the report file stem names the group.
- 2026-12-18 `--run-dir` is optional when `--compare` or `--critic` is given; then `--out` is required (no implicit default output dir).
- 2026-12-18 Cost figure: per-run costs from `summary.json` `runs` with outcome "ok" (same population as `mean_cost_usd`); mean and CI read from `overall.mean_cost_usd`, not recomputed.
- 2026-12-18 Heatmap shows the four rate metrics only (cost has its own figure, different scale); a cell with n 0 or a missing key is hatched "no data", never 0.
- 2026-12-18 Figure 1 uses dot + CI whisker (point estimates of rates); figure 4 uses grouped bars as the spec says.
- 2026-12-18 Palette: categorical slots 1-3 of the dataviz reference palette (blue, orange, aqua; validated colour-blind-safe for up to 3) plus a distinct hatch per series for black and white; heatmap uses a one-hue blue ramp.
- 2026-12-18 The word "novel" is refused in every figure text (`check_text` on all Text objects before saving, and on `--labels` and file names); a refusal exits 2 with a friendly message.
- 2026-12-18 SVG: glyphs as paths (`svg.fonttype=path`), no date metadata; tests check for no external href/src.
- 2026-12-18 Output file names fixed: overall_metrics, per_item_heatmap, cost_per_run, compare, critic_o3 (.svg + .png); a rerun overwrites.
