"""Assistant Phase 0 evidence for G8: Ollama's OpenAI-compatible /v1 ignores options.num_ctx.

Needs a running `ollama serve` (default settings, OLLAMA_CONTEXT_LENGTH unset) and a pulled model with a long native
context. The 23 Dec 2026 run used hf.co/bartowski/Llama-3.2-1B-Instruct-GGUF:latest (128k native).
Run:  python docs/review/evidence/assistant-phase-0/probe_v1_context.py [model]
Then: grep "truncating input prompt" in the Ollama server log.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from typing import Any

BASE = "http://localhost:11434"
MODEL = sys.argv[1] if len(sys.argv) > 1 else "hf.co/bartowski/Llama-3.2-1B-Instruct-GGUF:latest"
LONG = "The branch sold coffee and pastries on a busy morning. " * 900  # about 10.8k tokens on Llama 3


def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=300) as res:  # local Ollama only
        return json.load(res)


def main() -> None:
    messages = [{"role": "system", "content": "Reply with OK."}, {"role": "user", "content": LONG + "\nReply OK."}]
    v1 = post(
        "/v1/chat/completions",
        {"model": MODEL, "messages": messages, "max_tokens": 5, "stream": False, "options": {"num_ctx": 16384}},
    )
    print(f"G8 /v1/chat/completions with options.num_ctx=16384 -> prompt_tokens {v1['usage']['prompt_tokens']}")
    native = post(
        "/api/chat",
        {"model": MODEL, "messages": messages, "stream": False, "options": {"num_ctx": 16384, "num_predict": 5}},
    )
    print(f"G8 /api/chat with options.num_ctx=16384 -> prompt_eval_count {native.get('prompt_eval_count')}")


if __name__ == "__main__":
    main()
