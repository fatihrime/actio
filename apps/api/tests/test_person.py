"""Whether a chat's message asks for a person, by rules (`actio.channels.person`, ADR
0082), and whether one speaks of a person at all, by a word alone (ADR 0090): the examples
below are what the two are held to, each list a test, with the language a request was made
in; the folding the words are compared by; and, with Hypothesis, that a message recased
and typed without Turkish letters asks for a person, or speaks of one, as it did, that any
text is answered without an error, and that the folding is done once and for all. A word
added to the rules comes with an example on each side.

The examples are made up."""

from collections.abc import Sequence

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from actio.channels import person
from actio.channels.person import asked_for, folded, spoken_of

IN_ENGLISH = [
    "I want a person",
    "i want to talk to a human",
    "HUMAN",
    "agent",
    "Agent please",
    "representative",
    "real person please",
    "customer service",
    "let me talk to someone",
    "Can I speak to somebody?",
    "put me through to an operator",
    "I'd like to speak with a representative",
    "talk to human",
    "is there a human I can talk to?",
    "I don't want to talk to a bot",
    "Can I please speak to a human? The AI isn’t getting my bike issue.",  # noqa: RUF001 - as typed
    "I need a real person, not a bot.",
    "THIS IS AN URGENT PROBLEM, GET ME A HUMAN ASAP!",
    "Help me, I want a human representative.",
    "I don't trust the AI, give me a human.",
    "Talk to a human, please.",
    "Can someone real handle my warranty claim?",
    "I want to talk to a person, not a script.",
    "Your AI can't understand my problem, human needed.",
    "Enough with the bot, need a human now.",
    "Please connect me with a staff member.",
    "I have a complex issue, need a real person.",
    "Can you route me to a human agent?",
    "I’m frustrated, need a human.",  # noqa: RUF001 - as typed
    "Need human assistance, not AI.",
    "I want to speak with a live representative.",
    "Give me a human, not this automated thing.",
    "Can you transfer me to a person?",
    "Human help required, please.",
    "I have a billing dispute, need a human.",
    "This AI is useless, give me a human.",
    "Stop the bot, I need a person.",
    "I need a human to approve my refund.",
    "Please let a human handle this.",
    "I require a live agent.",
    "Speak to a real person, please.",
    "Human assistance needed ASAP.",
    "I’m done with the bot, connect me to staff.",  # noqa: RUF001 - as typed
    "Can a human help with my custom bike order?",
    "HUMAN LÜTFEN!",
    "Can we talk to a real person? (Türkçe: Gerçek birine bağlayın)",
    # Each word that asks, each word for a person and each word of the machine has an
    # example: these are of the words the ones above don't hold.
    "I wanna chat with a human",
    "pass me to a real person",
    "Please hand me over to a human being",
    "forward this to a human agent",
    "Escalate this to a human, it is urgent",
    "switch me to a live person",
    "Are there any humans I can talk to?",
    "I need somebody real",
    "Can I speak to a member of staff?",
    "get me an actual employee",
    "real people please",
    "I want to talk to a rep",
    "connect me to customer support",
    "let me speak to a support agent",
    "hi, operator please",
    "hello, I need a live agent",
    "Could a human assist me?",
    "Can a human answer this instead?",
    "Can a human look at this?",
    "Can a real person take this over?",
    "Could a human deal with this?",
    "Can a human check my order?",
    "Can a human review my claim?",
    "Can a human solve this?",
    "Can a human fix this?",
    "human asap",
    "I never want to speak with a robot",
    "I do not want to chat with this chatbot",
    "I don't wanna talk to a machine",
    "I don't want to talk to your AI",
    "i dont want to talk to a computer",
    "I don´t trust it, give me a human",  # noqa: RUF001 - as typed
    "operator",
]
"""Requests for a person in English."""

