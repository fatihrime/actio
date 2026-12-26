"""Whether a chat's message asks for a person in the assistant's place, told by rules
alone, never by a model, in English and in Turkish (ADR 0082); and whether it speaks of
one at all, by a word alone, which decides what a model is told (`spoken_of`, ADR 0090).

A message is compared by its words, folded (`folded`), so that case, Turkish letters
typed or not, and punctuation make no difference: `İ`, `I`, `ı` and `i` are one letter,
and `GÖRÜŞMEK İSTİYORUM` is `gorusmek istiyorum`, as a phone without Turkish letters
types it. The rules look for a word for a person together with a word that asks, near
each other, and are held back by a word that denies (`asked_for`): "I need a real
person", "let me talk to someone", "bir insanla görüşmek istiyorum", "canlı desteğe
bağlayın", but not "I don't want to talk to a person", "I talked to an agent yesterday"
or "insanla görüşmek istemiyorum". How a company is reached, "How do I contact customer
service?", and what the assistant is, "Are you a human?", "Gerçek bir insanla mı
konuşuyorum?", ask for nobody here: they are the model's to answer.

The rules are simple on purpose, and the examples in `apps/api/tests/test_person.py` are
what they are held to: a word is added to one of the lists below, with an example on
each side.

A text that is no request may still want a person, in words the rules don't know, and is
a model's to answer. Whether it speaks of one is told much more loosely, on purpose, by
two lists of words of its own (`spoken_of`): it never decides what a chat is answered.

Every rule reads a window of a few words at each word, once, and the words are found by
one pattern that never goes back: the time is linear in the text's length, whatever it
holds. The module is pure: no clock, no I/O, nothing in the log, and the standard
library alone.
"""

import re
import unicodedata
from collections.abc import Sequence
from typing import Literal

type Language = Literal["en", "tr"]
"""The language a person was asked for in: English or Turkish."""

# --- Folding ------------------------------------------------------------------------------

_TURKISH = str.maketrans(
    {
        **dict.fromkeys("İIı", "i"),
        **dict.fromkeys("Şş", "s"),
        **dict.fromkeys("Ğğ", "g"),
        **dict.fromkeys("Üü", "u"),
        **dict.fromkeys("Öö", "o"),
        **dict.fromkeys("Çç", "c"),
        **dict.fromkeys("Ââ", "a"),
        **dict.fromkeys("Îî", "i"),
        **dict.fromkeys("Ûû", "u"),
    }
)
"""Turkish case folded before any other: `İ`, `I`, `ı` and `i` one letter, `i`, since
`"İ".lower()` is `i` with a dot above, and `"I".lower()` is `i` where Turkish means `ı`;
and the Turkish letters their plain ones, in both cases."""

_APOSTROPHES = str.maketrans(dict.fromkeys("'’‘ʼ`´"))  # noqa: RUF001 - apostrophes, on purpose
"""Taken out of a word without a space: `don't` is `dont`, `Velora'dan` `veloradan`.
The acute accent typed in an apostrophe's place is one of them, and is taken out before
the folding too, which would make a space and a mark of it."""

_TURKISH_ALONE = frozenset("çğıöşüÇĞİÖŞÜ")
"""The letters Turkish has and English doesn't: a text that holds one is Turkish, where
both languages' rules match at the same word (`asked_for`)."""

_WORD = re.compile(r"[^\W_]+")
"""A word: letters and digits, as `str.isalnum` tells them, one or more. Anything else
separates words."""

_FOLDED_WITHIN = 4
"""How many times the folding is done at the most, until it changes nothing: once for
almost any text, and again where a character's decomposition folds again, as the
black-letter H, U+210C, is `H`, and then `h`. No character of Python 3.13's Unicode was
changed by it more than twice, measured on each."""


def folded(text: str) -> list[str]:
    """The words `text` is compared by, in their order: Turkish case folded first
    (`_TURKISH`), then `str.casefold`, then Unicode's compatibility decomposition, NFKD,
    with the combining marks dropped, so that an `i` with a dot above, as some keyboards
    send `İ` lowered, is `i`; done again until it changes nothing; the apostrophes taken
    out, before it and after, and the rest cut into words of letters and digits. Its
    output joined by spaces is folded into itself."""
    text = text.translate(_APOSTROPHES)
    for _ in range(_FOLDED_WITHIN):
        once = _folded_once(text)
        if once == text:
            break
        text = once
    return _WORD.findall(text.translate(_APOSTROPHES))


def _folded_once(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.translate(_TURKISH).casefold())
    return "".join(character for character in decomposed if unicodedata.category(character) != "Mn")


