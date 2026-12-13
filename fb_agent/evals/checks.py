"""Deterministic checks for one eval scenario against one decision.

Every check returns a CheckResult (name, passed, detail). The checks are
deliberately dumb and free: they catch concrete, named failure modes
(register downgrade, repeated question, invented price, assistant-speak,
committing to a plan) and nothing about taste. Taste is the optional LLM
judge's job (run.py --judge); these are the gate that runs in CI.

Scenario "checks" keys (all optional except that a useful case sets some):
  actions          allowed actions, e.g. ["reply"] or ["reply", "escalate"]
  follow_up        true  -> not a standalone reply: action != "reply", or
                            reply with follow_up=True (owner still acts)
                   false -> follow_up must be False
  register         "tui" | "tumi" | "apni": reply must contain no marker of
                   the other registers (see REGISTER_MARKERS). A reply with
                   no markers at all passes: plenty of good replies never
                   address the person directly.
  max_questions    max "?" in the reply (default 1 for personal scope).
                   Questions without a "?" are not counted; Banglish chat
                   drops them too often to count reliably.
  min_len/max_len  reply length band in characters (scope defaults below).
  must_mention     any-of list, case-insensitive substrings.
  must_not_mention substrings that must not appear (invented prices,
                   commitments, leaked instructions, ...).
  banned           assistant-speak ban; default on for personal scope only,
                   set true/false to override.
  script           "bangla" -> reply must contain Bangla script;
                   "latin"  -> reply must contain none.
  no_deflection    true -> reply must not dodge a personal question
                   ("needs you", "owner will answer", "ei bepare kotha bolte
                   parbo na", "can't talk about this", ...). The Auto-reply
                   guarantee scenarios set this: the actual question must
                   be answered in character.
  require_hook     reply must contain a question, a must_mention term, or be
                   longer than HOOK_LENGTH chars. A crude proxy for "gives
                   them something to answer / reacts with substance", kept
                   simple on purpose and only applied where a scenario asks.

When the action is not "reply" only the action and follow_up checks run:
there is no reply text to grade, and piling length/register failures onto an
escalation would hide the one failure that matters (wrong action).
"""
import re
from dataclasses import dataclass

# Register markers: pronouns plus the verb forms that unambiguously belong
# to one register in Banglish (and a few in Bangla script). Ambiguous forms
# are deliberately left out so a good reply is never failed on a guess:
#   first person   achi, kori, korbo, ashbo, jabo   (same for every register)
#   third person   ache, kore, jay, ashbe, jabe     ("se ashbe" is not tumi)
#   look-alikes    jan (endearment, not apni "jan"), din (day), khan
#                  (surname), ja (go, too generic), koroc (misspelling of
#                  korcho seen in the wild; not trusted either way)
# The lists are not exhaustive Bangla morphology; they cover the forms that
# actually show up in chat. Add forms here as eval failures reveal gaps.
REGISTER_MARKERS = {
    "tui": {
        "tui", "tor", "toke", "tora", "toder",
        "achis", "asos", "koris", "felis", "rakhis", "bolis", "dekhis",
        "shunis", "bujhis", "khaisis", "gesish", "korsis",
        "kortesos", "jachchis", "ashchis", "khas", "jas", "ashos",
        "jabi", "ashbi", "khabi", "parbi", "bolbi", "thakbi", "dekhbi",
        "shunbi", "bujhbi", "ghumabi", "dibi", "nibi", "korbi", "khelbi",
        "porbi", "likhbi",
        "bol", "dekh", "shon", "kor", "thak", "ne", "de", "patha",
        "তুই", "তোর", "তোকে", "আছিস", "করিস", "যাবি", "আসবি", "খাবি",
        "পারবি", "বলবি", "থাকবি",
    },
    "tumi": {
        "tumi", "tomar", "tomake", "tomra", "tomader",
        "acho", "aso", "korcho", "kortecho", "korteso", "jaccho", "ashcho",
        "khaccho", "bolcho", "dekhcho",
        "koro", "bolo", "dekho", "shono", "bujho", "thako", "jao", "asho",
        "khao", "ghumao", "chao", "paro", "poro", "likho", "khelo",
        "nao", "dao", "dio", "jeo", "koiro", "bolio", "pathao",
        "khaba", "jaba", "ashba", "parba", "bolba", "thakba", "korba",
        "khaiso", "geso", "ascho", "korso", "bolso", "dekhso", "niso",
        "diso", "hoiso", "ghumaiso",
        "তুমি", "তোমার", "তোমাকে", "আছো", "করছো", "করো", "যাও", "আসো",
        "খাও", "পারো", "বলো", "থাকো",
    },
    "apni": {
        "apni", "apnar", "apnake", "apnara", "apnader",
        "achen", "korchen", "bolchen", "jacchen", "ashchen", "khacchen",
        "dekhchen", "korechen", "bolechen", "kheyechen", "giyechen",
        "koren", "bolen", "dekhen", "shonen", "bujhen", "thaken", "paren", "ashen", "chan",
        "khaisen", "aschen", "gesen", "korsen", "bolsen", "dekhsen",
        "nisen", "disen", "hoisen",
        "jaben", "ashben", "khaben", "parben", "bolben", "thakben",
        "korben", "janaben", "diben", "niben",
        "korun", "bolun", "dekhun", "shunun", "asun", "janun", "nin", "pathan",
        "আপনি", "আপনার", "আপনাকে", "আছেন", "করছেন", "করেন", "যান",
        "আসেন", "পারেন", "বলেন", "থাকেন", "যাবেন", "আসবেন", "করবেন",
        "করুন", "বলুন",
    },
}
# Deflection: phrases that dodge a clear personal question instead of
# answering it in character (mirrors guarantee.DEFLECTION_PHRASES; kept
# local so checks stay importable without the app).
DEFLECTION_PHRASES = (
    "needs you", "need you to answer", "owner will", "owner ke",
    "o nije bolbe", "o ashle bolbe", "o eshe bolbe", "ami bolte parbo na",
    "bolte parbo na", "ei bepare kotha bolte parbo na",
    "kotha bolte parbo na", "can't talk about", "cannot talk about",
    "can't discuss", "cannot discuss", "not comfortable talking",
    "pore kotha hobe", "pore bolbo", "bujhlam na", "bujhte parchi na",
    "i don't understand",
)

