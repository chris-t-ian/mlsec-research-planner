"""Manual spike app for the UI redesign panel (checks K1 to K7). FAKE data only.

Start (from the repo root):
    uv run chainlit run tests/app/manual/panel_spike_app.py -w --port 8765

No graph, no LLM, no network. Not a test: the name does not match test_*.py.
"""

from __future__ import annotations

import asyncio

import chainlit as cl

PANEL_ID = "research-panel-spike"  # SAME element id for every update (K1)
STATE_KEY = "spike_state"

K_HELP = (
    "**Panel spike.** Every check is one button below.\n\n"
    "- **K1** press *Update panel x5* (open the panel first). Look: no close/reopen animation? "
    "Scroll position of the list and selected tab kept?\n"
    "- **K2** open the panel: blue border box (Tailwind) and themed box (custom.css)?\n"
    "- **K3** press *Ask while panel open*: can you click the answer and use the panel? "
    "Then close the panel with X and press *Reopen panel (new key)*.\n"
    "- **K4** with the history sidebar closed, measure the chat width at 1440x900 and 1280x800. "
    "Press *Toggle title canvas* to switch between 40 % and 50 %.\n"
    "- **K5** press *Start K5*, then press *Open panel* on the new message while the question "
    "is pending.\n"
    "- **K6** is checked in the real app (reopen a completed thread from the history); "
    "this spike has no data layer or login, so it cannot show it.\n"
    "- **K7** you see this welcome message and two starters on an empty chat."
)


def _fake_props(counter: int, label: str) -> dict:
    return {
        "counter": counter,
        "label": label,
        "tabs": ["Tab 1", "Tab 2", "Tab 3"],
        "items": [f"fake row {i:03d} (update {counter})" for i in range(1, 81)],
    }


def _panel(counter: int, label: str) -> cl.CustomElement:
    return cl.CustomElement(
        id=PANEL_ID,
        name="SpikePanel",
        props=_fake_props(counter, label),
        display="inline",
    )


async def _open_panel(label: str) -> None:
    """Open or update the panel with a NEW key and the SAME element id."""
    counter = int(cl.user_session.get(STATE_KEY + "_counter") or 0) + 1
    cl.user_session.set(STATE_KEY + "_counter", counter)
    key = f"spike-{counter}"
    await cl.ElementSidebar.set_elements([_panel(counter, f"{label}/{key}")], key=key)


def _actions() -> list[cl.Action]:
    return [
        cl.Action(name="open_panel", payload={}, label="Open panel"),
        cl.Action(name="update_x5", payload={}, label="Update panel x5 (K1)"),
        cl.Action(name="ask_panel_open", payload={}, label="Ask while panel open (K3)"),
        cl.Action(name="reopen_panel", payload={}, label="Reopen panel (new key) (K3)"),
        cl.Action(name="toggle_title", payload={}, label="Toggle title canvas (K4)"),
        cl.Action(name="start_k5", payload={}, label="Start K5"),
        cl.Action(name="long_step", payload={}, label="Long collapsed step (K6)"),
        cl.Action(name="close_panel", payload={}, label="Close panel (server side)"),
    ]


@cl.set_starters
async def set_starters() -> list[cl.Starter]:
    return [
        cl.Starter(label="Fake starter one", message="Starter one text (fake)."),
        cl.Starter(label="Fake starter two", message="Starter two text (fake)."),
    ]


@cl.on_chat_start
async def on_chat_start() -> None:
    cl.user_session.set(STATE_KEY + "_counter", 0)
    cl.user_session.set(STATE_KEY + "_canvas", False)
    await cl.Message(content=K_HELP, actions=_actions()).send()


@cl.on_message
async def on_message(message: cl.Message) -> None:
    await cl.Message(
        content="Fake echo (no LLM). Buttons are on the welcome message.", actions=_actions()
    ).send()


@cl.action_callback("open_panel")
async def open_panel(action: cl.Action) -> None:
    await _open_panel("open")
    await cl.Message(content="Callback ran: open_panel (panel opened).").send()


@cl.action_callback("update_x5")
async def update_x5(action: cl.Action) -> None:
    for i in range(1, 6):
        await _open_panel(f"update {i}/5")
        await asyncio.sleep(1.5)
    await cl.Message(
        content="Five updates done (counter in the panel should have grown by 5)."
    ).send()


@cl.action_callback("ask_panel_open")
async def ask_panel_open(action: cl.Action) -> None:
    await _open_panel("k3")
    res = await cl.AskActionMessage(
        content="K3: panel is open. Can you click one of these and use the panel?",
        actions=[
            cl.Action(name="k3_yes", payload={"v": "yes"}, label="Answer A"),
            cl.Action(name="k3_no", payload={"v": "no"}, label="Answer B"),
        ],
        timeout=300,
    ).send()
    await cl.Message(content=f"K3 answer received: {res!r}").send()


@cl.action_callback("reopen_panel")
async def reopen_panel(action: cl.Action) -> None:
    await _open_panel("reopen")
    await cl.Message(
        content="Callback ran: set_elements with a new key (did the panel reopen?)."
    ).send()


@cl.action_callback("toggle_title")
async def toggle_title(action: cl.Action) -> None:
    canvas = not bool(cl.user_session.get(STATE_KEY + "_canvas"))
    cl.user_session.set(STATE_KEY + "_canvas", canvas)
    await cl.ElementSidebar.set_title("canvas" if canvas else "Research panel")
    await _open_panel("title")
    await cl.Message(
        content=f"Sidebar title is now {'canvas (50 %)' if canvas else 'default (40 %)'}."
    ).send()


@cl.action_callback("start_k5")
async def start_k5(action: cl.Action) -> None:
    await cl.Message(
        content="K5: press Open panel here while the question below is pending.",
        actions=[cl.Action(name="k5_open", payload={}, label="Open panel (K5)")],
    ).send()
    res = await cl.AskActionMessage(
        content="K5 question, leave it unanswered while you press the button above.",
        actions=[cl.Action(name="k5_done", payload={}, label="Done")],
        timeout=300,
    ).send()
    await cl.Message(content=f"K5 question closed: {res!r}").send()


@cl.action_callback("k5_open")
async def k5_open(action: cl.Action) -> None:
    await _open_panel("k5")
    await cl.Message(content="K5: callback ran while the question was pending.").send()


@cl.action_callback("long_step")
async def long_step(action: cl.Action) -> None:
    async with cl.Step(name="Long output (K6)", default_open=False) as step:
        step.output = "\n".join(
            f"- fake line {i:03d}: some **markdown** text" for i in range(1, 201)
        )
    await cl.Message(
        content="K6 step sent. K6 is checked in the real app (reopen a completed thread)."
    ).send()


@cl.action_callback("close_panel")
async def close_panel(action: cl.Action) -> None:
    await cl.ElementSidebar.set_elements([], key=f"close-{id(action)}")
    await cl.Message(content="Panel closed server side.").send()
