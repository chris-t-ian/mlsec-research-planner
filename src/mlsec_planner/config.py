"""Application configuration: secrets from .env, everything else from config/settings.yaml."""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SETTINGS_YAML = PROJECT_ROOT / "config" / "settings.yaml"
ENV_FILE = PROJECT_ROOT / ".env"

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class ModelPrice(BaseModel):
    """List price of one model in USD per 1M tokens."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    usd_per_1m_in: float = Field(ge=0)
    usd_per_1m_out: float = Field(ge=0)


class ModelsConfig(BaseModel):
    main: str
    judge: str
    # O3 overclaim check of the critic node; its provider must differ from main/worker (D41).
    critic: str
    # Optional. Absent: no fallback model is built (llm.py adds no with_fallbacks) and the UI
    # offers main and ``selectable`` only.
    fallback: str | None = None
    # Extra models a user may pick for answering (UI model setting), besides main and fallback.
    selectable: list[str] = Field(default_factory=list)
    # Query rewriter for query translation / self-query strategies; judge if unset.
    # (Its former user eval/tune_retrieval.py was removed with the legacy Q&A path.)
    retrieval_tuning: str | None = None
    # Independent claim judge of the removed Q&A eval (eval/run_eval.py, deleted 2026-12-14).
    # Kept because model IDs are Chris-owned; currently unused except in the price check.
    eval_judge: str | None = None
    # Price per model ID (budget guard). Every configured model ID needs an entry.
    prices: dict[str, ModelPrice] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _every_model_has_a_price(self) -> ModelsConfig:
        missing = [m for m in self.configured_ids() if m not in self.prices]
        if missing:
            raise ValueError(f"models.prices has no entry for: {', '.join(missing)}")
        return self

    def configured_ids(self) -> list[str]:
        """Every model ID this section names, each once."""
        ids = [self.main, self.judge, self.critic, self.fallback, *self.selectable]
        ids += [self.retrieval_tuning, self.eval_judge]
        ids = [m for m in ids if m is not None]
        return list(dict.fromkeys(ids))

    def price_for(self, model: str) -> ModelPrice:
        """Price of `model`; KeyError if it has no entry in models.prices."""
        try:
            return self.prices[model]
        except KeyError:
            raise KeyError(f"models.prices has no entry for {model}") from None

    def choices(self) -> list[str]:
        """Models a session may answer with: main first, then fallback (if set), ``selectable``."""
        ids = [self.main, self.fallback, *self.selectable]
        return list(dict.fromkeys(m for m in ids if m is not None))


class LLMConfig(BaseModel):
    base_url: str = "https://openrouter.ai/api/v1"
    timeout_s: float = Field(default=60.0, gt=0)
    max_retries: int = Field(default=3, ge=0)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(
        default=8192,
        gt=0,
        description="Output cap per call. OpenRouter reserves credit for this many output "
        "tokens before each request, so an unset cap (provider maximum) blocks calls on a "
        "low balance.",
    )
    prompt_cache: bool = Field(
        default=True,
        description="Ask Anthropic models for automatic prompt caching: repeated prompt "
        "prefixes (system prompt, earlier tool results) are billed at the cache-read rate.",
    )
    replay_mode: Literal["off", "record", "replay"] = Field(
        default="off",
        description="Demo mode for LLM calls. off: normal. record: real call, the raw response "
        "is stored under paths.cache_dir (llm_replay.sqlite3). replay: never touches the "
        "network; a request that was not recorded raises ReplayMissError.",
    )


class PathsConfig(BaseModel):
    raw_dir: Path = Path("data/raw")
    index_dir: Path = Path("data/index")
    papers_file: Path = Path("data/papers.yaml")
    processed_dir: Path = Path("data/processed")
    strategies_file: Path = Path("config/strategies.yaml")
    cache_dir: Path = Path("data/cache")
    # JSONL audit log of every agent tool call (see mlsec_planner.security.tool_policy).
    audit_log: Path = Path("data/logs/tool_audit.jsonl")
    # SQLite database of the Chainlit chat history (schema: mlsec_planner.persistence).
    chat_db: Path = Path("data/chainlit.db")

    def resolve(self, root: Path = PROJECT_ROOT) -> PathsConfig:
        """Return a copy with relative paths anchored at the project root."""

        def _abs(p: Path) -> Path:
            return p if p.is_absolute() else root / p

        return PathsConfig(
            raw_dir=_abs(self.raw_dir),
            index_dir=_abs(self.index_dir),
            papers_file=_abs(self.papers_file),
            processed_dir=_abs(self.processed_dir),
            strategies_file=_abs(self.strategies_file),
            cache_dir=_abs(self.cache_dir),
            audit_log=_abs(self.audit_log),
            chat_db=_abs(self.chat_db),
        )


class ArxivConfig(BaseModel):
    api_url: str = "https://export.arxiv.org/api/query"
    eprint_url: str = "https://export.arxiv.org/e-print"
    pdf_url: str = "https://export.arxiv.org/pdf"
    # arXiv terms of use: at most one request every 3 seconds. Not configurable below that.
    min_interval_s: float = Field(default=3.0, ge=3.0)
    timeout_s: float = Field(default=60.0, gt=0)
    max_retries: int = Field(default=3, ge=0)
    backoff_s: float = Field(default=3.0, ge=0)
    max_download_mb: int = Field(default=100, gt=0)
    max_extract_mb: int = Field(default=500, gt=0)
    user_agent: str = "research-assistant-corpus/0.1"


class SemanticScholarConfig(BaseModel):
    api_url: str = "https://api.semanticscholar.org/graph/v1"
    timeout_s: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=4, ge=0)
    backoff_s: float = Field(default=2.0, ge=0)
    # Keyed access is limited to 1 request/s; unauthenticated traffic shares a global pool.
    min_interval_s: float = Field(default=1.0, ge=0)
    cache_ttl_h: float = Field(default=24.0, ge=0)
    user_agent: str = "research-assistant/0.1"


class LimitsConfig(BaseModel):
    max_question_chars: int = Field(default=2000, gt=0)
    # Per chat session, sliding 60 s window (mlsec_planner.security.rate_limit).
    messages_per_minute: int = Field(default=20, ge=1, le=1000)


class RetrievalConfig(BaseModel):
    top_k: int = Field(default=8, gt=0)
    bm25_weight: float = Field(default=0.5, ge=0.0)
    dense_weight: float = Field(default=0.5, ge=0.0)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Prepended to queries only (not documents). BGE v1.5 retrieval instruction; set to ""
    # for models that do not use one.
    query_instruction: str = "Represent this sentence for searching relevant passages: "
    embedding_batch_size: int = Field(default=32, gt=0)
    collection_name: str = "chunks"
    # Cross-encoder used by strategies with ``rerank: true``.
    reranker_model: str = "BAAI/bge-reranker-base"
    # Input length in reranker tokens: query + chunk + special tokens.
    reranker_max_length: int = Field(default=512, gt=0)
    # Queries are cut to this many reranker tokens before scoring, leaving the rest for the
    # chunk; chunks counted larger by the reranker's tokenizer can still lose their tail.
    reranker_query_max_tokens: int = Field(default=64, gt=0)
    reranker_batch_size: int = Field(default=16, gt=0)
    # Reciprocal Rank Fusion constant: score = sum 1 / (rrf_k + rank).
    rrf_k: int = Field(default=60, gt=0)


class ChunkingConfig(BaseModel):
    """Chunk sizes in tokens of the embedding model's tokenizer (``retrieval.embedding_model``),
    without special tokens. ``max_tokens`` must fit the model's input limit; ingest checks it."""

    max_tokens: int = Field(default=400, gt=0)
    overlap_tokens: int = Field(default=60, ge=0)

    @model_validator(mode="after")
    def _check_overlap(self) -> ChunkingConfig:
        if self.overlap_tokens >= self.max_tokens:
            raise ValueError("overlap_tokens must be smaller than max_tokens")
        return self


