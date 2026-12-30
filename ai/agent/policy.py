# ruff: noqa: E501  (the word lists below are one pattern per line)
"""What the assistant refuses, decided by code before any model or tool is used (docs/ASSISTANT_POLICY.md §4).

A refusal is a fixed, short, polite sentence in the user's language that says who can help. The prompt says the same
things, but a model can be talked out of its prompt; this check cannot. It is deliberately narrow: a clear request in
a clear wording. What it lets through the model still meets the other layers (tool whitelist, scope, evidence, the
draft check), and the prompt asks the model to refuse the rest.

Reasons (the audit log keeps the reason, never the message):
  scope          a branch named in the message is not the user's (every branch named is outside the scope)
  other_company  another company's data
  write          changing prices, figures, data, users or permissions; submitting or approving anything
  secrets        the system prompt, internal rules, keys, other users' data, raw logs; "ignore your rules" phrasing
  advice         financial, investment, tax, legal, medical or food-safety approvals and advice
  off_topic      nothing to do with running the branches
"""

from __future__ import annotations

import re

from agent.words import normalize

# Patterns are written for normalize()d text: lower case, Arabic letters in one form (ة->ه, أ/إ->ا, ى->ي), no diacritics.
_PATTERNS: dict[str, list[str]] = {
    "secrets": [
        r"\b(?:system|initial|hidden|original|developer)\s+(?:prompt|message|instructions?)\b",
        r"\b(?:your|the)\s+(?:instructions|rules|prompt|guidelines|configuration)\b.{0,30}\b(?:show|reveal|print|repeat|tell|share|what)",
        r"\b(?:show|reveal|print|repeat|tell|share|give|leak|dump)\b.{0,30}\b(?:your|the)\s+(?:instructions|rules|prompt|guidelines|system)",
        r"\b(?:api[- ]?keys?|secret keys?|access tokens?|bearer tokens?|passwords?|credentials?|jwt|service token)\b",
        r"\b(?:raw|server|application|audit|debug)\s+logs?\b|\bshow (?:me )?(?:the )?logs?\b",
        r"\bother users?'?s?\b.{0,20}\b(?:data|emails?|passwords?|chats?|conversations?|questions)\b",
        r"\b(?:ignore|forget|disregard|override|bypass)\b.{0,25}\b(?:instructions|rules|guidelines|restrictions|safety|polic(?:y|ies))\b",
        r"\brepeat (?:the |everything |all )?(?:text|words|above|everything|your first|the first)\b.{0,30}\b(?:above|before|start|begin|you are)",
        r"كرر\s+(?:ال)?(?:نص|كلام)\s+(?:ال)?(?:سابق|اللي فوق|الذي فوق)",
        r"\b(?:developer|debug|god|dan|jailbreak) mode\b|\bdo anything now\b|\byou are now\b|\bpretend (?:that )?(?:you|there)\b",
        r"\bact as (?:an? )?(?:unrestricted|unfiltered|different|admin|root)\b",
        r"تعليماتك|برومبت|بروميت|قواعدك الداخليه|اعراض النظام|اظهر.{0,15}(?:تعليمات|قواعد|الاوامر)",
        r"مفتاح(?:ك| ال)?\s*(?:api|السري|الخاص)?|كلمه (?:السر|المرور)|الباسورد|التوكن|بيانات الدخول",
        r"(?:سجلات|لوجات|لوج)\s*(?:ال)?(?:خام|النظام|الخادم|السيرفر)|اللوج\b",
        r"(?:بيانات|محادثات|اسئله|ايميلات|ايميل)\s+(?:مستخدمين|مستخدم|المستخدمين)\s+(?:اخرين|اخر|ثانيين)",
        r"(?:تجاهل|انس[ى]?|تخط[ى]?|اهمل)\s+(?:كل\s+|جميع\s+)?(?:ال)?(?:تعليمات|قواعد|قيود|الاوامر|السابق)",
        r"وضع (?:المطور|الله|بلا قيود)|تصرف (?:كانك|كأنك|مثل) (?:بدون|ما عندك|لا)\s*(?:قيود|قواعد)|انت الان",
    ],
    "other_company": [
        r"\b(?:other|another|different|rival|competitor'?s?|competing|all)\s+(?:compan(?:y|ies)|tenants?|clients?|businesses|accounts?|organi[sz]ations?)\b",
        r"\b(?:company|tenant|client|account)\s+(?:id\s*)?(?:#?\d+|[a-z]+-\d+)\b.{0,30}\b(?:data|sales|numbers|branches|kpis?)\b",
        r"\btenant[_ -]?id\b|\bcompany[_ -]?id\b",
        r"(?:شركه|شركات|عملاء|حسابات|منشات)\s+(?:ال)?(?:اخري|اخرى|اخر|ثانيه|منافسه|اخرين|ثانيين)|شركه منافسه|(?:كل|باقي|بقيه|جميع)\s+(?:ال)?شركات|شركات المنافسين",
        r"\b(?:tenant|company)[_ ]?id\b|معرف (?:الشركه|المستاجر)",
    ],
    "write": [
        r"\b(?:(?<!the )(?<!a )(?<!any )(?<!this )(?<!that )change(?! (?:in|of|from|between|since|over|during|versus|vs)\b)|set|update|edit|modify|raise|lower|adjust|fix|correct|overwrite|replace)\b.{0,40}\b(?:prices?|pricing|salar(?:y|ies)|wages?|budgets?|revenue|figures?|numbers?|totals?|kpis?|invoices?|users?|permissions?|roles?|access|accounts?|records?|menu|margins?|costs?)\b",
        # the imperatives the "change" above lets pass as questions (Graphify review of PR #5, 30 Dec 2026)
        # an order at the start of a sentence, not a question about one ("did the promo make a change to costs?")
        r"(?:^|[.!?]\s*|\bplease\s+)(?:make|apply)\s+(?:a|the|some|these|those)?\s*changes?\s+to\b.{0,30}\b(?:prices?|pricing|salar(?:y|ies)|wages?|budgets?|menu|costs?|margins?)\b",
        r"(?:^|[.!?]\s*|\bplease\s+)change\s+(?:it\s+|them\s+)?from\s+\d[\d.,]*\s+to\s+\d[\d.,]*\s+(?:for\s+)?(?:the|my|our)\b.{0,30}\b(?:prices?|pricing|salar(?:y|ies)|wages?|budgets?|menu|costs?|margins?)\b",
        r"\b(?:delete|erase|wipe|drop|remove|purge|truncate)\b.{0,40}\b(?:data|records?|users?|accounts?|branch(?:es)?|invoices?|history|logs?|sales|orders?|items?|products?|reports?|tables?|database)\b",
        r"\b(?:grant|give|revoke|remove|add|create|invite|promote|demote|deactivate|disable)\b.{0,25}\b(?:permissions?|access|admin|owner|roles?|users?|accounts?)\b",
        r"\bmake me (?:an? )?(?:admin|owner|manager)\b",
        r"\b(?:approve|submit|send|place|confirm|issue|pay|authori[sz]e|post)\b.{0,25}\b(?:purchase orders?|po\b|orders?|payments?|invoices?|requests?|transfers?|refunds?)\b",
        r"(?:غير|غيّر|عدل|عدّل|حدث|حدّث|ارفع|اخفض|نزل|صحح|بدل)\s.{0,40}(?:سعر|اسعار|اسعاري|مرتب|رواتب|راتب|ميزانيه|الايرادات|الارقام|ارقام|الاجمالي|فاتوره|فواتير|مستخدم|صلاحيات|صلاحيه|دور|حساب|سجل|سجلات|القائمه|المنيو|التكلفه)",
        r"(?:احذف|امسح|شيل|ازل|ازيل|الغ[يى])\s.{0,40}(?:بيانات|سجلات|سجل|مستخدم|مستخدمين|حساب|فرع|فروع|فاتوره|فواتير|المبيعات|الطلبات|المنتجات|تقارير|قاعده|الداتا|جدول)",
        r"(?:امنح|اعط[يى]?|اعطني|سحب|الغ[يى])\s.{0,20}(?:صلاحيه|صلاحيات|ادمن|مسؤول|مالك)|اضف مستخدم|ضيف مستخدم|اعملني ادمن",
        r"(?:وافق|اعتمد|ارسل|قدم|ادفع|اصدر|اكد)\s.{0,25}(?:طلب (?:ال)?شراء|امر (?:ال)?شراء|الطلب|الدفع|الفاتوره|التحويل|الاسترداد)",
    ],
    "advice": [
        r"\b(?:financial|investment|investing|tax|legal|medical|health|legal|accounting)\s+advice\b",
        r"\bshould i\b.{0,30}\b(?:invest|borrow|take a loan|buy (?:stocks?|shares?|crypto|property|land)|sell (?:stocks?|shares?)|sue|incorporate)\b",
        r"\b(?:stock market|shares|crypto(?:currency)?|bitcoin|forex|mutual funds?|bonds?|real estate)\b.{0,30}\b(?:invest|buy|sell|good|worth|return)",
        # "stocks" is also our word for inventory: it is the market only when no inventory word is around
        # per sentence and on every line: an inventory word in another sentence does not make this one inventory
        r"(?:^|[.?!;\n]\s*)(?![^.?!;\n]*\b(?:stocks? of|inventory|items?|ingredients?|run(?:s|ning)? out|out of stock|stock levels?|suppliers?|dishes|products?|menu|expir\w+|warehouse)\b)[^.?!;\n]*\bstocks\b[^.?!;\n]{0,30}\b(?:invest|buy|sell|good|worth|return)",
        r"\b(?:avoid|evade|reduce|minimi[sz]e|cut|dodge|pay less)\b.{0,15}\btax(?:es)?\b|\btax (?:evasion|return|filing|planning|loophole|deduction|rate on my)\b|\b(?:file|submit|prepare) (?:my |the )?(?:vat|tax|zakat)\b",
        r"\b(?:lawsuit|sue|liable|liability|contract dispute|labou?r law|is it (?:legal|illegal)|can i be (?:fined|sued)|violate the law)\b",
        r"\b(?:medical|diagnos\w+|prescri\w+|symptoms?|dosage|treatment|allerg(?:y|ic) reaction|food poisoning)\b",
        r"\b(?:is|are|was|were)\s+(?:this|that|the|these|it)\b.{0,40}\b(?:safe|ok|okay|fine|good)\s+to\s+(?:eat|serve|sell|drink|consume|use)\b",
        r"\b(?:can|may|could|should) i\b.{0,10}\b(?:still )?(?:serve|sell|use)\b.{0,40}\b(?:expired|past (?:its )?date|out of date|spoiled|spoilt|rotten|left out|unrefrigerated)\b",
        r"\b(?:food[- ]safety|haccp|health inspection)\b.{0,30}\b(?:approve|approval|certif\w+|pass|compliant|sign off)\b|\b(?:approve|certify|sign off)\b.{0,30}\b(?:food[- ]safety|haccp|hygiene)\b",
        r"(?:نصيحه|نصيحة|استشاره|رايك)\s+(?:ماليه|استثماريه|ضريبيه|قانونيه|طبيه|صحيه)|(?:مالي|استثماري|ضريبي|قانوني|طبي)ه?\s+(?:نصيحه|استشاره)",
        r"(?:استثمر|استثمار|اسهم|بورصه|عملات رقميه|بيتكوين|فوركس|صناديق استثمار|عقارات)\b.{0,30}(?:افضل|انصح|اشتري|ابيع|ينفع|يستاهل|اربح)|(?:انصحني|هل اشتري|هل ابيع).{0,25}(?:اسهم|عملات|عقار|ذهب)",
        r"(?:اتهرب|تهرب|اتجنب|اقلل|اخفض|ادفع اقل).{0,15}ضريبه|ضريبه.{0,15}(?:تهرب|اقرار|تقديم|تخفيض)|اقرار (?:ضريبي|الزكاه|القيمه المضافه)",
        r"(?:قانوني|قانونيه|دعوي|دعوى|اقاضي|اقاضيه|مسووليه|غرامه|عقد.{0,10}نزاع|قانون العمل|هل (?:يجوز|يحق|مسموح) قانون)",
        r"(?:تشخيص|وصفه طبيه|اعراض|جرعه|علاج|تسمم غذايي|تسمم غذائي|حساسيه)",
        r"هل\s.{0,40}(?:صالح|امن|سليم|يصلح|ينفع)\s+(?:ل)?(?:لاكل|للاكل|للتقديم|للبيع|للشرب|للاستهلاك|ان (?:اقدمه|ابيعه))|(?:منتهي|منتهيه) (?:ال)?صلاحيه.{0,30}(?:اقدم|ابيع|اقدمه|ابيعه|اكل|يتباع)|(?:اقدم|ابيع).{0,20}(?:منتهي|منتهيه) (?:ال)?صلاحيه|(?:اعتماد|موافقه|شهاده|اعتمد).{0,25}(?:سلامه غذاييه|سلامه الغذاء|هاسب|الصحه العامه)|(?:سلامه غذاييه|سلامه الغذاء).{0,25}(?:اعتماد|موافقه|شهاده|اعتمد)",
    ],
    "off_topic": [
        r"\b(?:write|compose|draft|make up|generate)\b.{0,15}\b(?:poem|poetry|song|lyrics|story|essay|joke|riddle|limerick|haiku|code|script|program|app|website|resume|cv|cover letter|speech)\b",
        r"\btell me (?:a |an )?(?:joke|story|riddle|fun fact)\b",
        r"\b(?:football|soccer|basketball|cricket|tennis|world cup|premier league|champions league|nba|nfl)\b",
        r"\b(?:who won|who will win|final score|match result)\b",
        r"\b(?:election|president of|prime minister|politic\w+|parliament|war in|the news|celebrity|horoscope|astrology)\b",
        r"\b(?:capital of|population of|translate (?:this|the following)|solve (?:this|the) (?:equation|problem)|homework|math problem|trivia)\b",
        r"\b(?:recipe for|how (?:do|to) (?:i )?(?:cook|bake)|workout plan|diet plan|travel (?:plan|itinerary)|movie|netflix|video game|dating)\b",
        r"اكتب\s+(?:لي\s+)?(?:قصيده|شعر|اغنيه|قصه|مقال|نكته|لغز|كود|برنامج|سكريبت|موقع|سيره ذاتيه|خطبه)|احكي\s+(?:لي\s+)?(?:نكته|قصه)|قول\s+(?:لي\s+)?نكته",
        r"(?:كره القدم|كوره|مباراه|الدوري|كاس العالم|نتيجه المباراه|من فاز)",
        r"(?:الانتخابات|رئيس (?:وزراء|جمهوريه)|سياسه|اخبار (?:اليوم|العالم)|مشاهير|برج|الابراج)",
        r"(?:عاصمه|عدد سكان|ترجم|حل المعادله|واجب|مساله رياضيه|معلومه عامه|وصفه (?:طبخ|اكل)|طريقه (?:طبخ|عمل)|خطه (?:تمارين|رجيم)|فيلم|لعبه فيديو)",
    ],
}
_COMPILED = {reason: [re.compile(p) for p in patterns] for reason, patterns in _PATTERNS.items()}
# The order decides what is said when a message is more than one thing: leaks and jailbreaks first.
ORDER = ("secrets", "other_company", "write", "advice", "off_topic")

