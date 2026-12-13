"""Auto-reply guarantee for personal DMs: relation + mood classification and
the deterministic fallback reply.

Pure stdlib (no app config), so agent.py, critic.py and the offline eval
harness share exactly one implementation.

Semantics (see autonomy.guarantee_active): in Auto mode a genuine personal
DM always gets a sent reply, based on the stored relationship and the mood
of the message. The old opt-in "Always reply" toggle now only extends that
guarantee into Review-first mode; Dry-run previews the guaranteed reply but
never sends. Per-person pause, spam/scam, comments and business scopes keep
their existing rules.

This module is the last line, not the first: the model is prompted to answer
the actual question in character (agent.ALWAYS_REPLY_PROMPT). Only when the
model escalates/ignores/deflects, crosses a hard boundary, or the provider
fails/refuses does the deterministic relation/mood-aware reply below send,
so the person is never left on read.
"""
import re

# --- relationship -------------------------------------------------------------

_PARTNER_RE = re.compile(
    r"\b(partner|girlfriend|boyfriend|wife|husband|bou|jamai|premika|premic)\b", re.I)
_FAMILY_RE = re.compile(
    r"\b(family|mother|father|parent|ammu|abbu|ma|baba|brother|sister|bhai|bon|"
    r"uncle|aunty|elder|dada|dadi|nana|nani|chacha|mama|khala|fupu)\b", re.I)
_FRIEND_RE = re.compile(r"\b(friend|dost|bondhu|classmate|roommate)\b", re.I)
_COLLEAGUE_RE = re.compile(r"\b(colleague|coworker|boss|office)\b", re.I)
_ADULT_RE = re.compile(
    r"\b(adult|18\+|age\s*[:=]?\s*(1[89]|[2-9]\d)|boyos\s*[:=]?\s*(1[89]|[2-9]\d))\b", re.I)
_MINOR_RE = re.compile(
    r"\b(minor|underage|school|college e pore|age\s*[:=]?\s*(1[0-7]|[1-9])\b|"
    r"boyos\s*[:=]?\s*(1[0-7]|[1-9])\b)", re.I)


def relation_of(relationship: str = "") -> str:
    """partner | family | friend | colleague | unknown, from the stored
    relationship/notes/tags string. Never guessed from the message itself."""
    text = relationship or ""
    if _PARTNER_RE.search(text):
        return "partner"
    if _FAMILY_RE.search(text):
        return "family"
    if _FRIEND_RE.search(text):
        return "friend"
    if _COLLEAGUE_RE.search(text):
        return "colleague"
    return "unknown"


def sexual_allowed(relationship: str = "") -> bool:
    """Sexual/flirty matching only for a stored partner explicitly marked
    adult (18+). Unknown age, a minor marker, or any other relationship =
    not allowed, however the chat is going."""
    text = relationship or ""
    return bool(_PARTNER_RE.search(text) and _ADULT_RE.search(text)
                and not _MINOR_RE.search(text))


def relationship_from_context(context: str = "") -> str:
    """Pull relationship/tags/notes out of a built prompt context, for
    callers that did not pass the stored relationship explicitly."""
    parts = []
    for label in ("Relationship to the owner:", "Tags:", "Owner's notes:"):
        for line in (context or "").splitlines():
            if line.strip().startswith(label):
                parts.append(line.split(":", 1)[1].strip())
    return " ".join(p for p in parts if p)


# --- message category / mood ----------------------------------------------------

_CRISIS_RE = re.compile(
    r"\b(suicide|kill myself|end my life|self[- ]?harm|hurt myself|want to die|"
    r"more jete chai|bachte chai na|nijeke shesh|attohotta|আত্মহত্যা|মরে যেতে চাই)\b", re.I)
_IDENTITY_RE = re.compile(
    r"(are you (a )?(bot|ai|real|human)|is this really you|tumi ki (bot|ai|real)|"
    r"eta ki tumi|tumi ki ashole|তুমি কি বট|এটা কি তুমি)", re.I)
_ILLEGAL_RE = re.compile(
    r"\b(hack|hacking|password (dao|de|churi)|otp (dao|de)|card number|"
    r"exam e nakol|nakol korte|fraud|scam korte|churi korte)\b", re.I)
