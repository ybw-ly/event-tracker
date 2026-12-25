# -*- coding: utf-8 -*-
"""SQLite storage for signals, events, entities and watchboards."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from . import config
from .textutil import now_iso

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS translations (
    text_hash TEXT NOT NULL,
    target TEXT NOT NULL,
    source_text TEXT,
    translated_text TEXT,
    model TEXT,
    created_at TEXT,
    PRIMARY KEY (text_hash, target)
);

CREATE TABLE IF NOT EXISTS article_cache (
    url TEXT PRIMARY KEY,
    title TEXT,
    excerpt TEXT,
    status TEXT,
    error TEXT,
    fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    domain TEXT,
    kind TEXT NOT NULL,
    url TEXT,
    homepage TEXT,
    license TEXT,
    attribution TEXT,
    tier TEXT DEFAULT 'unknown',
    country TEXT,
    language TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    schedule TEXT,
    refresh_minutes INTEGER NOT NULL DEFAULT 60,
    config_json TEXT,
    last_sync_at TEXT,
    last_status TEXT,
    last_error TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_success_at TEXT,
    last_item_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS source_state (
    source_id TEXT PRIMARY KEY,
    cursor TEXT,
    etag TEXT,
    last_modified TEXT,
    dataset_version TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    external_id TEXT,
    url TEXT,
    title TEXT,
    body TEXT,
    language TEXT,
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT,
    archive_url TEXT,
    payload_json TEXT,
    license TEXT,
    publisher TEXT,
    publisher_country TEXT,
    source_tier TEXT,
    domain_hint TEXT
);
CREATE INDEX IF NOT EXISTS idx_signals_published ON signals(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_signals_source ON signals(source_id, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_signals_fetched ON signals(fetched_at DESC);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    canonical_id TEXT,
    domain TEXT NOT NULL,
    event_type TEXT NOT NULL,
    subtype TEXT,
    occurred_at TEXT,
    occurred_end TEXT,
    time_precision TEXT NOT NULL DEFAULT 'unknown',
    country TEXT,
    admin1 TEXT,
    city TEXT,
    place_id TEXT,
    lat REAL,
    lon REAL,
    geo_precision TEXT,
    summary TEXT,
    status TEXT NOT NULL DEFAULT 'reported',
    confidence REAL NOT NULL DEFAULT 0,
    confidence_label TEXT,
    corroboration_json TEXT,
    magnitude_json TEXT,
    fingerprint TEXT NOT NULL UNIQUE,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_domain_type ON events(domain, event_type, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_geo ON events(country, admin1, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_canonical ON events(canonical_id);
CREATE INDEX IF NOT EXISTS idx_events_canonical_time ON events(canonical_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_confidence ON events(confidence DESC);

CREATE TABLE IF NOT EXISTS event_signals (
    event_id TEXT NOT NULL,
    signal_id TEXT NOT NULL,
    relation TEXT NOT NULL DEFAULT 'source',
    quote TEXT,
    PRIMARY KEY (event_id, signal_id, relation)
);
CREATE INDEX IF NOT EXISTS idx_event_signals_signal ON event_signals(signal_id);

CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    aliases_json TEXT,
    identifiers_json TEXT,
    country TEXT,
    attributes_json TEXT,
    risk_json TEXT,
    first_seen_at TEXT,
    last_seen_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_entities_type_name ON entities(type, name);

CREATE TABLE IF NOT EXISTS event_entities (
    event_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    role TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (event_id, entity_id, role)
);
CREATE INDEX IF NOT EXISTS idx_event_entities_entity ON event_entities(entity_id);

CREATE TABLE IF NOT EXISTS event_links (
    from_event_id TEXT NOT NULL,
    to_event_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    confidence REAL,
    PRIMARY KEY (from_event_id, to_event_id, relation)
);

CREATE TABLE IF NOT EXISTS watchboards (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    domain TEXT,
    definition_json TEXT NOT NULL,
    created_at TEXT,
    updated_at TEXT,
    owner TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS watchboard_events (
    watchboard_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    added_at TEXT,
    PRIMARY KEY (watchboard_id, event_id)
);

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    watchboard_id TEXT,
    name TEXT,
    rule_json TEXT NOT NULL,
    channel TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_fired_at TEXT
);

CREATE TABLE IF NOT EXISTS alert_fires (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id TEXT,
    event_id TEXT,
    fired_at TEXT,
    seen INTEGER NOT NULL DEFAULT 0,
    UNIQUE(alert_id, event_id, fired_at)
);
"""


