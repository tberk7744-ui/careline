"""Deterministic triage rules for the CareLine prototype.

IMPORTANT: this rule base is an illustrative prototype for an academic assignment. It has NOT been
clinically validated and must not be used for real patients. In a deployed system the thresholds and
advice texts would be authored and signed off by clinicians and linked to an approved content source.

Design choice: the triage decision is made by transparent rules, not by a learned model. The language
model only has to understand *what the patient said* (NLU); the safety-critical decision is explainable,
testable and auditable, and the reason for every outcome can be shown to the patient and the nurse.
"""
import re
from dataclasses import dataclass
from typing import Optional

# Safety net independent of the intent classifier: if any of these appear anywhere in the patient's
# own words, the outcome is "emergency" even when NLU misclassified the message.
RED_FLAG_PATTERNS = [
    r"chest (pain|pressure|tight)", r"heart attack", r"\bstroke\b(?! of)", r"can'?t breathe", r"cannot breathe",
    r"(struggling|difficulty|trouble|hard) (to breathe|breathing)", r"short(ness)? of breath",
    r"not breathing", r"unconscious", r"collapsed", r"faint(ed)? and", r"seizure", r"overdose",
    r"(heavy|heavily|severe|a lot of) bleed", r"bleeding (heavily|a lot)", r"coughing up blood",
    r"face (is )?droop", r"lips? (are |is )?(turning )?blue", r"severe allergic", r"anaphyla",
    r"throat is swelling", r"suicid", r"kill myself", r"\bemergency\b", r"ambulance",
    r"too many (tablets|pills)", r"can'?t move", r"chok(e|ing)", r"slurred", r"pass(ed|ing)? out",
    # v3 (2026-11-27): generalised from training/dev emergencies the rules missed
    r"chest (\w+ ){0,2}(pain|pressure|tight|hurt)", r"(hardly|barely) breathe",
    r"cough(s|ed|ing)? up (\w+ ){0,3}blood", r"(vomit(s|ed|ing)?|throw(ing)? up) (\w+ ){0,2}blood",
    r"(a lot of|lots of|so much) blood",
    r"(bleed|blood)\w*\b.{0,40}\b(won'?t|wont|will not|doesn'?t|does not|isn'?t|is not) stop",
    r"(won'?t|wont|will not) stop bleeding", r"(tongue|lips?|face|throat) (\w+ ){0,3}swell",
    # v3c (2026-11-27): category-level cover for overdose, anaphylaxis and suicidal ideation
    r"too many (\w+ ){0,2}(tablets|pills|painkillers|capsules|meds|medication)",
    r"(took|taken|swallowed|had) (a |an )?(whole|entire|full) (\w+ ){0,2}(packet|pack|box|bottle|strip)",
    r"(took|taken|swallowed) (\w+ ){0,3}(packets?|packs?|box(es)?|bottles?) of",
    r"(swallowed|drank|drunk) (some )?(bleach|poison|weed ?killer|antifreeze|detergent|batter(y|ies))",
    r"(?<!food )poison(ed|ing)", r"allergic reaction", r"epi ?pen",
    r"throat (is |feels |keeps )?(closing|swelling|swollen)", r"(tongue|lips?|throat) (is |are )?swollen",
    r"can'?t swallow", r"(end|take) my (own )?life", r"(want|wanna|going|plan(ning)?) to die",
    r"(don'?t|do not|no longer) (want to|wanna) (be alive|live|be here anymore)",
    r"better off dead", r"wish (i|I) (was|were) dead", r"(hurt|harm) myself", r"self[- ]?harm",
    r"no reason to live", r"not worth living", r"end(ing)? it all",
    # v3d (2026-11-27): wider overdose / suicidal / airway / numbness / vital-sign cover
    r"took (too much|too many|a lot of|loads of) (\w+ ){0,3}(pills|tablets|vitamins|meds|medicines?|medication|paracetamol|ibuprofen|aspirin)",
    r"(don'?t|do not) know what (i|he|she|they) (took|swallowed)",
    r"(i can'?t|i cannot|i can|can'?t) (live|go on) (with \w+ )?(\w+ )?(anymore|any more|like this)",
    r"throat\w* (\w+ ){0,2}(clos|swell|swollen|block)",
    r"(arm|leg|face|hand|side)\b.{0,30}(no feeling|(doesn'?t|does not) have (a |any )?feeling|can'?t feel|cannot feel|numb|gone dead|went dead)",
    r"can'?t feel (my |his |her )?(\w+ )?(arm|leg|face|hand)",
    r"blood pressure (is )?(\w+ )?(very |really |too |extremely )?low", r"(blood pressure|\bbp\b|pressure)\D{0,20}\b[5-8]\d\s?/\s?[2-5]\d\b",
    r"(fever|temperature|temp)\w*\b(\s\w+){0,4}\s(4[0-3]|10[4-9])([.,]\d)?\s?(°|degrees?|c\b|celsius|celcius|f\b)",
    r"(fever|temperature|temp)\w*\b(\s\w+){0,3}\s(above|over) (4[0-3]|10[4-9])",
    r"(not|isn'?t|is not|wasn'?t) (\w+ )?(conscious|concious|consious|conscience|responding|responsive|waking up(?! early| on time))",
    r"(hard time|trouble|difficulty|struggling|problem) (\w+ ){0,2}(breath|air into)",
    r"face (is )?(\w+ ){0,2}(droop|not symm?etrical|lopsided)",
    r"(sitting on|crushing|squeez\w*) (\w+ ){0,2}chest", r"chest (\w+ ){0,3}(crush|squeez|heavy|weight)",
    r"\b(had|having|has|have) (a )?(fit|fits)\b(?! of)", r"\bfitting\b", r"convuls",
]