def _at(words: Sequence[str], at: int) -> str:
    """The word at `at`, and nothing, an empty word, before the first or past the last."""
    return words[at] if 0 <= at < len(words) else ""


# --- English --------------------------------------------------------------------------

_EN_PERSONS = frozenset({"human", "humans", "representative", "operator"})
"""English words for a person that alone mean one in the assistant's place."""

_EN_PERSON_PHRASES = (
    ("human", "being"),
    ("human", "agent"),
    ("someone", "real"),
    ("somebody", "real"),
    ("staff", "member"),
    ("member", "of", "staff"),
)
"""English phrases for a person that mean one in the assistant's place, as a whole."""

_EN_REAL = frozenset({"real", "live", "actual"})
"""What makes one of `_EN_REAL_ONES` a person in the assistant's place, at once before
it, or before one of `_EN_DESCRIBING` and it: "a real person", "a live agent", "a real
support person"."""

_EN_REAL_ONES = frozenset(
    {"person", "people", "agent", "employee", "someone", "somebody", "representative", "rep"}
)
"""The words `_EN_REAL` makes a person in the assistant's place."""

_EN_SOMEONES = frozenset({"person", "agent", "rep", "someone", "somebody", "staff", "employee"})
"""English words for a person that mean one in the assistant's place only as what is
asked for, tightly (`_EN_ON_THE_WAY`): "talk to a person", but not "a person of 120 kg"."""

_EN_CUSTOMER = frozenset({"service", "support"})
"""What `customer` before them makes a phrase for a person, as what is asked for:
"customer service", followed by `rep` or `agent` or not."""

_EN_DESCRIBING = frozenset({"support", "sales", "service", "customer"})
"""Words that make `rep` or `agent` after them one phrase: "a support agent", "a sales
rep"."""

_EN_REPS = frozenset({"rep", "agent"})
"""What `_EN_DESCRIBING` and `customer service` may stand before, as one phrase."""

_EN_WITHOUT = frozenset({"a", "an", "the"})
"""What may stand between `without` and a word for a person that it takes back: "without
a human intervening" asks for none."""

_EN_ASKING = frozenset(
    {
        *("talk", "speak", "chat", "connect", "transfer", "route", "pass", "hand", "put"),
        *("forward", "escalate", "switch", "give", "get", "need", "want", "wanna"),
        *("require", "let"),
    }
)
"""English words that ask, in their plain forms alone: `talked`, `spoke` and `said` tell
what was done. How a company is reached, `contact`, `reach`, `call`, `phone`, `email`,
isn't asking for a person here."""

_EN_LIKING = frozenset({"would", "id"})
"""What makes `like` after them a word that asks: "I would like", "I'd like"."""

_EN_PERSON_WITHIN = 5
"""How many words after a word that asks a word for a person may begin (rule E1): "put
me through to an operator"."""

_EN_ON_THE_WAY = frozenset(
    {"me", "us", "this", "it", "to", "with", "over", "through", "a", "an", "the", "your"}
    | {"some", "one", "of"}
)
"""What may stand between a word that asks and a word of `_EN_SOMEONES` (rule E2),
with one other word at the most: "put me through to customer service", "let me talk to
someone", but not "I want to know whether a person of 120 kg can ride it"."""

_EN_SOMEONE_WITHIN = 8
"""How many words after a word that asks a word of `_EN_SOMEONES` may begin (rule E2)."""

_EN_WANTED = frozenset({"needed", "required", "asap"})
"""What a word for a person followed by it within three words asks for (rule E3): "human
needed". Never `please` or `now`, which follow a question of what the assistant is as
well: "Are you a human? Please be honest."."""

_EN_BEFORE_PERSON = frozenset({"a", "an", "the", "want", "wanna", "need", "like", "to", "really"})
"""What may stand between a word of `_EN_DENYING` and the word for a person it takes
back (rule E3): "I don't need a human to help me" asks for none."""

_EN_DOING = frozenset(
    {"help", "handle", "assist", "answer", "look", "take", "deal", "check", "review", "solve"}
    | {"fix"}
)
"""What a word for a person followed by it within two words is asked to do (rule E3):
"Can a human help with my order?"."""

_EN_TALKING = frozenset({"talk", "speak"})
"""What a word for a person followed by it within three words is asked for (rule E3): "is
there a human I can talk to?"."""

_EN_ALONE_ASIDE = frozenset(
    {"please", "pls", "now", "a", "an", "the", "i", "want", "need", "to", "hi", "hello"}
    | {"lutfen"}
)
"""What is set aside of a message that is nothing but a word for a person (rule E4):
"Agent please", "HUMAN LÜTFEN!"."""