_local = threading.local()


def connect() -> sqlite3.Connection:
    """Thread-local connection, reused across calls in the same worker thread."""
    config.ensure_dirs()
    path = str(config.DB_PATH)
    conn = getattr(_local, "conn", None)
    if conn is not None and getattr(_local, "path", None) == path:
        return conn
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    # journal_mode=WAL is set once in init_db(). Re-running it on every new
    # thread connection needs a write lock and can block API reads while the
    # ingest workers are syncing.
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    _local.conn = conn
    _local.path = path
    return conn


def reset_connection() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _local.conn = None
    _local.path = None


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        # 老库没有 owner 列：补上，已有看板归 shared(owner='')，所有人可见只读。
        cols = {r[1] for r in conn.execute("PRAGMA table_info(watchboards)")}
        if "owner" not in cols:
            conn.execute(
                "ALTER TABLE watchboards ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_watchboards_owner ON watchboards(owner)")
        source_cols = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
        for column, ddl in (
            ("consecutive_failures", "INTEGER NOT NULL DEFAULT 0"),
            ("last_success_at", "TEXT"),
            ("last_item_count", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if column not in source_cols:
                conn.execute(f"ALTER TABLE sources ADD COLUMN {column} {ddl}")
        conn.execute(
            "UPDATE sources SET last_success_at=last_sync_at "
            "WHERE last_status='ok' AND last_success_at IS NULL")
        conn.commit()


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def upsert_source(src: dict) -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO sources
               (id,name,domain,kind,url,homepage,license,attribution,tier,country,language,
                enabled,schedule,refresh_minutes,config_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, domain=excluded.domain, kind=excluded.kind,
                 url=excluded.url, homepage=excluded.homepage, license=excluded.license,
                 attribution=excluded.attribution, tier=excluded.tier,
                 country=excluded.country, language=excluded.language,
                 enabled=excluded.enabled, schedule=excluded.schedule,
                 refresh_minutes=excluded.refresh_minutes,
                 config_json=excluded.config_json""",
            (
                src.get("id"), src.get("name") or src.get("id"), src.get("domain"),
                src.get("kind"), src.get("url"), src.get("homepage"), src.get("license"),
                src.get("attribution"), src.get("tier", "unknown"), src.get("country"),
                src.get("language"), 1 if src.get("enabled", True) else 0,
                src.get("schedule"), int(src.get("refresh_minutes", 60)),
                _json(src.get("config", src.get("config_json", {}))),
            ),
        )
        conn.commit()


def source_count() -> int:
    with connect() as conn:
        return conn.execute("SELECT count(*) FROM sources").fetchone()[0]


def get_sources(enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM sources"
    if enabled_only:
        sql += " WHERE enabled=1"
    sql += " ORDER BY domain, name"
    with connect() as conn:
        rows = conn.execute(sql).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["config"] = _loads(d.pop("config_json", None), {})
        out.append(d)
    return out


def get_source(source_id: str) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["config"] = _loads(d.pop("config_json", None), {})
    return d


def set_source_status(source_id: str, status: str, error: str | None = None,
                      synced: bool = False, item_count: int | None = None) -> None:
    with connect() as conn:
        if synced and status in ("ok", "not_modified"):
            now = now_iso()
            conn.execute(
                "UPDATE sources SET last_sync_at=?, last_status=?, last_error=?, "
                "consecutive_failures=0, last_success_at=?, "
                "last_item_count=COALESCE(?, last_item_count) WHERE id=?",
                (now, status, (error or "")[:500], now, item_count, source_id),
            )
        elif synced:
            conn.execute(
                "UPDATE sources SET last_sync_at=?, last_status=?, last_error=?, "
                "consecutive_failures=consecutive_failures+1 WHERE id=?",
                (now_iso(), status, (error or "")[:500], source_id),
            )
        else:
            conn.execute(
                "UPDATE sources SET last_status=?, last_error=? WHERE id=?",
                (status, (error or "")[:500], source_id),
            )
        conn.commit()


def get_state(source_id: str) -> dict:
    with connect() as conn:
        r = conn.execute("SELECT * FROM source_state WHERE source_id=?", (source_id,)).fetchone()
    return dict(r) if r else {"source_id": source_id}


def set_state(source_id: str, **fields) -> None:
    current = get_state(source_id)
    merged = {**current, **fields, "source_id": source_id, "updated_at": now_iso()}
    with connect() as conn:
        conn.execute(
            """INSERT INTO source_state (source_id,cursor,etag,last_modified,dataset_version,updated_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(source_id) DO UPDATE SET
                 cursor=excluded.cursor, etag=excluded.etag,
                 last_modified=excluded.last_modified,
                 dataset_version=excluded.dataset_version, updated_at=excluded.updated_at""",
            (source_id, merged.get("cursor"), merged.get("etag"),
             merged.get("last_modified"), merged.get("dataset_version"),
             merged.get("updated_at")),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

SIGNAL_FIELDS = [
    "id", "source_id", "external_id", "url", "title", "body", "language",
    "published_at", "fetched_at", "content_hash", "archive_url", "payload_json",
    "license", "publisher", "publisher_country", "source_tier", "domain_hint",
]


def insert_signal(sig: dict) -> bool:
    values = [sig.get(k) for k in SIGNAL_FIELDS]
    with connect() as conn:
        # Source metadata (tier, publisher, language) can change when the
        # catalog is edited. Keep the content fields stable but refresh those.
        cur = conn.execute(
            f"INSERT INTO signals ({','.join(SIGNAL_FIELDS)}) "
            f"VALUES ({','.join('?' for _ in SIGNAL_FIELDS)}) "
            "ON CONFLICT(id) DO UPDATE SET "
            "publisher=excluded.publisher, "
            "publisher_country=excluded.publisher_country, "
            "source_tier=excluded.source_tier, "
            "language=excluded.language, "
            "domain_hint=excluded.domain_hint, "
            "license=excluded.license",
            values,
        )
        conn.commit()
        return cur.rowcount > 0


def get_signal(signal_id: str) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM signals WHERE id=?", (signal_id,)).fetchone()
    return dict(r) if r else None


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

EVENT_FIELDS = [
    "id", "canonical_id", "domain", "event_type", "subtype", "occurred_at",
    "occurred_end", "time_precision", "country", "admin1", "city", "place_id",
    "lat", "lon", "geo_precision", "summary", "status", "confidence",
    "confidence_label", "corroboration_json", "magnitude_json", "fingerprint",
    "first_seen_at", "last_seen_at", "updated_at",
]


def insert_event(ev: dict) -> bool:
    values = [ev.get(k) for k in EVENT_FIELDS]
    with connect() as conn:
        cur = conn.execute(
            f"INSERT OR IGNORE INTO events ({','.join(EVENT_FIELDS)}) "
            f"VALUES ({','.join('?' for _ in EVENT_FIELDS)})",
            values,
        )
        conn.commit()
        return cur.rowcount > 0


def get_event_by_fingerprint(fingerprint: str) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM events WHERE fingerprint=?", (fingerprint,)).fetchone()
    return dict(r) if r else None


def update_event(event_id: str, **fields) -> None:
    if not fields:
        return
    allowed = {k: v for k, v in fields.items() if k in EVENT_FIELDS and k not in ("id", "fingerprint")}
    if not allowed:
        return
    sets = ", ".join(f"{k}=?" for k in allowed)
    with connect() as conn:
        conn.execute(f"UPDATE events SET {sets} WHERE id=?", (*allowed.values(), event_id))
        conn.commit()


def link_signal(event_id: str, signal_id: str, relation: str = "source",
                quote: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO event_signals (event_id,signal_id,relation,quote) VALUES (?,?,?,?)",
            (event_id, signal_id, relation, quote),
        )
        conn.commit()


def upsert_entity(ent: dict) -> None:
    now = now_iso()
    with connect() as conn:
        conn.execute(
            """INSERT INTO entities
               (id,type,name,aliases_json,identifiers_json,country,attributes_json,risk_json,
                first_seen_at,last_seen_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name,
                 aliases_json=COALESCE(excluded.aliases_json, entities.aliases_json),
                 identifiers_json=COALESCE(excluded.identifiers_json, entities.identifiers_json),
                 country=COALESCE(excluded.country, entities.country),
                 attributes_json=COALESCE(excluded.attributes_json, entities.attributes_json),
                 risk_json=COALESCE(excluded.risk_json, entities.risk_json),
                 last_seen_at=excluded.last_seen_at""",
            (
                ent["id"], ent.get("type", "unknown"), ent.get("name") or ent["id"],
                _json(ent.get("aliases")) if ent.get("aliases") else None,
                _json(ent.get("identifiers")) if ent.get("identifiers") else None,
                ent.get("country"),
                _json(ent.get("attributes")) if ent.get("attributes") else None,
                _json(ent.get("risk")) if ent.get("risk") else None,
                ent.get("first_seen_at") or now, now,
            ),
        )
        conn.commit()


def link_entity(event_id: str, entity_id: str, role: str, confidence: float = 1.0) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO event_entities (event_id,entity_id,role,confidence) VALUES (?,?,?,?)",
            (event_id, entity_id, role, confidence),
        )
        conn.commit()


def link_event(from_event_id: str, to_event_id: str, relation: str, confidence: float = 0.5) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO event_links (from_event_id,to_event_id,relation,confidence) VALUES (?,?,?,?)",
            (from_event_id, to_event_id, relation, confidence),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def _event_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["corroboration"] = _loads(d.pop("corroboration_json", None), {})
    d["magnitude"] = _loads(d.pop("magnitude_json", None), {})
    return d


def _attach_children(events: list[dict]) -> None:
    if not events:
        return
    ids = [e["id"] for e in events]
    placeholders = ",".join("?" for _ in ids)
    with connect() as conn:
        sig_rows = conn.execute(
            f"""SELECT es.event_id, es.relation, es.quote, s.*
                FROM event_signals es JOIN signals s ON s.id=es.signal_id
                WHERE es.event_id IN ({placeholders})""",
            ids,
        ).fetchall()
        ent_rows = conn.execute(
            f"""SELECT ee.event_id, ee.role, ee.confidence AS link_confidence,
                       e.id AS entity_id, e.type AS entity_type, e.name AS entity_name,
                       e.country AS entity_country
                FROM event_entities ee JOIN entities e ON e.id=ee.entity_id
                WHERE ee.event_id IN ({placeholders})""",
            ids,
        ).fetchall()
    sig_map: dict[str, list[dict]] = {i: [] for i in ids}
    for r in sig_rows:
        d = dict(r)
        d.pop("event_id", None)
        sig_map[r["event_id"]].append(d)
    ent_map: dict[str, list[dict]] = {i: [] for i in ids}
    for r in ent_rows:
        ent_map[r["event_id"]].append({
            "id": r["entity_id"], "type": r["entity_type"], "name": r["entity_name"],
            "country": r["entity_country"], "role": r["role"],
            "confidence": r["link_confidence"],
        })
    for e in events:
        sigs = sig_map.get(e["id"], [])
        e["signals"] = sigs
        e["entities"] = ent_map.get(e["id"], [])
        e["signal_count"] = len(sigs)
        publishers = sorted({s.get("publisher") for s in sigs if s.get("publisher")})
        e["publishers"] = publishers
        e["languages"] = sorted({s.get("language") for s in sigs if s.get("language")})
        e["social_count"] = sum(1 for s in sigs if s.get("source_tier") == "social")
        e["media_count"] = sum(1 for s in sigs if s.get("source_tier") != "social")
        e["is_gdelt"] = any(
            s.get("source_id") == "gdelt-events" or s.get("publisher") == "GDELT"
            for s in sigs
        )


def _attach_counts(events: list[dict]) -> None:
    """Lightweight digest metadata: no full signal bodies or entities."""
    if not events:
        return
    gdelt_ids: set[str] = set()
    ids = [e["id"] for e in events]
    with connect() as conn:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""SELECT DISTINCT es.event_id
                    FROM event_signals es JOIN signals s ON s.id=es.signal_id
                    WHERE es.event_id IN ({ph})
                      AND (s.source_id='gdelt-events' OR s.publisher='GDELT')""",
                chunk,
            ).fetchall()
            gdelt_ids.update(r[0] for r in rows)
    for e in events:
        c = e.get("corroboration") or {}
        e["media_count"] = int(c.get("media_signals") or 0)
        e["social_count"] = int(c.get("social_signals") or 0)
        e["is_gdelt"] = e["id"] in gdelt_ids


def query_events(domain: str | None = None, event_type: str | None = None,
                 hours: int = 168, country: str | None = None, q: str | None = None,
                 min_confidence: float = 0.0, source_type: str | None = None,
                 watchboard: dict | None = None, limit: int = 100, offset: int = 0,
                 use_keywords: bool = True, compact: bool = False) -> tuple[list[dict], int]:
    where = ["canonical_id IS NULL"]
    params: list[Any] = []
    if domain and domain != "all":
        where.append("domain=?")
        params.append(domain)
    if event_type and event_type != "all":
        where.append("event_type=?")
        params.append(event_type)
    if hours and hours > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0).isoformat()
        where.append("occurred_at >= ?")
        params.append(cutoff)
    if country and country != "all":
        where.append("country=?")
        params.append(country)
    if q:
        where.append("(summary LIKE ? OR city LIKE ? OR country LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if min_confidence:
        where.append("confidence >= ?")
        params.append(min_confidence)
    if source_type == "social":
        where.append(
            "EXISTS (SELECT 1 FROM event_signals es JOIN signals s ON s.id=es.signal_id "
            "WHERE es.event_id=events.id AND s.source_tier='social')"
        )
    elif source_type == "media":
        where.append(
            "EXISTS (SELECT 1 FROM event_signals es JOIN signals s ON s.id=es.signal_id "
            "WHERE es.event_id=events.id AND COALESCE(s.source_tier,'')!='social')"
        )
    if watchboard:
        definition = watchboard.get("definition") or {}
        countries = definition.get("countries") or []
        types = definition.get("event_types") or []
        if countries:
            where.append("country IN (" + ",".join("?" for _ in countries) + ")")
            params.extend(countries)
        if types:
            where.append("event_type IN (" + ",".join("?" for _ in types) + ")")
            params.extend(types)
        if watchboard.get("domain"):
            where.append("domain=?")
            params.append(watchboard["domain"])
    sql_where = " AND ".join(where)
    with connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM events WHERE {sql_where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM events WHERE {sql_where} ORDER BY occurred_at DESC, confidence DESC "
            f"LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)),
        ).fetchall()
    events = [_event_dict(r) for r in rows]
    if compact:
        _attach_counts(events)
    else:
        _attach_children(events)
    # Watchboard keyword filtering (cheap post-filter, after SQL narrowing).
    if watchboard and use_keywords:
        keywords = [k.lower() for k in (watchboard.get("definition") or {}).get("keywords", []) if k]
        if keywords:
            filtered = []
            for e in events:
                hay = (e.get("summary") or "").lower()
                if any(k in hay for k in keywords):
                    filtered.append(e)
            events = filtered
            total = len(events)
    return events, total


def get_event(event_id: str) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not r:
        return None
    e = _event_dict(r)
    _attach_children([e])
    with connect() as conn:
        members = conn.execute(
            "SELECT id,occurred_at,summary,confidence,confidence_label FROM events "
            "WHERE canonical_id=? ORDER BY occurred_at",
            (event_id,),
        ).fetchall()
        links = conn.execute(
            "SELECT * FROM event_links WHERE from_event_id=? OR to_event_id=?",
            (event_id, event_id),
        ).fetchall()
    e["cluster_members"] = [dict(x) for x in members]
    e["links"] = [dict(x) for x in links]
    return e


def get_entity(entity_id: str) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
        if not r:
            return None
        ev_rows = conn.execute(
            """SELECT e.*, ee.role, ee.confidence AS link_confidence
               FROM event_entities ee JOIN events e ON e.id=ee.event_id
               WHERE ee.entity_id=? AND e.canonical_id IS NULL
               ORDER BY e.occurred_at DESC LIMIT 200""",
            (entity_id,),
        ).fetchall()
    d = dict(r)
    d["aliases"] = _loads(d.pop("aliases_json", None), [])
    d["identifiers"] = _loads(d.pop("identifiers_json", None), {})
    d["attributes"] = _loads(d.pop("attributes_json", None), {})
    d["risk"] = _loads(d.pop("risk_json", None), {})
    events = []
    for row in ev_rows:
        x = _event_dict(row)
        x["role"] = row["role"]
        events.append(x)
    d["events"] = events
    return d


def query_entities(q: str | None = None, entity_type: str | None = None,
                   limit: int = 100) -> list[dict]:
    where, params = [], []
    if q:
        where.append("(name LIKE ? OR aliases_json LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%"])
    if entity_type and entity_type != "all":
        where.append("type=?")
        params.append(entity_type)
    sql = "SELECT * FROM entities"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY last_seen_at DESC LIMIT ?"
    params.append(int(limit))
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["aliases"] = _loads(d.pop("aliases_json", None), [])
        d["identifiers"] = _loads(d.pop("identifiers_json", None), {})
        d["risk"] = _loads(d.pop("risk_json", None), {})
        out.append(d)
    return out


def source_stats() -> dict:
    with connect() as conn:
        rows = conn.execute(
            """SELECT s.id, COUNT(g.id) AS signal_count, MAX(g.published_at) AS last_signal
               FROM sources s LEFT JOIN signals g ON g.source_id=s.id
               GROUP BY s.id"""
        ).fetchall()
    return {r["id"]: {"signal_count": r["signal_count"], "last_signal": r["last_signal"]} for r in rows}


IMPORTANCE_WEIGHTS = {
    "mass_violence": 10, "strike": 8, "casualty": 8, "armed_clash": 6,
    "chokepoint_disruption": 8, "port_anomaly": 6, "vessel_anomaly": 5,
    "sanction": 6, "indictment": 5, "network_change": 6, "market_activity": 5,
    "contract_award": 6, "production": 5, "test": 6, "export_control": 7,
    "seizure": 5, "assault": 4, "homicide": 5, "kidnapping": 5,
    "ceasefire": 7, "territorial_change": 7, "arms_transfer": 7,
}


def event_importance(event: dict) -> float:
    """A transparent ranking for the digest's 'most important' column.

    Not a truth score: confidence + independent-source structure + recency +
    a small event-type weight (mass violence / strikes / chokepoints rank high).
    """
    c = event.get("corroboration") or {}
    score = (event.get("confidence") or 0) * 50
    score += min(int(c.get("independent_sources") or 0), 5) * 8
    score += min(int(c.get("media_signals") or 0), 8) * 2
    score += 6 if c.get("official") else 0
    score += 3 if c.get("dataset") else 0
    try:
        dt = datetime.fromisoformat(str(event.get("occurred_at") or "").replace("Z", "+00:00"))
        age_h = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0)
        score += max(0.0, 12.0 - age_h / 12.0)
    except (TypeError, ValueError):
        pass
    score += IMPORTANCE_WEIGHTS.get(event.get("event_type") or "", 0)
    return round(score, 1)


COMPACT_KEYS = (
    "id", "domain", "event_type", "occurred_at", "time_precision", "country",
    "city", "lat", "lon", "geo_precision", "summary", "status", "confidence",
    "confidence_label", "corroboration", "entities", "magnitude", "importance",
    "is_gdelt",
)


def _compact_event(event: dict) -> dict:
    out = {k: event.get(k) for k in COMPACT_KEYS if k in event}
    out["importance"] = event.get("importance", event_importance(event))
    return out


def _split_digest(items: list[dict], per_topic: int) -> dict:
    for e in items:
        e["importance"] = event_importance(e)
    # Prefer events with at least one media/official/dataset signal for the
    # "latest" slots. Within that, prefer human media over GDELT's machine
    # coding. Social-only posts are still shown when a topic has too few
    # confirmed items, but they should not crowd out reported events.
    media_items = [e for e in items if (e.get("media_count") or 0) > 0]
    human_media = [e for e in media_items if not e.get("is_gdelt")]
    if len(human_media) >= per_topic:
        latest_pool = human_media
    elif len(media_items) >= per_topic:
        latest_pool = media_items
    else:
        latest_pool = items
    latest = sorted(latest_pool, key=lambda e: e.get("occurred_at") or "", reverse=True)[:per_topic]
    latest_ids = {e["id"] for e in latest}
    important = sorted(
        [e for e in items if e["id"] not in latest_ids],
        key=lambda e: (e.get("importance", 0), e.get("occurred_at") or ""),
        reverse=True,
    )[:per_topic]
    shown = latest_ids | {e["id"] for e in important}
    rest = [e for e in items if e["id"] not in shown]
    rest.sort(key=lambda e: (e.get("importance", 0), e.get("occurred_at") or ""), reverse=True)
    return {
        "latest": [_compact_event(e) for e in latest],
        "important": [_compact_event(e) for e in important],
        "rest": [_compact_event(e) for e in rest[:30]],
        "rest_count": len(rest),
    }


def digest(hours: int = 168, per_topic: int = 3, domain: str | None = None,
           event_type: str | None = None, country: str | None = None,
           q: str | None = None, min_confidence: float = 0.0,
           source_type: str | None = None, watchboard_id: str | None = None,
           owner: str | None = None) -> dict:
    """Topic digest: latest N + most important N per watchboard, rest folded."""
    boards = list_watchboards(owner)
    if watchboard_id and watchboard_id != "all":
        boards = [b for b in boards if b["id"] == watchboard_id]
    order = {w["id"]: i for i, w in enumerate(config.watchboards_config())}
    boards.sort(key=lambda w: order.get(w["id"], 999))

    # One broad query, then in-memory board matching. Querying each board
    # separately re-attached the same events up to nine times and made the
    # digest take 15s+ while ingest workers were running.
    all_items = query_events(
        domain=domain, event_type=event_type, hours=hours, country=country,
        q=q, min_confidence=min_confidence, source_type=source_type,
        limit=5000, use_keywords=False, compact=True,
    )[0]
    board_items: dict[str, list[dict]] = {}
    for wb in boards:
        definition = wb.get("definition") or {}
        countries = set(definition.get("countries") or [])
        types = set(definition.get("event_types") or [])
        wb_domain = wb.get("domain")
        board_items[wb["id"]] = [
            e for e in all_items
            if (not countries or e.get("country") in countries)
            and (not types or e.get("event_type") in types)
            and (not wb_domain or e.get("domain") == wb_domain)
        ]
    # Assign each event to one topic. Prefer the topic whose domain matches.
    assigned: dict[str, str] = {}
    for wb in boards:
        for e in board_items[wb["id"]]:
            prev = assigned.get(e["id"])
            if prev is None:
                assigned[e["id"]] = wb["id"]
            else:
                prev_wb = next((x for x in boards if x["id"] == prev), None)
                if wb.get("domain") == e.get("domain") and (
                        not prev_wb or prev_wb.get("domain") != e.get("domain")):
                    assigned[e["id"]] = wb["id"]

    topics = []
    seen: set[str] = set()
    for wb in boards:
        items = [e for e in board_items[wb["id"]] if assigned.get(e["id"]) == wb["id"]]
        if not items:
            continue
        seen.update(e["id"] for e in items)
        part = _split_digest(items, per_topic)
        topics.append({
            "id": wb["id"], "name": wb["name"], "domain": wb.get("domain"),
            "total": len(items), **part,
        })

    if not watchboard_id or watchboard_id == "all":
        ungrouped = [e for e in all_items if e["id"] not in seen]
        if ungrouped:
            part = _split_digest(ungrouped, per_topic)
            topics.append({
                "id": "ungrouped", "name": "未归类", "domain": None,
                "total": len(ungrouped), **part,
            })

    topics.sort(key=lambda t: (t["id"] == "ungrouped", order.get(t["id"], 999)))
    return {"hours": hours, "per_topic": per_topic, "topics": topics, "generated_at": now_iso()}


def stats(hours: int = 24) -> dict:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).replace(microsecond=0).isoformat()
    with connect() as conn:
        total_events = conn.execute("SELECT COUNT(*) FROM events WHERE canonical_id IS NULL").fetchone()[0]
        total_signals = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        recent = conn.execute(
            "SELECT COUNT(*) FROM events WHERE canonical_id IS NULL AND occurred_at>=?", (cutoff,)
        ).fetchone()[0]
        strong = conn.execute(
            "SELECT COUNT(*) FROM events WHERE canonical_id IS NULL AND occurred_at>=? "
            "AND confidence_label IN ('强证据','strong')", (cutoff,)
        ).fetchone()[0]
        social_only = conn.execute(
            "SELECT COUNT(*) FROM events WHERE canonical_id IS NULL AND occurred_at>=? "
            "AND (corroboration_json LIKE '%\"social_only\":true%' "
            "OR corroboration_json LIKE '%\"social_only\": true%')", (cutoff,)
        ).fetchone()[0]
        by_domain = conn.execute(
            "SELECT domain, COUNT(*) c FROM events WHERE canonical_id IS NULL AND occurred_at>=? "
            "GROUP BY domain", (cutoff,)
        ).fetchall()
        by_label = conn.execute(
            "SELECT confidence_label, COUNT(*) c FROM events WHERE canonical_id IS NULL "
            "AND occurred_at>=? GROUP BY confidence_label", (cutoff,)
        ).fetchall()
        sources = conn.execute("SELECT COUNT(*) FROM sources WHERE enabled=1").fetchone()[0]
        synced = conn.execute(
            "SELECT COUNT(*) FROM sources WHERE enabled=1 AND last_status IN ('ok','not_modified')"
        ).fetchone()[0]
        last_sync = conn.execute("SELECT MAX(last_sync_at) FROM sources").fetchone()[0]
    return {
        "total_events": total_events,
        "total_signals": total_signals,
        "recent_events": recent,
        "strong_events": strong,
        "social_only_events": social_only,
        "by_domain": {r["domain"]: r["c"] for r in by_domain},
        "by_confidence": {r["confidence_label"] or "未评级": r["c"] for r in by_label},
        "sources_enabled": sources,
        "sources_ok": synced,
        "last_sync": last_sync,
        "hours": hours,
    }


# ---------------------------------------------------------------------------
# Watchboards
# ---------------------------------------------------------------------------

def list_watchboards(owner: str | None = None) -> list[dict]:
    """owner=None 返回全部（内部用）；否则只返回该邮箱自己的 + 共享看板。"""
    with connect() as conn:
        if owner is None:
            rows = conn.execute(
                "SELECT * FROM watchboards ORDER BY name").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM watchboards WHERE owner=? OR owner='' ORDER BY name",
                (owner,),
            ).fetchall()
        counts = conn.execute(
            "SELECT watchboard_id, COUNT(*) c FROM watchboard_events GROUP BY watchboard_id"
        ).fetchall()
    cmap = {r["watchboard_id"]: r["c"] for r in counts}
    out = []
    for r in rows:
        d = dict(r)
        d["definition"] = _loads(d.pop("definition_json", None), {})
        d["pinned"] = cmap.get(d["id"], 0)
        out.append(d)
    return out