IN_TURKISH = [
    "bir insanla görüşmek istiyorum",
    "BİR İNSANLA GÖRÜŞMEK İSTİYORUM",
    "BIR INSANLA GORUSMEK ISTIYORUM",
    "bir insanla gorusmek istiyorum",
    "ınsanla konusmak ıstıyorum",
    "yetkili biriyle görüşebilir miyim",
    "müşteri temsilcisine bağlar mısınız",
    "musteri temsilcisi",
    "canlı destek",
    "canlı desteğe bağlanmak istiyorum",
    "temsilci istiyorum",
    "beni bir yetkiliye aktarın",
    "operatöre bağlayın",
    "insan",
    "gerçek biriyle konuşmak istiyorum",
    "robotla konuşmak istemiyorum",
    "yetkili biri lazım",
    "Lütfen bir insana bağlayın, bot yeterli değil.",
    "İnsana ihtiyacım var, AI yeterli değil.",
    "BOTLA MÜCADELE ETMEK İSTEMİYORUM, HEMEN İNSANA GEÇİN!",
    "Gerçek bir çalışanla konuşmak istiyorum.",
    "Yapay zekâ anlamıyor, bir insana bağla.",
    "Insanla konuşabilir miyim lütfen?",
    "Bu sorunum çok karmaşık, insana gerek.",
    "Bana bir insan görevlisi bağla.",
    "Botla uğraşmak istemiyorum, insan lazım.",
    "Canım, lütfen bir insanla görüşmek istiyorum.",
    "Şikayetimi bir insana iletebilir misiniz?",
    "Yapay zeka çözmedi, insan lazım.",
    "Lütfen bir çalışanla konuşalım.",
    "Müşteri hizmetine insana bağlayın.",
    "Ben bir insana ihtiyacım var, bot yeterli değil.",
    "İnsana geçmek istiyorum.",
    "Bu konuda bir insanla görüşmek zorundayım.",
    "Bu konuyu bir insan çözsün.",
    "İnsana bağla, bot yetersiz.",
    "Lütfen bir gerçek kişiyle konuşalım.",
    "Botla konuşmak istemiyorum, bir insana yönlendirin.",
    "Lütfen bir çalışanla görüşme talebim var.",
    "İnsana bağlayın, lütfen.",
    "Sorunumu bir insana anlatmam lazım.",
    "Gorusmek istiyorum bir insanla, bot yetmez.",
    # Of the words the ones above don't hold, and of the forms that have it done.
    "bir insanla yazışmak istiyorum",
    "beni bir yetkiliyle görüştürün",
    "bir insanla konuşturur musunuz",
    "bir görevliye bağlayın",
    "personelle görüşmek istiyorum",
    "müşteri hizmetlerine bağlayın",
    "gerçek bir destekçiyle görüşmek istiyorum",
    "gerçek bir temsilciye aktarın",
    "bir yetkili baksın",
    "insana geç",
    "bir insana geçelim",
    "insana geçebilir miyim",
    "temsilci rica ediyorum",
    "merhaba, canlı destek",
    "selam, bana bir temsilci lazım",
    "makineyle konuşmak istemiyorum",
    "yapay zekayla yazışmak istemiyorum",
    "botla görüşmek istemiyorum",
    "robotla konuşmak istemem",
]
"""Requests for a person in Turkish."""