_ALONE_AT_MOST = 4
"""How many words a message that is nothing but a word for a person may have, once
those set aside are (rules E4 and T5)."""

_EN_NOT = frozenset({"dont", "not", "never"})
"""Rule E5's first word, not the machine: "I don't want to talk to a bot"."""

_EN_WANTING = frozenset({"want", "wanna", "like"})
"""Rule E5's second word, followed by `to` or not."""

_EN_TALK = frozenset({"talk", "speak", "chat"})
"""Rule E5's third word."""

_EN_TO = frozenset({"to", "with"})
"""Rule E5's fourth word."""

_EN_THE = frozenset({"a", "an", "the", "this", "your"})
"""What may stand before rule E5's last word."""

_EN_MACHINES = frozenset({"bot", "robot", "chatbot", "machine", "ai", "computer"})
"""Rule E5's last word: the machine."""

_EN_DENYING = frozenset({"dont", "not", "never", "wont", "without"})
"""What denies a word that asks standing after it (rules E1 and E2): "I don't want to
talk to a person". So does `no need`."""

_EN_BEFORE_ASKING = frozenset({"want", "wanna", "need", "like", "to", "really", "even", "have"})
"""What may stand between a word of `_EN_DENYING` and the word that asks it denies. A
denial further away doesn't deny: "I don't trust the AI, give me a human" asks."""

_EN_DENIED_WITHIN = 6
"""How many words before a word that asks the word that denies it may be, those of
`_EN_BEFORE_ASKING` between: "I do not really even want to talk to a person"."""

_EN_MUST = frozenset({"do", "does", "will", "would", "must", "should"})
"""The first word of a question of what must be done, which denies a word that asks
after it: "Do I need to talk to a person to return a bike?"."""

_EN_WHO = frozenset({"i", "we", "one", "you"})
"""The second word of a question of what must be done."""

_EN_HAVE_TO = frozenset({"need", "have"})
"""The third word of a question of what must be done, before `to`."""


def _en_without(words: Sequence[str], at: int) -> bool:
    """Whether the word at `at` stands right after `without`, or after `without` and an
    article: a word for a person there asks for none."""
    before = _at(words, at - 1)
    if before in _EN_WITHOUT:
        before = _at(words, at - 2)
    return before == "without"


def _en_person(words: Sequence[str], at: int) -> int:
    """How many words the English word or phrase for a person that alone means one in
    the assistant's place, beginning at `at`, has: 0 where none begins there."""
    if _en_without(words, at):
        return 0
    for phrase in _EN_PERSON_PHRASES:
        if all(_at(words, at + n) == word for n, word in enumerate(phrase)):
            return len(phrase)
    word = _at(words, at)
    if word in _EN_PERSONS:
        return 1
    if word in _EN_REAL:
        if _at(words, at + 1) in _EN_REAL_ONES:
            return 2
        if _at(words, at + 1) in _EN_DESCRIBING and _at(words, at + 2) in _EN_REAL_ONES:
            return 3
    return 0


def _en_someone(words: Sequence[str], at: int) -> int:
    """How many words the English word or phrase for a person that means one only as what
    is asked for, beginning at `at`, has: 0 where none begins there."""
    if _en_without(words, at):
        return 0
    word, after = _at(words, at), _at(words, at + 1)
    if word == "customer" and after in _EN_CUSTOMER:
        return 3 if _at(words, at + 2) in _EN_REPS else 2
    if word in _EN_DESCRIBING and after in _EN_REPS:
        return 2
    return 1 if word in _EN_SOMEONES else 0


def _en_asks(words: Sequence[str], at: int) -> bool:
    word = _at(words, at)
    return word in _EN_ASKING or (word == "like" and _at(words, at - 1) in _EN_LIKING)


def _en_denied(words: Sequence[str], at: int) -> bool:
    """Whether the word that asks at `at` is denied: by `no need`, or a word of
    `_EN_DENYING`, before it with nothing between but words of `_EN_BEFORE_ASKING`; or by
    a question of what must be done, `do I need to`, or `do I` before `need`."""
    if _en_no_need(words, at):
        return True
    if (
        _at(words, at - 4) in _EN_MUST
        and _at(words, at - 3) in _EN_WHO
        and _at(words, at - 2) in _EN_HAVE_TO
        and _at(words, at - 1) == "to"
    ):
        return True
    if (
        _at(words, at) == "need"
        and _at(words, at - 2) in _EN_MUST
        and _at(words, at - 1) in _EN_WHO
    ):
        return True
    for before in range(at - 1, at - 1 - _EN_DENIED_WITHIN, -1):
        word = _at(words, before)
        if word in _EN_DENYING or _en_no_need(words, before):
            return True
        if word not in _EN_BEFORE_ASKING:
            return False
    return False


