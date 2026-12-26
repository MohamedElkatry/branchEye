"""Model commands (docs/LOCAL_MODELS.md "Choosing a model"). Run from ai/:

  python -m tools.models list                    profiles, the roles using them, and the Ollama models installed here
  python -m tools.models show                    the model each role uses now
  python -m tools.models test [PROFILE]          context size, tool calling and Arabic, on the real runtime
  python -m tools.models use PROFILE [--role R]  save a choice for this machine (config/models.local.yaml)

PROFILE is a name from config/models.yaml, or ollama:<model> for any installed Ollama model.
"""

from __future__ import annotations

import argparse
import re
import time
from typing import Any

import httpx
import yaml
from jsonschema import Draft202012Validator

from agent.tools.catalog import BY_NAME
from app.settings import Settings
from clients.llm_client import LLMError
from clients.ollama_llm import OllamaLLM
from clients.registry import (
    ROLES,
    ModelProfile,
    Registry,
    build_llm,
    is_external,
    load_registry,
    local_path,
    models_path,
    resolve,
)

TOOL_QUESTION = "What were net sales last month?"
ARABIC_QUESTION = "كيف حال المبيعات اليوم؟ جاوب بجملة واحدة قصيرة."


def _installed(base_url: str, http: httpx.Client | None) -> set[str] | None:
    try:
        return {str(m.get("name")) for m in OllamaLLM(base_url=base_url, client=http).installed()}
    except LLMError:
        return None  # not reachable


def _has(model: str, names: set[str]) -> bool:
    return model in names or (":" not in model.rsplit("/", 1)[-1] and f"{model}:latest" in names)


def _kind(model: str, http: httpx.Client | None) -> str:
    """What the model says it can do (POST /api/show): the assistant needs chat with tools."""
    try:
        capabilities = OllamaLLM(model=model, client=http).show().get("capabilities") or []
    except LLMError:
        return "unknown"
    if "completion" not in capabilities:
        return "embedding only" if "embedding" in capabilities else "no chat"
    return "tools" if "tools" in capabilities else "no tools"


def _arabic_share(text: str) -> float:
    arabic, latin = len(re.findall(r"[؀-ۿ]", text)), len(re.findall(r"[A-Za-z]", text))
    return arabic / (arabic + latin) if arabic + latin else 0.0


def list_models(settings: Settings, registry: Registry, http: httpx.Client | None) -> int:
    used: dict[str, list[str]] = {}
    for role in ROLES:
        used.setdefault(resolve(role, settings, registry).name, []).append(role)
    ollama_urls = {p.base_url for p in registry.profiles.values() if p.provider == "ollama"} | {""}
    names = {url: _installed(url, http) for url in ollama_urls}
    print(f"{'profile':22} {'provider':18} {'context':>7}  {'installed':13} {'used by':38} model")
    for name, p in sorted(registry.profiles.items()):
        if p.provider == "ollama":
            found = names[p.base_url]
            state = "?" if found is None else "yes" if _has(p.model, found) else "not installed"
        else:
            state = "external" if is_external(p) else "-"
        print(
            f"{name:22} {p.provider:18} {p.context:>7}  {state:13} {', '.join(used.get(name, [])) or '-':38} {p.model}"
        )
    local = names.get("")
    if local is None:
        print("\nOllama is not reachable on http://localhost:11434 (start it: ollama serve).")
        return 0
    print("\nInstalled on this Ollama (use any with `ollama:<name>`, e.g. BE_LLM_PROFILE=ollama:<name>):")
    for model in OllamaLLM(client=http).installed():
        size = float(model.get("size") or 0) / 1e9
        print(f"  ollama:{model.get('name')}  ({size:.1f} GB, {_kind(str(model.get('name')), http)})")
    return 0


def show(settings: Settings, registry: Registry) -> int:
    for role in ROLES:
        p = resolve(role, settings, registry)
        extra = " (external: blocked unless BE_LLM_ALLOW_EXTERNAL=true)" if is_external(p) else ""
        print(f"{role:11} {p.name:22} {p.provider} {p.model}{extra}")
    return 0