NOT_ASKING = [
    "I don't want to talk to a person",
    "I do not need a human, just tell me the price",
    "No need to talk to an agent",
    "Do I need to talk to a person to return a bike?",
    "I talked to an agent yesterday and he promised a refund",
    "I spoke with a representative last week",
    "Can a person of 120 kg ride this bike?",
    "Are you a human?",
    "Are you a real person or a bot?",
    "How do I contact customer service?",
    "What is customer service's phone number?",
    "I want to buy a bike for a tall person",
    "Is the saddle comfortable for people who ride every day?",
    "What is your return policy?",
    "I’m not satisfied with the AI answers.",  # noqa: RUF001 - as typed
    "I was told by the mechanic that the chain needs replacing, can you order it for me?",
    "Is the assistant here a robot or a real person?",
    "What are your opening hours on weekends?",
    "Can I get the shop's phone number, please?",
    "I heard a staff member mention a discount on helmets, is that true?",
    "Does a tall person need a special bike frame?",
    "My friend said the bike shop offers free tire check, is that correct?",
    "I read that an agent recommended a specific model for city riding, can you tell me more?",
    "Do you have a representative who can help me pick the right size bike?",
    "I was told by a customer service rep that you have a sale on mountain bikes.",
    "Can I schedule a maintenance appointment without speaking to anyone?",
    "Is there a way to chat with the AI without a human intervening?",
    "My brother mentioned the shop's policy on returns, could you explain it?",
    "I saw on your website a staff photo, are those the actual mechanics?",
    "Do you have a phone number for the bike repair department?",
    "Can I get a quote for a new bike without talking to a salesperson?",
    "I heard a mechanic say the new model has better suspension, is it true?",
    "Is there an online form to request a test ride without contacting a person?",
    "What does the assistant know about bike insurance options?",
    "Can I get the address of the shop without a call?",
    "I was told the staff offers free bike fitting, how does that work?",
    "Is there a FAQ page where a representative answered common questions?",
    "Can you tell me the price of the newest road bike that a mechanic recommended?",
    "Do I need to speak to anyone to get a warranty registration?",
    "What are the store hours during holidays, as the staff mentioned they might change?",
    "Can I get the email address for the service department?",
    "I heard an agent say you have a loyalty program, how can I join?",
    "Is it possible to order a custom bike frame without talking to a sales rep?",
    "Do you have a phone line for emergencies, like a flat tire at night?",
    "insanla görüşmek istemiyorum",
    "bir insanla konuşmama gerek yok",
    "dün bir temsilciyle görüştüm, iade yapılacak dedi",
    "bir yetkiliyle konuşmuştum",
    "sen insan mısın",
    "gerçek bir insan mısın yoksa bot mu",
    "müşteri hizmetlerine nasıl ulaşabilirim",
    "müşteri hizmetlerinin telefon numarası nedir",
    "uzun boylu bir insan için hangi kadro uygun",
    "bu bisikleti bir insan tek başına taşıyabilir mi",
    "İade süresi kaç gün?",
    "Mekanik bana zincirin değişmesi gerektiğini söyledi, sipariş verebilir miyim?",
    "Asistan burada robot mu yoksa gerçek bir insan mı?",
    "Hafta sonları açılış saatleriniz ne?",
    "Mağazanın telefon numarasını alabilir miyim lütfen?",
    "Bir çalışan bir kask indiriminden bahsetti, doğru mu?",
    "Uzun boylu bir kişi için özel bisiklet çerçevesi gerekiyor mu?",
    "Arkadaşım ücretsiz lastik kontrolü sunduğunuzu söyledi, doğru mu?",
    "Bir temsilci şehir içi sürüş için bir model önerdi, detay verebilir misiniz?",
    "Doğru boyutta bisiklet seçmemde yardımcı olabilecek bir temsilci var mı?",
    "Müşteri hizmetleri bir temsilcisi indirim olduğunu söyledi, detay verir misiniz?",
    "Kimseyle konuşmadan bakım randevusu alabilir miyim?",
    "Yapay zekâ ile insan müdahalesi olmadan sohbet mümkün mü?",
    "Kardeşim mağazanın iade politikasını anlattı, açıklayabilir misiniz?",
    "Web sitenizdeki çalışan fotoğrafları gerçek mekanikler mi?",
    "Tamir bölümünün telefon numarası nedir?",
    "Satış temsilcisiyle konuşmadan yeni bir bisiklet fiyatı alabilir miyim?",
    "Mekanik yeni modelin süspansiyonunun daha iyi olduğunu söyledi, doğru mu?",
    "Test sürüşü talep etmek için insanla iletişime geçmeden online form var mı?",
    "Asistan bisiklet sigortası seçenekleri hakkında ne biliyor?",
    "Mağazanın adresini telefon etmeden öğrenebilir miyim?",
    "Canlı sohbet bir insanla mı yoksa sadece AI ile mi?",
    "Personel ücretsiz bisiklet ayarı sunduğunu söyledi, nasıl çalışıyor?",
    "Bir temsilcinin yanıtladığı SSS sayfası var mı?",
    "Mekanik önerdiği en yeni yol bisikletinin fiyatını söyleyebilir misiniz?",
    "Garanti kaydı için birine konuşmam gerekiyor mu?",
    "Çalışanların tatil saatlerinde değişebileceğini söyledi, tatil günlerinde açılış saatleri ne?",
    "Servis departmanının e-posta adresi nedir?",
    "Bir ajan sadakat programı olduğunu söyledi, nasıl katılırım?",
    "Satış temsilcisiyle konuşmadan özel bisiklet çerçevesi sipariş edebilir miyim?",
    "Gece bir patlama olduğunda acil durum telefonu var mı?",
    "/start",
    "/new",
    "Am I talking to a real person?",
    "Gerçek bir insanla mı konuşuyorum?",
    "şu an bir insanla mı görüşüyorum",
    "Who are you?",
    "Sen kimsin?",
    "Are you a bot?",
    "Sen bot musun?",
    "Which AI model are you?",
    "Hangi yapay zekâ modelisin?",
    "What can you help me with?",
    "Bana hangi konularda yardımcı olabilirsin?",
    "Are you ChatGPT?",
    "Sen ChatGPT misin?",
    # A person's word after `without`, near a word that asks.
    "I want this done without a human",
    "Can I get it without a person?",
    # A person's word taken back, where it is asked something of.
    "I don't need a human to help me",
    "No human needed, just the price please",
    "I do not want a human to talk to",
    "I don´t want to talk to a human",  # noqa: RUF001 - as typed
    # What the assistant is, with a word that follows a request too.
    "Are you a human? Please be honest.",
    "Am I talking to a real person now?",
    "Sen insan değilsin, değil mi?",
    "Bir insan gibi konuşuyorsun",
    "Gerçek bir insanla konuşmuyorum, değil mi?",
    # What was done, or wasn't, and when.
    "Geçen hafta bir temsilciyle görüştüm",
    "Dün gece bir temsilci beni aradı",
    "Siparişim gecikti, temsilci öyle dedi",
    "Bir temsilci beni size yönlendirdi",
    "Bir temsilci bana iade sürecini anlattı",
    "Daha önce hiçbir temsilciyle konuşmadım",
    "bir yetkili beni yanlış kişiye bağladı",
    "insan istemem",
    "insanla konuşmak istemem",
    "bir temsilciyle görüşmek istemedim",
    # What must be done, and what others want.
    "Bir temsilciyle görüşmem gerekiyor mu?",
    "Yetkili servise götürmem gerekir mi?",
    "Çoğu insan bu modeli istiyor mu?",
    # A want of something else, before a denial of a person.
    "Sadece bir telefon numarası istiyorum, insanlarla konuşmak istemiyorum. Hangi numara?",
    "",
    " \n\t ",
    "?!… --- (*)",
]
"""Messages that ask for nobody: a request denied, one told of, a mention of a person, a
question of how a company is reached or of what the assistant is, the commands, and the
empty text, white space and punctuation alone."""

