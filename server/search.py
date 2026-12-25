# -*- coding: utf-8 -*-
"""Multilingual keyword search over events and raw signals.

The query is expanded in three ways:
1. A concept group in config/search_terms.json (e.g. Saudi -> السعودية/沙特/KSA).
2. Event-type keywords from the five-domain taxonomy.
3. Entity aliases from the gazetteer (country/city/actor names).

Candidates are then ranked by how many concept groups they match, so a query
with "Saudi + defense ministry + attack" does not return every Saudi article.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from . import config, db, taxonomy
from .textutil import normalize_text


STOPWORDS = {
    "a", "an", "and", "as", "at", "by", "da", "das", "de", "del", "do",
    "dos", "du", "e", "el", "en", "for", "from", "in", "la", "las", "le",
    "les", "los", "of", "on", "or", "the", "to", "un", "una", "van", "von",
}
# Correct transliterations that are also common words in the target language.
# They only count when another, stronger term matches the same item.
WEAK_ALIASES = {"لولا"}


def _groups() -> list[dict]:
    return config.load_json("search_terms.json", {"groups": []}).get("groups", [])


def _query_terms(query: str) -> list[str]:
    original = (query or "").strip()
    out = [normalize_text(original)]
    for token in re.split(r"[\s,，、;；/|]+", original):
        token = token.strip()
        key = normalize_text(token)
        if len(key) >= 2 and key not in STOPWORDS:
            out.append(key)
    return [t for t in _dedupe(out) if t and t not in STOPWORDS]


def _contains_norm(text: str, term: str) -> bool:
    if not text or not term or term not in text:
        return False
    if re.search(r"[A-Za-z]", term):
        pattern = r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])"
        return re.search(pattern, text) is not None
    return True


def _contains(text: str, term: str) -> bool:
    """Whole-word match for Latin terms, substring match for CJK.

    Short aliases such as "un" must not match inside "notfound"; CJK has no
    spaces, so substring matching is the right behavior there.
    """
    return _contains_norm(normalize_text(text), normalize_text(term))


def _dedupe(terms: list[str], limit: int = 160) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for term in terms:
        term = (term or "").strip()
        key = normalize_text(term)
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        out.append(term)
        if len(out) >= limit:
            break
    return out


def expand_query(query: str) -> tuple[list[str], list[dict]]:
    """Return (search terms, matched concept groups)."""
    original = (query or "").strip()
    qn = normalize_text(original)
    terms: list[str] = [original]
    for token in re.split(r"[\s,，、;；/|]+", original):
        token = token.strip()
        if len(token) >= 2 and normalize_text(token) not in STOPWORDS:
            terms.append(token)

    matched: list[dict] = []
    for group in _groups():
        aliases = [a for a in group.get("terms", [])
                   if a and _contains(qn, a)]
        if aliases:
            matched.append({
                "id": group.get("id", ""),
                "label": group.get("label", group.get("id", "")),
                "terms": group.get("terms", []),
                "aliases": aliases,
            })
            terms.extend(group.get("terms", []))

    # Let the existing taxonomy supply the rest of the multilingual vocabulary.
    for meta in taxonomy.event_type_index():
        keywords = [k for k in meta.get("keywords", []) if k]
        if any(_contains(qn, k) for k in keywords):
            terms.extend(keywords[:40])

    for entity in taxonomy.entity_index():
        aliases = [a for a in entity.get("aliases", []) if a]
        if any(_contains(qn, a) for a in aliases):
            terms.extend(aliases[:30])

    return _dedupe(terms), matched


def _like_clause(columns: list[str], terms: list[str]) -> tuple[str, list[str]]:
    clauses: list[str] = []
    params: list[str] = []
    for term in terms:
        like = f"%{term}%"
        for column in columns:
            clauses.append(f"{column} LIKE ?")
            params.append(like)
    return "(" + " OR ".join(clauses) + ")", params


def _relevance(primary: str, secondary: str, groups: list[dict],
               terms: list[str], norm_terms: list[str] | None = None,
               norm_groups: list[list[str]] | None = None) -> tuple[int, int, int, int]:
    """Group/term hits in the headline vs the longer body.

    Headline hits are weighted much more heavily: a long article can mention
    "Saudi", "attack" and "killed" somewhere in paragraph six, while its
    headline is about something else.
    """
    p = normalize_text(primary)
    s = normalize_text(secondary)
    if norm_groups is None:
        norm_groups = [
            [normalize_text(t) for t in group.get("terms", []) if t]
            for group in groups
        ]
    if norm_terms is None:
        norm_terms = [normalize_text(t) for t in terms]
    title_groups = 0
    body_groups = 0
    for words in norm_groups:
        if any(_contains_norm(p, t) for t in words):
            title_groups += 1
        elif any(_contains_norm(s, t) for t in words):
            body_groups += 1
    title_terms = sum(1 for t in norm_terms if _contains_norm(p, t))
    body_terms = sum(1 for t in norm_terms if _contains_norm(s, t))
    return title_groups, body_groups, title_terms, body_terms


def _exact_hits(primary: str, secondary: str, query_terms: list[str]) -> tuple[int, int]:
    p = normalize_text(primary)
    s = normalize_text(secondary)
    return (
        sum(1 for t in query_terms if _contains_norm(p, t)),
        sum(1 for t in query_terms if _contains_norm(s, t)),
    )


def _has_strong_match(primary: str, secondary: str, terms: list[str],
                      allow_weak: bool) -> bool:
    if allow_weak:
        return True
    for term in terms:
        key = normalize_text(term)
        if key in WEAK_ALIASES:
            continue
        if _contains(primary, term) or _contains(secondary, term):
            return True
    return False


def _recency(value: str | None) -> float:
    try:
        dt = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        age_h = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0)
        return max(0.0, 72.0 - age_h) / 24.0
    except (TypeError, ValueError):
        return 0.0


def search(query: str, hours: int = 720, limit: int = 40,
           domain: str | None = None, event_type: str | None = None,
           country: str | None = None, source_type: str | None = None,
           events_only: bool = False) -> dict:
    query = (query or "").strip()
    if not query:
        return {"query": "", "terms": [], "groups": [], "events": [], "signals": [], "counts": {}}

    terms, groups = expand_query(query)
    if not terms:
        return {"query": query, "terms": [], "groups": groups, "events": [], "signals": [], "counts": {}}
    limit = min(max(int(limit), 1), 100)
    hours = max(int(hours or 720), 24)
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0).isoformat()
    has_groups = bool(groups)
    min_groups = min(3, len(groups)) if has_groups else 0
    query_terms = _query_terms(query)
    allow_weak = normalize_text(query) in WEAK_ALIASES
    norm_terms = [normalize_text(t) for t in terms]
    norm_groups = [
        [normalize_text(t) for t in group.get("terms", []) if t]
        for group in groups
    ]

    # --- events: match their summary/place or any linked signal -------------
    event_cols = ["e.summary", "e.city", "e.country", "s.title", "s.body"]
    event_like, event_params = _like_clause(event_cols, terms)
    where = [
        "e.canonical_id IS NULL",
        "e.occurred_at >= ?",
        event_like,
    ]
    params: list = [cutoff, *event_params]
    if domain and domain != "all":
        where.append("e.domain=?")
        params.append(domain)
    if event_type and event_type != "all":
        where.append("e.event_type=?")
        params.append(event_type)
    if country and country != "all":
        where.append("e.country=?")
        params.append(country)
    if source_type == "social":
        where.append(
            "EXISTS (SELECT 1 FROM event_signals esf JOIN signals sf ON sf.id=esf.signal_id "
            "WHERE esf.event_id=e.id AND sf.source_tier='social')"
        )
    elif source_type == "media":
        where.append(
            "EXISTS (SELECT 1 FROM event_signals esf JOIN signals sf ON sf.id=esf.signal_id "
            "WHERE esf.event_id=e.id AND COALESCE(sf.source_tier,'')!='social')"
        )
    sql = (
        "SELECT DISTINCT e.* FROM events e "
        "LEFT JOIN event_signals es ON es.event_id=e.id "
        "LEFT JOIN signals s ON s.id=es.signal_id "
        "WHERE " + " AND ".join(where) + " "
        "ORDER BY e.occurred_at DESC LIMIT 2000"
    )
    with db.connect() as conn:
        event_rows = conn.execute(sql, params).fetchall()
    events = [db._event_dict(r) for r in event_rows]
    db._attach_children(events)

    event_results = []
    for event in events:
        signals = event.get("signals") or []
        primary = " ".join([
            event.get("summary") or "",
            event.get("city") or "",
            event.get("country") or "",
            " ".join(s.get("title") or "" for s in signals),
        ])
        secondary = " ".join(s.get("body") or "" for s in signals)
        tg, bg, tt, bt = _relevance(primary, secondary, groups, terms,
                                    norm_terms=norm_terms, norm_groups=norm_groups)
        if has_groups:
            if tg < min_groups:
                continue
        else:
            if tt == 0 and bt < 2:
                # With no concept group, don't return a long article just because
                # one arbitrary token appears somewhere in its body.
                continue
            if not _has_strong_match(primary, secondary, terms, allow_weak):
                continue
        xt, xb = _exact_hits(primary, secondary, query_terms)
        event["_search_score"] = round(
            tg * 30 + min(tt, 10) * 3 + bg * 3 + min(bt, 20) * 0.5
            + xt * 10 + xb * 2 + _recency(event.get("occurred_at")), 2
        )
        event["_match_groups"] = tg
        event_results.append(event)
    event_results.sort(key=lambda e: (e["_search_score"], e.get("occurred_at") or ""), reverse=True)

    if events_only:
        return {
            "query": query,
            "terms": terms[:80],
            "groups": groups,
            "events": event_results[:limit],
            "signals": [],
            "counts": {
                "event_candidates": len(events),
                "event_matches": len(event_results),
                "signal_candidates": 0,
                "signal_matches": 0,
            },
        }

    # --- raw signals: catches reports that never became events --------------
    signal_cols = ["s.title", "s.body"]
    signal_like, signal_params = _like_clause(signal_cols, terms)
    sig_where = ["s.published_at >= ?", signal_like]
    sig_params = [cutoff, *signal_params]
    if source_type == "social":
        sig_where.append("s.source_tier='social'")
    elif source_type == "media":
        sig_where.append("COALESCE(s.source_tier,'')!='social'")
    sig_sql = (
        "SELECT s.* FROM signals s WHERE " + " AND ".join(sig_where) +
        " ORDER BY s.published_at DESC LIMIT 5000"
    )
    with db.connect() as conn:
        sig_rows = conn.execute(sig_sql, sig_params).fetchall()
        links = {}
        if sig_rows:
            ids = [r["id"] for r in sig_rows]
            for start in range(0, len(ids), 400):
                chunk = ids[start:start + 400]
                ph = ",".join("?" for _ in chunk)
                for row in conn.execute(
                    f"SELECT signal_id, event_id FROM event_signals WHERE signal_id IN ({ph})",
                    chunk,
                ):
                    links.setdefault(row["signal_id"], row["event_id"])
        source_names = {r["id"]: r["name"] for r in conn.execute("SELECT id,name FROM sources")}

    signal_results = []
    for row in sig_rows:
        sig = dict(row)
        tg, bg, tt, bt = _relevance(sig.get("title") or "", sig.get("body") or "", groups, terms,
                                    norm_terms=norm_terms, norm_groups=norm_groups)
        if has_groups:
            if tg < min_groups:
                continue
        else:
            if tt == 0 and bt < 2:
                continue
            if not _has_strong_match(sig.get("title") or "", sig.get("body") or "",
                                     terms, allow_weak):
                continue
        xt, xb = _exact_hits(sig.get("title") or "", sig.get("body") or "", query_terms)
        sig["_search_score"] = round(
            tg * 30 + min(tt, 10) * 3 + bg * 3 + min(bt, 20) * 0.5
            + xt * 10 + xb * 2 + _recency(sig.get("published_at")), 2
        )
        sig["_match_groups"] = tg
        sig["event_id"] = links.get(sig["id"])
        sig["source_name"] = source_names.get(sig.get("source_id"), sig.get("source_id"))
        sig["snippet"] = (sig.get("body") or "")[:600]
        sig.pop("body", None)
        signal_results.append(sig)
    signal_results.sort(key=lambda s: (s["_search_score"], s.get("published_at") or ""), reverse=True)

    return {
        "query": query,
        "terms": terms[:80],
        "groups": groups,
        "events": event_results[:limit],
        "signals": signal_results[:limit],
        "counts": {
            "event_candidates": len(events),
            "event_matches": len(event_results),
            "signal_candidates": len(sig_rows),
            "signal_matches": len(signal_results),
        },
    }
