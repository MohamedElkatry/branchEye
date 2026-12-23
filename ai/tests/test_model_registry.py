"""Model registry (plan Phase 8, brought forward): profiles in config/models.yaml, one line or one command to switch,
a model per role, any installed Ollama model by name, external models blocked unless allowed."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.settings import Settings
from clients.llm_client import BlockedLLM, NotConfiguredLLM
from clients.ollama_llm import OllamaLLM
from clients.registry import ROLES, build_llm, is_external, load_registry, resolve
from tools.models import main

REPO_FILE = Path(__file__).resolve().parents[1] / "config" / "models.yaml"


@pytest.fixture()
def files(tmp_path, monkeypatch):
    for var in (
        "BE_LLM_PROFILE",
        "BE_LLM_PROVIDER",
        "BE_LLM_MODEL",
        "BE_LLM_BASE_URL",
        "BE_LLM_PROFILE_MASTER",
        "BE_LLM_PROFILE_ANALYTICS",
        "BE_LLM_ALLOW_EXTERNAL",
    ):
        monkeypatch.delenv(var, raising=False)
    base = tmp_path / "models.yaml"
    base.write_text(REPO_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("BE_MODELS_FILE", str(base))
    return base


def settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, **kw)


def test_the_committed_registry_defaults_to_the_local_qwen(files):
    reg = load_registry(files)
    assert reg.default_profile == "qwen-local" and set(reg.roles) <= set(ROLES)
    p = resolve("default", settings(), reg)
    assert p.provider == "ollama" and "Qwen3.8" in p.model and p.context >= 16384 and not is_external(p)
    assert all(resolve(r, settings(), reg).name == "qwen-local" for r in ROLES)


def test_one_environment_variable_switches_the_model_and_roles_can_differ(files, monkeypatch):
    monkeypatch.setenv("BE_LLM_PROFILE", "llama-small")
    monkeypatch.setenv("BE_LLM_PROFILE_ANALYTICS", "ollama:gemma2:2b")
    reg = load_registry(files)
    assert resolve("default", settings(), reg).name == "llama-small"
    assert resolve("master", settings(), reg).name == "llama-small"
    analytics = resolve("analytics", settings(), reg)
    assert analytics.provider == "ollama" and analytics.model == "gemma2:2b" and analytics.context >= 16384


def test_the_old_provider_variables_still_work(files):
    p = resolve("default", settings(llm_provider="ollama", llm_model="gemma2:2b"), load_registry(files))
    assert p.model == "gemma2:2b" and p.name == "env"
    off = build_llm(resolve("default", settings(llm_provider=""), load_registry(files)), settings(llm_provider=""))
    assert isinstance(off, NotConfiguredLLM)


def test_an_unknown_profile_or_key_fails_loudly(files):
    with pytest.raises(ValueError, match="unknown model profile"):
        resolve("default", settings(llm_profile="nope"), load_registry(files))
    files.write_text("default_profile: a\nprofiles:\n  a: {provider: ollama, model: m, contxt: 1}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="contxt"):
        load_registry(files)


@pytest.mark.parametrize(
    "profile, external",
    [
        ({"provider": "anthropic", "model": "claude-sonnet-5-5"}, True),
        ({"provider": "openai_compatible", "model": "x", "base_url": "https://api.example.com/v1"}, True),
        ({"provider": "vllm", "model": "x", "base_url": "http://10.0.0.5:8000/v1"}, False),
        ({"provider": "vllm", "model": "x", "base_url": "http://gpu-box:8000/v1"}, False),
        ({"provider": "vllm", "model": "x", "base_url": "http://8.8.8.8:8000/v1"}, True),
        ({"provider": "ollama", "model": "gpt-oss:120b-cloud"}, True),  # Ollama cloud models leave the machine
        ({"provider": "ollama", "model": "qwen3:8b"}, False),
    ],
)
def test_what_counts_as_external(files, profile, external):
    files.write_text(json.dumps({"default_profile": "p", "profiles": {"p": profile}}), encoding="utf-8")
    assert is_external(resolve("default", settings(), load_registry(files))) is external


def test_external_models_are_blocked_unless_allowed(files):
    reg = load_registry(files)
    claude = resolve("default", settings(llm_profile="claude"), reg)
    assert isinstance(build_llm(claude, settings()), BlockedLLM)
    assert not isinstance(build_llm(claude, settings(llm_allow_external=True, llm_api_key="k")), BlockedLLM)


def test_the_built_client_knows_its_profile(files):
    llm = build_llm(resolve("default", settings(), load_registry(files)), settings())
    assert isinstance(llm, OllamaLLM) and llm.profile == "qwen-local" and llm.num_ctx == 16384


# ---------------------------------------------------------------- the command line
def fake_ollama(
    installed: list[str], arabic: str = "المبيعات جيدة.", prompt_tokens: int = 10_500, period: str = "last_month"
):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n, "size": 2_000_000_000} for n in installed]})
        if path == "/api/show":
            name = json.loads(request.content)["model"]
            return httpx.Response(
                200, json={"capabilities": ["embedding"] if "embed" in name else ["completion", "tools"]}
            )
        if path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        body = json.loads(request.content)
        if body.get("tools"):
            call = {"function": {"name": "get_kpis", "arguments": {"period": period}}}
            message = {"role": "assistant", "content": "", "tool_calls": [call]}
        elif "OK" in body["messages"][0]["content"]:
            message = {"role": "assistant", "content": "OK"}
        else:
            message = {"role": "assistant", "content": arabic}
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "message": message,
                "done_reason": "stop",
                "prompt_eval_count": prompt_tokens,
                "eval_count": 3,
            },
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_list_shows_profiles_and_installed_models(files, capsys):
    assert main(["list"], http=fake_ollama(["gemma2:2b"])) == 0
    out = capsys.readouterr().out
    assert "qwen-local" in out and "ollama:gemma2:2b" in out and "not installed" in out


def test_use_writes_a_local_choice_without_touching_the_shared_file(files, capsys):
    before = files.read_text(encoding="utf-8")
    assert main(["use", "ollama:gemma2:2b"], http=fake_ollama(["gemma2:2b"])) == 0
    assert main(["use", "llama-small", "--role", "analytics"], http=fake_ollama([])) == 0
    assert files.read_text(encoding="utf-8") == before
    reg = load_registry(files)
    assert resolve("default", settings(), reg).model == "gemma2:2b"
    assert resolve("analytics", settings(), reg).name == "llama-small"
    assert main(["use", "ollama:nothing-like-this"], http=fake_ollama(["gemma2:2b"])) == 1


def test_test_checks_context_tools_and_arabic(files, capsys):
    assert main(["test", "ollama:gemma2:2b"], http=fake_ollama(["gemma2:2b"])) == 0
    assert main(["test", "ollama:gemma2:2b"], http=fake_ollama(["gemma2:2b"], prompt_tokens=2050)) == 1
    assert "context" in capsys.readouterr().out
    assert main(["test", "ollama:gemma2:2b"], http=fake_ollama(["gemma2:2b"], arabic="Sales are fine.")) == 1
    assert main(["test", "claude"], http=fake_ollama([])) == 1  # external and not allowed


def test_a_tool_call_the_gateway_would_reject_fails_the_check(files, capsys):
    bad = fake_ollama(["gemma2:2b"], period="last month")  # not one of the period formats
    assert main(["test", "ollama:gemma2:2b"], http=bad) == 1
    assert "FAIL tool calling" in capsys.readouterr().out


def test_list_marks_models_that_cannot_chat(files, capsys):
    assert main(["list"], http=fake_ollama(["gemma2:2b", "bge-embed:latest"])) == 0
    out = capsys.readouterr().out
    line = next(row for row in out.splitlines() if "ollama:bge-embed" in row)
    assert "embedding only" in line


def test_a_model_without_tools_fails_the_check_and_use_warns(files, capsys):
    assert main(["test", "gemma-small"], http=fake_ollama(["gemma2:2b"])) == 1
    assert "needs tools" in capsys.readouterr().out
    assert main(["use", "gemma-small"], http=fake_ollama(["gemma2:2b"])) == 0
    assert "warning" in capsys.readouterr().out


def test_the_context_script_checks_the_profile_in_use(files, monkeypatch, capsys):
    import scripts.check_llm_context as script
    from clients.local_llm import context_result

    seen = []

    class Fake:
        base_url, model = "http://localhost:11434", "m"

        def check_context(self, min_tokens=8192, time_limit=None):
            return context_result(2050 if "gemma" in seen[-1] else 10_000, min_tokens, "x" * 100)

    def build(profile, settings, **kw):
        seen.append(profile.model)
        return Fake()

    monkeypatch.setattr(script, "build_llm", build)
    assert script.main(["--profile", "qwen-local"]) == 0 and "Qwen3.8" in seen[-1]
    assert script.main(["--profile", "ollama:gemma2:2b"]) == 1
    assert "CUT" in capsys.readouterr().out


def test_an_env_file_that_only_repeats_the_default_does_not_override_the_choice(files):
    main(["use", "llama-small"], http=fake_ollama([]))
    reg = load_registry(files)
    repeated = settings(llm_provider="local", llm_model="", llm_base_url="")  # what .env.example used to say
    assert resolve("default", repeated, reg).name == "llama-small"
    assert resolve("default", settings(llm_provider="ollama", llm_model=""), reg).name == "env"
