"""Static scan of public/elements/ResearchPanel.jsx (spec section 9, S2): strings are rendered
only as React text children, nothing is clickable as a link, no network or storage access, no
callback into the app, only allowed imports, no Tailwind utility classes, no local state."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ELEMENTS = ROOT / "public" / "elements"
JSX = ELEMENTS / "ResearchPanel.jsx"


def all_jsx() -> list[Path]:
    files = sorted(ELEMENTS.glob("*.jsx"))
    assert JSX in files  # a non-empty glob: the scans below cannot pass vacuously
    return files


FORBIDDEN = (
    "dangerouslySetInnerHTML",
    "innerHTML",
    "<a",
    "href",
    "src=",
    "<img",
    "<iframe",
    "window.open",
    "eval",
    "Function(",
    "fetch(",
    "XMLHttpRequest",
    "localStorage",
    "@/components/markdown",
    "@/components/renderer",
    "sendUserMessage",
    "updateElement",
    "deleteElement",
    "callAction",
)
ALLOWED_IMPORTS = {
    "react",
    "lucide-react",
    "@/components/ui/tabs",
    "@/components/ui/accordion",
    "@/components/ui/badge",
    "@/components/ui/card",
    "@/components/ui/table",
    "@/components/ui/tooltip",
    "@/components/ui/progress",
    "@/components/ui/scroll-area",
    "@/components/ui/separator",
    "@/components/ui/button",
}
IMPORT = re.compile(r"""^\s*import\b[^;\n]*?from\s+["']([^"']+)["']""", re.MULTILINE)
CLASS_NAME = re.compile(r"""className=(?:"([^"]*)"|\{([^}]*)\})""")


def hits(text: str) -> list[str]:
    return [t for t in FORBIDDEN if t in text]


def test_the_file_exists_with_the_element_name_used_by_panel_render() -> None:
    panel_render = importlib.import_module("panel_render")
    assert JSX.name == f"{panel_render.ELEMENT_NAME}.jsx"
    assert JSX.is_file()
    assert re.search(rf"export default function {panel_render.ELEMENT_NAME}\(", JSX.read_text())


def test_no_forbidden_token_in_any_element_file() -> None:
    for path in all_jsx():
        assert hits(path.read_text()) == [], path.name


def test_the_scan_catches_each_forbidden_token() -> None:
    for token in FORBIDDEN:
        assert token in hits(f"x {token} y")


def test_only_allowed_imports_in_any_element_file() -> None:
    for path in all_jsx():
        text = path.read_text()
        modules = IMPORT.findall(text)
        assert modules, path.name  # the regex sees the imports
        assert set(modules) <= ALLOWED_IMPORTS, (path.name, set(modules) - ALLOWED_IMPORTS)
        assert len(re.findall(r"^\s*import\b", text, re.MULTILINE)) == len(modules), path.name


def test_only_rp_classes_no_tailwind_utilities_no_inline_style() -> None:
    text = JSX.read_text()
    attrs = CLASS_NAME.findall(text)
    assert attrs
    for literal, expr in attrs:
        pieces = [literal] if literal else re.findall(r'"([^"]*)"', expr)
        for piece in pieces:
            assert all(t.startswith("rp-") for t in piece.split()), piece
    for piece in re.findall(r'"(rp-[^"\n]*)"', text):  # class names set outside className
        assert all(t.startswith("rp-") for t in piece.split()), piece
    assert "style=" not in text


def test_no_local_state_the_selected_tab_comes_from_props() -> None:
    text = JSX.read_text()
    for hook in ("useState", "useEffect", "useRef", "useReducer"):
        assert hook not in text
    assert "defaultValue={selected}" in text and "p.selected" in text


def test_defined_css_classes_cover_every_class_the_file_uses() -> None:
    used = set(re.findall(r"rp-[a-z-]+", JSX.read_text()))
    css = (ROOT / "public" / "custom.css").read_text()
    missing = {c for c in used if f".{c}" not in css and c != "rp-state-"}
    assert missing == set()
    assert "rp-state-stopped" in css


def test_wording_no_novel_in_the_file() -> None:
    assert not re.search(r"\bnovel\b", JSX.read_text(), re.IGNORECASE)