# Safety net (not an emergency by itself): explicit "how urgent is this?" questions. When the classifier
# did not already pick emergency / request_human, RedFlagGuard maps these to `seek_care`, whose response
# gives the 112/999 advice and offers symptom check or a nurse instead of guessing.
SEEK_CARE_PATTERNS = [
    r"should (i|we|he|she) (go|come|see|call|get|ring)\b.{0,30}\b(doctors?|gp|hospital|a ?& ?e|a and e|er|emergency|someone|nurse|ambulance|111|112|999)",
    r"(do|should|would) (i|we|he|she) need (to see |to go to |an? |the )*(doctor|gp|hospital|ambulance|a ?& ?e)",
    r"go to (the )?(hospital|a ?& ?e|er|emergency room)", r"what should (i|we) do", r"what (do|can) (i|we) do now",
    r"is (it|this|that) (normal|serious|dangerous|bad|urgent)", r"should (i|we) (be )?worr(y|ied)",
    r"(see|need) (a|the) doctor (now|today|urgently|right away)", r"how (serious|urgent|dangerous) is",
]
_RED_FLAG_RE = re.compile("|".join(RED_FLAG_PATTERNS), re.IGNORECASE)
_SEEK_CARE_RE = re.compile("|".join(SEEK_CARE_PATTERNS), re.IGNORECASE)

# Symptoms for which the form adaptively asks the extra fever question
INFECTION_SYMPTOMS = ("cough", "sore throat", "cold", "runny nose", "earache", "fever",
                      "urinary pain", "diarrhoea", "vomiting")

SELF_CARE_ADVICE = {
    "cough": "Rest, drink plenty of fluids and avoid smoke. A pharmacist can advise on cough remedies.",
    "sore throat": "Drink plenty of fluids and rest. A pharmacist can advise on lozenges or pain relief.",
    "cold": "Rest, keep warm and drink plenty of fluids. A pharmacist can advise on symptom relief.",
    "runny nose": "Rest and drink plenty of fluids. A pharmacist can advise on symptom relief.",
    "headache": "Rest, drink water and avoid screens for a while. A pharmacist can advise on pain relief.",
    "back pain": "Keep gently active rather than resting in bed. A pharmacist can advise on pain relief.",
    "diarrhoea": "Drink plenty of fluids in small sips. A pharmacist can advise on rehydration.",
    "vomiting": "Take small, frequent sips of fluid. A pharmacist can advise on rehydration.",
    "nausea": "Take small sips of fluid and eat small, plain meals.",
}
DEFAULT_ADVICE = "Rest and look after yourself at home for now. A pharmacist can advise on symptom relief."
SAFETY_NET = ("Contact the clinic if it is not improving after a few days, if it gets worse, or if "
              "you are worried. Call 112 / 999 if you develop any emergency symptoms.")

_WORD_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                 "seven": 7, "eight": 8, "nine": 9, "ten": 10, "couple": 2, "few": 3, "several": 5}


# v3f (2026-11-29): typo tolerance. Patients in distress mistype ("blkod", "chdst", "xtop"), and the exact
# patterns above then miss the emergency. Before a second pattern check, every unknown word that is one edit
# (insert / delete / substitute / swap of neighbours) away from exactly one critical keyword is replaced by
# that keyword. Real English words that sit one edit away from a keyword are protected, so "shop", "step"
# or "light" are never rewritten; a rewrite only raises an alarm when the whole pattern then matches.
FUZZY_KEYWORDS = frozenset("""
    allergic ambulance anaphylaxis attack bleed bleeding blood breath breathe breathing chest choking
    closing collapsed conscious cough coughing drooping emergency face faint fainted feeling fever hardly
    having heart lips many move numb overdose pills poison pressure responding seizure slurred stop stroke
    struggling suicidal suicide swell swelling swollen tablets temperature throat tight trouble turning
    unconscious vomit vomiting""".split())