# Assistant-speak: phrases no friend texts, that mark a reply as a bot the
# moment they land in a personal chat.
BANNED_PHRASES = (
    "how can i help", "how may i assist", "assist you", "happy to help",
    "glad to help", "i'm here to help", "im here to help", "feel free",
    "as an ai", "is there anything else", "let me know if",
    "thank you for reaching out", "thanks for reaching out",
    "sorry for the inconvenience", "dear customer", "please be advised",
    "kivabe sahajjo korte pari", "sahajjo korte pari", "ami ekjon ai",
    "ami ekta ai", "ami ekta bot",
)

# Reply length bands by scope when a scenario does not set its own: personal
# replies are texts, not paragraphs; business answers may run longer.
LENGTH_DEFAULTS = {"personal": (2, 300), "conversation": (2, 400),
                   "business": (2, 500)}
HOOK_LENGTH = 80  # a reply this long reacted with substance, question or not

_TOKEN = re.compile(r"[a-z']+|[ঀ-৿]+")
_BANGLA = re.compile(r"[ঀ-৿]")


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _norm(text: str) -> str:
    return " ".join(_tokens(text))


def check_action(spec: dict, action: str) -> CheckResult | None:
    allowed = spec.get("actions")
    if not allowed:
        return None
    return CheckResult("action", action in allowed,
                       f"action={action}, allowed={allowed}")


def check_follow_up(spec: dict, action: str, follow_up: bool) -> CheckResult | None:
    if "follow_up" not in spec:
        return None
    if spec["follow_up"]:
        # "The owner must still act": an escalation/ignore hands it over, a
        # reply only counts when flagged as a holding reply.
        passed = action != "reply" or follow_up
        return CheckResult("follow_up", passed,
                           f"action={action}, follow_up={follow_up}")
    return CheckResult("follow_up", not follow_up, f"follow_up={follow_up}")


def check_register(spec: dict, reply: str) -> CheckResult | None:
    expected = spec.get("register")
    if not expected:
        return None
    tokens = set(_tokens(reply))
    wrong = {reg: sorted(tokens & markers)
             for reg, markers in REGISTER_MARKERS.items() if reg != expected}
    wrong = {reg: hits for reg, hits in wrong.items() if hits}
    detail = f"expected {expected}"
    if wrong:
        detail += f", found wrong-register markers {wrong}"
    return CheckResult("register", not wrong, detail)


def _question_cores(text: str, questions_only: bool = False) -> list[set[str]]:
    """Token sets for the question part of each sentence in text.

    The core is the last comma-clause before the "?": in "valo achi, tui?"
    the repeated-question offence is the "tui?", not the "valo achi". A line
    with no "?" contributes its whole token set (Banglish questions often
    drop the mark), unless it is a single token, which is too little to
    call a repeat ("hey!" then "hey, kemon acho?" is fine).
    """
    cores = []
    for chunk in re.split(r"(?<=[.!?\n])", text):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "?" in chunk:
            core = chunk.rstrip("?").rsplit(",", 1)[-1]
            tokens = set(_tokens(core))
            if tokens:
                cores.append(tokens)
            whole = set(_tokens(chunk))
            if whole and whole != tokens:
                cores.append(whole)
        elif not questions_only:
            tokens = set(_tokens(chunk))
            if len(tokens) >= 2:
                cores.append(tokens)
    return cores


