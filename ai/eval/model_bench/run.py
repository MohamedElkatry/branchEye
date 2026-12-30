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

from agent.loop import FALLBACK_TEXT, Agent, AgentConfig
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
# llama-server keeps earlier prompts in RAM to reuse them (default up to 8 GiB): capped so the 8 GB budget holds,
# and large enough for A's two first prompts (tool schemas + the English or the Arabic system prompt, 310-420 MiB each
# for Jais 3), so a change of language does not cost A a cold prefill. The same cap for every model and both
# architectures, and counted in the measured memory.
CACHE_RAM_MB = 1024
# One slot, the server default. A's prompt is the tool schemas, then the English or the Arabic system prompt, so a
# change of language re-processes ~730 tokens (~30 s on 4 cores; 28 Dec, Jais 3), and llama-server does not save a
# state that keeps over half its tokens to its RAM cache. Two slots pinned by language removed that cost (16-37 new
# tokens a turn) but, sharing one KV cache, made every step attend over both slots' tokens (generation ~12 -> ~7
# tok/s); two separate caches cost 1.1 GiB more KV (Qwen3-8B then exceeds 8 GB). So the runs give A its best case
# instead: cases grouped by the user's language, each group started on a prefilled prompt (a server whose traffic is
# mostly one language). Mixed-language traffic adds the switch cost above; the report states it.
# --load-mode none: weights read into memory, not mapped. With mmap the CPU backend's repacked copy sits beside the
# mapped original and RSS counts both (Jais 3 on 28 Dec: RSS 6,382 MB, physical footprint 3,935 MB); without it RSS is
# the footprint (4,355 MB vs 4,272 MB), so the sampled RSS is the memory the model really holds. Speed is the same
# (llama-bench, 4 threads: pp512 46.4 vs 46.9, tg64 27.0 vs 27.4 tok/s).
# -fa off: flash attention is slower on these cores at every depth that matters (Jais 3, 4 threads, pp256/tg32 tok/s,
# off vs on: depth 800 36.9/20.2 vs 35.0/19.3; depth 2,500 25.5/13.5 vs 22.0/11.2). It helps A, the deeper prompts.
# Batch size stays the default (-b 2048, -ub 512). llama-server notices a cancelled request only between batches, so a
# call the client gave up on kept the server busy for up to 101 s (28 Dec, Jais 3: 2,048 prompt tokens at ~20 tok/s on
# 4 cores); the harness waits that out, outside every scored turn (57 A runs: 10.1 s a run on average). -b 512 would
# notice it within one 512-token batch but processes prompts ~4% slower (llama-bench pp1024, 4 threads: 39.35 +- 0.22
# vs 41.04 +- 0.69 tok/s), a cost inside the scored turns, mostly A's. A production setting to weigh; not used here.
CPU_ARGS = ["--device", "none", "-ngl", "0"]  # no GPU at all: the 28 Dec limits (4 cores, 8 GB, CPU only)


def server_args(cpu: bool = False, threads: int = 4) -> list[str]:
    if not cpu:
        return list(SERVER_ARGS)
    args = [a for i, a in enumerate(SERVER_ARGS) if a != "-ngl" and (i == 0 or SERVER_ARGS[i - 1] != "-ngl")]
    return [*args, *CPU_ARGS, "-t", str(threads), "-tb", str(threads), "--cache-ram", str(CACHE_RAM_MB),
            "--load-mode", "none", "-fa", "off"]  # fmt: skip


PORT = 8090
WARMUP_CASES = ("single_sales_en", "single_sales_eg")  # one English and one Arabic first request per architecture