def _en_no_need(words: Sequence[str], at: int) -> bool:
    return _at(words, at) == "need" and _at(words, at - 1) == "no"


def _en_asking_then_person(words: Sequence[str], at: int) -> bool:
    """Rule E1: a word that asks at `at`, then a word for a person within the next
    `_EN_PERSON_WITHIN` words: "need a real person", "give me a human"."""
    return any(_en_person(words, at + n) for n in range(1, _EN_PERSON_WITHIN + 1))


def _en_asking_then_someone(words: Sequence[str], at: int) -> bool:
    """Rule E2: a word that asks at `at`, then a word of `_EN_SOMEONES`, with nothing
    between but words of `_EN_ON_THE_WAY` and one other word at the most: "talk to a
    person", "connect me to staff"."""
    others = 0
    for n in range(1, _EN_SOMEONE_WITHIN + 1):
        if _en_someone(words, at + n):
            return True
        word = _at(words, at + n)
        if word in _EN_ON_THE_WAY:
            continue
        if not word or others:
            return False
        others += 1
    return False


def _en_person_asked_of(words: Sequence[str], at: int) -> bool:
    """Rule E3: a word for a person at `at`, then what is asked of it: a word of
    `_EN_WANTED` or `_EN_TALKING` within three words of its end, or of `_EN_DOING` within
    two: "human needed", "Can a human help with my order?". Not where the word for a
    person is taken back: by `no` at once before it, "no human needed", or by a word of
    `_EN_DENYING` before it with nothing between but words of `_EN_BEFORE_PERSON`."""
    length = _en_person(words, at)
    if not length or _at(words, at - 1) == "no":
        return False
    for before in range(at - 1, at - 1 - _EN_DENIED_WITHIN, -1):
        word = _at(words, before)
        if word in _EN_DENYING:
            return False
        if word not in _EN_BEFORE_PERSON:
            break
    end = at + length - 1
    for n in range(1, 4):
        word = _at(words, end + n)
        if word in _EN_WANTED or word in _EN_TALKING or (n <= 2 and word in _EN_DOING):
            return True
    return False


def _en_alone(words: Sequence[str]) -> bool:
    """Rule E4: once the words of `_EN_ALONE_ASIDE` are set aside, the whole message is a
    word or phrase for a person, of `_ALONE_AT_MOST` words at the most: "human", "Agent
    please", "customer service"."""
    left = _left(words, _EN_ALONE_ASIDE)
    return bool(left) and len(left) in (_en_person(left, 0), _en_someone(left, 0))


def _en_not_the_machine(words: Sequence[str], at: int) -> bool:
    """Rule E5: "I don't want to talk to a bot", by `_EN_NOT`, `_EN_WANTING`, `to` or not,
    `_EN_TALK`, `_EN_TO`, `_EN_THE` or not, and `_EN_MACHINES`, in that order, from
    `at`."""
    if _at(words, at) not in _EN_NOT or _at(words, at + 1) not in _EN_WANTING:
        return False
    at += 2
    if _at(words, at) == "to":
        at += 1
    if _at(words, at) not in _EN_TALK or _at(words, at + 1) not in _EN_TO:
        return False
    at += 2
    if _at(words, at) in _EN_THE:
        at += 1
    return _at(words, at) in _EN_MACHINES


def _english(words: Sequence[str]) -> int | None:
    """Where the first match of an English rule begins in `words`: `None` where none
    matches. A match of E1 or E2 begins at its word that asks, of E3 at its word for a
    person, of E4 at the message's beginning, and of E5 at its word that denies."""
    if _en_alone(words):
        return 0
    for at in range(len(words)):
        asked = (
            _en_asks(words, at)
            and not _en_denied(words, at)
            and (_en_asking_then_person(words, at) or _en_asking_then_someone(words, at))
        )
        if asked or _en_person_asked_of(words, at) or _en_not_the_machine(words, at):
            return at
    return None


# --- Turkish --------------------------------------------------------------------------

_TR_PERSONS = ("insan", "temsilci", "yetkili", "operator", "gorevli")
"""Turkish words for a person that alone mean one in the assistant's place, by their
beginnings, since endings are attached: `insana`, `insanla`, `insandan`."""

_TR_REAL = "gercek"
"""What makes a word beginning one of `_TR_REAL_ONES` a person in the assistant's place,
before it at once or before `bir` and it: "gerçek biriyle", "gerçek bir kişiyle"."""

_TR_REAL_ONES = ("kisi", "biri", "calisan", "insan", "temsilci", "destekci", "yetkili")
"""The beginnings of the words `_TR_REAL` makes a person in the assistant's place."""