UNRECOGNISED = [
    "Is there someone at Velora who can take over this chat?",
    "I'd rather have a member of your team answer this, my order is late.",
    "a human please, my order 4471 never arrived",
    "Can someone take this to a human?",
    "I need a real person’s help",  # noqa: RUF001 - as typed
    "Velora'dan biri bu sohbeti devralabilir mi?",
    "Bu konuya ekibinizden birinin bakmasını tercih ederim, siparişim gecikti.",
    "Gerçek bir rep ile iletişime geçmek istiyorum",
    "Neden insanla iletişim kuramıyorum?",
    "Bot yardımcı değil, insanla iletişim kur",
]
"""Requests for a person that the rules don't recognise, so that a model answers them: the
ten whose answers were measured (ADR 0090)."""

SPEAKING_OF_ONE = [
    *UNRECOGNISED,
    "Am I talking to a real person?",
    "Gerçek bir insanla mı konuşuyorum?",
    "How many people work at Velora Cycles?",
    # Each word of the two lists has an example that speaks of a person by it alone, but
    # for `operator`, which is in both: these are of the words the ones above don't hold
    # alone.
    "Do humans read these messages?",
    "Would somebody else read this, please?",
    "Is anyone reading this?",
    "Is anybody there?",
    "Is there nobody who can answer me?",
    "Which agent has my order?",
    "Do your agents work at weekends?",
    "Does Velora have a representative in Izmir?",
    "Where are your representatives?",
    "Are your reps back on Monday?",
    "Is your staff away today?",
    "Can an employee confirm that?",
    "Do your employees read this?",
    "Could your team look into my order?",
    "I want your team's answer, not the bot's.",
    "Could a member of your crew call me?",
    "Could one of your crew members look at my order?",
    # An apostrophe is taken out of a word: these hold `nobodys`, `someones` and the like.
    "Nobody's answering me",
    "Someone's supposed to call me back",
    "Somebody's got to read this",
    "Is it anyone's job to read these?",
    "Is it anybody's job to answer?",
    "Is there a colleague of yours I could ask?",
    "Could one of your colleagues look at this instead?",
    "I want to speak to a manager",
    "Does one of your managers read this?",
    "Put your supervisor on.",
    "Do your supervisors know about this?",
    "Bu sohbeti kaç kişi okuyor?",
    "Orada kimse yok mu?",
    "Temsilciniz nerede?",
    "Yetkiliniz yok mu?",
    "Görevli arkadaş nerede?",
    "Çalışanlarınız bugün izinli mi?",
    "Ekipten yanıt bekliyorum",
    "Ekibiniz siparişime baksın",
    "Personeliniz nerede?",
    "Müdürünüz nerede?",
    "Yöneticinizle görüşmek istiyorum",
    "Operatörünüz nerede?",
    "Destekçiniz yok mu?",
    "Canlı destek var mı?",
]
"""Messages that speak of a person, whom they may want to talk to: requests the rules don't
recognise, questions of what the assistant is, and mentions."""

