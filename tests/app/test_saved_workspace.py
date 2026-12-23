"""Saved workspace: a reopened chat gets its own run's panel (one message + one side element)."""

from __future__ import annotations

from pathlib import Path

from chainlit.user import User
from panel_model import start_view
from panel_render import ELEMENT_NAME
from saved_workspace import SAVED_LINE, PlannerDataLayer, save_workspace, saved_ids, saved_rows

from mlsec_planner.persistence import init_db, sqlalchemy_url

NOW = "2026-12-22T10:00:00Z"


def test_saved_line_names_the_element_once() -> None:
    # Chainlit's history view links every occurrence of the element name in the message.
    assert SAVED_LINE.count(ELEMENT_NAME) == 1


def test_ids_are_stable_per_run_and_differ_between_runs() -> None:
    assert saved_ids("run-a") == saved_ids("run-a")
    assert set(saved_ids("run-a")).isdisjoint(saved_ids("run-b"))


def test_rows_link_a_side_element_to_its_message() -> None:
    view = start_view("membership inference on synthetic data", False, False)
    step, element = saved_rows(view, "run-a", "t1", NOW, "Planner")
    assert step["output"] == SAVED_LINE and step["parentId"] is None
    assert step["type"] == "assistant_message" and step["threadId"] == "t1"
    assert element["forId"] == step["id"]
    assert (element["name"], element["display"], element["type"]) == (
        ELEMENT_NAME,
        "side",
        "custom",
    )
    assert element["props"] == view.to_props()


async def test_round_trip_overwrites_and_decodes_props(tmp_path: Path) -> None:
    dl = PlannerDataLayer(conninfo=sqlalchemy_url(init_db(tmp_path / "chat.db")))
    create_step = PlannerDataLayer.create_step.__wrapped__  # type: ignore[attr-defined]
    try:
        user = await dl.create_user(User(identifier="demo"))
        assert user is not None
        await dl.update_thread("t1", name="Idea", user_id=user.id)
        first = start_view("idea one", False, False)
        later = first.model_copy(update={"banner": "Finished."})
        for view, now in ((first, NOW), (later, "2026-12-22T10:05:00Z")):
            step, element = saved_rows(view, "run-a", "t1", now, "Planner")
            await create_step(dl, step)
            await dl.upsert_props_element(element)

        thread = await dl.get_thread("t1")
        assert thread is not None
        saved = [s for s in thread["steps"] if s["id"] == saved_ids("run-a")[0]]
        assert len(saved) == 1 and saved[0]["createdAt"].startswith("2026-12-22T10:05")
        assert len(thread["elements"]) == 1
        stored = thread["elements"][0]
        assert stored["props"] == later.to_props()  # a dict again, the newest view
        assert stored["forId"] == saved[0]["id"] and stored["display"] == "side"
    finally:
        await dl.close()


async def test_save_without_a_session_does_nothing() -> None:
    assert await save_workspace(start_view("idea", False, False), "run-a") is False
    assert await save_workspace(None, "run-a") is False