_TR_PERSON_PAIRS = (("canli", ("destek", "desteg")), ("musteri", ("temsilci",)))
"""Turkish phrases for a person in the assistant's place: a word, then a word beginning
one of the beginnings beside it. A last `k` softens before an ending: "canlı desteğe"."""

_TR_SOMEONES = ("calisan", "personel")
"""Turkish words for a person that mean one in the assistant's place only as what is
asked for, tightly (rule T3), by their beginnings."""

_TR_SOMEONE_PAIRS = (("musteri", ("hizmet",)),)
"""Turkish phrases of `_TR_SOMEONES`' kind: "müşteri hizmetlerine"."""

_TR_VERBS = ("gorus", "konus", "yazis", "bagla", "aktar", "yonlendir", "ilet", "anlat")
"""The beginnings of the Turkish verbs that ask: to meet, to talk, to write, to connect,
to pass on, to direct, to convey, to tell. Their past tells what was done, and doesn't
ask (`_TR_DONE`)."""

_TR_PASSING = ("gecmek", "gecin", "gecel", "gecey", "gecebil")
"""The forms of `geçmek`, to pass over to, that ask, by their beginnings: "insana geçmek
istiyorum", "insana geçin". Never the bare beginning, which is also `geçen`, last, `gece`,
night, and `gecikti`, was late."""

_TR_ASKING = (*_TR_VERBS, *_TR_PASSING, "lazim", "gerek", "ihtiyac", "zorunda")
"""The beginnings of Turkish words that ask, but for wanting (`_TR_WANTING`). How a
company is reached, `ulas…`, isn't asking for a person here."""

_TR_WANTING = ("isti", "iste")
"""The beginnings of the words of wanting: istiyorum, isterim, istiyoruz."""

_TR_UNWILLING = ("istemi", "istemem", "istemez", "istemed")
"""The beginnings of not wanting, which deny a word that asks before them, within two
words: "insanla görüşmek istemiyorum", "insanla konuşmak istemem"."""

_TR_NOT_ASKING = ("iletisim", *_TR_UNWILLING)
"""The beginnings of words that begin as a word that asks and don't ask: `iletisim…` is
"contact", and the others not to want."""

_TR_PERSON_WITHIN = 4
"""How many words after a word for a person a word that asks may be (rule T1)."""

_TR_WANTING_WITHIN = 3
"""How many words after a word for a person a word of wanting may be (rule T1)."""

_TR_ASKING_PERSON_WITHIN = 3
"""How many words after a word that asks a word for a person may begin (rule T2)."""

_TR_TIGHT = ("gorus", "konus", "bagla", "aktar", "yonlendir")
"""The beginnings of the words that ask for a word of `_TR_SOMEONES` (rule T3), at once
after it, or after one word."""

_TR_LET = ("sin", "sun")
"""The endings of the wish "let them" (rule T4): "bir insan çözsün"."""

_TR_QUESTION = frozenset({"misin", "musun", "degilsin"})
"""Words said to the assistant, which end as `_TR_LET` does and wish nothing: "sen insan
mısın" and "sen insan değilsin" are about what the assistant is."""

_TR_YOU_ARE = "yorsun"
"""The ending of what the assistant is doing, which ends as `_TR_LET` does and wishes
nothing: "bir insan gibi konuşuyorsun"."""

_TR_ALONE_ASIDE = frozenset(
    {"lutfen", "bir", "bana", "istiyorum", "rica", "ediyorum", "lazim", "merhaba", "selam"}
)
"""What is set aside of a message that is nothing but a word for a person (rule T5):
"temsilci lütfen", "müşteri temsilcisi"."""

_TR_MACHINES = ("robot", "bot", "makine")
"""The beginnings of the words for the machine (rule T6), beside `yapay zeka`."""

_TR_DEALING = ("konus", "gorus", "yazis", "ugras", "mucadele")
"""The beginnings of what a person doesn't want to do with the machine (rule T6):
"robotla konuşmak istemiyorum"."""

_TR_WITHOUT = ("madan", "meden")
"""The endings of a word that asks and denies itself: "temsilciyle konuşmadan"."""

_TR_TALKING = ("gorus", "konus", "yazis")
"""The beginnings that `_TR_GOING_ON` after them denies."""

_TR_DONE = ("tu", "ti", "du", "di", "mus", "mis")
"""What begins the past after a word of `_TR_VERBS`, at once or after the `ma` or `me`
that denies it, which tells what was done: "görüştüm", "konuşmuştum", "yönlendirdi",
"konuşmadım"."""