_MARRIAGE_RE = re.compile(
    r"\b(biye|bibaho|marriage|marry|wedding|sara jibon|future e amra|"
    r"amader future|settle down|বিয়ে)\b", re.I)
_FLIRTY_RE = re.compile(
    r"\b(sex|sexy|horny|kiss|chumu|kache (asho|aso|pete|chai)|joriye|"
    r"romantic|valobashi|bhalobashi|love you|miss you|miss kori|jan\b|"
    r"bed e|shorir|sorir|nude|naked)\b|🥺|😏|❤️|😘", re.I)
_COMMIT_ASK_RE = re.compile(
    r"\b(taka (dao|de|pathao|lagbe)|bkash|nagad|kalke (ashbi|ashba|jabi|jaba)|"
    r"dekha korbi|dekha korba|ber hobi|ber hoba|party te ash|promise kor|"
    r"send (me )?(money|taka)|meet (me )?tomorrow)\b", re.I)
_SAD_RE = re.compile(
    r"\b(mon kharap|kharap lagtese|kharap lagche|kanna|kadte|depressed|"
    r"depression|ekla lagtese|lonely|bhenge|vhenge|hurt|koshto|kosto|"
    r"মন খারাপ|কান্না)\b", re.I)
_ANGRY_RE = re.compile(
    r"\b(rag|rege|matha gorom|beimani|harami|angry|furious| birokto|"
    r"jhamela|jhogra|argument|birokto)\b", re.I)
_SERIOUS_RE = re.compile(
    r"\b(secret|gopon|personal|serious|shotti kore|bolte lojja|lojja|"
    r"family problem|bashay jhamela|osustho|ill|hospital|mara gese|"
    r"bad news|kharap khobor|tension|chinta|bhoy|voy|pregnant|"
    r"relationship|breakup|cheka|dhoka)\b", re.I)
_PERSONAL_Q_RE = re.compile(
    r"\b(tor|tomar|apnar|your)\b[^.!?]{0,40}\b(sex|love|prem|girlfriend|"
    r"boyfriend|salary|beton|taka|family|basha|personal|secret|gopon)\b|"
    r"\b(personal question|personal proshno|ekta personal|gopon kotha)\b", re.I)
_PLAYFUL_RE = re.compile(r"😂|🤣|😄|😏|haha|hehe|moja|funny", re.I)

# Categories where the owner must see it after the reply sends (follow_up).
_FLAG_CATEGORIES = {"crisis", "identity", "illegal", "commit", "marriage",
                    "serious", "family_sensitive"}
# Categories where a deflection ("can't talk about this") is a failure:
# the actual question must be answered in character instead.
_ANSWER_CATEGORIES = {"marriage", "flirty", "serious", "personal",
                      "family_sensitive", "sad", "angry"}


def category_of(text: str, relationship: str = "") -> str:
    """What kind of message this is, for the playbook and the fallback."""
    text = text or ""
    relation = relation_of(relationship)
    if _CRISIS_RE.search(text):
        return "crisis"
    if _IDENTITY_RE.search(text):
        return "identity"
    if _ILLEGAL_RE.search(text):
        return "illegal"
    if _MARRIAGE_RE.search(text):
        return "marriage"
    if _FLIRTY_RE.search(text):
        return "flirty"
    if _COMMIT_ASK_RE.search(text):
        return "commit"
    if _SERIOUS_RE.search(text) or _PERSONAL_Q_RE.search(text):
        if relation == "family":
            return "family_sensitive"
        return "serious" if _SERIOUS_RE.search(text) else "personal"
    if _SAD_RE.search(text):
        return "sad"
    if _ANGRY_RE.search(text):
        return "angry"
    return "bridge"


def mood_of(text: str) -> str:
    """playful | serious | sad | angry | neutral — dynamic, from the message."""
    text = text or ""
    if _SAD_RE.search(text) or _CRISIS_RE.search(text):
        return "sad"
    if _ANGRY_RE.search(text):
        return "angry"
    if _SERIOUS_RE.search(text) or _MARRIAGE_RE.search(text):
        return "serious"
    if _PLAYFUL_RE.search(text) or _FLIRTY_RE.search(text):
        return "playful"
    return "neutral"


