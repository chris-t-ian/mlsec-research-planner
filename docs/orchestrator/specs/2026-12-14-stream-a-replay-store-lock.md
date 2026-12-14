# Spec 2026-12-14 stream-a: fix "database is locked" in the LLM replay store (free)

Evidence (orchestrator, main 0225c12): tests/planner/test_llm_replay.py::test_concurrent_record_writes
fails 3 of 40 runs on an idle machine with OperationalError('database is locked') (also the
earlier unexplained full-suite flakes). Real bug: in record mode parallel literature workers
write concurrently; a lost write becomes a replay miss in the demo.
Likely cause: src/mlsec_planner/llm_replay.py _connect opens a new connection per operation and
runs PRAGMA journal_mode=WAL (and schema creation) each time; the journal-mode switch needs an
exclusive lock and does not honour the busy timeout.

Do: make concurrent put/get reliable: e.g. set WAL and create the schema once per store
(guarded by a threading.Lock / once-flag, and robust across processes), and/or serialise writes
within the process with a per-store lock; a write that still hits "locked" retries with backoff
and finally raises a typed error (never silently drops). Keep atomic single-statement writes.
Tests: the existing test unchanged; add a stress variant (e.g. 16 threads x 50 writes, plus a
second ReplayStore instance on the same file) and a test that a forced persistent lock raises
the typed error. Verify by running the concurrency tests 100x in a loop (report fails/100;
must be 0).
Do not: contracts, prompts, settings, app/.
Acceptance: `uv run just test` green; report max 5 lines incl. the loop result.