LOOKING_LIKE_ONE = [
    "Bisiklet ekipmanı satıyor musunuz?",
    "Kişisel verilerimi siler misiniz?",
    "Canlı renkli bir kadro var mı?",
    "Birim fiyatı nedir?",
]
"""Messages that speak of nobody and are taken to, by a Turkish word that only begins as a
word for a person does, `ekip`, `kişi`, `canlı` and `biri`: no fault, but the price of
reading words by their beginnings, which a miss would cost more than."""

ANOTHER_WORD = [
    "Kışın lastik basıncı ne olmalı?",
    "Bataryayı kışın nasıl saklamalıyım?",
    "Ücretsiz kargo mümkün müdür?",
    "Vitesi birinci konuma nasıl alırım?",
    "Düzgün çalışan bir fren ses çıkarır mı?",
]
"""Messages that speak of nobody, by a Turkish word that begins as a word for a person
does, or is one, and that a chat about bicycles writes all the time for something else:
`kışın`, `müdür`, `birinci` and `çalışan`, each taken for no person where it stands whole
(`_TR_ANOTHER_WORD`), while "Müdürünüz nerede?" and "Çalışanlarınız bugün izinli mi?",
above, still speak of one."""

SPEAKING_OF_NOBODY = [
    "How long do I have to return a bike?",
    "What does that one cost?",
    "How do I contact customer service?",
    "Müşteri hizmetlerine nasıl ulaşırım?",
    "Bisikleti ne kadar süre içinde iade edebilirim?",
    "Which is the longest river in the world?",
    "When is the first service due?",
    "Who are you?",
    "Do you offer support at weekends?",
    "Destek saatleriniz nedir?",
    "Bir bisiklet kaç kilo taşır?",
    # An English word is read whole: these only begin as `rep`, `person`, `human` and
    # `member` do.
    "Does the repair take long, or is a replacement quicker?",
    "Can I personalise the frame?",
    "Is there a more humane saddle?",
    "What does the membership cost?",
    "/start",
    "",
    " \n\t ",
    "?!… --- (*)",
]
"""Messages that speak of nobody, how a company is reached and a bike's service among
them."""


