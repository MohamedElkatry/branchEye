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
    "occasion.name.ramadan": {"en": "Ramadan", "ar": "رمضان"},
    "occasion.name.ramadan_last_10": {"en": "The last ten nights of Ramadan", "ar": "العشر الأواخر من رمضان"},
    "occasion.name.eid_fitr": {"en": "Eid al-Fitr", "ar": "عيد الفطر"},
    "occasion.name.eid_adha": {"en": "Eid al-Adha", "ar": "عيد الأضحى"},
    "occasion.name.arafah": {"en": "Arafah day", "ar": "يوم عرفة"},
    "occasion.name.founding_day": {"en": "Saudi Founding Day", "ar": "يوم التأسيس"},
    "occasion.name.national_day": {"en": "Saudi National Day", "ar": "اليوم الوطني السعودي"},
    "occasion.name.school_holiday": {"en": "School holiday", "ar": "إجازة المدارس"},
    "occasion.status.expected": {
        "en": "expected (calendar estimate; a moon sighting can move it by a day)",
        "ar": "متوقع (تقدير التقويم؛ قد تنقله رؤية الهلال يومًا)",
    },
    "occasion.status.confirmed": {"en": "confirmed (announced)", "ar": "مؤكد (معلن)"},
    "metric.name.bias_pct": {"en": "forecast bias %", "ar": "انحياز التوقع %"},
    "metric.name.days_without_sales": {"en": "days without sales", "ar": "أيام بلا مبيعات"},
    "metric.name.discount_share": {"en": "discount share", "ar": "حصة الخصومات"},
    "metric.name.food_cost_pct": {"en": "food cost %", "ar": "نسبة تكلفة الطعام"},
    "metric.name.net_price_per_unit": {"en": "net price per unit", "ar": "السعر الصافي للوحدة"},
    "metric.name.net_sales": {"en": "net sales", "ar": "صافي المبيعات"},
    "metric.name.net_sales_per_day": {"en": "net sales per day", "ar": "صافي المبيعات اليومي"},
    "metric.name.sales_share": {"en": "share of sales", "ar": "حصة المبيعات"},
    "metric.name.units": {"en": "units sold", "ar": "الوحدات المباعة"},
    "metric.name.units_rest_of_branch": {"en": "units sold by the rest of the branch", "ar": "وحدات باقي الفرع"},
    "metric.name.waste_cost_per_day": {"en": "waste cost per day", "ar": "تكلفة الهالك اليومية"},
    "metric.name.waste_pct": {"en": "waste %", "ar": "نسبة الهالك"},
    "metric.name.orders_per_day": {"en": "orders per day", "ar": "الطلبات اليومية"},
    "metric.name.aov": {"en": "average order value", "ar": "متوسط قيمة الطلب"},
    "metric.name.qty": {"en": "units sold", "ar": "الوحدات المباعة"},
    "metric.name.relative_mase": {"en": "forecast error vs the baseline", "ar": "خطأ التوقع مقابل الأساس"},
    "metric.name.interval_coverage": {"en": "interval coverage", "ar": "تغطية النطاق"},
    "compare.direction.above": {"en": "above", "ar": "أعلى من"},
    "compare.direction.below": {"en": "below", "ar": "أقل من"},
    "forecast.tag.ramadan": {"en": "Ramadan", "ar": "رمضان"},
    "forecast.tag.ramadan_last_10": {"en": "Last 10 nights", "ar": "العشر الأواخر"},
    "forecast.tag.eid_fitr": {"en": "Eid al-Fitr", "ar": "عيد الفطر"},
    "forecast.tag.eid_adha": {"en": "Eid al-Adha", "ar": "عيد الأضحى"},
    "forecast.tag.arafah": {"en": "Arafah", "ar": "عرفة"},
    "forecast.tag.founding_day": {"en": "Founding Day", "ar": "يوم التأسيس"},
    "forecast.tag.national_day": {"en": "National Day", "ar": "اليوم الوطني"},
    "forecast.tag.school_holiday": {"en": "School holiday", "ar": "إجازة المدارس"},
    "forecast.note.title.occasion": {"en": "Calendar occasion", "ar": "مناسبة في التقويم"},
    "forecast.note.occasion": {
        "en": "{occasion}, {occasion_status}: {start} to {end} ({count} days in this forecast). Expected sales "
        "{net_sales} {currency}, a daily average {pct}% {direction} the other days. Plan prep, stock and staff for it.",
        "ar": "{occasion}، {occasion_status}: من {start} إلى {end} ({count} أيام في هذا التوقع). المبيعات المتوقعة "
        "{net_sales} {currency}، بمتوسط يومي {pct}% {direction} بقية الأيام. خطط للتحضير والمخزون والموظفين.",
    },
    "forecast.note.occasion_alone": {
        "en": "{occasion}, {occasion_status}: {start} to {end} ({count} days in this forecast). Expected sales "
        "{net_sales} {currency}. Plan prep, stock and staff for it.",
        "ar": "{occasion}، {occasion_status}: من {start} إلى {end} ({count} أيام في هذا التوقع). المبيعات المتوقعة "
        "{net_sales} {currency}. خطط للتحضير والمخزون والموظفين.",
    },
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
    # root causes (engines/root_cause, C-042): every driver is a hypothesis to verify
    "root_cause.label": {"en": "Hypothesis to verify", "ar": "فرضية تحتاج إلى تحقق"},
    "root_cause.driver.data_gap": {
        "en": "{count} day(s) in this period have no sales recorded ({dates}): a sync gap can explain part of this.",
        "ar": "لا توجد مبيعات مسجلة في {count} يوم/أيام من هذه الفترة ({dates}): قد يفسر انقطاع المزامنة جزءًا من ذلك.",
    },
    "root_cause.driver.orders_change": {
        "en": "Fewer or more orders: {now} a day against {before} before ({pct}%).",
        "ar": "تغيّر عدد الطلبات: {now} يوميًا مقابل {before} سابقًا ({pct}%).",
    },
    "root_cause.driver.order_value_change": {
        "en": "Average order value moved: {now} against {before} before ({pct}%).",
        "ar": "تغيّر متوسط قيمة الطلب: {now} مقابل {before} سابقًا ({pct}%).",
    },
    "root_cause.driver.product_contribution": {
        "en": "{product_id} accounts for a large part of the change ({change} in sales).",
        "ar": "يمثل {product_id} جزءًا كبيرًا من التغيّر ({change} في المبيعات).",
    },
    "root_cause.driver.channel_shift": {
        "en": "The {channel} channel's share of orders moved by {points} points.",
        "ar": "تغيّرت حصة قناة {channel} من الطلبات بمقدار {points} نقطة.",
    },
    "root_cause.driver.price_change": {
        "en": "{product_id}'s price per unit rose to {now} from {before} ({pct}%).",
        "ar": "ارتفع سعر الوحدة من {product_id} إلى {now} من {before} ({pct}%).",
    },
    "root_cause.driver.branch_trend": {
        "en": "The rest of the branch sold {pct}% fewer units too: part of this is branch-wide.",
        "ar": "باقي الفرع باع أيضًا وحدات أقل بنسبة {pct}%: جزء من ذلك على مستوى الفرع كله.",
    },
    "root_cause.driver.substitution": {
        "en": "{other_id}, in the same category, sold {units} more units: customers may have switched "
        "from {product_id}.",
        "ar": "باع {other_id} من نفس الفئة {units} وحدة إضافية: ربما تحوّل العملاء إليه من {product_id}.",
    },
    "root_cause.driver.unit_cost_up": {
        "en": "{product_id}'s unit cost rose to {now} from {before} ({pct}%).",
        "ar": "ارتفعت تكلفة الوحدة من {product_id} إلى {now} من {before} ({pct}%).",
    },
    "root_cause.driver.unit_price_down": {
        "en": "{product_id} sold for less per unit: {now} against {before} ({pct}%).",
        "ar": "بيع {product_id} بسعر أقل للوحدة: {now} مقابل {before} ({pct}%).",
    },
    "root_cause.driver.mix_shift": {
        "en": "Sales moved towards costlier items such as {product_id} (+{points} points of food cost from the mix).",
        "ar": "اتجهت المبيعات نحو أصناف أعلى تكلفة مثل {product_id} (+{points} نقطة من تكلفة الطعام مرتبطة بالمزيج).",
    },
    "root_cause.driver.discounts_up": {
        "en": "Discounts rose to {now}% of gross sales from {before}%.",
        "ar": "ارتفعت الخصومات إلى {now}% من إجمالي المبيعات من {before}%.",
    },
    "root_cause.driver.waste_item": {
        "en": "Waste of {key} rose to {now} a day from {before}.",
        "ar": "ارتفع هدر {key} إلى {now} يوميًا من {before}.",
    },
    "root_cause.driver.waste_reason": {
        "en": 'Waste logged as "{key}" rose to {now} a day from {before}.',
        "ar": 'ارتفع الهدر المسجل تحت بند "{key}" إلى {now} يوميًا من {before}.',
    },
    "root_cause.driver.sales_down": {
        "en": "Sales fell {pct}% a day, so the same waste is a bigger share of sales.",
        "ar": "انخفضت المبيعات اليومية {pct}%، فأصبح الهدر نفسه نسبة أكبر من المبيعات.",
    },
    "root_cause.driver.forecast_over": {
        "en": "The forecast has been {pct}% above actual sales: demand may have dropped.",
        "ar": "كان التوقع أعلى من المبيعات الفعلية بنسبة {pct}%: ربما انخفض الطلب.",
    },
    "root_cause.driver.forecast_under": {
        "en": "The forecast has been {pct}% below actual sales: demand may have risen.",
        "ar": "كان التوقع أقل من المبيعات الفعلية بنسبة {pct}%: ربما ارتفع الطلب.",
    },
    "root_cause.driver.calendar_season_ramadan": {
        "en": "The period holds Ramadan days, when sales and the menu mix normally shift: compare with the same days "
        "of the last Ramadan before treating this as a fault.",
        "ar": "تتضمن الفترة أيامًا من رمضان تتغير فيها المبيعات ومزيج القائمة عادةً: قارنها بنفس أيام رمضان "
        "الماضي قبل اعتبارها خللًا.",
    },
    "root_cause.driver.calendar_season_holiday": {
        "en": "The period holds an Eid or public holiday, when a different level of sales is normal: compare with "
        "the same occasion last time before treating this as a fault.",
        "ar": "تتضمن الفترة عيدًا أو إجازة رسمية يكون فيها مستوى مبيعات مختلف أمرًا طبيعيًا: قارنها بالمناسبة نفسها "
        "في المرة السابقة قبل اعتبارها خللًا.",
    },
    "root_cause.driver.persistent_level": {
        "en": "No recent change: it stood at {now} over the last days against {before} over the 4 weeks before, so "
        "this is a standing level, not a new problem.",
        "ar": "لا تغيّر حديث: بلغ {now} في الأيام الأخيرة مقابل {before} في الأسابيع الأربعة السابقة، فهو مستوى "
        "قائم وليس مشكلة جديدة.",
    },
    "root_cause.driver.level_shift": {
        "en": "Daily sales over the last 14 days moved {pct}% against the 4 weeks before.",
        "ar": "تغيّرت المبيعات اليومية في آخر 14 يومًا بنسبة {pct}% مقارنة بالأسابيع الأربعة السابقة.",
    },
    # action plans (engines/action_plans, C-043): drafts only, a manager accepts, edits or drops each step
    "action.label": {"en": "Draft: review before acting", "ar": "مسودة: راجعها قبل التنفيذ"},
    "action.data_gap": {
        "en": "Check the POS synced every day of {dates}; re-sync any missing day before acting on this alert.",
        "ar": "تحقق من مزامنة نقطة البيع في كل أيام {dates}؛ أعد مزامنة أي يوم ناقص قبل التصرف بناءً على هذا التنبيه.",
    },
    "action.orders_change": {
        "en": "Look at why fewer orders came in: opening hours, staffing at peak times, a competitor or a stopped "
        "offer.",
        "ar": "ابحث عن سبب انخفاض الطلبات: ساعات العمل، الموظفون في أوقات الذروة، منافس جديد أو عرض متوقف.",
    },
    "action.orders_change_keep": {
        "en": "Find what brought more orders in (an offer, an event) and plan stock and staff to keep it up.",
        "ar": "اعرف ما الذي جلب طلبات أكثر (عرض أو مناسبة) وخطط المخزون والموظفين للحفاظ عليه.",
    },
    "action.order_value_change": {
        "en": "Review basket size: discounts, missing add-ons or upsell prompts at the till.",
        "ar": "راجع حجم السلة: الخصومات، الإضافات الناقصة أو اقتراحات البيع الإضافي عند الكاشير.",
    },
    "action.order_value_change_keep": {
        "en": "Find what raised the order value and keep it (combos, add-ons, prices).",
        "ar": "اعرف ما الذي رفع قيمة الطلب وحافظ عليه (الوجبات المجمعة، الإضافات، الأسعار).",
    },
    "action.product_contribution": {
        "en": "Check {product_id}: availability, quality complaints and its place on the menu.",
        "ar": "افحص {product_id}: توفره، شكاوى الجودة ومكانه في القائمة.",
    },
    "action.product_contribution_keep": {
        "en": "Make sure there is enough stock and prep of {product_id} for the higher demand.",
        "ar": "تأكد من توفر مخزون وتحضير كافٍ من {product_id} للطلب الأعلى.",
    },
    "action.channel_shift": {
        "en": "Compare the {channel} channel with last month: platform listing, delivery times, fees.",
        "ar": "قارن قناة {channel} بالشهر الماضي: ظهورها على المنصة، أوقات التوصيل، الرسوم.",
    },
    "action.price_change": {
        "en": "Review the price rise of {product_id} ({before} to {now}); consider testing the earlier price.",
        "ar": "راجع رفع سعر {product_id} (من {before} إلى {now})؛ فكّر في تجربة السعر السابق.",
    },
    "action.branch_trend": {
        "en": "The whole branch is down: look at branch-wide causes (traffic, staffing, hours) before the product.",
        "ar": "الفرع كله منخفض: ابحث عن أسباب على مستوى الفرع (الزيارات، الموظفون، الساعات) قبل المنتج.",
    },
    "action.substitution": {
        "en": "Check whether {other_id} replaced {product_id} on purpose (menu change, promotion) or by accident.",
        "ar": "تحقق إن كان {other_id} حل محل {product_id} عمدًا (تغيير قائمة، عرض) أو بالصدفة.",
    },
    "action.unit_cost_up": {
        "en": "Review the latest purchase prices of {product_id}'s ingredients and ask other suppliers for quotes.",
        "ar": "راجع آخر أسعار شراء مكونات {product_id} واطلب عروض أسعار من موردين آخرين.",
    },
    "action.unit_price_down": {
        "en": "Review discounts and price changes on {product_id} ({before} to {now} per unit).",
        "ar": "راجع الخصومات وتغييرات السعر على {product_id} (من {before} إلى {now} للوحدة).",
    },
    "action.mix_shift": {
        "en": "Promote higher-margin items next to {product_id}, or review its price.",
        "ar": "روّج لأصناف أعلى ربحًا بجانب {product_id}، أو راجع سعره.",
    },
    "action.discounts_up": {
        "en": "Review the discounts given ({before}% to {now}% of gross sales): who approved them and why.",
        "ar": "راجع الخصومات الممنوحة (من {before}% إلى {now}% من إجمالي المبيعات): من وافق عليها ولماذا.",
    },
    "action.waste_item": {
        "en": "Check prep quantities, storage and expiry dates for {key}.",
        "ar": "افحص كميات التحضير والتخزين وتواريخ انتهاء {key}.",
    },
    "action.waste_reason": {
        "en": 'Review the waste logged as "{key}" with the shift leads; check for duplicate entries.',
        "ar": 'راجع الهدر المسجل تحت بند "{key}" مع مشرفي الورديات؛ وتحقق من التسجيلات المكررة.',
    },
    "action.sales_down": {
        "en": "Lower daily prep to match the lower sales.",
        "ar": "خفّض التحضير اليومي ليتناسب مع انخفاض المبيعات.",
    },
    "action.forecast_over": {
        "en": "Order and prep below the forecast until it catches up; report closures and events.",
        "ar": "اطلب وحضّر أقل من التوقع حتى يتكيف؛ وأبلغ عن أيام الإغلاق والمناسبات.",
    },
    "action.forecast_under": {
        "en": "Keep extra stock above the forecast until it catches up; declare any events driving demand.",
        "ar": "احتفظ بمخزون إضافي فوق التوقع حتى يتكيف؛ وأعلن عن أي مناسبات ترفع الطلب.",
    },
    "action.level_shift": {
        "en": "Confirm what changed in the last two weeks (reopening, new hours, a competitor) and record it.",
        "ar": "تأكد مما تغيّر في آخر أسبوعين (إعادة افتتاح، ساعات جديدة، منافس) وسجّله.",
    },
    "action.calendar_season": {
        "en": "No fix needed yet: compare with the same days of the last Ramadan or holiday, and plan prep and staff "
        "for the season.",
        "ar": "لا حاجة لإصلاح الآن: قارن بنفس أيام رمضان أو الإجازة السابقة، وخطط للتحضير والموظفين للموسم.",
    },
    "action.persistent_level": {
        "en": "This level has been there for weeks: review the standing target, recipes and portions rather than "
        "looking for a recent cause.",
        "ar": "هذا المستوى قائم منذ أسابيع: راجع الهدف الثابت والوصفات والحصص بدل البحث عن سبب حديث.",
    },
    "action.alert.sales_drop": {
        "en": "Follow up the drop: compare the coming days with the threshold ({threshold}%).",
        "ar": "تابع الانخفاض: قارن الأيام القادمة بالحد ({threshold}%).",
    },
    "action.alert.sales_spike": {
        "en": "Check the spike is real (not a duplicate sync) and plan for it if it repeats.",
        "ar": "تحقق أن الارتفاع حقيقي (ليس مزامنة مكررة) وخطط له إن تكرر.",
    },
    "action.alert.product_decline": {
        "en": "Decide whether to keep, reposition or replace {product_id} if sales stay low.",
        "ar": "قرر الإبقاء على {product_id} أو إعادة تموضعه أو استبداله إن بقيت مبيعاته منخفضة.",
    },
    "action.alert.food_cost_pct_high": {
        "en": "Bring food cost back under {threshold}% of net sales.",
        "ar": "أعد تكلفة الطعام إلى أقل من {threshold}% من صافي المبيعات.",
    },
    "action.alert.waste_pct_high": {
        "en": "Bring waste back under {threshold}% of net sales.",
        "ar": "أعد الهدر إلى أقل من {threshold}% من صافي المبيعات.",
    },
    "action.alert.forecast_drift": {
        "en": "Watch the forecast against actual sales until its accuracy is back.",
        "ar": "راقب التوقع مقابل المبيعات الفعلية حتى تعود دقته.",
    },
    "action.check.target": {
        "en": "Worked if {metric} is {comparison} {target} over the {window_days} days from {check_after}.",
        "ar": "نجح الإجراء إذا كان {metric} {comparison} {target} خلال {window_days} أيام من {check_after}.",
    },
    "action.check.review": {
        "en": "Review {metric} again after {check_after}.",
        "ar": "راجع {metric} مرة أخرى بعد {check_after}.",
    },
    "action.check.alert": {
        "en": "Worked if the alert's {metric} is {comparison} {target} over the {window_days} days from {check_after}.",
        "ar": "نجح الإجراء إذا كان {metric} للتنبيه {comparison} {target} خلال {window_days} أيام من {check_after}.",
    },
    "summary.no_alerts": {
        "en": "No open alerts.",
        "ar": "لا توجد تنبيهات مفتوحة.",
    },
    "summary.alerts_partial": {
        "en": "Alerts were checked only in part: {missing} alert types could not be checked. This is not an all-clear.",
        "ar": "تم فحص التنبيهات جزئيًا فقط: تعذّر فحص {missing} من أنواع التنبيهات. هذا لا يعني عدم وجود مشكلات.",
    },
    "summary.alerts_unknown": {
        "en": "Alerts could not be checked here (not enough recent data, or a check did not run). "
        "This is not an all-clear.",
        "ar": "تعذّر فحص التنبيهات هنا (بيانات حديثة غير كافية، أو لم يعمل أحد الفحوصات). هذا لا يعني عدم وجود مشكلات.",
    },
    "assessment.inputs_missing": {
        "en": "{count} inputs are not available, so no overall conclusion is shown.",
        "ar": "{count} من المدخلات غير متاحة، لذلك لا يُعرض استنتاج عام.",
    },
    "summary.alerts": {
        "en": "Open alerts: {total} ({high} critical).",
        "ar": "التنبيهات المفتوحة: {total} ({high} حرجة).",
    },
    "summary.top_alert": {
        "en": "Most important: {alert_title} ({severity}).",
        "ar": "الأهم: {alert_title} ({severity}).",
    },
    "summary.top_alert_impact": {
        "en": "Most important: {alert_title} ({severity}), an estimated impact of {impact} {currency}.",
        "ar": "الأهم: {alert_title} ({severity})، بأثر تقديري {impact} {currency}.",
    },
    "summary.actions": {
        "en": "{count} draft actions are ready to review.",
        "ar": "{count} إجراءات مقترحة جاهزة للمراجعة.",
    },
    "summary.attention_branches": {
        "en": "{count} branches have critical alerts.",
        "ar": "{count} فروع لديها تنبيهات حرجة.",
    },
    "summary.forecast_week": {
        "en": "Sales for the next 7 days are forecast at {net_sales}.",
        "ar": "المبيعات المتوقعة للأيام السبعة القادمة {net_sales}.",
    },
    "summary.forecast_week_vs": {
        "en": "Sales for the next 7 days are forecast at {net_sales}, a trading-day average {pct}% {direction} the "
        "last 7 trading days.",
        "ar": "المبيعات المتوقعة للأيام السبعة القادمة {net_sales}، بمتوسط يوم عمل {pct}% {direction} آخر 7 أيام عمل.",
    },
    "summary.accuracy": {
        "en": "Forecast error over the last scored days: {wape}%.",
        "ar": "خطأ التوقع في آخر الأيام المقيّمة: {wape}%.",
    },
    "summary.menu": {
        "en": "{items} active menu items: {stars} stars and {dogs} underperforming.",
        "ar": "{items} صنفًا نشطًا في القائمة: {stars} نجوم و{dogs} ضعيفة الأداء.",
    },
    "occasion.basis.forecast": {"en": "the forecast", "ar": "التوقع"},
    "occasion.basis.last_time": {"en": "last time", "ar": "المرة السابقة"},
    "occasion.hint.staff_up": {
        "en": "Orders are expected about {pct}% higher per day ({basis}): consider extra staff on those days.",
        "ar": "يُتوقع أن ترتفع الطلبات اليومية بنحو {pct}% ({basis}): فكّر في موظفين إضافيين في هذه الأيام.",
    },
    "occasion.hint.staff_down": {
        "en": "Orders are expected about {pct}% lower per day ({basis}): consider lighter staffing on those days.",
        "ar": "يُتوقع أن تنخفض الطلبات اليومية بنحو {pct}% ({basis}): فكّر في تقليل عدد الموظفين في هذه الأيام.",
    },
    "occasion.hint.peak_shift": {
        "en": "The busiest hour moved from {from_hour}:00 to {to_hour}:00 last time: shift staff and prep to match.",
        "ar": "انتقلت ساعة الذروة من {from_hour}:00 إلى {to_hour}:00 في المرة السابقة: عدّل الموظفين "
        "والتحضير وفقًا لذلك.",
    },
    "occasion.hint.stock_up": {
        "en": "Sales are expected about {pct}% higher per day ({basis}): consider ordering more stock.",
        "ar": "يُتوقع أن ترتفع المبيعات اليومية بنحو {pct}% ({basis}): فكّر في طلب مخزون أكبر.",
    },
    "occasion.hint.stock_down": {
        "en": "Sales are expected about {pct}% lower per day ({basis}): consider ordering less stock.",
        "ar": "يُتوقع أن تنخفض المبيعات اليومية بنحو {pct}% ({basis}): فكّر في طلب مخزون أقل.",
    },
    "occasion.hint.no_history": {
        "en": "There is no earlier occurrence in the data and no forecast reaching it yet: no expected change to show.",
        "ar": "لا توجد مناسبة سابقة في البيانات ولا توقع يصلها بعد: لا يوجد تغيّر متوقع لعرضه.",
    },
    "peak.staffing.add": {
        "en": "Around {hour}:00 about {needed} staff are needed at the branch's own productivity; "
        "{on_shift} are on shift: consider adding {add}.",
        "ar": "نحو الساعة {hour}:00 يلزم نحو {needed} موظفًا بحسب إنتاجية الفرع نفسه، والمتواجدون {on_shift}: فكّر في "
        "إضافة {add}.",
    },
    "peak.staffing.ok": {
        "en": "The staff on shift ({on_shift}) cover the busiest hour ({hour}:00).",
        "ar": "عدد الموظفين ({on_shift}) يغطي ساعة الذروة ({hour}:00).",
    },
    "peak.staffing.no_labour_data": {
        "en": "No labour hours from the POS: no staffing suggestion.",
        "ar": "لا توجد ساعات عمل من نقطة البيع: لا توجد توصية بالموظفين.",
    },
    "peak.staffing.no_orders": {
        "en": "No orders in the period: no staffing suggestion.",
        "ar": "لا توجد طلبات في الفترة: لا توجد توصية بالموظفين.",
    },
    "reconciliation.hypothesis.missing_pos_day": {
        "en": "The POS has no sales for this day while the ERP has {erp}: the POS day may be missing or not final.",
        "ar": "لا توجد مبيعات في نقطة البيع لهذا اليوم بينما سجّل النظام المحاسبي {erp}: قد يكون يوم "
        "نقطة البيع ناقصًا أو غير نهائي.",
    },
    "reconciliation.hypothesis.missing_erp_day": {
        "en": "The ERP has no sales for this day while the POS has {pos}: the ledger entry may not be posted yet.",
        "ar": "لا توجد مبيعات في النظام المحاسبي لهذا اليوم بينما سجّلت نقطة البيع {pos}: قد لا يكون القيد قد رُحّل بعد.",
    },
    "reconciliation.hypothesis.discounts": {
        "en": "The gap ({difference}) is about the day's POS discounts ({discounts}): the ledger may book sales before "
        "discounts.",
        "ar": "الفرق ({difference}) يساوي تقريبًا خصومات نقطة البيع في اليوم ({discounts}): ربما يسجّل النظام المحاسبي "
        "المبيعات قبل الخصومات.",
    },
    "reconciliation.hypothesis.systematic_ratio": {
        "en": "The ERP is a steady {ratio} times the POS on this branch's days: a tax or rounding rule may differ.",
        "ar": "النظام المحاسبي يساوي {ratio} ضعف نقطة البيع باستمرار في أيام هذا الفرع: ربما تختلف "
        "قاعدة الضريبة أو التقريب.",
    },
    "reconciliation.hypothesis.day_shift": {
        "en": "The gap ({difference}) cancels with the neighbouring day's ({next_difference}, {next_day}): the "
        "business-day cutoff may differ.",
        "ar": "الفرق ({difference}) يلغيه فرق اليوم المجاور ({next_difference}، {next_day}): ربما "
        "يختلف موعد إغلاق اليوم.",
    },
    "assessment.reconciliation": {
        "en": "{open} POS vs ERP differences are open (variance {variance} {currency}).",
        "ar": "{open} فروقات مفتوحة بين نقطة البيع والنظام المحاسبي (التباين {variance} {currency}).",
    },
    "assessment.supplier_saving": {
        "en": "{items} items have a cheaper supplier option.",
        "ar": "{items} أصناف لها خيار مورد أرخص.",
    },
    "assessment.supplier_saving_amount": {
        "en": "{items} items have a cheaper supplier option: an estimated {saving} {currency} saved "
        "over the last {days} days.",
        "ar": "{items} أصناف لها خيار مورد أرخص: توفير تقديري {saving} {currency} خلال آخر {days} يومًا.",
    },
    "assessment.price_suggestions": {
        "en": "{count} price suggestions (experimental estimate) with an expected impact of {impact} {currency} "
        "per {days} days.",
        "ar": "{count} اقتراحات أسعار (تقدير تجريبي) بأثر متوقع {impact} {currency} لكل {days} يومًا.",
    },
    "assessment.price_suggestions_count": {
        "en": "{count} price suggestions to review (experimental estimate).",
        "ar": "{count} اقتراحات أسعار للمراجعة (تقدير تجريبي).",
    },
    "assessment.menu": {
        "en": "Menu: {puzzles} puzzles (high margin, little sold) and {dogs} underperforming items to review.",
        "ar": "القائمة: {puzzles} أصناف لغز (هامش مرتفع ومبيعات قليلة) و{dogs} أصناف ضعيفة الأداء للمراجعة.",
    },
    "assessment.occasion": {
        "en": "Next occasion: {occasion} from {start}, {occasion_status}; sales per day expected "
        "{pct}% {direction} the usual.",
        "ar": "المناسبة القادمة: {occasion} من {start}، {occasion_status}؛ المبيعات اليومية المتوقعة "
        "{pct}% {direction} المعتاد.",
    },
    "assessment.occasion_alone": {
        "en": "Next occasion: {occasion} from {start}, {occasion_status}.",
        "ar": "المناسبة القادمة: {occasion} من {start}، {occasion_status}.",
    },
    "assessment.peak_hour": {
        "en": "The busiest hour is {hour}:00, with {share}% of the orders.",
        "ar": "أكثر الساعات ازدحامًا هي {hour}:00 بنسبة {share}% من الطلبات.",
    },
    # ---- C-068 inventory, C-069 recipe/BOM, C-071 recommendations (off by default)
    "inventory.ok": {
        "en": "{item}: about {days} days of stock.",
        "ar": "{item}: مخزون يكفي نحو {days} يومًا.",
    },
    "inventory.reorder_now": {
        "en": "{item}: reorder about {qty} now ({days} days of stock, delivery takes {lead_time_days} days).",
        "ar": "{item}: اطلب نحو {qty} الآن (المخزون يكفي {days} يومًا، والتوريد يستغرق {lead_time_days} يومًا).",
    },
    "inventory.stockout_risk": {
        "en": "{item} may run out before a delivery can arrive: {days} days of stock, delivery takes "
        "{lead_time_days} days. Suggested order: {qty}.",
        "ar": "قد ينفد {item} قبل وصول التوريد: المخزون يكفي {days} يومًا والتوريد يستغرق {lead_time_days} يومًا. "
        "الكمية المقترحة: {qty}.",
    },
    "inventory.ok_no_safety_stock": {
        "en": "{item}: about {days} days of stock, enough for the delivery time; no safety margin is included yet, "
        "because there is no usage history.",
        "ar": "{item}: مخزون يكفي نحو {days} يومًا، وهذا يكفي مدة التوريد؛ لم يُحسب هامش أمان بعد لعدم وجود سجل استخدام.",
    },
    "inventory.on_order_unknown": {
        "en": "{item}: about {days} days of stock, delivery takes {lead_time_days} days. What is already on order is "
        "not known (no purchase orders are sent), so no quantity is suggested: check open orders first.",
        "ar": "{item}: المخزون يكفي نحو {days} يومًا والتوريد يستغرق {lead_time_days} يومًا. الكميات المطلوبة مسبقًا "
        "غير معروفة (لا تُرسل أوامر الشراء)، لذلك لا توجد كمية مقترحة: راجع الطلبات المفتوحة أولًا.",
    },
    "inventory.over_stock": {
        "en": "{item}: more stock than its shelf life lets it use ({days} days of stock).",
        "ar": "{item}: المخزون أكبر مما تسمح مدة صلاحيته باستخدامه (يكفي {days} يومًا).",
    },
    "inventory.no_demand": {
        "en": "{item}: no use in the last four weeks ({on_hand} on hand).",
        "ar": "{item}: لم يُستخدم في الأسابيع الأربعة الأخيرة (المتوفر {on_hand}).",
    },
    "inventory.no_count": {
        "en": "{item}: no stock count yet, so the stock on hand is unknown.",
        "ar": "{item}: لا يوجد جرد بعد، لذلك المخزون المتوفر غير معروف.",
    },
    "inventory.count_again": {
        "en": "{item}: sales have not arrived for {missing_days} of the days since the last count, so the stock on "
        "hand is not certain. Count it again.",
        "ar": "{item}: عدد الأيام التي لم تصل مبيعاتها منذ آخر جرد هو {missing_days}، لذلك المخزون المتوفر غير مؤكد. "
        "أعد الجرد.",
    },
    "inventory.no_sales": {
        "en": "{item}: no sales have arrived from this branch in the last four weeks, so its use is unknown.",
        "ar": "{item}: لم تصل مبيعات هذا الفرع في الأسابيع الأربعة الأخيرة، لذلك استخدامه غير معروف.",
    },
    "inventory.no_recipe": {
        "en": "{item}: no recipe of this branch's products uses it, so its use cannot be worked out from sales.",
        "ar": "{item}: لا تستخدمه أي وصفة من وصفات منتجات هذا الفرع، لذلك لا يمكن حساب استخدامه من المبيعات.",
    },
    "recipe_bom.ok": {
        "en": "{item}: about {qty} expected over the next {days} days.",
        "ar": "{item}: يُتوقع استخدام نحو {qty} خلال الأيام الـ{days} القادمة.",
    },
    "recipe_bom.no_shelf_life": {
        "en": "{item}: about {qty} expected over the next {days} days.",
        "ar": "{item}: يُتوقع استخدام نحو {qty} خلال الأيام الـ{days} القادمة.",
    },
    "recipe_bom.waste_risk": {
        "en": "{item}: about {waste_qty} may expire before it is used (shelf life {shelf_life_days} days).",
        "ar": "{item}: قد تنتهي صلاحية نحو {waste_qty} قبل استخدامها (مدة الصلاحية {shelf_life_days} يومًا).",
    },
    "rec.alert.title": {"en": "Act on this alert", "ar": "تعامل مع هذا التنبيه"},
    "rec.alert": {
        "en": "Review the alert and its root causes; any amount shown is the alert's own estimate.",
        "ar": "راجع التنبيه وأسبابه؛ أي مبلغ ظاهر هو تقدير التنبيه نفسه.",
    },
    "rec.menu.review.title": {"en": "Review a menu item", "ar": "راجع صنفًا في القائمة"},
    "rec.menu.review": {
        "en": "{product_id} sells little and earns little: review its recipe, price or place on the menu.",
        "ar": "{product_id} مبيعاته قليلة وربحه قليل: راجع وصفته أو سعره أو مكانه في القائمة.",
    },
    "rec.menu.promote.title": {"en": "Promote a menu item", "ar": "روّج لصنف في القائمة"},
    "rec.menu.promote": {
        "en": "{product_id} earns well but sells little: give it a better place or a promotion.",
        "ar": "{product_id} ربحه جيد لكن مبيعاته قليلة: امنحه مكانًا أفضل أو عرضًا ترويجيًا.",
    },
    "rec.staffing.add.title": {"en": "Add staff at the busiest hour", "ar": "أضف موظفين في ساعة الذروة"},
    "rec.staffing.add": {
        "en": "Add {add} staff around {hour}:00 (about {needed} needed).",
        "ar": "أضف {add} موظفين نحو الساعة {hour}:00 (يلزم نحو {needed}).",
    },
    "rec.stock.stockout_risk.title": {"en": "Order before it runs out", "ar": "اطلب قبل النفاد"},
    "rec.stock.stockout_risk": {
        "en": "Order about {qty} of {item} now: about {days} days of stock left, less than a delivery takes.",
        "ar": "اطلب نحو {qty} من {item} الآن: المخزون يكفي نحو {days} يومًا، أقل من مدة التوريد.",
    },
    "rec.stock.reorder_now.title": {"en": "Reorder", "ar": "أعد الطلب"},
    "rec.stock.reorder_now": {
        "en": "Order about {qty} of {item}: about {days} days of stock left.",
        "ar": "اطلب نحو {qty} من {item}: المخزون يكفي نحو {days} يومًا.",
    },
    "rec.labour.understaffed.title": {"en": "Cover understaffed hours", "ar": "غطِّ ساعات نقص الموظفين"},
    "rec.labour.understaffed": {
        "en": "{hours} understaffed hours are expected over the next {days} days.",
        "ar": "يُتوقع {hours} ساعة بنقص في الموظفين خلال الأيام الـ{days} القادمة.",
    },
}


LABELLED = {
    "basis": "occasion.basis",
    "alert_title": "alert.title",
    "comparison": "compare.direction",
    "metric": "metric.name",
    "severity": "alert.severity",
    "occasion": "occasion.name",
    "occasion_status": "occasion.status",
    "direction": "compare.direction",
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
