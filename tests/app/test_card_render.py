"""Chainlit layer of the card: elements only (no UI session needed)."""

from __future__ import annotations

import pytest
from card_fixtures import mia_request, prose_request
from card_model import build_card


@pytest.fixture
async def chainlit_context() -> None:
    """cl.Plotly needs a Chainlit context; an HTTP context needs no server."""
    from chainlit.context import init_http_context

    init_http_context()


async def test_card_elements_for_mia_and_prose(chainlit_context: None) -> None:
    import card_render

    elements = card_render.card_elements(build_card(mia_request()))
    assert [e.name for e in elements] == ["Pipeline", "Threat model"]
    assert card_render.card_elements(build_card(prose_request())) == []


async def test_card_elements_are_inline_never_side(chainlit_context: None) -> None:
    # the only "side" element of a session is the panel (Chainlit 2.12.0 shows all side elements)
    import card_render

    elements = card_render.card_elements(build_card(mia_request()))
    assert elements and all(e.display == "inline" for e in elements)