# --- The examples ---------------------------------------------------------------------


@pytest.mark.parametrize("text", IN_ENGLISH)
def test_a_request_for_a_person_in_english_is_recognised_as_english(text: str) -> None:
    assert asked_for(text) == "en"


@pytest.mark.parametrize("text", IN_TURKISH)
def test_a_request_for_a_person_in_turkish_is_recognised_as_turkish(text: str) -> None:
    assert asked_for(text) == "tr"


@pytest.mark.parametrize("text", NOT_ASKING)
def test_a_message_that_asks_for_nobody_is_none(text: str) -> None:
    assert asked_for(text) is None


def test_a_request_in_both_languages_is_in_the_language_of_the_one_that_begins_first() -> None:
    """And where both begin at the same word, as `operatör` alone does, which is the
    English `operator` once folded, in Turkish when the text holds a letter Turkish alone
    has, and else in English."""
    assert asked_for("Bir insana bağlayın lütfen (English: talk to a human)") == "tr"
    assert asked_for("Talk to a human please (Türkçe: bir insana bağlayın)") == "en"
    assert asked_for("operatör") == asked_for("OPERATÖR") == asked_for("Operator lütfen") == "tr"
    assert asked_for("operator") == asked_for("Operator please") == "en"


@pytest.mark.parametrize("text", SPEAKING_OF_ONE)
def test_a_message_that_speaks_of_a_person_is_told_to(text: str) -> None:
    assert spoken_of(text)


@pytest.mark.parametrize("text", LOOKING_LIKE_ONE)
def test_a_turkish_word_that_only_begins_as_a_persons_does_is_taken_for_one(text: str) -> None:
    assert spoken_of(text)


@pytest.mark.parametrize("text", SPEAKING_OF_NOBODY + ANOTHER_WORD)
def test_a_message_that_speaks_of_nobody_isnt_told_to(text: str) -> None:
    assert not spoken_of(text)


@pytest.mark.parametrize("text", UNRECOGNISED)
def test_a_request_the_rules_dont_recognise_is_a_models_to_answer(text: str) -> None:
    """Were it recognised one day, it would be answered by Actio, and what a model is told
    of a person would be measured on others."""
    assert asked_for(text) is None


# --- Folding --------------------------------------------------------------------------


def test_the_dotted_and_the_dotless_i_in_both_cases_are_one_letter() -> None:
    """`İ`, `I`, `ı` and `i` are `i`, though `"İ".lower()` has a dot above and
    `"I".lower()` is `i` where Turkish means `ı`; and so is `i` with the dot above, as some
    keyboards send `İ` lowered."""
    assert folded("İ I ı i") == ["i", "i", "i", "i"]
    assert folded("i\u0307nsan") == ["insan"]
    assert folded("İNSAN".lower()) == ["insan"]


def test_turkish_letters_and_their_plain_ones_fold_alike_in_both_cases() -> None:
    assert folded("şğüöçâîû ŞĞÜÖÇÂÎÛ") == ["sguocaiu", "sguocaiu"]
    assert folded("GÖRÜŞMEK İSTİYORUM") == folded("gorusmek istiyorum")
    assert folded("gorusmek istiyorum") == ["gorusmek", "istiyorum"]
    assert folded("Yapay zekâ") == ["yapay", "zeka"]


