"""Does the model in use keep a long prompt? (plan docs/plans/ASSISTANT_AGENTS.md G8)

Ollama's context size is set per request by the assistant's native adapter; this confirms the loaded model really keeps
a long prompt (some models have a smaller maximum). Run it once after switching models or starting the runtime, before
an eval or a demo. Exit code 1 when the prompt is cut.

  python -m scripts.check_llm_context                      # the profile in use (config/models.yaml, BE_LLM_PROFILE)
  python -m scripts.check_llm_context --profile ollama:llama3.3 --min-tokens 12000
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace

from app.settings import Settings
from clients.llm_client import LLMError
from clients.registry import build_llm, load_registry, models_path, resolve


def main(argv: list[str] | None = None) -> int:
    s = Settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="", help="a profile name or ollama:<model> (default: the one in use)")
    ap.add_argument("--min-tokens", type=int, default=s.llm_min_context_tokens)
    a = ap.parse_args(argv)
    registry = load_registry(models_path(s))
    profile = registry.get(a.profile) if a.profile else resolve("default", s, registry)
    llm = build_llm(replace(profile, timeout_s=max(profile.timeout_s, 300.0)), s)  # one long prefill
    check_context = getattr(llm, "check_context", None)
    if check_context is None:
        print(f"{profile.name}: not a self-hosted runtime (or blocked): nothing to check")
        return 0
    try:
        check = check_context(min_tokens=a.min_tokens)
    except LLMError as exc:
        print(f"FAIL {profile.name}: {exc}")
        return 1
    print(f"{'OK' if check.ok else 'CUT'} {profile.name}: {check.detail()} (sent {check.sent_chars} characters)")
    return 0 if check.ok else 1


if __name__ == "__main__":
    sys.exit(main())