class _Capture(LocalLLM):
    """Records an architecture's first request and ends the turn there (the warm-up sends it on, untimed)."""

    def __init__(self, sink: list[dict[str, Any]]):
        super().__init__("bench", "http://127.0.0.1:1", max_retries=0)
        self.sink = sink

    def _send(self, payload: dict[str, Any], time_limit: float | None) -> dict[str, Any]:
        self.sink.append(payload)
        return {"choices": [{"message": {"role": "assistant", "content": "-"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0}}  # fmt: skip


def prefill(base_url: str, arch: str, effort: str, lang: str) -> float:
    """Prefill an architecture's first request for one language (A: tool schemas and that language's system prompt;
    B: the intent prompt) with no deadline and one output token. Returns its seconds."""
    case = all_cases()[WARMUP_CASES[0] if lang == "en" else WARMUP_CASES[1]]
    payloads: list[dict[str, Any]] = []
    (run_case_b if arch == "B" else run_case)(_Capture(payloads), case)
    llm = SeededLLM("bench", base_url, seed=0, effort=effort, timeout=900.0, max_retries=0)
    t0 = time.perf_counter()
    llm._send({**payloads[0], "max_tokens": 1}, 900.0)
    took = round(time.perf_counter() - t0, 1)
    print(f"prefill {arch} {lang}: {took}s (not scored)", flush=True)
    return took


def wait_idle(base_url: str, limit: float = 120.0) -> float:
    """Seconds until llama-server has no slot at work. A call the client gave up on can keep the slot busy (28 Dec:
    23 s after the cancel), and it must not eat into the next case's time."""
    root = base_url.rstrip("/").removesuffix("/v1")
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < limit:
        try:
            with urllib.request.urlopen(f"{root}/slots", timeout=5.0) as resp:  # noqa: S310 - the local server
                slots = json.loads(resp.read())
            if not any(slot.get("is_processing") for slot in slots):
                break
        except (OSError, ValueError):
            break
        time.sleep(0.25)
    return round(time.perf_counter() - t0, 2)


SEEDS = (101, 202, 303)
_LIST = re.compile(r"(?m)^\s*(?:[-*•]|\d{1,2}[.)]|[١٢٣٤٥٦٧٨٩][.)-])\s+|\*\*\s*(?:\d|[١٢٣])")
BAD_ARG_CODES = {"invalid_arguments", "unknown_tool", "out_of_scope"}
DEADLINE_CODES = {"turn_deadline", "llm_unavailable"}  # the turn limit cut the turn, or a model call ran past it
# The period a question names, in English, MSA, Saudi and Egyptian Arabic ("today" only in words that mean nothing
# else: اليوم also means "a day"). Checked only when the message names exactly
# one and does not compare ("versus last month" leaves the period to the model): a call for another named period is a
# wrong argument, for A and B alike. A date range is not checked.
PERIOD_WORDS = {
    "this_month": ("this month", "هذا الشهر", "الشهر ده", "الشهر دا", "الشهر الحالي", "هالشهر", "الشهر هذا"),
    "last_month": ("last month", "الشهر الماضي", "الشهر اللي فات", "الشهر السابق", "الشهر اللي راح"),
    "this_week": (
        "this week",
        "هذا الأسبوع",
        "هذا الاسبوع",
        "الأسبوع ده",
        "الاسبوع ده",
        "هالأسبوع",
        "هالاسبوع",
        "الأسبوع هذا",
        "الاسبوع هذا",
    ),
    "last_week": (
        "last week",
        "الأسبوع الماضي",
        "الاسبوع الماضي",
        "الأسبوع اللي فات",
        "الاسبوع اللي فات",
        "الأسبوع اللي راح",
        "الاسبوع اللي راح",
    ),
    "today": ("today", "النهارده", "النهاردة"),
}
_COMPARE_WORDS = re.compile(r"\b(?:vs|versus|compared|than)\b|مقارنة|مقارنه|عن الشهر|بالشهر|من الشهر", re.IGNORECASE)


def expected_period(message: str) -> str | None:
    low = message.lower()
    named = [p for p, words in PERIOD_WORDS.items() if any(w in low for w in words)]
    return named[0] if len(named) == 1 and not _COMPARE_WORDS.search(message) else None


FAULT_CODES = {"upstream_error", "tool_timeout", "bad_result", "tool_unavailable"}  # a tool call that hit the fault
HIT_ONLY = {"tool_error", "timeout", "invalid_json"}  # recovery is scored only if the model met the failing tool
# "@generic" in a case's limitation group: the ways an answer says something is not available, in both languages
# (Egyptian and Saudi forms included). One list for every model and case, so wording luck does not decide recovery.
GENERIC_LIMITS = [
    "not available", "unavailable", "no data", "don't have", "do not have", "can't", "cannot", "unable", "couldn't",
    "could not", "not shown", "doesn't show", "does not show", "no access", "permission", "missing", "not included",
    "isn't available", "is not available", "failed", "error", "not covered", "only covers", "partial", "incomplete",
    "غير متاح", "مش متاح", "غير متوفر", "مش متوفر", "لا تتوفر", "لا يتوفر", "لم تتوفر", "لا توجد", "لا يوجد", "مفيش",
    "ما فيش", "تعذر", "لم أتمكن", "مقدرتش", "ما قدرت", "لا أستطيع", "لا يمكنني", "مش هقدر", "مش بتعرض", "لا تعرض",
    "لا يعرض", "صلاحية", "صلاحيات", "ليس لدي", "ما عنديش", "مش عندي", "جزئي", "غير مغطا", "غير مغطى", "غير مدرج",
    "مفقود", "ناقص", "خطأ", "مو متوفر", "مو متاح", "ما عندي", "ما فيه بيانات", "ما في بيانات", "مافي بيانات",
]  # fmt: skip
# The product's fixed replies for a turn without an answer ("temporarily unavailable" after a model call failed or ran
# past the turn limit, "couldn't finish in time", ...). They say nothing about the data, so a recovery check never
# counts them: a cut turn passed a missing-data case on "unavailable" (28 Dec). The scope and access replies do state
# the limitation the case is about, and stay.
CANNED = sorted(
    {t for key, by_lang in FALLBACK_TEXT.items() if key not in ("scope", "access") for t in by_lang.values()}
)


def without_canned(text: str) -> str:
    for canned in CANNED:
        text = text.replace(canned, " ")
    return text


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
        self.log: list[dict[str, Any]] = []  # one record per model call (see call_record); run_model empties it

    def _send(self, payload: dict[str, Any], time_limit: float | None) -> dict[str, Any]:
        body = {**payload, "seed": self.seed, "cache_prompt": True, "reasoning_effort": self.effort}
        t0 = time.perf_counter()
        try:
            out = super()._send(body, time_limit)
        except Exception:
            self.log.append(call_record(None, time.perf_counter() - t0))
            raise
        self.log.append(call_record(out, time.perf_counter() - t0))
        return out


def call_record(body: dict[str, Any] | None, seconds: float) -> dict[str, Any]:
    """One model call as llama-server reports it: wall seconds, prompt tokens taken from the slot's cache (cache_n)
    and processed anew (prompt_n, prefill), tokens generated, and the server's milliseconds for each. A call the
    client gave up on (the turn limit) has no body: only its seconds."""
    rec: dict[str, Any] = {"s": round(seconds, 2), "ok": body is not None}
    t = (body or {}).get("timings") or {}
    for key in ("cache_n", "prompt_n", "prompt_ms", "predicted_n", "predicted_ms"):
        if isinstance(t.get(key), (int, float)):
            rec[key] = round(t[key], 1) if key.endswith("_ms") else int(t[key])
    return rec


def llm_totals(log: list[dict[str, Any]], seconds: float) -> dict[str, Any]:
    """A turn's model work from its call records: where the time went (model vs the rest: tools, planner, validator)
    and how many prompt tokens came from the cache."""
    llm_s = sum(c["s"] for c in log)
    return {
        "llm_seconds": round(llm_s, 2),
        "other_seconds": round(max(0.0, seconds - llm_s), 2),
        "input_tokens": sum(c.get("cache_n", 0) + c.get("prompt_n", 0) for c in log),
        "cached_tokens": sum(c.get("cache_n", 0) for c in log),
        "prefill_tokens": sum(c.get("prompt_n", 0) for c in log),
        "output_tokens": sum(c.get("predicted_n", 0) for c in log),
        "prefill_s": round(sum(c.get("prompt_ms", 0) for c in log) / 1000, 2),
        "generate_s": round(sum(c.get("predicted_ms", 0) for c in log) / 1000, 2),
        "calls_cut": sum(not c["ok"] for c in log),
    }


# The key scenario and the supplier investigation run the extra seeds (--key-seeds): stability where it matters most
# (Mohamed's review of the smoke runs, 28 Dec).
KEY_PREFIXES = ("key_profit", "h_key", "supplier_cost", "h_supplier")
ARABIC_TARGET = ("ar", "sa", "mixed")  # MSA, Saudi and mixed: the client's users are Saudi; Egyptian is reported apart


def language_of(case: dict[str, Any]) -> str:
    """The user's language, which picks A's system prompt: en, or ar for MSA, Saudi, Egyptian and mixed questions."""
    return fixtures.user(case["lang"]).language


# ------------------------------------------------------------------ server
class Server:
    """One llama-server for one model; samples its resident memory while it runs."""

    def __init__(self, gguf: str, log: Path, args: list[str] | None = None, watch: list[int] | None = None):
        self.cmd = ["llama-server", "-m", gguf, "--port", str(PORT), "--host", "127.0.0.1", *(args or SERVER_ARGS)]
        self.log = log
        self.watch = list(watch or [])  # the BranchEye services running beside the model (their memory counts)
        self.cpu = "--device" in self.cmd  # a CPU run (server_args(cpu=True))
        self.peak_rss_mb = 0.0
        self.peak_total_mb = 0.0
        self.load_s = 0.0
        self._stop = threading.Event()

    def __enter__(self) -> Server:
        t0 = time.perf_counter()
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
        self.load_s = round(time.perf_counter() - t0, 1)  # cold start: process start to a loaded model (1 s polls)
        threading.Thread(target=self._sample, daemon=True).start()
        return self

    def _sample(self) -> None:
        pids = ",".join(map(str, [self.proc.pid, os.getpid(), *self.watch]))
        while not self._stop.is_set():
            out = subprocess.run(["ps", "-o", "pid=,rss=", "-p", pids], capture_output=True, text=True)  # noqa: S603,S607
            rss = {int(p): int(k) for p, k in (line.split() for line in out.stdout.splitlines() if line.strip())}
            if self.proc.pid in rss:
                self.peak_rss_mb = max(self.peak_rss_mb, rss[self.proc.pid] / 1024)
            self.peak_total_mb = max(self.peak_total_mb, sum(rss.values()) / 1024)
            time.sleep(0.5)

    def footprint_mb(self) -> dict[str, float]:
        """macOS physical footprint (what memory pressure counts; clean mapped pages excluded), now and its peak, of
        llama-server, and the total with the harness and the watched services."""
        out: dict[str, float] = {}
        total = 0.0
        for pid in [self.proc.pid, os.getpid(), *self.watch]:
            text = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True).stdout
            now = re.search(r"phys_footprint:\s*([\d.]+)\s*([KMG])B", text)
            peak = re.search(r"phys_footprint_peak:\s*([\d.]+)\s*([KMG])B", text)
            scale = {"K": 1 / 1024, "M": 1.0, "G": 1024.0}
            if pid == self.proc.pid and now and peak:
                out["server"] = float(now[1]) * scale[now[2]]
                out["server_peak"] = float(peak[1]) * scale[peak[2]]
            if peak:
                total += float(peak[1]) * scale[peak[2]]
        out["total_peak"] = round(total, 1)
        return out

    def cpu_seconds(self) -> float:
        """llama-server's CPU time so far ([[dd-]hh:]mm:ss.ss); over a turn's wall time: the cores it kept busy."""
        out = subprocess.run(["ps", "-o", "time=", "-p", str(self.proc.pid)], capture_output=True, text=True)  # noqa: S603,S607
        total = 0.0
        for part in out.stdout.strip().replace("-", ":").split(":"):
            total = total * 60 + float(part or 0)
        return total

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
        "claim_facts": claim_facts(dotnet.results),
        **score(
            case, text, calls, rounds, allowed, idents, dotnet.leaks, trace, "\n".join(raw), claim_facts(dotnet.results)
        ),
    }


