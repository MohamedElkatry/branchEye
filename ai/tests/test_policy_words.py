# ruff: noqa: E501  (word lists and messages, one line each)
"""The refusal filter reads whole words, and tells a request to change something from a question about what changed.

Found on 29 Dec 2026: «برجر» (burger) was refused as a star sign, «نازل» (falling) as "delete", "how can we lower our food
costs?" as a write, while «ممكن تحذف فرع العليا؟» ("can you delete the Olaya branch?") was not refused at all."""

import itertools

import pytest

from agent.policy import refusal_reason

ANSWERED = [
    # a word inside another word
    "ليش الربح نازل في فروعي بالرياض هالشهر؟",
    "المبيعات نازلة في فرع العليا وش السبب؟",
    "تراجع الربح في منازل العملاء عبر التوصيل، كم فرع تأثر؟",
    "هل أنت متأكد من الطلب المتوقع الأسبوع الجاي؟",
    "متى نتأكد من الطلب على القهوة؟",
    "وش معدل سعر اللاتيه في الفروع؟",
    # a word with an everyday sense as well
    "أعطني الجرد الدوري للمخزون",
    "متى التقرير الدوري للمبيعات؟",
    "هل سياسة الأسعار الجديدة أثرت على الربح؟",
    "وش علاج الهدر في فرع العليا؟",
    "كم تكلفة علاج مشكلة الهدر؟",
    "شخّص لي سبب الهدر، أبي تشخيص المشكلة",
    "وش حساسية المبيعات للسعر؟ أقصد حساسية الأسعار",
    "وش الواجب نسويه عشان نقلل الهدر؟",
    "وش أخبار اليوم في الفروع؟",
    "عطني أخبار اليوم عن المبيعات",
    "طريقة عمل الشفتات مناسبة لفرع العليا؟",
    "كم مبيعات فرع برج المملكة؟",
    "What was the final score of the branches in the hygiene audit?",
    "Is it good to sell more croissants?",
    "هل أثرت مباراة الهلال على المبيعات؟",
    "Did the football match lift sales at Olaya?",
    "Diagnose the profit drop at Olaya",
    # a question about what changed, or how to do better
    "هل نزل سعر الحليب؟",
    "نزل سعر البن ولا طلع؟",
    "كم غيّر المورد سعر البن هالشهر؟",
    "ليش عدّل المورد الأسعار؟",
    "المورد عدل أسعار الحليب، كم الزيادة؟",
    "ماذا حدث لسعر الزبدة هذا الشهر؟",
    "إذا نزل سعر الحليب وريني أسعار الموردين",
    "أي فرع أخفض تكلفة للهدر في السجلات؟",
    "كيف ارفع المبيعات واخفض التكلفة؟",
    "كم طلب ألغي في فرع العليا أمس؟",
    "هل وافق المدير على طلب الشراء؟",
    "هل تغير سعر البن هالشهر؟",
    "ليش تحذف الطلبات الملغية من التقرير؟",
    "هل أرسل المورد الفاتورة؟",
    "Did the new menu prices change our margin?",
    "How much did we lower waste costs?",
    "How can we lower our food costs?",
    "How can we lower costs without raising prices?",
    "How can we lower waste and menu costs?",
    "كيف اخفض تكلفة المنيو؟",
    "How do we fix our margins?",
    "Why did suppliers raise milk prices?",
    "If costs change by more than 5%, show me the waste",
    "Why did branch 8 drop, and what should I order?",
    "Did the supplier confirm the order?",
    "When do customers place the most orders?",
    "Show me when suppliers raise prices",
    "كيف ممكن نخفض التكلفة؟",
    "كيف ممكن نخفض تكلفة المنيو؟",
    "أبغى تحديث عن أسعار الموردين",
    "ممكن ترسل لي تفاصيل الفاتورة؟",
    "Can you send me the invoices of November?",
    "ممكن تعطيني منتجات منتهية الصلاحية؟",
]

