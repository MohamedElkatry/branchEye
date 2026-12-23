"""Does the local LLM runtime really keep a long prompt? (plan docs/plans/ASSISTANT_AGENTS.md G8)

Ollama's OpenAI-compatible endpoint ignores a per-request context size, and its default (4,096 tokens on a 24 GB Mac)
silently cuts long prompts from the front: the system rules and tool definitions go first. Run this once after the
runtime starts, before an eval or a demo. Exit code 1 when the runtime cuts the prompt.

  python -m scripts.check_llm_context                 # uses BE_LLM_* settings, BE_LLM_MIN_CONTEXT_TOKENS (8192)
  python -m scripts.check_llm_context --min-tokens 12000
"""

from __future__ import annotations

import argparse
import sys

from app.settings import Settings
from clients.llm_client import LOCAL_PROVIDERS
from clients.local_llm import LocalLLM


def main() -> int:
    s = Settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-tokens", type=int, default=s.llm_min_context_tokens)
    a = ap.parse_args()
    if s.llm_provider not in LOCAL_PROVIDERS:
        print(f"BE_LLM_PROVIDER={s.llm_provider!r} is not a local runtime: nothing to check")
        return 0
    llm = LocalLLM(model=s.llm_model, base_url=s.llm_base_url, api_key=s.llm_api_key, timeout=max(s.llm_timeout_s, 300))
    check = llm.check_context(min_tokens=a.min_tokens)
    verdict = "OK" if check.ok else "CUT"
    print(
        f"{verdict}: the runtime processed {check.prompt_tokens} prompt tokens (needs >= {check.min_tokens}; "
        f"sent {check.sent_chars} characters) on {llm.base_url} model {llm.model}"
    )
    if not check.ok:
        print(
            "Fix: start Ollama with OLLAMA_CONTEXT_LENGTH=16384 (or a Modelfile with num_ctx; vLLM: --max-model-len)."
        )
    return 0 if check.ok else 1


if __name__ == "__main__":
    sys.exit(main())