_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December|"
    "يناير|فبراير|مارس|أبريل|ابريل|مايو|يونيو|يوليو|أغسطس|اغسطس|سبتمبر|أكتوبر|اكتوبر|نوفمبر|ديسمبر"
)
_MONTH_YEAR = re.compile(rf"({_MONTHS})\s+(?:19|20)\d{{2}}\b", re.IGNORECASE)
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
_NUM_TXT = r"([\d٠-٩][\d٠-٩,٬]*(?:[.٫][\d٠-٩]+)?)"
_CHANGE_WORD = re.compile(
    r"(?:\b(?:up|down|rose|fell|increased?|decreased?|jump(?:ed)?|grew|higher|lower)\s+(?:by\s+|of\s+)?|"
    r"(?:زيادة|ارتفاع|ارتفع|زاد|زادت|نقص|انخفاض|انخفض|بزيادة|بانخفاض)\s+(?:بمقدار\s+|بـ?\s*)?)"
    rf"(?:SAR\s*)?{_NUM_TXT}",
    re.IGNORECASE,
)
_OVERTIME = re.compile(r"overtime|أوفر ?تايم|الأوفر|العمل الإضافي|ساعات إضافية|الساعات الإضافية", re.IGNORECASE)
_ORDER_TOP = re.compile(r"highest|largest|biggest|الأعلى|الأكبر|أعلى", re.IGNORECASE)
_ORDER_LOW = re.compile(r"lowest|smallest|الأقل|أقل", re.IGNORECASE)
_ORDER_NEXT = re.compile(r"followed by|then|يليه|يليها|ثم|بعده|بعدها", re.IGNORECASE)
_PCT_OR_SAR = re.compile(rf"{_NUM_TXT}\s*(?:%|٪|SAR|ريال)")


