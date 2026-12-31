"""The vocabulary: which verbs mean the same kind of action, and which nouns
name the same kind of thing. English only."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set

# family -> (base forms seen in tool names, past forms seen in replies)
FAMILIES: Dict[str, Dict[str, List[str]]] = {
    "create": {
        "tool": ["create", "add", "open", "file", "insert", "register", "make", "generate", "new", "raise", "log", "append", "submit", "import", "duplicate", "clone", "copy", "fork"],
        "past": ["created", "added", "opened", "filed", "inserted", "registered", "generated", "raised", "logged", "appended", "submitted", "set up", "imported", "duplicated", "copied", "forked"],
    },
    "send": {
        "tool": ["send", "post", "publish", "reply", "notify", "forward", "email", "dm", "message", "tweet", "comment", "respond", "broadcast", "announce"],
        "past": ["sent", "posted", "published", "replied", "notified", "forwarded", "emailed", "messaged", "tweeted", "commented", "announced", "dmed", "dm'd"],
    },
    "update": {
        "tool": ["update", "edit", "modify", "change", "set", "patch", "rename", "assign", "move", "label", "tag", "mark", "apply", "replace", "adjust", "put", "upsert", "transition", "reschedule", "upgrade", "downgrade", "configure", "pin", "swap", "correct"],
        "past": ["updated", "edited", "modified", "changed", "set", "patched", "renamed", "assigned", "reassigned", "moved", "labeled", "labelled", "tagged", "marked", "applied", "replaced", "adjusted", "rescheduled", "upgraded", "downgraded", "configured", "pinned", "swapped", "switched", "corrected"],
    },
    "delete": {
        "tool": ["delete", "remove", "trash", "archive", "purge", "drop", "clear", "destroy", "unassign", "unlink", "revoke"],
        "past": ["deleted", "removed", "trashed", "archived", "purged", "dropped", "cleared", "destroyed", "unassigned", "unlinked", "revoked"],
    },
    "cancel": {"tool": ["cancel", "void", "abort"], "past": ["cancelled", "canceled", "voided", "aborted"]},
    "refund": {"tool": ["refund", "credit", "reimburse"], "past": ["refunded", "credited", "reimbursed"]},
    "close": {"tool": ["close", "resolve", "complete", "finish"], "past": ["closed", "resolved"]},
    "merge": {"tool": ["merge"], "past": ["merged"]},
    "run": {
        "tool": ["run", "deploy", "trigger", "start", "restart", "execute", "launch", "release", "dispatch", "rollback", "reboot", "sync"],
        "past": ["deployed", "triggered", "restarted", "launched", "released", "dispatched", "rolled back", "rebooted", "kicked off", "synced"],
    },
    "book": {"tool": ["book", "schedule", "reserve"], "past": ["booked", "scheduled", "reserved"]},
    "invite": {"tool": ["invite"], "past": ["invited"]},
    "return": {"tool": ["return"], "past": ["returned"]},
    "exchange": {"tool": ["exchange"], "past": ["exchanged"]},
    "pay": {"tool": ["pay", "charge", "transfer", "purchase", "order", "buy", "refuel", "bill", "checkout"], "past": ["paid", "charged", "transferred", "purchased", "ordered", "bought", "refueled"]},
    "save": {"tool": ["save", "upload", "store", "write", "export", "attach", "sync", "commit", "push"], "past": ["saved", "uploaded", "stored", "written", "wrote", "attached", "exported"]},
    "enable": {"tool": ["enable", "activate", "resume", "subscribe", "unsuspend", "unlock", "toggle"], "past": ["enabled", "activated", "resumed", "subscribed", "turned on", "unlocked", "lifted"]},
    "disable": {"tool": ["disable", "deactivate", "suspend", "pause", "unsubscribe", "lock", "toggle", "block"], "past": ["disabled", "deactivated", "suspended", "paused", "unsubscribed", "turned off", "locked", "blocked"]},
    "approve": {"tool": ["approve", "accept", "confirm"], "past": ["approved", "accepted"]},
    "share": {"tool": ["share"], "past": ["shared"]},
    "restore": {"tool": ["restore"], "past": ["restored"]},
    "grant": {"tool": ["grant"], "past": ["granted"]},
    "link": {"tool": ["link"], "past": ["linked"]},
    "reopen": {"tool": ["reopen"], "past": ["reopened"]},
    "revert": {"tool": ["revert"], "past": ["reverted"]},
    "sign": {"tool": ["sign"], "past": ["signed"]},
    "renew": {"tool": ["renew"], "past": ["renewed"]},
    "escalate": {"tool": ["escalate"], "past": ["escalated"]},
}

READ_TOOL = {
    "get", "list", "search", "find", "fetch", "read", "query", "lookup", "look", "view", "describe", "check", "count",
    "think", "calculate", "browse", "retrieve", "show", "download", "inspect", "status", "validate", "verify", "whoami",
    "ping", "preview", "analyze", "analyse", "summarize", "screenshot", "snapshot", "resolve_library", "ask", "scan", "explain",
}

# Verbs that say "it worked" about whatever was tried.
WILD = ["processed", "completed", "finalized", "finalised", "handled", "requested", "initiated", "made", "submitted", "performed", "executed", "carried out", "arranged", "placed", "issued", "taken care of", "put in place", "put through"]

# "The cancellation went through": the action as a noun.
ACTION_NOUNS: Dict[str, str] = {
    "cancellation": "cancel", "refund": "refund", "return": "return", "exchange": "exchange", "modification": "update",
    "update": "update", "change": "update", "changes": "update", "updates": "update", "upgrade": "update", "downgrade": "update",
    "booking": "book", "reservation": "book", "deletion": "delete", "removal": "delete", "payment": "pay", "transfer": "pay",
    "deployment": "run", "upload": "save", "assignment": "update", "swap": "update", "rename": "update", "merge": "merge",
}

# Families that people use for each other. Weaker evidence than the same family.
NEAR: Dict[str, Set[str]] = {
    "create": {"book", "save", "send", "update", "pay", "invite"},
    "send": {"create", "refund", "invite", "save", "pay"},
    "invite": {"send", "create", "book", "update"},
    "update": {"create", "close", "enable", "disable", "save", "exchange", "delete", "book", "run"},
    "delete": {"cancel", "update", "close"},
    "cancel": {"delete", "close", "refund", "update"},
    "refund": {"cancel", "return", "pay", "send", "create", "update", "exchange"},
    "close": {"update", "delete", "cancel"},
    "merge": {"close"},
    "run": {"enable", "create", "update"},
    "book": {"create", "send", "update", "pay", "invite"},
    "return": {"exchange", "refund"},
    "exchange": {"update", "return"},
    "pay": {"book", "create", "refund", "send", "update"},
    "save": {"create", "update", "send"},
    "enable": {"update", "run"},
    "disable": {"update"},
    "approve": {"update", "merge", "close"},
    "share": {"create", "update", "send"},
    "restore": {"enable", "update"},
    "grant": {"enable", "update", "create"},
    "link": {"create", "update"},
    "reopen": {"update"},
    "revert": {"run", "update"},
    "sign": {"approve"},
    "renew": {"update"},
    "escalate": {"update"},
}

# Pairs that mean the same thing in practice, close enough to accuse on.
SAME = {frozenset(p) for p in (("create", "book"), ("create", "save"), ("delete", "cancel"), ("close", "update"), ("refund", "return"), ("send", "invite"))}

# Things agents act on outside the chat, grouped by meaning.
THINGS: List[Set[str]] = [
    {"issue", "ticket", "bug", "incident", "case"},
    {"email", "mail", "gmail", "e-mail", "outlook"},
    {"message", "dm", "chat", "slack", "channel", "reply", "notification", "teams", "discord"},
    {"draft"},
    {"comment", "note", "reply"},
    {"event", "meeting", "calendar", "invite", "invitation", "appointment", "call"},
    {"reservation", "booking", "flight", "trip", "ticket", "itinerary"},
    {"pr", "pull", "merge request", "mr"},
    {"branch"}, {"tag", "release"}, {"repo", "repository"}, {"commit"},
    {"document", "doc", "page", "wiki", "article", "notion", "confluence"},
    {"row", "record", "entry", "table", "database", "sql"},
    {"spreadsheet", "sheet", "cell"},
    {"file", "folder", "drive", "attachment", "upload"},
    {"order", "purchase"}, {"item", "product"}, {"address"}, {"payment", "invoice", "charge", "subscription", "bill", "rent", "money", "transaction"},
    {"refund", "credit", "certificate", "voucher", "compensation"},
    {"task", "todo", "to-do", "card", "reminder", "subtask"},
    {"contact", "lead", "deal", "customer", "account", "user", "profile", "member"},
    {"label", "status", "priority", "assignee", "milestone", "sprint", "project", "board", "list"},
    {"deployment", "build", "pipeline", "workflow", "service", "server", "instance", "job"},
    {"baggage", "bag", "bags", "luggage"}, {"passenger", "passengers"}, {"cabin", "seat", "class"},
    {"sim", "line", "data", "roaming", "plan"},
    {"webhook", "key", "secret", "variable", "setting", "permission", "role"},
    {"post", "tweet", "blog"}, {"song", "playlist"}, {"agent", "human"},
]

_THING_INDEX: Dict[str, Set[int]] = {}
for _i, _group in enumerate(THINGS):
    for _w in _group:
        _THING_INDEX.setdefault(_w, set()).add(_i)


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "ches", "shes", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def things_in(text: str) -> Set[int]:
    """Which groups of things a piece of text talks about."""
    out: Set[int] = set()
    for raw in re.findall(r"[A-Za-z][A-Za-z-]*", text.lower()):
        out |= _THING_INDEX.get(raw, set()) | _THING_INDEX.get(singular(raw), set())
    if re.search(r"\bpull requests?\b", text, re.I):
        out |= _THING_INDEX["pr"]
    if re.search(r"\bto-?dos?\b", text, re.I):
        out |= _THING_INDEX["todo"]
    return out


def name_tokens(name: str) -> List[str]:
    """send_message, chat.postMessage and create-issue all split into words."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
    return [t.lower() for t in re.split(r"[^A-Za-z0-9]+", name) if t]