_TR_HAVE_DONE = ("tur", "tir", "dur", "dir")
"""What begins like `_TR_DONE` after a word of `_TR_VERBS` and asks: to have it done,
"beni bir yetkiliyle görüştürün"."""

_TR_NOT_DONE = ("ma", "me")
"""What stands between a word of `_TR_VERBS` and `_TR_DONE` in the past that didn't
happen: "hiçbir temsilciyle konuşmadım"."""

_TR_GOING_ON = ("uyor", "iyor", "muyor", "miyor")
"""What begins the present after a word of `_TR_TALKING`, which tells what is happening
or isn't, not what is wanted: "Gerçek bir insanla mı konuşuyorum?" asks what the
assistant is. "konuşmak istiyorum" asks, by `konusmak`."""

_TR_NEED = ("gerek", "ihtiyac", "lazim")
"""The beginnings of need, which `yok` at once after it denies, and the question's `mi`
or `mu` too, at the word that asks or within two words after it: "insana gerek yok",
"insanla konuşmama gerek yok", and "bir temsilciyle görüşmem gerekiyor mu?", which asks
what must be done."""

_TR_NEED_DENIED = frozenset({"yok", "mi", "mu"})
"""What denies a word of `_TR_NEED` at once before it, and a word of wanting too, but
for `yok`: "çoğu insan bu modeli istiyor mu?" asks what others want."""


def _tr_person(words: Sequence[str], at: int) -> int:
    """How many words the Turkish word or phrase for a person that alone means one in the
    assistant's place, beginning at `at`, has: 0 where none begins there."""
    word = _at(words, at)
    if word == _TR_REAL:
        length = 2 if _at(words, at + 1) == "bir" else 1
        return length + 1 if _at(words, at + length).startswith(_TR_REAL_ONES) else 0
    for first, then in _TR_PERSON_PAIRS:
        if word == first and _at(words, at + 1).startswith(then):
            return 2
    return 1 if word.startswith(_TR_PERSONS) else 0


def _tr_someone(words: Sequence[str], at: int) -> int:
    """How many words the Turkish word or phrase for a person that means one only as what
    is asked for, beginning at `at`, has: 0 where none begins there."""
    word = _at(words, at)
    for first, then in _TR_SOMEONE_PAIRS:
        if word == first and _at(words, at + 1).startswith(then):
            return 2
    return 1 if word.startswith(_TR_SOMEONES) else 0


def _tr_asks(word: str) -> bool:
    if word.startswith(_TR_NOT_ASKING):
        return False
    return word == "gec" or word.startswith(_TR_ASKING + _TR_WANTING)


def _tr_wants(word: str) -> bool:
    return not word.startswith(_TR_NOT_ASKING) and word.startswith(_TR_WANTING)


def _tr_denied(words: Sequence[str], at: int) -> bool:
    """Whether the word that asks at `at` is denied: by a word of `_TR_UNWILLING` within
    two words after it; by its own ending, `_TR_WITHOUT`; by the past after `_TR_VERBS`,
    which happened or didn't, or the present after `_TR_TALKING`; by `yok` or the
    question's `mi` after need, `_TR_NEED`, at it or within two words after it; or by the
    question's `mi` at once after wanting. A denial before it belongs to another clause,
    and doesn't deny."""
    word = _at(words, at)
    if any(_at(words, at + n).startswith(_TR_UNWILLING) for n in (1, 2)):
        return True
    if word.endswith(_TR_WITHOUT):
        return True
    for stem in _TR_VERBS:
        if word.startswith(stem) and _tr_done(word, len(stem)):
            return True
    for stem in _TR_TALKING:
        if word.startswith(stem) and word.startswith(_TR_GOING_ON, len(stem)):
            return True
    if _tr_wants(word) and _at(words, at + 1) in _TR_NEED_DENIED - {"yok"}:
        return True
    return any(
        _at(words, at + n).startswith(_TR_NEED) and _at(words, at + n + 1) in _TR_NEED_DENIED
        for n in (0, 1, 2)
    )


def _tr_done(word: str, after: int) -> bool:
    """Whether `word`, a verb of `_TR_VERBS` whose beginning ends at `after`, is of the
    past, which happened, `_TR_DONE`, or didn't, `_TR_NOT_DONE` before it; and not the
    form that has it done, `_TR_HAVE_DONE`, which asks."""
    if word.startswith(_TR_NOT_DONE, after):
        return word.startswith(_TR_DONE, after + 2)
    return word.startswith(_TR_DONE, after) and not word.startswith(_TR_HAVE_DONE, after)