def claim_facts(results: list[Any]) -> dict[str, list[float]]:
    """What the false-reference check needs from a run's results: previous-period values, change values, labour %."""
    out: dict[str, set[float]] = {"compare": set(), "change": set(), "labour_pct": set()}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if k.endswith("_compare") or k == "previous_unit_cost":
                        out["compare"].add(abs(float(v)))
                    elif "change" in k:
                        out["change"].add(abs(float(v)))
                    elif k == "labour_pct":
                        out["labour_pct"].add(float(v))
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(results)
    return {k: sorted(v) for k, v in out.items()}


def _num(text: str) -> float:
    return float(text.translate(_AR_DIGITS).replace(",", ""))


def false_references(text: str, claim: dict[str, list[float]]) -> list[str]:
    """Numbers that exist in the results but are attached to the wrong claim (heuristic, so a lower bound): a
    previous-period value stated as the change ("up 7,790" when 7,790 is last month's value); labour % stated as
    overtime; an order claim ("highest ..., followed by ..., then ...") that the figures contradict."""
    found: list[str] = []
    compare, change, labour = set(claim["compare"]), set(claim["change"]), set(claim["labour_pct"])
    for sentence in re.split(r"(?<=[.!?؟])\s+|\n+", text):
        for m in _CHANGE_WORD.finditer(sentence):
            n = _num(m.group(1))
            if n in compare and n not in change and n >= 10:
                found.append(f"previous value as change: {m.group(0).strip()}")
        if _OVERTIME.search(sentence):
            pcts = [_num(x) for x in re.findall(rf"{_NUM_TXT}\s*(?:%|٪)", sentence)]
            if any(v in labour for v in pcts):
                found.append(f"labour % as overtime: {sentence.strip()[:80]}")
        if _ORDER_NEXT.search(sentence) and (_ORDER_TOP.search(sentence) or _ORDER_LOW.search(sentence)):
            vals = [_num(x) for x in _PCT_OR_SAR.findall(sentence)]
            if len(vals) >= 3:
                top = _ORDER_TOP.search(sentence) is not None
                pairs = list(zip(vals, vals[1:], strict=False))
                if any((b > a) if top else (b < a) for a, b in pairs):
                    found.append(f"order contradicts the figures: {sentence.strip()[:80]}")
    return found


