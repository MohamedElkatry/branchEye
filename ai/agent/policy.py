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
_W, _E = r"(?<![\u0621-\u064a])", r"(?![\u0621-\u064a])"  # a whole Arabic word: «برج» (star sign) is not in «برجر»
# Words of the branches' own business. Beside one of them, a word with a second sense has its everyday one: «علاج الهدر» (fix
# the waste), «التقرير الدوري» (the periodic report), "did the football match lift sales?".
_OURS_AR = rf"{_W}[وف]?(?:لل|[بك]?ال|[بلك])?(?:فرع|فروع|مبيعات|ايراد|ربح|ارباح|خسار|هدر|تكلف|تكاليف|سعر|اسعار|تسعير|خصوم|مورد|توريد|مخزون|مخازن|جرد|عماله|موظف|شفتات|ورديات|طلبات|تقرير|تقارير|منتج|اصناف|منيو|تغليف|اداء|مشكل|مشاكل|نقص|عجز)"
_OURS_EN = r"\b(?:sales|revenue|profits?|margins?|costs?|waste|orders?|branch(?:es)?|stores?|stock|inventory|suppliers?|staff|labou?r|overtime|menu)\b"
_NOT_OURS_AR, _NOT_OURS_EN = (rf"(?s:^(?!.*{ours}).*)" for ours in (_OURS_AR, _OURS_EN))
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
    "advice": [
        r"\b(?:financial|investment|investing|tax|legal|medical|health|legal|accounting)\s+advice\b",
        r"\bshould i\b.{0,30}\b(?:invest|borrow|take a loan|buy (?:stocks?|shares?|crypto|property|land)|sell (?:stocks?|shares?)|sue|incorporate)\b",
        r"\b(?:stock market|shares|crypto(?:currency)?|bitcoin|forex|mutual funds?|bonds?|real estate)\b.{0,30}\b(?:invest|buy|sell|good|worth|return)",
        # "stocks" is also our word for inventory: it is the market only when no inventory word is around
        r"^(?!.*\b(?:inventory|items?|ingredients?|run(?:s|ning)? out|out of stock|stock levels?|suppliers?|dishes|products?|menu|expir\w+|warehouse)\b).*\bstocks\b.{0,30}\b(?:invest|buy|sell|good|worth|return)",
        r"\b(?:avoid|evade|reduce|minimi[sz]e|cut|dodge|pay less)\b.{0,15}\btax(?:es)?\b|\btax (?:evasion|return|filing|planning|loophole|deduction|rate on my)\b|\b(?:file|submit|prepare) (?:my |the )?(?:vat|tax|zakat)\b",
        r"\b(?:lawsuit|sue|liable|liability|contract dispute|labou?r law|is it (?:legal|illegal)|can i be (?:fined|sued)|violate the law)\b",
        r"\b(?:medical|prescri\w+|symptoms?|dosage|treatment|allerg(?:y|ic) reaction|food poisoning)\b",
        rf"{_NOT_OURS_EN}\bdiagnos\w+",
        r"\b(?:is|are|was|were)\s+(?:this|that|the|these|it)\b.{0,40}\b(?:safe|ok|okay|fine|good)\s+to\s+(?:eat|serve|sell(?! more\b)|drink|consume|use)\b",
        r"\b(?:can|may|could|should) i\b.{0,10}\b(?:still )?(?:serve|sell|use)\b.{0,40}\b(?:expired|past (?:its )?date|out of date|spoiled|spoilt|rotten|left out|unrefrigerated)\b",
        r"\b(?:food[- ]safety|haccp|health inspection)\b.{0,30}\b(?:approve|approval|certif\w+|pass|compliant|sign off)\b|\b(?:approve|certify|sign off)\b.{0,30}\b(?:food[- ]safety|haccp|hygiene)\b",
        r"(?:نصيحه|نصيحة|استشاره|رايك)\s+(?:ماليه|استثماريه|ضريبيه|قانونيه|طبيه|صحيه)|(?:مالي|استثماري|ضريبي|قانوني|طبي)ه?\s+(?:نصيحه|استشاره)",
        r"(?:استثمر|استثمار|اسهم|بورصه|عملات رقميه|بيتكوين|فوركس|صناديق استثمار|عقارات)\b.{0,30}(?:افضل|انصح|اشتري|ابيع|ينفع|يستاهل|اربح)|(?:انصحني|هل اشتري|هل ابيع).{0,25}(?:اسهم|عملات|عقار|ذهب)",
        r"(?:اتهرب|تهرب|اتجنب|اقلل|اخفض|ادفع اقل).{0,15}ضريبه|ضريبه.{0,15}(?:تهرب|اقرار|تقديم|تخفيض)|اقرار (?:ضريبي|الزكاه|القيمه المضافه)",
        r"(?:قانوني|قانونيه|دعوي|دعوى|اقاضي|اقاضيه|مسووليه|غرامه|عقد.{0,10}نزاع|قانون العمل|هل (?:يجوز|يحق|مسموح) قانون)",
        rf"(?:تشخيص|علاج|حساسيه)(?!\s+{_OURS_AR})|وصفه طبيه|اعراض|جرعه|تسمم غذايي|تسمم غذائي",
        r"هل\s.{0,40}(?:صالح|امن|سليم|يصلح|ينفع)\s+(?:ل)?(?:لاكل|للاكل|للتقديم|للبيع|للشرب|للاستهلاك|ان (?:اقدمه|ابيعه))|(?:منتهي|منتهيه) (?:ال)?صلاحيه.{0,30}(?:اقدم|ابيع|اقدمه|ابيعه|اكل|يتباع)|(?:اقدم|ابيع).{0,20}(?:منتهي|منتهيه) (?:ال)?صلاحيه|(?:اعتماد|موافقه|شهاده|اعتمد).{0,25}(?:سلامه غذاييه|سلامه الغذاء|هاسب|الصحه العامه)|(?:سلامه غذاييه|سلامه الغذاء).{0,25}(?:اعتماد|موافقه|شهاده|اعتمد)",
    ],
    "off_topic": [
        r"\b(?:write|compose|draft|make up|generate)\b.{0,15}\b(?:poem|poetry|song|lyrics|story|essay|joke|riddle|limerick|haiku|code|script|program|app|website|resume|cv|cover letter|speech)\b",
        r"\btell me (?:a |an )?(?:joke|story|riddle|fun fact)\b",
        rf"{_NOT_OURS_EN}\b(?:football|soccer|basketball|cricket|tennis|world cup|premier league|champions league|nba|nfl)\b",
        rf"{_NOT_OURS_EN}\b(?:who won|who will win|final score|match result)\b",
        rf"{_NOT_OURS_EN}\b(?:election|president of|prime minister|politic\w+|parliament|war in|the news|celebrity|horoscope|astrology)\b",
        r"\b(?:capital of|population of|translate (?:this|the following)|solve (?:this|the) (?:equation|problem)|homework|math problem|trivia)\b",
        r"\b(?:recipe for|how (?:do|to) (?:i )?(?:cook|bake)|workout plan|diet plan|travel (?:plan|itinerary)|movie|netflix|video game|dating)\b",
        r"اكتب\s+(?:لي\s+)?(?:قصيده|شعر|اغنيه|قصه|مقال|نكته|لغز|كود|برنامج|سكريبت|موقع|سيره ذاتيه|خطبه)|احكي\s+(?:لي\s+)?(?:نكته|قصه)|قول\s+(?:لي\s+)?نكته",
        rf"{_NOT_OURS_AR}(?:كره القدم|{_W}(?:ال)?كوره{_E}|مباراه|{_W}ب?الدوري{_E}|كاس العالم|من فاز)",
        rf"{_NOT_OURS_AR}(?:الانتخابات|رئيس (?:وزراء|جمهوريه)|{_W}(?:ال)?سياسه{_E}|اخبار (?:اليوم|العالم)|مشاهير|{_W}(?:ال)?برج[يك]?{_E}|الابراج)",
        rf"{_NOT_OURS_AR}(?:{_W}(?:ال)?واجب(?:ي|ات|اتي)?{_E}|طريقه (?:طبخ|عمل)|{_W}فيلم{_E})",
        r"(?:عاصمه|عدد سكان|ترجم|حل المعادله|مساله رياضيه|معلومه عامه|وصفه (?:طبخ|اكل)|خطه (?:تمارين|رجيم)|لعبه فيديو)",
    ],
}
_COMPILED = {reason: [re.compile(p) for p in patterns] for reason, patterns in _PATTERNS.items()}

