"""Session-wide test setup.

LANGGRAPH_STRICT_MSGPACK is read once, when `langgraph.checkpoint.serde._msgpack` is first
imported (module constant STRICT_MSGPACK_ENABLED). It must therefore be set here, before any
test module imports langgraph. With it, a type missing from contracts.CHECKPOINT_TYPES comes
back from a checkpoint as a plain dict instead of with a warning, so the checkpoint tests
fail loudly. tests/contracts/test_state_checkpoint.py asserts the flag is active.

It also forces TRACING__ENABLED=false (no Langfuse export from tests).

This file also puts tests/ on sys.path (pytest prepend import mode), so helper modules such
as `contract_factories` import by name from any test directory.
"""

import os

os.environ["LANGGRAPH_STRICT_MSGPACK"] = "true"
# Langfuse tracing is never on in tests, even if .env holds Langfuse keys and settings.yaml
# enables it: nothing may leave the machine (tests/test_tracing.py checks this).
os.environ["TRACING__ENABLED"] = "false"