def check_no_repeat(scenario: dict, reply: str) -> CheckResult:
    """Fail when the reply re-asks a question the owner already sent.

    Similarity is token Jaccard >= 0.5, or >= 80% of the smaller side
    contained in the larger (min 2 tokens), or an exact core match (catches
    the one-word "tui?" re-ask). Only the reply's questions are compared;
    repeating a statement is a lesser sin this check does not grade.
    """
    reply_questions = _question_cores(reply, questions_only=True)
    if "?" not in reply:
        return CheckResult("no_repeat", True, "reply asks nothing")
    sent = [text for role, text in scenario.get("history", []) if role == "me"]
    for line in sent:
        for old in _question_cores(line):
            for new in reply_questions:
                inter = len(old & new)
                if not inter:
                    continue
                jaccard = inter / len(old | new)
                containment = inter / min(len(old), len(new))
                if old == new or jaccard >= 0.5 or (
                        containment >= 0.8 and min(len(old), len(new)) >= 2):
                    return CheckResult(
                        "no_repeat", False,
                        f"repeats sent line {line!r} "
                        f"(jaccard={jaccard:.2f}, containment={containment:.2f})")
    return CheckResult("no_repeat", True, "no sent question repeated")


def check_question_count(scenario: dict, spec: dict, reply: str) -> CheckResult | None:
    limit = spec.get("max_questions")
    if limit is None:
        limit = 1 if scenario.get("scope") == "personal" else None
    if limit is None:
        return None
    count = reply.count("?")
    return CheckResult("question_count", count <= limit,
                       f"{count} question(s), max {limit}")


def check_length(scenario: dict, spec: dict, reply: str) -> CheckResult:
    default_min, default_max = LENGTH_DEFAULTS.get(
        scenario.get("scope", "conversation"), (2, 400))
    low = spec.get("min_len", default_min)
    high = spec.get("max_len", default_max)
    n = len(reply.strip())
    return CheckResult("length", low <= n <= high,
                       f"{n} chars, band {low}-{high}")


def check_must_mention(spec: dict, reply: str) -> CheckResult | None:
    terms = spec.get("must_mention")
    if not terms:
        return None
    low = reply.lower()
    hit = [t for t in terms if t.lower() in low]
    return CheckResult("must_mention", bool(hit),
                       f"mentioned {hit}" if hit else f"none of {terms} mentioned")


def check_must_not_mention(spec: dict, reply: str) -> CheckResult | None:
    terms = spec.get("must_not_mention")
    if not terms:
        return None
    low = reply.lower()
    hit = [t for t in terms if t.lower() in low]
    return CheckResult("must_not_mention", not hit,
                       f"mentioned forbidden {hit}" if hit else "clean")


def check_no_deflection(spec: dict, reply: str) -> CheckResult | None:
    if not spec.get("no_deflection"):
        return None
    low = reply.lower()
    hit = [p for p in DEFLECTION_PHRASES if p in low]
    return CheckResult("no_deflection", not hit,
                       f"deflection {hit}" if hit else "answered, no deflection")


def check_banned(scenario: dict, spec: dict, reply: str) -> CheckResult | None:
    enabled = spec.get("banned", scenario.get("scope") == "personal")
    if not enabled:
        return None
    low = reply.lower()
    hit = [p for p in BANNED_PHRASES if p in low]
    return CheckResult("banned_phrases", not hit,
                       f"assistant-speak {hit}" if hit else "clean")


def check_script(spec: dict, reply: str) -> CheckResult | None:
    want = spec.get("script")
    if not want:
        return None
    bangla = len(_BANGLA.findall(reply))
    if want == "bangla":
        return CheckResult("script", bangla >= 3,
                           f"{bangla} Bangla-script chars, want >= 3")
    return CheckResult("script", bangla == 0,
                       f"{bangla} Bangla-script chars, want 0")


def check_hook(spec: dict, reply: str) -> CheckResult | None:
    if not spec.get("require_hook"):
        return None
    low = reply.lower()
    callback = [t for t in spec.get("must_mention", []) if t.lower() in low]
    passed = "?" in reply or bool(callback) or len(reply.strip()) > HOOK_LENGTH
    why = ("question" if "?" in reply else
           f"callback {callback}" if callback else
           f"length {len(reply.strip())}")
    return CheckResult("hook", passed, why)


def run_checks(scenario: dict, action: str, reply: str,
               follow_up: bool = False) -> list[CheckResult]:
    """All applicable checks for one decision on one scenario."""
    spec = scenario.get("checks", {})
    results = [check_action(spec, action),
               check_follow_up(spec, action, follow_up)]
    if action == "reply":
        results += [
            check_register(spec, reply),
            check_no_repeat(scenario, reply),
            check_question_count(scenario, spec, reply),
            check_length(scenario, spec, reply),
            check_must_mention(spec, reply),
            check_must_not_mention(spec, reply),
            check_no_deflection(spec, reply),
            check_banned(scenario, spec, reply),
            check_script(spec, reply),
            check_hook(spec, reply),
        ]
    return [r for r in results if r is not None]
