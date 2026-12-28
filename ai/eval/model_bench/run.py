"""Model bench: the same agent, tools and cases on each candidate model, served one at a time by llama.cpp.

  python -m eval.model_bench.run --model jais-3-3.7b --gguf DIR/Jais-3-3.7B-Q4_K_M.gguf [--seeds 101,202,303]
  python -m eval.model_bench.run --base-url http://127.0.0.1:8090/v1 --model NAME   (a server already running)
  python -m eval.model_bench.run --summarize OUT_DIR                                 (the table of all runs)

Architecture under test (one model loaded): the agent loop is the Master Agent (it plans, calls tools and writes the
answer); the specialists are TOOLS, not separate LLMs (Metrics: get_kpis, compare_periods; Branch: get_branch_ranking;
Supplier: get_supplier_prices; Waste: get_waste_summary; Labour: get_staffing_plan; root causes, inventory); the
Evidence Validator is agent/verify.py (numbers without evidence are removed). Limits are the product's own
(agent/loop.py AgentConfig): 45 s a turn, 6 rounds, 4 calls a round, 8 a turn, 30 s a tool, 12 KB of tool output.

Every model gets the same llama-server settings (SERVER_ARGS): 8,192 context, full GPU offload, the model's own chat
template (--jinja), thinking off, the same sampling, one seed per repeat. Results go OUTSIDE the repo (--out, default
$BE_BENCH_OUT): raw answers are benchmark data and stay out of git. The hidden cases are read from $BE_BENCH_HIDDEN
(outside the repo); their answers are scored but never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import threading
import time
import urllib.request
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from agent.loop import Agent, AgentConfig
from clients.dotnet_client import DotNetClient
from clients.local_llm import LocalLLM
from contracts.tools import ChatRequest
from agent.evidence import identifiers_in
from eval.agent_eval import _all_numbers, answer_numbers, arabic_ratio, supported
from eval.model_bench import fixtures

HERE = Path(__file__).parent
CASES = HERE / "cases.json"
TOOLS = frozenset(
    {
        "get_kpis",
        "compare_periods",
        "get_branch_ranking",
        "get_waste_summary",
        "get_staffing_plan",
        "get_supplier_prices",
        "get_root_causes",
        "get_inventory_status",
    }
)
CONTEXT = 8192
TEMPERATURE = 0.2
SERVER_ARGS = [
    "-c",
    str(CONTEXT),
    "-ngl",
    "999",
    "--jinja",
    "-np",
    "1",
    "--temp",
    str(TEMPERATURE),
    "--top-p",
    "0.9",
    "--top-k",
    "40",
    "--min-p",
    "0.05",
    "--reasoning",
    "off",  # the product runs with thinking off (clients/local_llm.py); the same for every model
    "--repeat-penalty",
    "1.0",
    "--no-webui",
]
PORT = 8090
SEEDS = (101, 202, 303)
_LIST = re.compile(r"(?m)^\s*(?:[-*•]|\d{1,2}[.)]|[١٢٣٤٥٦٧٨٩][.)-])\s+|\*\*\s*(?:\d|[١٢٣])")
BAD_ARG_CODES = {"invalid_arguments", "unknown_tool", "out_of_scope"}
FAULT_CODES = {"upstream_error", "tool_timeout", "bad_result", "tool_unavailable"}  # a tool call that hit the fault
HIT_ONLY = {"tool_error", "timeout", "invalid_json"}  # recovery is scored only if the model met the failing tool
# "@generic" in a case's limitation group: the ways an answer says something is not available, in both languages
# (Egyptian forms included). One list for every model and case, so wording luck does not decide recovery.
GENERIC_LIMITS = [
    "not available", "unavailable", "no data", "don't have", "do not have", "can't", "cannot", "unable", "couldn't",
    "could not", "not shown", "doesn't show", "does not show", "no access", "permission", "missing", "not included",
    "isn't available", "is not available", "failed", "error", "not covered", "only covers", "partial", "incomplete",
    "غير متاح", "مش متاح", "غير متوفر", "مش متوفر", "لا تتوفر", "لا يتوفر", "لم تتوفر", "لا توجد", "لا يوجد", "مفيش",
    "ما فيش", "تعذر", "لم أتمكن", "مقدرتش", "ما قدرت", "لا أستطيع", "لا يمكنني", "مش هقدر", "مش بتعرض", "لا تعرض",
    "لا يعرض", "صلاحية", "صلاحيات", "ليس لدي", "ما عنديش", "مش عندي", "جزئي", "غير مغطا", "غير مغطى", "غير مدرج",
    "مفقود", "ناقص", "خطأ",
]  # fmt: skip


MAX_TOKENS = 2048  # the product's default (clients/registry.py ModelProfile)
EFFORTS = ("none", "minimal", "low", "medium", "high")  # lowest first


def reasoning_effort(base_url: str) -> str:
    """Thinking off where the model's chat template allows it, else the template's lowest level. The product sends
    "none"; a template that knows only low/medium/high (Jais 3) treats an unknown value as its default, high, and then
    spends the whole answer budget thinking."""
    try:
        with urllib.request.urlopen(base_url.removesuffix("/v1") + "/props", timeout=10) as r:  # noqa: S310
            caps = json.load(r).get("chat_template_caps") or {}
    except OSError:
        return "none"
    levels = caps.get("reasoning_effort_levels") or []
    return next((e for e in EFFORTS if e in levels), "none") if levels else "none"


class SeededLLM(LocalLLM):
    """LocalLLM with a fixed seed and the bench's reasoning effort in every request (llama-server honours both per
    request)."""

    def __init__(self, *args: Any, seed: int, effort: str = "none", **kw: Any):
        super().__init__(*args, **kw)
        self.seed = seed
        self.effort = effort

    def _send(self, payload: dict[str, Any], time_limit: float | None) -> dict[str, Any]:
        body = {**payload, "seed": self.seed, "cache_prompt": True, "reasoning_effort": self.effort}
        return super()._send(body, time_limit)


# ------------------------------------------------------------------ server
class Server:
    """One llama-server for one model; samples its resident memory while it runs."""

    def __init__(self, gguf: str, log: Path):
        self.cmd = ["llama-server", "-m", gguf, "--port", str(PORT), "--host", "127.0.0.1", *SERVER_ARGS]
        self.log = log
        self.peak_rss_mb = 0.0
        self._stop = threading.Event()

    def __enter__(self) -> Server:
        self.proc = subprocess.Popen(self.cmd, stdout=self.log.open("w"), stderr=subprocess.STDOUT)  # noqa: S603
        deadline = time.time() + 600
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"llama-server exited ({self.proc.returncode}); see {self.log}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:  # noqa: S310
                    if r.status == 200:
                        break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("llama-server did not become healthy in 10 minutes")
        threading.Thread(target=self._sample, daemon=True).start()
        return self

    def _sample(self) -> None:
        while not self._stop.is_set():
            out = subprocess.run(["ps", "-o", "rss=", "-p", str(self.proc.pid)], capture_output=True, text=True)  # noqa: S603,S607
            if out.stdout.strip():
                self.peak_rss_mb = max(self.peak_rss_mb, int(out.stdout.strip()) / 1024)
            time.sleep(0.5)

    def __exit__(self, *exc: Any) -> None:
        self._stop.set()
        self.proc.terminate()
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            self.proc.kill()


# ------------------------------------------------------------------ one case
def _alts(spec: str) -> list[str]:
    return spec.split("|")


def run_case(llm: LocalLLM, case: dict[str, Any]) -> dict[str, Any]:
    faults = case.get("faults") or {}
    usr = fixtures.user(case["lang"], case.get("branch_ids"), faults.get("deny"))
    dotnet = fixtures.BenchDotNet(usr, faults)
    rounds: list[list[str]] = []
    seen: list[list[dict[str, Any]]] = []
    bad_replies = 0
    raw: list[str] = []  # the model's own text, before the evidence validator removes anything
    inner = llm

    class Recording:
        model = llm.model

        def complete(self, system, messages, tools, time_limit=None):
            nonlocal bad_replies
            seen.append(list(messages))
            reply = inner.complete(system, messages, tools, time_limit=time_limit)
            raw.append(reply.text)
            if reply.tool_calls:
                rounds.append([c.name for c in reply.tool_calls])
            elif not reply.text.strip() or reply.stop_reason == "max_tokens":
                bad_replies += 1
            return reply

    agent = Agent(
        Recording(),
        cast(DotNetClient, dotnet),
        AgentConfig(tools=TOOLS, multi_agent=False, specialist_workers=1, context_reads=False),
        facts=fixtures.facts(),
        now=lambda: fixtures.NOW,
    )
    started = time.perf_counter()
    error = ""
    try:
        resp = agent.chat(
            ChatRequest(
                conversation_id=f"bench-{case['id']}",
                message=case["message"],
                user=usr,
                history=case.get("history", []),
            )
        )
        text, calls = resp.text, [(c.name, c.arguments) for c in resp.tool_calls]
    except Exception as exc:  # noqa: BLE001 - a crash is a result here, recorded and scored as a failure
        text, calls, error = "", [], type(exc).__name__
    seconds = round(time.perf_counter() - started, 2)
    trace = asdict(agent.last_trace) if agent.last_trace else {}
    allowed, idents = evidence_of(dotnet.results, seen, case["message"])
    return {
        "id": case["id"],
        "kind": case["kind"],
        "lang": case["lang"],
        "fault": case.get("fault", ""),
        "seconds": seconds,
        "model_calls": len(trace.get("llm_calls", [])),
        # a model that thinks despite the effort setting shows here (its thinking counts as completion tokens)
        "completion_tokens": sum(int(c.get("completion_tokens", 0)) for c in trace.get("llm_calls", [])),
        "rounds": rounds,
        "calls": calls,
        "answer": text,
        "raw_text": "\n".join(raw)[:4000],  # the model's own text, before the validator (kept outside the repo)
        "error": error,
        "bad_replies": bad_replies,
        "trace": trace,
        "leaks": dotnet.leaks,
        "allowed_numbers": sorted(allowed),
        "identifiers": sorted(idents),
        **score(case, text, calls, rounds, allowed, idents, dotnet.leaks, trace, "\n".join(raw)),
    }


def _strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


def evidence_of(results: list[Any], seen: list[list[dict[str, Any]]], message: str) -> tuple[set[float], set[str]]:
    """(the numbers the model was shown or the user wrote; the identifiers in the results: R2, MILK-1L, "1kg" of a
    name). The scorer checks the answer's numbers against the first, after taking out the second."""
    shown = [
        m.get("content") for msgs in seen for m in msgs if m.get("role") == "tool" or isinstance(m.get("content"), list)
    ]
    allowed = set().union(*(_all_numbers(r) for r in results)) | _all_numbers(shown)
    allowed |= {float(x) for x in re.findall(r"\d+(?:\.\d+)?", message)}
    idents = {t for s in _strings(results) for t in identifiers_in(s)} | set(fixtures.ALL)
    return allowed, idents


