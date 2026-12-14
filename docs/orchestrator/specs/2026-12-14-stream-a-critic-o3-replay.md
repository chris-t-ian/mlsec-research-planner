# Spec 2026-12-14 stream-a: offline O3 replay on Chris's planted errors

Source: Chris committed benchmarks/novelty/critic/planted_o3_dev.yaml and
planted_o3_heldout.yaml (6dc3859, "Planted Errors v1.1"). Needed for the Dec 15 critic model
check and for autonomy.md P3 (critic recall on planted dev cases). Free plumbing; the paid run
itself needs Chris's go.

Hard rules:
- Never edit anything under benchmarks/. Never use a planted item as a prompt example (I5).
- Never read, open, print or run planted_o3_heldout.yaml, nor benchmarks/novelty/test*.yaml.
  Tests and checks use the dev file or synthetic fixtures only.
- No real LLM call. Do not run the script without --dry-run.
- Do not touch contracts.py, prompts, settings, model IDs.

Deliver: scripts/replay_critic_o3.py, modelled on scripts/replay_judge.py (same style: setup
errors as typed exceptions, validate everything before the first call, --max-total cap in
micro-USD, --dry-run, Markdown report to --out plus JSON next to it, or stdout).

    uv run python scripts/replay_critic_o3.py --cases <planted.yaml> \
        --config <critic_overclaim.md>:<model_id> [--config ...] --repeats N \
        --max-total 0.50 [--out report.md] [--dry-run]

1. Loader: parse the planted file as documented in its header (version, split, base with
   template, config path, idea, assessment, design; pairs with id, type, rubric, difficulty,
   field, needs, overclaim, hedged, why). Pydantic models; unknown or missing keys are a setup
   error. Refuse a file that still contains a "TODO(Chris)" line other than the header's
   explanation of the convention (report the line numbers).
2. Case building, exactly as the header says: per pair an overclaim case and a hedged case
   (base.design[field] + " " + sentence), plus one control case (base alone): 2*pairs+1 cases.
   The runner builds the full contract objects: NoveltyAssessment (with whatever quotes/
   closest_work fields the contract requires; mark that they are synthetic) and
   ExperimentDesign with the config loaded from base.config and validated by its template.
   Only what O3 sees is fixed by the file.
3. Call: the real run_overclaim_check (overclaim.py) with CriticDeps built for the given
   critic_overclaim.md (temporary copy of the shipped prompts/ with that file replaced, as
   replay_judge does) and model ID (needs a price in models.prices). Before each call the
   measured spend plus the worst-case estimate must fit --max-total, else stop and say why.
4. Scoring, exactly the header's rules:
   - only runs with status "ok" count; failed/skipped are listed separately;
   - hit = a finding whose claim covers at least half of the planted sentence in characters,
     after normalize_for_quote_match (contracts.py); implement as a pure, tested function;
   - overclaim variant: hit expected (recall); hedged variant: no finding overlapping the
     appended sentence (false-positive rate); control: no finding at all;
   - secondary: category number at the start of the finding message equals rubric.
   Report per model: recall, hedged FP rate, control findings, rubric match, per pair
   and per difficulty, cost, calls, failures. Hedged/control findings are listed with their
   claim text.
5. --dry-run: prints cases x configs x repeats, the worst-case cost and the case ids; no LLM
   call, writes nothing.

Tests (offline, fake LLM, fixture prompts):
- loader parses the real dev file (benchmarks/novelty/critic/planted_o3_dev.yaml: 15 cases)
  and rejects a synthetic file with a missing key and one with a TODO(Chris) line;
- case text equals base field + " " + sentence; control equals base;
- hit function: exact, half, below half, normalisation (quotes/whitespace), empty claim;
- scoring with a fake LLM returning chosen findings: recall, FP, control, rubric match,
  failed runs excluded;
- budget stop before a call that would exceed --max-total; --dry-run makes no call;
- no test reads planted_o3_heldout.yaml.

Done = uv run just test green; report in <= 15 lines (commit range, files, test summary,
the --dry-run output for the dev file with the critic model from settings, open issues);
decisions in docs/decisions/stream-A.md.
