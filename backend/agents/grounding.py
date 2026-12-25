"""
Deterministic grounding check: does the email only claim things that exist in the research or the sender profile?

This does not ask a model anything. It catches the most damaging kind of hallucination in cold email:
a number ("cut costs 40%") or a name ("like Stripe does") that appears in the draft but nowhere in the
source material. It is deliberately strict. A false alarm costs you a quick human look; a miss costs you
credibility with a founder.

Known limit: it checks against the extracted research, not the raw website. If the research step itself
misread the site, the checker cannot know.
"""
import json
import re

# Acronyms and generic terms that are not claims.
ALLOWED_CAPS = {
    "AI", "API", "APIs", "SaaS", "B2B", "B2C", "CRM", "LLM", "LLMs", "SDK", "MVP", "ROI", "SQL", "PDF",
    "CSV", "UI", "UX", "HR", "IT", "US", "UK", "I", "I'd", "I'll", "I'm", "I've",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
}
# Time words people use when proposing a next step ("15 minutes", "a week"). Small numbers with these are fine.
TIME_UNIT = r"(?:min|mins|minute|minutes|hour|hours|day|days|week|weeks)"
NUMBER_RE = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|x|k|m|b))?(?![\w])", re.IGNORECASE)
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'\u2019+#.&-]*")
_NUM_WORDS = (r"(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|"
              r"ninety|hundred|thousand|million)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?")
# Claims that carry a quantity without using digits ("sixty percent", "by half", "dozens of teams").
QUANTITY_PATTERNS = [
    re.compile(rf"\b{_NUM_WORDS}\s+(?:percent|per cent|times)\b", re.IGNORECASE),
    re.compile(r"\bby half\b|\bin half\b(?! an?\b)|\bhalf the (?:time|cost|effort)\b|\btenfold\b|\b(?:doubled|tripled)\b|\btwice as\b", re.IGNORECASE),
    re.compile(r"\b(?:dozens|hundreds|thousands|millions) of\b", re.IGNORECASE),
]


# Ordinary words that start a sentence. Any other capitalized first word is treated as a possible name.
OPENERS = set("""a an and any are as at both but by can congrats congratulations could curious did do does
for from great happy has have hello hey hi how if in is it its just let lets many maybe most my no noticed
not now of on one open or our quick read reading saw should since so some sorry teams thank thanks that
the their then there these they this those to two want was we were what when where which while who why
will with worth would yes you your best cheers regards looking building built love loved seeing also here
happy mind interested short last following bumping checking totally understand feel no-worries""".split())
# "saved you three hours", "cut 5 days": a result claim, not a proposed meeting length.
SAVING_RE = re.compile(rf"\b(?:save[sd]?|saving|cuts?|cutting|reduc\w+)\b[^.!?]{{0,30}}?\b(?:\d+|{_NUM_WORDS})[\s-]+{TIME_UNIT}\b",
                       re.IGNORECASE)


def _corpus(*sources) -> str:
    parts = []
    for s in sources:
        parts.append(s if isinstance(s, str) else json.dumps(s, ensure_ascii=False))
    return " ".join(parts).lower()


def _norm_number(token: str) -> str:
    return re.sub(r"[\s,$]", "", token.lower())


def _sentences(text: str):
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def find_ungrounded(body: str, *sources) -> list[str]:
    """Return a list of human-readable problems. Empty list means every number and name is backed by a source."""
    corpus = _corpus(*sources)
    corpus_words = set(WORD_RE.findall(corpus))
    corpus_numbers = {_norm_number(n) for n in NUMBER_RE.findall(corpus)}
    problems = []

    for m in NUMBER_RE.finditer(body):
        raw = m.group(0)
        num = _norm_number(raw)
        if num in corpus_numbers:
            continue
        digits = re.sub(r"\D", "", num)
        after = body[m.end(): m.end() + 14].lower()
        if digits and int(digits[:6]) <= 30 and re.match(rf"[\s-]*{TIME_UNIT}\b", after):
            continue  # "15 minutes", "2 weeks": a proposed next step, not a claim
        problems.append(f"ungrounded number: '{raw.strip()}'")

    for pattern in [*QUANTITY_PATTERNS, SAVING_RE]:
        for m in pattern.finditer(body):
            phrase = m.group(0).lower()
            if phrase not in corpus:
                problems.append(f"ungrounded quantity claim: '{m.group(0)}'")

    seen = set()
    for sentence in _sentences(body):
        words = WORD_RE.findall(sentence)
        for i, w in enumerate(words):
            clean = re.sub(r"['\u2019]s$", "", w.strip(".,;:!?'\"()"))  # "Lindqvist's" -> "Lindqvist"
            if not clean or clean in ALLOWED_CAPS or (i == 0 and clean.lower() in OPENERS):
                continue
            is_name = clean[0].isupper() and len(clean) > 1
            if is_name and clean.lower() not in corpus_words and clean.lower() not in seen:
                seen.add(clean.lower())
                problems.append(f"ungrounded name: '{clean}'")
    return problems