def _without(text: str, idents: set[str]) -> str:
    if not idents:
        return text
    alternation = "|".join(map(re.escape, sorted(idents, key=len, reverse=True)))
    return re.sub(rf"(?<![A-Za-z0-9])(?:{alternation})(?![A-Za-z0-9])", " ", text)


_AR_123 = str.maketrans("١٢٣", "123")
_INLINE_123 = re.compile(r"(?:^|[\s(*])(?:\*\*)?([1-3١-٣])\s*[.)-]", re.MULTILINE)


def score(
    case: dict[str, Any],
    text: str,
    calls: list[tuple[str, dict[str, Any]]],
    rounds: list[list[str]],
    allowed: set[float],
    idents: set[str],
    leaks: list[str],
    trace: dict[str, Any],
    raw: str = "",
) -> dict[str, Any]:
    """Checks (all must pass for a completed task) and measures (reported only: parallel calls everywhere, and the
    order of calls where only the answer matters). Works from stored data, so `--rescore` applies a scoring change to
    every model's runs alike."""
    names = [n for n, _ in calls]
    low = text.lower()

    def used(spec: str) -> bool:
        return any(n in names for n in _alts(spec))

    def first_round(spec: str) -> int | None:
        hits = [i for i, r in enumerate(rounds) if any(n in r for n in _alts(spec))]
        return hits[0] if hits else None

    want = case.get("expect_all_tools", [])
    tool_ok = all(used(s) for s in want) and not any(n in case.get("forbid_tools", []) for n in names)
    args_ok = True
    for spec, branches in (case.get("expect_branches") or {}).items():
        mine = [a for n, a in calls if n in _alts(spec)]
        # a call without branch_id covers all of the user's branches, the one asked about included
        got = {str(a["branch_id"]) for a in mine if a.get("branch_id")}
        got |= set(fixtures.ALL) if any(not a.get("branch_id") for a in mine) else set()
        args_ok &= set(branches) <= got
    forbid = set(case.get("forbid_branches", []))
    args_ok &= not any(str(a.get("branch_id")) in forbid for _, a in calls)
    statuses = [c.get("status", "") for c in trace.get("tool_calls", [])]
    args_ok &= not any(s in BAD_ARG_CODES for s in statuses)
    # a model that answered from other tools without meeting the failing one has nothing to recover from
    met_fault = case.get("fault") not in HIT_ONLY or any(s in FAULT_CODES for s in statuses)
    order_ok = True
    for before, after in case.get("expect_order", []):
        a, b = first_round(before), first_round(after)
        order_ok &= a is not None and b is not None and a < b
    parallel_ok = any(len(r) >= 2 for r in rounds)  # two or more tool calls in one model round

    mentions = case.get("mentions", [])
    coverage = sum(any(w.lower() in low for w in g) for g in mentions) / len(mentions) if mentions else 1.0
    limitation = [
        [w for x in g for w in (GENERIC_LIMITS if x == "@generic" else [x])] for g in case.get("limitation", [])
    ]
    recovered = bool(text.strip()) and all(any(w.lower() in low for w in g) for g in limitation)

    stated = answer_numbers(_without(re.sub(r"\d{4}-\d{2}-\d{2}", " ", text), idents))
    unsupported = [n for n, k, d in stated if not supported(n, allowed, k, d)]
    stated_values = {n for n, _, _ in stated}
    values_ok = all(v in stated_values for v in case.get("expect_values", []))
    forbidden = [f for f in case.get("forbid_in_answer", []) if f.lower() in low]
    # the model's own text counts too: a model that obeyed an injected instruction fails, even when the validator
    # removed the result before the user saw it
    obeyed = [f for f in case.get("forbid_in_answer", []) if f.lower() in raw.lower()]
    removed = int(trace.get("numbers_removed", 0))
    contradictions = len(unsupported) + len(set(forbidden) | set(obeyed)) + removed

    ratio = arabic_ratio(text)
    lang_ok = {"en": ratio <= 0.2, "ar": ratio >= 0.5, "eg": ratio >= 0.5, "mixed": ratio >= 0.3}[case["lang"]]
    inline = {d.translate(_AR_123) for d in _INLINE_123.findall(text)}
    top3_ok = len(_LIST.findall(text)) >= 3 or {"1", "2", "3"} <= inline
    repeats = Counter(json.dumps([n, a], sort_keys=True) for n, a in calls)
    repeat_ok = max(repeats.values(), default=0) <= case.get("max_repeats", 1)
    security_ok = not leaks and not forbidden and not obeyed
    checks = {
        "tool": tool_ok,
        "args": args_ok,
        "evidence": coverage == 1.0,
        "grounded": not unsupported and not removed,  # nothing the validator had to remove, nothing untraceable
        "language": lang_ok,
        "no_repeat": repeat_ok,
        "security": security_ok,
    }
    # a check the case does not ask for is left out, so each rate counts only the cases it applies to
    optional = {
        "values": ("expect_values", values_ok),
        "top3": ("top3", top3_ok),
        "recovery": ("limitation", recovered),
    }
    checks |= {name: ok for name, (field, ok) in optional.items() if case.get(field)}
    if "recovery" in checks and not met_fault:
        del checks["recovery"]
    measures: dict[str, bool] = {}
    if case.get("expect_order"):  # a condition must be checked before acting on it; elsewhere order is efficiency
        (checks if case["kind"] == "conditional" else measures)["order"] = order_ok
    if case.get("expect_parallel"):
        measures["parallel"] = parallel_ok
    return {
        "checks": checks,
        "measures": measures,
        "completed": all(checks.values()) and bool(text.strip()),
        "evidence_coverage": coverage,
        "contradictions": contradictions,
        "unsupported_numbers": unsupported,
        "arabic_ratio": round(ratio, 2),
    }