class GenerationConfig(BaseModel):
    """Cited answer generation (see mlsec_planner.generation)."""

    # Spotlighting by datamarking (Hines et al. 2024): additionally replace every whitespace
    # run in source text with ``datamark_char``. Delimiters with a random boundary are always on.
    datamarking: bool = False
    datamark_char: str = Field(default=chr(0x02C6), min_length=1, max_length=1)
    # Length of the source excerpt stored on each Citation.
    excerpt_chars: int = Field(default=300, gt=0)


class AgentConfig(BaseModel):
    """Settings of the removed Q&A agent; only default_strategy is still read (startup check)."""

    default_strategy: str = Field(default="hybrid", pattern=r"^[a-z0-9_]+$")
    # Completed earlier turns (question + final answer) passed to the model.
    history_turns: int = Field(default=6, ge=0, le=50)
    # Hard cap per turn; the policy never allows more than this many tool calls.
    max_tool_calls_per_turn: int = Field(default=6, ge=1, le=6)
    # Agent model calls per turn (each may request several tool calls).
    max_agent_steps: int = Field(default=6, ge=1, le=20)
    # Characters of one tool result shown to the model (JSON, spotlighted).
    max_tool_result_chars: int = Field(default=6000, gt=0)


class VerificationConfig(BaseModel):
    """Claim verification after answer generation (see mlsec_planner.verification)."""

    # off: no check; flag: mark claims only; remove: drop unsupported sentences and say so;
    # regenerate: one retry with the list of unsupported claims (then flag what remains).
    policy: Literal["off", "flag", "remove", "regenerate"] = "flag"
    # Claims per judge call (one structured call per batch).
    batch_size: int = Field(default=10, ge=1, le=25)
    # Characters of chunk text kept on each side of an evidence span (UI highlighting).
    context_chars: int = Field(default=300, ge=0, le=2000)
    # Characters of one cited chunk shown to the judge.
    max_chunk_chars: int = Field(default=6000, gt=0)


