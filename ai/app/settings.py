from __future__ import annotations

from functools import lru_cache

from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_INTERNAL_KEY = "dev-internal-key"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BE_", env_file=".env", extra="ignore")

    environment: Literal["dev", "test", "prod"] = "dev"
    dotnet_base_url: str = "http://localhost:8001"
    dotnet_service_token: str = "dev-service-token"  # dev only: in production .NET sends a per-tenant
    # token with each run (RunRequest.service_token)
    internal_api_key: str = DEV_INTERNAL_KEY
    cache_dir: str = ".cache"
    page_size: int = 10000
    # Default: a self-hosted open-weight model (Qwen3.8-27B) on our own hardware. No paid API, no paid fallback.
    llm_provider: str = "local"  # local | ollama | vllm | llamacpp | anthropic (optional) | "" = off
    llm_model: str = ""  # empty = the adapter's default (Qwen3.8-27B GGUF for local)
    llm_base_url: str = ""  # local runtime, OpenAI-compatible; empty = Ollama on localhost:11434/v1
    llm_api_key: str = ""  # local: optional (vLLM --api-key); anthropic: else ANTHROPIC_API_KEY
    llm_timeout_s: float = 120.0  # per request; local models on CPU/Mac are slower than hosted APIs
    llm_max_retries: int = 1
    llm_max_tokens: int = 2048
    llm_think: bool = False  # local: reasoning mode (slower; numbers come from tools anyway)
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"  # anthropic only
    llm_fallbacks: bool = False  # anthropic only: paid server-side fallback model; off by default
    # Any provider outside our own infrastructure (anthropic, ...) sends tenant data abroad: off until a PDPL review
    # and Mohamed's approval (CLAUDE.md). With it off, such a provider answers the fixed "unavailable" text.
    llm_allow_external: bool = False
    # Model registry (config/models.yaml; docs/LOCAL_MODELS.md "Choosing a model"): one setting switches the model, and
    # a role can have its own (specialists from Phase 4). Empty = the file's choice (or the old variables above).
    llm_profile: str = ""
    llm_profile_master: str = ""
    llm_profile_analytics: str = ""
    llm_profile_forecast: str = ""
    llm_profile_operations: str = ""
    models_file: str = "config/models.yaml"
    llm_min_context_tokens: int = 8192  # scripts/check_llm_context.py and the eval refuse a runtime that keeps less
    # Assistant turn (plan docs/plans/ASSISTANT_AGENTS.md, Phase 1)
    assistant_deadline_s: float = 45.0  # one turn; the .NET chat gateway allows 60 s
    assistant_max_calls_per_round: int = 4
    assistant_max_calls_per_turn: int = 8
    assistant_max_result_bytes: int = 12000  # one shaped tool result; larger answers are refused, never cut
    assistant_tools: str = ""  # "" = every tool with a backend; "all"; or a comma-separated list
    assistant_message_max_chars: int = 4000
    assistant_history_max_chars: int = 6000
    # Router, orchestrator and specialists (plan Phase 4). Off until the benchmark rule in plan §6.2 is met
    assistant_multi_agent: bool = False
    # C-031 fields (status, error_code, evidence, proposed_actions, model) in /internal/chat; off until .NET agrees
    assistant_response_details: bool = False
    assistant_specialist_workers: int = (
        3  # specialists at a time; 1 when the model server handles one request at a time
    )
    assistant_stale_after_hours: float = 48.0  # a forecast issued longer ago is flagged as possibly out of date
    snapshots_to_keep: int = 7  # per tenant; older snapshots are deleted after each run
    # POST /internal/runs answers 503 when an engine that would run lacks its packages (see app/readiness.py).
    # Off until the .NET developer confirms the new status code (ai/docs/dotnet/CONTRACTS_CHANGELOG.md, C-001).
    refuse_runs_when_not_ready: bool = False
    # Run outcome "nothing_to_do" when every engine skipped (today that reads "completed"). Off until the .NET
    # developer confirms the new value (CONTRACTS_CHANGELOG.md, C-010; Phase 1 item 11, D-P4).
    outcome_nothing_to_do: bool = False
    # runs waiting behind the one in progress (one run at a time per container, C-026); one more is refused with 429
    max_queued_runs: int = 50

    @model_validator(mode="after")
    def _no_default_secrets_in_prod(self) -> "Settings":
        weak = len(self.internal_api_key) < 32 or self.internal_api_key == DEV_INTERNAL_KEY
        if self.environment == "prod" and weak:
            raise ValueError("BE_INTERNAL_API_KEY must be set to a random value of 32+ characters in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