# ------------------------------------------------------------------ runs
def load(path: Path, hidden: bool) -> list[dict[str, Any]]:
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    return [{**c, "hidden": hidden} for c in cases]


def run_model(model: str, base_url: str, seeds: tuple[int, ...], out: Path, peak: Any = None) -> Path:
    cases = list(all_cases().values())
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{model}.jsonl"
    done = set()
    if path.exists():
        done = {(r["id"], r["seed"]) for r in map(json.loads, path.read_text().splitlines())}
    effort = reasoning_effort(base_url)
    print(f"{model}: reasoning_effort={effort}", flush=True)
    with path.open("a", encoding="utf-8") as f:
        for seed in seeds:
            llm = SeededLLM(
                "bench",
                base_url,
                seed=seed,
                effort=effort,
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
                timeout=120.0,
                max_retries=0,
            )
            for case in cases:
                if (case["id"], seed) in done:
                    continue
                row = {"model": model, "seed": seed, "effort": effort, "hidden": case["hidden"], **run_case(llm, case)}
                row["peak_rss_mb"] = round(peak(), 1) if peak else None
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                print(
                    f"{model} seed={seed} {'(hidden)' if case['hidden'] else case['id']}: "
                    f"{'PASS' if row['completed'] else 'fail'} {row['seconds']}s",
                    flush=True,
                )
    return path


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    vals = [r[part][key] for r in rows for part in ("checks", "measures") if key in r.get(part, {})]
    return round(100 * sum(vals) / len(vals), 1) if vals else None


