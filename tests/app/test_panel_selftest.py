"""The manual self-test app builds its hostile panel views (offline; no server is started)."""

from __future__ import annotations

import importlib.util
import json
import unicodedata
from pathlib import Path
from typing import Any

from card_model import build_card
from gate1_model import build_gate1_view
from panel_model import start_view, with_gate1, with_gate2

APP = Path(__file__).resolve().parent / "manual" / "panel_selftest_app.py"


def load() -> Any:
    spec = importlib.util.spec_from_file_location("panel_selftest_app", APP)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_fixture_arrives_as_literal_data_without_hidden_characters() -> None:
    app = load()
    view = with_gate1(start_view(app.EVIL[:900]), build_gate1_view(app._hostile_gate1(True)))
    request = app._hostile_gate2()
    props = with_gate2(view, build_card(request), request.assessment).to_props()
    text = json.dumps(props, ensure_ascii=False)
    assert "evil.example" in text and "javascript:alert(1)" in text  # data, not removed
    assert not any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in text.replace("\\", ""))
    assert props["plan"]["idea"].startswith("ctrl:")  # the control characters are gone