def check(settings: Settings, profile: ModelProfile, http: httpx.Client | None) -> int:
    """Run the checks a model must pass to serve the assistant; 0 when all pass."""
    print(f"testing {profile.name}: {profile.provider} {profile.model}")
    if is_external(profile) and not settings.llm_allow_external:
        print("FAIL external: blocked (BE_LLM_ALLOW_EXTERNAL=false; synthetic data only until the PDPL review)")
        return 1
    if profile.provider == "ollama":
        names = _installed(profile.base_url, http)
        if names is None:
            print("FAIL runtime: Ollama is not reachable (start it: ollama serve)")
            return 1
        if not _has(profile.model, names):
            print(f"FAIL installed: not on this machine (ollama pull {profile.model})")
            return 1
    llm = build_llm(profile, settings, **({"client": http} if http is not None else {}))
    results: list[bool] = []

    def run(name: str, test: Any) -> None:
        started = time.perf_counter()
        try:
            ok, detail = test()
        except LLMError as exc:
            ok, detail = False, str(exc)
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {name} ({time.perf_counter() - started:.1f} s): {detail}")

    check_context = getattr(llm, "check_context", None)
    if check_context is not None:

        def context() -> tuple[bool, str]:
            r = check_context(min_tokens=settings.llm_min_context_tokens)
            return r.ok, r.detail()

        run("context", context)
    if not profile.tool_calling:
        results.append(False)
        print("FAIL tool calling: the profile says this model has none; the assistant needs tools")
    else:

        def tools() -> tuple[bool, str]:
            reply = llm.complete(
                "Answer with the get_kpis tool.", [{"role": "user", "content": TOOL_QUESTION}], [BY_NAME["get_kpis"]]
            )
            call = reply.tool_calls[0] if reply.tool_calls else None
            schema = Draft202012Validator(BY_NAME["get_kpis"].input_schema)  # what the Tool Gateway enforces
            ok = call is not None and call.name == "get_kpis" and not list(schema.iter_errors(call.arguments))
            return ok, f"{call.name}({call.arguments})" if call else f"no tool call: {reply.text[:80]!r}"

        run("tool calling", tools)
    if profile.arabic:

        def arabic() -> tuple[bool, str]:
            reply = llm.complete("أجب بالعربية فقط.", [{"role": "user", "content": ARABIC_QUESTION}], [])
            return _arabic_share(reply.text) >= 0.5, reply.text[:80].replace("\n", " ")

        run("arabic", arabic)
    return 0 if all(results) else 1


def use(settings: Settings, registry: Registry, name: str, role: str, http: httpx.Client | None) -> int:
    try:
        profile = registry.get(name)
    except ValueError as exc:
        print(exc)
        return 1
    if name.startswith("ollama:"):
        names = _installed(profile.base_url, http)
        if names is not None and not _has(profile.model, names):
            print(f"{profile.model} is not installed (ollama pull {profile.model})")
            return 1
    if not profile.tool_calling or (profile.provider == "ollama" and _kind(profile.model, http) != "tools"):
        print(f"warning: {profile.model} can't call tools, so the assistant can't fetch data with it (check: test)")
    path = local_path(models_path(settings))
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    data = data or {}
    if role == "default":
        data["default_profile"] = name
    else:
        data.setdefault("roles", {})[role] = name
    path.write_text(yaml.safe_dump(data, sort_keys=True, allow_unicode=True), encoding="utf-8")
    print(f"{role} -> {name} (saved in {path.name}; BE_LLM_PROFILE and BE_LLM_PROFILE_<ROLE> still win over it)")
    return 0


def main(argv: list[str] | None = None, http: httpx.Client | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.models", description="Choose and test the assistant's model.")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("show")
    test = sub.add_parser("test")
    test.add_argument("profile", nargs="?", default="")
    pick = sub.add_parser("use")
    pick.add_argument("profile")
    pick.add_argument("--role", default="default", choices=ROLES)
    a = ap.parse_args(argv)
    settings = Settings()
    registry = load_registry(models_path(settings))
    if a.command == "list":
        return list_models(settings, registry, http)
    if a.command == "show":
        return show(settings, registry)
    if a.command == "test":
        try:
            profile = registry.get(a.profile) if a.profile else resolve("default", settings, registry)
        except ValueError as exc:
            print(exc)
            return 1
        return check(settings, profile, http)
    return use(settings, registry, a.profile, a.role, http)


if __name__ == "__main__":
    raise SystemExit(main())
