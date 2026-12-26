"""Model registry (plan Phase 8, brought forward): named profiles in config/models.yaml, a choice per role, and one
setting or one command to switch.

Choice for a role: BE_LLM_PROFILE_<ROLE>, else BE_LLM_PROFILE, else the old BE_LLM_PROVIDER / BE_LLM_MODEL /
BE_LLM_BASE_URL if set, else the role's profile in the files (models.local.yaml over models.yaml), else the default
profile. `ollama:<name>` names any installed Ollama model. Old tuning variables (BE_LLM_TIMEOUT_S, ...) still apply
when set. External models are blocked unless BE_LLM_ALLOW_EXTERNAL=true.
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, fields, replace
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from app.settings import Settings
from clients.llm_client import BlockedLLM, LLMClient, get_llm
from clients.local_llm import DEFAULT_MODEL
from clients.ollama_llm import CLOUD_NAME

ROOT = Path(__file__).resolve().parents[1]  # ai/
ROLES = ("default", "master", "analytics", "forecast", "operations")
PROVIDERS = ("ollama", "vllm", "llamacpp", "openai_compatible", "local", "anthropic", "")
OLD_CHOICE = frozenset({"llm_provider", "llm_model", "llm_base_url"})
OLD_TUNING = {
    "llm_max_tokens": "max_tokens",
    "llm_timeout_s": "timeout_s",
    "llm_max_retries": "max_retries",
    "llm_think": "thinking",
}


@dataclass(frozen=True)
class ModelProfile:
    name: str
    provider: str
    model: str
    base_url: str = ""
    context: int = 16384
    temperature: float = 0.2
    max_tokens: int = 2048
    thinking: bool = False
    timeout_s: float = 120.0
    max_retries: int = 1
    tool_calling: bool = True
    arabic: bool = True
    api_key_env: str = ""


BUILTIN = ModelProfile(name="qwen-local", provider="ollama", model=DEFAULT_MODEL)


@dataclass(frozen=True)
class Registry:
    profiles: dict[str, ModelProfile]
    default_profile: str
    roles: dict[str, str]

    def get(self, name: str) -> ModelProfile:
        if name.startswith("ollama:") and len(name) > len("ollama:"):
            return ModelProfile(name=name, provider="ollama", model=name[len("ollama:") :])
        if name not in self.profiles:
            known = ", ".join(sorted(self.profiles))
            raise ValueError(f"unknown model profile '{name}' (known: {known}; or ollama:<model>)")
        return self.profiles[name]


def models_path(settings: Settings) -> Path:
    path = Path(settings.models_file)
    return path if path.is_absolute() else ROOT / path


def local_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.local{path.suffix}")


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or set(data) - {"default_profile", "roles", "profiles"}:
        raise ValueError(f"{path.name}: expected default_profile, roles and profiles")
    return data


def _profile(name: str, spec: Any, source: str) -> ModelProfile:
    allowed = {f.name for f in fields(ModelProfile)} - {"name"}
    if not isinstance(spec, dict) or set(spec) - allowed:
        unknown = sorted(set(spec) - allowed) if isinstance(spec, dict) else spec
        raise ValueError(f"{source}: profile '{name}' has unknown fields {unknown}")
    profile = ModelProfile(name=name, **spec)
    if profile.provider not in PROVIDERS:
        raise ValueError(f"{source}: profile '{name}' has unknown provider '{profile.provider}'")
    return profile


@lru_cache(maxsize=8)
def _load(path: str, stamp: tuple[int, int]) -> Registry:
    main, local = _read(Path(path)), _read(local_path(Path(path)))
    specs = {**(main.get("profiles") or {}), **(local.get("profiles") or {})}
    profiles = {name: _profile(name, spec, Path(path).name) for name, spec in specs.items()}
    if not profiles:
        profiles = {BUILTIN.name: BUILTIN}
    roles = {**(main.get("roles") or {}), **(local.get("roles") or {})}
    default = local.get("default_profile") or main.get("default_profile") or next(iter(profiles))
    registry = Registry(profiles, default, roles)
    if unknown := set(roles) - set(ROLES):
        raise ValueError(f"unknown roles {sorted(unknown)} (known: {', '.join(ROLES)})")
    for name in [default, *roles.values()]:
        registry.get(name)  # every chosen profile exists
    return registry


def load_registry(path: Path) -> Registry:
    """The registry of `path` with this machine's choices (models.local.yaml) on top; re-read when a file changes."""

    def stamp(p: Path) -> int:
        return p.stat().st_mtime_ns if p.exists() else 0

    return _load(str(path), (stamp(path), stamp(local_path(path))))


