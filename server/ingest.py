# -*- coding: utf-8 -*-
"""Source bootstrap, scheduling and ingestion orchestration."""
from __future__ import annotations

import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from . import config, db, events
from .connectors import fetch_source
from .connectors.base import fetch_error_status, tier_from_ownership
from .fetch import FetchError
from .textutil import now_iso, parse_datetime

SYNC_LOCK = threading.Lock()
_STATE = {"running": False, "started_at": None, "last_finished": None,
          "last_counts": {}, "last_error": None}


def log(message: str) -> None:
    config.ensure_dirs()
    path = config.DATA_DIR / "server.log"
    try:
        if path.exists() and path.stat().st_size > 5 * 1024 * 1024:
            path.replace(path.with_suffix(".log.1"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{now_iso()} {message}\n")
    except OSError:
        pass


def _feed_to_source(feed: dict) -> dict:
    domain_hint = feed.get("domain_hint")
    if not domain_hint:
        domain_hint = {"military": "war", "economy": "logistics"}.get(
            feed.get("category_hint") or "", None)
    return {
        "id": feed["id"],
        "name": feed.get("name") or feed["id"],
        "publisher": feed.get("publisher"),
        "domain": domain_hint or "general",
        "kind": "rss",
        "url": feed["url"],
        "homepage": feed.get("homepage"),
        "license": feed.get("license") or "rss-metadata",
        "attribution": feed.get("publisher") or feed.get("name"),
        "tier": tier_from_ownership(feed.get("ownership"), feed.get("tier")),
        "country": feed.get("country"),
        "language": feed.get("language"),
        "enabled": feed.get("enabled", True),
        "refresh_minutes": feed.get("refresh_minutes", 60),
        "config": {"max_items": feed.get("max_items", 40)},
    }


def bootstrap_sources() -> int:
    """Merge feeds.json + sources.json into the sources table."""
    merged: dict[str, dict] = {}
    for feed in config.feeds_config().get("feeds", []):
        if feed.get("url"):
            src = _feed_to_source(feed)
            src["publisher"] = feed.get("publisher")
            merged[src["id"]] = src
    for feed in config.sources_config().get("extra_feeds", []):
        if feed.get("url"):
            src = _feed_to_source(feed)
            src["publisher"] = feed.get("publisher")
            src["domain"] = feed.get("domain_hint") or "general"
            merged[src["id"]] = src
    for src in config.sources_config().get("sources", []):
        if src.get("id") and src.get("url"):
            merged[src["id"]] = src
    for src in merged.values():
        db.upsert_source(src)
    return len(merged)


def _due(source: dict) -> bool:
    last = parse_datetime(source.get("last_sync_at"))
    if not last:
        return True
    try:
        dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
    except ValueError:
        return True
    minutes = max(1, int(source.get("refresh_minutes") or 60))
    if source.get("kind") == "rss" and source.get("consecutive_failures"):
        failures = min(6, max(0, int(source["consecutive_failures"]) - 1))
        minutes = max(minutes, min(1440, minutes * 2 ** failures))
        # The RSS connector owns this cursor. Other connectors retain their format.
        cursor = db.get_state(source["id"]).get("cursor") or ""
        if cursor.startswith("rss-wait:") and cursor[9:].isdigit():
            if time.time() < int(cursor[9:]):
                return False
    return datetime.now(timezone.utc) >= dt + timedelta(minutes=minutes)


def sync_source(source: dict, force: bool = False) -> tuple[str, int]:
    sid = source["id"]
    if not force and not _due(source):
        return "skipped", 0
    db.set_source_status(sid, "fetching")
    state = db.get_state(sid)
    try:
        items, state_update = fetch_source(source, state)
        state_update = dict(state_update or {})
        if source.get("kind") == "rss" and (state.get("cursor") or "").startswith("rss-wait:"):
            state_update["cursor"] = None
        if state_update.pop("_not_modified", False):
            db.set_state(sid, **state_update)
            db.set_source_status(sid, "not_modified", synced=True)
            return "not_modified", 0
        count = failed = 0
        for item in items:
            try:
                if events.handle_item(source, item, new_only=True):
                    count += 1
            except Exception as exc:  # one bad row must not kill the source
                failed += 1
                log(f"item error {sid}: {type(exc).__name__}: {exc}")
        if failed:
            db.set_source_status(sid, "error", f"{failed} item errors", synced=True)
            return "error", count
        if state_update:
            db.set_state(sid, **state_update)
        db.set_source_status(sid, "ok", None, synced=True, item_count=len(items))
        log(f"sync {sid}: items={len(items)} events={count}")
        return "ok", count
    except FetchError as exc:
        status = fetch_error_status(exc)
        if source.get("kind") == "rss" and exc.retry_after > 0:
            cursor = state.get("cursor") or ""
            if not cursor or cursor.startswith("rss-wait:"):
                db.set_state(sid, cursor=f"rss-wait:{int(time.time()) + 1 + exc.retry_after}")
        db.set_source_status(sid, status, str(exc), synced=True)
        log(f"sync {sid} failed: {status} {exc}")
        return status, 0
    except Exception as exc:
        db.set_source_status(sid, "error", f"{type(exc).__name__}: {exc}", synced=True)
        log(f"sync {sid} crashed: {traceback.format_exc(limit=2)}")
        return "error", 0


def sync_due(force: bool = False, max_workers: int = 5) -> dict:
    if not SYNC_LOCK.acquire(blocking=False):
        return {"ok": False, "reason": "already_running"}
    _STATE.update(running=True, started_at=now_iso(), last_error=None, last_counts={})
    try:
        sources = db.get_sources(enabled_only=True)
        due = [s for s in sources if force or _due(s)]
        counts: dict[str, int] = {}
        errors: list[str] = []
        if due:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(sync_source, s, force): s for s in due}
                for fut in as_completed(futures):
                    src = futures[fut]
                    try:
                        status, count = fut.result()
                        counts[src["id"]] = count
                        if status in ("error", "rate_limited", "forbidden", "not_found"):
                            errors.append(f"{src['id']}:{status}")
                    except Exception as exc:
                        errors.append(f"{src['id']}:{exc}")
        _STATE["last_counts"] = counts
        _STATE["last_finished"] = now_iso()
        if errors:
            _STATE["last_error"] = "; ".join(errors[:8])
        return {"ok": True, "sources": len(due), "counts": counts, "errors": errors}
    finally:
        _STATE["running"] = False
        SYNC_LOCK.release()


def sync_one(source_id: str, force: bool = True) -> dict:
    source = db.get_source(source_id)
    if not source:
        return {"ok": False, "reason": "not_found"}
    status, count = sync_source(source, force=force)
    return {"ok": status in ("ok", "not_modified"), "status": status, "events": count}


def scheduler_loop(stop: threading.Event | None = None) -> None:
    tick = int(config.settings().get("scheduler_tick_seconds", 30))
    while True:
        if stop and stop.is_set():
            return
        try:
            sync_due()
        except Exception:
            log("scheduler error: " + traceback.format_exc(limit=2))
        time.sleep(max(10, tick))


def start_scheduler() -> threading.Thread:
    thread = threading.Thread(target=scheduler_loop, name="event-scheduler", daemon=True)
    thread.start()
    return thread


def state() -> dict:
    return dict(_STATE)
