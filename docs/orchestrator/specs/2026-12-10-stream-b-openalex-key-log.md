# Spec 2026-12-10 stream-b: OpenAlex key must never reach any log (security)

Confirmed by reviewer (main after D46): `uv run pytest tests/sources/test_openalex.py -q` alone
-> 2 failures; caplog holds an httpx INFO line ("HTTP Request: GET ...?api_key=oa-test-key-123")
(test_openalex.py:289). In the full suite it passes only because another test configured logging
(config.py:460 sets httpx/httpcore to WARNING). Any process that does not call configure_logging,
or raises httpx to INFO/DEBUG, logs the key.

## Goal
Defence in the source layer, independent of logging configuration:
- Preferred: send the OpenAlex key so it is not in the URL httpx logs (check OpenAlex's accepted
  auth; if only `api_key=` query param is accepted, keep it), AND/OR install a redacting
  logging.Filter on the "httpx"/"httpcore" loggers from the HTTP layer (tools/sources/_http.py)
  that masks known secret query params (SECRET_PARAMS in cache.py) in log records — installed when
  a fetcher with a secret is built, idempotent, not dependent on configure_logging.
- Same treatment for the S2 key header (headers are not logged by httpx INFO, verify) and any
  other secret param.
- Test: test_openalex.py passes when run alone; a new test sets httpx and httpcore to DEBUG,
  performs a fake request with a key, and asserts the key is absent from every record (message
  and args) — run in isolation (no reliance on configure_logging).
Acceptance: `uv run just test` green, plus `uv run pytest tests/sources/test_openalex.py` alone
green. Offline. No test weakened. Do not touch contracts.py, agent/, scripts, prompts,
settings.yaml, config.py (unless the filter cannot live in tools/sources: then STOP and report).
One commit, D-row in stream-B.md, report <= 8 lines.