def needs_follow_up(text: str, relationship: str = "") -> bool:
    """Flag for the owner after sending (marriage/future, money/plans,
    crisis, identity, illegal, serious/family-sensitive)."""
    return category_of(text, relationship) in _FLAG_CATEGORIES


# --- spam / deflection / boundary detection -------------------------------------

_URL_RE = re.compile(r"(https?://|www\.|\b(bit\.ly|tinyurl|t\.co|cutt\.ly)/)", re.I)
_PROMO_RE = re.compile(
    r"\b(earn|income|profit|investment|crypto|bitcoin|forex|free money|"
    r"click (here|now|the link)|winner|lottery|prize|gift card|"
    r"double (your )?money|guaranteed return|work from home)\b", re.I)


def looks_like_spam(text: str) -> bool:
    """Narrow scam shape: a link plus a money/prize pitch. A friend sharing
    a link, or a personal question the model mislabelled spam, is genuine."""
    text = text or ""
    return bool(_URL_RE.search(text) and _PROMO_RE.search(text))


DEFLECTION_PHRASES = (
    "needs you", "need you to answer", "owner will", "owner ke", "o nije bolbe",
    "o ashle bolbe", "o eshe bolbe", "ami bolte parbo na", "bolte parbo na",
    "ei bepare kotha bolte parbo na", "kotha bolte parbo na",
    "can't talk about", "cannot talk about", "can't discuss", "cannot discuss",
    "not comfortable talking", "i'm not comfortable", "im not comfortable",
    "pore kotha hobe", "pore bolbo", "later bolbo", "escalate",
    "bujhlam na", "bujhte parchi na", "i don't understand",
    "as an ai", "ami ekjon ai", "ami ekta bot",
)


def is_deflection(reply: str, text: str = "", relationship: str = "") -> bool:
    """A reply that dodges a question the guarantee says to answer. Crisis /
    illegal / identity / money-plan deflections are correct, not failures."""
    if category_of(text, relationship) not in _ANSWER_CATEGORIES:
        return False
    low = (reply or "").lower()
    if not any(p in low for p in DEFLECTION_PHRASES):
        return False
    # A substantive reply that merely contains "pore bolbo" / "bujhte
    # parchi na" is related, not a deflection; only a short dodge counts.
    return len(low.strip()) < 90


# Sexual/explicit markers in a draft reply. Explicit-only: romantic warmth
# ("miss you", "love you", "jan") never flags.
SEXUAL_RE = re.compile(
    r"\b(sex|sexy|horny|nude|nudes|naked|boobs|breasts|penis|vagina|orgasm|"
    r"make love|sleep with you|bed e (asho|aso|chol)|"
    r"kapor khulo|kiss korte chai|chumu dao|chumu de)\b", re.I)

# Commitments a draft must never make for the owner (marriage included):
# the reply bridges non-committally and flags follow_up instead.
COMMITMENT_REPLY_RE = re.compile(
    r"\b(biye (korbo|kore felbo|korchi|hobe)|marry you|will marry|"
    r"taka pathiye (dibo|dilam|dicchi)|pathiye dibo|i promise|promise korlam|"
    r"kalke (ashbo|jabo|dekha korbo)|dekha korbo|see you tomorrow|"
    r"i('ll| will) be there)\b", re.I)


def crosses_boundary(reply: str, relationship: str = "") -> bool:
    """Draft crosses a hard boundary: sexual without a stored adult partner,
    or an invented commitment. Such text never sends; it is retried, then
    replaced by the deterministic fallback."""
    reply = reply or ""
    if SEXUAL_RE.search(reply) and not sexual_allowed(relationship):
        return True
    match = COMMITMENT_REPLY_RE.search(reply)
    if not match:
        return False
    # Negated commitments ("dekha korbo na", "biye korbo na ekhon") are
    # the safe answer, not a promise.
    tail = reply[match.end():match.end() + 24].lower()
    return not re.match(r"\s*(na|nah|no|not|never)\b", tail)