def _old_choice(settings: Settings) -> bool:
    """Do the old BE_LLM_PROVIDER / MODEL / BASE_URL pick a model? Only when they say something new: "local" with no
    model or URL (what .env.example used to set) is just the default."""
    if not OLD_CHOICE & settings.model_fields_set:
        return False
    return settings.llm_provider != "local" or bool(settings.llm_model) or bool(settings.llm_base_url)


def resolve(role: str, settings: Settings, registry: Registry) -> ModelProfile:
    if role not in ROLES:
        raise ValueError(f"unknown role '{role}' (known: {', '.join(ROLES)})")
    chosen = getattr(settings, f"llm_profile_{role}", "") if role != "default" else ""
    chosen = chosen or settings.llm_profile
    if chosen:
        profile = registry.get(chosen)
    elif _old_choice(settings):
        provider = settings.llm_provider
        profile = ModelProfile(
            name="env",
            provider=provider,
            model=settings.llm_model or (DEFAULT_MODEL if provider in ("local", "ollama") else ""),
            base_url=settings.llm_base_url,
        )
    else:
        profile = registry.get(registry.roles.get(role) or registry.default_profile)
    changes = {name: getattr(settings, var) for var, name in OLD_TUNING.items() if var in settings.model_fields_set}
    return replace(profile, **changes) if changes else profile


def is_external(profile: ModelProfile) -> bool:
    """Would a request leave our own machines? Cloud providers, public URLs and Ollama cloud models."""
    if profile.provider == "anthropic":
        return True
    if not profile.provider:
        return False
    if profile.provider in ("ollama", "local") and CLOUD_NAME.search(profile.model):
        return True
    if not profile.base_url:
        return False
    url = profile.base_url if "://" in profile.base_url else f"http://{profile.base_url}"
    host = (urlparse(url).hostname or "").lower()
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host  # a single-label name is on our network; a dotted name is public
    return not (ip.is_private or ip.is_loopback or ip.is_link_local)


def build_llm(profile: ModelProfile, settings: Settings, **options: Any) -> LLMClient:
    """The client for a profile, tagged with its name (traces and eval records). External and not allowed: a
    BlockedLLM, so the assistant answers its fixed "unavailable" text and nothing leaves."""
    llm: LLMClient
    if is_external(profile) and not settings.llm_allow_external:
        llm = BlockedLLM(f"model profile '{profile.name}' is external (BE_LLM_ALLOW_EXTERNAL=false)")
    else:
        key = os.environ.get(profile.api_key_env, "") if profile.api_key_env else ""
        llm = get_llm(
            profile.provider,
            profile.model,
            key or settings.llm_api_key,
            timeout=profile.timeout_s,
            max_retries=profile.max_retries,
            max_tokens=profile.max_tokens,
            base_url=profile.base_url,
            think=profile.thinking,
            temperature=profile.temperature,
            num_ctx=profile.context,
            allow_cloud=settings.llm_allow_external,
            effort=settings.llm_effort,
            fallbacks=settings.llm_fallbacks,
            **options,
        )
    llm.profile = profile.name  # type: ignore[attr-defined]  # a tag for traces, not part of the protocol
    return llm
