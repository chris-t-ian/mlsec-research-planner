# Stream B decision log

One entry per ambiguity resolved without asking (format: date | question | options | choice | reason).

- 2026-12-09 | Local KB failures have no fitting ToolError kind | new kind / map | invalid query -> parse, index missing/broken -> not_found, other -> http; all non-retryable | Chris confirmed (stop 1); no contract change
- 2026-12-09 | Run the local KB integration test myself? | run / hand over | hand over the command | real index + torch + embedding model is near the 2 GB limit, and opening the shared Chroma dir may write to it
