"""Where chat messages go in the thread: below the progress, not under the run step.

Chainlit gives every message the parent of the step that is current in the handler (the
``on_message`` run step). Progress steps are top-level, so messages sent from the run would
sit under the run step near the top of the page while the progress grows at the bottom.
``detach_from_run_step`` clears that current step for the rest of the handler, so every
message is top-level too and the thread reads in time order.
"""

from __future__ import annotations

from chainlit.context import local_steps


def detach_from_run_step() -> None:
    local_steps.set([])