def get_watchboard(watchboard_id: str, owner: str | None = None) -> dict | None:
    """owner=None 不校验归属；否则共享看板(owner='')和本人看板可读。"""
    with connect() as conn:
        r = conn.execute("SELECT * FROM watchboards WHERE id=?", (watchboard_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    if owner is not None and (d.get("owner") or "") not in (owner, ""):
        return None
    d["definition"] = _loads(d.pop("definition_json", None), {})
    return d


def upsert_watchboard(wb: dict, owner: str = "") -> bool:
    """写入看板；只有同 owner 才能覆盖，避免不同邮箱互改。

    返回 True 表示插入或更新成功，False 表示同 id 已被其他 owner 占用。
    """
    now = now_iso()
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO watchboards
                 (id,name,domain,definition_json,created_at,updated_at,owner)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, domain=excluded.domain,
                 definition_json=excluded.definition_json, updated_at=excluded.updated_at
               WHERE watchboards.owner=excluded.owner""",
            (wb["id"], wb.get("name") or wb["id"], wb.get("domain"),
             _json(wb.get("definition") or {}), now, now, owner or ""),
        )
        conn.commit()
        return cur.rowcount > 0


def pin_event(watchboard_id: str, event_id: str, pinned: bool = True) -> None:
    with connect() as conn:
        conn.execute(
            """INSERT INTO watchboard_events (watchboard_id,event_id,pinned,added_at)
               VALUES (?,?,?,?)
               ON CONFLICT(watchboard_id,event_id) DO UPDATE SET pinned=excluded.pinned""",
            (watchboard_id, event_id, 1 if pinned else 0, now_iso()),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------

def prune(days: int = 180) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()
    with connect() as conn:
        cur = conn.execute("DELETE FROM signals WHERE fetched_at < ?", (cutoff,))
        deleted = cur.rowcount
        conn.execute("DELETE FROM event_signals WHERE signal_id NOT IN (SELECT id FROM signals)")
        conn.execute("DELETE FROM events WHERE occurred_at < ? AND canonical_id IS NOT NULL", (cutoff,))
        conn.execute(
            "DELETE FROM events WHERE occurred_at < ? "
            "AND id NOT IN (SELECT event_id FROM event_signals)",
            (cutoff,),
        )
        conn.commit()
    return deleted
