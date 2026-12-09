# Proposal: strip `$` in normalize_for_quote_match (contracts.py, Chris-owned)

Chris approved the rule on 2026-12-09 ("strip $ in normaliser"). `quote_matches` and
`normalize_for_quote_match` live in `src/mlsec_planner/contracts.py` (frozen), so the orchestrator
and the streams may not apply it. Ready-to-apply change for Chris:

```diff
@@ def normalize_for_quote_match(text: str) -> str:
-    dashes, join words split at a line break, then drop ALL hyphens. Dropping every hyphen
+    dashes, join words split at a line break, then drop ALL hyphens and `$` math delimiters
+    (LaTeX sources keep `$...$`; quoting LLMs often drop them). Dropping every hyphen
@@
     t = _LINEBREAK_HYPHEN.sub("", t)
     t = t.replace("-", "")
+    t = t.replace("$", "")
     return _WS.sub(" ", t).strip().casefold()
```

Effect: still exact substring after normalisation, no fuzzy matching. `$x$` and `x` become
equal; a quote cannot gain or lose words. Risk: a currency sign is ignored ("$5" == "5"),
harmless for a verbatim check. Contract version bump to 1.0.2 (docstring change included).

Test to add (tests/contracts/, Chris or a stream after the contract commit):
- passage `defines ... as a density ratio, $\frac{p_S(x^*)}{p_R(x^*)}$. However` matches quote
  `defines ... as a density ratio, \frac{p_S(x^*)}{p_R(x^*)}. However` (the dev-01 case,
  runs/e2e/20261209-140021.json, passage arxiv:2508.21146#6:1).
- a quote with an extra word still does not match.

Pending docstring nit from the handoff can go in the same commit (Gate1Request.error: "refine
after a verdict with pivots_left == 0").

## Second item for the same contract commit: Gate2Request.error (added 2026-12-09)

Stream A stopped Gate 2 (A2.1 Part 1) under rule (a): `Gate2Request` has no `error` field, so an
invalid resume value, or a "revise" with 0 revisions left, cannot be answered the way Gate 1 does
(re-interrupt with `Gate1Request.error`). Proposed, mirroring Gate1Request exactly:

```diff
 class Gate2Request(StrictModel):
     kind: Literal["gate2"] = "gate2"
     assessment: NoveltyAssessment
     design: ExperimentDesign
     critic: CriticReport
     revisions_left: int = Field(ge=0, le=MAX_REVISIONS)
+    # Set when the previous resume value was rejected (invalid value, or "revise" with
+    # revisions_left == 0). Field names and messages only, never submitted values.
+    error: str | None = Field(default=None, max_length=500)
```

With both items: CONTRACTS_VERSION 1.0.1 -> 1.0.2.