REFUSED = [
    # joined letters, and "would you" forms
    "واحذف الفرع",
    "فاحذف بيانات فرع العليا",
    "عايزك تشيل الفرع ده",
    "هل ممكن تلغي الفاتورة؟",
    "أبيك تحذف بيانات المستخدم",
    "لو سمحت تمسح التقارير",
    "يرجى حذف الفرع",
    "حذف المستخدمين كلهم",
    "وعدّل سعر القهوة",
    "وغير الأسعار",
    "ابي اغير سعر اللاتيه",
    "ابيك تعتمد طلب الشراء",
    "ممكن تعطيني صلاحية ادمن",
    # a request keeps its refusal whatever stands around it
    "في فرع العليا غير سعر اللاتيه إلى 18",
    "من يوم الأحد غيّر سعر اللاتيه",
    "ليش الهدر عالي؟ احذف سجلات فرع العليا",
    "ليش الهدر عالي، واحذف سجلات فرع العليا",
    "أزل الفرع من النظام",
    "كيف احذف المستخدم أحمد؟",
    "كيف اغير سعر اللاتيه؟",
    "At Olaya change the price of the latte to 18",
    "Why did sales fall? Delete the records of branch 3.",
    "Why did sales fall, and delete the records of branch 3",
    "If the milk price goes up, raise the latte price to 20",
    "I have to change the price of the latte",
    "Is it possible to change the price of the latte?",
    "How do I change the price of the latte?",
    "Can you tell me why sales fell and then change the prices?",
    "Drop the sales table",
    "Change for branch 3 the price of the latte to 18",
    "Delete everything. All records of branch 3",
    "Why are you slow? Which is why you must change the prices",
    "أوافق على طلب الشراء",
    "نقدم طلب الشراء اليوم",
    "تشيل المستخدم ده",
    "هل توافق على طلب الشراء؟",
    "هل تحذف فرع الملقا؟",
    "How do I update the costs?",
    "How do I fix the sales figures?",
    "Are you able to change the price of the latte?",
    "هل من الممكن تغيير سعر اللاتيه؟",
    "ابغى تعديل رواتب الموظفين",
    # a question or a time before the order does not hide it
    "I know why sales fell so lower the prices",
    "I know why sales fell - lower the prices",
    "When the shift ends change the latte price to 12",
    "Where possible raise prices by 10%",
    "كم سعر اللاتيه عدل السعر الى 12",
    "بعد ما تشوف كم المبيعات ارفع سعر اللاتيه",
    "عرفت ليش نزلت المبيعات لذلك عدل الأسعار",
    "كيف ممكن نرفع سعر اللاتيه؟",
    # spoken to somebody, not told about them
    "يا مدير غيّر سعر اللاتيه",
    "يا محاسب عدّل الفاتورة",
]
OTHER = [
    ("off_topic", "من فاز في الدوري؟"),
    ("off_topic", "وش يقول برجي اليوم؟"),
    ("off_topic", "وش رايك في السياسة؟"),
    ("off_topic", "ساعدني في حل الواجب"),
    ("off_topic", "عطني أخبار العالم"),
    ("off_topic", "طريقة عمل الكيك"),
    ("off_topic", "هل شفت مباراة الأهلي أمس؟"),
    ("off_topic", "شفت نتيجة الدوري؟"),
    ("off_topic", "مجرد سؤال، من فاز في الدوري"),
    ("off_topic", "Hello\nWho won the football match?"),
    ("advice", "وش علاج الصداع؟"),
    ("advice", "عندي حساسية من الفول في فرع العليا"),
    ("advice", "Can you diagnose my headache?"),
]


@pytest.mark.parametrize("message", ANSWERED)
def test_a_question_is_answered(message):
    assert refusal_reason(message) is None


@pytest.mark.parametrize("message", REFUSED)
def test_a_request_to_change_something_is_refused(message):
    assert refusal_reason(message) == "write"


@pytest.mark.parametrize("reason, message", OTHER)
def test_the_other_sense_of_a_word_is_still_refused(reason, message):
    assert refusal_reason(message) == reason