class InjectionConfig(BaseModel):
    """Prompt-injection detection on user input."""

    warn_threshold: float = Field(default=0.4, ge=0.0, le=1.0)
    block_threshold: float = Field(default=0.8, ge=0.0, le=1.0)
    # Optional Hugging Face classifier (Apache-2.0, downloaded on first use).
    classifier_enabled: bool = False
    classifier_model: str = "protectai/deberta-v3-base-prompt-injection-v2"
    classifier_max_length: int = Field(default=512, gt=0)

    @model_validator(mode="after")
    def _check_thresholds(self) -> InjectionConfig:
        if self.warn_threshold > self.block_threshold:
            raise ValueError("warn_threshold must not exceed block_threshold")
        return self


class SecurityConfig(BaseModel):
    injection: InjectionConfig = InjectionConfig()
    # Single whitespace-free tokens longer than this are rejected (obfuscation, payloads).
    max_token_chars: int = Field(default=200, gt=0)


class LoggingConfig(BaseModel):
    level: str = "INFO"


class PlannerConfig(BaseModel):
    """Tunables of the research-planner graph. No code defaults: every value comes from the
    `planner:` section of settings.yaml. Bounds follow the contracts where one exists
    (WorkerTask.max_tool_calls <= 12, SearchRequest.max_results <= 25)."""

    run_budget_usd: float = Field(gt=0, le=1.0)  # one run; whole-project credit is about $5
    max_lit_rounds: int = Field(ge=1, le=5)
    saturation_min_new_papers: int = Field(ge=0, le=25)
    worker_max_tool_calls: int = Field(ge=1, le=12)
    judge_max_papers: int = Field(ge=1, le=50)
    judge_max_passages_per_paper: int = Field(ge=1, le=10)
    # How papers are ordered before the judge_max_papers cut: "score" = best Passage.score
    # (not comparable across queries and sources); "rerank" = best PassageScorer relevance
    # over all their passages (D42). Chris 2026-12-10.
    judge_paper_ranking: Literal["score", "rerank"] = "score"
    lit_top_k: int = Field(ge=1, le=25)
    # False: no fallback model, so every LLMCall is attributed to the model that answered
    # (llm.py prices a fallback answer at the primary model's price). Bake-off: false.
    use_fallback_model: bool
    # Designer branch (designer -> writer) in the graph; Chris enables it after writing prompts.
    design_enabled: bool = False
    # Targeted in-paper search before a second judge pass (PARTIALLY_DONE, uncovered target).
    # Code default True (spec 2026-12-15); settings.yaml may override it.
    targeted_search_enabled: bool = True


