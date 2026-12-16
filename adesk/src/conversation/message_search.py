from __future__ import annotations

from datetime import datetime, timezone
import math
import re

EXCERPT_BEFORE = 40
EXCERPT_AFTER = 80
TERM_COUNT_LIMIT = 3
_TOKEN = re.compile(r'"([^"]+)"|(\S+)')
_OLDEST = datetime.min.replace(tzinfo=timezone.utc)


def query_terms(query):
    terms = []
    for phrase, word in _TOKEN.findall(query or ""):
        term = " ".join((phrase or word.strip('"')).split()).casefold()
        if term and term not in terms:
            terms.append(term)
    return terms


def searchable(message):
    text = message.get("text")
    return (message.get("deleted_at") is None and not message.get("progress")
            and isinstance(text, str) and bool(text.strip()))


def created_time(message):
    try:
        value = datetime.fromisoformat(message.get("created_at") or "")
    except (TypeError, ValueError):
        return _OLDEST
    if value.tzinfo is None or value.utcoffset() is None:
        return _OLDEST
    return value


def _original_position(text, position):
    for index, char in enumerate(text):
        position -= len(char.casefold())
        if position < 0:
            return index
    return 0


def excerpt(text, position):
    start = max(0, position - EXCERPT_BEFORE)
    stop = position + EXCERPT_AFTER
    piece = " ".join(text[start:stop].replace("\r", "\n").split("\n"))
    return ("…" if start else "") + piece + ("…" if stop < len(text) else "")


def _first_hit(folded, terms):
    found = [position for term in terms if (position := folded.find(term)) >= 0]
    return min(found) if found else 0


def _phrases(terms):
    phrases = [term for term in terms if " " in term]
    if len(terms) > 1:
        phrases.append(" ".join(terms))
    return phrases


def search(messages, terms):
    documents = [message["text"].casefold() for message in messages]
    counts = [{term: folded.count(term) for term in terms} for folded in documents]
    total = len(messages)
    weights = {}
    for term in terms:
        holders = sum(1 for count in counts if count[term])
        weights[term] = math.log(1 + total / holders) if holders else 0.0
    hits = [index for index, count in enumerate(counts) if terms and all(count[term] for term in terms)]
    widened = False
    if not hits and len(terms) > 1:
        hits = [index for index, count in enumerate(counts) if any(count[term] for term in terms)]
        widened = bool(hits)
    bonus = max(weights.values(), default=0.0)
    scored = []
    for index in hits:
        folded = documents[index]
        score = sum(min(counts[index][term], TERM_COUNT_LIMIT) * weights[term] for term in terms)
        score += bonus * sum(1 for phrase in _phrases(terms) if phrase in folded)
        position = _first_hit(folded, terms)
        if len(folded) != len(messages[index]["text"]):
            position = _original_position(messages[index]["text"], position)
        scored.append((score, index, position))
    scored.sort(key=lambda item: (-item[0], -created_time(messages[item[1]]).timestamp(), -item[1]))
    results = [dict(message=messages[index], score=score, excerpt=excerpt(messages[index]["text"], position))
               for score, index, position in scored]
    return dict(results=results, widened=widened)