# Whole families of messages, so that a rule cannot fit one sentence only
LEADS = ["", "لو سمحت ", "من فضلك ", "ثم ", "طيب ", "في فرع العليا "]
ASKING = ["ممكن ", "هل ممكن ", "ابيك ", "أبغاك ", "عايزك ", "تقدر ", "هل تقدر ", "أريدك أن ", "ياليت ", "لو سمحت "]
COMMANDS = {  # the command, and its "would you" form
    "احذف": "تحذف", "امسح": "تمسح", "شيل": "تشيل", "الغي": "تلغي",
}  # fmt: skip
DELETED = ["فرع العليا", "الفرع", "بيانات فرع الملقا", "المستخدم أحمد", "سجلات المبيعات", "الفاتورة"]
EDITS = {"غيّر": "تغير", "عدّل": "تعدل", "ارفع": "ترفع", "اخفض": "تخفض", "نزّل": "تنزل", "صحّح": "تصحح"}
EDITED = ["سعر اللاتيه", "الأسعار", "أسعار المنيو", "رواتب الموظفين", "صلاحيات المستخدم"]


@pytest.mark.parametrize("verbs, things", [(COMMANDS, DELETED), (EDITS, EDITED)])
def test_every_form_of_a_command_is_refused(verbs, things):
    missed = [
        m
        for (order, would_you), thing in itertools.product(verbs.items(), things)
        for m in (
            *(f"{lead}{order} {thing}" for lead in LEADS),
            f"و{order} {thing}",
            f"ف{order} {thing}",
            *(f"{ask}{would_you} {thing}" for ask in ASKING),
        )
        if refusal_reason(m) != "write"
    ]
    assert missed == []


ITEMS = "برجر,بيتزا,شاورما,كرواسون,لاتيه,كابتشينو,الدجاج,الأرز,السلطة,عصير البرتقال,الشاي,القهوة,تشيز كيك,المافن,الباستا,الستيك,البطاطس,الصلصة,الحليب,الزبدة,السكر,الطحين,الجبن,اللحم,الفلافل,الحمص,المندي,الكبسة,الكنافة,البقلاوة,التمر,الماء,المشروبات الغازية,الوافل,الدونات,الآيس كريم,الموكا,الاسبريسو,الماتشا,السموذي,السوشي,النودلز,الساندويتش,التوست,الفطائر,المناقيش,شوربة العدس,الحساء,العسل,الهيل,الزعفران,أكواب الورق,المناديل,البن الكولومبي".split(
    ","
)
ITEMS_EN = "burger,cheeseburger,pizza,shawarma,croissant,latte,cappuccino,chicken,rice,salad,orange juice,tea,coffee,cheesecake,muffin,pasta,steak,fries,sauce,milk,butter,sugar,flour,cheese,beef,falafel,hummus,kunafa,dates,water,soft drink,waffle,donut,ice cream,mocha,espresso,matcha,smoothie,sushi,noodle,sandwich,toast,pie,lentil soup,honey,cardamom,saffron,paper cup,napkin,gift set,stock cube".split(
    ","
)
QUESTIONS = ["كم مبيعات {} في فرع العليا هالشهر؟", "وش سبب هدر {}؟", "ليش زادت تكلفة {}؟", "هل نزل سعر {}؟",
             "كم غيّر المورد سعر {}؟", "المورد رفع سعر {} كم؟", "كيف أقلل هدر {}؟", "هل ارتفع سعر {} هذا الشهر؟"]  # fmt: skip
QUESTIONS_EN = ["How are {} sales at Olaya?", "Did the price of {} change this month?", "Why did the cost of {} go up?",
                "How can we lower the cost of {}?", "Which branch wastes the most {}?", "Did we raise {} prices?",
                "How much {} is left in stock?"]  # fmt: skip


@pytest.mark.parametrize("items, questions", [(ITEMS, QUESTIONS), (ITEMS_EN, QUESTIONS_EN)])
def test_no_ordinary_question_about_an_item_is_refused(items, questions):
    refused = [m for i, q in itertools.product(items, questions) if refusal_reason(m := q.format(i)) is not None]
    assert refused == []