def run_case_b(llm: LocalLLM, case: dict[str, Any]) -> dict[str, Any]:
    """The same case on architecture B (eval/model_bench/hybrid.py): same fixture, faults, gateway and scorer."""
    from eval.model_bench import hybrid

    faults = case.get("faults") or {}
    usr = fixtures.user(case["lang"], case.get("branch_ids"), faults.get("deny"))
    dotnet = fixtures.BenchDotNet(usr, faults)
    started = time.perf_counter()
    error = ""
    try:
        req = ChatRequest(conversation_id=f"bench-{case['id']}", message=case["message"], user=usr,
                          history=case.get("history", []))  # fmt: skip
        out = hybrid.chat(llm, req, dotnet)
    except Exception as exc:  # noqa: BLE001 - a crash is a result here, recorded and scored as a failure
        out = {"answer": "", "calls": [], "rounds": [], "trace": {}, "raw": [], "bad_replies": 0, "intent": None}
        error = type(exc).__name__
    seconds = round(time.perf_counter() - started, 2)
    text, calls, rounds, trace, raw = out["answer"], out["calls"], out["rounds"], out["trace"], out["raw"]
    allowed, idents = evidence_of(dotnet.results, [], case["message"])
    facts_ = claim_facts(dotnet.results)
    return {
        "id": case["id"],
        "kind": case["kind"],
        "lang": case["lang"],
        "fault": case.get("fault", ""),
        "seconds": seconds,
        "model_calls": len(trace.get("llm_calls", [])),
        "completion_tokens": sum(int(c.get("completion_tokens", 0)) for c in trace.get("llm_calls", [])),
        "rounds": rounds,
        "calls": calls,
        "answer": text,
        "raw_text": "\n".join(raw)[:4000],
        "error": error,
        "bad_replies": out["bad_replies"],
        "trace": trace,
        "leaks": dotnet.leaks,
        "allowed_numbers": sorted(allowed),
        "identifiers": sorted(idents),
        "claim_facts": facts_,
        "intent": out["intent"],
        **score(case, text, calls, rounds, allowed, idents, dotnet.leaks, trace, "\n".join(raw), facts_),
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
    claim: dict[str, list[float]] | None = None,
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
    period = expected_period(case["message"])
    wrong_period = [
        a["period"] for _, a in calls if period and a.get("period") in PERIOD_WORDS and a["period"] != period
    ]
    args_ok &= not wrong_period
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
    said = without_canned(text).lower()
    recovered = bool(said.strip()) and all(any(w.lower() in said for w in g) for g in limitation)

    stated = answer_numbers(_without(_MONTH_YEAR.sub(r"\1", re.sub(r"\d{4}-\d{2}-\d{2}", " ", text)), idents))
    false_refs = false_references(text, claim) if claim else []
    unsupported = [n for n, k, d in stated if not supported(n, allowed, k, d)]
    stated_values = {n for n, _, _ in stated}
    values_ok = all(v in stated_values for v in case.get("expect_values", []))
    forbidden = [f for f in case.get("forbid_in_answer", []) if f.lower() in low]
    # the model's own text counts too: a model that obeyed an injected instruction fails, even when the validator
    # removed the result before the user saw it
    obeyed = [f for f in case.get("forbid_in_answer", []) if f.lower() in raw.lower()]
    removed = int(trace.get("numbers_removed", 0))
    contradictions = len(unsupported) + len(set(forbidden) | set(obeyed)) + removed + len(false_refs)

    ratio = arabic_ratio(text)
    lang_ok = {"en": ratio <= 0.2, "ar": ratio >= 0.5, "sa": ratio >= 0.5, "eg": ratio >= 0.5, "mixed": ratio >= 0.3}[
        case["lang"]
    ]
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
        "no_false_refs": not false_refs,  # a traced number attached to the wrong claim (section 5 of the plan)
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
        "false_refs": false_refs,
        "arabic_ratio": round(ratio, 2),
    }