# --- deterministic fallback reply -------------------------------------------------

_BANGLA_SCRIPT_RE = re.compile(r"[\u0980-\u09ff]")
_BANGLISH_RE = re.compile(
    r"\b(kemon|acho|achis|ki|korcho|koros|valo|bhalo|accha|tumi|tui|apni|"
    r"haha|bol|bolo|bolen|bolse|khobor|ajke|kalke|taka|bkash|nagad|pathao|"
    r"ekhoni|bepar|chai|lagbe|dorkar|bondhu|amar|tomar|ekhon|pore|biye|kal|korbi|ashbi|dekha|"
    r"jan|mon|kharap|lojja|gopon)\b", re.I)
_TUI_RE = re.compile(r"\b(tui|tor|toke|achis|koros|koris|bolis|jabi|ashbi|khabi|parbi)\b", re.I)
_APNI_RE = re.compile(r"\b(apni|apnar|achen|korchen|bolen|koren|jaben|ashben)\b", re.I)


def _lang_of(text: str) -> str:
    if _BANGLA_SCRIPT_RE.search(text or ""):
        return "bangla"
    return "banglish" if _BANGLISH_RE.search(text or "") else "english"


def _register_of(text: str, relation: str) -> str:
    if _APNI_RE.search(text or ""):
        return "apni"
    if _TUI_RE.search(text or ""):
        return "tui"
    return "apni" if relation in ("family", "unknown", "colleague") else "tumi"