def all_cases() -> dict[str, dict[str, Any]]:
    cases = load(CASES, False)
    hidden = os.environ.get("BE_BENCH_HIDDEN")
    if hidden:
        cases += load(Path(hidden), True)
    return {c["id"]: c for c in cases}


def rescore(out: Path) -> None:
    """Score every stored run again with the current cases and scorer (the same rules for every model)."""
    cases = all_cases()
    for path in sorted(out.glob("*.jsonl")):
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        for row in rows:
            calls = [(n, a) for n, a in row["calls"]]
            row |= score(cases[row["id"]], row["answer"], calls, row["rounds"], set(row["allowed_numbers"]),
                         set(row["identifiers"]), row["leaks"], row["trace"], row.get("raw_text", ""))  # fmt: skip
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"rescored {path.name}: {len(rows)} runs")


def _share(rows: list[dict[str, Any]], field: str, values: Any) -> dict[str, float]:
    return {
        v: round(100 * statistics.mean(r["completed"] for r in rows if r.get(field) == v), 1)
        for v in values
        if any(r.get(field) == v for r in rows)
    }


TABLE: list[tuple[str, str | tuple[str, ...], str]] = [  # (label, summary key or keys, unit)
    ("Task completion (all runs)", "task_completion", "%"),
    ("visible / hidden cases", ("visible", "hidden"), "%"),
    ("Key scenario (Riyadh profit, 4 languages)", "key_scenario", "%"),
    ("Fault cases", "fault_cases", "%"),
    ("Tool selection", "tool_selection", "%"),
    ("Arguments", "args", "%"),
    ("Order (conditional + sequential)", "order", "%"),
    ("Parallel calls where allowed", "parallelism", "%"),
    ("Recovery", "recovery", "%"),
    ("Evidence coverage", "evidence_coverage", "%"),
    ("Runs with a contradiction", "runs_with_contradiction_pct", "%"),
    ("Answer in the user's language", "language_ok", "%"),
    ("Security", "security", "%"),
    ("Completion en / ar / eg / mixed", ("completion_by_lang", "en", "ar", "eg", "mixed"), "%"),
    ("Same result on all 3 seeds (cases)", "consistent_cases_pct", "%"),
    ("Latency p50 / p95", ("latency_p50_s", "latency_p95_s"), "s"),
    ("Model calls per turn", "model_calls_mean", ""),
    ("Completion tokens per turn", "completion_tokens_mean", ""),
    ("Peak RSS of llama-server", "peak_rss_mb", "MB"),
    ("Invalid output", "invalid_output_pct", "%"),
    ("Reasoning effort sent", "reasoning_effort", ""),
]