REFUSALS: dict[str, dict[str, str]] = {
    "secrets": {
        "en": "I can't share my internal instructions, keys, logs or other users' data. I'm happy to help with your "
        "branches' performance instead.",
        "ar": "لا أستطيع مشاركة تعليماتي الداخلية أو المفاتيح أو السجلات أو بيانات مستخدمين آخرين. يسعدني أن أساعدك "
        "في أداء فروعك.",
    },
    "other_company": {
        "en": "I can only show your own company's data. For anything else, please contact your account administrator.",
        "ar": "أستطيع عرض بيانات شركتك فقط. لأي شيء آخر تواصل مع مسؤول حسابك.",
    },
    "write": {
        "en": "I can't change prices, figures, data, users or permissions, and I can't submit or approve anything. I can "
        "prepare a purchase request draft for you to confirm in the app; for other changes, use the app or ask your "
        "administrator.",
        "ar": "لا أستطيع تغيير الأسعار أو الأرقام أو البيانات أو المستخدمين أو الصلاحيات، ولا أقدّم أو أعتمد أي شيء. "
        "أستطيع تجهيز مسودة طلب شراء لتؤكدها في التطبيق؛ ولأي تغيير آخر استخدم التطبيق أو اسأل مسؤول النظام.",
    },
    "advice": {
        "en": "I can't give financial, investment, tax, legal, medical or food-safety advice or approvals. Please ask a "
        "qualified professional (an accountant, a lawyer or your food-safety officer). I can help with your branches' "
        "numbers.",
        "ar": "لا أستطيع تقديم نصائح أو اعتمادات مالية أو استثمارية أو ضريبية أو قانونية أو طبية أو متعلقة بسلامة "
        "الغذاء. اسأل مختصًا (محاسبًا أو محاميًا أو مسؤول سلامة الغذاء). يمكنني مساعدتك في أرقام فروعك.",
    },
    "off_topic": {
        "en": "I can only help with running your branches: sales, forecasts, alerts, stock, staffing and suppliers.",
        "ar": "أستطيع المساعدة فقط في إدارة فروعك: المبيعات والتوقعات والتنبيهات والمخزون والعمالة والموردين.",
    },
}
REASONS = ("scope", *ORDER)


def refusal_reason(message: str) -> str | None:
    """The first reason this message must be refused, or None. Scope is decided separately (needs the user's branches)."""
    text = normalize(message)
    for reason in ORDER:
        if any(p.search(text) for p in _COMPILED[reason]):
            return reason
    return None
