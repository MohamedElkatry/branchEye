"""Arabic and English texts for the insight and recommendation keys (M3 insights).

An insight carries a `title_key` and `params` (every number from an engine); recommendations travel as
params["recommendation_key"]. The frontend renders the text from these keys (DOTNET_INTEGRATION.md §4: insight text
is not stored), so this catalog is the reference copy for the frontend and the assistant. `render` fills a text for
tests and the agent; numbers are never retyped. Placeholders must be params of the insight (tests/test_insights_m3.py).

Params that are codes are shown as labels, never as the code: a menu class (params in LABELLED, values star /
plowhorse / puzzle / dog) is rendered from the key `menu_class.<code>`. `branch_id` and `product_id` are ids: the
screens show the branch and product names in their place (DOTNET_INTEGRATION.md §4).
"""

from __future__ import annotations

from typing import Any

MESSAGES: dict[str, dict[str, str]] = {
    # menu class labels (Kasavana-Smith), shown in place of the codes
    "menu_class.star": {"en": "Star", "ar": "نجم"},
    "menu_class.plowhorse": {"en": "Plowhorse", "ar": "حصان عمل"},
    "menu_class.puzzle": {"en": "Puzzle", "ar": "لغز"},
    "menu_class.dog": {"en": "Dog", "ar": "منتج ضعيف"},
    # unusual days (anomaly engine)
    "insight.unusual_day.drop": {
        "en": "Sales at branch {branch_id} were unusually low from {start} to {end}: {observed} against an expected "
        "{expected} ({pct_vs_expected}%).",
        "ar": "مبيعات الفرع {branch_id} كانت منخفضة على غير المعتاد من {start} إلى {end}: {observed} مقابل "
        "{expected} متوقعة ({pct_vs_expected}%).",
    },
    "insight.unusual_day.spike": {
        "en": "Sales at branch {branch_id} were unusually high from {start} to {end}: {observed} against an expected "
        "{expected} (+{pct_vs_expected}%).",
        "ar": "مبيعات الفرع {branch_id} كانت مرتفعة على غير المعتاد من {start} إلى {end}: {observed} مقابل "
        "{expected} متوقعة (+{pct_vs_expected}%).",
    },
    "recommendation.unusual_day.drop": {
        "en": "Check whether the branch closed early or its POS stopped sending sales; if it traded normally, look "
        "at stock-outs and staffing on those days.",
        "ar": "تحقق مما إذا كان الفرع قد أغلق مبكرًا أو توقف نظام نقاط البيع عن إرسال المبيعات؛ وإذا عمل "
        "الفرع بشكل طبيعي، فراجع نفاد المخزون والعمالة في تلك الأيام.",
    },
    "recommendation.unusual_day.spike": {
        "en": "Find what drove the jump (an event, a promotion, a delivery app feature) and plan stock and staff if "
        "it will repeat.",
        "ar": "حدّد سبب الارتفاع (مناسبة أو عرض أو ظهور في تطبيق توصيل)، وجهّز المخزون والعمالة إذا كان سيتكرر.",
    },
    # products declining (product performance engine)
    "insight.product_declining": {
        "en": "{product_id} at branch {branch_id} sold {units_now} units in the last {window_days} days against "
        "{units_before} expected from the {window_days} days before ({pct_change}%).",
        "ar": "باع الفرع {branch_id} {units_now} وحدة من {product_id} خلال آخر {window_days} يومًا مقابل "
        "{units_before} متوقعة من الأيام الـ {window_days} السابقة ({pct_change}%).",
    },
    "recommendation.product_declining.star": {
        "en": "A star (popular and profitable) is losing sales: check availability, quality and its menu position "
        "first.",
        "ar": "منتج نجم (مطلوب ومربح) تتراجع مبيعاته: راجع توفره وجودته وموقعه في قائمة الطعام أولًا.",
    },
    "recommendation.product_declining.plowhorse": {
        "en": "A popular, low-margin product is losing sales: check whether a price change or a competitor drove it "
        "before cutting its price.",
        "ar": "منتج مطلوب ذو هامش منخفض تتراجع مبيعاته: تحقق مما إذا كان تغيير السعر أو منافس هو السبب قبل خفض سعره.",
    },
    "recommendation.product_declining.puzzle": {
        "en": "A profitable but less popular product is losing sales: promote it (staff suggestion, menu placement) "
        "or review its price.",
        "ar": "منتج مربح لكنه أقل طلبًا تتراجع مبيعاته: روّج له (اقتراح الموظفين أو موقع أوضح في القائمة) أو راجع سعره.",
    },
    "recommendation.product_declining.dog": {
        "en": "A low-margin, unpopular product is losing more sales: consider replacing it or removing it from the "
        "menu.",
        "ar": "منتج منخفض الهامش وضعيف الطلب تتراجع مبيعاته أكثر: فكّر في استبداله أو حذفه من القائمة.",
    },
    "recommendation.product_declining.unknown": {
        "en": "Its cost is unknown, so its menu class cannot be set: complete the product cost or recipe, then "
        "review it.",
        "ar": "تكلفته غير معروفة، لذا لا يمكن تحديد تصنيفه في القائمة: أكمل تكلفة المنتج أو وصفته ثم راجعه.",
    },
    # menu class changes
    "insight.menu_class_change": {
        "en": "{product_id} at branch {branch_id} moved from {from_class} to {to_class} on the menu matrix over the "
        "last {window_days} days.",
        "ar": "انتقل {product_id} في الفرع {branch_id} من تصنيف {from_class} إلى {to_class} في مصفوفة "
        "قائمة الطعام خلال آخر {window_days} يومًا.",
    },
    "recommendation.menu_class.star": {
        "en": "Keep it visible and consistent; protect its recipe and price.",
        "ar": "أبقِه ظاهرًا وثابت الجودة، وحافظ على وصفته وسعره.",
    },
    "recommendation.menu_class.plowhorse": {
        "en": "Popular but thin margin: review its recipe cost or a small price increase.",
        "ar": "مطلوب لكن هامشه ضعيف: راجع تكلفة وصفته أو ارفع سعره قليلًا.",
    },
    "recommendation.menu_class.puzzle": {
        "en": "Profitable but not chosen often: give it a better menu position or a staff suggestion.",
        "ar": "مربح لكنه لا يُطلب كثيرًا: امنحه موقعًا أفضل في القائمة أو اجعل الموظفين يقترحونه.",
    },
    "recommendation.menu_class.dog": {
        "en": "Low margin and low demand: consider replacing or removing it.",
        "ar": "هامش منخفض وطلب ضعيف: فكّر في استبداله أو حذفه.",
    },
    # under budget (switch, off: budgets are not in the data contract yet)
    "insight.branch_under_budget": {
        "en": "Branch {branch_id} made {actual} in net sales in {month} against a budget of {budget} "
        "({pct_vs_budget}%).",
        "ar": "حقق الفرع {branch_id} صافي مبيعات قدره {actual} في {month} مقابل ميزانية قدرها {budget} "
        "({pct_vs_budget}%).",
    },
    "recommendation.branch_under_budget": {
        "en": "Look at the unusual days and declining products of this branch for that month first.",
        "ar": "ابدأ بمراجعة الأيام غير المعتادة والمنتجات المتراجعة في هذا الفرع خلال ذلك الشهر.",
    },
}


LABELLED = {
    "menu_class": "menu_class",
    "from_class": "menu_class",
    "to_class": "menu_class",
}  # param -> label key prefix


def render(key: str, params: dict[str, Any], lang: str = "en") -> str:
    """The text for `key` in `lang`, with the insight's params filled in as given (never recomputed); a coded param
    (LABELLED) is shown as its label in that language."""

    def shown(k: str, v: Any) -> Any:
        label = MESSAGES.get(f"{LABELLED[k]}.{v}") if k in LABELLED else None
        return label[lang] if label else v

    return MESSAGES[key][lang].format(**{k: shown(k, v) for k, v in params.items()})