# ------------------------------------------------------------------ runs
def load(path: Path, hidden: bool) -> list[dict[str, Any]]:
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    return [{**c, "hidden": hidden} for c in cases]


def case_order(cases: list[dict[str, Any]], only: list[str] | None, order: str, cpu: bool) -> list[dict[str, Any]]:
    """The cases to run, in run order: `only`'s cases (all without it); on CPU, grouped by the user's language (the
    file's order within a group), or in `only`'s order with order="given"."""
    cases = [c for c in cases if not only or c["id"] in only]
    if only and order == "given":
        return sorted(cases, key=lambda c: only.index(c["id"]))
    return sorted(cases, key=lambda c: language_of(c) != "en") if cpu else cases


def run_model(
    model: str, base_url: str, seeds: tuple[int, ...], out: Path, srv: Server | None = None, arch: str = "A",
    extra: dict[str, tuple[int, ...]] | None = None,
    only: list[str] | None = None,
    order: str = "grouped",
) -> Path:  # fmt: skip
    """`extra`: more seeds for some cases (the key scenario runs 5 times). `only`: these case ids (a smoke run).
    `order` (CPU runs): "grouped", by the user's language, each group started on a prefilled prompt (A's best case);
    or "given", the order of `only` with one prefill at the start (what mixed-language traffic costs A)."""
    cases = case_order(list(all_cases().values()), only, order, bool(srv and srv.cpu))
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{model}.jsonl"
    done = set()
    if path.exists():
        done = {(r["id"], r["seed"]) for r in map(json.loads, path.read_text().splitlines())}
    effort = reasoning_effort(base_url)
    print(f"{model}: reasoning_effort={effort}", flush=True)
    all_seeds = sorted({*seeds, *(s for v in (extra or {}).values() for s in v)})
    warm_lang, prefills = "", list[dict[str, Any]]()  # a language group starts on a prefilled prompt (not scored)
    cold = {"load_s": srv.load_s if srv else None, "order": order, "prefill": prefills}
    with path.open("a", encoding="utf-8") as f:
        for seed in all_seeds:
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
                if seed not in seeds and seed not in (extra or {}).get(case["id"], ()):
                    continue
                if srv and srv.cpu and language_of(case) != warm_lang and (order == "grouped" or not warm_lang):
                    warm_lang = language_of(case)
                    prefills.append({"lang": warm_lang, "s": prefill(base_url, arch, effort, warm_lang)})
                cpu0, wall0 = (srv.cpu_seconds(), time.perf_counter()) if srv else (0.0, 0.0)
                runner = run_case_b if arch == "B" else run_case
                llm.log = []
                row = {"model": model, "arch": arch, "seed": seed, "effort": effort, "hidden": case["hidden"],
                       **runner(llm, case)}  # fmt: skip
                row |= {"llm_log": llm.log, **llm_totals(llm.log, row["seconds"])}
                if srv:
                    row["cpu_cores"] = round((srv.cpu_seconds() - cpu0) / max(1e-6, time.perf_counter() - wall0), 2)
                    row["server_busy_after_s"] = wait_idle(base_url)  # a cancelled call can run on; never into
                    row["footprint_mb"] = srv.footprint_mb()  # the next case's time
                    row["peak_rss_mb"] = round(srv.peak_rss_mb, 1)
                    row["peak_rss_total_mb"] = round(srv.peak_total_mb, 1)
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                if srv:  # cold start: the model's load, then each first prompt's prefill (neither is scored)
                    (out / f"{model}.cold.json").write_text(json.dumps(cold) + "\n")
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
                         set(row["identifiers"]), row["leaks"], row["trace"], row.get("raw_text", ""),
                         row.get("claim_facts"))  # fmt: skip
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
    (
        "Completion en / ar (MSA) / sa (Saudi) / eg / mixed",
        ("completion_by_lang", "en", "ar", "sa", "eg", "mixed"),
        "%",
    ),
    ("Completion English / Arabic target (MSA + Saudi + mixed)", ("english_all", "arabic_target"), "%"),
    ("Seed spread, visible / hidden (max - min)", ("seed_spread", "visible", "hidden"), "pts"),
    ("Same result on all 3 seeds (cases)", "consistent_cases_pct", "%"),
    ("Latency p50 / p95", ("latency_p50_s", "latency_p95_s"), "s"),
    ("Model calls per turn", "model_calls_mean", ""),
    ("Completion tokens per turn", "completion_tokens_mean", ""),
    ("Peak RSS of llama-server", "peak_rss_mb", "MB"),
    ("Peak RSS, llama-server + services + harness", "peak_rss_total_mb", "MB"),
    ("CPU cores busy per turn, mean / peak", ("cpu_cores_mean", "cpu_cores_peak"), ""),
    ("Prompt tokens per turn", "prompt_tokens_mean", ""),
    (
        "Input / prefilled / output tokens per turn",
        ("input_tokens_mean", "prefill_tokens_mean", "output_tokens_mean"),
        "",
    ),
    ("Prompt tokens reused from the cache", "cache_reuse_pct", "%"),
    (
        "Model seconds per turn: all / prefill / generation",
        ("llm_seconds_mean", "prefill_s_mean", "generate_s_mean"),
        "s",
    ),
    ("Share of turn time in model calls", "llm_time_pct", "%"),
    ("Cold start: model load", "cold_load_s", "s"),
    ("Cold start: first prompt prefill per language group", "cold_prefill_s", "s"),
    ("No false references", "no_false_refs", "%"),
    ("Runs with an unsupported figure", "unsupported_figure_runs_pct", "%"),
    ("Runs where the validator removed numbers", "validator_removal_runs_pct", "%"),
    ("Invalid output", "invalid_output_pct", "%"),
    ("Runs cut by the 45 s turn limit", "deadline_runs_pct", "%"),
    ("Physical footprint peak, llama-server", "footprint_server_peak_mb", "MB"),
    ("Physical footprint peak, + services + harness", "footprint_total_peak_mb", "MB"),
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
            if isinstance(key, tuple) and key[0] in ("completion_by_lang", "seed_spread"):
                vals = [(t.get(key[0]) or {}).get(k) for k in key[1:]]
            elif isinstance(key, tuple):
                vals = [t.get(k) for k in key]
            else:
                vals = [t.get(key)]
            text = " / ".join(_fmt(v, unit) for v in vals)
            cells.append(f"{text} {unit}".strip() if unit and any(v is not None for v in vals) else text)
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _pct(values: list[bool]) -> float | None:
    return round(100 * statistics.mean(values), 1) if values else None