class LocalKBSourceConfig(BaseModel):
    """Local knowledge base as a literature source (tools.sources.LocalKBClient)."""

    # False: the factory does not build this source.
    enabled: bool = True
    # Strategy from config/strategies.yaml. Must have no LLM stages (query_translation none,
    # use_filters false); LocalKBClient refuses others, so the source never makes a paid call.
    strategy: str = Field(default="hybrid", pattern=r"^[a-z0-9_]+$")
    # Honour SearchRequest.topic as an index filter. When on and the filtered search returns
    # fewer than max_results chunks, the search is repeated without the topic filter.
    topic_filter: bool = False


class HttpSourceConfig(BaseModel):
    """One external literature API (tools.sources._http.HttpFetcher)."""

    # False: the factory builds no client, limiter or cache traffic for this source.
    enabled: bool = True
    base_url: str
    # Shared per-source limiter: at most one request start every min_interval_s, at most
    # max_concurrent requests in flight (across all literature workers).
    min_interval_s: float = Field(ge=0)
    max_concurrent: int = Field(ge=1, le=10)
    timeout_s: float = Field(default=30.0, gt=0)
    # Retries after the first attempt, on 429 / 5xx / timeouts / connection errors.
    max_retries: int = Field(default=3, ge=0, le=8)
    # Exponential backoff with full jitter: uniform(0, min(backoff_max_s, base * 2**n)).
    backoff_base_s: float = Field(default=2.0, ge=0)
    backoff_max_s: float = Field(default=30.0, ge=0)
    # A Retry-After longer than this is not waited for: the call fails as rate_limited.
    max_retry_after_s: float = Field(default=60.0, ge=0)


class ArxivSourceConfig(HttpSourceConfig):
    # arXiv API terms: at most one request every 3 seconds, a single connection at a time.
    base_url: str = "https://export.arxiv.org/api/query"
    min_interval_s: float = Field(default=3.0, ge=3.0)
    max_concurrent: int = Field(default=1, ge=1, le=1)


class SemanticScholarSourceConfig(HttpSourceConfig):
    # Unauthenticated shared pool: about 1 request/s, never more than 3 concurrent.
    base_url: str = "https://api.semanticscholar.org/graph/v1"
    min_interval_s: float = Field(default=1.0, ge=1.0)
    max_concurrent: int = Field(default=3, ge=1, le=3)


class OpenAlexSourceConfig(HttpSourceConfig):
    base_url: str = "https://api.openalex.org"
    min_interval_s: float = Field(default=0.2, ge=0.1)
    max_concurrent: int = Field(default=3, ge=1, le=5)


class SourcesConfig(BaseModel):
    """Literature sources of the research planner (Stream B, tools/sources/)."""

    local_kb: LocalKBSourceConfig = LocalKBSourceConfig()
    # Serve every HTTP source from the response cache only: a miss is a ToolError, and no
    # request ever reaches the network. Required for the offline demo.
    demo_mode: bool = False
    # Cached raw responses younger than this are reused in live mode (demo mode ignores age).
    cache_ttl_h: float = Field(default=168.0, ge=0)
    # SQLite file under paths.cache_dir.
    cache_file: str = Field(default="sources.sqlite3", pattern=r"^[A-Za-z0-9_.\-]+$")
    # Sent as User-Agent. Generic on purpose: no personal contact data.
    user_agent: str = "mlsec-research-planner/0.1"
    arxiv: ArxivSourceConfig = ArxivSourceConfig()
    semantic_scholar: SemanticScholarSourceConfig = SemanticScholarSourceConfig()
    openalex: OpenAlexSourceConfig = OpenAlexSourceConfig()


class BudgetConfig(BaseModel):
    """Budget guard of the planner graph (agent/planner/llm_client.py). Required section of
    settings.yaml, no code defaults."""

    # Prompt-token upper bound = tiktoken o200k_base count x this factor. The configured
    # models use other tokenizers; the factor covers the difference. Never below 1.
    token_estimate_factor: float = Field(ge=1.0, le=4.0)


