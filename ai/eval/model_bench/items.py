"""Which of the items in a result a question names: the words of the item's own name, or a common Arabic word for it.
Only narrows what is shown; an item the question does not name is never invented."""

from __future__ import annotations

import re

from agent.words import normalize

# common goods of a restaurant, in Arabic (normalized: ة -> ه, أ -> ا), and the English word their names carry
ARABIC = {
    "حليب": "milk", "لبن": "milk", "قهوه": "coffee", "بن": "beans", "زبده": "butter", "كوب": "cups", "اكواب": "cups",
    "سكر": "sugar", "دجاج": "chicken", "لحم": "meat", "خبز": "bread", "جبن": "cheese", "زيت": "oil", "رز": "rice",
    "ارز": "rice", "طماطم": "tomato", "بيض": "eggs", "شاي": "tea", "ماء": "water", "مويه": "water", "كريمه": "cream",
}  # fmt: skip
_NOT_ITEMS = set(
    "price prices cost costs stock stocks supplier suppliers item items sales charge charges charged"
    " cover risk run runs"
    " running out soon anything something everything within left enough low much many have has need needs more less"
    " now still going expensive cheaper dearer rise rose raise raised fall fell up down and the for any some our you"
    " with from that this than".split()
)


def _stem(word: str) -> str:
    if len(word) <= 3 or not word.endswith("s"):
        return word
    return word[:-2] if re.search(r"(?:ss|x|z|ch|sh|o)es$", word) else word[:-1]


def words(message: str, common: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """The question's words that can name an item, as stems; the Arabic ones by their English word. `common`: words
    that name no item (the reader's own, and the user's branch names)."""
    out = set()
    for w in re.findall(r"\w+", normalize(message)):
        bare = re.sub(r"^(?:وال|بال|فال|لل|ال|و)", "", w) if not w.isascii() else w
        word = ARABIC.get(bare) or ARABIC.get(w) or (w if w.isascii() and len(w) > 2 else None)
        if word and word not in _NOT_ITEMS and word not in common and not word.isdigit():
            out.add(_stem(word))
    return out


def named(asked: set[str], names: list[str]) -> list[int]:
    """The positions of the names that carry a word of the question; none when no name does."""
    return [i for i, name in enumerate(names) if asked & {_stem(w) for w in re.findall(r"[a-z]+", name.lower())}]