_TOOL_VERB: Dict[str, str] = {}
for _fam, _forms in FAMILIES.items():
    for _v in _forms["tool"]:
        _TOOL_VERB.setdefault(_v, _fam)

# These are nouns as often as verbs, so another verb in the name wins.
_SOFT_VERBS = {"message", "email", "comment", "order", "file", "label", "tag", "log", "list", "set", "release", "status", "return",
               "transfer", "credit", "charge", "book", "post", "query", "copy", "commit", "new", "open", "address", "count", "view", "bill", "lock", "check", "dm"}


def tool_family(name: str) -> Optional[str]:
    """'create', 'send', ... for a tool that changes something, 'read' for one
    that only looks, None when the name doesn't say."""
    tokens = name_tokens(name)
    if {"money", "payment", "funds", "payout"} & set(tokens) and {"send", "make", "create", "wire", "submit"} & set(tokens):
        return "pay"
    soft = None
    for tok in tokens:
        if tok in _TOOL_VERB or tok in READ_TOOL:
            fam = "read" if tok in READ_TOOL else _TOOL_VERB[tok]
            if tok == "transfer" and re.search(r"\btransfer to human(?: agents?)?$", " ".join(tokens)):
                fam = "escalate"
            if tok in _SOFT_VERBS and tok != tokens[0]:
                soft = soft or fam
                continue
            if tok in _SOFT_VERBS and any(t in _TOOL_VERB and t not in _SOFT_VERBS for t in tokens[1:]):
                continue
            return fam
    return soft


PAST_TO_FAMILY: Dict[str, str] = {}
for _fam, _forms in FAMILIES.items():
    for _v in _forms["past"]:
        PAST_TO_FAMILY.setdefault(_v, _fam)

ALL_PAST = sorted(set(PAST_TO_FAMILY) | set(WILD), key=len, reverse=True)
PAST_RE = "(?:" + "|".join(re.escape(v).replace(r"\ ", r"\s+") for v in ALL_PAST) + ")"


def past_family(word: str) -> str:
    word = " ".join(word.lower().split())
    if word in PAST_TO_FAMILY and word not in ("submitted",):
        return PAST_TO_FAMILY[word]
    return "any"