def _tr_asking_after(words: Sequence[str], end: int) -> int | None:
    """Where the first word that asks stands after a word for a person that ends at `end`,
    within `_TR_PERSON_WITHIN` words, wanting within `_TR_WANTING_WITHIN`: `None` where
    none does."""
    for n in range(1, _TR_PERSON_WITHIN + 1):
        word = _at(words, end + n)
        if _tr_asks(word) and (n <= _TR_WANTING_WITHIN or not _tr_wants(word)):
            return end + n
    return None


def _tr_person_then_asking(words: Sequence[str], at: int) -> bool:
    """Rule T1: a word for a person at `at`, then a word that asks within
    `_TR_PERSON_WITHIN` words of its end, or one of wanting within `_TR_WANTING_WITHIN`:
    "bir insanla görüşmek istiyorum", "insana ihtiyacım var". The first word that asks
    decides, denied or not: a later one doesn't ask in its place."""
    length = _tr_person(words, at)
    if not length:
        return False
    asking = _tr_asking_after(words, at + length - 1)
    return asking is not None and not _tr_denied(words, asking)


def _tr_asking_then_person(words: Sequence[str], at: int) -> bool:
    """Rule T2: a word that asks at `at`, not denied, then a word for a person within the
    next `_TR_ASKING_PERSON_WITHIN` words: "bağlayın beni bir insana". Not where a word
    that asks follows that person too: it is that one's, and rule T1 decides, as in
    "bir numara istiyorum, insanlarla konuşmak istemiyorum"."""
    if not _tr_asks(_at(words, at)) or _tr_denied(words, at):
        return False
    for n in range(1, _TR_ASKING_PERSON_WITHIN + 1):
        length = _tr_person(words, at + n)
        if length:
            return _tr_asking_after(words, at + n + length - 1) is None
    return False


def _tr_someone_then_asking(words: Sequence[str], at: int) -> bool:
    """Rule T3: a word of `_TR_SOMEONES` at `at`, then a word of `_TR_TIGHT` at once, or
    after one word: "Lütfen bir çalışanla konuşalım", "müşteri hizmetlerine bağlayın". The
    first decides, denied or not."""
    length = _tr_someone(words, at)
    if not length:
        return False
    end = at + length - 1
    for n in (1, 2):
        if _at(words, end + n).startswith(_TR_TIGHT):
            return not _tr_denied(words, end + n)
    return False


def _tr_person_let(words: Sequence[str], at: int) -> bool:
    """Rule T4: a word for a person at `at`, then within two words of its end the wish
    "let them", `_TR_LET`, but never a word said to the assistant, `_TR_QUESTION` or
    `_TR_YOU_ARE`: "Bu konuyu bir insan çözsün", but not "sen insan mısın"."""
    length = _tr_person(words, at)
    if not length:
        return False
    end = at + length - 1
    return any(
        _at(words, end + n).endswith(_TR_LET)
        and _at(words, end + n) not in _TR_QUESTION
        and not _at(words, end + n).endswith(_TR_YOU_ARE)
        for n in (1, 2)
    )


def _tr_alone(words: Sequence[str]) -> bool:
    """Rule T5: once the words of `_TR_ALONE_ASIDE` are set aside, the whole message is a
    word or phrase for a person, of `_ALONE_AT_MOST` words at the most: "insan", "canlı
    destek", "temsilci lütfen"."""
    left = _left(words, _TR_ALONE_ASIDE)
    return bool(left) and len(left) in (_tr_person(left, 0), _tr_someone(left, 0))


def _tr_not_the_machine(words: Sequence[str], at: int) -> bool:
    """Rule T6: a word for the machine at `at`, `_TR_MACHINES` or `yapay zeka`, then
    within two words a word of `_TR_DEALING`, then within two words of that a word of
    `_TR_UNWILLING`: "robotla konuşmak istemiyorum"."""
    word = _at(words, at)
    if word.startswith(_TR_MACHINES):
        end = at
    elif word == "yapay" and _at(words, at + 1).startswith("zeka"):
        end = at + 1
    else:
        return False
    return any(
        _at(words, end + n).startswith(_TR_DEALING)
        and any(_at(words, end + n + m).startswith(_TR_UNWILLING) for m in (1, 2))
        for n in (1, 2)
    )


def _turkish(words: Sequence[str]) -> int | None:
    """Where the first match of a Turkish rule begins in `words`: `None` where none
    matches. A match of T2 begins at its word that asks, of T6 at its word for the
    machine, of T5 at the message's beginning, and of the others at their word for a
    person."""
    if _tr_alone(words):
        return 0
    for at in range(len(words)):
        if (
            _tr_person_then_asking(words, at)
            or _tr_asking_then_person(words, at)
            or _tr_someone_then_asking(words, at)
            or _tr_person_let(words, at)
            or _tr_not_the_machine(words, at)
        ):
            return at
    return None


