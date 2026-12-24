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
    # alerts (engines/alerts, C-040): one-line reasons; params come from the alert
    "alert.reason.sales_drop": {
        "en": "Sales at branch {branch_id} were {value}% against expected from {start} to {end} (alert at "
        "{threshold}%).",
        "ar": "مبيعات الفرع {branch_id} كانت {value}% مقارنة بالمتوقع من {start} إلى {end} (التنبيه عند {threshold}%).",
    },
    "alert.reason.sales_spike": {
        "en": "Sales at branch {branch_id} were +{value}% against expected from {start} to {end} (alert at "
        "+{threshold}%).",
        "ar": "مبيعات الفرع {branch_id} كانت +{value}% مقارنة بالمتوقع من {start} إلى {end} (التنبيه عند "
        "+{threshold}%).",
    },
    "alert.reason.product_decline": {
        "en": "{product_id} at branch {branch_id} sold {value}% against its earlier rate over the last "
        "{window_days} days (alert at {threshold}%).",
        "ar": "مبيعات {product_id} في الفرع {branch_id} كانت {value}% مقارنة بمعدلها السابق خلال آخر "
        "{window_days} يومًا (التنبيه عند {threshold}%).",
    },
    "alert.reason.food_cost_pct_high": {
        "en": "Food cost at branch {branch_id} was {value}% of net sales from {start} to {end}, above the "
        "{threshold}% limit.",
        "ar": "تكلفة الطعام في الفرع {branch_id} بلغت {value}% من صافي المبيعات من {start} إلى {end}، أعلى "
        "من الحد {threshold}%.",
    },
    "alert.reason.waste_pct_high": {
        "en": "Waste at branch {branch_id} was {value}% of net sales from {start} to {end}, above the "
        "{threshold}% limit.",
        "ar": "الهالك في الفرع {branch_id} بلغ {value}% من صافي المبيعات من {start} إلى {end}، أعلى من الحد "
        "{threshold}%.",
    },
    "alert.reason.product_decline_after_ramadan": {
        "en": "{product_id} at branch {branch_id} sold {value}% against its earlier rate over the last "
        "{window_days} days (alert at {threshold}%). The earlier days were Ramadan and the last ones were not, so "
        "part of this can be the end of the Ramadan menu shift.",
        "ar": "مبيعات {product_id} في الفرع {branch_id} كانت {value}% مقارنة بمعدلها السابق خلال آخر "
        "{window_days} يومًا (التنبيه عند {threshold}%). الأيام السابقة كانت في رمضان والأخيرة لم تكن، فقد يرجع "
        "جزء من ذلك إلى انتهاء تغيّر الطلب في رمضان.",
    },
    "alert.reason.product_decline_ramadan": {
        "en": "{product_id} at branch {branch_id} sold {value}% against its earlier rate over the last "
        "{window_days} days (alert at {threshold}%). The last days were Ramadan and the earlier ones were not, so "
        "part of this can be the Ramadan menu shift.",
        "ar": "مبيعات {product_id} في الفرع {branch_id} كانت {value}% مقارنة بمعدلها السابق خلال آخر "
        "{window_days} يومًا (التنبيه عند {threshold}%). الأيام الأخيرة كانت في رمضان والسابقة لم تكن، فقد يرجع "
        "جزء من ذلك إلى تغيّر الطلب في رمضان.",
    },
    "alert.title.sales_drop": {"en": "Sales below expected", "ar": "مبيعات أقل من المتوقع"},
    "alert.title.sales_spike": {"en": "Sales above expected", "ar": "مبيعات أعلى من المتوقع"},
    "alert.title.product_decline": {"en": "Product sales declining", "ar": "تراجع مبيعات منتج"},
    "alert.title.food_cost_pct_high": {"en": "Food cost above threshold", "ar": "تكلفة الطعام أعلى من الحد"},
    "alert.title.waste_pct_high": {"en": "Waste above threshold", "ar": "الهالك أعلى من الحد"},
    "alert.title.forecast_drift": {"en": "Forecast accuracy drifted", "ar": "انحراف دقة التوقع"},
    "alert.severity.high": {"en": "Critical", "ar": "حرج"},
    "alert.severity.medium": {"en": "Warning", "ar": "تحذير"},
    "alert.reason.forecast_drift": {
        "en": "Forecast accuracy at branch {branch_id} has drifted ({metric} {value} against {threshold}) "
        "from {start} to {end}.",
        "ar": "دقة التوقع في الفرع {branch_id} انحرفت ({metric} {value} مقابل {threshold}) من {start} إلى {end}.",
    },
    # forecast screen (engines/forecast_screen, C-041): planning notes, day tags, accuracy card
    "forecast.note.title.week_up": {"en": "Busier week ahead", "ar": "أسبوع قادم أكثر ازدحامًا"},
    "forecast.note.title.week_down": {"en": "Quieter week ahead", "ar": "أسبوع قادم أهدأ"},
    "forecast.note.title.peak_day": {"en": "Busiest day", "ar": "أكثر الأيام ازدحامًا"},
    "forecast.note.title.quiet_day": {"en": "Quietest day", "ar": "أهدأ الأيام"},
    "forecast.note.title.declared_closure": {"en": "Declared closures", "ar": "أيام إغلاق معلنة"},
    "forecast.note.title.suspected_closure": {"en": "Check opening days", "ar": "تحقق من أيام العمل"},
    "forecast.note.title.payday": {"en": "Payday", "ar": "يوم صرف الرواتب"},
    "forecast.note.week_up": {
        "en": "The next 7 days are expected to bring {next_avg} {currency} a trading day, {pct}% more than the last "
        "7 trading days ({last_avg} {currency}). Plan prep, stock and staff for the higher level.",
        "ar": "يُتوقع أن تبلغ المبيعات في الأيام السبعة القادمة {next_avg} {currency} لكل يوم عمل، أي أكثر بنسبة {pct}% "
        "من آخر 7 أيام عمل ({last_avg} {currency}). خطط للتحضير والمخزون والموظفين على هذا المستوى الأعلى.",
    },
    "forecast.note.week_down": {
        "en": "The next 7 days are expected to bring {next_avg} {currency} a trading day, {pct}% less than the last "
        "7 trading days ({last_avg} {currency}). Order and prep less to avoid waste.",
        "ar": "يُتوقع أن تبلغ المبيعات في الأيام السبعة القادمة {next_avg} {currency} لكل يوم عمل، أي أقل بنسبة {pct}% "
        "من آخر 7 أيام عمل ({last_avg} {currency}). قلل الطلبات والتحضير لتجنب الهدر.",
    },
    "forecast.note.peak_day": {
        "en": "{date} is expected to be the busiest day: {net_sales} {currency}, {pct}% above the period's daily "
        "average. Have prep and staff ready for it.",
        "ar": "يُتوقع أن يكون {date} أكثر الأيام ازدحامًا: {net_sales} {currency}، أعلى بنسبة {pct}% من متوسط "
        "الفترة اليومي. جهّز التحضير والموظفين له.",
    },
    "forecast.note.quiet_day": {
        "en": "{date} is expected to be the quietest day: {net_sales} {currency}, {pct}% below the period's daily "
        "average. A good day for lighter prep or staff time off.",
        "ar": "يُتوقع أن يكون {date} أهدأ الأيام: {net_sales} {currency}، أقل بنسبة {pct}% من متوسط الفترة "
        "اليومي. مناسب لتحضير أخف أو لإجازات الموظفين.",
    },
    "forecast.note.declared_closure": {
        "en": "The branch is declared closed on {count} day(s): {days}. No sales are expected then.",
        "ar": "الفرع مغلق بإعلان في {count} يوم/أيام: {days}. لا يُتوقع بيع خلالها.",
    },
    "forecast.note.suspected_closure": {
        "en": "{days}: this weekday has had no sales in most recent weeks, but it is not declared closed. Confirm "
        "the opening days so the forecast for it can be trusted.",
        "ar": "{days}: لم تُسجَّل مبيعات في يوم الأسبوع هذا في معظم الأسابيع الأخيرة، لكنه غير معلن كيوم إغلاق. "
        "أكّد أيام العمل ليكون التوقع لهذا اليوم موثوقًا.",
    },
    "forecast.note.payday": {
        "en": "Payday falls on {days}. Sales often rise around it: check the forecast for those days.",
        "ar": "يوافق صرف الرواتب {days}. غالبًا ما ترتفع المبيعات حوله: راجع التوقع لتلك الأيام.",
    },
    "forecast.tag.peak": {"en": "Peak", "ar": "ذروة"},
    "forecast.tag.quiet": {"en": "Quiet", "ar": "هادئ"},
    "forecast.tag.weekend": {"en": "Weekend", "ar": "عطلة نهاية الأسبوع"},
    "forecast.tag.payday": {"en": "Payday", "ar": "صرف الرواتب"},
    "forecast.tag.declared_closed": {"en": "Closed", "ar": "مغلق"},
    "forecast.tag.suspected_closure": {"en": "Usually closed?", "ar": "مغلق عادةً؟"},
    "forecast.accuracy.available": {
        "en": "Error of the 1-7 day forecasts against actual sales ({scored_days} days scored).",
        "ar": "خطأ توقعات الأيام 1-7 مقارنة بالمبيعات الفعلية ({scored_days} يومًا محسوبًا).",
    },
    "forecast.accuracy.collecting": {
        "en": "Collecting live accuracy: {scored_days} of {min_scored_days} days scored so far.",
        "ar": "جارٍ جمع الدقة الفعلية: تم حساب {scored_days} من {min_scored_days} يومًا حتى الآن.",
    },
    "forecast.accuracy.off": {
        "en": "Live accuracy is not measured yet.",
        "ar": "لم تُقَس الدقة الفعلية بعد.",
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
