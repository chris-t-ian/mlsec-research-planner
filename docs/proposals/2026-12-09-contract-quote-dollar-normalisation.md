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
