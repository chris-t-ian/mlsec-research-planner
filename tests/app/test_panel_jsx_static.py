"""Static scan of public/elements/Workspace.jsx (spec section 9, S2): strings are rendered
only as React text children, nothing is clickable as a link, no network or storage access, no
callback into the app, only allowed imports, no Tailwind utility classes, no local state."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ELEMENTS = ROOT / "public" / "elements"
JSX = ELEMENTS / "Workspace.jsx"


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


def _css_rules() -> dict[str, str]:
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "public" / "custom.css").read_text(), flags=re.S)
    return {sel.strip(): body for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)}


def test_no_wide_layout_no_page_level_horizontal_scroll() -> None:
    text = JSX.read_text()
    for tag in ("<table", "<th", "<td", "<pre", "rp-table"):  # rows are stacked, not a grid
        assert tag not in text
    rules = {s: b for s, b in _css_rules().items() if "rp-" in s}
    assert rules
    for selector, body in rules.items():
        assert "overflow-x: auto" not in body and "overflow-x: scroll" not in body, selector
        assert not re.search(r"(?<![-\w])overflow:\s*(auto|scroll)", body), selector
        assert "white-space: nowrap" not in body and "white-space: pre" not in body, selector
        assert not re.search(r"(?<![-\w])(min-)?width:\s*\d+(\.\d+)?(px|rem|em|vw)", body), selector
        assert "display: grid" not in body and "display: table" not in body, selector
    root = rules[".rp-root"]
    assert "overflow-wrap: anywhere" in root
    assert "max-width: 100%" in root and "overflow-x: hidden" in root


def test_parameter_and_check_rows_are_stacked() -> None:
    text = JSX.read_text()
    for part in ("Allowed: ", "Why: ", "rp-row-label", "rp-row-badge", "function ParamRows"):
        assert part in text


def test_hierarchy_classes_are_used_and_styled() -> None:
    text, rules = JSX.read_text(), _css_rules()
    for cls in (
        "rp-title",
        "rp-breadcrumb",
        "rp-lead",
        "rp-callout",
        "rp-verdict-head",
        "rp-number",
    ):
        assert cls in text and f".{cls}" in rules, cls
    for heading in ("How I understood it", "Questions", "Assumptions", "Closest work"):
        assert f'"{heading}"' in text


def test_the_stepper_is_plain_text_from_props_with_rp_classes() -> None:
    text = JSX.read_text()
    assert "function Stepper(" in text and "p.phases" in text
    for part in ("ph.label", "ph.note", "ph.status"):
        assert part in text  # label, typed note and status come from props
    assert "key={p.select_rev}" in text  # a stepper-only update keeps the user's tab


def test_emphasis_is_rendered_only_as_react_elements_of_text_children() -> None:
    """Italic and bold come from structured spans (props {t, s}): em / strong React elements
    whose only child is the text ``sp.t``; no HTML string, no raw-markup property."""
    text = JSX.read_text()
    assert "function Rich(" in text
    assert "<em key={i}>{sp.t}</em>" in text and "<strong key={i}>{sp.t}</strong>" in text
    assert text.count("<em") == 1 and text.count("<strong") == 1
    assert "__html" not in text and "createElement" not in text
    for field in (
        "overlap_spans",
        "difference_spans",
        "restated_spans",
        "lead_spans",
        "body_spans",
    ):
        assert field in text
    assert "q.spans" in text


def test_the_report_tab_shows_only_fixed_props_as_text() -> None:
    text = JSX.read_text(encoding="utf-8")
    assert 'report: "Report"' in text and "<ReportTab" in text
    assert "report.status" in text and "report.cost" in text and "report.note" in text


SVG_FORBIDDEN = (
    "foreignObject",
    "<use",
    "xlink",
    "url(",
    "<image",
    "<script",
    "<animate",
    "<set ",
    "<style",
    "javascript:",
    "data:",
)
EVENT_HANDLER = re.compile(r"\bon[A-Z][A-Za-z]*=")


def test_svg_tokens_are_not_used_and_no_event_handler_props() -> None:
    text = JSX.read_text()  # the spike file keeps its own onClick; Workspace.jsx has none
    for token in SVG_FORBIDDEN:
        assert token not in text, token
    assert not EVENT_HANDLER.search(text)
    assert "style=" not in text


def test_the_svg_scan_catches_each_token() -> None:
    for token in SVG_FORBIDDEN:
        assert token in f"x {token} y"
    assert EVENT_HANDLER.search("<g onClick={f}>")


def test_the_diagram_is_svg_react_elements_of_typed_props_only() -> None:
    text = JSX.read_text()
    assert "function Diagram(" in text and "<svg" in text
    used = set(re.findall(r"<(svg|g|rect|text|line|path)\b", text))
    assert used == {"svg", "g", "rect", "text", "path"}
    assert 'width="100%"' in text and "viewBox=" in text  # scales to its box
    for field in ("d.title", "d.width", "d.height", "b.label", "e.label", "e.head", "e.d", "l.t"):
        assert field in text
    assert "n.tag.text" in text and "d.truncated" in text and "exp.diagram_note" in text
    assert "<Diagram " in text


def test_svg_loops_are_bounded_maps_over_props() -> None:
    text = JSX.read_text()
    for loop in ("while (", "for (", "do {"):
        assert loop not in text


def test_the_diagram_scrolls_inside_its_own_box_with_theme_colours() -> None:
    rules = _css_rules()
    box = rules[".rp-diagram"]
    assert "overflow-x: hidden" in box and "overflow-y: auto" in box
    assert "max-width: 100%" in box
    svg_rules = {s: b for s, b in rules.items() if s.startswith(".rp-svg")}
    assert svg_rules
    for selector, body in svg_rules.items():
        for value in re.findall(r"(?:fill|stroke):\s*([^;]+);", body):
            assert "var(--" in value or value.strip() == "none", (selector, value)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", body), selector
    assert "url(" not in (ROOT / "public" / "custom.css").read_text()


def test_parameters_are_a_table_with_column_headers_that_wraps_in_the_panel() -> None:
    text, rules = JSX.read_text(), _css_rules()
    for part in ('role="table"', 'role="columnheader"', "Parameter", "Allowed", "Why"):
        assert part in text
    assert "min-width: 0" in rules[".rp-pcell"] and "overflow-wrap: anywhere" in rules[".rp-pcell"]
