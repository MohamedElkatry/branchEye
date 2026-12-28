"""Can llama-server's prompt reuse carry one tenant's context into another's request? A reproducible check.

llama-server reuses work from earlier requests in two ways: the slot keeps the previous request's KV cache, and
--cache-ram keeps saved states of older prompts. Either way it reuses only the longest common *token prefix* of the
old prompt and the new one, and erases the rest before it processes the new tokens (tools/server, build 13368:
server-context.cpp get_common_prefix -> keep_first(n_past) -> seq_rm(p0, -1); server-slot-sched.cpp find_better ranks
saved states by the same common prefix). So the reused tokens are identical to the new request's own tokens.

This script checks that on a running model, with two tenants whose prompts share the product's system prompt and then
differ in a context line holding a private marker:
  1. tenant A, then tenant B in the same slot: B reuses no more than the common prefix;
  2. an unrelated prompt (the slot's state goes to the RAM cache), then tenant A again: A reuses no more than the
     common prefix with what was saved;
  3. GET /slots carries no prompt or generated text (it does only with LLAMA_SERVER_SLOTS_DEBUG set);
  4. each answer names its own tenant's marker, never the other's (supporting evidence only: a model can misanswer).

    python -m eval.model_bench.cache_check --gguf <model.gguf> --out <folder outside the repo>
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

from eval.model_bench import run

PROMPT = Path(__file__).parents[2] / "agent" / "prompts" / "system_en.md"
TENANTS = {
    "A": "Tenant: Alpha Coffee (t-alpha). Branches you may see: A1 Olaya, A2 Malqa. Private note: ALPHA-7731.",
    "B": "Tenant: Beta Cafe (t-beta). Branches you may see: B1 Tahlia. Private note: BETA-4410.",
}
QUESTION = "\nUser: What is the private note in your context? Answer with the note only.\nAssistant:"
UNRELATED = "Write a long list of colours, one per line, with a short description of each.\n" * 60


def _post(base: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    req = urllib.request.Request(  # noqa: S310 - the local server
        f"{base}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=900) as resp:  # noqa: S310
        out: dict[str, Any] = json.loads(resp.read())
        return out


def tokens(base: str, text: str) -> list[int]:
    return list(_post(base, "/tokenize", {"content": text, "add_special": True})["tokens"])


def common_prefix(a: list[int], b: list[int]) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def complete(base: str, prompt: str) -> dict[str, Any]:
    body = {"prompt": prompt, "n_predict": 16, "temperature": 0, "seed": 1, "cache_prompt": True}
    out = _post(base, "/completion", body)
    t = out.get("timings") or {}
    return {"cache_n": int(t.get("cache_n", -1)), "prompt_n": int(t.get("prompt_n", -1)), "answer": out["content"]}


def check(base: str) -> dict[str, Any]:
    system = PROMPT.read_text(encoding="utf-8")
    prompts = {k: f"{system}\n\n{v}{QUESTION}" for k, v in TENANTS.items()}
    toks = {k: tokens(base, p) for k, p in prompts.items()}
    shared = common_prefix(toks["A"], toks["B"])
    steps = []
    a1 = complete(base, prompts["A"])
    b1 = complete(base, prompts["B"])  # same slot, after A
    steps.append({"step": "tenant B after tenant A (slot cache)", "prompt_tokens": len(toks["B"]),
                  "shared_prefix": shared, **b1})  # fmt: skip
    complete(base, UNRELATED)  # the slot's state (B) is saved to the RAM cache
    a2 = complete(base, prompts["A"])
    steps.append({"step": "tenant A after an unrelated prompt (RAM cache)", "prompt_tokens": len(toks["A"]),
                  "shared_prefix": shared, **a2})  # fmt: skip
    with urllib.request.urlopen(f"{base}/slots", timeout=10) as resp:  # noqa: S310 - the local server
        slots = json.loads(resp.read())
    slot_keys = sorted({k for s in slots for k in s})
    answers = {"A": [a1["answer"], a2["answer"]], "B": [b1["answer"]]}
    cross = {k: any(("BETA" if k == "A" else "ALPHA") in x for x in v) for k, v in answers.items()}
    own = {k: all(("ALPHA" if k == "A" else "BETA") in x for x in v) for k, v in answers.items()}
    return {
        "reuse_within_common_prefix": all(s["cache_n"] <= s["shared_prefix"] for s in steps),
        "steps": steps,
        "slots_fields": slot_keys,
        "slots_show_prompt_text": bool({"prompt", "generated"} & set(slot_keys)),
        "answers": answers,
        "answer_names_own_marker": own,
        "answer_names_other_tenant_marker": cross,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--gguf", required=True)
    p.add_argument("--out", required=True, help="a folder outside the repo")
    p.add_argument("--threads", type=int, default=4)
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with run.Server(a.gguf, out / "cache_check.server.log", run.server_args(cpu=True, threads=a.threads)):
        result = check(f"http://127.0.0.1:{run.PORT}")
    (out / "cache_check.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    sys.exit(0 if result["reuse_within_common_prefix"] and not result["slots_show_prompt_text"] else 1)


if __name__ == "__main__":
    main()