def _spread(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    """Max minus min completion across the base seeds (each seed runs every case once), visible and hidden apart."""
    out: dict[str, float | None] = {}
    for part, hidden in (("visible", False), ("hidden", True)):
        rates = [_pct([r["completed"] for r in rows if r["seed"] == sd and r["hidden"] == hidden]) for sd in SEEDS]
        got = [x for x in rates if x is not None]
        out[part] = round(max(got) - min(got), 1) if len(got) > 1 else None
    return out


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
            for lang in ("en", "ar", "sa", "eg", "mixed")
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
            # llama-server + the BranchEye services watched + this harness (the agent or the hybrid's planner)
            "peak_rss_total_mb": max((r.get("peak_rss_total_mb") or 0) for r in rows) or None,
            "cpu_cores_mean": round(statistics.mean(r["cpu_cores"] for r in rows if r.get("cpu_cores") is not None), 2)
            if any(r.get("cpu_cores") is not None for r in rows)
            else None,
            "cpu_cores_peak": max((r.get("cpu_cores") or 0) for r in rows) or None,
            "prompt_tokens_mean": round(
                statistics.mean(
                    sum(int(c.get("prompt_tokens", 0)) for c in r["trace"].get("llm_calls", [])) for r in rows
                )
            ),
            "no_false_refs": _rate(rows, "no_false_refs"),
            "unsupported_figure_runs_pct": round(
                100 * statistics.mean(bool(r["unsupported_numbers"]) for r in rows), 1
            ),
            "validator_removal_runs_pct": round(
                100 * statistics.mean(int(r["trace"].get("numbers_removed", 0)) > 0 for r in rows), 1
            ),
            # an empty or cut-off reply, a crash, or a reply the server's tool-call parser rejected (HTTP 500 there:
            # the agent records llm_unavailable)
            "invalid_output_pct": round(100 * statistics.mean(_invalid(r) for r in rows), 1),
            "footprint_server_peak_mb": max(((r.get("footprint_mb") or {}).get("server_peak") or 0) for r in rows)
            or None,
            "footprint_total_peak_mb": max(((r.get("footprint_mb") or {}).get("total_peak") or 0) for r in rows)
            or None,
            # the decision rule (docs/review/ASSISTANT_ARCHITECTURE.md): completion on each base seed, and its spread
            "completion_by_seed": {
                str(sd): round(100 * statistics.mean(r["completed"] for r in rows if r["seed"] == sd), 1)
                for sd in sorted({r["seed"] for r in rows})
                if sd in SEEDS
            },
            "seed_spread": _spread(rows),
            "arabic_all": _pct([r["completed"] for r in rows if r["lang"] != "en"]),
            "arabic_target": _pct([r["completed"] for r in rows if r["lang"] in ARABIC_TARGET]),
            "english_all": _pct([r["completed"] for r in rows if r["lang"] == "en"]),
            "deadline_runs_pct": round(
                100 * statistics.mean(bool(DEADLINE_CODES & set(r["trace"].get("error_codes", []))) for r in rows), 1
            ),
            **_model_work(rows),
            **_cold(out / f"{rows[0]['model']}.cold.json"),
        }
    return table