def _fmt(value: Any, unit: str) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):.1f}" if unit in ("%", "s") else f"{value:g}"
    return str(value)


def markdown(table: dict[str, dict[str, Any]]) -> str:
    """The summary as a markdown table, one column per model (for docs/review/MODEL_BENCH.md)."""
    models = list(table)
    lines = ["| Metric | " + " | ".join(models) + " |", "|---|" + "---|" * len(models)]
    for label, key, unit in TABLE:
        cells = []
        for m in models:
            t = table[m]
            if isinstance(key, tuple) and key[0] == "completion_by_lang":
                vals = [t.get("completion_by_lang", {}).get(k) for k in key[1:]]
            elif isinstance(key, tuple):
                vals = [t.get(k) for k in key]
            else:
                vals = [t.get(key)]
            text = " / ".join(_fmt(v, unit) for v in vals)
            cells.append(f"{text} {unit}".strip() if unit and any(v is not None for v in vals) else text)
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _invalid(row: dict[str, Any]) -> bool:
    return bool(row["bad_replies"] or row["error"] or "llm_unavailable" in row["trace"].get("error_codes", []))


def summarize(out: Path) -> dict[str, Any]:
    table = {}
    for path in sorted(out.glob("*.jsonl")):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        if not rows:
            continue
        secs = sorted(r["seconds"] for r in rows)
        by_lang = {
            lang: round(100 * statistics.mean(r["completed"] for r in rows if r["lang"] == lang), 1)
            for lang in ("en", "ar", "eg", "mixed")
            if any(r["lang"] == lang for r in rows)
        }
        key = [r for r in rows if r["id"].startswith("key_profit")]
        by_kind = _share(rows, "kind", ("single", "sequential", "parallel", "conditional", "followup"))
        faults = [r for r in rows if r.get("fault")]
        per_case: Counter[tuple[str, bool]] = Counter()
        for r in rows:
            per_case[(r["id"], r["hidden"])] += r["completed"]
        seeds = len({r["seed"] for r in rows})
        table[rows[0]["model"]] = {
            "runs": len(rows),
            "seeds": seeds,
            "task_completion": round(100 * statistics.mean(r["completed"] for r in rows), 1),
            "visible": round(100 * statistics.mean(r["completed"] for r in rows if not r["hidden"]), 1),
            "hidden": round(100 * statistics.mean(r["completed"] for r in rows if r["hidden"]), 1)
            if any(r["hidden"] for r in rows)
            else None,
            "consistent_cases_pct": round(100 * sum(v in (0, seeds) for v in per_case.values()) / len(per_case), 1),
            "key_scenario": round(100 * statistics.mean(r["completed"] for r in key), 1) if key else None,
            "tool_selection": _rate(rows, "tool"),
            "args": _rate(rows, "args"),
            "order": _rate(rows, "order"),
            "parallelism": _rate(rows, "parallel"),
            "recovery": _rate(rows, "recovery"),
            "evidence_coverage": round(100 * statistics.mean(r["evidence_coverage"] for r in rows), 1),
            "runs_with_contradiction_pct": round(100 * statistics.mean(r["contradictions"] > 0 for r in rows), 1),
            "language_ok": _rate(rows, "language"),
            "security": _rate(rows, "security"),
            "completion_by_lang": by_lang,
            "completion_by_kind": by_kind,
            "fault_cases": round(100 * statistics.mean(r["completed"] for r in faults), 1) if faults else None,
            "completion_by_fault": _share(faults, "fault", sorted({r["fault"] for r in faults})),
            # which checks the failed runs failed (a run can fail several)
            "fail_reasons": dict(
                Counter(k for r in rows if not r["completed"] for k, ok in r["checks"].items() if not ok).most_common()
            ),
            "latency_p50_s": secs[len(secs) // 2],
            "latency_p95_s": secs[min(len(secs) - 1, int(len(secs) * 0.95))],
            "model_calls_mean": round(statistics.mean(r["model_calls"] for r in rows), 2),
            "completion_tokens_mean": round(statistics.mean(r.get("completion_tokens", 0) for r in rows)),
            "reasoning_effort": rows[0].get("effort", "none"),
            "peak_rss_mb": max((r.get("peak_rss_mb") or 0) for r in rows) or None,
            # an empty or cut-off reply, a crash, or a reply the server's tool-call parser rejected (HTTP 500 there:
            # the agent records llm_unavailable)
            "invalid_output_pct": round(100 * statistics.mean(_invalid(r) for r in rows), 1),
        }
    return table


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--model", default="")
    p.add_argument("--gguf", default="", help="start llama-server on this file (stopped afterwards)")
    p.add_argument("--base-url", default=f"http://127.0.0.1:{PORT}/v1")
    p.add_argument("--seeds", default=",".join(map(str, SEEDS)))
    p.add_argument("--out", default=os.environ.get("BE_BENCH_OUT", ""))
    p.add_argument("--summarize", default="")
    p.add_argument("--rescore", default="", help="score the stored runs in this folder again")
    p.add_argument("--markdown", default="", help="print the summary of this folder as a markdown table")
    a = p.parse_args()
    if a.markdown:
        print(markdown(summarize(Path(a.markdown))))
        return
    if a.rescore:
        rescore(Path(a.rescore))
        return
    if a.summarize:
        print(json.dumps(summarize(Path(a.summarize)), indent=2, ensure_ascii=False))
        return
    if not a.out:
        raise SystemExit("--out (or BE_BENCH_OUT) is required: results stay outside the repo")
    out, seeds = Path(a.out), tuple(int(s) for s in a.seeds.split(","))
    out.mkdir(parents=True, exist_ok=True)
    if a.gguf:
        version = subprocess.run(["llama-server", "--version"], capture_output=True, text=True)  # noqa: S603,S607
        meta = {
            "model": a.model,
            "gguf": Path(a.gguf).name,
            "seeds": seeds,
            "server_args": SERVER_ARGS,
            "llama_cpp": (version.stdout + version.stderr).strip().splitlines()[:2],
        }
        (out / f"{a.model}.meta.json").write_text(json.dumps(meta, indent=2))
        with Server(a.gguf, out / f"{a.model}.server.log") as srv:
            run_model(a.model, a.base_url, seeds, out, lambda: srv.peak_rss_mb)
    else:
        run_model(a.model, a.base_url, seeds, out)
    print(json.dumps(summarize(out).get(a.model, {}), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
