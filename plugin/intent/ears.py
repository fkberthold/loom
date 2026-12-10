"""Strict EARS parser for the requirements record.

Stdlib only. Two layers, kept apart on purpose:

  parse()   A deterministic grammar check. A requirement either parses into
            EARS slots or it doesn't. This layer is the gate.
  smells()  Deterministic lexical warnings (weak words, compound responses,
            passive voice, length). Advisory, because word lists misfire.

Derived from the research prototype (Mavin et al., RE'09, and
alistairmavin.com/ears).

Grammar (Loom strict profile):

  req    := [WHERE ","] [WHILE ","] [WHEN ","] [IF ", then"] SYSTEM "shall" ["not"] RESPONSE "."
  WHERE  := "Where " clause
  WHILE  := "While " clause   ("During" is a synonym, RE'09 s4.5)
  WHEN   := "When " clause
  IF     := "If " clause      (must be followed by ", then")
  SYSTEM := "the " <a term from the glossary the caller passes in>
  clause := text with no comma

Clause order is fixed (Where, While, When, If), each at most once. When and If
may appear together, as in the RE'09 paper.

The caller passes the glossary. The record writes system names as glossary
terms in caps ("the SKILL shall"). The match against the glossary ignores
case, so "the skill" also matches the term SKILL. The leading "the" is
required. `Parsed.system` keeps the name as written.
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional, Set


WRONG_MODALS = re.compile(r"\b(should|must|will|may|might|could|needs to|has to)\b", re.I)
WEAK_WORDS = re.compile(
    r"\b(quickly|fast|slow|user-friendly|appropriate(ly)?|graceful(ly)?|easy|easily|"
    r"obvious(ly)?|about|approximately|around|near|as needed|if possible|etc|and/or|"
    r"some|several|various|normally|usually|typically|robust|efficient(ly)?|flexible|"
    r"minimal|adequate(ly)?|sufficient(ly)?|reasonable|timely|for a while|good|better)\b",
    re.I,
)
# Regular participles by suffix, plus the common irregular ones the suffix misses.
IRREGULAR_PARTICIPLES = (
    "bent bought brought built caught cut dealt done drawn fed felt fled found "
    "got grown held hit hung hurt kept known laid led left lent let lost made "
    "meant met paid put read run said sat sent set shed shot shown shut sold "
    "sought spent spread struck stuck taught thought thrown told torn understood "
    "won worn")
PASSIVE = re.compile(
    r"^(not )?be (\w+(ed|en)|" + "|".join(IRREGULAR_PARTICIPLES.split()) + r")(?![\w-])", re.I)
MAX_WORDS = 35

CLAUSE_KEYWORDS = [
    ("where", re.compile(r"^Where\s+", re.I)),
    ("while", re.compile(r"^(While|During)\s+", re.I)),
    ("when", re.compile(r"^When\s+", re.I)),
    ("if", re.compile(r"^If\s+", re.I)),
]


@dataclass
class Parsed:
    ok: bool
    errors: List[str] = field(default_factory=list)
    pattern: str = ""
    where: str = ""
    while_: str = ""
    when: str = ""
    if_: str = ""
    system: str = ""
    negated: bool = False
    response: str = ""


def _pattern_name(p: Parsed) -> str:
    present = [k for k, v in (("where", p.where), ("while", p.while_), ("when", p.when), ("if", p.if_)) if v]
    if not present:
        return "ubiquitous"
    if len(present) > 1:
        return "complex(" + "+".join(present) + ")"
    return {
        "where": "optional-feature",
        "while": "state-driven",
        "when": "event-driven",
        "if": "unwanted-behaviour",
    }[present[0]]


def parse(text: str, systems: Set[str]) -> Parsed:
    """Strict parse. Returns Parsed with ok=False and reasons on failure."""
    p = Parsed(ok=False)
    s = " ".join(text.split())  # normalise whitespace
    glossary = {x.strip().lower() for x in systems}

    if not s:
        p.errors.append("EMPTY")
        return p
    if not s.endswith("."):
        p.errors.append("NO_FINAL_PERIOD: one requirement is one sentence ending in '.'")
    body = s[:-1] if s.endswith(".") else s
    if re.search(r"[.;:!?]\s", body) or ";" in body:
        p.errors.append("MULTI_SENTENCE: more than one sentence or a semicolon")

    shall_count = len(re.findall(r"\bshall\b", body, re.I))
    if shall_count == 0:
        p.errors.append("NO_SHALL: EARS requires 'shall'")
    elif shall_count > 1:
        p.errors.append("MULTI_SHALL: more than one 'shall' (split into separate requirements)")
    if WRONG_MODALS.search(body):
        p.errors.append(f"WRONG_MODAL: '{WRONG_MODALS.search(body).group(0)}' (use 'shall' only)")

    if shall_count != 1:
        return p

    head, response = re.split(r"\bshall\b", body, maxsplit=1, flags=re.I)
    head = head.strip()
    response = response.strip()
    if re.match(r"^not\b", response, re.I):
        p.negated = True
        response = response[3:].strip()
    p.response = response
    if not response:
        p.errors.append("EMPTY_RESPONSE")

    # Split the head into comma-separated preamble clauses plus the subject.
    parts = [x.strip() for x in head.split(",")]
    subject = parts[-1]
    clauses = parts[:-1]

    # ", then" belongs to the IF clause: "If X, then the S shall".
    then_used = False
    if re.match(r"^then\s+", subject, re.I):
        then_used = True
        subject = re.sub(r"^then\s+", "", subject, flags=re.I)

    order_index = -1
    for clause in clauses:
        matched = False
        for idx, (name, rx) in enumerate(CLAUSE_KEYWORDS):
            if rx.match(clause):
                matched = True
                if idx <= order_index:
                    p.errors.append(f"CLAUSE_ORDER: '{name}' out of order or repeated (order is Where, While, When, If)")
                order_index = max(order_index, idx)
                text_ = rx.sub("", clause).strip()
                if not text_:
                    p.errors.append(f"EMPTY_CLAUSE: {name}")
                setattr(p, {"where": "where", "while": "while_", "when": "when", "if": "if_"}[name], text_)
                break
        if not matched:
            p.errors.append(f"UNKNOWN_CLAUSE: '{clause}' does not start with Where/While/When/If (or contains a comma)")

    if p.if_ and not then_used:
        p.errors.append("IF_WITHOUT_THEN: unwanted-behaviour needs 'If <trigger>, then the <system> shall'")
    if then_used and not p.if_:
        p.errors.append("THEN_WITHOUT_IF")

    m = re.match(r"^the\s+(.+)$", subject, re.I)
    if not m:
        p.errors.append(f"BAD_SUBJECT: '{subject}' (subject must be 'the <system name>')")
    else:
        name = m.group(1).strip()
        p.system = name
        if name.lower() == "system":
            p.errors.append("GENERIC_SYSTEM: 'the system' is ambiguous here, name the component")
        elif name.lower() not in glossary:
            p.errors.append(f"UNKNOWN_SYSTEM: '{name}' is not in the declared system glossary")

    if clauses == [] and not m and s[:1].islower():
        p.errors.append("LOWERCASE_START")

    p.pattern = _pattern_name(p)
    p.ok = not p.errors
    return p


def smells(text: str, parsed: Optional[Parsed] = None) -> List[str]:
    """Advisory lexical warnings. Word lists misfire, so these don't gate."""
    out = []
    s = " ".join(text.split())
    for m in WEAK_WORDS.finditer(s):
        out.append(f"WEAK_WORD: '{m.group(0)}'")
    if parsed and parsed.response:
        if re.search(r"\band\b|\bor\b", parsed.response):
            out.append("COMPOUND_RESPONSE: 'and'/'or' in the response (one behaviour per requirement?)")
        if PASSIVE.match(parsed.response):
            out.append("PASSIVE_RESPONSE: 'shall be <participle>' hides the actor")
    n = len(s.split())
    if n > MAX_WORDS:
        out.append(f"LONG: {n} words (> {MAX_WORDS})")
    return out