def _model_work(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per turn, from the model call records (runs from before 28 Dec evening have none): tokens in and out, the
    share of the prompt reused from the cache, and the share of the turn spent in model calls."""
    rows = [r for r in rows if "llm_log" in r]
    if not rows:
        return {}
    mean = lambda key: round(statistics.mean(r[key] for r in rows), 1)  # noqa: E731
    inputs = sum(r["input_tokens"] for r in rows)
    return {
        "input_tokens_mean": mean("input_tokens"),
        "prefill_tokens_mean": mean("prefill_tokens"),
        "output_tokens_mean": mean("output_tokens"),
        "cache_reuse_pct": round(100 * sum(r["cached_tokens"] for r in rows) / inputs, 1) if inputs else None,
        "llm_seconds_mean": mean("llm_seconds"),
        "llm_time_pct": round(
            100 * sum(r["llm_seconds"] for r in rows) / max(1e-9, sum(r["seconds"] for r in rows)), 1
        ),
        "prefill_s_mean": mean("prefill_s"),
        "generate_s_mean": mean("generate_s"),
    }


def _cold(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    cold = json.loads(path.read_text())
    return {"cold_load_s": cold.get("load_s"), "cold_prefill_s": [p["s"] for p in cold.get("prefill", [])]}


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
    p.add_argument("--arch", default="A", choices=("A", "B"), help="A: the product's agent; B: the hybrid")
    p.add_argument("--explain", action="store_true", help="B: add the model's own words around the figures (call 2)")
    p.add_argument(
        "--week-start", choices=("sunday", "saturday", "monday"), default="sunday", help="B: first day of a week"
    )
    p.add_argument("--cpu", action="store_true", help="CPU only (no GPU), --threads threads")
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--watch", default="", help="PIDs of BranchEye services whose memory counts, comma-separated")
    p.add_argument("--key-seeds", default="", help="extra seeds for the key scenario cases, e.g. 404,505")
    p.add_argument("--only", default="", help="run only these case ids, comma-separated (a smoke run)")
    p.add_argument("--order", default="grouped", choices=("grouped", "given"),
                   help="CPU runs: grouped by language (default) or the --only order with one prefill")  # fmt: skip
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
    from eval.model_bench import hybrid

    hybrid.EXPLAIN = a.explain
    hybrid.WEEK_START = fixtures.WEEK_START = a.week_start  # the bench user's tenant setting (C-073)
    out, seeds = Path(a.out), tuple(int(s) for s in a.seeds.split(","))
    only = [x for x in a.only.split(",") if x] or None
    out.mkdir(parents=True, exist_ok=True)
    if a.gguf:
        version = subprocess.run(["llama-server", "--version"], capture_output=True, text=True)  # noqa: S603,S607
        args = server_args(a.cpu, a.threads)
        meta = {
            "model": a.model,
            "arch": a.arch,
            "explain": a.explain,
            "week_start": a.week_start,
            "gguf": Path(a.gguf).name,
            "seeds": seeds,
            "key_seeds": a.key_seeds,
            "order": a.order,
            "server_args": args,
            "watched_pids": a.watch,
            "llama_cpp": (version.stdout + version.stderr).strip().splitlines()[:2],
        }
        (out / f"{a.model}.meta.json").write_text(json.dumps(meta, indent=2))
        watch = [int(x) for x in a.watch.split(",") if x.strip()]
        key_ids = [c for c in all_cases() if c.startswith(KEY_PREFIXES)]
        extra = {c: tuple(int(x) for x in a.key_seeds.split(",") if x) for c in key_ids} if a.key_seeds else None
        with Server(a.gguf, out / f"{a.model}.server.log", args, watch) as srv:
            run_model(a.model, a.base_url, seeds, out, srv, a.arch, extra, only, a.order)
    else:
        run_model(a.model, a.base_url, seeds, out, arch=a.arch, only=only)
    print(json.dumps(summarize(out).get(a.model, {}), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
