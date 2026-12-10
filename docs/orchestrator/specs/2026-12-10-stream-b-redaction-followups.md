# Spec 2026-12-10 stream-b: key redaction follow-ups (review lows of 4d80855)
1. _LOGGER_NAMES (_http.py:52): add httpcore.proxy, httpcore.socks.
2. tests/sources/test_log_redaction.py:46-47: restore logger levels (monkeypatch / finally).
3. Header regex (_http.py:50): word boundary so "monkey: banana" is not masked; test.
4. Also mask `Authorization: Bearer <token>` values; test.
5. Encoded param name (api%5Fkey=) and bare `api_key=v` at string start: mask; test.
Legacy clients (tools/semantic_scholar.py, ingest/arxiv_fetch.py) are out of scope (legacy path).
Acceptance: `uv run just test` green, test_log_redaction.py and test_openalex.py green alone,
offline, no test weakened. Only tools/sources + tests/sources + stream-B.md. One commit, report <= 6 lines.
