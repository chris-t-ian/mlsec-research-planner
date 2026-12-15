# Spec 2026-12-15 stream-a: "design anyway" after ALREADY_DONE

Chris's go 2026-12-15. Handoff: Gate 1 "continue" after an ALREADY_DONE verdict means "design
anyway" (Gen-LRA sanity case dev-01 must end at Gate 2 with a plan). Today
routing.after_gate1 returns "writer" when an assessment exists (comment "designer is next
session's scope"; docs/decisions/stream-A.md:228 "Not done"). e2e run
runs/e2e/20261215-134518 (dev-01) confirms: already_done -> gate1 continue -> writer.

Hard rules: no real LLM/network call; no change to contracts.py, prompts, settings, benchmarks;
do not delete, skip or loosen tests (tests asserting the old "continue after ALREADY_DONE ->
writer" behaviour change their expectation only where design is enabled; say which).

Change:
1. With planner.design_enabled: Gate 1 continue after an ALREADY_DONE assessment ->
   budget_design -> designer -> critic -> Gate 2 -> writer (same path as PARTIALLY_DONE).
   Without design_enabled: unchanged (writer).
2. Keep the routing functions pure and the flag handling where it is today (builder wraps
   routing, as _after_judge_design does). Update the docstrings that say "next session's scope".
3. The designer gets the ALREADY_DONE assessment as it gets any other; check that designer
   and critic (quote check, O3) accept it without special cases; if something refuses
   ALREADY_DONE, report it instead of working around it.
4. Report/card: nothing new, unless the writer or Gate 2 view assumes a design only after a
   non-ALREADY_DONE verdict (then report).

Tests: graph test with fake LLMs: ALREADY_DONE -> Gate 1 continue -> designer -> critic ->
Gate 2 approve -> writer, design present in the final state; same run with design disabled
still goes to the writer; refine and stop at that Gate 1 unchanged.

Done = uv run just test green; report <= 10 lines; decision log updated (replace the
"Not done" line).
