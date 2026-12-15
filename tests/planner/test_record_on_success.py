"""Record mode: a run's answers reach the shared store only if the run COMPLETED."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from test_llm_replay import API_KEY, Answer, Provider, provider, settings_for  # noqa: F401

from mlsec_planner.agent.planner.llm_client import structured_client
from mlsec_planner.llm import open_recording_store
from mlsec_planner.llm_replay import (
    STORE_FILE,
    ReplayStore,
    ReplayStoreError,
    StagedReplayStore,
    commit_staged,
)


def rows(path: Path) -> list[tuple[Any, ...]]:
    with sqlite3.connect(path / STORE_FILE) as conn:
        return conn.execute("SELECT * FROM llm_replay ORDER BY key").fetchall()


def msg(text: str) -> AIMessage:
    return AIMessage(content=text)


def seeded(tmp_path: Path) -> ReplayStore:
    store = ReplayStore(tmp_path / STORE_FILE)
    store.put("k-old", "m", "main", msg("old"))
    return store


def test_failed_run_leaves_store_unchanged_and_warns_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    shared = seeded(tmp_path)
    before = rows(tmp_path)
    staged = StagedReplayStore(shared)
    staged.put("k-old", "m", "main", msg("SECRET-NEW-ANSWER"))  # would replace the old row
    staged.put("k-new", "m", "judge", msg("other"))
    with caplog.at_level(logging.WARNING):
        assert commit_staged(staged, completed=False) == 0
    assert rows(tmp_path) == before  # same rows, same created_at
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert "2" in text and "SECRET-NEW-ANSWER" not in text and "k-new" not in text


def test_completed_run_commits_everything(tmp_path: Path) -> None:
    shared = seeded(tmp_path)
    staged = StagedReplayStore(shared)
    staged.put("k1", "m", "main", msg("one"))
    staged.put("k2", "m", "judge", msg("two"))
    assert commit_staged(staged, completed=True) == 2
    assert {r[0] for r in rows(tmp_path)} == {"k-old", "k1", "k2"}
    assert shared.get("k2").content == "two"  # type: ignore[union-attr]
    assert len(staged) == 0
    assert commit_staged(staged, completed=True) == 0  # second commit writes nothing


def test_nothing_reaches_the_store_before_commit(tmp_path: Path) -> None:
    staged = StagedReplayStore(ReplayStore(tmp_path / STORE_FILE))
    staged.put("k1", "m", "main", msg("one"))
    assert not (tmp_path / STORE_FILE).exists()
    assert staged.get("k1").content == "one"  # type: ignore[union-attr]


def test_same_key_twice_in_one_run_last_wins(tmp_path: Path) -> None:
    shared = ReplayStore(tmp_path / STORE_FILE)
    staged = StagedReplayStore(shared)
    staged.put("k", "m", "main", msg("first"))
    staged.put("k", "m", "main", msg("second"))
    assert commit_staged(staged, completed=True) == 1
    assert shared.get("k").content == "second"  # type: ignore[union-attr]


def test_discard_with_nothing_staged_does_not_warn(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    staged = StagedReplayStore(ReplayStore(tmp_path / STORE_FILE))
    with caplog.at_level(logging.WARNING):
        commit_staged(staged, completed=False)
    assert not caplog.records


def test_open_recording_store_only_in_record_mode(tmp_path: Path) -> None:
    assert open_recording_store(settings_for(tmp_path, "off")) is None
    assert open_recording_store(settings_for(tmp_path, "replay")) is None
    staged = open_recording_store(settings_for(tmp_path, "record"))
    assert staged is not None and staged.target.path == tmp_path / STORE_FILE


def test_run_through_the_clients_is_staged_then_committed_or_dropped(
    tmp_path: Path,
    provider: Provider,  # noqa: F811
) -> None:
    settings = settings_for(tmp_path, "record")
    staged = open_recording_store(settings)
    assert staged is not None
    client = structured_client(settings, "main", staged)
    client.llm.invoke_structured(Answer, "system", "idea")
    assert len(staged) == 1 and not (tmp_path / STORE_FILE).exists()
    assert commit_staged(staged, completed=False) == 0
    assert not (tmp_path / STORE_FILE).exists()

    staged = open_recording_store(settings)
    assert staged is not None
    structured_client(settings, "main", staged).llm.invoke_structured(Answer, "system", "idea")
    assert commit_staged(staged, completed=True) == 1
    assert len(rows(tmp_path)) == 1


def test_replay_mode_is_unaffected(tmp_path: Path, provider: Provider) -> None:  # noqa: F811
    record = settings_for(tmp_path, "record")
    shared_run = structured_client(record, "main")  # no staging: writes directly, as before
    shared_run.llm.invoke_structured(Answer, "system", "idea")
    assert len(rows(tmp_path)) == 1
    replay = settings_for(tmp_path, "replay", key=None)
    before = len(provider.calls)
    structured_client(replay, "main").llm.invoke_structured(Answer, "system", "idea")
    assert len(provider.calls) == before


def _staged_three(shared: ReplayStore) -> StagedReplayStore:
    staged = StagedReplayStore(shared)
    staged.put("k-old", "m", "main", msg("replacement"))
    staged.put("k-a", "m", "main", msg("a"))
    staged.put("k-b", "m", "main", msg("b"))
    return staged


def test_failure_in_the_middle_of_a_commit_leaves_the_store_identical(tmp_path: Path) -> None:
    shared = seeded(tmp_path)
    before = rows(tmp_path)
    with sqlite3.connect(tmp_path / STORE_FILE) as conn:  # the 3rd row aborts the statement
        conn.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON llm_replay WHEN NEW.key = 'k-b' "
            "BEGIN SELECT RAISE(ABORT, 'boom'); END"
        )
    staged = _staged_three(shared)
    with pytest.raises(sqlite3.Error):
        commit_staged(staged, completed=True)
    assert rows(tmp_path) == before  # one transaction: no partial commit


def test_locked_store_raises_typed_error_with_count_only(tmp_path: Path) -> None:
    shared = ReplayStore(tmp_path / STORE_FILE, busy_timeout_s=0.01, retries=1, backoff_s=0.001)
    shared.put("k-old", "m", "main", msg("old"))
    before = rows(tmp_path)
    staged = _staged_three(shared)
    blocker = sqlite3.connect(tmp_path / STORE_FILE, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(ReplayStoreError) as err:
            commit_staged(staged, completed=True)
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    assert "3 entries" in str(err.value) and "k-a" not in str(err.value)
    assert rows(tmp_path) == before