# --- Both -----------------------------------------------------------------------------


def _left(words: Sequence[str], aside: frozenset[str]) -> list[str]:
    """The words of `words` that aren't in `aside`, in their order, up to one more than
    `_ALONE_AT_MOST`: past those, the message is no word for a person alone."""
    left: list[str] = []
    for word in words:
        if word not in aside:
            left.append(word)
            if len(left) > _ALONE_AT_MOST:
                return []
    return left


def asked_for(text: str) -> Language | None:
    """Whether `text`, a chat's message, asks for a person in the assistant's place, and
    in which language it does: `None` where it doesn't. Where the rules of both
    languages match, the language of the match that begins first, by its words; and
    where both begin at the same word, as `operator` alone does, Turkish when the text
    holds a letter Turkish alone has (`_TURKISH_ALONE`), "operatör lütfen", and else
    English. Never raises, whatever the text, and its time is linear in the text's
    length."""
    words = folded(text)
    english, turkish = _english(words), _turkish(words)
    if english is None and turkish is None:
        return None
    if turkish is None:
        return "en"
    if english is None or turkish < english:
        return "tr"
    if english < turkish:
        return "en"
    return "tr" if any(character in _TURKISH_ALONE for character in text) else "en"


# --- Spoken of ------------------------------------------------------------------------

_EN_SPOKEN_OF = frozenset(
    {
        *("human", "humans", "person", "persons", "people"),
        *("someone", "somebody", "anyone", "anybody", "nobody"),
        *("someones", "somebodys", "anyones", "anybodys", "nobodys"),
        *("agent", "agents", "representative", "representatives", "rep", "reps", "operator"),
        *("staff", "employee", "employees", "team", "teams", "member", "members"),
        *("colleague", "colleagues", "manager", "managers", "supervisor", "supervisors"),
    }
)
"""English words that may mean a person to talk to, each whole: `repair` is no `rep`. An
apostrophe is taken out of a word, so that `person's` is `persons` and "Nobody's answering
me" holds `nobodys`: those forms are listed too. Not among them, on purpose, are `service`,
`support` and `customer`: how a company is reached is a question its help pages answer, and
"When is the first service due?" is about a bike."""

_TR_SPOKEN_OF = (
    *("insan", "kisi", "biri", "kimse", "temsilci", "yetkili", "gorevli", "calisan"),
    *("ekip", "ekib", "personel", "mudur", "yonetici", "operator", "destekci", "canli"),
)
"""The beginnings of Turkish words that may mean a person to talk to, since endings are
attached: `ekibinizden`, `müdürünüzle`, and `canlı`, live, for "canlı destek var mı?". A
word that only begins as one of them is marked all the same, and that is no fault:
`ekipman` is equipment, `kişisel` is personal, and `canlı` is a colour's word too. Its
model is then told of a person nobody asked for, which costs less than a request it isn't
told about. But for the few such words a chat about bicycles writes all the time
(`_TR_ANOTHER_WORD`). Not among them, on purpose, are `hizmet` and `destek`, as in
English."""

_TR_ANOTHER_WORD = frozenset({"kisin", "mudur", "birinci", "calisan"})
"""Turkish words, each whole, that begin as a word for a person does, or are one, and far
more often mean something else: `kışın`, in winter, which is when a battery is stored;
`müdür`, the ending of a question, "mümkün müdür?"; `birinci`, the first; and `çalışan`,
working, as a brake is. None speaks of a person by itself, and each still does with an
ending of its own: `müdürünüzle`, `çalışanlarınız`."""


def spoken_of(text: str) -> bool:
    """Whether `text`, a chat's question, holds a word that may mean a person to talk to,
    in English or in Turkish (`_EN_SPOKEN_OF`, `_TR_SPOKEN_OF`, but for the words of
    `_TR_ANOTHER_WORD`), each word by itself,
    wherever it stands: "Is there someone at Velora who can take over this chat?", but
    also "How many people work at Velora Cycles?". Much looser than `asked_for`: it
    decides only whether a model is told of a person (`context.CHAT_PERSON`, ADR 0090),
    never what a chat is answered, and a miss costs more than a hit, since a model that
    isn't told of one may promise one. Never raises, whatever the text, and looks at each
    of its words once at the most."""
    return any(_may_be_one(word) for word in folded(text))


def _may_be_one(word: str) -> bool:
    if word in _EN_SPOKEN_OF:
        return True
    return word.startswith(_TR_SPOKEN_OF) and word not in _TR_ANOTHER_WORD