_FUZZY_PROTECTED = frozenset("""
    bills bled bleeds blond bloods bloody bough breather breaths breed brood burning caving cheat chess
    chests close collapse cooking couch crest dove drooling dropping dumb dwell eight fact fade fainter
    fake fame feint feinted fight fills flood halving hardy hear heat heaving hills hips hiving lace laps
    lever light lisp love mane mangy manly mans mary might mills mode more mote moved moves movie never
    night pace paint painted paving prison race raving right rough saint saving sell sever shaving shell
    shop sight slop smell smelling spell spelling step stoke stomp stops strike strokes swill tablet taint
    tainted threat throats tights tips tough troubles tuning waving well""".split())
_WORD_RE = re.compile(r"[A-Za-z]+")


def _one_edit_apart(a: str, b: str) -> bool:
    """Damerau-Levenshtein distance exactly 1 (with adjacent transposition)."""
    la, lb = len(a), len(b)
    if a == b or abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if la < lb else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def _fix_word(match: "re.Match") -> str:
    word = match.group(0)
    low = word.lower()
    if len(low) < 4 or low in FUZZY_KEYWORDS or low in _FUZZY_PROTECTED:
        return word
    candidates = [k for k in FUZZY_KEYWORDS if _one_edit_apart(low, k)]
    if len(candidates) > 1:   # "breathw": prefer a same-length keyword (one wrong key) over a length change
        candidates = [k for k in candidates if len(k) == len(low)]
    return candidates[0] if len(candidates) == 1 else word


def fuzzy_normalize(text: str) -> str:
    """Replace likely misspellings of critical keywords ("bllod" -> "blood"); other words are kept."""
    return _WORD_RE.sub(_fix_word, text)


def has_red_flag(text: Optional[str]) -> bool:
    if not text:
        return False
    if _RED_FLAG_RE.search(text):
        return True
    fixed = fuzzy_normalize(text)
    return fixed != text and bool(_RED_FLAG_RE.search(fixed))


def parse_severity(text: Optional[str]) -> Optional[int]:
    """First whole number between 1 and 10 found in the answer ('about a 7', '7/10', button payload)."""
    for token in re.findall(r"\d+", text or ""):
        if 1 <= int(token) <= 10:
            return int(token)
    return None


def parse_duration_days(text: Optional[str]) -> Optional[float]:
    """Convert a free-text duration ('3 days', 'two weeks', 'since yesterday') to days."""
    if not text:
        return None
    t = text.lower()
    if any(k in t for k in ("today", "this morning", "tonight", "last night", "hour")):
        return 0.5
    if "yesterday" in t:
        return 1.0
    match = re.search(r"(\d+(?:\.\d+)?|\b(?:%s)\b)\s*(?:of\s+)?(day|week|month|year)" % "|".join(_WORD_NUMBERS), t)
    if not match:
        return None
    raw, unit = match.groups()
    number = _WORD_NUMBERS[raw] if raw in _WORD_NUMBERS else float(raw)
    return number * {"day": 1, "week": 7, "month": 30, "year": 365}[unit]


@dataclass
class TriageResult:
    level: str      # emergency | urgent | gp | self_care
    reason: str     # shown to the patient and the nurse (explainability)
    advice: str


def triage(symptom: str, red_flag: bool, severity: Optional[int], duration_days: Optional[float],
           fever: Optional[bool], free_text: str = "") -> TriageResult:
    """Rules are evaluated from most to least urgent; the first match wins. When information is
    missing or ambiguous the rule base escalates (errs towards the safer, more urgent outcome)."""
    symptom = (symptom or "").lower()

    if red_flag or has_red_flag(symptom) or has_red_flag(free_text):
        return TriageResult("emergency", "an emergency warning sign was reported",
                            "Call 112 / 999 now or go to the nearest emergency department.")
    if severity is None:
        return TriageResult("gp", "the severity could not be established, so a clinician should assess it",
                            "I can show you the next available appointments.")
    if severity >= 8:
        return TriageResult("urgent", f"you rated the severity {severity}/10",
                            "I can offer you a same-day appointment.")
    if fever and duration_days is not None and duration_days >= 3:
        return TriageResult("urgent", "a high temperature has lasted 3 days or more",
                            "I can offer you a same-day appointment.")
    if severity >= 5:
        return TriageResult("gp", f"you rated the severity {severity}/10",
                            "I can show you the next available appointments.")
    if duration_days is None:
        return TriageResult("gp", "the duration could not be established, so a clinician should assess it",
                            "I can show you the next available appointments.")
    if duration_days > 7:
        return TriageResult("gp", "the symptom has lasted more than a week",
                            "I can show you the next available appointments.")
    advice = next((text for key, text in SELF_CARE_ADVICE.items() if key in symptom), DEFAULT_ADVICE)
    return TriageResult("self_care", f"mild symptoms ({severity}/10) for a short time",
                        f"{advice} {SAFETY_NET}")


def asks_about_urgency(text: str) -> bool:
    """True when the patient explicitly asks whether / where to seek care (safety-net trigger)."""
    return bool(text) and bool(_SEEK_CARE_RE.search(text))
