"""Assistant Phase 2 evidence: what the user sees when a model answers with tags, retyped numbers, an invented
figure, a wrong unit, an unlabelled interpretation and a gap.

Run from ai/:  python docs/review/evidence/assistant-phase-2/verify_demo.py
No model, no network, synthetic numbers.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from agent.evidence import EvidenceLedger  # noqa: E402
from agent.verify import Outcome, compose, verify  # noqa: E402

RESULT = {
    "currency": "USD",
    "source": "dotnet:/ai/tools/kpis",
    "period": "last_month",
    "branches": [{"branch_id": "3", "net_sales": 182450.0, "orders": 6120, "aov": 29.81, "cost_of_sales_pct": 31.4}],
}
MODEL = {
    "en": "Astoria last month:\n- Net sales: {ev:1} SAR\n- AOV was 29.8.\n- Waste cost was 4,200 SAR.\n"
    "- Sales rose because delivery grew.\n- Margin: 99%",
    "ar": "فرع Astoria:\n- المبيعات: {ev:1} ريال\n- الطلبات {ev:2} طلب.\n- تكلفة الهدر ٤٬٢٠٠ ريال.\n"
    "- المبيعات زادت بسبب التوصيل.",
}


def main() -> None:
    for lang, template in MODEL.items():
        ledger = EvidenceLedger()
        ledger.add("get_kpis", RESULT)
        answer = template.replace("{ev:1}", "{{ev:1}}").replace("{ev:2}", "{{ev:2}}")
        checked = verify(answer, ledger, lang=lang, question="sales?", args=[], branch_ids=["3"])
        reply = compose(checked, ledger, [Outcome(tool="get_insights", ok=True, status="no_data")], lang=lang)
        print(f"===== {lang}: model wrote\n{answer}\n----- the user sees\n{reply}")
        print(f"----- numbers: rendered={checked.rendered} retyped={checked.retyped} untraced={checked.untraced}")
        for ref in (e.ref_string() for e in checked.used):
            print(f"      {ref}")


if __name__ == "__main__":
    main()