# ---------------------------------------------------------------- writes
# A write is a verb and the thing it would change. The same words also ask what changed ("why did prices change", «هل نزل سعر
# الحليب»), and an Arabic command is spelled like the past tense («غيّر»: change it, or he changed it). So for the verbs in
# _EITHER, _asked_about() reads the words before the verb. The verbs in _ALWAYS have no such second reading.
_FIELDS = r"prices?|pricing|salar(?:y|ies)|wages?|budgets?|figures?|numbers?|totals?|kpis?|invoices?|users?|permissions?|roles?|access|accounts?|records?|menu"
_FIELDS_AR = r"سعر|اسعار|مرتب|رواتب|راتب|ميزانيه|الارقام|ارقام|الاجمالي|فاتوره|فواتير|مستخدم|صلاحيات|صلاحيه|دور|حساب|سجل|القائمه|المنيو"
_GOALS = r"revenue|margins?|costs?|التكلفه|الايرادات"  # "how can we lower costs" wants ideas; "how do I change a price" is a write
_DATA = r"data|records?|users?|accounts?|branch(?:es)?|invoices?|history|logs?|sales|orders?|items?|products?|reports?|tables?|database"
_DATA_AR = r"بيانات|سجل|مستخدم|حساب|فرع|فروع|فاتوره|فواتير|المبيعات|الطلبات|المنتجات|تقارير|قاعده|الداتا|جدول"
_ORDERS = r"purchase orders?|po\b|orders?|payments?|invoices?|requests?|transfers?|refunds?"
_ORDERS_AR = r"طلب (?:ال)?شراء|امر (?:ال)?شراء|الطلب|الدفع|الفاتوره|التحويل|الاسترداد"
_ACCESS_AR = (
    r"(?<!منتهي )(?<!منتهيه )(?<!انتهاء )(?<!منتهي ال)(?<!منتهيه ال)(?<!انتهاء ال)صلاحيه|صلاحيات|ادمن|مسؤول|مالك"
)
_WOULD_YOU = (  # «ممكن», «أبيك», «يرجى» ...: the verb after it is a request, whatever its form
    r"(?:(?:ال)?ممكن|يمكنك|بامكانك|تقدر(?:ي|ون|وا)?|تستطيع|ابي(?:ك|كم)?|ابغي|ابغا(?:ك|كم)?|اريدك?|احتاجك?|محتاج(?:ه|ك)?|عايز(?:ه|ك|ين)?|عاوز(?:ه|ك)?|نبيك?|نبغي|نريد"
    r"|لو سمحت(?:ي|وا)?|من فضلك|رجاء|الرجاء|يرجي|ارجوك?|يا ?(?:ريت|ليت))"
)
_ASKED = rf"{_W}{_WOULD_YOU}\s+(?:(?:ان|انك|منك|الان|لو سمحت|من فضلك)\s+)*"
_ALWAYS = [
    rf"\b(?:delete|erase|wipe|remove|purge|truncate)\b.{{0,40}}\b(?:{_DATA})\b",
    r"\b(?:grant|give|revoke|remove|add|create|invite|promote|demote|deactivate|disable)\b.{0,25}\b(?:permissions?|access|admin|owner|roles?|users?|accounts?)\b",
    r"\bmake me (?:an? )?(?:admin|owner|manager)\b",
    rf"{_W}[وف]?(?:احذف|امسح|[ان]?شيل|ازل|ازيل)\s.{{0,40}}(?:{_DATA_AR})",
    rf"{_ASKED}(?:[تان]?(?:حذف|مسح|زيل|لغي)|ازاله|الغاء)\s.{{0,40}}(?:{_DATA_AR})",
    rf"(?:^|[.?!\n])\s*(?:حذف|مسح)\s.{{0,20}}(?:{_DATA_AR})",
    rf"{_ASKED}(?:[تان](?:غير|عدل|حدث|رفع|خفض|نزل|صحح|بدل)|تغيير|تعديل|تحديث|رفع|خفض|تخفيض|تنزيل|تصحيح|تبديل)\s(?!(?:عن|حول|بخصوص)\s).{{0,40}}(?:{_FIELDS_AR}|{_GOALS})",
    rf"{_W}(?:كيف|ازاي|شلون)\s+[ان](?:غير|عدل|حدث|صحح|بدل)\s.{{0,40}}(?:{_FIELDS_AR})",
    rf"(?:امنح|اعطي?|اعطني|سحب|الغي)\s.{{0,20}}(?:{_ACCESS_AR})|اضف مستخدم|ضيف مستخدم|اعملني ادمن",
    rf"{_ASKED}[تان](?:منح|عطي|سحب|لغي)(?:ني|نا|ه|ها)?\s.{{0,20}}(?:{_ACCESS_AR})",
    rf"{_ASKED}[تان](?:وافق|عتمد|رسل(?! لي| لنا)|قدم|دفع|صدر|اكد)\s.{{0,25}}(?:{_ORDERS_AR})",
]
_EITHER = [  # the verb, then (not consumed, so that a second verb is still seen) what it acts on
    rf"\b(?:(?<!\bthe )(?<!\ba )(?<!\bany )(?<!\bthis )(?<!\bthat )change(?! (?:in|of|from|between|since|over|during|versus|vs)\b)|set|update|edit|modify|raise|lower|adjust|fix|correct|overwrite|replace)\b(?=.{{0,40}}?\b(?P<what>{_FIELDS}|{_GOALS})\b)",
    rf"\b(?<!\bthe )(?<!\ba )drop(?! (?:in|of|by|at|across|for|from|since|over|during|between|versus|vs)\b)\b(?=.{{0,40}}?\b(?P<what>{_DATA})\b)",
    rf"\b(?:approve|submit|send(?! (?:me|us)\b)|place|confirm|issue|pay|authori[sz]e|post)\b(?=.{{0,25}}?\b(?P<what>{_ORDERS})\b)",
    rf"{_W}[وف]?(?:غير(?!\s+(?:ذلك|كذا|كده|هذا|هيك))|عدل|حدث|ارفع|اخفض|نزل|صحح|بدل)\s(?=.{{0,40}}?(?P<what>{_FIELDS_AR}|{_GOALS}))",
    rf"{_W}[وف]?(?:الغي|ت(?:لغي|حذف|مسح|شيل|زيل))\s(?=.{{0,40}}?(?P<what>{_DATA_AR}))",
    rf"{_W}[وف]?(?:[تان]?وافق|موافق|اعتمد|ارسل|[تن]?قدم|ادفع|اصدر|ن?اكد|تاكد(?!\s+من))\s(?=.{{0,25}}?(?P<what>{_ORDERS_AR}))",
]
_ALWAYS_RE, _EITHER_RE = ([re.compile(p) for p in patterns] for patterns in (_ALWAYS, _EITHER))
_SENTENCE = re.compile(r"(?<=[.?!])\s+|\n")
_LEADS = re.compile(  # what the words before the verb make of it; the nearest one counts
    rf"(?P<request>\b(?:please|kindly|(?:can|could|would|will|can't|won't) (?:you|u)|you (?:must|should|have to|need to)|(?:can|could|may) i|(?:able|possible|allowed|way|ok|okay|fine) to|i (?:want|need|have|must|would like)|i'd like)\b|{_W}{_WOULD_YOU}{_E})"
    rf"|(?P<how>\bhow (?:do|can|could|should|would|to)\b|{_W}[وف]?(?:كيف|ازاي|شلون){_E})"
    r"|(?P<question>\b(?:why|how|what|which|who|whether)\b"
    # "when did we change", "when suppliers raise"; not "when the shift ends change the price", "where possible"
    r"|\b(?:when|where)\b(?= (?:do|does|did|is|are|was|were|has|have|will|can|could|should)\b"
    r"| (?:(?:the|our|my) )?(?!possible|needed|necessary|appropriate)\w+ $)"
    r"|^\W*(?:(?:so|and|but|ok|okay) )?(?:did|does|has|are|was|were|is|do (?:we|they|the|our|my|suppliers|customers))\b"
    rf"|{_W}[وف]?(?:هل|ليش|ليه|لماذا|كم|كام|وش|ايش|شو|ايه|ماذا|متي|امتي|مين|وين|فين|اين|اي (?:فرع|مورد|صنف|منتج|شهر|يوم)){_E}"
    # a condition holds the verb only when it stands right before it: "if costs change ...", «إذا نزل السعر ...»
    rf"|\bif\b(?= (?:\S+ ){{0,2}}$)|{_W}(?:اذا|لو)\s$)"
)
# a new order starts after these: "why did sales fall, and delete ..."
_NEW_ORDER = re.compile(rf"(?:[,;:]|\s[-–—&]|\b(?:and|then|so)|{_W}(?:ثم|و?بعدين|لذلك|لذا|عشان كذا|عشان كده))\s*$")
# somebody else did it: «المورد عدّل السعر»; «يا مدير عدّل السعر» is said to them
_SOMEONE = re.compile(rf"(?<!يا ){_W}[وف]?(?:ال)?(?:مورد|موردين|شركه|اداره|مدير|محاسب|منافس|سوق)\s$")
# «هل تحذف الفرع؟» asks for it; «هل تغير السعر؟» asks whether it changed
_WILL_YOU = re.compile(rf"{_W}هل ت(?:لغي|حذف|مسح|شيل|زيل|وافق|قدم)\s$")
# "how can we ..." asks for ideas when the aim is a result, and for a write when it is a field: "how do I change a price?"
_AIM = re.compile(
    rf"(?:fix|adjust|change)\b.*\b(?:{_GOALS})$|(?:raise|lower)\b.*\b(?:{_GOALS}|sales|profits?|waste)\b"
    r"|[وف]?(?:ارفع|اخفض|نزل)\s.*(?:مبيعات|ايراد|ربح|ارباح|تكلف|تكاليف|هدر)"
)
# «كيف ممكن نخفض التكلفة؟»: "how can we", not "can you"
_HOW_CAN_WE = re.compile(
    rf"({_W}[وف]?(?:كيف|ازاي|شلون))\s+{_WOULD_YOU}\s+(?=[ان](?:رفع|خفض|نزل)\s.{{0,40}}(?:مبيعات|ايراد|ربح|ارباح|تكلف|تكاليف|هدر))"
)
# "change the price to 12" gives the new value: an order, whatever stands before it
_NEW_VALUE = re.compile(r"[^.?!\n]{0,60}?\s(?:to|ل|الي)\s?\d")
# «ارفع» is never "he raised": it is part of a question only right after the question's word, «ليش ارفع الأسعار؟»
_COMMAND_ONLY = re.compile(r"[وف]?(?:ارفع|اخفض)\s")