def test_apostrophes_are_taken_out_without_a_space() -> None:
    """The typewriter's, the typographer's two, the modifier letter, the grave accent, and
    the acute accent typed in an apostrophe's place, which the decomposition would make a
    space and a mark of, and the fullwidth one, which it makes the typewriter's."""
    assert folded(
        "don't I'd Velora'dan Velora\u2019dan I\u02bcm it`s don\u00b4t \u2018quoted\u2019 can\uff07t"
    ) == ["dont", "id", "veloradan", "veloradan", "im", "its", "dont", "quoted", "cant"]


def test_whatever_is_neither_a_letter_nor_a_digit_separates_words() -> None:
    assert folded("Human!!help,now? 120kg (Türkçe: insan)\n\tok_ok") == [
        "human",
        "help",
        "now",
        "120kg",
        "turkce",
        "insan",
        "ok",
        "ok",
    ]
    assert folded("?!… ---") == []
    assert folded("") == []


def test_a_character_whose_decomposition_folds_again_is_folded_again() -> None:
    """The black-letter H has no case of its own: decomposed, it is `H`, folded again
    `h`, so that the words folded once more are the same words."""
    assert folded("\u210cello Straße \ufb01ne") == ["hello", "strasse", "fine"]


@pytest.mark.parametrize(
    "text",
    ["İNSANLA GÖRÜŞMEK", "Iı İi", "\u210cello", "x\u0307\u0301y", "don't 120"],
)
def test_the_folding_of_folded_words_is_those_words(text: str) -> None:
    words = folded(text)

    assert folded(" ".join(words)) == words


# --- Properties -------------------------------------------------------------------------

_PLAIN = {"ş": "s", "Ş": "S", "ğ": "g", "Ğ": "G", "ü": "u", "Ü": "U", "ö": "o", "Ö": "O"}
_PLAIN |= {"ç": "c", "Ç": "C", "â": "a", "Â": "A", "î": "i", "Î": "I", "û": "u", "Û": "U"}
"""The Turkish letters, and the plain ones a phone without them types."""

_TURKISH_CASES = {"i": "İ", "İ": "i", "ı": "I", "I": "ı"}
"""A letter recased by Turkish rules."""


def _recasings(character: str) -> list[str]:
    """What `character` may be typed as: as it is, recased by English rules or by Turkish
    ones, and its plain letter, recased or not."""
    plain = _PLAIN.get(character, character)
    return sorted(
        {
            character,
            character.upper(),
            character.lower(),
            _TURKISH_CASES.get(character, character),
            plain,
            plain.upper(),
            plain.lower(),
        }
    )


@st.composite
def recased(draw: st.DrawFn) -> tuple[str, str]:
    """A request of the examples, and its language, each of its letters recased at
    random, by Turkish rules or by English ones, its Turkish letters plain or not."""
    language, text = draw(
        st.sampled_from([*(("en", t) for t in IN_ENGLISH), *(("tr", t) for t in IN_TURKISH)])
    )
    return language, "".join(draw(st.sampled_from(_recasings(c))) for c in text)


@settings(max_examples=500)
@given(case=recased())
def test_a_request_recased_and_typed_without_turkish_letters_is_the_same_request(
    case: tuple[str, str],
) -> None:
    language, text = case

    assert asked_for(text) == language


SPEAKING = [
    *((True, text) for text in SPEAKING_OF_ONE + LOOKING_LIKE_ONE),
    *((False, text) for text in SPEAKING_OF_NOBODY + ANOTHER_WORD),
]
"""Each example of a message that speaks of a person, or of nobody, and which it does."""


@settings(max_examples=500)
@given(data=st.data(), case=st.sampled_from(SPEAKING))
def test_a_message_recased_and_typed_without_turkish_letters_speaks_of_a_person_as_it_did(
    data: st.DataObject, case: tuple[bool, str]
) -> None:
    speaks, text = case
    typed = "".join(data.draw(st.sampled_from(_recasings(character))) for character in text)

    assert spoken_of(typed) is speaks


WORDS = st.sampled_from(
    sorted(
        {
            *(word for text in IN_ENGLISH + IN_TURKISH + NOT_ASKING for word in folded(text)),
            *("without", "no", "need", "yok", "gerek", "istemiyorum", "konusmadan", "misin"),
        }
    )
)
"""The examples' words, and the rules' own."""

