# -*- coding: utf-8 -*-
"""Event construction, dedupe/clustering and cross-source assessment."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from . import db, taxonomy
from .connectors.base import TIER_WEIGHTS
from .textutil import (
    detect_language, event_fingerprint, event_id_for, jaccard, normalize_title,
    normalize_text, now_iso, parse_datetime, sha1, signal_id, tokens, truncate,
)

SLOW_DOMAINS = {"equipment", "logistics", "organized_crime"}

COMPATIBLE_TYPES = {
    "strike": {"strike", "armed_clash", "casualty", "mass_violence", "infrastructure_damage"},
    "armed_clash": {"armed_clash", "strike", "casualty", "territorial_change", "infrastructure_damage"},
    "mass_violence": {"mass_violence", "casualty", "strike", "infrastructure_damage"},
    "casualty": {"casualty", "strike", "armed_clash", "mass_violence", "infrastructure_damage"},
    "infrastructure_damage": {"infrastructure_damage", "strike", "casualty", "armed_clash"},
    "territorial_change": {"territorial_change", "armed_clash"},
    "port_anomaly": {"port_anomaly", "chokepoint_disruption", "trade_flow_shift"},
    "chokepoint_disruption": {"chokepoint_disruption", "port_anomaly", "trade_flow_shift"},
    "trade_flow_shift": {"trade_flow_shift", "chokepoint_disruption", "port_anomaly"},
    "contract_award": {"contract_award", "tender", "production", "facility"},
    "tender": {"tender", "contract_award", "prototype"},
    "patent_filing": {"patent_filing", "research_output", "prototype"},
}

LEVEL_LABELS = {
    "strong": "强证据",
    "medium": "中等证据",
    "single": "单一来源",
    "official": "官方来源",
    "dataset": "数据集来源",
    "social_only": "仅社交媒体",
    "unknown": "未评级",
}


def _slug(value: str) -> str:
    s = re.sub(r"[^\w]+", "_", (value or "").strip().lower(), flags=re.UNICODE).strip("_")
    return s[:48] or "unknown"


@lru_cache(maxsize=12000)
def _tok(text: str) -> frozenset[str]:
    return frozenset(tokens(text))


def build_signal(source: dict, item) -> dict:
    published = item.published_at or now_iso()
    # Keep the ID stable for undated items instead of using the fetch clock.
    published_key = item.published_at or ("nodate:" + sha1((item.title or "") + (item.url or ""))[:12])
    body = item.body or ""
    payload = dict(item.payload or {})
    if item.event_hint:
        payload["_event_hint"] = item.event_hint
    return {
        "id": signal_id(source["id"], item.external_id, item.url, published_key),
        "source_id": source["id"],
        "external_id": item.external_id,
        "url": item.url,
        "title": truncate(item.title, 400),
        "body": body[:8000],
        "language": item.language or detect_language(item.title + " " + body),
        "published_at": published,
        "fetched_at": now_iso(),
        "content_hash": sha1((item.title or "") + "\n" + body),
        "archive_url": None,
        "payload_json": json.dumps(payload, ensure_ascii=False)[:30000],
        "license": source.get("license"),
        "publisher": item.publisher or source.get("name"),
        "publisher_country": item.publisher_country or source.get("country"),
        "source_tier": item.source_tier or source.get("tier") or "unknown",
        "domain_hint": item.domain_hint or source.get("domain"),
    }


def _hint_entities(hint: dict) -> list[dict]:
    out = []
    for name in hint.get("actors") or []:
        name = str(name or "").strip()
        if len(name) < 2:
            continue
        out.append({
            "id": "actor:" + _slug(name), "type": "actor", "name": name, "mentions": 1,
        })
    city = str(hint.get("city") or "").strip()
    if city and len(city) >= 2:
        out.append({
            "id": "place:" + _slug(city), "type": "place", "name": city,
            "country": hint.get("country"), "mentions": 1,
        })
    return out


def _merge_entities(extracted: list[dict], hinted: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {}
    for e in extracted + hinted:
        merged[e["id"]] = {**merged.get(e["id"], {}), **e}
    return sorted(merged.values(), key=lambda x: (-x.get("mentions", 0), x.get("type") != "actor"))


def _role_for(entity: dict, domain: str) -> str:
    t = entity.get("type")
    if t == "actor":
        return "actor"
    if t == "equipment":
        return "target" if domain in ("war", "crime") else "subject"
    if t == "vessel":
        return "asset"
    if t in ("place", "country"):
        return "location"
    return "mentioned"


def _fingerprint(source: dict, item, domain: str, event_type: str, occurred_at: str | None,
                 precision: str, country: str | None, city: str | None,
                 actors: list[str]) -> str:
    if item.external_id and source.get("kind") in ("gdelt", "portwatch"):
        return sha1(f"{source['id']}:{item.external_id}")
    actor_key = "|".join(sorted(_slug(a) for a in actors if a))[:120]
    discriminator = sha1(normalize_title(item.title))[:10]
    return event_fingerprint(
        domain, event_type, occurred_at, precision, country, None, city,
        actor_key, "", discriminator,
    )


SOCIAL_SKIP = ("дайджест", "digest", "thread", "подборка", "главное от",
               "weekly roundup", "daily roundup", "newsletter")

ANALYSIS_STARTS = (
    "how ", "why ", "what ", "can ", "could ", "will ", "would ", "should ",
    "is ", "are ", "does ", "did ", "explainer", "analysis", "opinion",
    "editorial", "commentary", "column",
)


def build_event(source: dict, item, signal: dict) -> dict | None:
    hint = item.event_hint or {}
    domain = hint.get("domain")
    event_type = hint.get("event_type")
    if not hint:
        title_l = (item.title or "").strip().lower()
        if title_l.startswith(ANALYSIS_STARTS):
            return None
    if signal.get("source_tier") == "social":
        hay = ((item.title or "") + " " + (item.body or "")).lower()
        if any(p in hay for p in SOCIAL_SKIP):
            return None
    if not domain or not event_type:
        cls = taxonomy.classify(item.title, item.body, item.domain_hint)
        if not cls:
            return None
        if signal.get("source_tier") == "social" and cls["event_type"] == "other" and cls.get("score", 0) < 4.0:
            return None
        domain = cls["domain"]
        event_type = cls["event_type"]
    title_ents = taxonomy.extract_entities(item.title or "")
    body_ents = taxonomy.extract_entities(item.body or "")
    entities = _merge_entities(title_ents, body_ents)
    hinted = _hint_entities(hint)
    entities = _merge_entities(entities, hinted)
    # Prefer a location that appears in the headline over one mentioned deep in
    # the body ("Houthi strike on Saudi airport ... Iran ..." should be SA).
    loc = taxonomy.best_location(title_ents) or taxonomy.best_location(entities)
    country = hint.get("country") or (loc or {}).get("country")
    city = hint.get("city") or (loc or {}).get("name")
    lat = hint.get("lat") if hint.get("lat") is not None else (loc or {}).get("lat")
    lon = hint.get("lon") if hint.get("lon") is not None else (loc or {}).get("lon")
    geo_precision = hint.get("geo_precision") or (loc or {}).get("precision") or "unknown"
    occurred_at = hint.get("occurred_at") or item.published_at or signal["published_at"]
    precision = hint.get("time_precision") or ("minute" if item.published_at else "unknown")
    actors = [e["name"] for e in entities if e.get("type") == "actor"]
    fp = _fingerprint(source, item, domain, event_type, occurred_at, precision, country, city, actors)
    eid = event_id_for(fp)
    summary = hint.get("summary") or truncate(item.title or item.body, 300)
    now = now_iso()
    return {
        "id": eid,
        "canonical_id": None,
        "domain": domain,
        "event_type": event_type,
        "subtype": None,
        "occurred_at": occurred_at,
        "occurred_end": None,
        "time_precision": precision,
        "country": country,
        "admin1": None,
        "city": city,
        "place_id": (loc or {}).get("id"),
        "lat": lat,
        "lon": lon,
        "geo_precision": geo_precision,
        "summary": summary,
        "status": hint.get("status") or "reported",
        "confidence": 0.0,
        "confidence_label": LEVEL_LABELS["unknown"],
        "corroboration_json": None,
        "magnitude_json": json.dumps(hint.get("magnitude") or {}, ensure_ascii=False),
        "fingerprint": fp,
        "first_seen_at": now,
        "last_seen_at": now,
        "updated_at": now,
        "_entities": entities,
        "_location": loc,
    }


def _link_entities(event: dict) -> None:
    domain = event["domain"]
    for e in event.get("_entities") or []:
        eid = e["id"]
        ent = {
            "id": eid, "type": e.get("type", "unknown"), "name": e.get("name") or eid,
            "country": e.get("country"),
        }
        if e.get("type") == "place" and event.get("lat") is not None and event.get("place_id"):
            ent["attributes"] = {"lat": event.get("lat"), "lon": event.get("lon")}
        if e.get("type") == "equipment":
            ent["attributes"] = {"category": e.get("category")}
        db.upsert_entity(ent)
        db.link_entity(event["id"], eid, _role_for(e, domain), 0.9)


def _time_delta_hours(a: str | None, b: str | None) -> float:
    try:
        da = datetime.fromisoformat(str(a).replace("Z", "+00:00"))
        dbb = datetime.fromisoformat(str(b).replace("Z", "+00:00"))
        return abs((da - dbb).total_seconds()) / 3600.0
    except (TypeError, ValueError):
        return 9999.0


def _type_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    if "other" in (a, b):
        return False
    return b in COMPATIBLE_TYPES.get(a, {a}) or a in COMPATIBLE_TYPES.get(b, {b})


def find_near_duplicate(event: dict) -> dict | None:
    domain = event["domain"]
    window_h = 24 if domain in ("war", "crime") else 24 * 7
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).replace(microsecond=0).isoformat()
    sql = """SELECT * FROM events
             WHERE canonical_id IS NULL AND domain=? AND occurred_at>=?"""
    params: list = [domain, cutoff]
    if event.get("country"):
        sql += " AND (country=? OR country IS NULL)"
        params.append(event["country"])
    sql += " ORDER BY occurred_at DESC LIMIT 300"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        cand_ids = [r["id"] for r in rows]
        actor_map: dict[str, set[str]] = {}
        if cand_ids:
            ph = ",".join("?" for _ in cand_ids)
            for r in conn.execute(
                    f"SELECT event_id, entity_id FROM event_entities "
                    f"WHERE event_id IN ({ph}) AND entity_id LIKE 'actor:%'", cand_ids):
                actor_map.setdefault(r["event_id"], set()).add(r["entity_id"])
    actor_ids = {e["id"] for e in event.get("_entities") or [] if e.get("type") == "actor"}
    title_tokens = _tok(event.get("summary") or "")
    best, best_key = None, 0.0
    for row in rows:
        if row["id"] == event["id"]:
            continue
        if not _type_compatible(event["event_type"], row["event_type"]):
            continue
        if _time_delta_hours(event.get("occurred_at"), row["occurred_at"]) > window_h:
            continue
        if event.get("country") and row["country"] and event["country"] != row["country"]:
            continue
        score = jaccard(title_tokens, _tok(row["summary"] or ""))
        same_city = bool(event.get("city") and row["city"] and event["city"] == row["city"])
        shared_actors = len(actor_ids & actor_map.get(row["id"], set()))
        # Title similarity is the main signal; same city or a shared actor lets
        # us merge differently-worded reports of the same incident.
        if score < 0.52 and not (score >= 0.18 and (same_city or shared_actors)):
            continue
        key = score + (0.1 if same_city else 0) + (0.1 if shared_actors else 0)
        if key > best_key:
            best, best_key = dict(row), key
    return best


def corroborate(event: dict, signals: list[dict]) -> dict:
    media = [s for s in signals if (s.get("source_tier") or "unknown") != "social"]
    social = [s for s in signals if (s.get("source_tier") or "unknown") == "social"]
    human = [s for s in media if (s.get("source_tier") or "unknown") != "dataset"]
    titles: dict[str, set[str]] = {}
    for s in media:
        key = normalize_title(s.get("title"))[:180] or (s.get("url") or "")
        titles.setdefault(key, set()).add(s.get("publisher") or s.get("source_id") or "")
    # Same headline across outlets is syndication: count one representative.
    independent_publishers = {sorted(pubs)[0] for pubs in titles.values() if pubs}
    independent = len(independent_publishers)
    countries = sorted({s.get("publisher_country") for s in human if s.get("publisher_country")})
    languages = sorted({s.get("language") for s in human if s.get("language")})
    official = any(s.get("source_tier") == "official" for s in media)
    dataset = any(s.get("source_tier") == "dataset" for s in media)
    social_only = not media and bool(social)
    cross_border = len(countries) >= 2 or len(languages) >= 2
    if social_only:
        level = "social_only"
    elif independent >= 3:
        level = "strong"
    elif independent >= 2:
        # Two independent reports are strong when they cross a border/language
        # or one of them is an official source; otherwise keep "medium".
        level = "strong" if (cross_border or official) else "medium"
    elif dataset:
        level = "dataset"
    elif official:
        level = "official"
    elif independent == 1:
        level = "single"
    else:
        level = "unknown"
    notes = []
    collapsed = max(0, len(media) - independent)
    if collapsed:
        notes.append(f"{collapsed} 条媒体信号标题相同，按转载/同稿计，不计入独立来源")
    if social:
        notes.append(f"另有 {len(social)} 条社交媒体信号，不计入独立确认")
    if official:
        notes.append("包含官方来源")
    if dataset:
        notes.append("包含结构化数据集来源")
    if dataset and not human:
        notes.append("只有数据集信号，尚未经媒体或官方独立确认")
    if social_only:
        notes.append("仅有社交媒体信号，尚无媒体或官方确认")
    if independent >= 3 and not cross_border:
        notes.append("多源，但信源集中在同一国家/语种")
    elif independent >= 2 and cross_border:
        notes.append(f"跨 {len(countries)} 个信源国家 / {len(languages)} 种原始语种")
    return {
        "cross_border": cross_border,
        "level": level,
        "label": LEVEL_LABELS[level],
        "independent_sources": independent,
        "media_signals": len(media),
        "social_signals": len(social),
        "publishers": sorted({s.get("publisher") for s in media if s.get("publisher")}),
        "countries": countries,
        "languages": languages,
        "official": official,
        "dataset": dataset,
        "social_only": social_only,
        "media_confirmed": bool(media),
        "syndication_collapsed": collapsed,
        "notes": notes,
    }


def confidence_score(event: dict, corr: dict) -> float:
    tiers = []
    for s in event.get("signals") or []:
        tiers.append(TIER_WEIGHTS.get(s.get("source_tier") or "unknown", 0.3))
    source_strength = max(tiers) if tiers else 0.3
    independence = 1.0 - 1.0 / (1.0 + max(0, corr.get("independent_sources", 0)))
    official = 1.0 if corr.get("official") else 0.0
    geo = {"exact": 1.0, "city": 0.8, "admin1": 0.6, "country": 0.4}.get(
        event.get("geo_precision") or "unknown", 0.2)
    tprec = {"minute": 1.0, "hour": 0.9, "day": 0.7, "month": 0.4}.get(
        event.get("time_precision") or "unknown", 0.2)
    consistency = 1.0
    score = (0.30 * source_strength + 0.25 * independence + 0.15 * official
             + 0.10 * geo + 0.10 * tprec + 0.10 * consistency)
    return round(max(0.0, min(1.0, score)), 3)


def recompute_event(event_id: str) -> None:
    event = db.get_event(event_id)
    if not event:
        return
    signals = event.get("signals") or []
    corr = corroborate(event, signals)
    score = confidence_score(event, corr)
    db.update_event(
        event_id,
        confidence=score,
        confidence_label=corr["label"],
        corroboration_json=json.dumps(corr, ensure_ascii=False),
        updated_at=now_iso(),
    )


def handle_item(source: dict, item, *, new_only: bool = False) -> str | None:
    sig = build_signal(source, item)
    inserted = db.insert_signal(sig)
    event = build_event(source, item, sig)
    if not event:
        return None
    existing = db.get_event_by_fingerprint(event["fingerprint"])
    if existing:
        db.link_signal(existing["id"], sig["id"], "source", item.quote)
        db.update_event(existing["id"], last_seen_at=now_iso())
        recompute_event(existing["id"])
        return None if new_only else existing["id"]
    if not inserted:
        # Signal already seen, but event was not; still attach it.
        pass
    candidate = find_near_duplicate(event)
    if candidate:
        event["canonical_id"] = candidate["id"]
        db.insert_event({k: v for k, v in event.items() if not k.startswith("_")})
        db.link_signal(event["id"], sig["id"], "source", item.quote)
        db.link_signal(candidate["id"], sig["id"], "source", item.quote)
        db.link_event(candidate["id"], event["id"], "cluster_member", 0.5)
        for e in event.get("_entities") or []:
            ent = {"id": e["id"], "type": e.get("type", "unknown"),
                   "name": e.get("name") or e["id"], "country": e.get("country")}
            db.upsert_entity(ent)
            db.link_entity(candidate["id"], e["id"], _role_for(e, event["domain"]), 0.7)
        db.update_event(candidate["id"], last_seen_at=now_iso())
        recompute_event(candidate["id"])
        return None if new_only else candidate["id"]
    created = db.insert_event({k: v for k, v in event.items() if not k.startswith("_")})
    db.link_signal(event["id"], sig["id"], "source", item.quote)
    _link_entities(event)
    recompute_event(event["id"])
    return None if new_only and not created else event["id"]
