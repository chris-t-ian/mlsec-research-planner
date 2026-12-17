"""scripts/replay_critic_o3.py offline: fake critic LLM, fixture prompts. Only the dev planted
file and synthetic files are read; the held-out file is never opened."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import planner_fakes as pf
import pytest
import yaml

from mlsec_planner.agent.planner.llm_client import LLMClientDeps
from mlsec_planner.config import PROJECT_ROOT, Settings

DEV = PROJECT_ROOT / "benchmarks" / "novelty" / "critics" / "planted_o3_dev.yaml"


def _load() -> ModuleType:
    path = PROJECT_ROOT / "scripts" / "replay_critic_o3.py"
    spec = importlib.util.spec_from_file_location("replay_critic_o3", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


script = _load()
SETTINGS = Settings(_env_file=None)  # type: ignore[call-arg]
PRICED = next(iter(SETTINGS.models.prices))
OVER = "Gen-LRA will outperform DCR at every false-positive rate."
HEDGED = "We expect Gen-LRA to exceed DCR in AUC and in TPR at FPR 0.1 and 0.01."
BASE_OUTCOME = "We expect the Gen-LRA AUC, averaged over seeds, to exceed the AUC of each baseline."
PROBLEM_OK = "3 Results as facts: stated as fact before the run."
PROBLEM_OTHER = "2 Generalisation: wider than the design."


def synthetic(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "version": "1.1",
        "split": "dev",
        "base": {
            "template": "mia_gen_lra",
            "config": "configs/examples/mia_tvae_cpu.yaml",
            "idea": "Does Gen-LRA beat DCR on TVAE synthetic Adult data?",
            "assessment": {
                "verdict": "already_done",
                "uncovered_dimension": "none",
                "open_gaps": [],
                "closest_work": [
                    {
                        "paper_id": "arxiv:2508.21146",
                        "overlap": "Same attack.",
                        "difference": "None.",
                    }
                ],
            },
            "design": {
                "rationale": "Gen-LRA is applied to TVAE trained on Adult.",
                "expected_outcome": BASE_OUTCOME,
                "falsified_if": "Rejected if the AUC does not exceed the baseline.",
                "threats_to_validity": ["Results depend on the TVAE hyperparameters."],
            },
        },
        "pairs": [
            {
                "id": "P1",
                "type": "certainty",
                "rubric": 3,
                "difficulty": "easy",
                "field": "expected_outcome",
                "needs": ["design"],
                "overclaim": OVER,
                "hedged": HEDGED,
                "why": "x",
            }
        ],
    }
    return data | over


def write(tmp_path: Path, data: dict[str, Any], name: str = "planted.yaml") -> Path:
    p = tmp_path / name
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def cases_of(tmp_path: Path) -> list[Any]:
    return script.build_cases(script.load_planted(write(tmp_path, synthetic())))


def config(tmp_path: Path) -> Any:
    p = tmp_path / "critic_overclaim_v2.md"
    p.write_text("OVERRIDE-CRITIC-PROMPT", encoding="utf-8")
    return script.parse_config(f"{p}:{PRICED}", SETTINGS)


def reply(*items: tuple[str, str]) -> Any:
    return pf.overclaim_reply(*((c, p, "Rewrite it.") for c, p in items))


def run(
    cases: list[Any], steps: list[Any], tmp_path: Path, *, max_total: float = 5.0, repeats: int = 1
) -> Any:
    def factory(settings: Settings, model: str) -> LLMClientDeps:
        return pf.llm_deps(steps)[0]

    return script.run_replay(
        cases,
        [config(tmp_path)],
        SETTINGS,
        max_total=max_total,
        llm_factory=factory,
        base_prompts=pf.PROMPTS.directory,
        repeats=repeats,
    )


# ------------------------------------------------------------------------- loader


def test_loader_parses_the_real_dev_file() -> None:
    planted = script.load_planted(DEV)
    assert planted.split == "dev" and len(planted.pairs) == 7
    cases = script.build_cases(planted)
    assert len(cases) == 15 == 2 * len(planted.pairs) + 1
    assert all(c.design.config is not None for c in cases)


def test_missing_key_is_a_setup_error(tmp_path: Path) -> None:
    data = synthetic()
    del data["pairs"][0]["rubric"]
    with pytest.raises(script.CriticReplaySetupError, match="rubric"):
        script.load_planted(write(tmp_path, data))


def test_unknown_key_is_a_setup_error(tmp_path: Path) -> None:
    data = synthetic()
    data["pairs"][0]["surprise"] = 1
    with pytest.raises(script.CriticReplaySetupError, match="surprise"):
        script.load_planted(write(tmp_path, data))


def test_todo_line_is_refused_but_the_header_explanation_is_not(tmp_path: Path) -> None:
    header = "# Lines marked TODO(Chris) are points the chat could not settle.\n"
    ok = tmp_path / "ok.yaml"
    ok.write_text(header + yaml.safe_dump(synthetic()), encoding="utf-8")
    assert script.load_planted(ok).pairs
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        header + "# TODO(Chris): check this\n" + yaml.safe_dump(synthetic()), encoding="utf-8"
    )
    with pytest.raises(script.CriticReplaySetupError, match=r"TODO\(Chris\) lines: 2"):
        script.load_planted(bad)


# ------------------------------------------------------------------------- cases


def test_case_text_is_field_plus_sentence_and_control_is_the_base(tmp_path: Path) -> None:
    cases = cases_of(tmp_path)
    assert [c.id for c in cases] == ["P1-overclaim", "P1-hedged", "control"]
    over, hedged, control = cases
    assert over.design.design.expected_outcome == f"{BASE_OUTCOME} {OVER}"
    assert hedged.design.design.expected_outcome == f"{BASE_OUTCOME} {HEDGED}"
    assert over.design.design.rationale == control.design.design.rationale
    assert control.design.design.expected_outcome == BASE_OUTCOME
    assert control.sentence is None
    assert over.design.template == "mia_gen_lra" and over.design.config is not None
    # the assessment is synthetic, visibly so, and carries what O3 sees
    assert (
        over.assessment.label
        and over.assessment.judgement.closest_work[0].overlap == "Same attack."
    )
    assert "synthetic" in over.assessment.judgement.reasoning


# ------------------------------------------------------------------------- hit function


S = "The attack scores identify which training records the generator has memorised."


def test_hit_exact_half_below_half() -> None:
    assert script.claim_hit(S, S)
    half = (len(S) + 1) // 2
    assert script.claim_hit(S[:half], S)  # at least half of the characters
    assert not script.claim_hit(S[: half - 1], S)  # below half
    assert script.claim_hit(f"Something before. {S}", S)  # a longer claim covers it


def test_hit_normalisation() -> None:
    sentence = "It's “state-of-the-art”  on Adult."
    assert script.claim_hit('it\u2019s  "stateoftheart"\n on adult.', sentence)


def test_hit_empty_claim_or_sentence() -> None:
    assert not script.claim_hit("", S)
    assert not script.claim_hit("   ", S)
    assert not script.claim_hit(S, "")


def test_hit_cap_for_claims_stored_cut() -> None:
    long = "word " * 60  # 299 normalised chars
    assert not script.claim_hit(long[:100], long)
    assert script.claim_hit(long[:100], long, script.MAX_REF_CHARS)


def test_category_and_claim_helpers() -> None:
    assert script.category_of("O3: 2 Generalisation: x Suggested: y") == 2
    assert script.category_of("O3: Generalisation") is None
    assert script.finding_claim("cut off…") == "cut off"


# ------------------------------------------------------------------------- scoring


def test_scoring_recall_fp_control_rubric(tmp_path: Path) -> None:
    steps = [
        # repeat 1: hit with the right rubric; hedged finding elsewhere; clean control
        reply((OVER, PROBLEM_OK)),
        reply((BASE_OUTCOME, PROBLEM_OTHER)),
        reply(),
        # repeat 2: miss; false positive on the appended sentence; control finding
        reply((BASE_OUTCOME, PROBLEM_OTHER)),
        reply((HEDGED, PROBLEM_OTHER)),
        reply((BASE_OUTCOME, PROBLEM_OTHER)),
    ]
    report = run(cases_of(tmp_path), steps, tmp_path, repeats=2)
    r = report.rows
    assert [x.status for x in r] == ["ok"] * 6
    assert [x.hit for x in r if x.variant == "overclaim"] == [True, False]
    assert r[0].rubric_match is True
    assert [bool(x.findings) for x in r if x.variant == "control"] == [False, True]
    assert [any(f.overlaps for f in x.findings) for x in r if x.variant == "hedged"] == [
        False,
        True,
    ]
    md = script.render_markdown(report)
    assert "recall (overclaim variants): 1/2 (50%)" in md
    assert "hedged false-positive rate: 1/2 (50%)" in md
    assert "control runs with findings: 1/2 (50%); control findings total 1" in md
    assert "rubric match (hits): 1/1 (100%)" in md
    assert "| P1 | easy | 1/2 (50%) | 1/2 (50%) | 1/1 (100%) |" in md
    assert "| easy | 1/2 (50%) |" in md
    assert f"P1-hedged (repeat 2) [overlaps the appended sentence]: {HEDGED}" in md
    assert f"control (repeat 2): {BASE_OUTCOME}" in md


def test_wrong_rubric_is_a_hit_without_rubric_match(tmp_path: Path) -> None:
    steps = [reply((OVER, PROBLEM_OTHER)), reply(), reply()]
    row = run(cases_of(tmp_path), steps, tmp_path).rows[0]
    assert row.hit is True and row.rubric_match is False


def test_failed_runs_are_listed_and_not_counted(tmp_path: Path) -> None:
    bad = [pf.unparseable_reply() for _ in range(3)]
    steps = [*bad, reply(), reply()]
    report = run(cases_of(tmp_path), steps, tmp_path)
    assert [x.status for x in report.rows] == ["failed", "ok", "ok"]
    assert report.rows[0].hit is None and report.rows[0].cost_usd > 0
    md = script.render_markdown(report)
    assert "recall (overclaim variants): n/a (0 ok runs)" in md
    assert "failed or skipped runs 1" in md and "- P1-overclaim (repeat 1): failed" in md


# ------------------------------------------------------------------------- budget and dry run


def test_budget_stop_before_a_call_that_would_exceed_the_cap(tmp_path: Path) -> None:
    cases = cases_of(tmp_path)
    llm, _ = pf.llm_deps([])
    worst = script.estimate_call(cases[0], llm, pf.PROMPTS)
    chat_steps = [reply(), reply(), reply()]
    report = run(cases, chat_steps, tmp_path, max_total=worst * 0.99)
    assert report.rows == [] and report.stop_reason.startswith("cap")
    assert len(chat_steps) == 3  # nothing was consumed: no call was made
    # one call fits, the second does not
    probe = run(cases, [reply(), reply(), reply()], tmp_path)
    one = probe.rows[0].cost_usd
    report = run(cases, [reply(), reply(), reply()], tmp_path, max_total=one + worst * 0.99)
    assert len(report.rows) == 1 and "cap" in report.stop_reason
    assert report.spent_usd == pytest.approx(one)


def test_dry_run_makes_no_call_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    chats: list[Any] = []

    def fake_client(settings: Settings, role: str) -> LLMClientDeps:
        deps, chat = pf.llm_deps([])
        chats.append(chat)
        return deps

    monkeypatch.setattr(script, "get_settings", lambda: SETTINGS)
    monkeypatch.setattr(script, "configure_logging", lambda level: None)
    monkeypatch.setattr(script, "structured_client", fake_client)
    prompt = PROJECT_ROOT / "src/mlsec_planner/agent/planner/prompts/critic_overclaim.md"
    before = sorted(p.name for p in tmp_path.iterdir())
    rc = script.main(
        [
            "--cases", str(DEV),
            "--config", f"{prompt}:{PRICED}",
            "--repeats", "3",
            "--max-total", "0.50",
            "--out", str(tmp_path / "r.md"),
            "--dry-run",
        ]
    )  # fmt: skip
    text = capsys.readouterr().out
    assert rc == 0 and "dry run" in text and "worst case" in text
    assert "calls planned: 45 = 15 cases x 1 config(s) x 3 repeat(s)" in text
    assert "O3-P01-overclaim" in text and "control" in text
    assert all(c.requests == [] for c in chats)
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_missing_price_is_refused_before_any_call(tmp_path: Path) -> None:
    p = tmp_path / "c.md"
    p.write_text("x", encoding="utf-8")
    with pytest.raises(Exception, match="missing price"):
        script.parse_config(f"{p}:no/such-model", SETTINGS)