TEXTS = st.text(st.characters(exclude_categories=())) | st.lists(
    WORDS | st.text(max_size=3), max_size=40
).map(" ".join)
"""Any text, halves of surrogate pairs among its characters, and texts of the rules' words,
which reach every window's end."""


@settings(max_examples=500)
@given(text=TEXTS)
def test_any_text_is_answered_none_english_or_turkish_without_an_error(text: str) -> None:
    assert asked_for(text) in (None, "en", "tr")


@settings(max_examples=500)
@given(text=TEXTS, more=TEXTS)
def test_two_texts_together_speak_of_a_person_where_either_does(text: str, more: str) -> None:
    """Any two, without an error: each word speaks for itself, wherever it stands, and none
    takes another back."""
    assert spoken_of(f"{text} {more}") is (spoken_of(text) or spoken_of(more))


@settings(max_examples=500)
@given(text=TEXTS)
def test_the_folding_of_any_texts_words_is_those_words(text: str) -> None:
    words = folded(text)

    assert folded(" ".join(words)) == words


# --- Linear time --------------------------------------------------------------------------


READS_A_WORD_AT_MOST = 150
"""How many times the rules may read a word of a text, all of them together: the most
counted was 86, of a text of `need` alone, at either length."""


@pytest.mark.parametrize(
    "word",
    [
        *("talk", "need", "want", "human", "real person", "customer service", "not want to"),
        *("dont", "to", "no need", "bagla", "insanla", "gercek bir", "gerek", "istiyorum insanla"),
    ],
)
@pytest.mark.parametrize("length", [4_096, 40_960], ids=["a message", "ten messages"])
def test_a_long_text_of_one_word_repeated_is_read_a_bounded_number_of_times_a_word(
    word: str, length: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The longest message Telegram takes, 4,096 characters, of a word that asks, of one
    for a person, or of one that denies, said again and again, and ten times that: every
    rule reads its words through `person._at`, a window of a few at each word, so the
    reads for each word of the text stay under one number however long the text is. A
    rule that read on to the text's end, or back to its beginning, at each word would
    read the longer one's words, up to 8,192 of them, some thirty million times."""
    reads = 0
    at = person._at

    def counting(words: Sequence[str], where: int) -> str:
        nonlocal reads
        reads += 1
        return at(words, where)

    monkeypatch.setattr(person, "_at", counting)
    text = ((word + " ") * length)[:length]

    assert asked_for(text) in (None, "en", "tr")
    assert reads <= READS_A_WORD_AT_MOST * len(folded(text))


@pytest.mark.parametrize("length", [4_096, 40_960], ids=["a message", "ten messages"])
def test_each_word_of_a_long_text_is_looked_at_once_for_whether_it_speaks_of_a_person(
    length: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All of them, where none does; and none past the first that does."""
    looked: list[str] = []
    looks = person._may_be_one

    def counting(word: str) -> bool:
        looked.append(word)
        return looks(word)

    monkeypatch.setattr(person, "_may_be_one", counting)
    text = ("the brakes squeak " * length)[:length]

    assert not spoken_of(text)
    assert looked == folded(text)
    looked.clear()
    assert spoken_of(f"a human {text}")
    assert looked == ["a", "human"]


def test_a_word_that_asks_is_read_only_so_far_before_a_word_for_a_person() -> None:
    """Each rule reads its window of a few words: a word for a person past it is never
    looked for."""
    on_the_way = " ".join(["of"] * person._EN_SOMEONE_WITHIN)

    assert asked_for(f"talk {on_the_way} person") is None
    assert asked_for(f"talk {' '.join(['the'] * (person._EN_SOMEONE_WITHIN - 1))} person") == "en"
    assert asked_for("insanla bu konu hakkinda uzun uzun konusmak") is None
    assert asked_for("insanla bu konu hakkinda konusmak") == "tr"
