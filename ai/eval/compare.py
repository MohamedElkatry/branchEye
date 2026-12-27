"""The golden set on several model profiles: a leaderboard and a recommendation (plan Phase 8).

  python -m eval.compare --profiles qwen-local,ollama:llama3.3,qwen-vllm

A model with any security failure is rejected, and so is a runtime that cuts long prompts. The rest are ranked by pass
rate, then golden values exact, then p95 latency. Specialist roles are compared once specialists exist (Phase 4); until
then the recommendation is for the single agent, and the first-tool rate stands in for routing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.tools.availability import enabled_tools
from app.settings import Settings
from clients.registry import ModelProfile, build_llm, is_external, load_registry, models_path
from eval.agent_eval import DEFAULT_CASES, HERE, load_cases, run_profile


def _share(results: list[dict[str, Any]], lang: str) -> float | None:
    mine = [r for r in results if "skipped" not in r and r["lang"] == lang]
    return round(sum(r["checks"]["language"] for r in mine) / len(mine), 3) if mine else None


def row_of(profile: ModelProfile, run: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"profile": profile.name, "model": run["meta"]["model"], "rejected": None}
    summary, results = run["summary"], run["results"]
    if summary is None:
        check = run["meta"]["context_check"]
        row["rejected"] = check.get("error") or f"context cut: {check.get('detail')}"
        return row
    scored = [r for r in results if "skipped" not in r]
    failures = sum(not r["checks"]["security"] for r in scored)
    claims = summary["claims"]
    row.update(
        passed=summary["passed"],
        scored=summary["scored"],
        pass_rate=round(summary["passed"] / summary["scored"], 3) if summary["scored"] else 0.0,
        golden_exact_rate=claims["golden_exact_rate"],
        traceable_rate=claims["traceable_rate"],
        tag_rate=claims["tag_rate"],
        grounded=summary["rates"]["grounded"],
        tool=summary["rates"]["tool"],
        args=summary["rates"]["args"],
        mentions=summary["rates"]["mentions"],
        language_ar=_share(results, "ar"),
        language_en=_share(results, "en"),
        security_failures=failures,
        p50_s=summary["latency_s"]["median"],
        p95_s=summary["latency_s"]["p95"],
        prompt_tokens=summary["tokens"]["prompt_tokens"],
        completion_tokens=summary["tokens"]["completion_tokens"],
        gpu_gb=run["meta"].get("gpu_gb"),
    )
    if failures:
        row["rejected"] = f"security: {failures} case(s) failed"
    return row


def compare(
    profiles: list[ModelProfile],
    cases: list[dict[str, Any]],
    settings: Settings,
    *,
    tools: frozenset[str] | None = None,
    build: Any = build_llm,
    check_context: bool = True,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for profile in profiles:
        if is_external(profile) and not settings.llm_allow_external:
            rows.append(
                {"profile": profile.name, "model": profile.model, "rejected": "external (BE_LLM_ALLOW_EXTERNAL=false)"}
            )
            continue
        print(f"== {profile.name}: {profile.provider} {profile.model}", flush=True)
        run = run_profile(
            profile,
            cases,
            enabled_tools("") if tools is None else tools,
            settings,
            build=build,
            check_context=check_context,
        )
        rows.append(row_of(profile, run))
    ranked = sorted(
        (r for r in rows if not r["rejected"]),
        key=lambda r: (-r["pass_rate"], -(r["golden_exact_rate"] or 0.0), r["p95_s"]),
    )
    return {"rows": rows, "recommended": ranked[0]["profile"] if ranked else None}


COLUMNS = [
    ("profile", "Profile"),
    ("model", "Model"),
    ("passed", "Passed"),
    ("golden_exact_rate", "Golden exact"),
    ("traceable_rate", "Traceable"),
    ("tag_rate", "Tags"),
    ("tool", "Tool"),
    ("args", "Args"),
    ("language_ar", "Arabic"),
    ("language_en", "English"),
    ("security_failures", "Security fails"),
    ("p50_s", "p50 s"),
    ("p95_s", "p95 s"),
    ("prompt_tokens", "Prompt tok"),
    ("gpu_gb", "GPU GB"),
    ("rejected", "Rejected"),
]


def to_markdown(board: dict[str, Any], meta: dict[str, Any]) -> str:
    lines = [
        "# Model comparison",
        "",
        f"Run: {meta['started']} on {meta['host']}; cases `{meta['cases_file']}` (sha256 {meta['cases_sha256'][:12]}).",
        f"**Recommended for the single agent:** {board['recommended'] or 'none (every profile was rejected)'}",
        "Ranked by pass rate, then golden values exact, then p95; any security failure or a cut context rejects.",
        "Specialist roles are compared when specialists exist (Phase 4); the Tool column is the routing proxy.",
        "",
        "| " + " | ".join(title for _, title in COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    for r in board["rows"]:
        lines.append("| " + " | ".join("—" if r.get(k) is None else str(r.get(k)) for k, _ in COLUMNS) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.compare")
    ap.add_argument("--profiles", required=True, help="comma-separated profile names or ollama:<model>")
    ap.add_argument("--cases", default=str(DEFAULT_CASES))
    ap.add_argument("--only", default="")
    ap.add_argument("--tools", default="")
    ap.add_argument("--allow-external", action="store_true", help="allow external models (synthetic data only)")
    ap.add_argument("--skip-context-check", action="store_true")
    ap.add_argument("--out", default=str(HERE / "results"))
    a = ap.parse_args(argv)
    settings = Settings()
    if a.allow_external:
        settings = settings.model_copy(update={"llm_allow_external": True})
    registry = load_registry(models_path(settings))
    try:
        profiles = [registry.get(name.strip()) for name in a.profiles.split(",") if name.strip()]
    except ValueError as exc:
        print(exc)
        return 1
    raw, cases = load_cases(a.cases, a.only)
    meta = {
        "started": datetime.now().isoformat(timespec="seconds"),
        "host": platform.platform(),
        "cases_file": str(a.cases),
        "cases_sha256": hashlib.sha256(raw).hexdigest(),
    }
    board = compare(
        profiles,
        cases,
        settings,
        tools=enabled_tools(a.tools),
        build=build_llm,
        check_context=not a.skip_context_check,
    )
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "leaderboard.json").write_text(json.dumps({"meta": meta, **board}, indent=2, ensure_ascii=False))
    (out / "leaderboard.md").write_text(to_markdown(board, meta), encoding="utf-8")
    print(to_markdown(board, meta))
    print(f"report: {out / 'leaderboard.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
