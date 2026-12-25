# -*- coding: utf-8 -*-
"""Event Tracker HTTP server (stdlib only)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from server import article, config, db, events, ingest, search, taxonomy, translate
    from server.connectors.base import TIER_LABELS
else:
    from . import article, config, db, events, ingest, search, taxonomy, translate
    from .connectors.base import TIER_LABELS

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

CSP = ("default-src 'self'; img-src 'self' data: https:; "
       "style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'self'")


def _q1(qs: dict, key: str, default=None):
    v = qs.get(key)
    return v[0] if v else default


def _int(qs: dict, key: str, default: int) -> int:
    try:
        return int(_q1(qs, key, default))
    except (TypeError, ValueError):
        return default


def _float(qs: dict, key: str, default: float) -> float:
    try:
        return float(_q1(qs, key, default))
    except (TypeError, ValueError):
        return default


def seed_watchboards() -> None:
    for wb in config.watchboards_config():
        if wb.get("id") and not db.get_watchboard(wb["id"]):
            db.upsert_watchboard(wb)


def _event_query(qs: dict, owner: str | None = None) -> tuple[list[dict], int, dict]:
    domain = _q1(qs, "domain")
    event_type = _q1(qs, "type")
    hours = _int(qs, "hours", 168)
    country = _q1(qs, "country")
    q = _q1(qs, "q")
    min_conf = _float(qs, "min_confidence", 0.0)
    source_type = _q1(qs, "source_type")
    limit = min(max(_int(qs, "limit", 80), 1), 5000)
    offset = max(_int(qs, "offset", 0), 0)
    wb = None
    wb_id = _q1(qs, "watchboard")
    filters = {
        "domain": domain or "all", "type": event_type or "all", "hours": hours,
        "country": country or "all", "source_type": source_type or "all",
        "watchboard": wb_id or "all", "limit": limit, "offset": offset,
    }
    if wb_id and wb_id != "all":
        wb = db.get_watchboard(wb_id, owner)
        # 别人的看板按不存在处理，避免静默退回“全部事件”。
        if wb is None:
            return [], 0, filters
    items, total = db.query_events(
        domain=domain, event_type=event_type, hours=hours, country=country, q=q,
        min_confidence=min_conf, source_type=source_type, watchboard=wb,
        limit=limit, offset=offset,
    )
    if wb and (wb.get("definition") or {}).get("min_confidence"):
        floor = float(wb["definition"]["min_confidence"])
        items = [x for x in items if (x.get("confidence") or 0) >= floor]
        total = len(items)
    return items, total, filters


class Handler(BaseHTTPRequestHandler):
    server_version = "EventTracker/0.1"

    def log_message(self, fmt, *args):
        return

    # -- helpers ---------------------------------------------------------
    def _send(self, body: bytes, status: int = 200, ctype: str = "application/json; charset=utf-8",
              extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self._send(body, status, extra={"Cache-Control": "no-store"})

    def _error(self, message: str, status: int = 400):
        self._json({"error": message}, status)

    def _static(self, path: str):
        rel = unquote(path.lstrip("/")) or "index.html"
        target = (config.WEB_DIR / rel).resolve()
        if os.path.commonpath([str(target), str(config.WEB_DIR.resolve())]) != str(config.WEB_DIR.resolve()):
            return self._error("forbidden", 403)
        if not target.exists() or not target.is_file():
            return self._error("not found", 404)
        ctype = MIME.get(target.suffix.lower(), "application/octet-stream")
        self._send(target.read_bytes(), 200, ctype, {"Cache-Control": "no-cache"})

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 2_000_000))
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def _owner(self) -> str:
        value = (self.headers.get("X-Forwarded-User") or "").strip().lower()
        return value[:200] if value else "local"

    def _is_admin(self) -> bool:
        return (self.headers.get("X-Forwarded-Admin") or "").strip() == "1"

    def _can_edit(self, board: dict) -> bool:
        owner = (board.get("owner") or "").lower()
        me = self._owner()
        return owner == me or (owner == "" and (me == "local" or self._is_admin()))

    def _is_public_viewer(self) -> bool:
        return bool((self.headers.get("X-Forwarded-User") or "").strip()) \
            and not self._is_admin()

    def _ingest_state(self) -> dict:
        state = dict(ingest.state())
        if self._is_public_viewer():
            state.pop("last_error", None)
        return state

    # -- GET -------------------------------------------------------------
    def do_GET(self):
        try:
            parts = urlsplit(self.path)
            path = parts.path
            qs = parse_qs(parts.query)
            if path == "/api/live":
                return self._json({"service": "event-tracker", "ok": True})
            if path == "/api/health":
                # 不向公网泄露本机数据库路径。
                return self._json({"service": "event-tracker", "ok": True,
                                   "sources": db.source_count(), **self._ingest_state()})
            if path == "/api/status":
                return self._json({"ingest": self._ingest_state(), "stats": db.stats(24)})
            if path == "/api/stats":
                return self._json(db.stats(_int(qs, "hours", 24)))
            if path == "/api/meta":
                translation = {
                    "provider": translate.TRANSLATE_PROVIDER,
                    "fallback": translate.TRANSLATE_FALLBACK,
                    "model": translate.OLLAMA_MODEL,
                    "ollama_url": translate.OLLAMA_URL,
                    "ollama_ready": translate.ollama_ready(),
                    "ollama_timeout": translate.OLLAMA_TIMEOUT,
                    "cooldown_seconds": translate.OLLAMA_COOLDOWN,
                    "news_url": translate.NEWS_URL,
                    "news_enabled": translate.NEWS_ENABLED,
                    "news_ready": translate.news_ready(),
                }
                # 公网好友不需要知道本机内部服务地址和端口。
                if (self.headers.get("X-Forwarded-User") or "").strip() \
                        and not self._is_admin():
                    for key in ("ollama_url", "news_url", "model"):
                        translation.pop(key, None)
                return self._json({
                    "domains": taxonomy.taxonomy(),
                    "countries": config.country_meta(),
                    "tier_labels": TIER_LABELS,
                    "translation": translation,
                    "version": 1,
                })
            if path == "/api/background":
                evid = (_q1(qs, "id") or "").strip()
                if not evid:
                    return self._error("id is required")
                ev = db.get_event(evid)
                if not ev:
                    return self._error("event not found", 404)
                import ollama_bg
                parts = [
                    f"事件摘要：{ev.get('summary') or ''}",
                    f"领域：{ev.get('domain') or ''} / {ev.get('event_type') or ''}",
                    f"地点：{', '.join(x for x in (ev.get('city'), ev.get('country')) if x)}",
                    f"时间：{ev.get('occurred_at') or ''}",
                ]
                ents = [str(x.get('name') or '') for x in (ev.get('entities') or []) if isinstance(x, dict)]
                if ents:
                    parts.append("相关实体：" + "、".join(dict.fromkeys(ents[:12])))
                for s in (ev.get('signals') or [])[:4]:
                    if isinstance(s, dict):
                        st = (s.get('title') or '').strip()
                        sb = (s.get('body') or s.get('quote') or '').strip()
                        txt = (st + " " + sb).strip()
                        if txt:
                            parts.append("来源材料：" + txt[:600])
                material = "\n".join(parts)
                conn = db.connect()
                res = ollama_bg.background_for(conn, "event:" + str(evid), material, kind="国际事件情报")
                if res.get("ok"):
                    res["id"] = evid
                return self._json(res, 200 if res.get("ok") else 503)
            if path == "/api/events":
                items, total, filters = _event_query(qs, self._owner())
                return self._json({"items": items, "total": total, "filters": filters})
            if path == "/api/search":
                q = _q1(qs, "q")
                if not q or not q.strip():
                    return self._error("q is required")
                return self._json(search.search(
                    q,
                    hours=_int(qs, "hours", 720),
                    limit=min(max(_int(qs, "limit", 40), 1), 100),
                    domain=_q1(qs, "domain"),
                    event_type=_q1(qs, "type"),
                    country=_q1(qs, "country"),
                    source_type=_q1(qs, "source_type"),
                    events_only=_q1(qs, "events_only") in ("1", "true", "yes"),
                ))
            if path == "/api/article":
                url = _q1(qs, "url")
                if not url:
                    return self._error("url is required")
                return self._json(article.fetch_article(url))
            if path == "/api/digest":
                return self._json(db.digest(
                    hours=_int(qs, "hours", 168),
                    per_topic=min(max(_int(qs, "per_topic", 3), 1), 5),
                    domain=_q1(qs, "domain"),
                    event_type=_q1(qs, "type"),
                    country=_q1(qs, "country"),
                    q=_q1(qs, "q"),
                    min_confidence=_float(qs, "min_confidence", 0.0),
                    source_type=_q1(qs, "source_type"),
                    watchboard_id=_q1(qs, "watchboard"),
                    owner=self._owner(),
                ))
            m = re.match(r"^/api/events/([^/]+)$", path)
            if m:
                ev = db.get_event(unquote(m.group(1)))
                return self._json(ev) if ev else self._error("event not found", 404)
            if path == "/api/entities":
                return self._json({"items": db.query_entities(
                    q=_q1(qs, "q"), entity_type=_q1(qs, "type"),
                    limit=min(_int(qs, "limit", 80), 500))})
            m = re.match(r"^/api/entities/([^/]+)$", path)
            if m:
                ent = db.get_entity(unquote(m.group(1)))
                return self._json(ent) if ent else self._error("entity not found", 404)
            if path == "/api/watchboards":
                return self._json({"items": db.list_watchboards(self._owner())})
            m = re.match(r"^/api/watchboards/([^/]+)/events$", path)
            if m:
                qs2 = dict(qs)
                qs2["watchboard"] = [unquote(m.group(1))]
                items, total, filters = _event_query(qs2, self._owner())
                return self._json({"items": items, "total": total, "filters": filters})
            if path == "/api/sources":
                stats = db.source_stats()
                items = []
                for s in db.get_sources():
                    d = dict(s)
                    d.update(stats.get(s["id"], {}))
                    d.pop("config_json", None)
                    items.append(d)
                return self._json({"items": items})
            if path == "/api/export.csv":
                return self._export_csv(qs)
            if path in ("/", ""):
                return self._static("index.html")
            if path.startswith("/api/"):
                return self._error("not found", 404)
            return self._static(path)
        except Exception:
            ingest.log("GET error: " + traceback.format_exc(limit=3))
            return self._error("internal error", 500)

    # -- POST ------------------------------------------------------------
    def do_POST(self):
        try:
            parts = urlsplit(self.path)
            path = parts.path
            if path == "/api/translate":
                body = self._body()
                text = body.get("text") or ""
                if not text.strip():
                    return self._error("text is required")
                return self._json(translate.translate(
                    text, body.get("target") or "zh", body.get("source")))
            if path == "/api/translate/batch":
                body = self._body()
                items = body.get("items") or []
                target = body.get("target") or "zh"
                if not isinstance(items, list) or not items:
                    return self._error("items is required")
                items = items[:20]

                def one(it):
                    return {"id": it.get("id"), **translate.translate(
                        it.get("text") or "", target, it.get("source"))}

                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(one, items))
                return self._json({"items": results})
            if path == "/api/refresh":
                body = self._body()
                sid = body.get("source_id")
                force = bool(body.get("force", True))

                def run():
                    if sid:
                        ingest.sync_one(sid, force=force)
                    else:
                        ingest.sync_due(force=force)
                threading.Thread(target=run, daemon=True).start()
                return self._json({"ok": True, "started": True, "source_id": sid})
            if path == "/api/watchboards":
                body = self._body()
                name = (body.get("name") or "").strip()
                if not name:
                    return self._error("name is required")
                if len(name) > 80:
                    return self._error("name too long", 400)
                definition = body.get("definition") or {}
                if not isinstance(definition, dict):
                    return self._error("definition must be an object", 400)
                if len(json.dumps(definition, ensure_ascii=False)) > 32_000:
                    return self._error("definition too large", 400)
                owner = self._owner()
                slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "board"
                wid = body.get("id") or "wb_" + slug
                if not body.get("id") and owner != "local":
                    # 不同邮箱可能有同名专题：ID 带上邮箱哈希，避免互相覆盖。
                    suffix = hashlib.sha1(owner.encode("utf-8")).hexdigest()[:6]
                    wid = f"{wid}_{suffix}"
                existing = db.get_watchboard(wid)
                if existing is not None:
                    if not self._can_edit(existing):
                        return self._error("该看板属于其他用户，不能修改", 409)
                    target_owner = existing.get("owner") or ""
                else:
                    mine = [x for x in db.list_watchboards(owner)
                            if (x.get("owner") or "") == owner]
                    if len(mine) >= 100:
                        return self._error("看板数量已达上限（100）", 400)
                    target_owner = owner
                ok = db.upsert_watchboard({
                    "id": wid, "name": name, "domain": body.get("domain"),
                    "definition": definition,
                }, target_owner)
                if not ok:
                    return self._error("保存失败：看板 ID 已被占用", 409)
                return self._json({"ok": True, "id": wid})
            m = re.match(r"^/api/watchboards/([^/]+)/pin$", path)
            if m:
                body = self._body()
                if not body.get("event_id"):
                    return self._error("event_id is required")
                wb_id = unquote(m.group(1))
                board = db.get_watchboard(wb_id, self._owner())
                if board is None:
                    return self._error("watchboard not found", 404)
                if not self._can_edit(board):
                    return self._error("共享看板只读，不能置顶", 403)
                if not db.get_event(body["event_id"]):
                    return self._error("event not found", 404)
                db.pin_event(wb_id, body["event_id"], bool(body.get("pinned", True)))
                return self._json({"ok": True})
            if path == "/api/prune":
                body = self._body()
                return self._json({"ok": True, "deleted": db.prune(int(body.get("days", 180)))})
            return self._error("not found", 404)
        except Exception:
            ingest.log("POST error: " + traceback.format_exc(limit=3))
            return self._error("internal error", 500)

    def _export_csv(self, qs: dict):
        items, _total, _filters = _event_query(
            {**qs, "limit": ["5000"]}, self._owner())
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id", "occurred_at", "domain", "event_type", "country", "city",
            "lat", "lon", "summary", "confidence", "confidence_label",
            "independent_sources", "media_signals", "social_signals",
            "publishers", "languages", "status",
        ])
        for e in items:
            c = e.get("corroboration") or {}
            writer.writerow([
                e.get("id"), e.get("occurred_at"), e.get("domain"), e.get("event_type"),
                e.get("country"), e.get("city"), e.get("lat"), e.get("lon"),
                e.get("summary"), e.get("confidence"), e.get("confidence_label"),
                c.get("independent_sources"), c.get("media_signals"), c.get("social_signals"),
                "; ".join(c.get("publishers") or []), "; ".join(c.get("languages") or []),
                e.get("status"),
            ])
        body = ("﻿" + buf.getvalue()).encode("utf-8")
        self._send(body, 200, "text/csv; charset=utf-8", {
            "Content-Disposition": "attachment; filename=events.csv",
            "Cache-Control": "no-store",
        })


def _bind(host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def main():
    parser = argparse.ArgumentParser(description="Event Tracker")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8770")))
    parser.add_argument("--no-fetch", action="store_true",
                        default=os.environ.get("EVENT_NO_FETCH") == "1")
    args = parser.parse_args()

    config.ensure_dirs()
    db.init_db()
    n = ingest.bootstrap_sources()
    seed_watchboards()
    print(f"Event Tracker: {n} sources, db={config.DB_PATH}")
    # Probe the local translation model in the background. A hung Ollama still
    # answers /api/tags, so a 2-token generation is the only reliable check.
    threading.Thread(target=translate.probe_ollama, daemon=True).start()
    if not args.no_fetch:
        ingest.start_scheduler()
        threading.Thread(target=ingest.sync_due, daemon=True).start()
    httpd = _bind(args.host, args.port)
    host, port = httpd.server_address[0], httpd.server_address[1]
    print(f"Listening on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