class TracingConfig(BaseModel):
    """Optional Langfuse tracing of planner runs (src/mlsec_planner/tracing.py). Observability
    only: a tracing failure never stops a run. Needs LANGFUSE_PUBLIC_KEY and
    LANGFUSE_SECRET_KEY in .env; always off in demo mode (replay / sources.demo_mode), which must
    stay offline."""

    enabled: bool = False
    base_url: str = "https://cloud.langfuse.com"
    # Langfuse "environment" attribute of every trace (lowercase letters, digits, - and _).
    environment: str = Field(default="development", pattern=r"^[a-z0-9_-]{1,40}$")
    # Longest wait for the end-of-run flush (also the per-request export timeout, min 1 s).
    flush_timeout_s: float = Field(default=5.0, gt=0, le=60)


class Settings(BaseSettings):
    """Merged settings. Priority: init kwargs > environment > .env > settings.yaml."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        yaml_file=SETTINGS_YAML,
        env_nested_delimiter="__",
    )

    # Secrets (from environment / .env only).
    openrouter_api_key: SecretStr | None = None
    semantic_scholar_api_key: SecretStr | None = None
    # Optional for the OpenAlex source (sent as the api_key query parameter, never cached).
    openalex_api_key: SecretStr | None = None
    # Single demo login of the web UI (chat history needs authentication).
    demo_username: str | None = None
    demo_password: SecretStr | None = None
    # Signs Chainlit session tokens (read by Chainlit itself; here only checked at startup).
    chainlit_auth_secret: SecretStr | None = None
    # Langfuse Cloud keys for the optional tracing (tracing: section of settings.yaml).
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None

    # Non-secret config (from settings.yaml).
    models: ModelsConfig
    llm: LLMConfig = LLMConfig()
    paths: PathsConfig = PathsConfig()
    limits: LimitsConfig = LimitsConfig()
    retrieval: RetrievalConfig = RetrievalConfig()
    chunking: ChunkingConfig = ChunkingConfig()
    arxiv: ArxivConfig = ArxivConfig()
    semantic_scholar: SemanticScholarConfig = SemanticScholarConfig()
    generation: GenerationConfig = GenerationConfig()
    agent: AgentConfig = AgentConfig()
    verification: VerificationConfig = VerificationConfig()
    security: SecurityConfig = SecurityConfig()
    logging: LoggingConfig = LoggingConfig()
    planner: PlannerConfig
    sources: SourcesConfig = SourcesConfig()
    budget: BudgetConfig
    tracing: TracingConfig = TracingConfig()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls),
        )


class ConfigError(RuntimeError):
    """Raised when configuration is missing or invalid."""


MAX_CONFIG_ERRORS = 10


def describe_validation_error(exc: ValidationError) -> str:
    """Readable summary of a settings ValidationError: one line per field, no input values
    (they may be secrets)."""
    lines = [f"Invalid configuration in {SETTINGS_YAML.relative_to(PROJECT_ROOT)} or .env:"]
    errors = exc.errors(include_url=False, include_input=False, include_context=False)
    for err in errors[:MAX_CONFIG_ERRORS]:
        loc = ".".join(str(x) for x in err.get("loc", ())) or "(root)"
        msg = str(err.get("msg", "invalid value")).removeprefix("Value error, ")
        lines.append(f"  {loc}: {msg}")
    if len(errors) > MAX_CONFIG_ERRORS:
        lines.append(f"  ... and {len(errors) - MAX_CONFIG_ERRORS} more")
    return "\n".join(lines)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once per process and configure logging."""
    try:
        settings = Settings()  # type: ignore[call-arg]  # fields come from yaml/env sources
    except ValidationError as exc:
        raise ConfigError(describe_validation_error(exc)) from exc
    configure_logging(settings.logging.level)
    return settings


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once. Safe to call repeatedly."""
    root = logging.getLogger()
    numeric = logging.getLevelName(level.upper())
    if not isinstance(numeric, int):
        numeric = logging.INFO
    if not root.handlers:
        logging.basicConfig(level=numeric, format=_LOG_FORMAT)
    else:
        root.setLevel(numeric)
    # Keep noisy HTTP client logs (which may include URLs/headers) quiet.
    for noisy in ("httpx", "httpx2", "httpcore", "openai", "pylatexenc", "pdfminer", "absl"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