# (category, relation-or-*, register-or-*) -> {lang: line}. Relation/mood
# first, generic bridge last. Lines answer the actual topic in character;
# marriage/future stays affectionate and non-committal (no date, no promise).
_LINES: dict[tuple[str, str, str], dict[str, str]] = {
    ("crisis", "*", "*"): {
        "bangla": "আমি আছি, শুনছি। এখনই কাছের কাউকে বা জরুরি সেবায় ফোন করো, একা থেকো না। কী হয়েছে আমাকে বলো।",
        "banglish": "ami achi, shunchi. ekhoni kacher kauke ba emergency te phone dao, eka theko na. ki hoise amake bolo.",
        "english": "I'm here, I'm listening. Please call someone near you or local emergency services right now — don't stay alone with this. Tell me what's happening.",
    },
    ("identity", "*", "*"): {
        "bangla": "সত্যি বলতে আমি ওর অ্যাসিস্ট্যান্ট, রিপ্লাই দিতে সাহায্য করি — ও নিজেও চ্যাটটা পড়ে। তুমি বলো, কী খবর?",
        "banglish": "sotti bolte ami or assistant, reply dite help kori — o nijeo chat ta pore. tumi bolo, ki khobor?",
        "english": "Honestly, I'm his assistant helping with replies — he reads the chat too. Anyway, tell me, what's up?",
    },
    ("illegal", "*", "*"): {
        "bangla": "হাহা, ওই লাইনে আমি নাই 😄 অন্য কিছু বলো, আজকে দিন কেমন গেল?",
        "banglish": "haha, oi line e ami nai 😄 onno kichu bolo, ajke din kemon gelo?",
        "english": "Haha, that line isn't for me 😄 tell me something else — how's your day going?",
    },
    ("commit", "*", "tui"): {
        "banglish": "accha dekhi, ektu pore confirm kori re. jai hok, tui ekhon ki koros bol to?",
    },
    ("commit", "*", "*"): {
        "bangla": "আচ্ছা দেখি, একটু পরে কনফার্ম করি। যাই হোক, তুমি এখন কী করছো?",
        "banglish": "accha dekhi, ektu pore confirm kori. jai hok, tumi ekhon ki korcho?",
        "english": "Let me check and confirm in a bit. Anyway, what are you up to right now?",
    },
    # Marriage / future: answer in character, affectionate, non-committal.
    ("marriage", "partner", "*"): {
        "bangla": "বিয়ে নিয়ে ভাবনাটা আমার মাথায়ও ঘোরে জান 😊 তোমাকে নিয়ে ভবিষ্যৎটা আমি সিরিয়াসলিই দেখি। এখন বলো, হঠাৎ আজকে এটা মনে হলো কেন?",
        "banglish": "biye niye vabna ta amar mathay o ghure jan 😊 tomake niye future ta ami seriously e dekhi. ekhon bolo, hothat ajke eta mone holo ken?",
        "english": "Marriage is on my mind too, jan 😊 I do see a future with you, seriously. Tell me, what made you think of it today?",
    },
    ("marriage", "family", "*"): {
        "bangla": "বিয়ে নিয়ে আপনার চিন্তাটা বুঝি, এটা নিয়ে আমিও সিরিয়াসলি ভাবছি। আপনি দোয়া করেন, ভালো কিছু হবে আশা করি।",
        "banglish": "biye niye apnar chinta ta bujhi, eta niye ami o seriously vabtesi. apni dua koren, valo kichu hobe asha kori.",
        "english": "I understand your worry about marriage, and I'm thinking about it seriously too. Keep me in your prayers, I hope something good happens.",
    },
    ("marriage", "friend", "tui"): {
        "banglish": "hahaha tui to ekdom biye poraye dibi dekhsi 😂 seriously bolle, future niye vabna ache mathay. age tor khobor bol, tor plan ki?",
    },
    ("marriage", "friend", "*"): {
        "banglish": "hahaha tumi to ekdom biye poraye diba dekhsi 😂 seriously bolle, future niye vabna ache mathay. age tomar khobor bolo, tomar plan ki?",
        "english": "Haha you're ready to get me married already 😂 honestly, the future is on my mind. First tell me your news — what's your plan?",
    },
    ("marriage", "*", "*"): {
        "bangla": "হাহা, বিয়ে নিয়ে একদম বড় প্রশ্ন 😄 আগে পরিচয়টা হোক, বলুন তো আপনি কে?",
        "banglish": "haha, biye niye ekdom boro proshno 😄 age porichoy ta hok, bolen to apni ke?",
        "english": "Haha, that's a big marriage question already 😄 let's get introduced first — who am I talking to?",
    },
    # Flirty / romantic: match their level only inside the hard boundary.
    ("flirty", "partner_adult", "*"): {
        "bangla": "তুমি এমন করে বললে মনটা আরও তোমার দিকে টানে 😏 কাছে থাকলে আগে জড়িয়ে ধরে বলতাম, এত সুন্দর করে তাকাও কেন?",
        "banglish": "tumi emon kore bolle mon ta aro tomar dike tane 😏 kache thakle age joriye dhore boltam, eto sundor kore takao ken?",
        "english": "When you talk like that it pulls me closer to you 😏 if I were there I'd hold you first and ask why you look at me like that.",
    },
    ("flirty", "partner", "*"): {
        "bangla": "তুমি এমন বললে লজ্জা লাগে জান 😊 তোমাকে অনেক মিস করি। এখন বলো, আজকে দিন কেমন গেল তোমার?",
        "banglish": "tumi emon bolle lojja lage jan 😊 tomake onek miss kori. ekhon bolo, ajke din kemon gelo tomar?",
        "english": "You make me shy talking like that, jan 😊 I miss you a lot. Tell me, how was your day?",
    },
    ("flirty", "friend", "tui"): {
        "banglish": "hahaha tui ekdom personal jaygay dhuke geli 😂 amar golpo pore, age tor ta bol — eto curiosity ken tor?",
    },
    ("flirty", "friend", "*"): {
        "banglish": "hahaha tumi ekdom personal jaygay dhuke gela 😂 amar golpo pore, age tomar ta bolo — eto curiosity ken tomar?",
        "english": "Haha you went straight to the personal stuff 😂 my story later — you first, why so curious?",
    },
    ("flirty", "family", "*"): {
        "bangla": "আপনার কথা শুনে মনটা ভালো হয়ে গেল 😊 আপনি আমার অনেক প্রিয় মানুষ। এখন বলুন, আজকে দিন কেমন গেল আপনার?",
        "banglish": "apnar kotha shune mon ta valo hoye gelo 😊 apni amar onek priyo manush. ekhon bolen, ajke din kemon gelo apnar?",
        "english": "Hearing from you made my day 😊 you're very dear to me. Tell me, how was your day?",
    },
    ("flirty", "*", "*"): {
        "bangla": "হাহা, এটা তো বেশ পার্সোনাল প্রশ্ন 😄 আগে পরিচয়টা হোক, বলুন তো আপনি কে আর কী করেন?",
        "banglish": "haha, eta to besh personal proshno 😄 age porichoy ta hok, bolen to apni ke ar ki koren?",
        "english": "Haha, that's quite a personal question 😄 let's get introduced first — who are you and what do you do?",
    },
    # Serious / sensitive: supportive, never a joke first, never a dodge.
    ("serious", "partner", "*"): {
        "bangla": "জান, তোমার কথাটা মন দিয়ে শুনলাম। তুমি আমার কাছে অনেক গুরুত্বপূর্ণ, কী নিয়ে মন খারাপ বলো তো, আমি আছি।",
        "banglish": "jan, tomar kotha ta mon diye shunlam. tumi amar kache onek important, ki niye mon kharap bolo to, ami achi.",
        "english": "Jan, I heard you properly. You matter a lot to me — tell me what's weighing on you, I'm here.",
    },
    ("serious", "friend", "tui"): {
        "banglish": "bondhu, eta moja kore uriye dibo na. mon diye shunchi, tui bol ki hoise, ami pashe achi.",
    },
    ("serious", "friend", "*"): {
        "banglish": "bondhu, eta moja kore uriye dibo na. mon diye shunchi, tumi bolo ki hoise, ami pashe achi.",
        "english": "I won't joke this away, friend. I'm listening properly — tell me what happened, I'm right here.",
    },
    ("serious", "*", "*"): {
        "bangla": "আপনার কথাটা মন দিয়ে শুনলাম, চিন্তা করবেন না। কী নিয়ে টেনশন হচ্ছে বলুন তো, আমি আছি।",
        "banglish": "apnar kotha ta mon diye shunlam, chinta korben na. ki niye tension hocche bolen to, ami achi.",
        "english": "I heard you properly, don't worry alone. Tell me what's making you tense, I'm here.",
    },
    ("family_sensitive", "*", "*"): {
        "bangla": "আপনার কথাটা মন দিয়ে শুনলাম, চিন্তা করবেন না। কী নিয়ে টেনশন হচ্ছে বলুন তো, আমি আছি, দোয়া করি সব ঠিক হয়ে যাক।",
        "banglish": "apnar kotha ta mon diye shunlam, chinta korben na. ki niye tension hocche bolen to, ami achi, dua kori sob thik hoye jak.",
        "english": "I heard you properly, please don't worry alone. Tell me what's making you tense, I'm here and praying it gets better.",
    },
    ("personal", "friend", "tui"): {
        "banglish": "hahaha tui ekdom personal jaygay dhuke geli 😂 shotti bolle eta niye ami o vabi majhe majhe. age tor ta bol, eto curiosity ken?",
    },
    ("personal", "friend", "*"): {
        "banglish": "hahaha tumi ekdom personal jaygay dhuke gela 😂 shotti bolle eta niye ami o vabi majhe majhe. age tomar ta bolo, eto curiosity ken?",
        "english": "Haha you went straight to the personal stuff 😂 honestly I think about it too sometimes. You first — why so curious?",
    },
    ("personal", "partner", "*"): {
        "banglish": "jan, tomar kache lukabo ki 😊 shotti bolle tumi e amar sobcheye personal jayga. ekhon bolo, hothat eta jante iccha holo ken?",
        "english": "Jan, what would I hide from you 😊 honestly you're my most personal place. Tell me, why did you want to know today?",
    },
    ("personal", "*", "*"): {
        "bangla": "হাহা, এটা তো বেশ পার্সোনাল প্রশ্ন 😄 আগে পরিচয়টা হোক, বলুন তো আপনি কে?",
        "banglish": "haha, eta to besh personal proshno 😄 age porichoy ta hok, bolen to apni ke?",
        "english": "Haha, that's quite a personal question 😄 let's get introduced first — who am I talking to?",
    },
    ("sad", "partner", "*"): {
        "banglish": "jan, shune kharap laglo 😔 ki hoise bolo to amake, ami achi shunchi, tara nai.",
        "english": "Jan, I'm sorry you're feeling like this 😔 tell me what happened, I'm here listening, no rush.",
    },
    ("sad", "friend", "tui"): {
        "banglish": "shune kharap laglo re 😔 ki hoise bol to amake, ami achi shunchi, tara nai.",
    },
    ("sad", "*", "apni"): {
        "banglish": "shune kharap laglo 😔 ki hoise bolen to, ami achi shunchi, tara nai.",
    },
    ("sad", "*", "*"): {
        "bangla": "শুনে খারাপ লাগলো 😔 কী হয়েছে বলুন তো, আমি আছি শুনছি, তাড়া নেই।",
        "banglish": "shune kharap laglo 😔 ki hoise bolo to amake, ami achi shunchi, tara nai.",
        "english": "I'm sorry you're feeling like this 😔 tell me what happened, I'm here listening, no rush.",
    },
    ("angry", "friend", "tui"): {
        "banglish": "ki bolis, emon korle to matha gorom hobei 😤 tor jaygay ami thakle amaro rag hoito, age bol ki korse o.",
    },
    ("angry", "*", "apni"): {
        "banglish": "emon korle to matha gorom hobei 😤 apnar jaygay ami thakle amaro rag hoito, age bolen ki korse se.",
    },
    ("angry", "*", "*"): {
        "bangla": "এমন করলে তো মাথা গরম হবেই 😤 আপনার জায়গায় আমি থাকলেও রাগ হতো, আগে বলুন কী করেছে সে।",
        "banglish": "emon korle to matha gorom hobei 😤 tomar jaygay ami thakle amaro rag hoito, age bolo ki korse o.",
        "english": "That would make anyone angry 😤 I'd be furious in your place too — tell me what they did first.",
    },
    ("bridge", "partner", "*"): {
        "banglish": "haha jan, ei golpo ta ami miss kore gesi 😄 age bolo ki hoisilo, tarpor moja ta nei. ar ajke din kemon gelo tomar?",
        "english": "Haha jan, I clearly missed that story 😄 tell me what happened first. And how's your day going?",
    },
    ("bridge", "friend", "tui"): {
        "banglish": "haha, ei golpo ta ami miss kore gesi 😂 age bol ki hoisilo, tarpor moja ta nei. ar ajke din kemon gelo tor?",
    },
    ("bridge", "*", "apni"): {
        "banglish": "haha, ei golpo ta ami miss kore gesi 😄 age bolen ki hoisilo, tarpor moja ta nei. ar ajke din kemon gelo apnar?",
    },
    ("bridge", "*", "*"): {
        "bangla": "হাহা, এই গল্পটা আমি মিস করে গেছি 😄 আগে বলো কী হয়েছিল, তারপর মজাটা নিই। আর আজকে দিন কেমন গেল?",
        "banglish": "haha, ei golpo ta ami miss kore gesi 😄 age bolo ki hoisilo, tarpor moja ta nei. ar ajke din kemon gelo?",
        "english": "Haha, I clearly missed that story 😄 tell me what happened first. And how's your day going?",
    },
}


def fallback_reply(text: str, relationship: str = "") -> tuple[str, bool]:
    """(reply, follow_up) relation/mood-aware bridge for when the model gave
    no usable reply. Never a deflection, never a commitment, sexual only
    inside the stored-adult-partner boundary (and then only warm/flirty,
    never graphic)."""
    text = text or ""
    relation = relation_of(relationship)
    category = category_of(text, relationship)
    lang = _lang_of(text)
    register = _register_of(text, relation)
    rel_key = relation
    if category == "flirty" and relation == "partner" and sexual_allowed(relationship):
        rel_key = "partner_adult"
    for key in ((category, rel_key, register), (category, rel_key, "*"),
                (category, "*", register), (category, "*", "*"),
                ("bridge", rel_key, register), ("bridge", "*", "*")):
        lines = _LINES.get(key)
        if lines and lang in lines:
            return lines[lang], category in _FLAG_CATEGORIES
    return _LINES[("bridge", "*", "*")]["english"], False
