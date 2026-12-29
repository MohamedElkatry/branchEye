"""Root cause of every failed run, from the stored traces (reproducible: same runs in, same table out).

  python -m eval.model_bench.rca RESULTS_DIR [--model jais-3-3.7b] [--reviews REVIEWS.json] [--detail]

Each failed run gets the FIRST pipeline stage that broke (primary) and every stage that contributed:

  runtime     the server or parser rejected the model's output, an empty or cut-off reply, a crash
  intent      the question was misread: wrong period (this month asked, last month fetched), wrong branch set
  planning    a needed step never ran (no substitute), the turn looped (repeated calls), or answered without data
  tool_choice a needed tool was replaced by a different one (root causes for supplier prices, ...)
  seq_par     dependent steps run together (acted on a condition before reading it), or independent steps run one
              per round until a limit
  arguments   the gateway rejected the arguments, or a wrong branch id was asked for
  orchestrator the loop's own limit or deadline cut the turn (reported with the model's cause beside it)
  evidence    the validator had to remove numbers: computed by the model (sums, differences, ratios) or invented
  final       data was right but the answer was not: missing finding, no top-3 list, wrong language, limitation not
              stated, conflict not flagged
  harness     the check was wrong, not the answer (from a human review in --reviews; none is assumed)

A human review file can confirm or correct a run: {"model/id/seed": {"primary": "...", "harness": true, "note": ""}}.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, cast

from eval.agent_eval import answer_numbers, arabic_ratio, supported
from eval.model_bench.run import _alts, _without, all_cases

STAGES = ("deadline", "runtime", "intent", "planning", "tool_choice", "seq_par", "arguments", "orchestrator",
          "evidence", "validator_fp", "final", "harness", "unexplained")  # fmt: skip
# "deadline": the 45 s turn limit cut the turn (a model call ran past it). What the cut turn then misses (tools,
# evidence) follows from the cut, so it is the primary cause: speed x architecture x hardware, not a wrong answer.
MODEL = {"runtime", "intent", "planning", "tool_choice", "seq_par", "arguments", "evidence", "final"}
LIMIT_TEXT = ("tool-call limit", "within the tool", "couldn't produce an answer", "rephrase the question",
              "ضمن الحد المسموح", "ما قدرت أطلع بإجابة", "تعيد صياغة", "أعد صياغة")  # fmt: skip
_UNIT_WORD = re.compile(r"\s*(?:لتر|كيلو|جرام|غرام|litre|liter|kilo|l\b|kg\b|g\b)", re.IGNORECASE)
_THIN_GROUP = re.compile(r"[\u202f\u00a0\u2009]\d{3}")  # "31\u202f080"
_THIN_BEFORE = re.compile(r"\d[\u202f\u00a0\u2009]$")
THIS_MONTH = re.compile(
    r"this month|this_month|هذا الشهر|الشهر ده|الشهر دا|الشهر الحالي|هالشهر|الشهر هذا", re.IGNORECASE
)
LAST_MONTH = re.compile(r"last month|last_month|الشهر الماضي|الشهر اللي فات|الشهر السابق|الشهر اللي راح", re.IGNORECASE)


def _derived(n: float, allowed: list[float]) -> bool:
    """Is n a sum, difference, ratio or % change of evidence numbers (or a sum of three)? The model computed it."""
    vals = [v for v in allowed if v != 0][:160]
    tol = max(0.5, abs(n) * 0.005)
    for a, b in itertools.permutations(vals, 2):
        if abs(a + b - abs(n)) <= tol or abs(abs(a - b) - abs(n)) <= tol:
            return True
        if abs(a / b - abs(n)) <= 0.05 or abs((a / b - 1) * 100 - abs(n)) <= 0.5:
            return True
    big = [v for v in vals if abs(v) >= 1000][:40]
    return any(abs(a + b + c - abs(n)) <= tol for a, b, c in itertools.combinations(big, 3))


def _year_only(numbers: list[float], text: str) -> bool:
    """Every untraced number is a year written as a year ("December 2026"): context, not a figure."""
    return all(n.is_integer() and 1900 <= n <= 2100 and re.search(rf"\b{int(n)}\b", text) for n in numbers)


def replay_removals(row: dict[str, Any], case: dict[str, Any]) -> list[dict[str, Any]]:
    """Rebuild the run's evidence (same fixture, same fault, same calls once each, through the product gateway and
    ledger) and walk the model's own text the way agent.verify.verify does (lines, list markers, tables, sentences):
    each segment the validator removes, and which number alone gets it removed."""
    from agent.evidence import EvidenceLedger
    from agent.tool_gateway import ToolGateway
    from agent.tools.catalog import BY_NAME
    from agent.verify import (
        _BAD, _BASE, _MARKER, _SENTENCE, _SENTINEL, _TABLE_RULE, _TAG, _allowed, _cells, _check, _normalize, _Table,
    )  # fmt: skip
    from agent.words import number_words
    from clients.dotnet_client import DotNetClient
    from contracts.tools import ToolCall
    from eval.model_bench import fixtures

    faults = case.get("faults") or {}
    usr = fixtures.user(case["lang"], case.get("branch_ids"), faults.get("deny"))
    gateway = ToolGateway(cast(DotNetClient, fixtures.BenchDotNet(usr, faults)), usr, now=fixtures.NOW)
    ledger = EvidenceLedger()
    args: list[dict[str, Any]] = []
    done: set[str] = set()
    for i, (name, arguments) in enumerate(row["calls"]):
        key = json.dumps([name, arguments], sort_keys=True)
        if key in done:  # the agent reuses a repeated call's result: added to the ledger once
            continue
        done.add(key)
        out = gateway.execute_detailed(ToolCall(id=f"r{i}", name=name, arguments=arguments), time_limit=5)
        args.append(arguments)
        if out.result.ok:
            spec = BY_NAME.get(name)
            ledger.add(name, out.result.data, source=spec.endpoint if spec else "")
    allowed_ctx = _allowed(ledger, case["message"], args, usr.branch_ids, {"2026-12-27", "2026-12-28"}, set())

    def prepare(text: str) -> str:
        text = re.sub("[\x00-\x08]", "", _SENTINEL.sub("", _normalize(text)))
        return _TAG.sub(
            lambda m: chr(_BASE + ref) if (ref := int(m[1] or m[2])) in ledger.entries and ref < 0x1800 else _BAD, text
        )

    def cut(seg: str, table: Any) -> bool:
        return _check(seg, ledger, allowed_ctx, usr.language, table)[0] is None

    question = {float(m.replace(",", "")) for m in re.findall(r"\d+(?:[.,]\d+)?", _normalize(case["message"]))}
    allowed = [float(x) for x in row["allowed_numbers"]]
    removed = []
    table = None
    for line in prepare(row.get("raw_text", "")).split("\n"):
        if line.count("|") < 2:
            table = None
        elif table is None:
            table = _Table([line[a:b].strip(" *_`") for a, b in _cells(line)])
        elif not _TABLE_RULE.fullmatch(line):
            table.row += 1
        marker = _MARKER.match(line)
        body = line[len(marker.group()) if marker else 0 :]
        if not body.strip():
            continue
        for seg in [body] if table else _SENTENCE.split(body):
            if not cut(seg, table):
                continue
            spans = [(m.start(), m.end(), "digits") for m in re.finditer(r"\d+(?:[.,]\d+)*", seg)]
            spans += [(w.start, w.end, "word") for w in number_words(seg)]
            culprits = []
            for s, e, kind in spans:  # keep this number only: does it alone get the segment removed?
                alone = seg
                for a, b, _ in sorted((x for x in spans if x[:2] != (s, e)), reverse=True):
                    alone = alone[:a] + " " + alone[b:]
                if not cut(alone, table):
                    continue
                token, after = seg[s:e], seg[e : e + 12]
                if kind == "word":
                    cat = "number_word"  # "three Riyadh branches", "two supplier prices": plain counts
                else:
                    n = float(token.replace(",", ""))
                    if _UNIT_WORD.match(after) and any(
                        re.fullmatch(rf"{token}\w+", i, re.IGNORECASE) for i in row["identifiers"]
                    ):
                        cat = "translated_name"  # "1 لتر" for the item "Fresh milk 1L"
                    elif _THIN_GROUP.match(seg[e : e + 4]) or _THIN_BEFORE.search(seg[:s]):
                        cat = "digit_grouping"  # "31\u202f080": thousands written with a thin space
                    elif re.search(r"\d{4}[\u2010-\u2015/]\d{1,2}[\u2010-\u2015/]\d{1,2}", seg[max(0, s - 8) : e + 8]):
                        cat = "date_format"  # "2026\u201112\u201101": a result's date, written with other hyphens
                    elif re.fullmatch(r"[\s*#|_]*", seg[:s]) and (seg[e : e + 1] in ".)" or table is not None):
                        cat = "list_number"  # "**1." or a rank cell: the list's own numbering
                    elif n in question:
                        cat = "user_number"  # the user's own threshold restated ("above 4%")
                    elif any(abs(n - a) < 1e-9 for a in allowed) and (n >= 32 or not n.is_integer()):
                        cat = "validator_gap"  # the value is in a result, yet its use was rejected
                    elif any(abs(n - a) < 1e-9 for a in allowed):
                        cat = "small_unclear"  # a small integer that some result also holds: counted against the model
                    elif _derived(n, allowed):
                        cat = "computed"  # a sum, difference, ratio or % change the model worked out
                    else:
                        cat = "invented"
                culprits.append({"token": token, "category": cat})
            shown = re.sub("[\ue000-\uf8ff]", "{ev}", seg)
            culprits = culprits or [{"token": "", "category": "unknown"}]
            removed.append({"sentence": shown.strip()[:220], "culprits": culprits})
    return removed


VALIDATOR_FP = {"number_word", "translated_name", "user_number", "validator_gap", "digit_grouping", "date_format",
                "list_number"}  # fmt: skip  # the validator, not the model


def _cut(row: dict[str, Any]) -> bool:
    """The turn limit cut this turn: a deadline code, or a model call that timed out, at 40 s or more."""
    codes = set(row["trace"].get("error_codes", []))
    return bool(codes & {"turn_deadline", "llm_unavailable"}) and row["seconds"] >= 40


def _repeats_after_refusal(row: dict[str, Any]) -> int:
    """How many repeated calls repeat one the orchestrator had refused (too_many_tool_calls), not one that ran."""
    statuses = [c.get("status", "") for c in row["trace"].get("tool_calls", [])]
    first: dict[str, str] = {}
    count = 0
    for (name, arguments), status in zip(row["calls"], statuses, strict=False):
        key = json.dumps([name, arguments], sort_keys=True)
        if key in first:
            count += first[key] == "too_many_tool_calls"
        else:
            first[key] = status
    return count


def classify(row: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    failed = sorted(k for k, ok in row["checks"].items() if not ok)
    trace, calls, rounds = row["trace"], [(n, a) for n, a in row["calls"]], row["rounds"]
    names = [n for n, _ in calls]
    statuses = [c.get("status", "") for c in trace.get("tool_calls", [])]
    errors = set(trace.get("error_codes", []))
    low = row["answer"].lower()
    stages: list[str] = []
    notes: list[str] = []

    cut = _cut(row)
    if cut:
        stages.append("deadline")
        notes.append(f"cut at {row['seconds']} s, errors {sorted(errors)}")
    if row["bad_replies"] or row["error"] or ("llm_unavailable" in errors and not cut):
        stages.append("runtime")
        notes.append(f"bad replies {row['bad_replies']}, errors {sorted(errors)}")
    q = case["message"]
    periods = {str(a.get("period")) for _, a in calls if a.get("period")}
    if THIS_MONTH.search(q) and not LAST_MONTH.search(q) and periods and periods <= {"last_month"}:
        stages.append("intent")
        notes.append("asked this month, fetched last month only")
    forbid = set(case.get("forbid_branches", []))
    if any(str(a.get("branch_id")) in forbid for _, a in calls):
        stages.append("intent")
        notes.append(f"asked for an excluded branch {sorted(forbid)}")
    missing = [s for s in case.get("expect_all_tools", []) if not any(n in names for n in _alts(s))]
    forbidden = [n for n in names if n in case.get("forbid_tools", [])]
    expected = {t for s in case.get("expect_all_tools", []) for t in _alts(s)}
    extra = sorted(set(names) - expected)
    if missing and extra:
        stages.append("tool_choice")
        notes.append(f"missing {missing}, used {extra} instead")
    elif missing:
        stages.append("planning")
        notes.append(f"missing {missing}" + ("; no tool called" if not names else ""))
    if forbidden:
        stages.append("planning")
        notes.append(f"called {sorted(set(forbidden))}, which the condition ruled out")
    widest = max((len(r) for r in rounds), default=0)
    if widest > 4:  # AgentConfig.max_calls_per_round: the calls past it are refused, then retried
        stages.append("planning")
        notes.append(f"fan-out: {widest} calls in one round (per-branch calls; the cap is 4 a round, 8 a turn)")
    if "no_repeat" in failed:
        refused_first = _repeats_after_refusal(row)
        stages.append("planning")
        notes.append(f"repeated identical calls ({refused_first} of them retries of a refused call)")
    if "order" in failed:
        stages.append("seq_par")
        notes.append("acted before the condition was read")
    if len(rounds) >= 5 and all(len(r) == 1 for r in rounds):
        stages.append("seq_par")
        notes.append(f"{len(rounds)} rounds of one call each")
    if any(s in ("invalid_arguments", "out_of_scope") for s in statuses) or "args" in failed:
        stages.append("arguments")
        notes.append(f"statuses {[s for s in statuses if s not in ('ok',)]}" if statuses else "args check")
    limit = errors & {"too_many_tool_calls", "turn_deadline"} or any(t in low for t in LIMIT_TEXT)
    if limit:
        stages.append("orchestrator")
        hit = sorted(errors & {"too_many_tool_calls", "turn_deadline"}) or "fallback text"
        notes.append(f"limit or deadline: {hit}")
    removals: list[dict[str, Any]] = []
    survived: list[float] = []
    if "grounded" in failed:
        removals = replay_removals(row, case)
        cats = Counter(c["category"] for r in removals for c in r["culprits"])
        # numbers still in the answer the user saw that no result holds (the scorer's own check)
        text = re.sub(r"\d{4}-\d{2}-\d{2}", " ", row["answer"])
        stated = answer_numbers(_without(text, set(row["identifiers"])))
        survived = [n for n, k, d in stated if not supported(n, set(row["allowed_numbers"]), k, d)]
        model_cats = {c: k for c, k in cats.items() if c not in VALIDATOR_FP}
        if model_cats or (survived and not _year_only(survived, row["answer"])):
            stages.append("evidence")
        if set(cats) & VALIDATOR_FP:
            stages.append("validator_fp")
        if survived and _year_only(survived, row["answer"]):
            stages.append("harness")  # a year in "December 2026" read as an untraceable figure
        if not removals and trace.get("numbers_removed", 0) and not survived:
            stages.append("unexplained")
        notes.append(f"removed {trace.get('numbers_removed', 0)}: {dict(cats)}; left in answer untraced {survived[:4]}")
    final = [k for k in failed if k in ("evidence", "top3", "language", "recovery", "values")]
    if final:
        stages.append("final")
        notes.append(f"answer checks {final}")
    if not stages:
        stages.append("final")
        notes.append(f"other: {failed}")
    ordered = [s for s in STAGES if s in stages]
    # the primary cause is the first stage the model got wrong; only a run the model got right blames the rest
    primary = "deadline" if "deadline" in ordered else next((s for s in ordered if s in MODEL), ordered[0])
    return {"primary": primary, "stages": ordered, "model_caused": bool(MODEL & set(ordered)), "failed_checks": failed,
            "notes": notes, "removals": removals, "untraced_left": survived}  # fmt: skip


# Architecture B: which tools each workflow calls (eval/model_bench/hybrid.py), to tell a wrong intent from a gap
WORKFLOW_TOOLS = {
    "profit_drivers": {"compare_periods", "get_root_causes", "get_waste_summary", "get_staffing_plan",
                       "get_supplier_prices"},
    "kpi": {"get_kpis"},
    "compare_branches": {"get_branch_ranking"},
    "waste": {"get_waste_summary"},
    "labour": {"get_staffing_plan"},
    "supplier_prices": {"get_supplier_prices"},
    "food_cost": {"compare_periods", "get_supplier_prices", "get_waste_summary"},
    "inventory": {"get_inventory_status"},
}  # fmt: skip
B_STAGES = (
    "deadline",
    "runtime",
    "intent",
    "reader",
    "workflow",
    "explanation",
    "validator_fp",
    "harness",
    "unexplained",
)
B_MODEL = {
    "runtime",
    "intent",
    "explanation",
}  # the model's two calls; the reader, the workflows and the validator are code


def _covered(expect: list[str]) -> bool:
    """Some single workflow, or a detail after compare_periods, calls every expected tool (alternatives with |)."""
    flows = [*WORKFLOW_TOOLS.values(), *({"compare_periods", *t} for t in WORKFLOW_TOOLS.values())]
    return any(all(any(alt in tools for alt in spec.split("|")) for spec in expect) for tools in flows)


def classify_b(row: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    """A failed B run: the intent call (workflow, scope, period, condition), the workflow code, or the explanation."""
    failed = sorted(k for k, ok in row["checks"].items() if not ok)
    intent = row.get("intent") or {}
    names = {n for n, _ in row["calls"]}
    over = {k.split(".")[0] for k in row["trace"].get("words_over_model") or {}}  # fields the reader set (reader.py)

    def form(*fields: str) -> str:
        """Who filled these fields of the form: the reader if it changed one of them, else the model."""
        return "reader" if over & set(fields) else "intent"

    stages: list[str] = []
    notes = [f"intent {json.dumps(intent, ensure_ascii=False)}"]
    cut = _cut(row)
    if cut:
        stages.append("deadline")
    if (
        row["bad_replies"]
        or row["error"]
        or ("llm_unavailable" in set(row["trace"].get("error_codes", [])) and not cut)
    ):
        stages.append("runtime")
    expect = case.get("expect_all_tools", [])
    missing = [spec for spec in expect if not any(alt in names for alt in spec.split("|"))]
    if missing:
        stages.append(form("workflow", "metric", "detail", "condition") if _covered(expect) else "workflow")
        notes.append(f"missing {missing}" + ("" if _covered(expect) else " (no workflow covers this question)"))
    if "args" in failed:
        stages.append(form("period", "branches"))
        notes.append("wrong period or branches")
    if "order" in failed and not missing:
        stages.append(form("condition"))
        notes.append("the condition chose the other branch")
    if "values" in failed and not missing and intent.get("workflow") in ("kpi", "compare_branches", "conditional"):
        stages.append(form("metric", "condition"))
        notes.append(f"the values shown follow the metric of the form ({intent.get('metric')})")
        failed = [f for f in failed if f != "values"]
    if "language" in failed:
        stages.append("explanation")
        notes.append(f"arabic ratio {arabic_ratio(row['answer']):.2f}")
    if {"evidence", "top3", "values", "recovery", "no_false_refs", "security"} & set(failed) and not missing:
        stages.append("workflow")
        notes.append(
            f"failed {sorted({'evidence', 'top3', 'values', 'recovery', 'no_false_refs', 'security'} & set(failed))}"
        )
    if "grounded" in failed:
        stages.append("validator_fp" if row["trace"].get("numbers_removed") else "workflow")
    stages = [x for x in B_STAGES if x in stages] or ["unexplained"]
    primary = "deadline" if "deadline" in stages else next((x for x in stages if x in B_MODEL), stages[0])
    return {"failed_checks": failed, "stages": stages, "primary": primary, "notes": notes, "removals": [],
            "model_caused": any(x in B_MODEL for x in stages)}  # fmt: skip


def run(results: Path, model: str = "", reviews: dict[str, Any] | None = None) -> dict[str, Any]:
    cases = all_cases()
    reviews = reviews or {}
    report: dict[str, Any] = {}
    for path in sorted(results.glob("*.jsonl")):
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        if not rows or (model and rows[0]["model"] != model):
            continue
        name = rows[0]["model"]
        items = []
        for r in rows:
            if r["completed"]:
                continue
            c = classify_b(r, cases[r["id"]]) if r.get("arch") == "B" else classify(r, cases[r["id"]])
            key = f"{name}/{r['id']}/{r['seed']}"
            if key in reviews:
                c["review"] = reviews[key]
                c["primary"] = reviews[key].get("primary", c["primary"])
            items.append({"id": r["id"], "seed": r["seed"], "hidden": r["hidden"], "kind": r["kind"],
                          "lang": r["lang"], **c})  # fmt: skip
        report[name] = {
            "runs": len(rows),
            "failed": len(items),
            "primary": dict(Counter(i["primary"] for i in items).most_common()),
            "contributing": dict(Counter(s for i in items for s in i["stages"]).most_common()),
            # runs whose every failed stage lies outside the model: the validator or the harness, not the candidate
            "not_model_caused": sum(not i["model_caused"] for i in items),
            "removal_categories": dict(
                Counter(c["category"] for i in items for r in i["removals"] for c in r["culprits"]).most_common()
            ),
            "items": items,
        }
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("results")
    p.add_argument("--model", default="")
    p.add_argument("--reviews", default="")
    p.add_argument("--detail", action="store_true")
    p.add_argument("--json", default="", help="write the full report here (outside the repo)")
    a = p.parse_args()
    reviews = json.loads(Path(a.reviews).read_text()) if a.reviews and os.path.exists(a.reviews) else {}
    report = run(Path(a.results), a.model, reviews)
    if a.json:
        Path(a.json).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    for name, r in report.items():
        print(f"{name}: {r['failed']} of {r['runs']} runs failed")
        print(f"  primary cause: {r['primary']}")
        print(f"  contributing:  {r['contributing']}")
        print(f"  not caused by the model: {r['not_model_caused']}")
        print(f"  removed numbers by category: {r['removal_categories']}")
        if a.detail:
            for i in r["items"]:
                tag = "(hidden)" if i["hidden"] else i["id"]
                stages, notes = "+".join(i["stages"]), " | ".join(i["notes"])
                print(f"   {tag:28s} s{i['seed']} {i['primary']:12s} {stages} :: {notes}")
                for rm in i["removals"]:
                    cats = ", ".join(f"{c['token']}={c['category']}" for c in rm["culprits"])
                    print(f"        removed [{cats}] {rm['sentence'][:150]}")


if __name__ == "__main__":
    main()
