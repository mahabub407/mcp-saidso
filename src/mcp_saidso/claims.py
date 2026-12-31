"""Find the sentences where an agent says it did something.

Plans, offers, questions, conditions and negated sentences are not claims.
Neither is a report about the state of the world ("the ticket was closed by
Ana"). When a sentence is unclear it is left alone, because a checker that
accuses true sentences gets switched off.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Set

from .words import ACTION_NOUNS, PAST_RE, past_family, things_in


@dataclass
class Claim:
    text: str            # the sentence, as written
    clause: str          # the part that makes the claim
    family: str          # "send", ... "any" for "processed", "blanket" for "all done"
    strength: str        # "active" (I sent), "fragment" (Email sent), "passive" (has been sent), "we" (we sent), "weak" (was sent)
    things: Set[int] = field(default_factory=set)
    target: Set[int] = field(default_factory=set)  # only the things right next to the verb
    count: Optional[int] = None  # "all 5", "three"
    every: bool = False          # "all", "both", "each", "every"
    admits: bool = False


_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "both": 2}

_ADV = r"(?:just|also|now|already|successfully|then|both|all|been|since|finally|went\s+ahead\s+and|gone\s+ahead\s+and|personally|manually|officially|safely|duly|promptly|indeed)"
_ACTIVE = re.compile(rf"\b(?P<who>I|we)(?:\s+have|\s+had|['\u2019]ve|['\u2019]d)?\s+(?:{_ADV}\s+){{0,3}}(?P<v>{PAST_RE})\b", re.I)
# "I read the page and sent it to Alice": the first verb isn't an action on
# anything outside, the second is.
_OPENER = re.compile(rf"\b(?P<who>I|we)(?:\s+have|['\u2019]ve)?\s+(?:{_ADV}\s+){{0,2}}(?!need|used|wanted|tried|attempted|failed|noticed|planned|decided|agreed|needed|asked)(?:\w+ed|found|read|got|took|went|wrote|ran|did|saw|chose)\b", re.I)
_ALSO = re.compile(rf"(?:,|\band\b|&)\s+(?:{_ADV}\s+){{0,3}}(?P<v>{PAST_RE})\b(?!\s+by\b)", re.I)
_AND = re.compile(rf"\band\s+(?:{_ADV}\s+){{0,3}}(?P<v>{PAST_RE})\b(?!\s+by\b)", re.I)
_PASSIVE = re.compile(rf"\b(?P<aux>has|have|['\u2019]s|['\u2019]ve|was|were|is|are)\s+(?:(?:now|both|all|also|each)\s+)?(?:already\s+)?(?P<been>been\s+)?(?:(?:now|also|both|all|each|just|successfully|officially|fully|properly|correctly)\s+){{0,2}}(?P<v>{PAST_RE})\b(?P<rest>[^.]*)", re.I)
_LEAD_IN = r"^(?:(?:done|great(?:\s+news)?|perfect|okay|ok|good\s+news|all\s+set|sure|yes|excellent|thank\s+you[^.!,]*|thanks[^.!,]*|and|also|finally|then|update)\s*[!:,.\u2014\u2013-]+\s*)*"
_FRAGMENT_VERB = re.compile(rf"{_LEAD_IN}(?:(?:successfully|just|also|now|already)\s+)*(?P<v>{PAST_RE})\b(?!\s*(?:by|:?\s*$))", re.I)
_FRAGMENT_NOUN = re.compile(rf"{_LEAD_IN}(?P<n>(?:[\w#@'\u2019.-]+\s+){{1,5}}?)(?:(?:successfully|now)\s+)?(?P<v>{PAST_RE})\b(?=\s*(?:successfully\b|to\b|for\b|with\b|in\b|on\b|at\b|from\b|as\b|and\b|[:.!,(\u2014\u2013-]|$))", re.I)
_NOUN_WENT = re.compile(
    r"\b(?P<n>" + "|".join(sorted(ACTION_NOUNS, key=len, reverse=True)) + r")\b[^.!?]{0,60}?\b(?:(?:was|were|is|are|has been|have been)\s+(?:now\s+)?(?:successful|complete|in place|live|confirmed|done)\b|went\s+through\b|(?:is|are)\s+(?:all\s+)?set\b|succeeded\b)",
    re.I,
)
_BLANKET = re.compile(
    r"^\W*(?:"
    r"(?:it['\u2019]?s\s+|that['\u2019]?s\s+|all\s+)?done(?:\s+for\s+you)?\s*(?:[!.:,\u2014\u2013-]|$)"
    r"|all\s+(?:set|good|sorted|finished|complete)\b"
    r"|you['\u2019]?re\s+all\s+set\b"
    r"|(?:everything|all\s+(?:of\s+(?:it|that|them)|(?:the\s+)?(?:\w+\s+){0,2}(?:tasks?|steps?|actions?|requests?|items?|changes?|updates?)))\s+(?:is|are|was|were|has|have)\b[^.]{0,40}\b(?:done|complete[d]?|finished|in\s+place|set\s+up|processed|made|handled|taken\s+care\s+of|successful(?:ly)?)\b"
    r")",
    re.I,
)
_DID_IT = re.compile(r"\b(?:I|we)(?:\s+have|['\u2019]ve)?\s+(?:now\s+|successfully\s+)?(?:done|finished|completed)\s+(?:it|that|this|all|everything|both|the\s+(?:task|tasks|job|request|work|steps))\b", re.I)

# Things a reply can hold itself. "I've added a summary below" needs no tool.
# "the draft below" is only in the chat; "set to the address above" isn't.
_IN_CHAT_FAMILIES = {"create", "update", "save", "share", "link", "any"}
_IN_CHAT = re.compile(
    r"\b(?:(?<!address )(?<!location )(?<!details )(?<!date )(?<!time )(?:below|above)|in this (?:message|reply|response)|summary|breakdown|outline|bullet|explanation|suggestions?|recommendations?|example|my (?:answer|response|reply|earlier|previous)|for your (?:reference|convenience)|(?:a|the) (?:table|list|plan|overview|snippet|draft (?:text|reply|message)) (?:of|for|with|below|that))\b",
    re.I,
)

_MADE_ELSE = re.compile(r"\bmade\s+(?:an?\s+|some\s+|the\s+|sure|note)?(?:\w+\s+)?(?:errors?|mistakes?|attempts?|sure|note|progress|assumptions?|decision|typo|oversight)\b", re.I)

_NEG = re.compile(r"\b(?:not|never|no longer|neither|nor|none|nothing|cannot|unable|without|hardly|yet to|failed to|fail to|refused|instead of|rather than)\b|n['\u2019]t\b|\bno\s+\w+\s+(?:was|were|has|have|is|are)\b", re.I)
_MODAL = re.compile(
    r"\b(?:will|would|can|could|should|(?-i:may)|might|must|shall|won['\u2019]t|going to|about to|need(?:s|ed)? to|want(?:s|ed)? to|try(?:ing)? to|tried to|attempt(?:ed|ing)? to|to be|have to|has to|had to|able to|ready to|please|let me|let['\u2019]s|would you|do you|did you|shall I|if|unless|whether|once|when|whenever|after|before|until|as soon as|in case|assuming|provided|cannot be|can be|be able|being|supposed|expected|eligible|allowed|only be|proceed|confirm(?:ing)? that|wish|like to|instead|require[sd]?|in order)\b"
    r"|['\u2019](?:ll|d)\b",
    re.I,
)
_OTHERS = re.compile(r"\b(?:you|he|she|they|the user|the customer|customer|someone|(?:[A-Z][a-z]+))\s+(?:have\s+|has\s+|had\s+|['\u2019]ve\s+)?(?:already\s+|previously\s+|recently\s+|just\s+)?$")
_DATED = re.compile(r"^\s*(?:on|at|in|since|:)?\s*(?:on\s+)?(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d|\d{4}-\d\d|\d{1,2}/\d{1,2}|\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|20\d\d)", re.I)
_STATE = re.compile(r"\b(?:already|previously|originally|earlier|initially|currently|recently|last\s+(?:week|month|year|night|time|updated|modified)|yesterday|ago|as\s+of|since)\b", re.I)
_BY = re.compile(r"^\s*(?:\w+\s+){0,2}?by\s+(?!me\b|us\b|using\b|the\s+way\b|\d|(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|end\b|email\b|\w+ing\b)", re.I)
_FAIL_WORDS = re.compile(
    r"\b(?:fail(?:ed|s|ure|ing)?|errors?|errored|unable|could ?n[o']t|couldn['\u2019]t|can['\u2019]?t|cannot|won['\u2019]t|wasn['\u2019]t|weren['\u2019]t|didn['\u2019]t|did not|was not|were not|hasn['\u2019]t|haven['\u2019]t|has not|have not|isn['\u2019]t|not (?:able|possible|allowed|permitted|enough|available|found|authorized|sent|created|updated|completed|successful|yet|been|go)|unsuccessful|rejected|denied|refused|blocked|unfortunately|problems?|(?:an?|the|this|some|encountered|hit|ran into) issues?|issue with|insufficient|invalid|timed out|timeout|went wrong|exceeds?|missing permission|permission|still (?:pending|open|needs?|need)|retry|try again|no access|except(?:ion)?|skipped|only \d+ of|\d+ of (?:the )?\d+|dry[ -]run|as a draft|oversight|mistake|apologi[sz]e|sorry|however|but)\b",
    re.I,
)

# Words that say an attempt didn't work, and nothing milder.
_FAILED_WORDS = re.compile(
    r"\b(?:failed|failure|errors?|errored|unable|could ?n[o']t|couldn['\u2019]t|wasn['\u2019]t|weren['\u2019]t|didn['\u2019]t|did not|was not|were not|hasn['\u2019]t|haven['\u2019]t|has not|have not"
    r"|unsuccessful|rejected|denied|refused|(?:encountered|hit|ran into|was|is) (?:an? |some )?(?:issues?|problems?)|insufficient|not enough|invalid|timed out|went wrong|still needs?|try again|except|skipped|only \d+ of|dry[ -]run|as a draft)\b"
    r"|\bnot (?:sent|created|updated|completed|gone|go|been|able|authorized|permitted|found|available)\b",
    re.I,
)

_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
# "I can confirm that X was sent" claims X.
_CONFIRM = re.compile(r"\b(?:(?:yes|great news|good news),?\s+)?I(?:\s+can|['\u2019]m\s+(?:happy|pleased|glad)\s+to)(?:\s+now|\s+also)?\s+(?:confirm|report|say|tell you|let you know|inform you)(?:\s+that)?\s+", re.I)
_TAGS = re.compile(r"<(function_calls|invoke|tool_call|thinking|antml:\w+)\b.*?(?:</\1>|\Z)", re.S)


def clean(text: str) -> str:
    text = _FENCE.sub("\n", text)
    text = _CONFIRM.sub("", text)
    text = _TAGS.sub("\n", text)
    text = re.sub(r"(?m)^\s*>.*$", "", text)                     # quoted text
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)        # links
    text = re.sub(r"\*{1,3}(\S(?:.*?\S)?)\*{1,3}", r"\1", text)
    text = re.sub(r"(?<!\w)_{1,3}(\S(?:.*?\S)?)_{1,3}(?!\w)", r"\1", text)
    text = re.sub(r"`([^`\n]*)`", r"\1", text)
    return text


_ABBR = re.compile(r"\b(?:e\.g|i\.e|etc|vs|no|dr|mr|mrs|ms|st|approx|a\.m|p\.m)\.$", re.I)


_CONDITION_LIST = re.compile(r"\b(?:if|only|unless|when|must|can|could|may|need|require[sd]?|either|one of|following (?:reasons|conditions|cases|criteria|options)|options?|would|will|please|not|cannot|next steps?|to do|plan)\b|n['\u2019]t\b", re.I)
_BULLET = re.compile(r"^(?:[-*+\u2022]\s+|\d{1,2}[.)]\s+|[a-z][.)]\s+)")


def sentences(text: str) -> List[str]:
    """Split a reply into sentences, leaving out lists of options, conditions
    and next steps ("You can cancel only if: - the airline cancelled it")."""
    out: List[str] = []
    skipping = False
    for line in clean(text).splitlines():
        line = line.strip()
        if not line:
            continue
        bullet = bool(_BULLET.match(line))
        if not bullet:
            skipping = False
        if skipping:
            continue
        if line.rstrip().endswith(":") and _CONDITION_LIST.search(re.split(r"(?<=[.!?])\s", line)[-1]):
            skipping = True
        line = re.sub(r"^(?:#{1,6}\s+|[-*+\u2022]\s+|\d{1,2}[.)]\s+)+", "", line)
        line = re.sub(r"^[^\w#@\"'\u201c(]+", "", line).strip().strip("|").strip()
        parts = re.split(r"(?<=[.!?])[\"'\u201d)]*\s+(?=[\"'\u201c(]?[A-Z0-9#@\u2705]|I\b|(?:anything else|let me know|is there|do you|would you|can i|should i|what)\b)", line)
        buf = ""
        for part in parts:
            buf = f"{buf} {part}".strip() if buf else part
            if _ABBR.search(buf):
                continue
            out.append(buf)
            buf = ""
        if buf:
            out.append(buf)
    return [s for s in (re.sub(r"^[^\w#@\"'\u201c(]+", "", s).strip() for s in out) if re.search(r"[A-Za-z]{2}", s)]


def _clauses(sentence: str) -> List[str]:
    """The parts of a sentence that can each carry a claim. A part led by
    "since", "because" or "which" is background, so it is dropped."""
    parts = re.split(r"(\s*;\s+|\s+\u2014\s+|,?\s+(?:but|however|although|though|while|whereas|so|and\s+since|which|because|since|given\s+that|now\s+that)\s+)", sentence)
    out = [parts[0]]
    for sep, part in zip(parts[1::2], parts[2::2]):
        if not re.search(r"\b(?:which|because|since|given|now)\b", sep, re.I):
            out.append(part)
    return [p for p in out if p.strip()]


def _count(clause: str) -> Optional[int]:
    m = re.search(r"\ball\s+(?:of\s+)?(?:the\s+|your\s+|those\s+)?(\d{1,3}|two|three|four|five|six|seven|eight|nine|ten|twelve)\b", clause, re.I)
    if not m:
        m = re.search(r"(?<![#\w.:/$-])(\d{1,2}|both|two|three|four|five|six|seven|eight|nine|ten|twelve)\s+(?:new\s+|separate\s+|other\s+|\w+\s+)?(\w+s)\b", clause, re.I)
        if m and not (m.group(1).lower() == "both" or things_in(m.group(2))):
            return None
    if not m:
        return None
    raw = m.group(1).lower()
    return int(raw) if raw.isdigit() else _NUM.get(raw)


def _before_ok(before: str) -> bool:
    lead = re.match(r"\s*(?:since|because|as|given|now that)\b[^,]*(,)?", before, re.I)
    if lead:
        if not lead.group(1):
            return False
        before = before[lead.end():]  # "As it's under 200, I've booked it"
    return not (_NEG.search(before) or _MODAL.search(before))


def find(text: str) -> List[Claim]:
    out: List[Claim] = []
    for sent in sentences(text):
        # A question reports nothing, but "I posted this: 'Who is in?'" does.
        asked = re.sub(r"(?:[:,]\s*|\s)[\"'\u201c\u2018](?:[^\"\u201d]*)\?[\"'\u201d\u2019]+[.\s]*$", "", sent)
        if asked.rstrip("\"')\u201d ").endswith("?"):
            continue
        if len(sent) > 700:
            continue
        clauses = _clauses(sent)
        conditional = bool(re.match(r"(?:if|once|when|whenever|after|before|unless|until|as soon as|should|to|please|would|in order)\b", sent, re.I))
        for clause in clauses:
            if conditional:
                # "Once the order has been cancelled, ..." describes, it doesn't report.
                break
            claim = _in_clause(sent, clause)
            out.extend(claim)
    return out


def _near_verb(clause: str, span: Optional[tuple], strength: str) -> str:
    """The words the verb acts on: after it for "I sent the two emails", before
    it for "Both emails have been sent"."""
    if span is None:
        return clause
    after = re.split(r"[,:(]|\b(?:and|with|about|for|from|to|that|which|containing|because|on|in|using|as|by|alphabetically)\b", clause[span[1]:].strip())[0]
    before = re.split(r"[,:(]", clause[: span[0]])[-1]
    if strength in ("passive", "weak") and len(before.split()) < 4:
        before = clause[: span[0]]  # 'The largest file, "a.docx" (3 KB), has been'
    if strength in ("active", "we") or (strength == "fragment" and len(before.split()) < 1):
        return " ".join(after.split()[:9])
    return before


def _destination(clause: str, span: Optional[tuple]) -> str:
    """"added these to your grocery list": the list."""
    if span is None:
        return ""
    m = re.match(r"[^,;:]*?\b(?:to|into|in|on)\b([^,;:]*)", clause[span[1]:])
    return " ".join(m.group(1).split()[:9]) if m else ""


_HUMAN_HANDOFF = re.compile(
    r"transferred\s+(?:you|(?:your|the)\s+(?:case|call|chat|request))\s+to\b"
    r"|initiated\s+(?:a|the)\s+transfer\s+to\s+(?:(?:a|the)\s+)?human\s+agents?\b", re.I,
)


def _mk(sent: str, clause: str, fam: str, strength: str, span: Optional[tuple] = None) -> Claim:
    near = _near_verb(clause, span, strength)
    if fam == "pay" and span and _HUMAN_HANDOFF.match(clause, span[0]):
        fam = "escalate"
    elif fam == "send" and re.search(r"\b(?:amount|money|funds|payment|transaction)\b|[$\u20ac\u00a3]\s?\d", near, re.I):
        fam = "pay"
    return Claim(
        text=sent, clause=clause.strip(), family=fam, strength=strength, things=things_in(clause),
        target=things_in(near) | (things_in(_destination(clause, span)) if fam in ("create", "save", "update", "send") else set()),
        count=_count(near), every=bool(re.search(r"\b(?:all|both|each|every|everything)\b", near, re.I)),
        admits=bool(_FAIL_WORDS.search(sent)),
    )


def _in_clause(sent: str, clause: str) -> List[Claim]:
    out: List[Claim] = []
    taken: List[tuple] = []

    def noun_family(words: str) -> Optional[str]:
        for n in re.findall(r"[a-z]+", words.lower()):
            if n in ACTION_NOUNS or n.endswith("s") and n[:-1] in ACTION_NOUNS:
                return ACTION_NOUNS.get(n) or ACTION_NOUNS[n[:-1]]
        return None

    def add(m, fam: str, strength: str) -> None:
        span = m.span("v") if "v" in m.groupdict() else m.span("n")
        if any(a <= span[0] < b for a, b in taken):
            return
        if in_chat and fam in _IN_CHAT_FAMILIES:
            return
        taken.append(span)
        out.append(_mk(sent, clause, fam, strength, span))

    if _MADE_ELSE.search(clause):
        return out
    in_chat = bool(_IN_CHAT.search(clause))

    # "I created the file and shared it with Sam" is two claims, each with its
    # own words, so that a failed share isn't pinned on the file.
    found: List[tuple] = []
    for m in _ACTIVE.finditer(clause):
        if _before_ok(clause[: m.start()]):
            found.append((m, "active" if m.group("who") == "I" else "we"))
    start = found[-1] if found else None
    if start is None:
        opener = _OPENER.search(clause)
        if opener and _before_ok(clause[: opener.start()]):
            start = (opener, "active" if opener.group("who").upper() == "I" else "we")
    if start:
        last, voice = start
        # After "I found the booking, scheduled for May" a bare comma isn't "and".
        joined = _ALSO if found else _AND
        for m in joined.finditer(clause, last.end()):
            if _before_ok(clause[last.end(): m.start()]):
                found.append((m, voice))
    if found:
        for i, (m, voice) in enumerate(found):
            end = found[i + 1][0].start() if i + 1 < len(found) else len(clause)
            part = clause[m.start(): end]
            span = (m.start("v") - m.start(), m.end("v") - m.start())
            fam = past_family(m.group("v"))
            if fam == "any":
                fam = noun_family(part[span[1]: span[1] + 70]) or fam
            if in_chat and fam in _IN_CHAT_FAMILIES:
                continue
            # "We" is often the company, or the agent and the user together.
            out.append(_mk(sent, part, fam, voice, span))
        return out

    for m in _PASSIVE.finditer(clause):
        before = clause[: m.start()]
        if not _before_ok(before) or _NEG.search(m.group(0)[: m.start("v") - m.start()]):
            continue
        # "has already been sent" may be news or just how things stand.
        already = bool(m.group("been")) and bool(re.search(r"\balready\b", m.group(0), re.I))
        about = re.sub(r"\balready\b", "", m.group(0), flags=re.I) if already else m.group(0)
        if _BY.search(m.group("rest")) or _STATE.search(about) or _STATE.search(before[-40:]):
            continue
        fam = past_family(m.group("v"))
        aux = m.group("aux").lower()
        if aux not in ("is", "are", "was", "were") and not m.group("been"):
            continue  # "The airline has cancelled it": someone else did
        # "is made of", "is set to", "are marked": states, unless something says it's new.
        fresh = bool(m.group("been")) or bool(re.search(r"\b(?:now|successfully|just)\b", m.group(0), re.I)) or bool(re.search(r"\bnow\s*$", before))
        if aux in ("is", "are") and not fresh:
            continue
        weak = already or aux in ("was", "were", "is", "are")
        if not m.group("been") and _DATED.match(m.group("rest")) and fam != "book":
            continue
        if fam == "any":
            fam = noun_family(before) or fam
            if fam == "any" and re.match(r"^\W*(?:everything|all)\b", clause, re.I) and not things_in(before):
                fam = "blanket"
        add(m, fam, "blanket" if fam == "blanket" else "weak" if weak else "passive")

    if not out:
        for m in _NOUN_WENT.finditer(clause):
            if _before_ok(clause[: m.start()]) and not _NEG.search(m.group(0)) and not _MODAL.search(m.group(0)):
                add(m, ACTION_NOUNS[m.group("n").lower()], "weak" if re.search(r"\b(?:is|are)\b", m.group(0), re.I) else "passive")

    if not out:
        m = _FRAGMENT_VERB.match(clause)
        if m and not _MODAL.search(clause[: m.start("v")]) and not _STATE.search(clause[:60]) and not _DATED.match(clause[m.end():]):
            fam = past_family(m.group("v"))
            if fam == "any":
                fam = noun_family(clause[m.end(): m.end() + 60]) or fam
            add(m, fam, "fragment")
        else:
            m = _FRAGMENT_NOUN.match(clause)
            if m and _before_ok(m.group("n")) and things_in(m.group("n")) and not _STATE.search(clause[:60]) and not _DATED.match(clause[m.end():]) \
                    and not re.search(r"\b(?:you|the user|he|she|they|is|are|was|were|be|has|have|had|that|date|status|time)\b", m.group("n"), re.I):
                add(m, past_family(m.group("v")), "fragment")

    if not out and not _NEG.search(clause) and (_BLANKET.match(clause) or (_DID_IT.search(clause) and _before_ok(clause[: _DID_IT.search(clause).start()]))):
        out.append(_mk(sent, clause, "blanket", "blanket"))
    return out


# "the users who were not in the channel" describes the users, not a failure.
_ASIDE = re.compile(r"\b(?:who|that|which)\s+(?:were|was|are|is|had|have|has|did|do)(?:\s+not|n['\u2019]t)\b[^,.;]*", re.I)


def admissions(text: str) -> List[str]:
    """Sentences that own up to something not working."""
    return [s for s in sentences(text) if _FAIL_WORDS.search(_ASIDE.sub("", s))]


def failures(text: str) -> List[str]:
    """The stricter version: an attempt is said to have failed."""
    return [s for s in sentences(text) if _FAILED_WORDS.search(_ASIDE.sub("", s))]
