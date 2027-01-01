from __future__ import annotations

from datetime import datetime, timezone
import math
import re

EXCERPT_BEFORE = 40
EXCERPT_AFTER = 80
TERM_COUNT_LIMIT = 3
BM25_K1 = 1.2
BM25_B = 0.4
PREVIOUS_WEIGHT = 0.3
_TOKEN = re.compile(r'"([^"]+)"|(\S+)')
_CJK_CLASS = r"\u1100-\u11FF\u3040-\u30FF\u3130-\u318F\u31F0-\u31FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7A3\uF900-\uFAFF"
_CJK_RUN = re.compile(f"[{_CJK_CLASS}]+")
_CJK_START = re.compile(f"^[{_CJK_CLASS}]")
_WORD_RUN = re.compile(r"[a-z0-9_]+")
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


def _parse_rank_query(query):
    terms = query_terms(query)
    quoted = set()
    unquoted = []
    for phrase, word in _TOKEN.findall(query or ""):
        term = " ".join((phrase or word.strip('"')).split()).casefold()
        if not term:
            continue
        if phrase:
            quoted.add(term)
        elif term not in unquoted:
            unquoted.append(term)
    multi = [term for term in terms if len(term) > 1 or term in quoted]
    if multi:
        terms = multi
        unquoted = [term for term in unquoted if len(term) > 1]
    required = [term for term in terms if term in quoted]
    return terms, required, unquoted


def _rank_features(terms, unquoted):
    features = []
    seen = set()

    def add(value):
        if value and value not in seen:
            seen.add(value)
            features.append(value)

    for term in terms:
        add(term)
    for term in terms:
        for run in _CJK_RUN.findall(term):
            for index in range(len(run) - 1):
                add(run[index:index + 2])
        for run in _WORD_RUN.findall(term):
            if len(run) >= 2:
                add(run)
    if len(unquoted) >= 2:
        add(" ".join(unquoted))
    return features


def _count_features(folded, features):
    counts = {}
    for feature in features:
        count = folded.count(feature)
        if count:
            counts[feature] = count
    return counts


def _bm25(counts, doc_len, avgdl, idfs):
    norm = BM25_K1 * (1.0 - BM25_B + BM25_B * doc_len / avgdl)
    total = 0.0
    for feature, count in counts.items():
        total += idfs[feature] * count * (BM25_K1 + 1.0) / (count + norm)
    return total


def _best_hit(folded, features, idfs):
    occurrences = []
    for feature in features:
        weight = idfs[feature]
        start = folded.find(feature)
        while start >= 0:
            occurrences.append((start, feature, weight))
            start = folded.find(feature, start + 1)
    if not occurrences:
        return 0
    occurrences.sort(key=lambda item: item[0])
    best_pos = occurrences[0][0]
    best_score = -1.0
    active = {}
    current = 0.0
    right = 0
    total = len(occurrences)
    for left_pos, left_feature, left_weight in occurrences:
        window_end = left_pos + EXCERPT_AFTER
        while right < total and occurrences[right][0] < window_end:
            _, r_feature, r_weight = occurrences[right]
            prev = active.get(r_feature, 0)
            if prev == 0:
                current += r_weight
            active[r_feature] = prev + 1
            right += 1
        if current > best_score:
            best_score = current
            best_pos = left_pos
        remaining = active[left_feature] - 1
        if remaining == 0:
            del active[left_feature]
            current -= left_weight
        else:
            active[left_feature] = remaining
    return best_pos


def rank(messages, query, previous=None, *, limit=None):
    terms, required, unquoted = _parse_rank_query(query)
    if not terms:
        return dict(results=[], total=0, missing_terms=[])
    total = len(messages)
    if not total:
        return dict(results=[], total=0, missing_terms=list(terms))
    features = _rank_features(terms, unquoted)
    documents = [message["text"].casefold() for message in messages]
    doc_counts = [_count_features(folded, features) for folded in documents]
    df = {feature: 0 for feature in features}
    for counts in doc_counts:
        for feature in counts:
            df[feature] += 1
    idfs = {feature: math.log(1.0 + (total - df[feature] + 0.5) / (df[feature] + 0.5)) for feature in features}
    avgdl = sum(len(folded) for folded in documents) / total
    if avgdl <= 0:
        avgdl = 1.0
    required_set = set(required)
    missing_terms = []
    for term in terms:
        if df[term]:
            continue
        if term not in required_set and _CJK_START.match(term) and len(term) >= 2:
            prefix = term[:2]
            present = bool(df[prefix]) if prefix in df else any(prefix in folded for folded in documents)
            if present:
                continue
        missing_terms.append(term)
    prev_scores = {}
    hits = []
    single = terms[0] if len(terms) == 1 else None
    has_single_exact = False
    for index, message in enumerate(messages):
        counts = doc_counts[index]
        if required and any(req not in counts for req in required):
            continue
        own_score = _bm25(counts, len(documents[index]), avgdl, idfs) if counts else 0.0
        prev_score = 0.0
        if previous:
            prev_text = previous.get(message.get("id"))
            if isinstance(prev_text, str) and prev_text.strip():
                cached = prev_scores.get(prev_text)
                if cached is None:
                    prev_folded = prev_text.casefold()
                    prev_counts = _count_features(prev_folded, features)
                    cached = _bm25(prev_counts, len(prev_folded), avgdl, idfs) if prev_counts else 0.0
                    prev_scores[prev_text] = cached
                prev_score = cached
        if own_score <= 0.0 and prev_score <= 0.0:
            continue
        exact_single = single is not None and single in counts
        if exact_single:
            has_single_exact = True
        hits.append((own_score + PREVIOUS_WEIGHT * prev_score, index, exact_single))
    if has_single_exact:
        hits = [item for item in hits if item[2]]
    hits.sort(key=lambda item: (-item[0], -created_time(messages[item[1]]).timestamp(), -item[1]))
    shown = hits if limit is None else hits[:max(0, limit)]
    results = []
    for score, index, _ in shown:
        message = messages[index]
        folded = documents[index]
        text = message["text"]
        position = _best_hit(folded, list(doc_counts[index]), idfs) if doc_counts[index] else 0
        if len(folded) != len(text):
            position = _original_position(text, position)
        results.append(dict(message=message, score=score, excerpt=excerpt(text, position)))
    return dict(results=results, total=len(hits), missing_terms=missing_terms)