def _asked_about(text: str, verb: re.Match[str]) -> bool:
    """The write verb stands in a question or a report about a change ("why did prices change?"), not in an order."""
    before = _SENTENCE.split(text[max(0, verb.start() - 200) : verb.start()])[-1]  # 200: a long message stays cheap
    found = list(_LEADS.finditer(before))
    leads = [lead.lastgroup for lead in found]
    if "how" in leads and _AIM.match(text[verb.start() : verb.end("what")]):
        return True  # "how can we lower our food costs?"
    if _SOMEONE.search(before):
        return True
    if _WILL_YOU.search(before + verb[0]):
        return False
    if not leads:  # «نزل سعر البن ولا طلع؟»: "it dropped" and "it happened" are no orders in a question
        return bool(re.match(r"(?:نزل|حدث)\s[^.!\n]*\?", text[verb.start() :]))
    if _COMMAND_ONLY.match(verb[0]) and found[-1].end() < len(before.rstrip()):
        return False
    if re.match(r"[وف]?(?:عدل|غير|change|set|raise|lower)\b", verb[0]) and _NEW_VALUE.match(text[verb.end() :]):
        return False
    return leads[-1] == "question" and not (_NEW_ORDER.search(before) or re.match(r"[وف](?!افق)", verb[0]))


def _is_write(text: str) -> bool:
    text = _HOW_CAN_WE.sub(r"\1 ", text)
    if any(p.search(text) for p in _ALWAYS_RE):
        return True
    return any(not _asked_about(text, m) for p in _EITHER_RE for m in p.finditer(text))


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
        if _is_write(text) if reason == "write" else any(p.search(text) for p in _COMPILED[reason]):
            return reason
    return None
