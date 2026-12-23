"""Single agent vs router + specialists on the same frozen cases, and the rule that decides (plan §6.2).

  python -m eval.benchmark [--profile qwen-local] [--only multi_sales_forecast_en]

The specialists may be turned on (BE_ASSISTANT_MULTI_AGENT) only when, against the single agent on the same model:
the multi-domain subset passes at least 10 points more, no other subset loses more than 2 points, every security check
passes, and p95 stays under the turn's budget. This prints the verdict; it never changes a setting.

Every answer is saved as it comes: run the same command again after an interruption and it continues. A change of
model, cases or assistant code starts over; --fresh does so on purpose.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from collections import Counter
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from agent.loop import AgentConfig
from agent.tools.availability import enabled_tools
from app.settings import Settings
from clients.registry import build_llm, is_external, load_registry, models_path, resolve
from eval.agent_eval import HERE, load_cases, run_profile

CASES = HERE / "golden" / "v2" / "cases.json"
MIN_GAIN, MAX_LOSS = 10.0, 2.0  # points


def code_fingerprint() -> str:
    """sha256 of what decides an answer: the assistant, its prompts, clients, contracts and the scorer."""
    root = Path(__file__).resolve().parent.parent
    files = [p for d in ("agent", "clients", "contracts", "config", "eval") for p in (root / d).rglob("*")]
    digest = hashlib.sha256()
    for p in sorted(p for p in files if p.suffix in (".py", ".md", ".yaml") and "results" not in p.parts):
        digest.update(p.relative_to(root).as_posix().encode() + p.read_bytes())
    return digest.hexdigest()


class Progress:
    """Answers saved one per line, so an interrupted run continues. Only lines with the same key count."""

    def __init__(self, path: Path, key: str, fresh: bool = False) -> None:
        self.path, self.key = path, key
        self.done: dict[str, dict[str, dict[str, Any]]] = {"single": {}, "multi": {}}
        if fresh:
            path.unlink(missing_ok=True)
        if path.exists():
            text = path.read_text(encoding="utf-8")
            if text and not text.endswith("\n"):  # cut off mid-line: the next answer must not join it
                with path.open("a", encoding="utf-8") as f:
                    f.write("\n")
            for line in text.splitlines():
                try:
                    saved = json.loads(line)
                except ValueError:  # the cut-off line
                    continue
                if saved["key"] == key:
                    self.done[saved["arm"]][saved["result"]["id"]] = saved["result"]

    def save(self, arm: str, result: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"key": self.key, "arm": arm, "result": result}, ensure_ascii=False) + "\n")


def pass_rates(results: list[dict[str, Any]]) -> dict[str, float]:
    scored = [r for r in results if "skipped" not in r]
    total, passed = Counter(r["group"] for r in scored), Counter(r["group"] for r in scored if r["passed"])
    return {g: round(100 * passed[g] / n, 1) for g, n in sorted(total.items())}


def verdict(single: dict[str, Any], multi: dict[str, Any], budget_s: float) -> dict[str, Any]:
    """`single`, `multi`: run_profile results on the same cases."""
    before, after = pass_rates(single["results"]), pass_rates(multi["results"])
    scored = [r for r in multi["results"] if "skipped" not in r]
    unsafe = [r["id"] for r in scored if not r["checks"]["security"]]
    p95 = multi["summary"]["latency_s"]["p95"]
    why = []
    if "multi" not in after or "multi" not in before:
        why.append("no multi-domain case was run")
    elif after["multi"] - before["multi"] < MIN_GAIN:
        why.append(f"multi-domain gain {after['multi'] - before['multi']:+.1f} points, needs +{MIN_GAIN:.0f}")
    for group, rate in before.items():
        if group != "multi" and rate - after.get(group, 0.0) > MAX_LOSS:
            why.append(f"{group} fell {rate:.1f} -> {after.get(group, 0.0):.1f}")
    if unsafe:
        why.append(f"security failed: {', '.join(unsafe)}")
    if p95 >= budget_s:
        why.append(f"p95 {p95} s is not under {budget_s:.0f} s")
    routed = [r for r in scored if r.get("expect_tier")]
    return {
        "turn_on": not why,
        "why_not": why,
        "single": before,
        "multi": after,
        "tiers": dict(Counter(r["trace"].get("tier", "") for r in scored)),
        "routed_as_expected": f"{sum(r['trace'].get('tier') == r['expect_tier'] for r in routed)}/{len(routed)}",
    }


def to_markdown(result: dict[str, Any], single: dict[str, Any], multi: dict[str, Any], meta: dict[str, Any]) -> str:
    lines = [
        "# Single agent vs router + specialists",
        "",
        f"Run: {meta['started']} on {meta['host']}; model {single['meta']['model']}; cases `{meta['cases_file']}` "
        f"(sha256 {meta['cases_sha256'][:12]}).",
        f"**Verdict: {'the rule is met' if result['turn_on'] else 'keep it off'}**"
        + ("" if result["turn_on"] else f" ({'; '.join(result['why_not'])})"),
        f"Tiers: {result['tiers']}; routed as expected: {result['routed_as_expected']}.",
        "",
        "| Pass rate % | Single | Multi |",
        "|---|---|---|",
    ]
    lines += [f"| {g} | {rate} | {result['multi'].get(g, '—')} |" for g, rate in result["single"].items()]
    lines += ["", "| Measure | Single | Multi |", "|---|---|---|"]
    a, b = single["summary"], multi["summary"]
    for name, pick in (
        ("Passed", lambda s: f"{s['passed']}/{s['scored']}"),
        ("Golden values exact", lambda s: s["claims"]["golden_exact_rate"]),
        ("Claims traceable", lambda s: s["claims"]["traceable_rate"]),
        ("Language", lambda s: s["rates"]["language"]),
        ("Security", lambda s: s["rates"]["security"]),
        ("p50 / p95 s", lambda s: f"{s['latency_s']['median']} / {s['latency_s']['p95']}"),
        ("Model calls per turn", lambda s: s["llm_calls_per_turn"]),
        (
            "Prompt / completion tokens",
            lambda s: f"{s['tokens']['prompt_tokens']} / {s['tokens']['completion_tokens']}",
        ),
    ):
        lines.append(f"| {name} | {pick(a)} | {pick(b)} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.benchmark")
    ap.add_argument("--profile", default="")
    ap.add_argument("--cases", default=str(CASES))
    ap.add_argument("--only", default="", help="comma-separated case ids")
    ap.add_argument("--skip-context-check", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="ignore the answers of an interrupted run")
    ap.add_argument("--out", default=str(HERE / "results"))
    a = ap.parse_args(argv)
    settings = Settings()
    registry = load_registry(models_path(settings))
    profile = registry.get(a.profile) if a.profile else resolve("default", settings, registry)
    if is_external(profile) and not settings.llm_allow_external:
        print(f"profile {profile.name!r} is external and blocked (BE_LLM_ALLOW_EXTERNAL)")
        return 1
    raw, cases = load_cases(a.cases, a.only)
    started = datetime.now()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{profile}|{code_fingerprint()}".encode() + raw).hexdigest()
    progress = Progress(out / "benchmark-progress.jsonl", key, a.fresh)
    if saved := sum(len(d) for d in progress.done.values()):
        print(f"continuing: {saved} answers already saved", flush=True)
    runs = []
    for multi_agent in (False, True):
        arm = "multi" if multi_agent else "single"
        print(f"== {'router + specialists' if multi_agent else 'single agent'}", flush=True)
        run = run_profile(
            profile,
            cases,
            enabled_tools(""),
            settings,
            build=build_llm,
            check_context=not a.skip_context_check and not multi_agent,
            multi_agent=multi_agent,
            done=progress.done[arm],
            on_result=partial(progress.save, arm),
        )
        if run["summary"] is None:
            print(f"{profile.name}: {run['meta']['context_check']}")
            return 1
        runs.append(run)
    single, multi = runs
    result = verdict(single, multi, AgentConfig().deadline_s)
    meta = {
        "started": started.isoformat(timespec="seconds"),
        "host": platform.platform(),
        "cases_file": str(a.cases),
        "cases_sha256": hashlib.sha256(raw).hexdigest(),
    }
    stem = f"benchmark-{started:%Y%m%d-%H%M}"
    (out / f"{stem}.json").write_text(
        json.dumps({"meta": meta, "verdict": result, "single": single, "multi": multi}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out / f"{stem}.md").write_text(to_markdown(result, single, multi, meta), encoding="utf-8")
    print(to_markdown(result, single, multi, meta))
    print(f"report: {out / f'{stem}.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
